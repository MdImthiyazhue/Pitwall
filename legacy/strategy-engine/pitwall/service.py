"""Rebuild the race state at lap L using only data available then, and recommend a plan."""
import numpy as np
from .config import COMPOUNDS, DEFAULT_PRIORS
from .data import estimate_pit_loss, load_race
from .model import DegModel
from .simulate import evaluate


def _base_pace(df, driver, model, offsets, L):
    g = df[(df["Driver"] == driver) & df["clean"] & (df["LapNumber"] <= L) & (df["LapNumber"] > L - 10)]
    if g.empty:
        g = df[df["clean"] & (df["LapNumber"] <= L)]
    res = g["fuel_corr"] - g["Compound"].map(offsets) - g["Compound"].map({c: model.post[c].mean for c in COMPOUNDS}) * g["TyreLife"]
    return float(res.median())


def _state(df, driver, L):
    r = df[(df["Driver"] == driver) & (df["LapNumber"] == L)].iloc[0]
    hist = df[(df["Driver"] == driver) & (df["LapNumber"] <= L)]
    return r, {"compound": r["Compound"], "age": float(r["TyreLife"]), "stops": int(hist["Stint"].nunique() - 1),
               "used": set(hist["Compound"].dropna())}


def context(df, priors, driver, L):
    """Everything the engines need at lap L, built from laps <= L only."""
    N = int(df["total_laps"].iloc[0])
    seen = df[df["LapNumber"] <= L]
    model = DegModel(priors)
    model.update_laps(seen)
    off = priors["offsets"]
    me, car = _state(df, driver, L)
    laps_now = df[df["LapNumber"] == L].dropna(subset=["Position"]).sort_values("Position")
    pos = int(me["Position"])
    rv_row = laps_now[laps_now["Position"] == (pos - 1 if pos > 1 else pos + 1)]
    rv_row = rv_row.iloc[0] if len(rv_row) else laps_now.iloc[0]
    rv_drv = rv_row["Driver"]
    _, rv = _state(df, rv_drv, L)
    car["base"] = _base_pace(seen, driver, model, off, L)
    rv["base"] = _base_pace(seen, rv_drv, model, off, L)
    gap = float(me["time_s"] - rv_row["time_s"])
    stop_in = None
    if rv["stops"] == 0:
        j = max(1, int(priors["typical_stint"][rv["compound"]] - rv["age"]))
        stop_in = j if L + j <= N - 4 else None
    pit_loss = estimate_pit_loss(seen) if seen["PitInTime"].notna().sum() >= 3 else priors["pit_loss"]
    return dict(N=N, L=L, seen=seen, model=model, off=off, me=me, car=car, rv=rv, rv_drv=rv_drv, gap=gap,
                stop_in=stop_in, pit_loss=pit_loss, pos=pos, driver=driver,
                wear_us=priors.get("driver_wear", {}).get(driver, 1.0), wear_rv=priors.get("driver_wear", {}).get(rv_drv, 1.0))


def recommend_from_df(df, priors, driver, L, objective="position", n=4000):
    c = context(df, priors, driver, L)
    N, seen, model, off, me, car, rv, rv_drv, gap, stop_in, pit_loss, pos = (c[k] for k in
        ("N", "seen", "model", "off", "me", "car", "rv", "rv_drv", "gap", "stop_in", "pit_loss", "pos"))
    plans = evaluate(model, off, pit_loss, N, L, car, rv, gap, stop_in, priors["p_sc"], n=n)
    if plans.empty:
        return {"error": "No legal pit plans remain at this lap."}
    key = ["mean_s"] if objective == "pace" else ["p_beat", "mean_s"]
    plans = plans.sort_values(key, ascending=[True] if objective == "pace" else [False, True]).reset_index(drop=True)
    best = plans.iloc[0]
    cur = car["compound"]
    p = model.post[cur]
    pm, ps = priors["slopes"][cur]
    drift = p.mean - pm
    why = (f"{cur.title()} wear is now estimated at {p.mean:.3f} ± {p.sd:.3f} s/lap (prior {pm:.3f}), "
           + ("so tyres are degrading faster than historical races. " if drift > 0.01 else "so tyres are lasting longer than historical races. " if drift < -0.01 else "in line with history. "))
    if best["pit_lap"] is None or np.isnan(best["pit_lap"]):
        why += "Stopping again costs more than it saves: stay out."
    else:
        pl = int(best["pit_lap"])
        if stop_in:
            why += (f"Rival {rv_drv} is expected to stop around lap {L + stop_in}, so lap {pl} is an "
                    + ("undercut." if pl < L + stop_in else "overcut."))
        why += f" The plan beats the rival in {best['p_beat']*100:.0f}% of {n:,} simulated finishes."
    stint = seen[(seen["Driver"] == driver) & (seen["Stint"] == me["Stint"]) & seen["clean"]]
    fit = []
    if len(stint):
        a0, y0 = stint["TyreLife"].mean(), stint["fuel_corr"].mean()
        fit = [{"lap": int(l), "t": float(y0 + p.mean * (l - L + me["TyreLife"] - a0))}
               for l in range(int(stint["LapNumber"].min()), min(N, L + 8) + 1)]
    series = seen[(seen["Driver"] == driver) & seen["clean"]]
    later = df[(df["Driver"] == driver) & df["PitInTime"].notna() & (df["LapNumber"] > L)]
    return {
        "driver": driver, "lap": L, "total_laps": N, "compound": cur, "tyre_age": car["age"], "position": pos,
        "rival": rv_drv, "gap_s": gap, "pit_loss_s": pit_loss, "objective": objective, "why": why,
        "actual_next_stop": int(later["LapNumber"].min()) if len(later) else None,
        "posterior": {c: {"mean": model.post[c].mean, "sd": model.post[c].sd, "prior_mean": priors["slopes"][c][0],
                          "prior_sd": priors["slopes"][c][1], "laps": model.post[c].n_laps} for c in COMPOUNDS},
        "plans": [{"pit_lap": None if (r.pit_lap is None or np.isnan(r.pit_lap)) else int(r.pit_lap), "compound": r.compound,
                   "p_beat": float(r.p_beat), "p_best": float(r.p_best), "delta_s": float(r.delta_best_s), "sd_s": float(r.sd_s)}
                  for r in plans.head(8).itertuples()],
        "laps": [{"lap": int(r.LapNumber), "t": float(r.fuel_corr), "compound": r.Compound} for r in series.itertuples()],
        "fit": fit,
    }


def recommend(year, gp, driver, lap, objective="position", priors=None):
    df = load_race(int(year), gp)
    return recommend_from_df(df, priors or DEFAULT_PRIORS, driver.upper(), int(lap), objective)
