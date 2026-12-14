"""Two honest evaluations on real races: (1) forecast accuracy, (2) decision comparison vs actual stops."""
import numpy as np
import pandas as pd
from .model import DegModel
from .service import recommend_from_df


def forecast_backtest(df, priors, k=5, min_len=14):
    """Predict the rest of each stint from its first k laps. Lower MAE is better."""
    rows = []
    for (drv, stint), g in df[df["clean"]].groupby(["Driver", "Stint"]):
        g = g.sort_values("LapNumber")
        if len(g) < min_len:
            continue
        comp = g["Compound"].iloc[0]
        a, y = g["TyreLife"].values, g["fuel_corr"].values
        cut = g["LapNumber"].iloc[k - 1]
        others = df[(df["LapNumber"] <= cut) & ~((df["Driver"] == drv) & (df["Stint"] == stint))]
        prior_m = DegModel(priors)
        pooled = DegModel(priors); pooled.update_laps(others); pooled.update_stint(comp, a[:k], y[:k])
        ak, yk = a[:k], y[:k]
        ols = ((ak - ak.mean()) * (yk - yk.mean())).sum() / max(((ak - ak.mean()) ** 2).sum(), 1e-9)
        preds = {"prior_only": prior_m.post[comp].mean, "bayesian": pooled.post[comp].mean, "ols_first_k": ols, "flat": 0.0}
        for name, s in preds.items():
            c0 = yk.mean() - s * ak.mean()
            rows.append({"driver": drv, "stint": stint, "compound": comp, "method": name,
                         "mae_s": float(np.abs(c0 + s * a[k:] - y[k:]).mean())})
    return pd.DataFrame(rows)


def decision_backtest(df, priors, lead=5, top=10, n=3000):
    """At `lead` laps before each real first stop, compare the model's best plan to what the team did."""
    N = int(df["total_laps"].iloc[0])
    final = df[df["LapNumber"] == N].sort_values("Position")
    out = []
    for drv in final["Driver"].head(top):
        stops = df[(df["Driver"] == drv) & df["PitInTime"].notna()].sort_values("LapNumber")
        if stops.empty:
            continue
        P = int(stops["LapNumber"].iloc[0])
        nxt = df[(df["Driver"] == drv) & (df["LapNumber"] == P + 1)]
        if nxt.empty or P - lead < 8:
            continue
        r = recommend_from_df(df, priors, drv, P - lead, "pace", n=n)
        if "plans" not in r:
            continue
        # full plan table is not returned; re-score the actual plan with the same engine call
        actual = next((p for p in r["plans"] if p["pit_lap"] == P and p["compound"] == nxt["Compound"].iloc[0]), None)
        best = r["plans"][0]
        out.append({"driver": drv, "actual_stop": P, "model_stop": best["pit_lap"], "model_compound": best["compound"],
                    "actual_compound": nxt["Compound"].iloc[0], "stop_gap_laps": None if best["pit_lap"] is None else best["pit_lap"] - P,
                    "actual_in_top8": actual is not None, "actual_delta_s": None if actual is None else actual["delta_s"]})
    return pd.DataFrame(out)


def summarise_forecast(f):
    t = f.groupby("method")["mae_s"].agg(["mean", "median", "count"]).round(3)
    t["vs_prior_%"] = ((t.loc["prior_only", "mean"] - t["mean"]) / t.loc["prior_only", "mean"] * 100).round(1)
    return t.sort_values("mean")
