"""Season summary page: how tyre wear, pit loss and traffic cost differ across circuits."""
from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import stats

from .config import COMPOUND_COLOURS, DRY_COMPOUNDS, REPORT_DIR, WET_RACE_SHARE
from .plots import COMPOUND_SYMBOL, HIGHLIGHT, MUTED, NEUTRAL, TEXT, _layout
from .report import CSS, _table


def _short(event: str) -> str:
    return event.replace(" Grand Prix", "").replace("Grand Prix", "").strip()


def fig_wear_by_circuit(r: pd.DataFrame) -> go.Figure:
    r = r.sort_values("round")
    fig = go.Figure()
    off = {"SOFT": -0.2, "MEDIUM": 0.0, "HARD": 0.2}
    y = np.arange(len(r))
    for c in DRY_COMPOUNDS:
        ok = r[f"{c.lower()}_laps"] >= 40
        g = r[ok]
        fig.add_trace(go.Scatter(
            x=g[f"{c.lower()}_wear"], y=y[ok.to_numpy()] + off[c], mode="markers", name=c.title(),
            marker=dict(color=COMPOUND_COLOURS[c], symbol=COMPOUND_SYMBOL[c], size=9, line=dict(color="#16161d", width=1.5)),
            error_x=dict(type="data", array=1.645 * g[f"{c.lower()}_wear_se"], color=MUTED, thickness=1, width=0),
            customdata=np.stack([g["event"], g[f"{c.lower()}_laps"]], axis=1),
            hovertemplate="%{customdata[0]}: %{x:+.3f} s/lap (%{customdata[1]} clean laps)<extra>" + c.title() + "</extra>"))
    fig.add_vline(x=0, line=dict(color=MUTED, width=1))
    fig.update_yaxes(tickvals=y, ticktext=[f"R{a} {_short(b)}" for a, b in zip(r["round"], r["event"])], autorange="reversed")
    fig.update_xaxes(title="Wear (s per lap of tyre age, 90% CI); compounds with ≥40 clean laps")
    return _layout(fig, "Tyre wear at every 2026 circuit", "Compound labels are relative: each weekend's soft/medium/hard "
                   "are three of Pirelli's C1-C5, chosen per track.", height=max(500, 30 * len(r) + 160),
                   margin=dict(l=170, r=30, t=78, b=96))


def fig_wear_vs_temperature(r: pd.DataFrame) -> tuple[go.Figure, list[str]]:
    fig = go.Figure()
    notes = []
    for c in DRY_COMPOUNDS:
        g = r[(r[f"{c.lower()}_laps"] >= 40) & r["track_temp_c"].notna()]
        if len(g) < 4:
            continue
        fig.add_trace(go.Scatter(x=g["track_temp_c"], y=g[f"{c.lower()}_wear"], mode="markers", name=c.title(),
                                 marker=dict(color=COMPOUND_COLOURS[c], symbol=COMPOUND_SYMBOL[c], size=10,
                                             line=dict(color="#16161d", width=1.5)),
                                 text=g["event"].map(_short), hovertemplate="%{text}: %{x:.1f} °C, %{y:+.3f} s/lap<extra></extra>"))
        res = stats.linregress(g["track_temp_c"], g[f"{c.lower()}_wear"])
        xs = np.linspace(g["track_temp_c"].min(), g["track_temp_c"].max(), 20)
        fig.add_trace(go.Scatter(x=xs, y=res.intercept + res.slope * xs, mode="lines", showlegend=False,
                                 line=dict(color=COMPOUND_COLOURS[c], width=1.5, dash="dot"), hoverinfo="skip"))
        rho = stats.spearmanr(g["track_temp_c"], g[f"{c.lower()}_wear"])
        notes.append(f"{c.title()}: {res.slope * 10:+.3f} s/lap of wear per +10 °C track temperature "
                     f"(Spearman ρ = {rho.statistic:.2f}, p = {rho.pvalue:.2f}, n = {len(g)} races).")
    fig.update_xaxes(title="Mean track temperature during the race (°C)")
    fig.update_yaxes(title="Wear (s per lap of tyre age)")
    return _layout(fig, "Is wear higher on hotter tracks?",
                   "One point per race. Circuits also differ in layout and compound choice, so this is an association, "
                   "not a controlled effect.", height=460), notes


def fig_circuit_bars(r: pd.DataFrame, col: str, title: str, xlabel: str, colour: str) -> go.Figure:
    g = r.dropna(subset=[col]).sort_values(col)
    fig = go.Figure(go.Bar(x=g[col], y=g["event"].map(_short), orientation="h", marker=dict(color=colour, cornerradius=4),
                           text=g[col].map(lambda v: f"{v:.1f}" if abs(v) >= 1 else f"{v:+.2f}"), textposition="outside",
                           textfont=dict(color=TEXT), hovertemplate="%{y}: %{x:.2f}<extra></extra>"))
    fig.update_xaxes(title=xlabel, range=[min(0, g[col].min() * 1.2), g[col].max() * 1.18])
    return _layout(fig, title, "", height=max(420, 24 * len(g) + 140), margin=dict(l=130, r=40, t=60, b=60))


def season_summary(races: pd.DataFrame, cards: pd.DataFrame) -> dict:
    """Everything the season page shows, as data: used by the HTML export and the app."""
    r = races.sort_values("round").copy()
    wet = r["wet_laps_share"].fillna(0) > WET_RACE_SHARE
    wet_note = (f"Excluded from the wear charts: {', '.join(r.loc[wet, 'event'].map(_short))} "
                f"(more than {WET_RACE_SHARE:.0%} of laps wet, so a drying track and tyre wear cannot be separated)."
                if wet.any() else "")
    dry = r[~wet]
    wt, temp_notes = fig_wear_vs_temperature(dry)
    if wet_note:
        temp_notes.append(wet_note)
    one_stop = r["one_stop_share"].mean() * 100
    kpis = [
        (f"{len(r)}", "Races analysed"),
        (f"{int(r['clean_laps'].sum()):,}", "Clean laps modelled"),
        (f"{one_stop:.0f}%", "Finishers on a one-stop (average race)"),
        (f"{r['green_pit_loss_s'].median():.1f} s", "Median green-flag pit loss"),
        (f"{r['traffic_close_s'].median():+.2f} s/lap", "Median cost of running within 1 s"),
    ]
    for c in DRY_COMPOUNDS:
        v = dry.loc[dry[f"{c.lower()}_laps"] >= 40, f"{c.lower()}_wear"]
        if len(v):
            kpis.append((f"{v.median():+.3f}", f"Median {c.lower()} wear, s/lap"))
    c = cards.copy()
    c["lost"] = c[["timing_cost_tyres_s", "vs_field_plan_s"]].clip(lower=0).max(axis=1)
    worst = c[c["pos"] <= 10].sort_values("lost", ascending=False).head(12)
    worst_tab = worst[["event", "pos", "driver", "team", "plan", "field_plan", "timing_cost_tyres_s", "vs_field_plan_s"]].rename(
        columns={"event": "Race", "pos": "Pos", "driver": "Driver", "team": "Team", "plan": "Plan run",
                 "field_plan": "Field's plan", "timing_cost_tyres_s": "Timing cost (s)", "vs_field_plan_s": "vs field's plan (s)"})
    race_tab = r[["round", "event", "track_temp_c", "soft_wear", "medium_wear", "hard_wear", "green_pit_loss_s",
                  "one_stop_share", "sc_periods", "vsc_periods", "red_flags", "clean_laps"]].rename(columns={
        "round": "Rd", "event": "Race", "track_temp_c": "Track °C", "soft_wear": "Soft wear", "medium_wear": "Medium wear",
        "hard_wear": "Hard wear", "green_pit_loss_s": "Pit loss (s)", "one_stop_share": "One-stop share",
        "sc_periods": "SC", "vsc_periods": "VSC", "red_flags": "Red", "clean_laps": "Clean laps"})
    return {"races": r, "dry": dry, "kpis": kpis, "temp_fig": wt, "temp_notes": temp_notes,
            "worst": worst_tab, "race_table": race_tab}


def build_season_report(year: int, races: pd.DataFrame, cards: pd.DataFrame, out_dir: Path = REPORT_DIR) -> Path:
    first = [True]

    def fig_html(fig):
        inc = bool(first[0])
        first[0] = False
        return fig.to_html(full_html=False, include_plotlyjs=inc, config={"displaylogo": False, "responsive": True})

    S = season_summary(races, cards)
    r, dry, wt, temp_notes, worst_tab, race_tab = (S["races"], S["dry"], S["temp_fig"], S["temp_notes"],
                                                    S["worst"], S["race_table"])
    kpi_html = "".join(f"<div class='kpi'><div class='v'>{v}</div><div class='l'>{l}</div></div>" for v, l in S["kpis"])
    links = "".join(
        f"<li><a href='{year}_{int(x['round']):02d}_{x['event'].lower().replace(' ', '_')}.html'>R{int(x['round'])} {html.escape(x['event'])}</a></li>"
        for _, x in r.iterrows())
    body = f"""<main>
<h1>{year} season: tyre wear and strategy cost across every race</h1>
<p class="muted">Real timing data for every completed race; one race model per event (driver + lap fixed effects).
Click a race below for its full report.</p>
<div class="kpis">{kpi_html}</div>
<div class="card">{fig_html(fig_wear_by_circuit(dry))}</div>
<div class="card">{fig_html(wt)}</div>
<ul>{''.join(f'<li>{html.escape(n)}</li>' for n in temp_notes)}</ul>
<div class="grid2">
<div class="card">{fig_html(fig_circuit_bars(r, 'green_pit_loss_s', 'Pit stop cost by circuit', 'Seconds lost to cars staying out (green flag)', NEUTRAL))}</div>
<div class="card">{fig_html(fig_circuit_bars(r, 'traffic_close_s', 'Cost of following within 1 s', 's/lap vs clear air', '#e76624'))}</div>
</div>
<h2>Costliest strategy calls (top-10 finishers)</h2>
<p>Largest of: pit timing cost on tyre wear alone, and the time the field's most common plan would have saved.</p>
{_table(worst_tab, {"Timing cost (s)": "{:.1f}", "vs field's plan (s)": "{:+.1f}"})}
<h2>Every race</h2>
{_table(race_tab, {"Track °C": "{:.1f}", "Soft wear": "{:+.3f}", "Medium wear": "{:+.3f}", "Hard wear": "{:+.3f}",
                   "Pit loss (s)": "{:.1f}", "One-stop share": "{:.0%}"})}
<h3>Race reports</h3><ul class="links">{links}</ul>
</main>"""
    doc = (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>{year} season tyre wear</title><style>{CSS} a{{color:#338ced}} ul.links{{columns:3}}</style></head><body>{body}</body></html>")
    path = out_dir / f"season_{year}.html"
    path.write_text(doc, encoding="utf-8")
    return path
