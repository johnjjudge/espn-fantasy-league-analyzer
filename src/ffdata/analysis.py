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

from .config import LineupSettings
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
    weekly_rosters_path: Path,
    lineup_settings: LineupSettings,
    out_path: Path,
    out_summary_path: Path | None = None,
    out_weekly_rank_path: Path | None = None,
) -> None:
    """Compute a simple start/sit efficiency metric.

    Args:
        year: Season year.
        weekly_boxscores_path: weekly_boxscores_<year>.csv.
        weekly_rosters_path: weekly_rosters_<year>.csv.
        lineup_settings: League lineup configuration.
        out_path: Output CSV path.
        out_summary_path: Optional per-manager summary output.
        out_weekly_rank_path: Optional per-week rank output.
    """

    boxscores = pd.read_csv(weekly_boxscores_path)
    rosters = pd.read_csv(weekly_rosters_path)

    optimal_scores = _compute_optimal_scores(
        rosters=rosters,
        lineup_settings=lineup_settings,
    )

    optimal_scores = optimal_scores.set_index(["year", "week", "manager"])["optimal_score"]

    rows: list[dict[str, Any]] = []
    for _, row in boxscores.iterrows():
        for side in ["home", "away"]:
            manager = row.get(f"{side}_manager")
            score = row.get(f"{side}_score")
            optimal = optimal_scores.get((int(row.get("year", year)), int(row.get("week")), manager))
            optimal = float(optimal) if optimal is not None and not pd.isna(optimal) else 0.0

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

    if out_summary_path is not None:
        summary = _summarize_start_sit_efficiency(df)
        summary.to_csv(out_summary_path, index=False)
        LOGGER.info("Wrote %s (%d rows)", out_summary_path, len(summary))

    if out_weekly_rank_path is not None:
        weekly = df.copy()
        weekly["efficiency_rank"] = (
            weekly.groupby(["year", "week"])["efficiency"]
            .rank(method="min", ascending=False)
            .astype("Int64")
        )
        weekly.to_csv(out_weekly_rank_path, index=False)
        LOGGER.info("Wrote %s (%d rows)", out_weekly_rank_path, len(weekly))


def build_start_sit_cross_year_summary(
    *,
    per_year_summary_paths: list[Path],
    out_path: Path,
) -> None:
    """Combine per-year summaries and add per-manager trend stats."""

    frames = [pd.read_csv(path) for path in per_year_summary_paths if path.exists()]
    if not frames:
        raise ValueError("No per-year summary files found for cross-year summary.")

    per_year = pd.concat(frames, ignore_index=True)
    per_year["year"] = pd.to_numeric(per_year["year"], errors="coerce")

    trend_rows: list[dict[str, Any]] = []
    for manager, group in per_year.groupby("manager", dropna=False):
        group = group.sort_values("year")
        years = group["year"].tolist()

        eff_weighted = group["efficiency_weighted"].tolist()
        eff_mean = group["efficiency_mean"].tolist()

        trend_rows.append(
            {
                "manager": manager,
                "years_count": len(group),
                "year_first": years[0] if years else pd.NA,
                "year_last": years[-1] if years else pd.NA,
                "efficiency_weighted_slope": _linear_slope(years, eff_weighted),
                "efficiency_weighted_delta": (eff_weighted[-1] - eff_weighted[0]) if len(eff_weighted) > 1 else 0.0,
                "efficiency_mean_slope": _linear_slope(years, eff_mean),
                "efficiency_mean_delta": (eff_mean[-1] - eff_mean[0]) if len(eff_mean) > 1 else 0.0,
            }
        )

    trends = pd.DataFrame(trend_rows)
    combined = per_year.merge(trends, on="manager", how="left")

    combined.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(combined))


def build_start_sit_manager_rollup(
    *,
    per_year_summary_paths: list[Path],
    out_path: Path,
) -> None:
    """Create one-row-per-manager rollup with overall averages + trends."""

    frames = [pd.read_csv(path) for path in per_year_summary_paths if path.exists()]
    if not frames:
        raise ValueError("No per-year summary files found for manager rollup.")

    per_year = pd.concat(frames, ignore_index=True)
    per_year["year"] = pd.to_numeric(per_year["year"], errors="coerce")

    rows: list[dict[str, Any]] = []
    for manager, group in per_year.groupby("manager", dropna=False):
        group = group.sort_values("year")
        years = group["year"].tolist()
        starter_total = float(group["starter_total"].sum())
        optimal_total = float(group["optimal_total"].sum())

        eff_weighted = group["efficiency_weighted"].tolist()
        eff_mean = group["efficiency_mean"].tolist()

        rows.append(
            {
                "manager": manager,
                "years_count": len(group),
                "year_first": years[0] if years else pd.NA,
                "year_last": years[-1] if years else pd.NA,
                "weeks_total": int(group["weeks_played"].sum()),
                "starter_total": starter_total,
                "optimal_total": optimal_total,
                "efficiency_weighted_overall": (starter_total / optimal_total) if optimal_total else 0.0,
                "efficiency_mean_avg": float(group["efficiency_mean"].mean()),
                "efficiency_mean_std": float(group["efficiency_mean"].std()) if len(group) > 1 else 0.0,
                "efficiency_median_avg": float(group["efficiency_median"].mean()),
                "efficiency_min": float(group["efficiency_min"].min()),
                "efficiency_max": float(group["efficiency_max"].max()),
                "efficiency_weighted_slope": _linear_slope(years, eff_weighted),
                "efficiency_weighted_delta": (eff_weighted[-1] - eff_weighted[0]) if len(eff_weighted) > 1 else 0.0,
                "efficiency_mean_slope": _linear_slope(years, eff_mean),
                "efficiency_mean_delta": (eff_mean[-1] - eff_mean[0]) if len(eff_mean) > 1 else 0.0,
            }
        )

    rollup = pd.DataFrame(rows)
    rollup.to_csv(out_path, index=False)
    LOGGER.info("Wrote %s (%d rows)", out_path, len(rollup))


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


def _compute_optimal_scores(*, rosters: pd.DataFrame, lineup_settings: LineupSettings) -> pd.DataFrame:
    """Compute optimal lineup scores per manager/week using roster snapshots."""

    df = rosters.copy()
    df["position_norm"] = df["position"].apply(_normalize_position)
    df["points"] = pd.to_numeric(df.get("points"), errors="coerce").fillna(0.0)

    eligible_positions = {"QB", "RB", "WR", "TE", "DST", "K"}
    df = df[df["position_norm"].isin(eligible_positions)].copy()

    required_slots = [
        ("QB", lineup_settings.qb),
        ("RB", lineup_settings.rb),
        ("WR", lineup_settings.wr),
        ("TE", lineup_settings.te),
        ("DST", lineup_settings.dst),
        ("K", lineup_settings.k),
    ]

    flex_positions = {pos.upper() for pos in lineup_settings.flex_positions}

    rows: list[dict[str, Any]] = []
    for (year, week, manager), group in df.groupby(["year", "week", "manager"]):
        pos_points: dict[str, list[float]] = {}
        for pos, points in group[["position_norm", "points"]].itertuples(index=False):
            pos_points.setdefault(pos, []).append(float(points))

        for pos in pos_points:
            pos_points[pos].sort(reverse=True)

        optimal_total = 0.0
        remaining_flex: list[float] = []

        for pos, count in required_slots:
            if count <= 0:
                continue
            points = pos_points.get(pos, [])
            optimal_total += sum(points[:count])
            if pos in flex_positions:
                remaining_flex.extend(points[count:])

        if lineup_settings.flex > 0 and flex_positions:
            remaining_flex.sort(reverse=True)
            optimal_total += sum(remaining_flex[: lineup_settings.flex])

        rows.append(
            {
                "year": int(year),
                "week": int(week),
                "manager": manager,
                "optimal_score": optimal_total,
            }
        )

    return pd.DataFrame(rows)


def _normalize_position(position: Any) -> str | None:
    if position is None:
        return None
    pos = str(position).strip().upper()
    mapping = {
        "D/ST": "DST",
        "DEF": "DST",
        "PK": "K",
    }
    return mapping.get(pos, pos)


def _summarize_start_sit_efficiency(df: pd.DataFrame) -> pd.DataFrame:
    """Summarize start/sit efficiency by manager/year."""

    grouped = df.groupby(["year", "manager"], dropna=False)
    summary = grouped.agg(
        weeks_played=("efficiency", "count"),
        starter_total=("starter_score", "sum"),
        optimal_total=("optimal_score", "sum"),
        efficiency_mean=("efficiency", "mean"),
        efficiency_median=("efficiency", "median"),
        efficiency_min=("efficiency", "min"),
        efficiency_max=("efficiency", "max"),
        efficiency_std=("efficiency", "std"),
    ).reset_index()

    summary["efficiency_weighted"] = summary.apply(
        lambda row: (row["starter_total"] / row["optimal_total"]) if row["optimal_total"] else 0.0,
        axis=1,
    )

    column_order = [
        "year",
        "manager",
        "weeks_played",
        "starter_total",
        "optimal_total",
        "efficiency_weighted",
        "efficiency_mean",
        "efficiency_median",
        "efficiency_min",
        "efficiency_max",
        "efficiency_std",
    ]

    return summary[column_order]


def _linear_slope(x_values: list[Any], y_values: list[Any]) -> float:
    if len(x_values) < 2 or len(y_values) < 2:
        return 0.0

    x = pd.to_numeric(pd.Series(x_values), errors="coerce")
    y = pd.to_numeric(pd.Series(y_values), errors="coerce")
    mask = x.notna() & y.notna()
    x = x[mask].astype(float)
    y = y[mask].astype(float)

    if len(x) < 2:
        return 0.0

    x_mean = x.mean()
    y_mean = y.mean()
    denom = ((x - x_mean) ** 2).sum()
    if denom == 0:
        return 0.0

    return float(((x - x_mean) * (y - y_mean)).sum() / denom)
