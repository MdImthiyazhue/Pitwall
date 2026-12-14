"""Learn priors from past races: pooled regression per race, then mean/spread across races."""
import json
import numpy as np
import pandas as pd
from .config import COMPOUNDS, DEFAULT_PRIORS


def fit_race(df):
    """lap_time ~ driver + lap number (track evolution) + compound + compound:tyre_age."""
    d = df[df["clean"]].dropna(subset=["fuel_corr", "TyreLife"])
    X = pd.get_dummies(d["Driver"]).astype(float)
    X["lap"] = d["LapNumber"].astype(float)
    for c in ("SOFT", "HARD"):
        X["off_" + c] = (d["Compound"] == c).astype(float)
    for c in COMPOUNDS:
        X["deg_" + c] = np.where(d["Compound"] == c, d["TyreLife"], 0.0)
    X = X.loc[:, X.abs().sum() > 0]
    beta, *_ = np.linalg.lstsq(X.values, d["fuel_corr"].values, rcond=None)
    b = dict(zip(X.columns, beta))
    st = df[df["clean"]].groupby(["Driver", "Stint", "Compound"])["LapNumber"].count().reset_index()
    return {
        "slopes": {c: b.get("deg_" + c) for c in COMPOUNDS},
        "offsets": {"SOFT": b.get("off_SOFT", np.nan), "MEDIUM": 0.0, "HARD": b.get("off_HARD", np.nan)},
        "stint": {c: float(st.loc[st["Compound"] == c, "LapNumber"].median()) if (st["Compound"] == c).any() else np.nan for c in COMPOUNDS},
    }


def build_priors(frames):
    fits = [fit_race(f) for f in frames]
    pri = json.loads(json.dumps(DEFAULT_PRIORS))
    for c in COMPOUNDS:
        s = np.array([f["slopes"][c] for f in fits if f["slopes"][c] is not None and 0 < f["slopes"][c] < 0.4], float)
        if len(s) >= 2:
            pri["slopes"][c] = [float(s.mean()), float(max(s.std(ddof=1), 0.01))]
        o = np.array([f["offsets"][c] for f in fits], float)
        if np.isfinite(o).any():
            pri["offsets"][c] = float(np.nanmean(o))
        t = np.array([f["stint"][c] for f in fits], float)
        if np.isfinite(t).any():
            pri["typical_stint"][c] = float(np.nanmedian(t) * 1.6)  # clean laps undercount stint length
    pri["hazards"] = estimate_hazards(frames)
    return pri


def save(pri, path):
    json.dump(pri, open(path, "w"), indent=2)


def load(path=None):
    try:
        return json.load(open(path))
    except Exception:
        return DEFAULT_PRIORS


def estimate_hazards(frames):
    """Per-lap rate of new SC / VSC / red-flag episodes, counted from FastF1 TrackStatus."""
    ev = {"safety_car": 0, "vsc": 0, "red_flag": 0}; laps = 0
    for df in frames:
        ts = df.groupby("LapNumber")["TrackStatus"].agg(lambda s: "".join(map(str, s.dropna())))
        laps += len(ts)
        for k, codes in (("safety_car", "4"), ("vsc", "67"), ("red_flag", "5")):
            on = ts.apply(lambda x: any(c in x for c in codes)).values
            ev[k] += int(((on[1:] & ~on[:-1]).sum()) + on[0])
    return {k: max(v / max(laps, 1), 0.0005) for k, v in ev.items()}
