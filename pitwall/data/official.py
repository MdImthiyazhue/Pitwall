"""The official starting grid, from Jolpica (the community successor to the Ergast results database).

OpenF1 publishes the grid as it stood after qualifying, so it misses changes made shortly before the start
(late penalties, pit-lane starts). Jolpica carries the grid the race actually started from. It is optional: when
it is unreachable, or does not match the race, the OpenF1 grid is used.
"""
from __future__ import annotations

import json
import logging
import threading
import time

import pandas as pd
import requests

from ..config import SETTINGS
from . import freshness
from .catalog import SessionRef

log = logging.getLogger(__name__)
API = "https://api.jolpi.ca/ergast/f1/{year}/{round}/results.json?limit=40"
_lock = threading.Lock()
_last = [0.0]
_failed: dict[tuple[int, int], float] = {}
RETRY_S = 15 * 60


def _results(ref: SessionRef) -> list[dict]:
    path = SETTINGS.data_dir / "jolpica" / f"{ref.year}_{ref.round:02d}.json"
    if path.exists() and freshness.is_current(path.stat().st_mtime, ref):
        return json.loads(path.read_text(encoding="utf-8"))
    key = (ref.year, ref.round)
    if time.time() - _failed.get(key, 0.0) > RETRY_S:           # do not make every request wait for a site that is down
        try:
            with _lock:                                          # Jolpica allows about four requests a second
                time.sleep(max(0.0, 0.35 - (time.monotonic() - _last[0])))
                _last[0] = time.monotonic()
                r = requests.get(API.format(year=ref.year, round=ref.round), timeout=8)
            r.raise_for_status()
            races = r.json()["MRData"]["RaceTable"]["Races"]
            same_day = races and abs((pd.Timestamp(races[0]["date"]) - ref.date_start.normalize()).days) <= 1
            rows = races[0]["Results"] if same_day else []
            if rows:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(rows), encoding="utf-8")
                return rows
        except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
            log.info("official grid for %s unavailable: %s", ref.label, exc)
        _failed[key] = time.time()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def grid(ref: SessionRef) -> pd.DataFrame:
    """driver_number and grid position for a Grand Prix; a pit-lane start counts as last."""
    if ref.name != "Race":
        return pd.DataFrame()
    rows = _results(ref)
    out = [{"driver_number": int(x["number"]), "grid": float(x["grid"]) if int(x["grid"]) > 0 else float(len(rows))}
           for x in rows if str(x.get("grid", "")).isdigit() and str(x.get("number", "")).isdigit()]
    return pd.DataFrame(out)
