"""ESPN data export functions.

Each export produces one or more CSVs in the configured `data_out_dir`.

Design goals:
- Keep exports *deterministic* and *idempotent*.
- Write tidy, analysis-friendly CSVs (one row per observation).
- Be defensive about missing fields, API quirks, and league settings.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

try:
    # Raised by espn-api when ESPN returns an invalid response for a league endpoint.
    # (Notably, the activity/communication endpoint can behave differently than
    # the core league endpoints, especially for historical seasons.)
    from espn_api.requests.espn_requests import ESPNInvalidLeague
except Exception:  # noqa: BLE001
    ESPNInvalidLeague = Exception  # type: ignore[assignment]


from .espn_client import EspnAuth, make_league
from .utils import ensure_dir, normalize_player_name

LOGGER = logging.getLogger(__name__)


def export_league_season(
    *,
    league_id: int,
    year: int,
    auth: EspnAuth,
    out_dir: Path,
    include_activity: bool = False,
    max_activity_items: int = 1000,
) -> None:
    """Export a season's worth of ESPN league data.

    Exports:
      - draft_results_<year>.csv
      - standings_<year>.csv
      - weekly_boxscores_<year>.csv
      - weekly_rosters_<year>.csv
      - weekly_schedule_strength_<year>.csv
      - (optional) activity_log_<year>.csv

    Args:
        league_id: ESPN league id.
        year: Season year.
        auth: Authentication cookies.
        out_dir: Output directory.
        include_activity: If True, export recent activities (adds/drops/trades).
        max_activity_items: Maximum number of items to request from ESPN.
    """

    ensure_dir(out_dir)
    league = make_league(league_id=league_id, year=year, auth=auth)

    LOGGER.info("Exporting season %s", year)
    export_draft_results(league=league, out_path=out_dir / f"draft_results_{year}.csv")
    export_standings(league=league, out_path=out_dir / f"standings_{year}.csv")
    export_weekly_boxscores_and_rosters(
        league=league,
        year=year,
        out_boxscores=out_dir / f"weekly_boxscores_{year}.csv",
        out_rosters=out_dir / f"weekly_rosters_{year}.csv",
        out_schedule_strength=out_dir / f"weekly_schedule_strength_{year}.csv",
    )

    if include_activity:
        try:
            export_activity_log(
                league=league,
                out_path=out_dir / f"activity_log_{year}.csv",
                max_items=max_activity_items,
            )
        except ESPNInvalidLeague as exc:
            # ESPN frequently does not expose the "communication"/activity endpoint for
            # past seasons. espn-api surfaces that as ESPNInvalidLeague, which is
            # misleading because the *league* exists (other exports succeed).
            LOGGER.warning(
                "Skipping activity export for season %s. ESPN does not appear to expose the activity feed for this season (error: %s).",
                year,
                exc,
            )
        except Exception as exc:  # noqa: BLE001
            # Best-effort: core exports are more important than the activity feed.
            LOGGER.warning("Skipping activity export for season %s due to error: %s", year, exc)


def export_draft_results(*, league: Any, out_path: Path) -> None:
    """Export draft picks for a league season."""

    draft_rows: list[dict[str, Any]] = []

    team_count = _safe_int(getattr(getattr(league, "settings", None), "team_count", None))
    if not team_count:
        # Fallback. This is generally correct even for leagues with keepers.
        team_count = len(getattr(league, "teams", []) or [])

    draft = getattr(league, "draft", None)
    if draft:
        for pick in draft:
            round_num = getattr(pick, "round_num", None)
            round_pick = getattr(pick, "round_pick", None)
            pick_number = None
            if round_num is not None and round_pick is not None and team_count:
                pick_number = (int(round_num) - 1) * int(team_count) + int(round_pick)

            team = getattr(pick, "team", None)
            manager = _team_owner_display_name(team)
            draft_rows.append(
                {
                    "round": round_num,
                    "round_pick": round_pick,
                    "pick_number": pick_number,
                    "player": getattr(pick, "playerName", None),
                    "player_clean": normalize_player_name(getattr(pick, "playerName", None)),
                    "drafted_by_team": getattr(team, "team_abbrev", None) if team else None,
                    "manager": manager,
                }
            )

    df = pd.DataFrame(draft_rows)
    df.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(df))


def export_standings(*, league: Any, out_path: Path) -> None:
    """Export final standings and core season stats."""

    rows: list[dict[str, Any]] = []
    for team in getattr(league, "teams", []) or []:
        rows.append(
            {
                "manager": _team_owner_display_name(team),
                "team_name": getattr(team, "team_name", None),
                "wins": getattr(team, "wins", None),
                "losses": getattr(team, "losses", None),
                "points_for": getattr(team, "points_for", None),
                "points_against": getattr(team, "points_against", None),
                "draft_projected_rank": getattr(team, "draft_projected_rank", None),
                "standing_before_playoffs": getattr(team, "standing", None),
                "final_standing": getattr(team, "final_standing", None),
            }
        )

    df = pd.DataFrame(rows)
    df.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(df))


def export_weekly_boxscores_and_rosters(
    *,
    league: Any,
    year: int,
    out_boxscores: Path,
    out_rosters: Path,
    out_schedule_strength: Path,
) -> None:
    """Export weekly matchups and lineup snapshots.

    Notes:
        - `weekly_rosters` contains one row per player per matchup lineup.
        - `weekly_schedule_strength` is a simple "luck"-style measure:
            opponent_avg_score = average score of all other teams that week.
          This isn't the only way to measure schedule difficulty, but it is
          deterministic and easy to interpret.
    """

    # ESPN typically has 17 regular season weeks (not including playoffs).
    # Some leagues differ; we attempt to infer the count, with a safe fallback.
    max_week = _safe_int(getattr(getattr(league, "settings", None), "reg_season_count", None))
    if not max_week:
        max_week = 17

    boxscore_rows: list[dict[str, Any]] = []
    roster_rows: list[dict[str, Any]] = []
    schedule_strength_rows: list[dict[str, Any]] = []

    for week in range(1, max_week + 1):
        try:
            games = league.box_scores(week)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Failed to fetch box scores: year=%s week=%s (%s)", year, week, exc)
            continue

        # Collect all team scores for the week.
        week_scores: list[tuple[str | None, float]] = []

        for game in games:
            home_team = getattr(game, "home_team", None)
            away_team = getattr(game, "away_team", None)

            home_mgr = _team_owner_display_name(home_team)
            away_mgr = _team_owner_display_name(away_team)

            home_score = _safe_float(getattr(game, "home_score", None))
            away_score = _safe_float(getattr(game, "away_score", None))

            boxscore_rows.append(
                {
                    "year": year,
                    "week": week,
                    "home_manager": home_mgr,
                    "away_manager": away_mgr,
                    "home_score": home_score,
                    "away_score": away_score,
                }
            )

            week_scores.append((home_mgr, home_score))
            week_scores.append((away_mgr, away_score))

            # Home lineup snapshot.
            for player in getattr(game, "home_lineup", []) or []:
                roster_rows.append(_player_lineup_row(year=year, week=week, manager=home_mgr, player=player))

            # Away lineup snapshot.
            for player in getattr(game, "away_lineup", []) or []:
                roster_rows.append(_player_lineup_row(year=year, week=week, manager=away_mgr, player=player))

        # Schedule strength: average of "everyone except you".
        for mgr, score in week_scores:
            others = [s for m, s in week_scores if m != mgr]
            avg_other = float(sum(others) / len(others)) if others else 0.0
            schedule_strength_rows.append(
                {
                    "year": year,
                    "week": week,
                    "manager": mgr,
                    "actual_score": score,
                    "opponent_avg_score": avg_other,
                }
            )

    pd.DataFrame(boxscore_rows).to_csv(out_boxscores, index=False)
    pd.DataFrame(roster_rows).to_csv(out_rosters, index=False)
    pd.DataFrame(schedule_strength_rows).to_csv(out_schedule_strength, index=False)

    LOGGER.info("Wrote %s (%d rows)", out_boxscores, len(boxscore_rows))
    LOGGER.info("Wrote %s (%d rows)", out_rosters, len(roster_rows))
    LOGGER.info("Wrote %s (%d rows)", out_schedule_strength, len(schedule_strength_rows))


def export_activity_log(*, league: Any, out_path: Path, max_items: int = 1000) -> None:
    """Export recent activity feed (adds/drops/trades).

    Important:
        ESPN's activity feed can be noisy and the data model differs across
        leagues and seasons. Treat this export as "best effort".
    """

    rows: list[dict[str, Any]] = []

    activities = league.recent_activity(size=max_items)
    for act in activities:
        # `message_type_id` is an integer code in `espn-api`.
        # For analysis it's useful to also store the raw message string.
        rows.append(
            {
                "timestamp_utc": datetime.fromtimestamp(getattr(act, "date", 0), tz=timezone.utc).isoformat(),
                "message_type_id": getattr(act, "message_type_id", None),
                "message": getattr(act, "msg", None),
                "team": _team_owner_display_name(getattr(act, "team", None)),
                "actions": str(getattr(act, "actions", None)) if getattr(act, "actions", None) else None,
                "players": ", ".join([getattr(p, "name", "") for p in (getattr(act, "players", None) or []) if getattr(p, "name", None)]),
            }
        )

    df = pd.DataFrame(rows)
    df.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(df))


def _player_lineup_row(*, year: int, week: int, manager: str | None, player: Any) -> dict[str, Any]:
    """Convert a lineup player object into a flat dict."""

    name = getattr(player, "name", None)
    position = getattr(player, "position", None)
    slot = getattr(player, "lineupSlot", None)

    # `stats` is a dict keyed by week in espn-api.
    points = 0.0
    stats = getattr(player, "stats", None)
    if isinstance(stats, dict):
        try:
            points = float(stats.get(week, {}).get("points", 0.0) or 0.0)
        except Exception:  # noqa: BLE001
            points = 0.0

    return {
        "year": year,
        "week": week,
        "manager": manager,
        "player": name,
        "player_clean": normalize_player_name(name),
        "position": position,
        "slot": slot,
        "points": points,
    }


def _team_owner_display_name(team: Any) -> str | None:
    """Best-effort extraction of the owner's display name."""

    if team is None:
        return None

    # `Team` objects have `owners` list of dicts.
    owners = getattr(team, "owners", None)
    if isinstance(owners, list) and owners:
        owner0 = owners[0]
        if isinstance(owner0, dict):
            return owner0.get("displayName")

    # Some objects may provide other fields.
    return getattr(team, "owner", None)


def _safe_int(value: Any) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except Exception:  # noqa: BLE001
        return None


def _safe_float(value: Any) -> float:
    try:
        if value is None:
            return 0.0
        return float(value)
    except Exception:  # noqa: BLE001
        return 0.0
