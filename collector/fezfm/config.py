"""Monitoring windows, overridable from the environment.

Each scheduled run re-reads a window behind the newest report so late and
revised reports are picked up. A run that was delayed or skipped widens its
window to the last successful collection of each source, so the gap heals on
the next run instead of waiting for a manual backfill. ``FEZFM_MAX_GAP_DAYS``
caps that catch-up; a longer outage needs the Backfill workflow.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta

# Defaults match the behaviour before these settings existed.
LOOKBACK = timedelta(days=2)
OVERLAP = timedelta(hours=6)
MAX_GAP = timedelta(days=30)
ISC_LOOKBACK = timedelta(days=30)
REBUILD = timedelta(days=30)
CMT_LOOKBACK = timedelta(days=60)
CMT_ATTACH = timedelta(days=120)


@dataclass(frozen=True)
class Settings:
    """Per-run collection windows. All values are time deltas."""

    lookback: timedelta = LOOKBACK
    overlap: timedelta = OVERLAP
    max_gap: timedelta = MAX_GAP
    isc_lookback: timedelta = ISC_LOOKBACK
    rebuild: timedelta = REBUILD
    cmt_lookback: timedelta = CMT_LOOKBACK
    cmt_attach: timedelta = CMT_ATTACH

    def resume_start(self, now: datetime, last_ok: datetime | None, minimum: timedelta) -> datetime:
        """Where to start re-reading a source.

        Never later than ``now - minimum``, and never later than the last
        successful run minus ``overlap``. Never earlier than ``max_gap`` before
        now, so a long pause cannot turn one run into a historical seed. The cap
        never shrinks the normal window, even if it is set below it.
        """
        start = now - minimum
        if last_ok is not None:
            start = min(start, last_ok - self.overlap)
        return max(start, now - max(self.max_gap, minimum))


def _env_number(name: str, default: int, minimum: int = 1) -> int:
    """Read a positive integer, falling back to ``default`` on anything odd."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def load() -> Settings:
    return Settings(
        lookback=timedelta(hours=_env_number("FEZFM_LOOKBACK_HOURS", 48)),
        overlap=timedelta(hours=_env_number("FEZFM_OVERLAP_HOURS", 6, minimum=0)),
        max_gap=timedelta(days=_env_number("FEZFM_MAX_GAP_DAYS", 30)),
        isc_lookback=timedelta(days=_env_number("FEZFM_ISC_LOOKBACK_DAYS", 30)),
        rebuild=timedelta(days=_env_number("FEZFM_REBUILD_DAYS", 30)),
        cmt_lookback=timedelta(days=_env_number("FEZFM_CMT_LOOKBACK_DAYS", 60)),
        cmt_attach=timedelta(days=_env_number("FEZFM_CMT_ATTACH_DAYS", 120)),
    )
