"""Run the analysis over a whole season and compare circuits."""
from __future__ import annotations

import logging
import os
import traceback
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from .analysis import analyse_race
from .config import DRY_COMPOUNDS, REPORT_DIR
from .loader import load_race
from .report import build_report, scorecard
from .sources.fastf1_source import schedule

log = logging.getLogger(__name__)


def _one_race(year: int, rnd: int, source: str, reports: bool) -> dict:
    """One race, in its own process: season summary row, scorecard and (optionally) its HTML report."""
    try:
        a = analyse_race(load_race(year, rnd, source=source), sensitivity=reports)
        return {"race": race_summary(a), "card": scorecard(a).assign(round=a.race.round, event=a.race.event),
                "path": build_report(a) if reports else None}
    except Exception as exc:  # noqa: BLE001 - one bad race must not stop the season
        log.debug(traceback.format_exc())
        return {"error": f"{type(exc).__name__}: {exc}"}


def run_season(year: int, rounds: list[int] | None = None, reports: bool = True, source: str = "auto",
               workers: int | None = None) -> dict:
    sched = schedule(year)
    sched = sched[sched["date"] < pd.Timestamp.now(tz="UTC").tz_localize(None)]
    if rounds:
        sched = sched[sched["round"].isin(rounds)]
    races, cards, failures = [], [], []
    workers = workers or max(1, min(6, (os.cpu_count() or 2) - 2))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [(ev, pool.submit(_one_race, year, int(ev["round"]), source, reports)) for _, ev in sched.iterrows()]
        for ev, job in jobs:                                    # collected in calendar order
            label, r = f"{year} R{ev['round']:02d} {ev['event']}", job.result()
            if "error" in r:
                failures.append({"round": int(ev["round"]), "event": ev["event"], "error": r["error"]})
                print(f"{label}: FAILED {r['error']}", flush=True)
                continue
            races.append(r["race"])
            cards.append(r["card"])
            print(f"{label}: ok" + (f" -> {r['path']}" if r["path"] else ""), flush=True)
    out = {"races": pd.DataFrame(races), "scorecards": pd.concat(cards, ignore_index=True) if cards else pd.DataFrame(),
           "failures": pd.DataFrame(failures)}
    REPORT_DIR.mkdir(exist_ok=True)
    for k, df in out.items():
        path = REPORT_DIR / f"season_{year}_{k}.csv"
        if len(df):
            df.to_csv(path, index=False)
        elif not rounds:
            path.unlink(missing_ok=True)   # don't leave a stale file from an earlier full run
    if len(out["races"]) and len(out["scorecards"]):
        from .season_report import build_season_report
        out["report"] = build_season_report(year, out["races"], out["scorecards"])
        print(f"Season report -> {out['report']}", flush=True)
    return out


def race_summary(a) -> dict:
    m, L = a.model, a.laps
    st = a.stints
    fin = st.groupby("driver").filter(lambda g: g["lap_to"].max() >= a.race.total_laps - 1)
    stops = fin.groupby("driver")["stint"].max() - 1
    green = a.stops.attrs.get("green_median_loss_s", np.nan) if len(a.stops) else np.nan
    row = {
        "round": a.race.round, "event": a.race.event, "laps": a.race.total_laps, "source": a.race.source,
        "track_temp_c": float(L["track_temp_c"].mean()), "track_temp_range_c": float(L["track_temp_c"].max() - L["track_temp_c"].min()),
        "wet_laps_share": float(L["wet"].mean()), "clean_laps": int(L["clean"].sum()), "all_laps": len(L),
        "sc_periods": sum(p.kind == "safety_car" for p in a.periods), "vsc_periods": sum(p.kind == "vsc" for p in a.periods),
        "red_flags": sum(p.kind == "red_flag" for p in a.periods),
        "green_pit_loss_s": green, "median_stops": float(stops.median()) if len(stops) else np.nan,
        "one_stop_share": float((stops == 1).mean()) if len(stops) else np.nan,
        "fuel_progress_s_per_lap": a.fuel.s_per_lap, "fuel_method": a.fuel.method,
        "traffic_close_s": m.traffic.get("close", (np.nan,))[0], "traffic_dirty_s": m.traffic.get("dirty_air", (np.nan,))[0],
        "residual_sd_s": m.residual_sd,
    }
    for c in DRY_COMPOUNDS:
        s, se = m.slopes.get(c, (np.nan, np.nan))
        row[f"{c.lower()}_wear"] = s
        row[f"{c.lower()}_wear_se"] = se
        row[f"{c.lower()}_offset"] = m.offsets.get(c, (np.nan, np.nan))[0] if c in m.slopes else np.nan
        row[f"{c.lower()}_laps"] = int((L["clean"] & (L["compound"] == c)).sum())
    return row
