"""Command line interface.

Examples:
    # Export seasons (requires ESPN cookies for private leagues)
    python -m ffdata export

    # Export and run analyses
    python -m ffdata run-all

See README.md for full setup instructions.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .analysis import (
    build_start_sit_manager_rollup,
    build_start_sit_cross_year_summary,
    calculate_start_sit_efficiency,
    evaluate_draft_performance,
)
from .config import load_config_from_env
from .espn_client import EspnAuth
from .exporters import export_league_season
from .transforms import replace_manager_names_in_csvs
from .utils import ensure_dir, load_manager_map


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ffdata",
        description="Export ESPN fantasy football league data to CSV and run lightweight analyses.",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    export_p = sub.add_parser("export", help="Export league data from ESPN to CSV")
    export_p.add_argument(
        "--include-activity",
        action="store_true",
        help="Also export the ESPN activity feed (best effort)",
    )
    export_p.add_argument(
        "--max-activity-items",
        type=int,
        default=1000,
        help="Max activity items to request (only used with --include-activity)",
    )

    analyze_p = sub.add_parser("analyze-draft", help="Join draft picks to ADP + season finish")
    analyze_p.add_argument("--year", type=int, required=True, help="Season year to analyze")

    ss_p = sub.add_parser("start-sit", help="Compute basic start/sit efficiency")
    ss_p.add_argument("--year", type=int, required=True, help="Season year to analyze")

    rm_p = sub.add_parser("replace-managers", help="Replace manager names across output CSVs")
    rm_p.add_argument(
        "--manager-map",
        type=Path,
        default=Path("manager_map.json"),
        help="Path to JSON mapping file (default: manager_map.json)",
    )

    all_p = sub.add_parser("run-all", help="Run export + analyses for all configured years")
    all_p.add_argument(
        "--include-activity",
        action="store_true",
        help="Also export the ESPN activity feed (best effort)",
    )
    all_p.add_argument(
        "--manager-map",
        type=Path,
        default=Path("manager_map.json"),
        help="Path to JSON mapping file (default: manager_map.json)",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    cfg = _toggle_logging(load_config_from_env())

    auth = EspnAuth(espn_s2=cfg.espn_s2, swid=cfg.swid)
    ensure_dir(cfg.data_in_dir)
    ensure_dir(cfg.data_out_dir)

    if args.command == "export":
        for year in cfg.years:
            export_league_season(
                league_id=cfg.league_id,
                year=year,
                auth=auth,
                out_dir=cfg.data_out_dir,
                include_activity=bool(args.include_activity),
                max_activity_items=int(args.max_activity_items),
            )
        return 0

    if args.command == "analyze-draft":
        year = int(args.year)
        evaluate_draft_performance(
            year=year,
            draft_results_path=cfg.data_out_dir / f"draft_results_{year}.csv",
            adp_path=cfg.data_in_dir / f"espn_adp_{year}.csv",
            season_finish_path=cfg.data_in_dir / f"season_finish_{year}.csv",
            out_path=cfg.data_out_dir / f"draft_analysis_{year}.csv",
            out_summary_path=cfg.data_out_dir / f"draft_summary_{year}.csv",
        )
        return 0

    if args.command == "start-sit":
        year = int(args.year)
        calculate_start_sit_efficiency(
            year=year,
            weekly_boxscores_path=cfg.data_out_dir / f"weekly_boxscores_{year}.csv",
            weekly_rosters_path=cfg.data_out_dir / f"weekly_rosters_{year}.csv",
            lineup_settings=cfg.lineup_settings,
            out_path=cfg.data_out_dir / f"start_sit_efficiency_{year}.csv",
            out_summary_path=cfg.data_out_dir / f"start_sit_efficiency_manager_summary_{year}.csv",
            out_weekly_rank_path=cfg.data_out_dir / f"start_sit_efficiency_weekly_rank_{year}.csv",
        )

        summary_paths = [
            cfg.data_out_dir / f"start_sit_efficiency_manager_summary_{year}.csv"
            for year in cfg.years
        ]
        if any(path.exists() for path in summary_paths):
            build_start_sit_cross_year_summary(
                per_year_summary_paths=summary_paths,
                out_path=cfg.data_out_dir / "start_sit_efficiency_manager_summary_all_years.csv",
            )
            build_start_sit_manager_rollup(
                per_year_summary_paths=summary_paths,
                out_path=cfg.data_out_dir / "start_sit_efficiency_manager_rollup_all_years.csv",
            )
        return 0

    if args.command == "replace-managers":
        manager_map = load_manager_map(Path(args.manager_map))
        replace_manager_names_in_csvs(directory=cfg.data_out_dir, manager_map=manager_map)
        return 0

    if args.command == "run-all":
        manager_map = load_manager_map(Path(args.manager_map)) if args.manager_map else {}

        for year in cfg.years:
            export_league_season(
                league_id=cfg.league_id,
                year=year,
                auth=auth,
                out_dir=cfg.data_out_dir,
                include_activity=bool(args.include_activity),
            )

            # Analyses depend on user-provided inputs in data_in
            draft_results = cfg.data_out_dir / f"draft_results_{year}.csv"
            adp = cfg.data_in_dir / f"espn_adp_{year}.csv"
            season_finish = cfg.data_in_dir / f"season_finish_{year}.csv"

            if adp.exists() and season_finish.exists() and draft_results.exists():
                evaluate_draft_performance(
                    year=year,
                    draft_results_path=draft_results,
                    adp_path=adp,
                    season_finish_path=season_finish,
                    out_path=cfg.data_out_dir / f"draft_analysis_{year}.csv",
                    out_summary_path=cfg.data_out_dir / f"draft_summary_{year}.csv",
                )

            weekly_boxscores = cfg.data_out_dir / f"weekly_boxscores_{year}.csv"
            weekly_rosters = cfg.data_out_dir / f"weekly_rosters_{year}.csv"
            if weekly_boxscores.exists() and weekly_rosters.exists():
                calculate_start_sit_efficiency(
                    year=year,
                    weekly_boxscores_path=weekly_boxscores,
                    weekly_rosters_path=weekly_rosters,
                    lineup_settings=cfg.lineup_settings,
                    out_path=cfg.data_out_dir / f"start_sit_efficiency_{year}.csv",
                    out_summary_path=cfg.data_out_dir / f"start_sit_efficiency_manager_summary_{year}.csv",
                    out_weekly_rank_path=cfg.data_out_dir / f"start_sit_efficiency_weekly_rank_{year}.csv",
                )

        summary_paths = [
            cfg.data_out_dir / f"start_sit_efficiency_manager_summary_{year}.csv"
            for year in cfg.years
        ]
        if any(path.exists() for path in summary_paths):
            build_start_sit_cross_year_summary(
                per_year_summary_paths=summary_paths,
                out_path=cfg.data_out_dir / "start_sit_efficiency_manager_summary_all_years.csv",
            )
            build_start_sit_manager_rollup(
                per_year_summary_paths=summary_paths,
                out_path=cfg.data_out_dir / "start_sit_efficiency_manager_rollup_all_years.csv",
            )

        replace_manager_names_in_csvs(directory=cfg.data_out_dir, manager_map=manager_map)
        return 0

    parser.error("Unknown command")
    return 2


def _toggle_logging(cfg):
    logging.basicConfig(
        level=getattr(logging, str(cfg.log_level).upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    return cfg


if __name__ == "__main__":
    raise SystemExit(main())
