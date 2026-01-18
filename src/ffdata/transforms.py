"""Post-processing transforms for exported CSVs."""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

LOGGER = logging.getLogger(__name__)


def replace_manager_names_in_csvs(*, directory: Path, manager_map: dict[str, str]) -> None:
    """Replace ESPN manager display names across all CSVs in a directory.

    This is useful when ESPN names are inconsistent over time (nicknames, 
    capitalization, etc.) and you want stable identifiers for analysis.

    Args:
        directory: Directory containing CSVs.
        manager_map: Mapping from "ESPN displayName" -> "Preferred Name".
    """

    if not manager_map:
        LOGGER.info("No manager map provided; skipping replacement")
        return

    for csv_path in sorted(directory.glob("*.csv")):
        try:
            df = pd.read_csv(csv_path)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Failed to read %s (%s)", csv_path, exc)
            continue

        changed = False
        for col in df.columns:
            if df[col].dtype == object:
                before = df[col].copy()
                df[col] = df[col].replace(manager_map)
                if not before.equals(df[col]):
                    changed = True

        if changed:
            df.to_csv(csv_path, index=False)
            LOGGER.info("Updated manager names in %s", csv_path.name)
