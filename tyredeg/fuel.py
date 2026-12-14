"""Separate 'the car got lighter and the track got faster' from 'the tyres wore'.

Within a single stint, lap number and tyre age both rise by one per lap, so the
two effects cannot be told apart from one stint. They separate across stints:
tyre age resets at each stop while fuel keeps burning, and different cars stop
on different laps. We estimate the race-progress effect (fuel burn + track
evolution) from a pooled regression and check it against physics:

    physics  = race fuel (kg) / race laps * lap-time sensitivity (s per kg)

If the data estimate is implausible we fall back to physics and say so.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from .config import MODEL, ModelConfig
from .regulations import rules_for


@dataclass
class FuelCorrection:
    s_per_lap: float               # lap time gained per lap of race progress (applied)
    method: str                    # 'estimated' or 'physics'
    physics_s_per_lap: float
    estimated_s_per_lap: float | None
    estimated_se: float | None
    fuel_kg_per_lap: float
    note: str

    def to_dict(self) -> dict:
        return asdict(self)


def physics_effect(year: int, total_laps: int, ref_lap_s: float) -> tuple[float, float]:
    r = rules_for(year)
    kg_per_lap = r.race_fuel_kg / total_laps
    # Mass sensitivity is quoted for a ~90 s lap; it scales with lap length.
    return kg_per_lap * r.mass_sensitivity_s_per_kg * ref_lap_s / 90.0, kg_per_lap


def estimate_progress_effect(L: pd.DataFrame) -> tuple[float | None, float | None]:
    """Pooled OLS: time ~ driver + compound + compound:tyre_age + lap; clustered SE by driver."""
    base_ok = ~L[["no_time", "opening_laps", "pit_in", "pit_out", "neutralised", "post_neutralisation",
                  "double_yellow", "wet", "deleted", "blue_flag", "tyre_warmup"]].any(axis=1)
    d = L[base_ok & L["traffic"].ne("close")].dropna(subset=["lap_time_s", "tyre_age"]).copy()
    if d["stint"].nunique() < 2 or len(d) < 80:
        return None, None
    # Robustness: drop gross outliers per driver before the fit.
    med = d.groupby("driver")["lap_time_s"].transform("median")
    d = d[(d["lap_time_s"] - med).abs() < 3.0]
    try:
        m = smf.ols("lap_time_s ~ C(driver) + C(compound) + C(compound):tyre_age + lap", d).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(d["driver"])[0]})
    except Exception:
        return None, None
    return float(-m.params["lap"]), float(m.bse["lap"])


def correct(L: pd.DataFrame, year: int, total_laps: int, cfg: ModelConfig = MODEL) -> tuple[pd.DataFrame, FuelCorrection]:
    ref = float(L.loc[~L["neutralised"] & ~L["pit_in"] & ~L["pit_out"], "lap_time_s"].median())
    phys, kg = physics_effect(year, total_laps, ref)
    est, se = estimate_progress_effect(L)
    lo, hi = cfg.fuel_estimate_bounds
    if est is not None and lo * phys <= est <= hi * phys and se is not None and se < 0.5 * abs(est):
        k, method = est, "estimated"
        note = (f"Race-progress effect estimated from the data: {est:.3f} ± {se:.3f} s/lap "
                f"(fuel burn + track evolution). Physics alone predicts {phys:.3f} s/lap.")
    else:
        k, method = phys, "physics"
        why = "could not be estimated" if est is None else f"estimate {est:.3f} s/lap was outside {lo}-{hi}x physics or too uncertain"
        note = f"Using physics fuel effect {phys:.3f} s/lap ({kg:.2f} kg/lap); data {why}."
    out = L.copy()
    # Express every lap at end-of-race fuel/track state: subtract what is still to be gained.
    out["fuel_corr_s"] = k * (total_laps - out["lap"])
    out["fc_time_s"] = out["lap_time_s"] - out["fuel_corr_s"]
    return out, FuelCorrection(k, method, phys, est, se, kg, note)


def sensitivity_grid(phys: float) -> list[float]:
    """Fuel effects to re-run the analysis with, to show conclusions are not an artefact of one value."""
    return [round(phys * f, 4) for f in (0.5, 0.75, 1.0, 1.25, 1.5)]
