"""FastF1: the event catalogue, the full live-timing loader and the Jolpica (Ergast) cross-check.

* ``schedule`` and ``jolpica_*`` work without an account.
* ``load_live_timing`` reads F1's live-timing archive. Since FastF1 3.10 that archive
  needs an F1TV subscription: set ``F1_USERNAME`` / ``F1_PASSWORD`` (or run
  ``python -m fastf1 auth`` style browser sign-in). Without it the loader raises
  ``LiveTimingUnavailable`` and the pipeline falls back to OpenF1.
"""
from __future__ import annotations

import logging
import os

import numpy as np
import pandas as pd

from ..config import CACHE_DIR
from ..schema import conform_laps

log = logging.getLogger(__name__)


class LiveTimingUnavailable(RuntimeError):
    pass


def _fastf1():
    import fastf1
    path = CACHE_DIR / "fastf1"
    path.mkdir(parents=True, exist_ok=True)
    if not getattr(_fastf1, "_ready", False):
        fastf1.Cache.configure(cache_dir=str(path))
        fastf1.set_log_level("ERROR")
        _fastf1._ready = True
    return fastf1


def schedule(year: int) -> pd.DataFrame:
    ff1 = _fastf1()
    s = ff1.get_event_schedule(year, include_testing=False)
    s = s[s["RoundNumber"] > 0]
    return pd.DataFrame({
        "round": s["RoundNumber"].astype(int), "event": s["EventName"], "country": s["Country"],
        "location": s["Location"], "date": pd.to_datetime(s["Session5DateUtc"]).dt.tz_localize(None),
    }).reset_index(drop=True)


def resolve_event(year: int, event: str | int) -> dict:
    """Match a round number or a fuzzy name ('monza', 'Italian', 'Italy') to the schedule."""
    s = schedule(year)
    if isinstance(event, int) or str(event).isdigit():
        hit = s[s["round"] == int(event)]
    else:
        q = str(event).lower()
        hit = s[s[["event", "country", "location"]].apply(
            lambda c: c.str.lower().str.contains(q, regex=False)).any(axis=1)]
    if hit.empty:
        raise LookupError(f"No {year} event matches '{event}'")
    return hit.iloc[0].to_dict()


def has_credentials() -> bool:
    return bool(os.environ.get("F1_USERNAME") and os.environ.get("F1_PASSWORD")) \
        or os.environ.get("FASTF1_AUTH_METHOD") == "browser"


def load_live_timing(year: int, round_: int) -> dict:
    """Full FastF1 session load mapped into the canonical schema."""
    ff1 = _fastf1()
    session = ff1.get_session(year, round_, "R")
    session.load(laps=True, telemetry=False, weather=True, messages=True)
    try:
        laps = session.laps
    except Exception as exc:  # DataNotLoadedError when the archive refused us
        raise LiveTimingUnavailable(
            "F1 live timing refused the request (an F1TV subscription is required since FastF1 3.10)") from exc
    if laps is None or laps.empty:
        raise LiveTimingUnavailable("FastF1 returned no laps")
    t0 = session.t0_date
    res = session.results
    team_colour = dict(zip(res["Abbreviation"], "#" + res["TeamColor"].fillna("888888")))
    d = pd.DataFrame({
        "driver": laps["Driver"], "driver_number": pd.to_numeric(laps["DriverNumber"]),
        "team": laps["Team"], "team_colour": laps["Driver"].map(team_colour),
        "lap": laps["LapNumber"], "lap_start": laps["LapStartDate"],
        "lap_end": t0 + laps["Time"], "lap_time_s": laps["LapTime"].dt.total_seconds(),
        "s1_s": laps["Sector1Time"].dt.total_seconds(), "s2_s": laps["Sector2Time"].dt.total_seconds(),
        "s3_s": laps["Sector3Time"].dt.total_seconds(), "speed_trap_kph": laps["SpeedST"],
        "pit_in": laps["PitInTime"].notna(), "pit_out": laps["PitOutTime"].notna(),
        "stint": laps["Stint"], "compound": laps["Compound"], "tyre_age": laps["TyreLife"],
        "fresh_tyre": laps["FreshTyre"], "position": laps["Position"], "deleted": laps["Deleted"],
    })
    rcm = session.race_control_messages
    race_control = pd.DataFrame({
        "date": pd.to_datetime(rcm["Time"]), "lap": rcm.get("Lap"), "category": rcm["Category"],
        "flag": rcm["Flag"], "scope": rcm["Scope"], "sector": rcm["Sector"],
        "driver_number": pd.to_numeric(rcm["RacingNumber"], errors="coerce"), "message": rcm["Message"]})
    w = session.weather_data
    weather = pd.DataFrame({
        "date": t0 + w["Time"], "air_temp_c": w["AirTemp"], "track_temp_c": w["TrackTemp"],
        "humidity": w["Humidity"], "rainfall": w["Rainfall"].astype(float), "wind_speed": w["WindSpeed"]})
    # Pit lane time = PitOut (next lap) - PitIn (this lap).
    lp = laps.sort_values(["Driver", "LapNumber"])
    nxt = lp.groupby("Driver")["PitOutTime"].shift(-1)
    m = lp["PitInTime"].notna() & nxt.notna()
    pits = pd.DataFrame({
        "driver_number": pd.to_numeric(lp.loc[m, "DriverNumber"]), "lap": lp.loc[m, "LapNumber"],
        "pit_lane_s": (nxt[m] - lp.loc[m, "PitInTime"]).dt.total_seconds(), "stop_s": np.nan,
        "date": t0 + lp.loc[m, "PitInTime"]})
    return {"laps": conform_laps(d), "race_control": race_control, "weather": weather, "pits": pits,
            "total_laps": int(session.total_laps or d["lap"].max())}


def _retry(fn, *args, tries: int = 6, **kw):
    """Jolpica allows ~4 requests/s and ~500/hour; back off on 'Too Many Requests'."""
    import time
    for i in range(tries):
        try:
            return fn(*args, **kw)
        except Exception as exc:
            if "Too Many Requests" not in str(exc) or i == tries - 1:
                raise
            time.sleep(min(2 ** (i + 1), 60))


def _ergast():
    from fastf1.ergast import Ergast
    _fastf1()
    return Ergast(result_type="pandas", auto_cast=True, limit=100)


def jolpica_results(year: int, round_: int) -> pd.DataFrame:
    """Official classification (finishing order, status, grid) via FastF1's Ergast/Jolpica client."""
    r = _retry(_ergast().get_race_results, season=year, round=round_)
    if not r.content:
        return pd.DataFrame()
    c = r.content[0]
    # Ergast gives the winner's total time and, for everyone else, the gap to the winner.
    t = c["totalRaceTime"].dt.total_seconds() if "totalRaceTime" in c else pd.Series(np.nan, index=c.index)
    if t.notna().any():
        win = t.iloc[0]
        t = t.where(t.index == t.index[0], win + t)
    return pd.DataFrame({
        "driver": c["driverCode"], "driver_number": pd.to_numeric(c["number"]),
        "driver_id": c["driverId"], "name": c["givenName"] + " " + c["familyName"],
        "team": c["constructorName"], "grid": c["grid"], "position": c["position"],
        "classified": c["positionText"], "status": c["status"], "laps": c["laps"],
        "points": c["points"],
        "race_time_s": t,
    })


def jolpica_lap_times(year: int, round_: int) -> pd.DataFrame:
    """Every driver's lap times from Jolpica, paginated (100 rows per page, ~1,200 rows a race)."""
    e = _ergast()
    frames, offset = [], 0
    while True:
        r = _retry(e.get_lap_times, season=year, round=round_, limit=100, offset=offset)
        if not r.content:
            break
        frames.extend(r.content)
        offset += 100
        if offset >= r.total_results:
            break
    if not frames:
        return pd.DataFrame(columns=["driver_id", "lap", "lap_time_s", "position"])
    c = pd.concat(frames, ignore_index=True)
    return pd.DataFrame({"driver_id": c["driverId"], "lap": c["number"],
                         "lap_time_s": c["time"].dt.total_seconds(), "position": c["position"]})
