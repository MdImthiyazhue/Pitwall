"""Load real races with FastF1 and turn raw laps into model-ready data."""
from functools import lru_cache
from pathlib import Path
import numpy as np
import pandas as pd
from .config import COMPOUNDS, FUEL_S_PER_LAP, DEFAULT_PRIORS


def enable_cache(path="cache"):
    import fastf1
    Path(path).mkdir(exist_ok=True)
    fastf1.Cache.enable_cache(path)


@lru_cache(maxsize=16)
def load_race(year, gp):
    import fastf1
    enable_cache()
    session = fastf1.get_session(year, gp, "R")
    session.load(laps=True, telemetry=False, weather=False, messages=False)
    return prepare_laps(session.laps)


def prepare_laps(laps):
    """Add fuel-corrected time, a clean-lap flag and cumulative race time."""
    df = pd.DataFrame(laps).copy()
    df["lap_s"] = df["LapTime"].dt.total_seconds()
    df["time_s"] = df["Time"].dt.total_seconds()
    n = int(df["LapNumber"].max())
    df["total_laps"] = n
    df["fuel_corr"] = df["lap_s"] - FUEL_S_PER_LAP * (n - df["LapNumber"])
    df["pit"] = df["PitInTime"].notna() | df["PitOutTime"].notna()
    ok = (df["TrackStatus"].astype(str) == "1") & ~df["pit"] & df["lap_s"].notna()
    ok &= df["Compound"].isin(COMPOUNDS) & df["TyreLife"].notna()
    if "IsAccurate" in df:
        ok &= df["IsAccurate"].fillna(False).astype(bool)
    if "Deleted" in df:
        ok &= ~df["Deleted"].fillna(False).astype(bool)
    med = df["fuel_corr"].where(ok).groupby(df["Driver"]).transform("median")
    df["clean"] = ok & (df["fuel_corr"] < med + 4.0)   # drop traffic/mistake outliers
    return df


def estimate_pit_loss(df):
    """Median (in-lap + out-lap) minus two reference laps, from stops under green flags."""
    losses = []
    for _, g in df.sort_values("LapNumber").groupby("Driver"):
        ref = g.loc[g["clean"], "fuel_corr"].median()
        rows = g.reset_index(drop=True)
        for i in range(len(rows) - 1):
            a, b = rows.iloc[i], rows.iloc[i + 1]
            if pd.notna(a["PitInTime"]) and pd.notna(b["PitOutTime"]) and str(a["TrackStatus"]) == "1" and str(b["TrackStatus"]) == "1":
                if pd.notna(a["fuel_corr"]) and pd.notna(b["fuel_corr"]):
                    losses.append(a["fuel_corr"] + b["fuel_corr"] - 2 * ref)
    losses = [x for x in losses if 10 < x < 40]
    return float(np.median(losses)) if losses else DEFAULT_PRIORS["pit_loss"]
