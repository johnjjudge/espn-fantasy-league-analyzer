"""Configuration for the ESPN Fantasy Football data exporter.

This project uses the excellent `espn-api` Python package to authenticate to ESPN
Fantasy Football leagues and export data to CSVs for downstream analysis.

Authentication:
- `ESPN_S2` and `SWID` are required for private leagues.
- For public leagues, you may not need them.

Recommended approach for open-source repos:
- Set secrets via environment variables.
- Use a local `.env` file during development (and keep it out of git).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class LineupSettings:
    """League lineup configuration for start/sit calculations."""

    qb: int = 1
    rb: int = 2
    wr: int = 3
    te: int = 1
    flex: int = 1
    dst: int = 1
    k: int = 1
    bench: int = 6
    ir: int = 0
    flex_positions: tuple[str, ...] = ("RB", "WR", "TE")


@dataclass(frozen=True)
class AppConfig:
    """Runtime configuration.

    Attributes:
        league_id: ESPN league identifier.
        years: Seasons to export.
        espn_s2: ESPN S2 cookie (secret). Required for private leagues.
        swid: SWID cookie (secret). Required for private leagues.
        data_in_dir: Directory for user-provided inputs (ADP, season finish).
        data_out_dir: Directory for generated CSV outputs.
        lineup_settings: League lineup configuration for start/sit analysis.
        log_level: Logging level name (e.g., INFO, DEBUG).
    """

    league_id: int
    years: tuple[int, ...]
    espn_s2: str | None
    swid: str | None
    data_in_dir: Path
    data_out_dir: Path
    lineup_settings: LineupSettings
    log_level: str = "INFO"


def load_config_from_env(*, default_data_root: Path | None = None) -> AppConfig:
    """Load configuration from environment variables.

    Required:
        LEAGUE_ID
        YEARS (comma-separated, e.g. "2022,2023,2024")

    Optional:
        ESPN_S2
        SWID
        DATA_IN_DIR (defaults to ./data_in)
        DATA_OUT_DIR (defaults to ./data_out)
        LINEUP_QB, LINEUP_RB, LINEUP_WR, LINEUP_TE, LINEUP_FLEX, LINEUP_DST, LINEUP_K
        LINEUP_BENCH, LINEUP_IR
        FLEX_POSITIONS (comma-separated, defaults to RB,WR,TE)
        LOG_LEVEL (defaults to INFO)

    Raises:
        ValueError: If required environment variables are missing or malformed.
    """

    if default_data_root is None:
        default_data_root = Path.cwd()

    league_id_raw = os.getenv("LEAGUE_ID")
    years_raw = os.getenv("YEARS")

    if not league_id_raw:
        raise ValueError("Missing required env var LEAGUE_ID")
    if not years_raw:
        raise ValueError("Missing required env var YEARS (e.g. '2022,2023,2024')")

    try:
        league_id = int(league_id_raw)
    except ValueError as exc:
        raise ValueError(f"Invalid LEAGUE_ID: {league_id_raw!r}") from exc

    try:
        years = tuple(int(y.strip()) for y in years_raw.split(",") if y.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid YEARS: {years_raw!r}") from exc

    data_in_dir = Path(os.getenv("DATA_IN_DIR", str(default_data_root / "data_in")))
    data_out_dir = Path(os.getenv("DATA_OUT_DIR", str(default_data_root / "data_out")))

    def _get_int_env(name: str, default: int) -> int:
        raw = os.getenv(name)
        if raw is None or raw == "":
            return default
        try:
            return int(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid {name}: {raw!r}") from exc

    flex_positions_raw = os.getenv("FLEX_POSITIONS", "RB,WR,TE")
    flex_positions = tuple(
        pos.strip().upper()
        for pos in flex_positions_raw.split(",")
        if pos.strip()
    )

    lineup_settings = LineupSettings(
        qb=_get_int_env("LINEUP_QB", 1),
        rb=_get_int_env("LINEUP_RB", 2),
        wr=_get_int_env("LINEUP_WR", 3),
        te=_get_int_env("LINEUP_TE", 1),
        flex=_get_int_env("LINEUP_FLEX", 1),
        dst=_get_int_env("LINEUP_DST", 1),
        k=_get_int_env("LINEUP_K", 1),
        bench=_get_int_env("LINEUP_BENCH", 6),
        ir=_get_int_env("LINEUP_IR", 0),
        flex_positions=flex_positions,
    )

    return AppConfig(
        league_id=league_id,
        years=years,
        espn_s2=os.getenv("ESPN_S2") or None,
        swid=os.getenv("SWID") or None,
        data_in_dir=data_in_dir,
        data_out_dir=data_out_dir,
        lineup_settings=lineup_settings,
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )
