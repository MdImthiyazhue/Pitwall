"""When cached race data can be trusted as final.

A session's timing data appears about an hour after it ends, but its classification can still change for days:
stewards' decisions after the flag, reviews, disqualifications. Until a race has *settled* every cache that holds
its data (OpenF1 responses, loaded sessions, tyre models, season tables) is re-checked every RECHECK_S seconds.
Once it has settled, the data is fetched one final time and then kept for good.
"""
from __future__ import annotations

import time

import pandas as pd

SETTLE = pd.Timedelta(hours=96)   # post-race decisions, reviews and appeals have played out by then
RECHECK_S = 20 * 60               # how often unsettled data is re-checked
LIVE_S = 5 * 60                   # a session still running (or just finished)
EMPTY_S = 30 * 60                 # an empty answer for unsettled data is asked again after this


def _epoch(ts: pd.Timestamp) -> float:
    return (ts.tz_localize("UTC") if ts.tzinfo is None else ts).timestamp()


def settles_at(ref) -> float:
    """Unix time after which this session's data is final."""
    return _epoch(ref.date_end + SETTLE)


def settled(ref) -> bool:
    return time.time() >= settles_at(ref)


def policy(ref) -> tuple[float | None, float | None]:
    """(ttl_s, final_after) for store.get: re-check while unsettled; after that, one final fetch then forever."""
    if not ref.finished:
        return LIVE_S, None
    if not settled(ref):
        return RECHECK_S, None
    return None, settles_at(ref)


def is_current(mtime: float, ref) -> bool:
    """Is a cached file written at mtime still good for this session?"""
    if settled(ref):
        return mtime >= settles_at(ref)
    return time.time() - mtime < (RECHECK_S if ref.finished else LIVE_S)


def season_stamp(year: int) -> tuple:
    """Changes whenever season-wide tables must be rebuilt: a new session finished, or an unsettled one may
    have changed (re-checked every RECHECK_S)."""
    from . import catalog
    s = catalog.completed(year)
    if s.empty:
        return (year, 0, 0)
    unsettled = (s["date_end"] + SETTLE > pd.Timestamp.now(tz="UTC").tz_localize(None)).any()
    return (year, len(s), int(time.time() // RECHECK_S) if unsettled else 0)
