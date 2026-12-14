"""End-to-end analysis of one race, and plain-language explanations built from it."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import fuel as fuel_mod
from . import models, strategy
from .cleaning import finalise_clean, flag_laps
from .config import WET_RACE_SHARE
from .loader import load_race
from .regulations import rules_for
from .schema import RaceData


@dataclass
class RaceAnalysis:
    race: RaceData
    laps: pd.DataFrame
    fuel: fuel_mod.FuelCorrection
    model: models.RaceModel
    stints: pd.DataFrame
    compounds: pd.DataFrame
    stops: pd.DataFrame
    terms: pd.DataFrame
    periods: list = field(default_factory=list)
    sensitivity: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def classification(self) -> pd.DataFrame:
        r = self.race.results
        if not r.empty:
            return r.sort_values("position")
        last = self.laps.sort_values("lap").groupby("driver").tail(1)
        return last.sort_values(["lap", "position"], ascending=[False, True])[["driver", "team", "position"]]

    def finishing_order(self) -> list[str]:
        return [d for d in self.classification["driver"] if d in set(self.laps["driver"])]


def analyse(year: int, event: str | int, source: str = "auto", sensitivity: bool = True,
            refresh_before: float = 0.0) -> RaceAnalysis:
    race = load_race(year, event, source=source, refresh_before=refresh_before)
    return analyse_race(race, sensitivity=sensitivity)


def _pipeline(race: RaceData, fuel_override: float | None = None):
    L = flag_laps(race)
    periods = L.attrs.get("periods", [])
    L, fc = fuel_mod.correct(L, race.year, race.total_laps)
    if fuel_override is not None:
        L["fuel_corr_s"] = fuel_override * (race.total_laps - L["lap"])
        L["fc_time_s"] = L["lap_time_s"] - L["fuel_corr_s"]
    L = finalise_clean(L)
    model = models.fit_race_model(L)
    return L, fc, model, periods


def analyse_race(race: RaceData, sensitivity: bool = True) -> RaceAnalysis:
    L, fc, model, periods = _pipeline(race)
    stints = models.fit_stints(L, model)
    comp = models.compound_summary(stints, model)
    stops = strategy.pit_stop_losses(L, race.pits)
    terms = strategy.lap_terms(L, model, stints)
    sens = pd.DataFrame()
    if sensitivity:
        rows = []
        for k in fuel_mod.sensitivity_grid(fc.physics_s_per_lap):
            _, _, m, _ = _pipeline(race, fuel_override=k)
            rows.append({"fuel_effect_s_per_lap": k, **{c: v[0] for c, v in m.within_stint_slopes.items()}})
        rows.append({"fuel_effect_s_per_lap": round(fc.s_per_lap, 4), "applied": True,
                     **{c: v[0] for c, v in model.within_stint_slopes.items()}})
        sens = pd.DataFrame(rows).sort_values("fuel_effect_s_per_lap").reset_index(drop=True)
    return RaceAnalysis(race, L, fc, model, stints, comp, stops, terms, periods, sens)


# --------------------------------------------------------------------------- narrative
def _fmt(x: float, unit: str = "s") -> str:
    return f"{x:+.1f} {unit}" if np.isfinite(x) else "n/a"


def default_reference(a: RaceAnalysis, driver: str) -> str:
    """Compare against the car that finished directly ahead (or the winner if the driver won)."""
    order = a.finishing_order()
    if driver not in order:
        return order[0]
    i = order.index(driver)
    return order[i - 1] if i > 0 else (order[1] if len(order) > 1 else driver)


def explain(a: RaceAnalysis, driver: str, reference: str | None = None) -> dict:
    """Numbers and sentences answering: why did this driver's strategy cost (or save) time?"""
    reference = reference or default_reference(a, driver)
    dec = strategy.gap_decomposition(a.laps, a.terms, driver, reference)
    cf = strategy.counterfactual(a.laps, a.model, a.stints, a.stops, driver, a.race.total_laps)
    c = dec["components"]
    my_stops = a.stops[a.stops["driver"] == driver] if len(a.stops) else a.stops
    ref_stops = a.stops[a.stops["driver"] == reference] if len(a.stops) else a.stops
    green = a.stops.attrs.get("green_median_loss_s", np.nan) if len(a.stops) else np.nan

    lines = []
    sign = "behind" if c["total"] > 0 else "ahead of"
    lines.append(f"Over the {c['laps_compared']} laps both completed, {driver} was "
                 f"{abs(c['total']):.1f} s {sign} {reference}.")
    parts = {
        "Start (laps 1-3)": c["start"], "Pit-stop laps": c["pit_stops"],
        "Neutralised laps (SC / VSC / red flag)": c["neutralisation"], "Base pace (car + driver)": c["racing_base"],
        "Tyre age (degradation)": c["racing_tyre_age"], "Compound choice": c["racing_compound"],
        "Traffic / dirty air": c["racing_traffic"], "Unexplained (mistakes, energy use, noise)": c["racing_residual"],
    }
    big = sorted(parts.items(), key=lambda kv: -abs(kv[1]))[:3]
    lines.append("Largest contributors: " + "; ".join(f"{k} {_fmt(v)}" for k, v in big) + ".")
    for _, s in my_stops.iterrows():
        if s["status"] == "Repair / long stop":
            lines.append(f"{driver} spent {s['loss_s']:.0f} s in the pits on lap {s['in_lap']} (repair or retirement, "
                         f"not a strategy stop).")
            continue
        tag = f"under {s['status']}" if s["status"] != "Green" else "under green flag"
        line = (f"{driver} stopped on lap {s['in_lap']} {tag} ({s['from_compound'].title()} → {s['to_compound'].title()}), "
                f"losing {s['loss_s']:.1f} s to the cars that stayed out "
                f"({_fmt(s['vs_green_median_s'])} vs a typical green-flag stop).")
        if s["status"] in ("VSC", "SC") and s["vs_green_median_s"] > -2:
            line += f" The {s['status']} ended before the stop could pay off, so it was no cheaper than a normal stop."
        lines.append(line)
    cheap = ref_stops[ref_stops["status"] != "Green"] if len(ref_stops) else ref_stops
    for _, s in cheap.iterrows():
        v = -s["vs_green_median_s"]
        lines.append(f"{reference} stopped under {s['status']} on lap {s['in_lap']}, "
                     + (f"saving about {v:.1f} s against a green-flag stop." if v > 0 else
                        f"but it cost {-v:.1f} s more than a green-flag stop."))
    retired = [x for x in (driver, reference) if a.laps.loc[a.laps["driver"] == x, "lap"].max() < a.race.total_laps - 1]
    if retired:
        lines.append(f"{' and '.join(retired)} did not complete the race distance; the comparison covers the laps both ran.")
    if np.isfinite(cf.cost_s):
        lo, hi = cf.cost_ci90
        if np.isfinite(cf.timing_cost_green_s) and cf.timing_cost_green_s < 0.05:
            lines.append(f"Pit timing on tyre wear alone: {cf.actual_plan} was already the best timing for those compounds.")
        elif np.isfinite(cf.timing_cost_green_s):
            lines.append(f"Pit timing on tyre wear alone: keeping the same compounds, stopping as "
                         f"{cf.timing_best_plan_green} instead of {cf.actual_plan} would have saved "
                         f"{cf.timing_cost_green_s:.1f} s.")
        if np.isfinite(cf.timing_cost_s) and cf.timing_best_plan != cf.timing_best_plan_green:
            lines.append(f"With hindsight of when the VSC/SC came out, {cf.timing_best_plan} was best: "
                         f"{cf.timing_cost_s:.1f} s better than what was run.")
        if np.isfinite(cf.field_plan_delta_s) and cf.field_plan != cf.actual_plan:
            word = "saved" if cf.field_plan_delta_s > 0 else "cost"
            lines.append(f"Running the field's most common plan ({cf.field_plan}) would have {word} this car "
                         f"{abs(cf.field_plan_delta_s):.1f} s.")
        lines.append(f"Model optimum with hindsight: {cf.best_plan}, {cf.cost_s:.1f} s quicker than what was run "
                     f"(90% range {lo:.1f}-{hi:.1f} s). Treat as an upper bound: it ignores track position, "
                     f"traffic after stops and which tyre sets were still available.")
    else:
        lines += [n for n in cf.notes if n.startswith("No legal dry-tyre plan")]
    st = a.stints[(a.stints["driver"] == driver)].dropna(subset=["slope"]) if "slope" in a.stints else pd.DataFrame()
    for _, s in st.iterrows():
        race_s = a.model.slope(s["compound"])
        rel = s["slope_shrunk"] - race_s if np.isfinite(race_s) else np.nan
        cliff = f", with a cliff after ~{s['cliff_age']:.0f} laps" if np.isfinite(s.get("cliff_age", np.nan)) else ""
        lines.append(f"Stint {s['stint']} ({s['compound']}, laps {s['lap_from']}-{s['lap_to']}): wear "
                     f"{s['slope']:.3f} s/lap (90% CI {s['slope_lo']:.3f} to {s['slope_hi']:.3f}), "
                     f"{'above' if rel > 0 else 'below'} the field's {race_s:.3f} s/lap for that compound{cliff}; "
                     f"{s['share_in_traffic'] * 100:.0f}% of the stint was spent within 2 s of another car.")
    return {"driver": driver, "reference": reference, "decomposition": dec, "parts": parts,
            "counterfactual": cf, "lines": lines, "green_stop_loss_s": green}


def race_context(a: RaceAnalysis) -> list[str]:
    r = rules_for(a.race.year)
    tt = a.laps["track_temp_c"]
    lines = [
        f"{a.race.label}: {a.race.total_laps} laps. Data: {a.race.source}.",
        f"Regulations: {r.era}. {r.tyre_notes}",
        f"Following: {r.following_notes}",
        f"Power unit: {r.power_unit_notes}",
        f"Fuel: {r.race_fuel_note}",
        a.fuel.note,
    ]
    if tt.notna().any():
        lines.append(f"Track temperature {tt.min():.1f}-{tt.max():.1f} °C (mean {tt.mean():.1f}); "
                     f"rain recorded on {int((a.laps['rainfall'].fillna(0) > 0).sum())} driver-laps.")
    wet = float(a.laps["wet"].mean())
    if wet > WET_RACE_SHARE:
        lines.append(f"Caution: {wet:.0%} of laps were run in wet conditions. On a drying track lap times fall "
                     "as the racing line dries, which can hide or even reverse tyre wear; slick wear rates from "
                     "this race are not comparable with dry races.")
    kinds = pd.Series([p.kind for p in a.periods]).value_counts().to_dict() if a.periods else {}
    if kinds:
        lines.append("Race control periods: " + ", ".join(f"{v} x {k.replace('_', ' ')}" for k, v in kinds.items()) + ".")
    lines += a.race.notes
    return lines
