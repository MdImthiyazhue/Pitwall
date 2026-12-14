"""Degradation models.

1. ``fit_race_model``: one mixed-effects model for the whole race,
       fc_time ~ compound + compound:tyre_age + close + dirty_air + (1 | stint)
   Random stint intercepts absorb each car's pace and set-to-set differences,
   so the compound slopes are learned from *within-stint* change only. The
   traffic terms measure what following another car cost (or, with 2026
   Overtake Mode, gained) on otherwise clean laps.
2. ``fit_stints``: a robust (Theil-Sen) slope for every stint on traffic-adjusted
   laps, a cliff test, and empirical-Bayes shrinkage of noisy short stints toward
   the compound mean.
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

from .config import CLEANING, DRY_COMPOUNDS, MODEL, ModelConfig


@dataclass
class RaceModel:
    slopes: dict[str, tuple[float, float]]          # compound -> (s per lap of tyre age, se)
    offsets: dict[str, tuple[float, float]]         # compound -> (s vs reference compound, se)
    reference: str
    traffic: dict[str, tuple[float, float]]         # 'close'/'dirty_air' -> (s per lap, se)
    residual_sd: float
    n_laps: int
    n_stints: int
    method: str
    progress: pd.Series = field(default_factory=pd.Series)   # lap -> race-progress effect (s), last lap = 0
    within_stint_slopes: dict[str, tuple[float, float]] = field(default_factory=dict)
    driver_pace: dict[str, float] = field(default_factory=dict)  # driver FE relative to fastest (s)
    summary: str = ""
    max_age: dict[str, float] = field(default_factory=dict)

    def slope(self, compound: str) -> float:
        return self.slopes.get(compound, (np.nan, np.nan))[0]

    def offset(self, compound: str) -> float:
        return self.offsets.get(compound, (0.0, 0.0))[0]

    def progress_at(self, laps) -> np.ndarray:
        return self.progress.reindex(np.asarray(laps, float)).to_numpy()


def _model_frame(L: pd.DataFrame) -> pd.DataFrame:
    d = L[L["clean"] & L["compound"].isin(DRY_COMPOUNDS)].dropna(subset=["lap_time_s", "fc_time_s", "tyre_age"]).copy()
    d["close"] = (d["traffic"] == "close").astype(float)
    d["dirty_air"] = (d["traffic"] == "dirty_air").astype(float)
    d["stint_id"] = d["driver"] + "_" + d["stint"].astype(str)
    d["lap_i"] = d["lap"].astype(int)
    return d


def _within_stint_slopes(d: pd.DataFrame, comps: list[str]) -> dict[str, tuple[float, float]]:
    """Cross-check: slope from within-stint change only, on fuel-corrected times."""
    d = d[d.groupby("stint_id")["lap"].transform("size") >= 3]
    terms = ["C(compound):tyre_age"] + [t for t in ("close", "dirty_air") if d[t].sum() >= 5]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = smf.ols("fc_time_s ~ 0 + C(stint_id) + " + " + ".join(terms), d).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(d["driver"])[0]})
    return {c: (float(m.params[k]), float(m.bse[k])) for c in comps if (k := f"C(compound)[{c}]:tyre_age") in m.params}


def fit_race_model(L: pd.DataFrame) -> RaceModel:
    """Two-way fixed-effects model on clean laps:

        lap_time = driver + lap + compound + compound x tyre_age + traffic + error

    * The *lap* effect absorbs everything every car shares on that lap: fuel burn, track
      evolution, temperature and wind, without assuming any shape for them.
    * The *driver* effect absorbs car and driver pace.
    * Compound pace and wear are then identified by comparing cars on different tyres or
      different tyre ages *on the same lap*, and by each car's own tyre-age reset at a stop.

    Standard errors are clustered by driver (laps of one driver are correlated). A
    within-stint estimate on fuel-corrected times is kept as an independent cross-check.
    """
    d = _model_frame(L)
    comps = [c for c in DRY_COMPOUNDS if (d["compound"] == c).sum() >= 15]
    d = d[d["compound"].isin(comps)]
    if not comps:
        raise ValueError("No dry compound has enough clean laps to model")
    ref = "MEDIUM" if "MEDIUM" in comps else comps[0]
    traffic_terms = [t for t in ("close", "dirty_air") if d[t].sum() >= 5]
    comp_term = f"C(compound, Treatment('{ref}'))" if len(comps) > 1 else ""
    rhs = ["C(driver)", "C(lap_i)"] + ([comp_term] if comp_term else []) + ["C(compound):tyre_age"] + traffic_terms
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = smf.ols("lap_time_s ~ " + " + ".join(rhs), d).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(d["driver"])[0]})
    p, se = m.params, m.bse
    slopes = {c: (float(p[k]), float(se[k])) for c in comps if (k := f"C(compound)[{c}]:tyre_age") in p}
    offsets = {ref: (0.0, 0.0)}
    for c in comps:
        k = f"{comp_term}[T.{c}]"
        if k in p:
            offsets[c] = (float(p[k]), float(se[k]))
    traffic = {k: (float(p[k]), float(se[k])) for k in traffic_terms if k in p}

    lap_fx = {int(re.search(r"\[T\.(\d+)\]", k).group(1)): float(v) for k, v in p.items() if k.startswith("C(lap_i)")}
    first = int(d["lap_i"].min())
    lap_fx[first] = 0.0
    total = int(L["lap"].max())
    prog = pd.Series(lap_fx).sort_index().reindex(range(1, total + 1)).interpolate(limit_direction="both")
    prog -= prog.iloc[-1]   # express relative to the final lap
    drv = {k[len("C(driver)[T."):-1]: float(v) for k, v in p.items() if k.startswith("C(driver)")}
    drv[sorted(d["driver"].unique())[0]] = 0.0
    fastest = min(drv.values())
    try:
        within = _within_stint_slopes(d, comps)
    except Exception:
        within = {}
    return RaceModel(slopes, offsets, ref, traffic, float(np.sqrt(m.scale)), len(d), d["stint_id"].nunique(),
                     "Two-way fixed effects (driver + lap), driver-clustered SE",
                     progress=prog.astype(float), within_stint_slopes=within,
                     driver_pace={k: v - fastest for k, v in drv.items()},
                     max_age={c: float(d.loc[d["compound"] == c, "tyre_age"].max()) for c in comps})


def traffic_adjusted(L: pd.DataFrame, model: RaceModel) -> pd.Series:
    """Lap time with the race-progress (lap) effect and the measured cost of following removed."""
    prog = model.progress_at(L["lap"]) if len(model.progress) else L["fuel_corr_s"].to_numpy()
    adj = L["lap_time_s"] - np.nan_to_num(prog)
    for k, (v, _) in model.traffic.items():
        adj -= np.where(L["traffic"] == k, v, 0.0)
    return adj


def _cliff(age: np.ndarray, y: np.ndarray, cfg: ModelConfig) -> dict:
    """Best single breakpoint (two joined lines); reported only if it clearly beats one line by BIC."""
    n = len(age)
    out = {"cliff_age": np.nan, "slope_before": np.nan, "slope_after": np.nan}
    if n < cfg.cliff_min_laps:
        return out
    X1 = np.column_stack([np.ones(n), age])
    rss1 = np.sum((y - X1 @ np.linalg.lstsq(X1, y, rcond=None)[0]) ** 2)
    best = None
    for b in np.unique(age)[4:-4]:
        X2 = np.column_stack([np.ones(n), age, np.clip(age - b, 0, None)])
        beta = np.linalg.lstsq(X2, y, rcond=None)[0]
        rss2 = np.sum((y - X2 @ beta) ** 2)
        if best is None or rss2 < best[1]:
            best = (b, rss2, beta)
    if best is None:
        return out
    b, rss2, beta = best
    bic1 = n * np.log(rss1 / n) + 2 * np.log(n)
    bic2 = n * np.log(rss2 / n) + 4 * np.log(n)   # breakpoint counts as a parameter
    before, after = beta[1], beta[1] + beta[2]
    if bic2 < bic1 - 2 and after > max(cfg.cliff_min_gain * before, before + 0.05):
        out.update(cliff_age=float(b), slope_before=float(before), slope_after=float(after))
    return out


def fit_stints(L: pd.DataFrame, model: RaceModel, cfg: ModelConfig = MODEL,
               min_laps: int = CLEANING.min_stint_laps_for_fit) -> pd.DataFrame:
    L = L.assign(adj_time_s=traffic_adjusted(L, model))
    rows = []
    for (drv, stint), g in L.groupby(["driver", "stint"]):
        all_laps = g.sort_values("lap")
        c = all_laps[all_laps["clean"]]
        comp = all_laps["compound"].mode().iat[0] if not all_laps.empty else "UNKNOWN"
        row = {"driver": drv, "stint": int(stint), "compound": comp, "team": all_laps["team"].iat[0],
               "team_colour": all_laps["team_colour"].iat[0],
               "lap_from": int(all_laps["lap"].min()), "lap_to": int(all_laps["lap"].max()),
               "laps": len(all_laps), "clean_laps": len(c),
               "age_start": float(all_laps["tyre_age"].min()) if all_laps["tyre_age"].notna().any() else np.nan,
               "age_end": float(all_laps["tyre_age"].max()) if all_laps["tyre_age"].notna().any() else np.nan,
               "fresh": bool(all_laps["fresh_tyre"].fillna(True).iat[0]),
               "track_temp_c": float(all_laps["track_temp_c"].mean()),
               "share_in_traffic": float((all_laps["traffic"] != "clear").mean())}
        if len(c) >= min_laps and comp in DRY_COMPOUNDS and c["tyre_age"].nunique() >= 4:
            a, y = c["tyre_age"].to_numpy(float), c["adj_time_s"].to_numpy(float)
            ts = stats.theilslopes(y, a, alpha=0.90)
            ols = stats.linregress(a, y)
            row.update(slope=float(ts.slope), slope_lo=float(ts.low_slope), slope_hi=float(ts.high_slope),
                       intercept=float(ts.intercept), slope_ols=float(ols.slope), slope_se=float(ols.stderr),
                       r2=float(ols.rvalue ** 2), pace_s=float(np.median(y)),
                       pace_fresh_s=float(ts.intercept + ts.slope * max(1.0, row["age_start"])))
            row.update(_cliff(a, y, cfg))
        rows.append(row)
    st = pd.DataFrame(rows)
    return shrink(st, model)


def shrink(st: pd.DataFrame, model: RaceModel) -> pd.DataFrame:
    """Empirical-Bayes: pull each stint slope toward its compound's race slope in proportion to its noise."""
    st = st.copy()
    st["slope_shrunk"] = np.nan
    if "slope" not in st:
        return st
    for comp, g in st.dropna(subset=["slope"]).groupby("compound"):
        mu = model.slope(comp)
        if np.isnan(mu):
            mu = g["slope"].median()
        se2 = g["slope_se"].clip(lower=1e-4) ** 2
        tau2 = max(float(g["slope"].var(ddof=1) - se2.mean()), 1e-4) if len(g) > 2 else 1e-3
        w = tau2 / (tau2 + se2)
        st.loc[g.index, "slope_shrunk"] = w * g["slope"] + (1 - w) * mu
        st.loc[g.index, "shrink_weight"] = w
    return st


def compound_summary(st: pd.DataFrame, model: RaceModel) -> pd.DataFrame:
    """Race-model slope next to the spread of individual stint slopes, per compound."""
    rows = []
    for c in DRY_COMPOUNDS:
        g = st[(st["compound"] == c)].dropna(subset=["slope"]) if "slope" in st else pd.DataFrame()
        if c not in model.slopes and g.empty:
            continue
        s, se = model.slopes.get(c, (np.nan, np.nan))
        rows.append({"compound": c, "race_slope_s_per_lap": s, "ci90_lo": s - 1.645 * se, "ci90_hi": s + 1.645 * se,
                     "offset_vs_" + model.reference.lower() + "_s": model.offset(c),
                     "stints_fitted": len(g), "median_stint_slope": g["slope"].median() if len(g) else np.nan,
                     "iqr_stint_slope": (g["slope"].quantile(.75) - g["slope"].quantile(.25)) if len(g) > 1 else np.nan,
                     "max_age_seen": model.max_age.get(c, np.nan),
                     "within_stint_slope": model.within_stint_slopes.get(c, (np.nan, np.nan))[0],
                     "cliffs_detected": int(g["cliff_age"].notna().sum()) if "cliff_age" in g else 0})
    return pd.DataFrame(rows)
