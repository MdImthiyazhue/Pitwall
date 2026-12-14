"""Self-contained HTML race report: findings first, evidence below, methods last."""
from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import pandas as pd

from . import plots
from .analysis import RaceAnalysis, explain, race_context
from .config import CLEANING, REPORT_DIR


LIMITATIONS = [
    "Tyre management: drivers deliberately slow to protect tyres, so measured wear is partly a choice.",
    "2026 energy management (harvesting, clipping, Overtake Mode use) changes lap times without any tyre "
    "effect; it sits in the residual.",
    "Tyre temperature and pressure telemetry are not public, so graining and overheating are inferred from "
    "lap times only.",
    "Which new sets each team still had, and the risk of losing track position after a stop, are not modelled.",
    "On a drying or wetting track, conditions change faster than tyres wear; slick wear rates from wet races "
    "are flagged and kept out of season comparisons.",
]


def methods_notes(a: RaceAnalysis) -> list[tuple[str, str]]:
    """How every number was produced, in plain text (shared by the app and the HTML export)."""
    m = a.model
    return [
        ("Clean laps", f"excluded laps 1-3, in/out-laps, SC/VSC/red-flag laps and the "
                       f"{CLEANING.laps_after_neutralisation} laps after them, double-yellow laps, wet running, "
                       "deleted laps, laps with blue flags, the first lap on a new set, mistakes (>5 s off pace) "
                       "and robust in-stint outliers (3.5 MAD). Every exclusion is counted."),
        ("Race model", f"{m.method}. lap time = driver + lap + compound + compound x tyre age + traffic. The lap "
                       "term absorbs fuel burn, track evolution and conditions without assuming their shape. "
                       f"Residual SD {m.residual_sd:.2f} s from {m.n_laps} laps in {m.n_stints} stints."),
        ("Traffic", "gap to the car physically ahead at the timing line (any lap, so backmarkers count), averaged "
                    "over the start and end of each lap; <1 s = close, 1-2 s = dirty air."),
        ("Stint wear", "Theil-Sen slope per stint on model-adjusted times with 90% CI; empirical-Bayes shrinkage "
                       "toward the compound mean; a cliff is reported only when a two-segment fit beats a line by "
                       "BIC and the slope is at least 1.25x steeper after the break."),
        ("Pit loss", "in-lap + out-lap measured on the clock against cars that did not stop in that window, "
                     "corrected for each car's pace. " + (a.stops.attrs.get("green_loss_note", "") if len(a.stops) else "")),
        ("Counterfactual", "every legal 1- and 2-stop plan priced with the field's wear rates x this car's wear "
                           "factor, compound pace and the real cost of stopping on each lap (free during a red "
                           "flag). 400 draws from the estimates' uncertainty give the ranges."),
    ]


def scorecard(a: RaceAnalysis, top: int | None = None) -> pd.DataFrame:
    """Strategy verdict for every classified driver."""
    rows = []
    order = a.finishing_order()[: top or None]
    res = a.race.results.set_index("driver") if not a.race.results.empty else pd.DataFrame()
    for pos, d in enumerate(order, 1):
        try:
            e = explain(a, d)
        except Exception as exc:  # a driver with no usable laps should not break the report
            rows.append({"pos": pos, "driver": d, "note": str(exc)})
            continue
        cf = e["counterfactual"]
        rows.append({
            "pos": int(res.loc[d, "position"]) if d in res.index and pd.notna(res.loc[d, "position"]) else pos,
            "driver": d, "team": a.laps.loc[a.laps["driver"] == d, "team"].iat[0],
            "status": res.loc[d, "status"] if d in res.index else "",
            "plan": cf.actual_plan, "wear_factor": cf.wear_factor,
            "timing_cost_tyres_s": cf.timing_cost_green_s, "timing_cost_hindsight_s": cf.timing_cost_s,
            "vs_field_plan_s": cf.field_plan_delta_s, "field_plan": cf.field_plan,
            "model_best": cf.best_plan, "vs_model_best_s": cf.cost_s,
            "vs_model_best_lo": cf.cost_ci90[0], "vs_model_best_hi": cf.cost_ci90[1],
        })
    return pd.DataFrame(rows)


def pick_case_study(sc: pd.DataFrame, top: int = 10) -> str:
    """The points-scorer whose strategy (timing on tyres, or plan vs the field) cost the most."""
    s = sc.head(top).copy()
    s["lost"] = s[["timing_cost_tyres_s", "vs_field_plan_s"]].clip(lower=0).max(axis=1)
    s = s[s["status"].fillna("").str.contains("Finished|Lap", case=False) | (s["status"] == "")] if "status" in s else s
    return s.sort_values("lost", ascending=False)["driver"].iat[0]


def _table(df: pd.DataFrame, fmt: dict | None = None, cls: str = "") -> str:
    fmt = fmt or {}
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    body = []
    for _, r in df.iterrows():
        cells = []
        for c in df.columns:
            v = r[c]
            if isinstance(v, (float, np.floating)):
                txt = "–" if not np.isfinite(v) else fmt.get(c, "{:.2f}").format(v)
                cells.append(f"<td class='num'>{txt}</td>")
            else:
                cells.append(f"<td>{html.escape(str(v)) if pd.notna(v) else '–'}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<div class='tw'><table class='{cls}'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def _fig(fig, first: list[bool]) -> str:
    inc = bool(first[0])       # embed plotly.js once, so the file works offline
    first[0] = False
    return fig.to_html(full_html=False, include_plotlyjs=inc, config={"displaylogo": False, "responsive": True})


CSS = """
:root{--bg:#0f0f14;--surface:#16161d;--line:#2b2b36;--text:#e8e8ee;--muted:#9a9aa8;--accent:#338ced;--warn:#e76624;--good:#0aac23}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 "Titillium Web",Inter,"Segoe UI",system-ui,sans-serif}
main{max-width:1180px;margin:0 auto;padding:32px 24px 80px}
h1{font-size:30px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:21px;margin:48px 0 8px;padding-top:12px;border-top:1px solid var(--line)}
h3{font-size:16px;margin:24px 0 6px;color:var(--text)}p,li{color:#cfcfd8;max-width:80ch}.muted{color:var(--muted)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:22px 0}
.kpi{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.kpi .v{font-size:24px;font-weight:700}.kpi .l{color:var(--muted);font-size:12.5px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:8px 10px;margin:14px 0}
.answer{background:linear-gradient(180deg,#1b1b26,#16161d);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:12px;padding:16px 22px;margin:16px 0}
.answer li{margin:6px 0}
.tw{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13.5px;margin:10px 0}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}th{color:var(--muted);font-weight:600}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media(max-width:900px){.grid2{grid-template-columns:1fr}}
code{background:#23232d;padding:1px 5px;border-radius:4px}details summary{cursor:pointer;color:var(--accent)}
nav a{color:var(--muted);margin-right:14px;text-decoration:none}nav a:hover{color:var(--text)}
"""


def build_report(a: RaceAnalysis, driver: str | None = None, out_dir: Path = REPORT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    sc = scorecard(a)
    driver = driver or pick_case_study(sc)
    e = explain(a, driver)
    order = a.finishing_order()
    first = [True]
    m, comp = a.model, a.compounds
    green = a.stops.attrs.get("green_median_loss_s", np.nan) if len(a.stops) else np.nan
    n_clean = int(a.laps["clean"].sum())

    kpis = []
    for c in ("SOFT", "MEDIUM", "HARD"):
        if c in m.slopes:
            s, se = m.slopes[c]
            kpis.append((f"{s:+.3f} s/lap", f"{c.title()} wear (±{1.645 * se:.3f}, 90% CI)"))
    if np.isfinite(green):
        kpis.append((f"{green:.1f} s", "Typical green-flag pit stop loss"))
    if "close" in m.traffic:
        kpis.append((f"{m.traffic['close'][0]:+.2f} s/lap", "Cost of running within 1 s of a car"))
    kpis.append((f"{n_clean} / {len(a.laps)}", "Clean laps used / all laps"))
    kpi_html = "".join(f"<div class='kpi'><div class='v'>{v}</div><div class='l'>{l}</div></div>" for v, l in kpis)

    show = sc.copy()
    show = show[["pos", "driver", "team", "plan", "wear_factor", "timing_cost_tyres_s", "timing_cost_hindsight_s",
                 "vs_field_plan_s", "model_best", "vs_model_best_s"]].rename(columns={
        "pos": "Pos", "driver": "Driver", "team": "Team", "plan": "Plan run", "wear_factor": "Wear vs field",
        "timing_cost_tyres_s": "Timing cost, tyres (s)", "timing_cost_hindsight_s": "Timing cost, w/ VSC hindsight (s)",
        "vs_field_plan_s": "vs field's plan (s)", "model_best": "Model optimum", "vs_model_best_s": "vs optimum (s)"})
    fmt = {"Wear vs field": "{:.2f}", "Timing cost, tyres (s)": "{:.1f}", "Timing cost, w/ VSC hindsight (s)": "{:.1f}",
           "vs field's plan (s)": "{:+.1f}", "vs optimum (s)": "{:.1f}"}

    stops = a.stops.copy() if len(a.stops) else pd.DataFrame()
    if len(stops):
        stops = stops[["driver", "in_lap", "status", "from_compound", "to_compound", "tyre_age_out", "pit_lane_s",
                       "stationary_s", "loss_s", "vs_green_median_s", "position_before", "position_after"]]

    comp_tab = comp.rename(columns={"race_slope_s_per_lap": "Wear (s/lap)", "ci90_lo": "90% lo", "ci90_hi": "90% hi",
                                    "stints_fitted": "Stints fitted", "median_stint_slope": "Median stint wear",
                                    "iqr_stint_slope": "IQR", "max_age_seen": "Longest stint (laps)",
                                    "within_stint_slope": "Within-stint check", "cliffs_detected": "Cliffs"})
    comp_tab = comp_tab.rename(columns={c: "Fresh pace vs medium (s)" for c in comp_tab.columns if c.startswith("offset_vs")})

    cf = e["counterfactual"]
    highlight = list(dict.fromkeys([driver, e["reference"], order[0]]))
    drivers_menu = [driver] + [d for d in order if d != driver]
    ctx = race_context(a)
    title = f"{a.race.label}: why did tyre strategy cost {driver} time?"
    body = f"""
<main>
<nav><a href="#answer">Answer</a><a href="#tyres">Tyre ageing</a><a href="#confounders">Other factors</a>
<a href="#strategy">Strategies</a><a href="#scorecard">Scorecard</a><a href="#methods">Methods</a></nav>
<h1>{html.escape(title)}</h1>
<p class="muted">{html.escape(ctx[0])} Real timing data; every number below is computed from it.</p>
<div class="kpis">{kpi_html}</div>

<h2 id="answer">The answer for {driver}</h2>
<div class="answer"><ul>{''.join(f'<li>{html.escape(x)}</li>' for x in e['lines'])}</ul></div>
<div class="card">{_fig(plots.fig_gap_waterfall(e), first)}</div>
<div class="card">{_fig(plots.fig_pit_window(e), first)}</div>
<details><summary>Model assumptions for this answer</summary><ul>{''.join(f'<li>{html.escape(n)}</li>' for n in cf.notes)}</ul></details>

<h2 id="tyres">How lap time changes as tyres age</h2>
<p>Slower laps late in a stint are not, by themselves, proof of tyre wear. The car is also getting lighter, the
track is rubbering in, the temperature moves, and cars run in each other's wake. The chart below removes those
effects with the race model, so what remains is the tyre.</p>
<div class="card">{_fig(plots.fig_field_degradation(a), first)}</div>
<div class="card">{_fig(plots.fig_compound_comparison(a), first)}</div>
{_table(comp_tab, {"Wear (s/lap)": "{:+.3f}", "90% lo": "{:+.3f}", "90% hi": "{:+.3f}", "Fresh pace vs medium (s)": "{:+.2f}",
                    "Median stint wear": "{:+.3f}", "IQR": "{:.3f}", "Longest stint (laps)": "{:.0f}", "Within-stint check": "{:+.3f}"})}
<div class="card">{_fig(plots.fig_driver_stints(a, drivers_menu), first)}</div>

<h2 id="confounders">Separating tyres from fuel, traffic and weather</h2>
<div class="card">{_fig(plots.fig_race_progress(a), first)}</div>
<div class="grid2"><div class="card">{_fig(plots.fig_traffic(a), first)}</div>
<div class="card">{_fig(plots.fig_track_temperature(a), first)}</div></div>
<div class="grid2"><div class="card">{_fig(plots.fig_fuel_sensitivity(a), first)}</div>
<div class="card">{_fig(plots.fig_exclusions(a), first)}</div></div>

<h2 id="strategy">Strategies and pit stops</h2>
<div class="card">{_fig(plots.fig_strategy_timeline(a), first)}</div>
<div class="card">{_fig(plots.fig_race_history(a, highlight), first)}</div>
<div class="card">{_fig(plots.fig_stop_losses(a), first)}</div>
<p class="note">{html.escape(a.stops.attrs.get("green_loss_note", "")) if len(a.stops) else ""}</p>
<details><summary>All pit stops</summary>{_table(stops, {"tyre_age_out": "{:.0f}", "pit_lane_s": "{:.1f}", "stationary_s": "{:.1f}",
                                                            "loss_s": "{:.1f}", "vs_green_median_s": "{:+.1f}"}) if len(stops) else ''}</details>

<h2 id="scorecard">Strategy scorecard: every driver</h2>
<p><b>Timing cost, tyres</b>: time lost by stopping on different laps than the best ones for the same compounds,
judged on tyre wear alone. <b>With VSC hindsight</b>: the same, knowing when the neutralisations came.
<b>vs field's plan</b>: positive means the plan most cars ran would have been faster for this car.
<b>vs optimum</b>: the model's best plan; an upper bound, since it ignores track position and tyre availability.</p>
{_table(show, fmt)}

<h2 id="methods">Methods, data and limitations</h2>
<ul>{''.join(f'<li>{html.escape(x)}</li>' for x in ctx[1:])}</ul>
<h3>Model</h3>
<ul>{''.join(f'<li><b>{html.escape(k)}</b>: {html.escape(v)}</li>' for k, v in methods_notes(a))}</ul>
<h3>What this cannot see</h3>
<ul>{''.join(f'<li>{html.escape(x)}</li>' for x in LIMITATIONS)}</ul>
<p class="muted">Generated by tyredeg · data: {html.escape(a.race.source)}, Jolpica via FastF1.</p>
</main>"""
    doc = (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>{body}</body></html>")
    path = out_dir / f"{a.race.year}_{a.race.round:02d}_{a.race.event.lower().replace(' ', '_')}.html"
    path.write_text(doc, encoding="utf-8")
    return path
