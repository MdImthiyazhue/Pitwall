"""Driver index (racecraft-index idea): transparent per-driver pace delta, tyre-wear ratio and places gained.
wear_ratio > 1 means the driver wears tyres faster than the field; used to scale sampled wear for that car."""
import numpy as np
import pandas as pd

K_SHRINK = 150  # pseudo-laps pulling the ratio toward 1 when a driver has little data


def _slope(a, y):
    sxx = ((a - a.mean()) ** 2).sum()
    return ((a - a.mean()) * (y - y.mean())).sum() / sxx if sxx > 0 else np.nan


def race_index(df, season=None, gp=None):
    d = df[df["clean"]]
    stints = []
    for (drv, st), g in d.groupby(["Driver", "Stint"]):
        if len(g) >= 6:
            stints.append((drv, g["Compound"].iloc[0], len(g), _slope(g["TyreLife"].values, g["fuel_corr"].values)))
    s = pd.DataFrame(stints, columns=["Driver", "Compound", "n", "slope"]).dropna()
    s = s[(s["slope"] > 0.005) & (s["slope"] < 0.4)]
    pooled = s.groupby("Compound")["slope"].median()
    s["ratio"] = (s["slope"] / s["Compound"].map(pooled)).clip(0.4, 2.5)
    wear = s.groupby("Driver").apply(lambda g: np.average(g["ratio"], weights=g["n"]), include_groups=False)
    off = d.groupby("Compound")["fuel_corr"].median()
    d = d.assign(res=d["fuel_corr"] - d["Compound"].map(off))
    pace = d.groupby("Driver")["res"].median() - d["res"].median()
    first = df[df["LapNumber"] == 1].set_index("Driver")["Position"]
    last = df[df["LapNumber"] == df["total_laps"].iloc[0]].set_index("Driver")["Position"]
    out = pd.DataFrame({"pace_delta_s": pace, "wear_ratio": wear, "places_gained": first - last, "n_laps": d.groupby("Driver").size()})
    out["season"], out["gp"] = season, gp
    return out.reset_index().rename(columns={"index": "Driver"})


def shrunk_wear(table):
    """Combine all races for each driver, weighted by laps and shrunk toward 1."""
    t = table.dropna(subset=["wear_ratio"])
    g = t.groupby("Driver").apply(lambda x: (np.sum(x["wear_ratio"] * x["n_laps"]) + K_SHRINK) / (x["n_laps"].sum() + K_SHRINK), include_groups=False)
    return g.to_dict()
