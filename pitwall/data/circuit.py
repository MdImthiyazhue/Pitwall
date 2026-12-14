"""Circuit layout: corner numbers and positions, and the map rotation used on broadcasts.

The F1 live-timing circuit information (published per Grand Prix and linked from OpenF1's meetings) gives
each corner's position in the same coordinate system as the cars' X/Y positions, so a turn can be located
on any lap's telemetry.
"""
from __future__ import annotations

import functools
import json

import numpy as np
import pandas as pd

from . import store
from .catalog import SessionRef


@functools.lru_cache(maxsize=32)
def _info(meeting_key: int, year: int) -> dict | None:
    from ..knowledge import fetch
    meetings = store.get("meetings", ttl_s=6 * 3600, year=year)
    m = next((x for x in meetings if x.get("meeting_key") == meeting_key), None)
    urls = [(m or {}).get("circuit_info_url")]
    ck = (m or {}).get("circuit_key")
    same_venue = {x.get("circuit_key") for x in meetings if m and x.get("circuit_short_name") == m.get("circuit_short_name")}
    for key in [ck] + sorted(k for k in same_venue if k and k != ck):   # unpublished: an earlier year or the same venue
        urls += [f"https://api.multiviewer.app/api/v1/circuits/{key}/{y}" for y in (year, year - 1, year - 2)]
    for url in filter(None, urls):
        try:
            d = json.loads(fetch.get(url, suffix=".json").decode("utf-8"))
            if d.get("corners"):
                return d
        except Exception:  # noqa: BLE001 - corners are a nice-to-have; charts still work without them
            continue
    return None


def info(ref: SessionRef) -> dict | None:
    return _info(ref.meeting_key, ref.year)


def corners(ref: SessionRef) -> pd.DataFrame:
    d = info(ref) or {}
    rows = [{"number": int(c["number"]), "letter": c.get("letter") or "", "x": float(c["trackPosition"]["x"]),
             "y": float(c["trackPosition"]["y"])} for c in d.get("corners", []) if c.get("trackPosition")]
    return pd.DataFrame(rows, columns=["number", "letter", "x", "y"])


def rotation(ref: SessionRef) -> float:
    return float((info(ref) or {}).get("rotation") or 0.0)


def corner_distances(ref: SessionRef, lap: pd.DataFrame) -> dict[int, float]:
    """Distance along this lap (metres) at which the car passes closest to each corner."""
    c = corners(ref)
    if c.empty or lap[["x", "y"]].isna().all(axis=None):
        return {}
    xy = lap[["x", "y"]].to_numpy(float)
    out = {}
    for r in c.itertuples():
        d2 = (xy[:, 0] - r.x) ** 2 + (xy[:, 1] - r.y) ** 2
        i = int(np.nanargmin(d2))
        if np.sqrt(d2[i]) < 1500:                        # within 150 m: the lap really passes this corner
            out[int(r.number)] = float(lap["distance"].iat[i])
    return out


def complexes(turns: dict[int, float], wanted: list[int], gap_m: float = 200) -> list[list[int]]:
    """Group the wanted turns into corner complexes: turns closer than gap_m (a chicane, an esses) are one."""
    ws = sorted((t for t in wanted if t in turns), key=lambda t: turns[t])
    out: list[list[int]] = []
    for t in ws:
        if out and turns[t] - turns[out[-1][-1]] < gap_m:
            out[-1].append(t)
        else:
            out.append([t])
    return out


def name(group: list[int]) -> str:
    return f"Turn {group[0]}" if len(group) == 1 else f"Turns {group[0]}-{group[-1]}"


def rotate(x: np.ndarray, y: np.ndarray, degrees: float) -> tuple[np.ndarray, np.ndarray]:
    a = np.deg2rad(degrees)
    return x * np.cos(a) - y * np.sin(a), x * np.sin(a) + y * np.cos(a)
