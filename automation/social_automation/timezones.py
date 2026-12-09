# -*- coding: utf-8 -*-
"""Timezone lookup that survives a Windows Python without the tzdata package.

``zoneinfo`` needs the IANA database. CPython ships it on most platforms but not
on Windows, where ``ZoneInfo("Africa/Lagos")`` raises ``ZoneInfoNotFoundError``
unless the free ``tzdata`` package is installed. Scheduling must not crash with
that opaque error, so known DST-free zones fall back to a fixed offset.
"""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Zones used by this workflow that never observe daylight saving time.
FIXED_OFFSET_HOURS = {"Africa/Lagos": 1}


def get_zone(name: str) -> tzinfo:
    """Return a tzinfo for an IANA name, falling back only for known fixed zones."""
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        offset = FIXED_OFFSET_HOURS.get(name)
        if offset is None:
            raise RuntimeError(
                f"Timezone data for {name!r} is unavailable on this machine. "
                "Install the free 'tzdata' package: python -m pip install tzdata"
            ) from None
        return timezone(timedelta(hours=offset), name)


def available(name: str) -> bool:
    """True when the name resolves, used by --doctor."""
    try:
        get_zone(name)
    except (RuntimeError, ValueError):
        return False
    return True
