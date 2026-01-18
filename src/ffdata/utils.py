"""Utility functions used across the project."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import pandas as pd

LOGGER = logging.getLogger(__name__)


_SUFFIX_PATTERN = re.compile(r"\b(jr|sr|ii|iii|iv)\b", flags=re.IGNORECASE)
_NON_ALNUM_SPACE_PATTERN = re.compile(r"[^a-z0-9\s]", flags=re.IGNORECASE)
_MULTI_SPACE_PATTERN = re.compile(r"\s+")


def normalize_player_name(name: str | float | None) -> str:
    """Normalize a player name for fuzzy-ish joins across datasets.

    ESPN exports, ADP CSVs, and end-of-season datasets often disagree on
    punctuation, casing, and suffixes (e.g., "Jr."). This normalization makes
    joins far more robust.

    Args:
        name: Player name.

    Returns:
        A normalized, lowercase name containing only letters, numbers, and
        single spaces.
    """

    if name is None or (isinstance(name, float) and pd.isna(name)):
        return ""

    text = str(name).strip().lower()
    text = _NON_ALNUM_SPACE_PATTERN.sub("", text)
    text = _SUFFIX_PATTERN.sub("", text)
    text = _MULTI_SPACE_PATTERN.sub(" ", text)
    return text.strip()


def ensure_dir(path: Path) -> None:
    """Create a directory if it doesn't exist."""

    path.mkdir(parents=True, exist_ok=True)


def load_manager_map(path: Path | None = None) -> dict[str, str]:
    """Load a manager display-name mapping.

    If no path is provided, returns an empty mapping.

    Supported formats:
      - JSON: {"espn_display_name": "Preferred Name", ...}

    Args:
        path: Path to a JSON mapping file.

    Returns:
        A mapping from ESPN manager display names to preferred names.
    """

    if path is None:
        return {}

    if not path.exists():
        raise FileNotFoundError(f"Manager map not found: {path}")

    data: Any
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("Manager map JSON must be an object/dict")

    # Coerce keys/values to strings.
    mapping = {str(k): str(v) for k, v in data.items()}
    LOGGER.info("Loaded manager map with %d entries from %s", len(mapping), path)
    return mapping
