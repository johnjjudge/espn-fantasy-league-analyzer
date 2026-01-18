"""Thin wrappers around the `espn-api` library.

Keeping ESPN-specific logic isolated makes the rest of the project easier to
unit test and refactor.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from espn_api.football import League

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class EspnAuth:
    """Authentication cookies for ESPN.

    For private leagues, you typically need both values.

    Attributes:
        espn_s2: ESPN S2 cookie value.
        swid: SWID cookie value.
    """

    espn_s2: str | None = None
    swid: str | None = None


def make_league(*, league_id: int, year: int, auth: EspnAuth) -> League:
    """Create a League object.

    Args:
        league_id: ESPN league identifier.
        year: Season year (e.g., 2024).
        auth: ESPN authentication cookies.

    Returns:
        An initialized `espn_api.football.League`.
    """

    LOGGER.debug("Initializing ESPN League: league_id=%s year=%s", league_id, year)
    return League(
        league_id=league_id,
        year=year,
        swid=auth.swid,
        espn_s2=auth.espn_s2,
    )
