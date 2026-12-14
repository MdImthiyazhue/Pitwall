"""Why did a strategy cost a driver time?

Three complementary answers:

* ``pit_stop_losses``: the real cost of every stop, measured against the cars that did
  *not* stop on those laps. A stop under a VSC/SC then shows up as cheap automatically,
  because the cars staying out were slow too.
* ``gap_decomposition``: the exact lap-by-lap gap between two drivers, split into start,
  pit stops, neutralisations and racing laps; racing laps are further split by the race
  model into base pace, tyre age, compound, traffic and an unexplained residual. The parts
  add up to the real gap.
* ``counterfactual``: every legal one- and two-stop plan for a driver, priced with that
  driver's pace and the race's tyre model, against the plan they actually ran. Sampling
  the wear and compound estimates gives an uncertainty band on the 'strategy cost'.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DRY_COMPOUNDS, MODEL
from .models import RaceModel


# --------------------------------------------------------------------------- pit stops
def _progress_functions(L: pd.DataFrame) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Per driver: (clock times in s, laps completed) at every timing-line crossing, race start included."""
    out = {}
    epoch = L["lap_start"].min()
    for d, g in L.dropna(subset=["lap_end"]).sort_values("lap").groupby("driver"):
        first = g.iloc[0]
        t = [(first["lap_start"] - epoch).total_seconds()] if pd.notna(first["lap_start"]) else []
        n = [float(first["lap"]) - 1] if t else []
        t += list((g["lap_end"] - epoch).dt.total_seconds())
        n += list(g["lap"].astype(float))
        out[d] = (np.asarray(t), np.asarray(n))
    out["_epoch"] = epoch
    return out


def pit_stop_losses(L: pd.DataFrame, pits: pd.DataFrame) -> pd.DataFrame:
    """Time lost per stop, measured on the clock against cars that did not stop.

    For a stop with in-lap L, the stopping car needs E seconds from the start of lap L to the end
    of lap L+1. For every car that did not pit in that window, we take how long *it* needed to
    cover two laps starting at the same clock instant (interpolating its line crossings). The
    difference, corrected for the two cars' normal pace, is the stop's cost.

    Clock alignment matters under VSC/SC: a neutralisation reaches cars on different lap
    numbers depending on where they are, but at the same moment for everyone.
    """
    prog = _progress_functions(L)
    epoch = prog.pop("_epoch")
    pace = L[L["clean"]].groupby("driver")["fc_time_s"].median()
    field_pace = pace.median()
    pit_laps = L[L["pit_in"] | L["pit_out"]].groupby("driver")["lap"].apply(set).to_dict()
    num = dict(zip(L["driver"], L["driver_number"]))
    by_key = L.set_index(["driver", "lap"])
    rows = []
    for _, r in L[L["pit_in"]].iterrows():
        d, lap = r["driver"], int(r["lap"])
        if (d, lap + 1) not in by_key.index or pd.isna(r["lap_start"]):
            continue
        nxt = by_key.loc[(d, lap + 1)]
        if pd.isna(nxt["lap_end"]) or nxt["stint"] == r["stint"]:
            continue   # no lap time, or a drive-through with no tyre change: not a stop
        t_s = (r["lap_start"] - epoch).total_seconds()
        e_p = (nxt["lap_end"] - r["lap_start"]).total_seconds()
        refs = []
        for o, (tt, nn) in prog.items():
            if o == d or len(tt) < 3 or not (tt[0] <= t_s <= tt[-1]):
                continue
            p0 = float(np.interp(t_s, tt, nn))
            if p0 + 2 > nn[-1]:
                continue
            laps_used = set(range(int(np.floor(p0)) + 1, int(np.ceil(p0 + 2)) + 1))
            if laps_used & pit_laps.get(o, set()):
                continue
            refs.append((float(np.interp(p0 + 2, nn, tt)) - t_s, pace.get(o, field_pace)))
        if len(refs) < 2:
            continue
        ref_t = np.median([x[0] for x in refs])
        ref_pace = np.median([x[1] for x in refs])
        # Correct for normal pace, so a slow car is not 'charged' for being slow.
        loss = e_p - ref_t - 2 * (pace.get(d, field_pace) - ref_pace)
        lane = pits.loc[(pits["driver_number"] == num.get(d)) & (pits["lap"] == lap)] if not pits.empty else pits
        status = ("SC" if r["safety_car"] or nxt["safety_car"] else "VSC" if r["vsc"] or nxt["vsc"]
                  else "Red" if r["red_flag"] or nxt["red_flag"] else "Green")
        rows.append({
            "driver": d, "team": r["team"], "in_lap": lap, "status": status,
            "from_compound": r["compound"], "to_compound": nxt["compound"],
            "tyre_age_out": r["tyre_age"],
            "pit_lane_s": float(lane["pit_lane_s"].iat[0]) if len(lane) and pd.notna(lane["pit_lane_s"].iat[0]) else np.nan,
            "stationary_s": float(lane["stop_s"].iat[0]) if len(lane) and pd.notna(lane["stop_s"].iat[0]) else np.nan,
            "loss_s": float(loss), "ref_cars": len(refs),
            "position_before": r["position"], "position_after": nxt["position"],
        })
    s = pd.DataFrame(rows)
    if s.empty:
        return s
    # Garage repairs and retirements are not strategy: keep them visible but out of the medians.
    long = (s["loss_s"] > 60) | (s["pit_lane_s"] > 45)
    s.loc[long, "status"] = "Repair / long stop"
    green = s.loc[s["status"] == "Green", "loss_s"]
    normal_lane = pits.loc[pits["stop_s"].between(1.5, 6.0), "pit_lane_s"] if not pits.empty else pd.Series(dtype=float)
    if len(green) >= 3:
        s.attrs["green_median_loss_s"] = float(green.median())
        s.attrs["green_loss_note"] = f"Median of {len(green)} green-flag stops measured against cars that stayed out."
    elif normal_lane.notna().sum() >= 3:
        # Too few green stops to measure (e.g. the whole field pitted under one safety car). Across
        # 2026 the measured loss sits within a few seconds of pit-lane time (median gap ~0 s), so
        # use the median pit-lane time of normal stops and say so.
        s.attrs["green_median_loss_s"] = float(normal_lane.median())
        s.attrs["green_loss_note"] = (f"Only {len(green)} green-flag stop(s) could be measured; green-flag loss "
                                      f"estimated from the median pit-lane time of {normal_lane.notna().sum()} "
                                      "normal stops (typically within ±4 s of the measured loss).")
    else:
        s.attrs["green_median_loss_s"] = float(green.median()) if len(green) else float(s["loss_s"].median())
        s.attrs["green_loss_note"] = "Few stops measured; green-flag loss is rough."
    s["vs_green_median_s"] = s["loss_s"] - s.attrs["green_median_loss_s"]
    return s.sort_values(["in_lap", "driver"]).reset_index(drop=True)


def neutralisation_aware_pit_cost(L: pd.DataFrame, stops: pd.DataFrame, total_laps: int,
                                  green_loss: float) -> dict[int, float]:
    """Cost of pitting at the end of each lap, given the neutralisations that really happened.

    Uses the median measured loss of real stops on that lap where available; otherwise a
    stop under VSC costs ~60% and under a safety car ~50% of a green-flag stop. A tyre
    change during a red-flag suspension costs nothing.
    """
    share = L.groupby("lap")[["vsc", "safety_car", "red_flag"]].mean()
    cost = {}
    for lap in range(1, total_laps + 1):
        cost[lap] = green_loss
        if lap not in share.index:
            continue
        sc, vsc = share.at[lap, "safety_car"], share.at[lap, "vsc"]
        nxt = share.loc[lap + 1] if lap + 1 in share.index else None
        # Teams may change tyres while the race is suspended: the change is free.
        if share.at[lap, "red_flag"] >= 0.5 or (nxt is not None and nxt["red_flag"] >= 0.5):
            cost[lap] = 0.0
            continue
        if max(sc, vsc) < 0.5 and (nxt is None or max(nxt["safety_car"], nxt["vsc"]) < 0.5):
            continue
        real = stops[(stops["in_lap"] == lap) & stops["status"].isin(["VSC", "SC"])]["loss_s"] if len(stops) else []
        if len(real) >= 1:
            cost[lap] = float(np.median(real))
        else:
            cost[lap] = green_loss * (0.5 if sc >= vsc else 0.6)
    return cost


# --------------------------------------------------------------------------- pace terms
def lap_terms(L: pd.DataFrame, model: RaceModel, stints: pd.DataFrame) -> pd.DataFrame:
    """Per-lap model components: tyre age, compound, traffic, and each driver's base pace."""
    s_slope = stints.set_index(["driver", "stint"])["slope_shrunk"] if "slope_shrunk" in stints else pd.Series(dtype=float)
    key = list(zip(L["driver"], L["stint"].astype("float").fillna(-1).astype(int)))
    stint_slope = pd.Series([s_slope.get(k, np.nan) for k in key], index=L.index)
    race_slope = L["compound"].map(lambda c: model.slope(c))
    slope = stint_slope.fillna(race_slope).fillna(0.0)
    out = pd.DataFrame(index=L.index)
    out["tyre_age_s"] = slope * (L["tyre_age"].fillna(1) - 1)
    out["compound_s"] = L["compound"].map(lambda c: model.offset(c) if c in DRY_COMPOUNDS else 0.0)
    out["traffic_s"] = 0.0
    for k, (v, _) in model.traffic.items():
        out["traffic_s"] += np.where(L["traffic"] == k, v, 0.0)
    prog = model.progress_at(L["lap"]) if len(model.progress) else L["fuel_corr_s"].to_numpy()
    out["progress_s"] = np.nan_to_num(prog)          # fuel burn + track evolution, shared by all cars
    rest = L["lap_time_s"] - out[["tyre_age_s", "compound_s", "traffic_s", "progress_s"]].sum(axis=1)
    base = rest.where(L["clean"]).groupby(L["driver"]).transform("median")
    out["base_s"] = base.fillna(rest.groupby(L["driver"]).transform("median"))
    out["residual_s"] = L["lap_time_s"] - out[["tyre_age_s", "compound_s", "traffic_s", "base_s", "progress_s"]].sum(axis=1)
    return out


def gap_decomposition(L: pd.DataFrame, terms: pd.DataFrame, driver: str, reference: str) -> dict:
    """Exact split of the time gap between two drivers over the laps both completed."""
    cols = ["lap", "lap_time_s", "pit_in", "pit_out", "neutralised", "post_neutralisation", "opening_laps"]
    cols += [c for c in ("red_flag",) if c in L]
    a = L.loc[L["driver"] == driver, cols].join(terms).set_index("lap")
    b = L.loc[L["driver"] == reference, cols].join(terms).set_index("lap")
    laps = a.index.intersection(b.index)
    a, b = a.loc[laps], b.loc[laps]
    ok = a["lap_time_s"].notna() & b["lap_time_s"].notna()
    a, b = a[ok], b[ok]
    delta = a["lap_time_s"] - b["lap_time_s"]
    bucket = pd.Series("racing", index=delta.index)
    bucket[a["neutralised"] | b["neutralised"] | a["post_neutralisation"] | b["post_neutralisation"]] = "neutralisation"
    bucket[a["pit_in"] | a["pit_out"] | b["pit_in"] | b["pit_out"]] = "pit_stops"
    bucket[a["opening_laps"]] = "start"
    if "red_flag" in a:
        # A suspension re-forms the grid: whatever happened on those laps is the red flag's doing.
        bucket[a["red_flag"] | b["red_flag"]] = "neutralisation"
    out = {k: float(delta[bucket == k].sum()) for k in ("start", "pit_stops", "neutralisation")}
    race = bucket == "racing"
    for c in ("base_s", "tyre_age_s", "compound_s", "traffic_s", "residual_s"):
        out["racing_" + c[:-2]] = float((a.loc[race, c] - b.loc[race, c]).sum())
    out["total"] = float(delta.sum())
    out["laps_compared"] = int(len(delta))
    out["racing_laps"] = int(race.sum())
    per_lap = pd.DataFrame({"delta_s": delta, "bucket": bucket, "cum_gap_s": delta.cumsum()})
    return {"components": out, "per_lap": per_lap}


# --------------------------------------------------------------------------- counterfactual
@dataclass
class StrategyResult:
    table: pd.DataFrame            # every plan priced at the point estimate, best first
    actual_plan: str
    actual_time: float
    best_plan: str
    cost_s: float                  # actual - best, at the point estimate
    cost_ci90: tuple[float, float]
    p_actual_within_1s: float
    pit_loss_s: float
    notes: list[str]
    timing_best_plan: str = "n/a"        # same compounds and stop count, best pit laps
    timing_cost_s: float = np.nan
    field_plan: str = "n/a"              # the compound sequence most finishers used, at its median pit laps
    field_plan_delta_s: float = np.nan   # actual - field plan (positive: field plan would have been faster)
    field_best_plan: str = "n/a"         # that sequence at its best pit laps
    field_best_delta_s: float = np.nan
    timing_best_plan_green: str = "n/a"  # same compounds, best pit laps on tyre wear alone
    timing_cost_green_s: float = np.nan
    wear_factor: float = 1.0


def _plan_label(comps, pits):
    s = comps[0][0]
    for c, p in zip(comps[1:], pits):
        s += f" -{p}- {c[0]}"
    return s


def driver_wear_factor(stints: pd.DataFrame, model: RaceModel, driver: str) -> float:
    """How hard this car used its tyres relative to the field (1.0 = field average), capped to [0.7, 1.5].

    Weighted by clean laps; uses the shrunk stint slopes so short, noisy stints count for little.
    """
    g = stints[(stints["driver"] == driver)].dropna(subset=["slope_shrunk"]) if "slope_shrunk" in stints else pd.DataFrame()
    if g.empty:
        return 1.0
    race = g["compound"].map(model.slope)
    ok = race > 0.005
    if not ok.any():
        return 1.0
    ratio = np.average(g.loc[ok, "slope_shrunk"] / race[ok], weights=g.loc[ok, "clean_laps"])
    return float(np.clip(ratio, 0.7, 1.5))


def _enumerate_plans(comps, N, act):
    plans = [((c1, c2), (p,)) for c1, c2 in itertools.permutations(comps, 2) for p in range(5, N - 4)]
    for cs in itertools.product(comps, repeat=3):
        if len(set(cs)) < 2:
            continue
        plans += [(cs, (p1, p2)) for p1 in range(5, N - 9) for p2 in range(p1 + 5, N - 4)]
    if act is not None and act not in plans:
        plans.append(act)
    return plans


def counterfactual(L: pd.DataFrame, model: RaceModel, stints: pd.DataFrame, stops: pd.DataFrame,
                   driver: str, total_laps: int, n_samples: int = 400, seed: int = MODEL.seed) -> StrategyResult:
    """Price every legal 1- and 2-stop plan for `driver` and compare with what they ran.

    Lap time model per plan: compound pace offset + wear x tyre age (field wear rate x this car's
    wear factor) + the cost of each stop on the lap it is made. Base pace and race-progress are
    the same for every plan and drop out.
    """
    rng = np.random.default_rng(seed)
    N = total_laps
    comps = [c for c in DRY_COMPOUNDS if c in model.slopes]
    used = stints[(stints["driver"] == driver) & (stints["laps"] > 0)].sort_values("stint")
    actual_comps = list(used["compound"])
    actual_pits = tuple(int(x) for x in used["lap_to"].iloc[:-1])
    notes = []
    act = (tuple(actual_comps), actual_pits) if actual_comps and all(c in comps for c in actual_comps) else None
    if act is None:
        notes.append("Driver ran a compound the model could not estimate (wet or too few laps); "
                     "their own plan cannot be priced.")
    if len(used) and used["lap_to"].iat[-1] < N:
        notes.append(f"{driver} did not finish all {N} laps; plans are priced over the full distance.")
    green = stops.attrs.get("green_median_loss_s", np.nan) if len(stops) else np.nan
    pit_loss = float(green) if np.isfinite(green) else 20.0
    pit_cost = neutralisation_aware_pit_cost(L, stops, N, pit_loss)
    first_age0 = float(max(used["age_start"].iat[0] - 1, 0)) if len(used) and pd.notna(used["age_start"].iat[0]) else 0.0

    wf = driver_wear_factor(stints, model, driver)
    mean_slope = {c: model.slope(c) * wf for c in comps}
    se_slope = {c: model.slopes[c][1] * wf for c in comps}
    mean_off = {c: model.offset(c) for c in comps}
    se_off = {c: model.offsets.get(c, (0.0, 0.0))[1] for c in comps}
    max_len = {c: int(np.ceil(model.max_age.get(c, N) * 1.15)) for c in comps}

    feasible = []
    for cs, ps in _enumerate_plans(comps, N, act):
        b = (0,) + ps + (N,)
        ln = [b[i + 1] - b[i] for i in range(len(b) - 1)]
        if (cs, ps) == act or all(n <= max_len[c] for c, n in zip(cs, ln)):
            feasible.append((cs, ps, ln))

    if not feasible:
        # e.g. a wet/mixed race where only one slick compound has enough clean laps: there is no
        # legal dry plan to compare, so say so instead of inventing one.
        notes.append("No legal dry-tyre plan can be priced: fewer than two slick compounds have enough clean "
                     f"laps (estimated: {', '.join(c.title() for c in comps) or 'none'}). "
                     "Strategy in this race was driven by the weather.")
        label = " - ".join(c[0] for c in actual_comps) if actual_comps else "n/a"
        return StrategyResult(table=pd.DataFrame(), actual_plan=label, actual_time=np.nan, best_plan="n/a",
                              cost_s=np.nan, cost_ci90=(np.nan, np.nan), p_actual_within_1s=np.nan,
                              pit_loss_s=pit_loss, notes=notes, wear_factor=wf)

    # Vectorised pricing: plans x stint-slot arrays of compound index, stint length and starting age.
    P, S = len(feasible), max(len(f[0]) for f in feasible)
    C, Nn, A0 = np.zeros((P, S), int), np.zeros((P, S)), np.zeros((P, S))
    stop_real, stop_green = np.zeros(P), np.zeros(P)
    for i, (cs, ps, ln) in enumerate(feasible):
        stop_real[i] = sum(pit_cost.get(p, pit_loss) for p in ps)
        # A tyre change during a red-flag suspension is free in every framing.
        stop_green[i] = sum(0.0 if pit_cost.get(p) == 0.0 else pit_loss for p in ps)
        for j, (c, n) in enumerate(zip(cs, ln)):
            C[i, j], Nn[i, j], A0[i, j] = comps.index(c), n, (first_age0 if j == 0 else 0.0)
    tri = Nn * A0 + Nn * (Nn + 1) / 2 - Nn

    def tyre_time(slope, off):
        sv = np.array([slope[c] for c in comps])
        ov = np.array([off[c] for c in comps])
        return (Nn * ov[C] + sv[C] * tri).sum(axis=1)

    tyres = tyre_time(mean_slope, mean_off)
    tab = pd.DataFrame({
        "plan": [_plan_label(cs, ps) for cs, ps, _ in feasible],
        "stops": [len(ps) for _, ps, _ in feasible],
        "compounds": ["-".join(cs) for cs, _, _ in feasible],
        "pit_laps": [ps for _, ps, _ in feasible],
        "time_s": tyres + stop_real,          # with the race's real VSC/SC laps
        "time_green_s": tyres + stop_green,   # tyre wear only, every stop at green-flag cost
        "is_actual": [(cs, ps) == act for cs, ps, _ in feasible]})
    i_act = int(np.flatnonzero(tab["is_actual"])[0]) if tab["is_actual"].any() else None

    costs = []
    for _ in range(n_samples):
        t = tyre_time({c: rng.normal(mean_slope[c], se_slope[c]) for c in comps},
                      {c: rng.normal(mean_off[c], se_off[c]) for c in comps}) + stop_real
        if i_act is not None:
            costs.append(t[i_act] - t.min())
    tab["delta_s"] = tab["time_s"] - tab["time_s"].min()
    tab = tab.sort_values("time_s").reset_index(drop=True)
    best = tab.iloc[0]
    arow = tab[tab["is_actual"]]
    actual_t = float(arow["time_s"].iat[0]) if len(arow) else np.nan
    actual_g = float(arow["time_green_s"].iat[0]) if len(arow) else np.nan

    extra = {"wear_factor": wf}
    if act is not None:
        same = tab[tab["compounds"] == "-".join(act[0])]
        sg = same.sort_values("time_green_s").iloc[0]
        extra.update(timing_best_plan=same.iloc[0]["plan"], timing_cost_s=float(actual_t - same.iloc[0]["time_s"]),
                     timing_best_plan_green=sg["plan"], timing_cost_green_s=float(actual_g - sg["time_green_s"]))
    seq, med_pits = field_majority_plan(stints, N)
    if seq and act is not None:
        fp = tab[tab["compounds"] == "-".join(seq)]
        if len(fp):
            dist = fp["pit_laps"].map(lambda x: sum(abs(a - b) for a, b in zip(x, med_pits)))
            row = fp.loc[dist.idxmin()]
            extra.update(field_plan=row["plan"], field_plan_delta_s=float(actual_t - row["time_s"]),
                         field_best_plan=fp.iloc[0]["plan"], field_best_delta_s=float(actual_t - fp.iloc[0]["time_s"]))
    cheap = {lap: c for lap, c in pit_cost.items() if c < pit_loss - 0.5}
    notes.append(
        f"Stops cost the race's median green-flag loss ({pit_loss:.1f} s) except on laps run under VSC/SC ("
        + (", ".join(f"lap {k}: {v:.1f} s" for k, v in sorted(cheap.items())) if cheap else "none")
        + f"). This car's wear factor vs the field: {wf:.2f}. Not modelled: traffic after a stop, track "
        "position, which tyre sets were still available. Stints longer than 115% of the longest observed "
        "on a compound are excluded rather than extrapolated.")
    return StrategyResult(
        table=tab, actual_plan=_plan_label(*act) if act else "n/a", actual_time=actual_t,
        best_plan=best["plan"], cost_s=float(actual_t - best["time_s"]) if len(arow) else np.nan,
        cost_ci90=(float(np.percentile(costs, 5)), float(np.percentile(costs, 95))) if costs else (np.nan, np.nan),
        p_actual_within_1s=float(np.mean(np.array(costs) <= 1.0)) if costs else np.nan,
        pit_loss_s=pit_loss, notes=notes, **extra)


def field_majority_plan(stints: pd.DataFrame, total_laps: int) -> tuple[tuple, list[int]]:
    """Most common dry compound sequence among cars that completed (nearly) the full distance."""
    fin = stints.groupby("driver").filter(lambda g: g["lap_to"].max() >= total_laps - 1)
    plans = {}
    for d, g in fin.sort_values("stint").groupby("driver"):
        g = g[g["laps"] > 0]
        if not g["compound"].isin(DRY_COMPOUNDS).all():
            continue
        plans[d] = (tuple(g["compound"]), [int(x) for x in g["lap_to"].iloc[:-1]])
    if not plans:
        return (), []
    seqs = pd.Series({d: p[0] for d, p in plans.items()})
    top = seqs.value_counts().index[0]
    pits = np.array([p[1] for d, p in plans.items() if p[0] == top])
    return top, [int(round(x)) for x in np.median(pits, axis=0)] if len(top) > 1 else []
