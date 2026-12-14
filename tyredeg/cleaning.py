"""Decide which laps can tell us anything about tyres, and record *why* the others can't.

A slow lap is only evidence of tyre degradation once everything else that makes
a lap slow has been ruled out or measured: neutralisations, yellow flags, pit
laps, cold tyres, lapping traffic, following another car, rain, deleted laps,
driver mistakes. Every excluded lap keeps a reason so the exclusions can be
audited in the report.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import CLEANING, DRY_COMPOUNDS, CleaningConfig
from .schema import RaceData

# Order matters: the first matching reason is the one reported.
EXCLUSION_ORDER = [
    "no_time", "opening_laps", "pit_in", "pit_out", "red_flag", "safety_car", "vsc", "post_neutralisation",
    "double_yellow", "wet", "deleted", "blue_flag", "tyre_warmup", "slow_lap", "stint_outlier",
]


@dataclass
class Period:
    kind: str
    start: pd.Timestamp
    end: pd.Timestamp
    sector: float | None = None


def neutralisation_periods(rc: pd.DataFrame) -> list[Period]:
    """SC, VSC, red flag and yellow-flag windows from race control messages."""
    if rc.empty:
        return []
    rc = rc.sort_values("date").reset_index(drop=True)
    msg = rc["message"].fillna("").str.upper()
    flag = rc["flag"].fillna("").str.upper()
    green = rc.loc[flag.isin(["GREEN"]) | msg.str.contains("TRACK CLEAR"), "date"]
    out: list[Period] = []

    def next_after(t, series, default):
        s = series[series > t]
        return s.iloc[0] if len(s) else default

    race_end = rc["date"].max() + pd.Timedelta(minutes=5)
    is_vsc_dep = msg.str.contains(r"\bVSC DEPLOYED|VIRTUAL SAFETY CAR DEPLOYED")
    is_vsc_end = msg.str.contains(r"\bVSC ENDING|VIRTUAL SAFETY CAR ENDING")
    is_sc_dep = msg.str.contains("SAFETY CAR DEPLOYED") & ~is_vsc_dep
    is_sc_in = msg.str.contains("SAFETY CAR IN THIS LAP") & ~msg.str.contains("VIRTUAL")
    for t in rc.loc[is_vsc_dep, "date"]:
        end = next_after(t, rc.loc[is_vsc_end, "date"], race_end)
        out.append(Period("vsc", t, end + pd.Timedelta(seconds=20)))
    # A red flag is sometimes only in the message text (flag column empty).
    # Anchored: "CHEQUERED FLAG" and stewards' notes about a "RED FLAG INFRINGEMENT" must not match.
    is_red = flag.eq("RED") | msg.str.match(r"\s*RED FLAG")
    red_times = rc.loc[is_red, "date"]
    # The race resumes with a session restart (standing or rolling start) or a green.
    resume = rc.loc[msg.str.contains(r"SESSION STARTED|STANDING START|ROLLING START")
                    | flag.eq("GREEN"), "date"]
    for t in rc.loc[is_sc_dep, "date"]:
        sc_in = next_after(t, rc.loc[is_sc_in, "date"], None)
        if sc_in is not None:
            end = next_after(sc_in, green, sc_in + pd.Timedelta(seconds=150))
        else:
            end = next_after(t, green, race_end)
        # A red flag ends the safety-car period; the red flag period takes over.
        end = min(end, next_after(t, red_times, end))
        out.append(Period("safety_car", t, end))
    for t in red_times:
        out.append(Period("red_flag", t, next_after(t, resume, race_end)))
    clear = flag.eq("CLEAR")
    for i in rc.index[flag.isin(["YELLOW", "DOUBLE YELLOW"])]:
        r = rc.loc[i]
        same = clear & (rc["date"] > r["date"])
        if str(r["scope"]).lower() == "sector" and pd.notna(r["sector"]):
            same &= rc["sector"] == r["sector"]
        ends = rc.loc[same, "date"]
        end = ends.iloc[0] if len(ends) else r["date"] + pd.Timedelta(seconds=90)
        kind = "double_yellow" if r["flag"] == "DOUBLE YELLOW" else "yellow"
        out.append(Period(kind, r["date"], end, r["sector"]))
    return out


def _overlaps(laps: pd.DataFrame, periods: list[Period]) -> pd.Series:
    hit = pd.Series(False, index=laps.index)
    for p in periods:
        hit |= (laps["lap_start"] < p.end) & (laps["lap_end"] > p.start)
    return hit


def gap_to_car_ahead(laps: pd.DataFrame) -> pd.Series:
    """Time gap to whichever car crossed the timing line just before, on any lap.

    That car is the one physically ahead on the road, including backmarkers and
    leaders lapping you. The gap for a lap is the mean of the gaps at the start
    and at the end of the lap.
    """
    x = laps.dropna(subset=["lap_end"]).sort_values("lap_end")
    gap_end = x["lap_end"].diff().dt.total_seconds()
    g = pd.Series(gap_end.values, index=x.index).reindex(laps.index)
    prev = laps.assign(g=g).sort_values(["driver", "lap"]).groupby("driver")["g"].shift(1)
    return pd.concat([g, prev.reindex(laps.index)], axis=1).mean(axis=1)


def _driver_window_flags(laps: pd.DataFrame, rc: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Blue flags shown to a driver during a lap, and laps deleted by race control."""
    blue = pd.Series(False, index=laps.index)
    deleted = laps["deleted"].astype(bool).copy()
    if rc.empty:
        return blue, deleted
    b = rc[rc["flag"].fillna("").str.upper().eq("BLUE") & rc["driver_number"].notna()]
    for dn, g in b.groupby("driver_number"):
        idx = laps.index[laps["driver_number"] == int(dn)]
        sub = laps.loc[idx]
        for t in g["date"]:
            in_lap = ((sub["lap_start"] <= t) & (sub["lap_end"] >= t)).fillna(False)
            blue.loc[sub.index[in_lap.to_numpy(bool)]] = True
    pat = re.compile(r"CAR (\d+).*?DELETED.*?LAP (\d+)")
    for m in rc["message"].dropna().str.upper():
        hit = pat.search(m)
        if hit and "REINSTATED" not in m:
            deleted |= (laps["driver_number"] == int(hit.group(1))) & (laps["lap"] == int(hit.group(2)))
    return blue, deleted


def _attach_weather(laps: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    cols = ["air_temp_c", "track_temp_c", "humidity", "rainfall", "wind_speed"]
    if weather.empty:
        return laps.assign(**{c: np.nan for c in cols})
    mid = laps["lap_start"] + (laps["lap_end"] - laps["lap_start"]) / 2
    w = weather.dropna(subset=["date"]).sort_values("date")
    t = laps.assign(_mid=mid)
    has = t["_mid"].notna()
    joined = pd.merge_asof(t.loc[has, ["_mid"]].reset_index().sort_values("_mid"), w[["date"] + cols],
                           left_on="_mid", right_on="date", direction="nearest").set_index("index")
    for c in cols:
        laps[c] = joined[c].reindex(laps.index)
    return laps


def flag_laps(race: RaceData, cfg: CleaningConfig = CLEANING) -> pd.DataFrame:
    """Per-lap context and exclusion flags. Fuel correction and outlier tests come later."""
    L = race.laps.copy()
    periods = neutralisation_periods(race.race_control)
    by = lambda k: [p for p in periods if p.kind == k]  # noqa: E731
    for k in ("safety_car", "vsc", "red_flag", "double_yellow", "yellow"):
        L[k] = _overlaps(L, by(k))
    L["neutralised"] = L[["safety_car", "vsc", "red_flag"]].any(axis=1)

    # The first laps after a neutralisation ends (cold tyres and brakes, bunched field).
    ends = [p.end for p in periods if p.kind in ("safety_car", "vsc", "red_flag")]
    L["post_neutralisation"] = False
    for end in ends:
        after = L[(L["lap_start"] >= end - pd.Timedelta(seconds=5))]
        first = after.sort_values("lap").groupby("driver").head(cfg.laps_after_neutralisation)
        L.loc[first.index, "post_neutralisation"] = True
    L["post_neutralisation"] &= ~L["neutralised"]

    L["blue_flag"], L["deleted"] = _driver_window_flags(L, race.race_control)
    L = _attach_weather(L, race.weather)
    L["wet"] = ~L["compound"].isin(DRY_COMPOUNDS) | (L["rainfall"].fillna(0) > 0)
    L["gap_ahead_s"] = gap_to_car_ahead(L)
    L["traffic"] = pd.cut(L["gap_ahead_s"].fillna(99), [-1, cfg.close_follow_s, cfg.dirty_air_s, np.inf],
                          labels=["close", "dirty_air", "clear"]).astype(str)
    stint_lap = L.groupby(["driver", "stint"])["lap"].rank(method="first")
    L["stint_lap"] = stint_lap
    # Out-lap is stint_lap 1 (or lap 1); warm-up covers the next `warmup_laps` laps on that set.
    L["tyre_warmup"] = (stint_lap > 1) & (stint_lap <= 1 + cfg.warmup_laps) & (L["lap"] > 1 + cfg.warmup_laps)
    L["opening_laps"] = L["lap"] <= cfg.opening_laps
    L["no_time"] = L["lap_time_s"].isna()
    L.attrs["periods"] = periods
    return L


def finalise_clean(L: pd.DataFrame, cfg: CleaningConfig = CLEANING) -> pd.DataFrame:
    """Add mistake/outlier flags on fuel-corrected time and choose one exclusion reason per lap."""
    base = ~L[[c for c in EXCLUSION_ORDER if c in L and c not in ("slow_lap", "stint_outlier")]].any(axis=1)
    med = L["fc_time_s"].where(base).groupby(L["driver"]).transform("median")
    L["slow_lap"] = (L["fc_time_s"] > med + cfg.slow_lap_s).fillna(False).astype(bool)
    ok = base & ~L["slow_lap"]
    stint_key = L["stint"].astype("float").fillna(-1).to_numpy()
    grp = L["fc_time_s"].where(ok).astype(float).groupby([L["driver"].to_numpy(), stint_key])
    centre = grp.transform("median").astype(float)
    mad = (L["fc_time_s"].astype(float) - centre).abs().where(ok).groupby(
        [L["driver"].to_numpy(), stint_key]).transform("median").astype(float).clip(lower=0.08)
    far = ((L["fc_time_s"] - centre).abs() > cfg.outlier_mad * 1.4826 * mad).fillna(False).astype(bool)
    L["stint_outlier"] = ok & far
    reason = pd.Series("", index=L.index, dtype=object)
    for r in reversed(EXCLUSION_ORDER):
        if r in L:
            reason = reason.mask(L[r].fillna(False).astype(bool), r)
    L["exclude_reason"] = reason.replace("", "clean")
    L["clean"] = L["exclude_reason"].eq("clean")
    L["clean_free_air"] = L["clean"] & L["traffic"].eq("clear")
    return L
