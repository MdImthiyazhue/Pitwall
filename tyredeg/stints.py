"""Which tyre set a car was on, lap by lap, rebuilt from OpenF1's laps, pit-lane records and stints.

OpenF1's own stint list cannot be used as it is (checked against all 688 stationary stops of 2026):
  * a stint may start on the in-lap, one lap early (Australia);
  * a pass through the pit lane without a tyre change opens a new "stint" whose tyre age simply carries on
    (Monaco, sent through the pit lane under the safety car);
  * the age does not always advance over a suspension;
  * some stops have no stint at all (Kuala Lumpur), and pit records can carry the wrong lap (Australia).

So a new set is recognised from the evidence together: the compound, the starting tyre age and whether the car
stood still in the pit lane. Pitwall and the tyre-strategy engine both use this module, so they always agree.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TYRE_STOP_S = (1.5, 15.0)        # stationary time of a tyre change; longer is repairs, shorter a rolling pass
COLUMNS = ["driver_number", "stint", "compound", "lap_start", "lap_end", "age_start"]


def match_in_laps(pits: pd.DataFrame, laps: pd.DataFrame) -> pd.Series:
    """The in-lap of every pit record, matched by time (OpenF1's own lap number is unreliable in some races).

    pits: driver_number, date.  laps: driver_number, lap, pit_in, lap_end.  Unmatched records get <NA>.
    """
    ins = laps.loc[laps["pit_in"].astype(bool) & laps["lap_end"].notna(), ["driver_number", "lap", "lap_end"]]
    out = []
    for r in pits.itertuples():
        cand = ins[ins["driver_number"] == r.driver_number]
        if cand.empty or pd.isna(r.date):
            out.append(pd.NA)
            continue
        dt = (cand["lap_end"] - r.date).abs()
        out.append(int(cand.loc[dt.idxmin(), "lap"]) if dt.min() < pd.Timedelta(minutes=3) else pd.NA)
    return pd.Series(pd.array(out, dtype="Int64"), index=pits.index)


def _stopped(seconds: float | None) -> bool:
    return seconds is not None and pd.notna(seconds) and seconds >= TYRE_STOP_S[0]


def _same_set(prev: dict, new: dict, visited: bool, stopped: bool) -> bool:
    """Did the car leave the pits on the tyres it came in on? (prev, new: consecutive OpenF1 stints)"""
    if new["compound"] != prev["compound"]:
        return False
    if not visited:
        return True                                   # no pit visit: the feed split one stint in two
    a0, a1 = prev["tyre_age_at_start"], new["tyre_age_at_start"]
    if pd.isna(a0) or pd.isna(a1):
        return not stopped
    ran = prev["lap_end"] - prev["lap_start"] + 1
    if a1 > 0 and abs(a1 - (a0 + ran)) <= 1:
        return True                                   # the age carries on: same set, even after a stop for repairs
    if a1 == 0 and ran > 1:
        return False                                  # the age went back to zero: a fresh set of the same compound
    return not stopped and a0 <= a1 < a0 + ran        # suspension or drive-through where the age was not advanced


def build(laps: pd.DataFrame, stints: pd.DataFrame, stops: dict[tuple[int, int], float] | None = None) -> pd.DataFrame:
    """One row per tyre set: driver_number, stint, compound, lap_start (first lap on the set), lap_end, age_start.

    laps:   driver_number, lap, pit_out (first lap after a pit visit)
    stints: OpenF1 stints (driver_number, lap_start, lap_end, compound, tyre_age_at_start)
    stops:  stationary seconds by (driver_number, in-lap)
    """
    stops = stops or {}
    rows = []
    for dn, L in laps.groupby("driver_number"):
        dn, first, last = int(dn), int(L["lap"].min()), int(L["lap"].max())
        outs = sorted(int(x) for x in L.loc[L["pit_out"].astype(bool) & (L["lap"] > 1), "lap"])
        raw = stints[stints["driver_number"] == dn] if len(stints) else stints
        raw = raw.dropna(subset=["lap_start", "lap_end"]).sort_values("lap_start").to_dict("records") if len(raw) else []
        raw = [r for r in raw if r["lap_start"] <= last]           # a "stint" after the flag is the cool-down lap
        if not raw:
            rows.append((dn, first, "UNKNOWN", 0))
            rows += [(dn, k, "UNKNOWN", 0) for k in outs]
            continue
        cuts = {first: (raw[0]["compound"], raw[0]["tyre_age_at_start"])}
        used = set()
        for prev, new in zip(raw, raw[1:], strict=False):
            start = int(new["lap_start"])
            out = next((k for k in (start + 1, start, start - 1) if k in outs and k not in used), None) \
                if start not in outs else start
            if out is not None:
                used.add(out)
            if not _same_set(prev, new, out is not None, _stopped(stops.get((dn, (out or start) - 1)))):
                cuts[max(out or start, first)] = (new["compound"], new["tyre_age_at_start"])
        for k in outs:                                             # a tyre stop the stint list does not know about
            secs = stops.get((dn, k - 1))
            if k not in used and k not in cuts and _stopped(secs) and secs < TYRE_STOP_S[1]:
                before = max(c for c in cuts if c < k) if any(c < k for c in cuts) else first
                cuts[k] = (cuts[before][0], 0)
        rows += [(dn, k, c, a) for k, (c, a) in cuts.items()]
    out = pd.DataFrame(rows, columns=["driver_number", "lap_start", "compound", "age_start"])
    if out.empty:
        return pd.DataFrame(columns=COLUMNS)
    out = out.sort_values(["driver_number", "lap_start"]).reset_index(drop=True)
    out["compound"] = out["compound"].fillna("UNKNOWN").astype(str).str.upper()
    out["age_start"] = pd.to_numeric(out["age_start"], errors="coerce").fillna(0).astype(int)
    out["stint"] = out.groupby("driver_number").cumcount() + 1
    final = laps.groupby("driver_number")["lap"].max()
    out["lap_end"] = (out.groupby("driver_number")["lap_start"].shift(-1) - 1).fillna(out["driver_number"].map(final)).astype(int)
    return out[COLUMNS]


def attach(laps: pd.DataFrame, sets: pd.DataFrame) -> pd.DataFrame:
    """Add stint, compound, tyre_age (laps on the set, this one included) and fresh_tyre to every lap."""
    out = laps.copy()
    out["stint"], out["compound"], out["tyre_age"], out["fresh_tyre"] = 1, pd.NA, np.nan, pd.NA
    for r in sets.itertuples():
        m = (out["driver_number"] == r.driver_number) & out["lap"].between(r.lap_start, r.lap_end)
        out.loc[m, "stint"] = r.stint
        out.loc[m, "compound"] = r.compound
        out.loc[m, "tyre_age"] = r.age_start + (out.loc[m, "lap"] - r.lap_start) + 1
        out.loc[m, "fresh_tyre"] = r.age_start == 0
    return out
