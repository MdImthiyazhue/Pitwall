"""OpenF1 (https://openf1.org): public historical timing derived from F1's live feed.

Used when FastF1's own live-timing access is unavailable (since 2026 that feed
requires an F1TV subscription). Responses are cached on disk as JSON so a race is
downloaded once and the analysis is reproducible offline.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..config import CACHE_DIR
from ..schema import conform_laps, naive_utc

log = logging.getLogger(__name__)
BASE = "https://api.openf1.org/v1/"
_MIN_INTERVAL_S = 0.4        # free tier: a few requests per second
_last_call = [0.0]
# Cached responses written before this time are fetched again (per thread: set by loader.load_race while a race's
# data may still change after the flag).
refresh = threading.local()


def _get(endpoint: str, cache_dir: Path, **params) -> list[dict]:
    key = endpoint + "_" + "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
    path = cache_dir / f"{key}.json"
    if path.exists() and path.stat().st_mtime >= getattr(refresh, "before", 0.0):
        return json.loads(path.read_text(encoding="utf-8"))
    for attempt in range(6):
        wait = _MIN_INTERVAL_S - (time.monotonic() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.monotonic()
        r = requests.get(BASE + endpoint, params=params, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 404:
            data = []
            break
        r.raise_for_status()
        data = r.json()
        break
    else:
        raise RuntimeError(f"OpenF1 {endpoint} kept failing for {params}")
    if isinstance(data, dict):          # error payloads come back as a dict
        log.warning("OpenF1 %s returned %s", endpoint, data)
        data = []
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def race_sessions(year: int, cache_root: Path = CACHE_DIR) -> pd.DataFrame:
    rows = _get("sessions", cache_root / "openf1", year=year, session_name="Race")
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["date"] = naive_utc(df["date_start"])
    return df.sort_values("date").reset_index(drop=True)


def find_session(year: int, race_date: pd.Timestamp, cache_root: Path = CACHE_DIR) -> dict:
    """OpenF1 race session closest in time to the FastF1 schedule's race date."""
    s = race_sessions(year, cache_root)
    if s.empty:
        raise LookupError(f"OpenF1 has no race sessions for {year}")
    gap = (s["date"] - pd.Timestamp(race_date).tz_localize(None)).abs()
    i = int(gap.idxmin())
    if gap[i] > pd.Timedelta(days=2):
        raise LookupError(f"No OpenF1 race within 2 days of {race_date:%Y-%m-%d}")
    return s.loc[i].to_dict()


def load(year: int, race_date: pd.Timestamp, cache_root: Path = CACHE_DIR) -> dict:
    """Return canonical frames for one race: laps, race_control, weather, pits, drivers."""
    sess = find_session(year, race_date, cache_root)
    key = int(sess["session_key"])
    cdir = cache_root / "openf1" / str(key)
    get = lambda ep: pd.DataFrame(_get(ep, cdir, session_key=key))  # noqa: E731

    drivers, laps, stints = get("drivers"), get("laps"), get("stints")
    if laps.empty:
        raise LookupError(f"OpenF1 has no lap data for session {key} ({sess.get('location')})")
    pits, rc, weather, position = get("pit"), get("race_control"), get("weather"), get("position")

    drivers = drivers.drop_duplicates("driver_number")
    d = laps.rename(columns={
        "driver_number": "driver_number", "lap_number": "lap", "lap_duration": "lap_time_s",
        "duration_sector_1": "s1_s", "duration_sector_2": "s2_s", "duration_sector_3": "s3_s",
        "st_speed": "speed_trap_kph", "is_pit_out_lap": "pit_out"})
    d["lap_start"] = naive_utc(d["date_start"])
    d["lap_end"] = d["lap_start"] + pd.to_timedelta(d["lap_time_s"], unit="s")
    d = d.merge(drivers[["driver_number", "name_acronym", "team_name", "team_colour"]]
                .rename(columns={"name_acronym": "driver", "team_name": "team"}),
                on="driver_number", how="left")
    d["team_colour"] = "#" + d["team_colour"].fillna("888888").astype(str)

    d = assign_stints(d, stints)
    # Pit records: OpenF1's lap_number is unreliable in some sessions (e.g. 2026 Australia lists every
    # stop on lap 46), so each record is matched by timestamp to the driver's nearest in-lap.
    p = pd.DataFrame(columns=["driver_number", "lap", "pit_lane_s", "stop_s", "date"])
    if not pits.empty:
        p = pd.DataFrame({
            "driver_number": pits["driver_number"], "lap_reported": pits["lap_number"],
            "pit_lane_s": pits.get("lane_duration", pits.get("pit_duration")),
            "stop_s": pits.get("stop_duration"), "date": naive_utc(pits["date"])})
        inlaps = d.loc[d["pit_in"] & d["lap_end"].notna(), ["driver_number", "lap", "lap_end"]]
        laps_for = []
        for r in p.itertuples():
            cand = inlaps[inlaps["driver_number"] == r.driver_number]
            if cand.empty or pd.isna(r.date):
                laps_for.append(pd.NA)
                continue
            dt = (cand["lap_end"] - r.date).abs()
            laps_for.append(int(cand.loc[dt.idxmin(), "lap"]) if dt.min() < pd.Timedelta(minutes=3) else pd.NA)
        p["lap"] = pd.array(laps_for, dtype="Int64")
        p = p.drop(columns="lap_reported")

    # Position at the end of each lap: last position message before the lap ended.
    if not position.empty:
        pos = position.assign(date=naive_utc(position["date"])).sort_values("date")
        has_end = d["lap_end"].notna()
        timed = pd.merge_asof(d[has_end].sort_values("lap_end"), pos[["date", "driver_number", "position"]],
                              left_on="lap_end", right_on="date", by="driver_number",
                              direction="backward").drop(columns="date")
        d = pd.concat([timed, d[~has_end]], ignore_index=True)

    race_control = pd.DataFrame(columns=["date", "lap", "category", "flag", "scope", "sector",
                                         "driver_number", "message"])
    if not rc.empty:
        race_control = pd.DataFrame({
            "date": naive_utc(rc["date"]), "lap": rc.get("lap_number"), "category": rc.get("category"),
            "flag": rc.get("flag"), "scope": rc.get("scope"), "sector": rc.get("sector"),
            "driver_number": rc.get("driver_number"), "message": rc.get("message")})
    w = pd.DataFrame(columns=["date", "air_temp_c", "track_temp_c", "humidity", "rainfall", "wind_speed"])
    if not weather.empty:
        w = pd.DataFrame({
            "date": naive_utc(weather["date"]), "air_temp_c": weather["air_temperature"],
            "track_temp_c": weather["track_temperature"], "humidity": weather["humidity"],
            "rainfall": weather["rainfall"], "wind_speed": weather["wind_speed"]})
    d = d.drop(columns=[c for c in d.columns if c.startswith(("segments_", "i1_", "i2_"))]
               + ["date_start", "meeting_key", "session_key"], errors="ignore")
    d = conform_laps(d)
    return {"laps": d, "race_control": race_control, "weather": w, "pits": p,
            "session_key": key, "location": sess.get("location")}


def _tyre_set_changed(d: pd.DataFrame, st: pd.DataFrame) -> pd.Series:
    """For each pit-out lap: did the car leave on a different tyre set?

    Under a safety car or red flag cars are sometimes sent through the pit lane without stopping
    (Monaco 2026). OpenF1 then starts a new 'stint' whose starting tyre age simply continues the
    old one. A pit visit is a tyre change only if the compound changes or the age does not continue.
    """
    changed = pd.Series(True, index=d.index)
    if st.empty:
        return changed
    st = st.sort_values(["driver_number", "lap_start"])
    for i in d.index[d["pit_out"]]:
        dn, lap = d.at[i, "driver_number"], int(d.at[i, "lap"])
        cand = st[st["driver_number"] == dn].reset_index(drop=True)
        # OpenF1 starts a stint on the in-lap (lap - 1), sometimes on the out-lap itself.
        hit = [j for k in (lap - 1, lap) for j in cand.index[cand["lap_start"] == k]]
        if not hit or hit[0] == 0:
            continue
        n, o = cand.loc[hit[0]], cand.loc[hit[0] - 1]
        if pd.isna(n["tyre_age_at_start"]) or pd.isna(o["tyre_age_at_start"]) or pd.isna(o["lap_end"]):
            continue
        age_at_end = o["tyre_age_at_start"] + (o["lap_end"] - o["lap_start"] + 1)
        # OpenF1 does not always advance the age over a suspension, so 'continues' means anywhere
        # from the old stint's starting age to one lap past its end.
        if n["compound"] == o["compound"] and o["tyre_age_at_start"] <= n["tyre_age_at_start"] <= age_at_end + 1:
            changed[i] = False
    return changed


def assign_stints(d: pd.DataFrame, stints: pd.DataFrame) -> pd.DataFrame:
    """Pit flags, stint numbers and tyre age from pit-out laps; compound and set age from OpenF1 stints.

    OpenF1 stint ranges can start on the in-lap (one lap early, checked against Jolpica pit stops),
    so stint boundaries come from the pit-out laps and each rebuilt stint takes the compound and
    starting tyre age of the OpenF1 stint whose start is nearest.
    """
    d = d.sort_values(["driver_number", "lap"]).copy()
    # Lap 1 'pit-out' is a pit-lane start, not a stop.
    d["pit_out"] = d["pit_out"].fillna(False).astype(bool) & (d["lap"] > 1)
    d["pit_in"] = d.groupby("driver_number")["pit_out"].shift(-1).fillna(False).astype(bool)
    st = stints.dropna(subset=["lap_start"]) if not stints.empty else stints
    d["new_set"] = d["pit_out"] & _tyre_set_changed(d, st)
    d["stint"] = d.groupby("driver_number")["new_set"].cumsum() + 1
    stint_lap = d.groupby(["driver_number", "stint"]).cumcount() + 1
    d["compound"], d["tyre_age"], d["fresh_tyre"] = pd.NA, np.nan, pd.NA
    d = d.drop(columns="new_set")
    if stints.empty:
        return d
    for (dn, _), g in d.groupby(["driver_number", "stint"]):
        cand = st[st["driver_number"] == dn]
        if cand.empty:
            continue
        r = cand.loc[(cand["lap_start"] - int(g["lap"].min())).abs().idxmin()]
        age0 = 0 if pd.isna(r["tyre_age_at_start"]) else int(r["tyre_age_at_start"])
        d.loc[g.index, "compound"] = r["compound"]
        d.loc[g.index, "tyre_age"] = age0 + stint_lap[g.index]
        d.loc[g.index, "fresh_tyre"] = age0 == 0
    return d
