"""Load one race into a ``RaceData``: FastF1 first, OpenF1 as fallback, Jolpica as a cross-check."""
from __future__ import annotations

import logging
import pickle

import numpy as np
import pandas as pd

from .config import CACHE_DIR
from .schema import RaceData
from .sources import fastf1_source as ff1
from .sources import openf1

log = logging.getLogger(__name__)
_VERSION = 6  # bump to invalidate processed caches after a schema change


def cache_is_newer(year: int, event: str | int, source: str, after: float) -> bool:
    ev = ff1.resolve_event(year, event)
    cache = CACHE_DIR / "processed" / f"{year}_{ev['round']:02d}_{source}_v{_VERSION}.pkl"
    return cache.exists() and cache.stat().st_mtime >= after


def load_race(year: int, event: str | int, source: str = "auto", use_cache: bool = True,
              refresh_before: float = 0.0) -> RaceData:
    """source: 'auto' (FastF1 live timing if an F1TV login is configured, else OpenF1), 'fastf1' or 'openf1'.

    refresh_before: downloaded data older than this Unix time is fetched again (a race whose classification may
    have changed since); the processed copy is then rebuilt too.
    """
    if refresh_before:
        use_cache = use_cache and cache_is_newer(year, event, source, refresh_before)
    ev = ff1.resolve_event(year, event)
    cache = CACHE_DIR / "processed" / f"{year}_{ev['round']:02d}_{source}_v{_VERSION}.pkl"
    if use_cache and cache.exists():
        return _trim_to_distance(pickle.loads(cache.read_bytes()))

    notes: list[str] = []
    frames, used = None, None
    if source in ("auto", "fastf1") and (source == "fastf1" or ff1.has_credentials()):
        try:
            frames, used = ff1.load_live_timing(year, ev["round"]), "FastF1 live timing"
        except ff1.LiveTimingUnavailable as exc:
            if source == "fastf1":
                raise
            notes.append(f"FastF1 live timing unavailable ({exc}); used OpenF1.")
    elif source == "auto":
        notes.append("No F1TV login configured for FastF1 live timing; used OpenF1 (same F1 timing feed).")
    if frames is None:
        openf1.refresh.before = refresh_before
        try:
            frames, used = openf1.load(year, ev["date"]), "OpenF1"
        finally:
            openf1.refresh.before = 0.0

    laps = frames["laps"]
    results = pd.DataFrame()
    try:
        results = ff1.jolpica_results(year, ev["round"])
        jl = ff1.jolpica_lap_times(year, ev["round"])
        laps, check = _cross_check(laps, jl, results)
        notes.append(check)
    except Exception as exc:  # network or Jolpica outage: analysis still works without it
        log.warning("Jolpica cross-check skipped: %s", exc)
        notes.append(f"Jolpica cross-check skipped: {exc}")

    total = frames.get("total_laps")
    if not total:
        total = int(results["laps"].max()) if not results.empty else _chequered_lap(frames["race_control"], laps)
    race = RaceData(year=year, event=ev["event"], round=int(ev["round"]), total_laps=int(total),
                    source=used, laps=laps, race_control=frames["race_control"],
                    weather=frames["weather"], pits=frames["pits"], results=results, notes=notes)
    race = _trim_to_distance(race)
    if not results.empty:   # don't freeze a race whose cross-check failed; retry next time
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(pickle.dumps(race))
    return race


def _chequered_lap(rc: pd.DataFrame, laps: pd.DataFrame) -> int:
    """Race distance from the chequered flag when the classification is unavailable."""
    if len(rc):
        chq = rc[rc["message"].fillna("").str.upper().str.contains("CHEQUERED FLAG")]
        if len(chq) and pd.notna(chq["lap"].iloc[0]):
            return int(chq["lap"].iloc[0])
    return int(laps["lap"].max())


def _trim_to_distance(race: RaceData) -> RaceData:
    """Drop anything recorded after the race distance (e.g. the winner's cool-down lap)."""
    extra = race.laps["lap"] > race.total_laps
    if extra.any():
        race.laps = race.laps[~extra].reset_index(drop=True)
    return race


def _cross_check(laps: pd.DataFrame, jl: pd.DataFrame, results: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    """Compare lap times against Jolpica and fill laps the primary source is missing (often lap 1)."""
    if jl.empty or results.empty:
        return laps, "Jolpica had no lap data for this race."
    code = dict(zip(results["driver_id"], results["driver"]))
    jl = jl.assign(driver=jl["driver_id"].map(code)).dropna(subset=["driver"])
    m = laps.merge(jl[["driver", "lap", "lap_time_s"]], on=["driver", "lap"], how="left", suffixes=("", "_j"))
    both = m["lap_time_s"].notna() & m["lap_time_s_j"].notna()
    diff = (m.loc[both, "lap_time_s"] - m.loc[both, "lap_time_s_j"]).abs()
    filled = m["lap_time_s"].isna() & m["lap_time_s_j"].notna()
    m.loc[filled, "lap_time_s"] = m.loc[filled, "lap_time_s_j"]
    m["lap_time_from_jolpica"] = filled
    # A lap whose start time is unknown but whose end is known (lap 1) gets it from the end.
    miss_start = m["lap_start"].isna() & m["lap_end"].notna()
    m.loc[miss_start, "lap_start"] = m.loc[miss_start, "lap_end"] - pd.to_timedelta(m.loc[miss_start, "lap_time_s"], unit="s")
    miss_end = m["lap_end"].isna() & m["lap_start"].notna() & m["lap_time_s"].notna()
    m.loc[miss_end, "lap_end"] = m.loc[miss_end, "lap_start"] + pd.to_timedelta(m.loc[miss_end, "lap_time_s"], unit="s")
    agree = float((diff < 0.0015).mean() * 100) if len(diff) else np.nan
    msg = (f"Jolpica cross-check: {int(both.sum())} laps compared, {agree:.1f}% identical to the millisecond, "
           f"max diff {diff.max():.3f} s; {int(filled.sum())} missing lap times filled from Jolpica.")
    return m.drop(columns="lap_time_s_j"), msg
