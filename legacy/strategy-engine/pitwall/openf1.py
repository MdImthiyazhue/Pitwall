"""OpenF1 adapter (live and historical). Maps OpenF1 JSON into the same schema FastF1 produces, so the whole engine works on either source."""
import json
from urllib.parse import urlencode
from urllib.request import urlopen
import numpy as np
import pandas as pd
from .data import prepare_laps

BASE = "https://api.openf1.org/v1"


def _get(ep, **p):
    with urlopen(f"{BASE}/{ep}?{urlencode(p)}", timeout=40) as r:
        return json.load(r)


def build_laps(drivers, laps, stints, pits, positions, control):
    """Pure function over lists of OpenF1 records (unit-testable without network)."""
    name = {d["driver_number"]: d["name_acronym"] for d in drivers}
    team = {d["driver_number"]: d.get("team_name") for d in drivers}
    L = pd.DataFrame(laps).dropna(subset=["lap_number"])
    L["lap_duration"] = pd.to_numeric(L.get("lap_duration"), errors="coerce")
    L = L.sort_values(["driver_number", "lap_number"])
    L["fill"] = L["lap_duration"].fillna(L.groupby("driver_number")["lap_duration"].transform("median"))
    L["cum"] = L.groupby("driver_number")["fill"].cumsum()
    S = pd.DataFrame(stints)
    rows = []
    for r in L.itertuples():
        st = S[(S.driver_number == r.driver_number) & (S.lap_start <= r.lap_number) & (S.lap_end >= r.lap_number)]
        if st.empty:
            continue
        st = st.iloc[0]
        rows.append(dict(DriverNumber=r.driver_number, Driver=name.get(r.driver_number, str(r.driver_number)), Team=team.get(r.driver_number),
                         LapNumber=int(r.lap_number), Stint=int(st.stint_number), Compound=str(st.compound).upper(),
                         TyreLife=float((st.tyre_age_at_start or 0) + r.lap_number - st.lap_start + 1),
                         LapTime=pd.to_timedelta(r.lap_duration, unit="s"), Time=pd.to_timedelta(r.cum, unit="s"),
                         PitOutTime=1.0 if bool(getattr(r, "is_pit_out_lap", False)) else np.nan))
    df = pd.DataFrame(rows)
    pit_in = {(p["driver_number"], p["lap_number"]) for p in pits}
    df["PitInTime"] = [1.0 if (n, l) in pit_in else np.nan for n, l in zip(df["DriverNumber"], df["LapNumber"])]
    status = {}
    for m in control:
        lap = m.get("lap_number")
        if lap is None:
            continue
        txt = (str(m.get("category")) + " " + str(m.get("message")) + " " + str(m.get("flag"))).upper()
        code = "5" if m.get("flag") == "RED" else "6" if "VIRTUAL" in txt else "4" if "SAFETY CAR" in txt and "DEPLOYED" in txt else None
        if code:
            status.setdefault(int(lap), set()).add(code)
    df["TrackStatus"] = df["LapNumber"].map(lambda l: "".join(sorted(status.get(int(l), {"1"}))))
    # positions endpoint is fetched for completeness; per-lap order is derived from elapsed time, which is robust to sampling gaps
    df["Position"] = df.groupby("LapNumber")["Time"].rank()
    df["Position"] = df.groupby("LapNumber")["Time"].rank().astype(float)   # per-lap order by elapsed time (robust)
    df["IsAccurate"] = True; df["Deleted"] = False
    return prepare_laps(df)


def load_openf1(year, country):
    s = [x for x in _get("sessions", year=year, session_name="Race") if country.lower() in (x.get("country_name", "") + x.get("location", "")).lower()][0]
    k = s["session_key"]
    return build_laps(_get("drivers", session_key=k), _get("laps", session_key=k), _get("stints", session_key=k),
                      _get("pit", session_key=k), _get("position", session_key=k), _get("race_control", session_key=k))
