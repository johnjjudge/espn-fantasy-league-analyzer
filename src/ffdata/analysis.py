"""Analysis helpers that operate on exported CSVs.

These functions intentionally consume CSVs written by :mod:`ffdata.exporters`.
That separation makes it easy to run exports once and iterate on analysis logic
locally without repeatedly hitting ESPN's API.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from .utils import normalize_player_name

LOGGER = logging.getLogger(__name__)


PickGrade = Literal[
    "Mega Hit",
    "Hit",
    "Neutral",
    "Bust",
    "Mega Bust",
    "Unknown",
]


def evaluate_draft_performance(
    *,
    year: int,
    draft_results_path: Path,
    adp_path: Path,
    season_finish_path: Path,
    out_path: Path,
    out_summary_path: Path | None = None,
) -> None:
    """Create a draft performance dataset by joining draft picks to ADP and season finish.

    Inputs:
        - draft_results_<year>.csv (from this project's exporter)
        - espn_adp_<year>.csv (user-provided)
        - season_finish_<year>.csv (user-provided)

    Outputs:
        - draft_analysis_<year>.csv (one row per pick)
        - (optional) draft_summary_<year>.csv (manager x grade counts)

    The output includes "reach/steal" vs ADP and "hit/bust" vs end-of-season rank,
    with slightly different thresholds for RB/WR vs other positions.
    """

    draft_df = pd.read_csv(draft_results_path)

    # --- ADP ---
    adp_raw = pd.read_csv(
        adp_path,
        quotechar='"',
        encoding='utf-8',
        on_bad_lines='skip',
    )

    # Common columns: Player, ESPN, POS (but varies by source).
    adp = adp_raw.rename(
        columns={
            "Player": "player",
            "ESPN": "espn_adp",
            "POS": "espn_position_adp",
        }
    )

    required_adp_cols = {"player", "espn_adp"}
    missing = required_adp_cols - set(adp.columns)
    if missing:
        raise ValueError(f"ADP file missing required columns: {sorted(missing)}")

    adp = adp[[c for c in ["player", "espn_adp", "espn_position_adp"] if c in adp.columns]].copy()
    adp["player_clean"] = adp["player"].apply(normalize_player_name)

    # --- End of season finish ---
    finish_raw = pd.read_csv(season_finish_path)

    # Common columns from fantasypros-style exports: Player, Pos, TTL, # (overall rank)
    finish = finish_raw.rename(columns={"Player": "player", "#": "eos_overall_rank"}).copy()

    required_finish_cols = {"player", "Pos", "TTL"}
    missing = required_finish_cols - set(finish.columns)
    if missing:
        raise ValueError(f"Season finish file missing required columns: {sorted(missing)}")

    finish["player_clean"] = finish["player"].apply(normalize_player_name)

    # Position rank by total points.
    finish["eos_positional_rank"] = (
        finish.groupby("Pos")["TTL"].rank(method="first", ascending=False).astype("Int64")
    )

    finish_keep = finish[[
        "player_clean",
        "Pos",
        "TTL",
        "eos_overall_rank",
        "eos_positional_rank",
    ]].copy()

    # --- Merge ---
    merged = draft_df.merge(adp[["player_clean", "espn_adp", "espn_position_adp"]], on="player_clean", how="left")
    merged = merged.merge(finish_keep, on="player_clean", how="left")

    # Derived deltas
    merged["espn_adp_vs_pick"] = merged["espn_adp"] - merged["pick_number"]
    merged["eos_rank_vs_pick"] = merged["eos_overall_rank"] - merged["pick_number"]

    # Within-position draft order (1 = first drafted at that position)
    merged["positional_draft_rank"] = (
        merged.groupby("Pos")["pick_number"].rank(method="first").astype("Int64")
    )

    merged["pick_draft_grade"] = merged.apply(_rate_reach_steal, axis=1)
    merged["eos_pick_grade"] = merged.apply(_rate_hit_bust, axis=1)

    # Clean + reorder
    merged = merged.rename(
        columns={
            "player": "player_name",
            "manager": "manager_name",
            "Pos": "player_position",
            "TTL": "eos_total_points",
        }
    )

    column_order = [
        "round",
        "round_pick",
        "pick_number",
        "player_name",
        "player_position",
        "positional_draft_rank",
        "manager_name",
        "drafted_by_team",
        "espn_adp",
        "espn_position_adp",
        "eos_total_points",
        "eos_positional_rank",
        "eos_overall_rank",
        "espn_adp_vs_pick",
        "eos_rank_vs_pick",
        "pick_draft_grade",
        "eos_pick_grade",
    ]

    for col in column_order:
        if col not in merged.columns:
            merged[col] = pd.NA

    merged = merged[column_order]

    merged.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(merged))

    if out_summary_path is not None:
        summary = (
            merged.groupby("manager_name")["eos_pick_grade"].value_counts().unstack(fill_value=0)
        )
        summary.to_csv(out_summary_path)
        LOGGER.info("Wrote %s", out_summary_path)


def calculate_start_sit_efficiency(
    *,
    year: int,
    weekly_boxscores_path: Path,
    out_path: Path,
) -> None:
    """Compute a simple start/sit efficiency metric.

    Current implementation:
        - Uses the actual team score as both "starter" and "optimal".
        - This keeps the schema stable while you build a true optimal-lineup
          reconstruction using exported weekly rosters.

    Args:
        year: Season year.
        weekly_boxscores_path: weekly_boxscores_<year>.csv.
        out_path: Output CSV path.
    """

    boxscores = pd.read_csv(weekly_boxscores_path)

    rows: list[dict[str, Any]] = []
    for _, row in boxscores.iterrows():
        for side in ["home", "away"]:
            manager = row.get(f"{side}_manager")
            score = row.get(f"{side}_score")
            optimal = score

            rows.append(
                {
                    "year": int(row.get("year", year)),
                    "week": int(row.get("week")),
                    "manager": manager,
                    "starter_score": score,
                    "optimal_score": optimal,
                    "efficiency": (score / optimal) if optimal else 0.0,
                }
            )

    df = pd.DataFrame(rows)
    df.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(df))


def _rate_hit_bust(row: pd.Series) -> PickGrade:
    """Grade a pick relative to end-of-season position rank.

    For RB/WR, ranks are deeper so thresholds are wider.
    """

    pos = row.get("Pos")
    eos_pos_rank = row.get("eos_positional_rank")
    draft_pos_rank = row.get("positional_draft_rank")

    if pd.isna(eos_pos_rank) or pd.isna(draft_pos_rank):
        return "Unknown"

    diff = int(draft_pos_rank) - int(eos_pos_rank)

    if pos in {"RB", "WR"}:
        if diff >= 20:
            return "Mega Hit"
        if diff >= 10:
            return "Hit"
        if diff <= -20:
            return "Mega Bust"
        if diff <= -10:
            return "Bust"
        return "Neutral"

    # QB / TE / etc
    if diff >= 7:
        return "Mega Hit"
    if diff >= 3:
        return "Hit"
    if diff <= -7:
        return "Mega Bust"
    if diff <= -3:
        return "Bust"
    return "Neutral"


def _rate_reach_steal(row: pd.Series) -> PickGrade:
    """Grade a pick as reach/steal vs ESPN ADP.

    Uses a 12-team heuristic:
      - ~6 picks ≈ half a round
      - ~13 picks ≈ a full round

    If you run a different league size, consider adjusting thresholds.
    """

    delta = row.get("espn_adp_vs_pick")
    if pd.isna(delta):
        return "Unknown"

    delta = float(delta)
    if delta <= -13:
        return "Mega Steal"
    if delta <= -6:
        return "Steal"
    if delta >= 13:
        return "Mega Reach"
    if delta >= 6:
        return "Reach"
    return "Neutral"
