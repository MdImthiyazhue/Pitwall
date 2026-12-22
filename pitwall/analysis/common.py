"""Helpers shared by the analyses: who to show, neutralised laps, lap-end crossing times."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.session import Session


def neutralised_laps(ses: Session) -> pd.DataFrame:
    """(driver_number, lap) pairs that overlapped a SC / VSC / red flag, and the periods themselves."""
    from tyredeg.cleaning import neutralisation_periods
    rc = ses.race_control.copy()
    for c in ("scope", "sector", "flag", "message"):
        if c not in rc:
            rc[c] = np.nan
    periods = [p for p in neutralisation_periods(rc) if p.kind in ("safety_car", "vsc", "red_flag")]
    L = ses.laps
    hit = pd.Series(False, index=L.index)
    for p in periods:
        hit |= (L["lap_start"] < p.end) & (L["lap_end"].fillna(L["lap_start"]) > p.start)
    return L.assign(neutralised=hit), periods


def crossing_times(ses: Session) -> pd.DataFrame:
    """Time each car crossed the line at the end of each lap (lap end, or the next lap's start)."""
    L = ses.laps[["driver_number", "code", "lap", "lap_start", "lap_end"]].copy()
    nxt = L.groupby("driver_number")["lap_start"].shift(-1)
    L["cross"] = L["lap_end"].fillna(nxt)
    return L.dropna(subset=["cross"])


def positions_by_lap(ses: Session) -> pd.DataFrame:
    """Running order at the end of every lap (lap 0 = starting grid when known)."""
    C = crossing_times(ses)
    C = C.sort_values(["lap", "cross"])
    C["position"] = C.groupby("lap").cumcount() + 1
    out = C[["driver_number", "code", "lap", "position", "cross"]]
    g = ses.grid
    if len(g):
        g0 = g.assign(lap=0, code=g["driver_number"].map(ses.code), position=g["grid"], cross=pd.NaT)
        out = pd.concat([g0[out.columns], out], ignore_index=True)
    return out


def gaps_to_leader(ses: Session) -> pd.DataFrame:
    C = crossing_times(ses)
    lead = C.groupby("lap")["cross"].min()
    C["gap"] = (C["cross"] - C["lap"].map(lead)).dt.total_seconds()
    return C


def clean_race_laps(ses: Session, slow_factor: float = 1.07) -> pd.DataFrame:
    """Laps fit for pace comparison: no pit in/out, no lap 1, no neutralisation, not abnormally slow."""
    L, _ = neutralised_laps(ses)
    L = L.dropna(subset=["lap_time_s"])
    ok = ~L["pit_in"] & ~L["pit_out"] & (L["lap"] > 1) & ~L["neutralised"]
    L = L[ok]
    med = L.groupby("driver_number")["lap_time_s"].transform("median")
    return L[L["lap_time_s"] <= med * slow_factor]


def pick_drivers(ses: Session, wanted: list[str] | None, default_n: int = 10) -> list[str]:
    codes = ses.finishing_order()
    if wanted:
        return [d for d in wanted if d in set(ses.drivers["code"])]
    return codes[:default_n]


def lap_at(ses: Session, driver: str | int, when: pd.Timestamp) -> int | None:
    """The lap a driver (code or car number) was on at a moment in time."""
    L = ses.laps[ses.laps["code" if isinstance(driver, str) else "driver_number"] == driver].dropna(subset=["lap_start"])
    end = L["lap_end"].fillna(L["lap_start"] + pd.Timedelta(minutes=3))
    hit = L[(L["lap_start"] <= when) & (end >= when)]
    return int(hit["lap"].iat[0]) if len(hit) else None
