"""OpenF1 client with an on-disk cache.

OpenF1 republishes the official F1 timing feed (laps, sectors, stints, pit lane, race control,
weather, car telemetry, car positions) without a login. Session data is re-checked until the race has
settled (see freshness.py) and kept for good after one final fetch; season-level lists (which sessions
exist) are cached for a few hours so new races appear on their own.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import deque
from pathlib import Path

import requests

from ..config import SETTINGS

log = logging.getLogger(__name__)
BASE = "https://api.openf1.org/v1/"
# OpenF1's free tier allows about 3 requests a second and 30 a minute.
_PER_SECOND, _PER_MINUTE = 3, 28
_lock = threading.Lock()
_calls: deque[float] = deque()
_EMPTY_S = 30 * 60          # matches freshness.EMPTY_S (kept here to avoid an import cycle)


class DataUnavailable(RuntimeError):
    """The data source could not provide what was asked for."""


def _cache_path(endpoint: str, params: dict) -> Path:
    raw = "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
    safe = "".join(c if c.isalnum() or c in "-_." else "~" for c in raw)
    if len(safe) > 120:
        safe = safe[:80] + "_" + hashlib.sha1(raw.encode()).hexdigest()[:12]
    folder = str(params.get("session_key") or params.get("meeting_key") or params.get("year") or "misc")
    return SETTINGS.data_dir / "openf1" / folder / f"{endpoint}_{safe}.json"


def get(endpoint: str, ttl_s: float | None = None, cache_empty: bool = True, final_after: float | None = None,
        **params) -> list[dict]:
    """GET an OpenF1 endpoint.

    ttl_s: re-fetch a cached copy older than this (None: no age limit).
    final_after: a copy written after this time is final and kept for good; an older one is fetched once more.
    An empty answer is never final unless it was written after final_after: data that is not published yet
    must not be cached as "nothing".
    """
    path = _cache_path(endpoint, params)
    if path.exists():
        mtime = path.stat().st_mtime
        age = time.time() - mtime
        final = final_after is not None and mtime >= final_after
        fresh = final or ((ttl_s is None or age < ttl_s) and (final_after is None or time.time() < final_after))
        if fresh:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data or final or age < _EMPTY_S:
                return data
    data = _fetch(endpoint, params)
    if data is None:                       # network failure: fall back to a stale copy if any
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        raise DataUnavailable(f"OpenF1 '{endpoint}' is unreachable right now; try again shortly.")
    if data or cache_empty:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    return data


def _throttle() -> None:
    with _lock:
        while True:
            now = time.monotonic()
            while _calls and now - _calls[0] > 60:
                _calls.popleft()
            last_second = sum(1 for t in _calls if now - t < 1)
            if len(_calls) < _PER_MINUTE and last_second < _PER_SECOND:
                _calls.append(now)
                return
            wait = (60 - (now - _calls[0])) if len(_calls) >= _PER_MINUTE else 0.35
            time.sleep(max(wait, 0.05))


def _fetch(endpoint: str, params: dict) -> list[dict] | None:
    for attempt in range(7):
        _throttle()
        try:
            r = requests.get(BASE + endpoint, params=params, timeout=60)
        except requests.RequestException as exc:
            log.warning("OpenF1 %s failed: %s", endpoint, exc)
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code == 404:
            return []                      # OpenF1's "No results found."
        if r.status_code == 429 or r.status_code >= 500:
            log.info("OpenF1 %s -> %s, backing off", endpoint, r.status_code)
            time.sleep(min(5 * 2 ** attempt, 60))
            continue
        if r.status_code in (401, 403):
            raise DataUnavailable("OpenF1 refused the request (this data may need a paid OpenF1 plan while a session is live).")
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else []
    return None
