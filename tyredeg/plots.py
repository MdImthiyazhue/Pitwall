"""Plotly figures for the race report.

Conventions: compounds keep Pirelli's sidewall colours (red / yellow / white) AND a
distinct marker shape, so identity never relies on colour alone. One y-axis per
chart; quantities on different scales get their own chart. Neutralisations are
shaded bands, never a second axis.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .config import COMPOUND_COLOURS, DRY_COMPOUNDS

SURFACE = "#16161d"
GRID = "#2b2b36"
TEXT = "#e8e8ee"
MUTED = "#9a9aa8"
NEUTRAL = "#5c5c6b"
HIGHLIGHT = "#338ced"
COMPOUND_SYMBOL = {"SOFT": "circle", "MEDIUM": "diamond", "HARD": "square",
                   "INTERMEDIATE": "triangle-up", "WET": "triangle-down", "UNKNOWN": "x"}
PERIOD_FILL = {"safety_car": "rgba(255,190,0,0.16)", "vsc": "rgba(255,190,0,0.09)", "red_flag": "rgba(232,0,45,0.18)"}
PERIOD_NAME = {"safety_car": "SC", "vsc": "VSC", "red_flag": "Red flag"}


def _rgba(hex_colour: str, alpha: float) -> str:
    h = hex_colour.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def _layout(fig: go.Figure, title: str, subtitle: str = "", height: int = 460, **kw) -> go.Figure:
    margin = kw.pop("margin", dict(l=64, r=28, t=78, b=96))
    fig.update_layout(
        title=dict(text=f"<b>{title}</b>" + (f"<br><span style='font-size:12px;color:{MUTED}'>{subtitle}</span>" if subtitle else ""),
                   x=0, xanchor="left", font=dict(size=16)),
        paper_bgcolor=SURFACE, plot_bgcolor=SURFACE, height=height,
        font=dict(family="Titillium Web, Inter, Segoe UI, system-ui, sans-serif", color=TEXT, size=12),
        margin=margin, hovermode="closest",
        legend=dict(orientation="h", y=-0.16, yanchor="top", x=0, xanchor="left", bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor="#23232d", bordercolor=GRID, font=dict(color=TEXT)), **kw)
    fig.update_xaxes(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID, ticks="outside", tickcolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID, ticks="outside", tickcolor=GRID)
    return fig


def _neutralisation_bands(fig, a):
    """Shade laps on which most of the field was under SC / VSC / red flag."""
    for kind in ("safety_car", "vsc", "red_flag"):
        share = a.laps.groupby("lap")[kind].mean()
        laps = sorted(int(l) for l, v in share.items() if v >= 0.5)
        runs, cur = [], []
        for l in laps:
            if cur and l != cur[-1] + 1:
                runs.append(cur)
                cur = []
            cur.append(l)
        if cur:
            runs.append(cur)
        for r in runs:
            fig.add_vrect(x0=r[0] - 0.5, x1=r[-1] + 0.5, fillcolor=PERIOD_FILL[kind], line_width=0, layer="below",
                          annotation_text=PERIOD_NAME[kind], annotation_position="top left",
                          annotation_font=dict(size=10, color=MUTED))
    return fig


# ----------------------------------------------------------------------------- 1. tyre age
def fig_field_degradation(a) -> go.Figure:
    """Every clean lap of every car, with car pace, race progress and traffic removed, against tyre age."""
    L, T, m = a.laps, a.terms, a.model
    d = L[L["clean"] & L["compound"].isin(DRY_COMPOUNDS)].copy()
    d["tyre_s"] = d["lap_time_s"] - T.loc[d.index, ["progress_s", "base_s", "traffic_s"]].sum(axis=1)
    fig = go.Figure()
    for c in DRY_COMPOUNDS:
        g = d[d["compound"] == c]
        if g.empty:
            continue
        fig.add_trace(go.Scattergl(
            x=g["tyre_age"] + np.random.default_rng(1).uniform(-0.18, 0.18, len(g)), y=g["tyre_s"], mode="markers",
            name=f"{c.title()} laps", legendgroup=c,
            marker=dict(color=COMPOUND_COLOURS[c], symbol=COMPOUND_SYMBOL[c], size=6, opacity=0.45, line=dict(width=0)),
            customdata=np.stack([g["driver"], g["lap"], g["lap_time_s"], g["traffic"]], axis=1),
            hovertemplate="%{customdata[0]} lap %{customdata[1]}<br>tyre age %{x:.0f}<br>"
                          "lap %{customdata[2]:.3f} s · %{customdata[3]}<br>tyre effect %{y:+.2f} s<extra></extra>"))
        if c in m.slopes:
            s, se = m.slopes[c]
            ages = np.arange(1, g["tyre_age"].max() + 1)
            y = m.offset(c) + s * (ages - 1)
            band = 1.645 * se * (ages - 1)
            fig.add_trace(go.Scatter(x=np.r_[ages, ages[::-1]], y=np.r_[y + band, (y - band)[::-1]], fill="toself",
                                     fillcolor=_rgba(COMPOUND_COLOURS[c], 0.16), line=dict(width=0),
                                     hoverinfo="skip", showlegend=False, legendgroup=c))
            fig.add_trace(go.Scatter(x=ages, y=y, mode="lines", line=dict(color=COMPOUND_COLOURS[c], width=2.5),
                                     name=f"{c.title()} model", legendgroup=c,
                                     hovertemplate=f"{c.title()}: %{{y:+.2f}} s at age %{{x}}<extra></extra>"))
            fig.add_annotation(x=ages[-1], y=y[-1], text=f"{c.title()} {s:+.3f} s/lap", showarrow=False,
                               xanchor="left", xshift=6, font=dict(color=TEXT, size=11))
    lo, hi = d["tyre_s"].quantile([0.01, 0.99])
    fig.update_yaxes(title="Tyre effect on lap time (s, vs fresh medium)", range=[lo - 0.4, hi + 0.4])
    fig.update_xaxes(title="Tyre age (laps on the set)")
    return _layout(fig, "How lap time changes as tyres age",
                   f"{len(d)} clean laps; fuel/track progress, car pace and traffic removed by the race model. "
                   "Lines: compound wear with 90% confidence band.", height=540, margin=dict(l=64, r=120, t=78, b=96))


def fig_driver_stints(a, drivers: list[str]) -> go.Figure:
    """Raw lap times per driver, coloured by compound, excluded laps hollow with the reason on hover."""
    L, st = a.laps, a.stints
    fig = go.Figure()
    groups = []
    for i, drv in enumerate(drivers):
        g = L[L["driver"] == drv]
        idx = []
        for c in g["compound"].unique():
            gc = g[g["compound"] == c]
            for clean, sub in ((True, gc[gc["clean"]]), (False, gc[~gc["clean"]])):
                if sub.empty:
                    continue
                col = COMPOUND_COLOURS.get(c, NEUTRAL)
                fig.add_trace(go.Scatter(
                    x=sub["lap"], y=sub["lap_time_s"], mode="markers", visible=i == 0,
                    name=c.title() + ("" if clean else " (excluded)"),
                    marker=dict(color=col if clean else "rgba(0,0,0,0)", size=8, symbol=COMPOUND_SYMBOL.get(c, "circle"),
                                line=dict(color=col, width=1.5)),
                    customdata=np.stack([sub["tyre_age"], sub["exclude_reason"], sub["traffic"],
                                         sub["gap_ahead_s"].round(2)], axis=1),
                    hovertemplate="Lap %{x} · %{y:.3f} s<br>tyre age %{customdata[0]:.0f}<br>"
                                  "%{customdata[1]} · %{customdata[2]} (gap %{customdata[3]} s)<extra></extra>"))
                idx.append(len(fig.data) - 1)
        base = a.terms.loc[g.index, "base_s"].median()
        for _, s in st[st["driver"] == drv].dropna(subset=["slope"]).iterrows():
            laps = np.arange(s["lap_from"], s["lap_to"] + 1)
            ages = s["age_start"] + (laps - s["lap_from"])
            y = base + a.model.offset(s["compound"]) + s["slope"] * (ages - 1) + np.nan_to_num(a.model.progress_at(laps))
            fig.add_trace(go.Scatter(x=laps, y=y, mode="lines", visible=i == 0, showlegend=False,
                                     line=dict(color=COMPOUND_COLOURS.get(s["compound"], NEUTRAL), width=2, dash="dot"),
                                     hovertemplate=f"Stint {s['stint']} fit: {s['slope']:+.3f} s/lap<extra></extra>"))
            idx.append(len(fig.data) - 1)
        groups.append(idx)
    buttons = []
    for i, drv in enumerate(drivers):
        vis = [False] * len(fig.data)
        for j in groups[i]:
            vis[j] = True
        buttons.append(dict(label=drv, method="update", args=[{"visible": vis}]))
    _neutralisation_bands(fig, a)
    fig.update_layout(updatemenus=[dict(buttons=buttons, direction="down", x=1, xanchor="right", y=1.02, yanchor="bottom",
                                        bgcolor="#23232d", bordercolor=GRID, font=dict(color=TEXT))])
    clean = L.loc[L["clean"], "lap_time_s"]
    fig.update_yaxes(title="Lap time (s)", range=[clean.quantile(0.005) - 0.8, clean.quantile(0.995) + 2.5])
    fig.update_xaxes(title="Lap")
    return _layout(fig, "Driver lap times by stint",
                   "Filled = clean lap, hollow = excluded (hover for why). Dotted = stint wear fit plus race progress. "
                   "Pick a driver (top right).", height=520)


# ----------------------------------------------------------------------------- 2. compounds
def fig_compound_comparison(a) -> go.Figure:
    st = a.stints.dropna(subset=["slope"]) if "slope" in a.stints else pd.DataFrame()
    m = a.model
    fig = make_subplots(rows=1, cols=2, column_widths=[0.62, 0.38], horizontal_spacing=0.12,
                        subplot_titles=("Wear rate per stint (s per lap of age)", "Pace when fresh vs medium (s/lap)"))
    comps = [c for c in DRY_COMPOUNDS if c in m.slopes]
    for i, c in enumerate(comps):
        g = st[st["compound"] == c]
        jitter = np.random.default_rng(i).uniform(-0.18, 0.18, len(g))
        fig.add_trace(go.Scatter(
            x=i + jitter, y=g["slope"], mode="markers", name=f"{c.title()} stints", showlegend=False,
            marker=dict(color=COMPOUND_COLOURS[c], symbol=COMPOUND_SYMBOL[c], size=np.clip(g["clean_laps"] / 2 + 5, 6, 18),
                        opacity=0.8, line=dict(color=SURFACE, width=1.5)),
            error_y=dict(type="data", symmetric=False, array=g["slope_hi"] - g["slope"], arrayminus=g["slope"] - g["slope_lo"],
                         color=_rgba(COMPOUND_COLOURS[c], 0.35), thickness=1, width=0),
            customdata=np.stack([g["driver"], g["stint"], g["clean_laps"], g["lap_from"], g["lap_to"]], axis=1),
            hovertemplate="%{customdata[0]} stint %{customdata[1]} (laps %{customdata[3]}-%{customdata[4]})<br>"
                          "%{y:+.3f} s/lap from %{customdata[2]} clean laps<extra></extra>"), 1, 1)
        s, se = m.slopes[c]
        fig.add_trace(go.Scatter(x=[i - 0.32, i + 0.32], y=[s, s], mode="lines", line=dict(color=TEXT, width=3),
                                 showlegend=i == 0, name="Race model (all cars)",
                                 hovertemplate=f"{c.title()} race model {s:+.3f} ± {1.645 * se:.3f} s/lap<extra></extra>"), 1, 1)
        w = m.within_stint_slopes.get(c)
        if w:
            fig.add_trace(go.Scatter(x=[i + 0.4], y=[w[0]], mode="markers",
                                     marker=dict(symbol="line-ew-open", size=18, color=MUTED, line=dict(width=2)),
                                     showlegend=i == 0, name="Within-stint cross-check",
                                     hovertemplate=f"Within-stint estimate {w[0]:+.3f} s/lap<extra></extra>"), 1, 1)
        o, ose = m.offsets.get(c, (0.0, 0.0))
        fig.add_trace(go.Bar(x=[c.title()], y=[o], marker=dict(color=COMPOUND_COLOURS[c], cornerradius=4),
                             error_y=dict(type="data", array=[1.645 * ose], color=MUTED, thickness=1.5), showlegend=False,
                             hovertemplate=f"{c.title()}: %{{y:+.2f}} s/lap vs medium (90% CI ±{1.645 * ose:.2f})<extra></extra>"),
                      1, 2)
    fig.update_xaxes(tickvals=list(range(len(comps))), ticktext=[c.title() for c in comps], row=1, col=1)
    fig.update_yaxes(title="s per lap of tyre age", row=1, col=1)
    fig.update_yaxes(title="s per lap (negative = faster)", row=1, col=2)
    fig.add_hline(y=0, line=dict(color=MUTED, width=1), row=1, col=1)
    for ann in fig.layout.annotations:
        ann.font = dict(size=12, color=MUTED)
    return _layout(fig, "Compounds compared",
                   "Dots: individual stints (size = clean laps, bars = 90% CI). White line: race-wide estimate. "
                   "Right: fresh-tyre pace from comparing cars on different tyres on the same lap.", height=470)


# ----------------------------------------------------------------------------- 3. confounders
def fig_race_progress(a) -> go.Figure:
    """The lap effect (fuel + track evolution + conditions), against the physics fuel line."""
    m, fc = a.model, a.fuel
    laps = m.progress.index.to_numpy()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=laps, y=fc.physics_s_per_lap * (a.race.total_laps - laps), mode="lines",
                             name=f"Fuel burn only (physics, {fc.physics_s_per_lap:.3f} s/lap)",
                             line=dict(color=MUTED, width=2, dash="dash")))
    fig.add_trace(go.Scatter(x=laps, y=m.progress.to_numpy(), mode="lines+markers", name="Measured lap effect (all cars)",
                             line=dict(color=HIGHLIGHT, width=2), marker=dict(size=5),
                             hovertemplate="Lap %{x}: %{y:+.2f} s vs final lap<extra></extra>"))
    _neutralisation_bands(fig, a)
    fig.update_yaxes(title="Seconds slower than on the final lap")
    fig.update_xaxes(title="Lap")
    return _layout(fig, "Fuel and track evolution, measured",
                   "Lap effect from the model: what every car shared on each lap. Steeper than the fuel line means the "
                   "track itself got faster (rubber, temperature). Laps under SC/VSC are interpolated.", height=420)


def fig_track_temperature(a) -> go.Figure:
    t = a.laps.dropna(subset=["track_temp_c"]).groupby("lap")[["track_temp_c", "air_temp_c"]].mean()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=t.index, y=t["track_temp_c"], name="Track", mode="lines", line=dict(color="#e76624", width=2)))
    fig.add_trace(go.Scatter(x=t.index, y=t["air_temp_c"], name="Air", mode="lines", line=dict(color=HIGHLIGHT, width=2)))
    fig.update_yaxes(title="°C")
    fig.update_xaxes(title="Lap")
    return _layout(fig, "Track and air temperature", "A hotter track usually means more thermal degradation.", height=340)


def fig_traffic(a) -> go.Figure:
    m = a.model
    names = {"close": "Within 1 s (Overtake Mode range)", "dirty_air": "1-2 s behind"}
    ks = [k for k in ("close", "dirty_air") if k in m.traffic]
    fig = go.Figure(go.Bar(
        y=[names[k] for k in ks], x=[m.traffic[k][0] for k in ks], orientation="h",
        marker=dict(color=["#e76624", "#d28e05"][:len(ks)], cornerradius=4),
        error_x=dict(type="data", array=[1.645 * m.traffic[k][1] for k in ks], color=MUTED),
        text=[f"{m.traffic[k][0]:+.2f} s/lap" for k in ks], textposition="outside", textfont=dict(color=TEXT),
        hovertemplate="%{y}: %{x:+.2f} s/lap<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=MUTED, width=1))
    share = a.laps["traffic"].value_counts(normalize=True)
    fig.update_xaxes(title="Lap time cost vs clear air (s/lap, 90% CI)")
    return _layout(fig, "What following another car costs",
                   f"Share of all laps: {share.get('close', 0) * 100:.0f}% within 1 s, "
                   f"{share.get('dirty_air', 0) * 100:.0f}% 1-2 s, {share.get('clear', 0) * 100:.0f}% clear.",
                   height=340, margin=dict(l=210, r=60, t=78, b=60))


def fig_fuel_sensitivity(a) -> go.Figure:
    s = a.sensitivity
    fig = go.Figure()
    for c in DRY_COMPOUNDS:
        if c in s:
            fig.add_trace(go.Scatter(x=s["fuel_effect_s_per_lap"], y=s[c], mode="lines+markers", name=f"{c.title()} within-stint",
                                     line=dict(color=COMPOUND_COLOURS[c], width=2), marker=dict(symbol=COMPOUND_SYMBOL[c], size=8)))
        if c in a.model.slopes:
            fig.add_hline(y=a.model.slope(c), line=dict(color=COMPOUND_COLOURS[c], width=1, dash="dot"))
    fig.add_vline(x=a.fuel.physics_s_per_lap, line=dict(color=MUTED, width=1, dash="dash"),
                  annotation_text="physics", annotation_font=dict(color=MUTED, size=10))
    fig.update_xaxes(title="Assumed fuel effect (s per lap of race)")
    fig.update_yaxes(title="Estimated wear (s per lap of age)")
    return _layout(fig, "Does the fuel assumption change the answer?",
                   "Solid: within-stint wear for each assumed fuel effect. Dotted: race model, which needs no fuel assumption.",
                   height=420)


EXCLUSION_LABELS = {
    "clean": "Clean (used)", "opening_laps": "Opening laps 1-3", "post_neutralisation": "After SC/VSC",
    "vsc": "VSC", "safety_car": "Safety car", "red_flag": "Red flag", "blue_flag": "Blue flag (being lapped)",
    "pit_in": "In-lap", "pit_out": "Out-lap", "stint_outlier": "Outlier in stint", "deleted": "Deleted lap",
    "no_time": "No time", "double_yellow": "Double yellow", "wet": "Wet / inters", "tyre_warmup": "Tyre warm-up",
    "slow_lap": "Mistake / incident"}


def fig_exclusions(a) -> go.Figure:
    v = a.laps["exclude_reason"].value_counts()
    v = v.reindex([i for i in v.index if i != "clean"] + ["clean"]).dropna()
    fig = go.Figure(go.Bar(x=v.values, y=[EXCLUSION_LABELS.get(i, i) for i in v.index], orientation="h",
                           marker=dict(color=[HIGHLIGHT if i == "clean" else NEUTRAL for i in v.index], cornerradius=4),
                           text=v.values, textposition="outside", textfont=dict(color=TEXT),
                           hovertemplate="%{y}: %{x} laps<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(title="Driver-laps", range=[0, v.max() * 1.15])
    return _layout(fig, "Which laps can tell us about tyres",
                   f"{int(v.get('clean', 0))} of {int(v.sum())} laps kept; each excluded lap counted once, under its first reason.",
                   height=420, margin=dict(l=170, r=40, t=78, b=60))


# ----------------------------------------------------------------------------- 4. race & strategy
def fig_strategy_timeline(a) -> go.Figure:
    order = a.finishing_order()
    fig = go.Figure()
    seen = set()
    for _, s in a.stints.iterrows():
        if s["driver"] not in order:
            continue
        c = s["compound"]
        fig.add_trace(go.Bar(
            y=[s["driver"]], x=[s["lap_to"] - s["lap_from"] + 1], base=[s["lap_from"] - 1], orientation="h",
            marker=dict(color=COMPOUND_COLOURS.get(c, NEUTRAL), line=dict(color=SURFACE, width=2), cornerradius=4),
            name=c.title(), legendgroup=c, showlegend=c not in seen,
            hovertemplate=f"{s['driver']} stint {s['stint']}: {c.title()}<br>laps {s['lap_from']}-{s['lap_to']}"
                          + ("" if s["fresh"] else " (used set)") + "<extra></extra>"))
        seen.add(c)
    if len(a.stops):
        cheap = a.stops[a.stops["driver"].isin(order) & a.stops["status"].isin(["VSC", "SC"])]
        if len(cheap):
            fig.add_trace(go.Scatter(x=cheap["in_lap"], y=cheap["driver"], mode="markers", name="Stop under VSC/SC",
                                     marker=dict(symbol="star", size=11, color="#ffbe00", line=dict(color=SURFACE, width=1)),
                                     customdata=np.stack([cheap["status"], cheap["loss_s"]], axis=1),
                                     hovertemplate="Stopped under %{customdata[0]} on lap %{x}: "
                                                   "%{customdata[1]:.1f} s lost<extra></extra>"))
    _neutralisation_bands(fig, a)
    fig.update_layout(barmode="overlay", bargap=0.25)
    fig.update_yaxes(categoryorder="array", categoryarray=order[::-1], title=None)
    fig.update_xaxes(title="Lap", range=[0, a.race.total_laps + 0.5])
    return _layout(fig, "Tyre strategies, in finishing order",
                   "Bars are stints; stars mark stops made under VSC/SC (cheaper). Shaded: neutralisations.",
                   height=max(440, 26 * len(order) + 150))


def fig_race_history(a, highlight: list[str]) -> go.Figure:
    """Gap to a constant reference pace (the winner's average lap): the classic race-history chart."""
    L = a.laps.dropna(subset=["lap_time_s"])
    order = a.finishing_order()
    winner = order[0]
    ref = L.loc[L["driver"] == winner, "lap_time_s"].mean()
    fig = go.Figure()
    for d in order[::-1]:
        if d in highlight:
            continue
        g = L[L["driver"] == d].sort_values("lap")
        gap = ref * g["lap"] - g["lap_time_s"].cumsum()
        fig.add_trace(go.Scatter(x=g["lap"], y=gap, mode="lines", name=d, showlegend=False,
                                 line=dict(color=NEUTRAL, width=1), opacity=0.5,
                                 hovertemplate=f"{d} lap %{{x}}: %{{y:+.1f}} s<extra></extra>"))
    for d in highlight:      # drawn last, so on top
        g = L[L["driver"] == d].sort_values("lap")
        if g.empty:
            continue
        gap = (ref * g["lap"] - g["lap_time_s"].cumsum()).to_numpy()
        fig.add_trace(go.Scatter(x=g["lap"], y=gap, mode="lines", name=d, line=dict(color=g["team_colour"].iat[0], width=2.5),
                                 hovertemplate=f"{d} lap %{{x}}: %{{y:+.1f}} s<extra></extra>"))
        fig.add_annotation(x=g["lap"].iat[-1], y=gap[-1], text=d, showarrow=False, xanchor="left", xshift=4,
                           font=dict(color=TEXT, size=11))
    _neutralisation_bands(fig, a)
    fig.update_yaxes(title="Seconds ahead (+) / behind (−) the winner's average pace")
    fig.update_xaxes(title="Lap")
    return _layout(fig, "Race history", f"Reference: {winner}'s average lap. Flat = on that pace; steps down = pit stops.",
                   height=520, margin=dict(l=64, r=60, t=78, b=96))


def fig_stop_losses(a) -> go.Figure:
    s = a.stops[a.stops["status"] != "Repair / long stop"] if len(a.stops) else a.stops
    fig = go.Figure()
    for status, col in (("Green", MUTED), ("VSC", "#ffbe00"), ("SC", "#e76624"), ("Red", "#e8002d")):
        g = s[s["status"] == status] if len(s) else s
        if g.empty:
            continue
        fig.add_trace(go.Scatter(x=g["in_lap"], y=g["loss_s"], mode="markers+text", name=f"{status} stops",
                                 text=g["driver"], textposition="top center", textfont=dict(size=9, color=MUTED),
                                 marker=dict(color=col, size=10, line=dict(color=SURFACE, width=2)),
                                 hovertemplate="%{text} lap %{x}: lost %{y:.1f} s<extra></extra>"))
    green = a.stops.attrs.get("green_median_loss_s", np.nan) if len(a.stops) else np.nan
    if np.isfinite(green):
        fig.add_hline(y=green, line=dict(color=MUTED, dash="dash", width=1),
                      annotation_text=f"typical green-flag stop {green:.1f} s", annotation_font=dict(color=MUTED, size=10))
    _neutralisation_bands(fig, a)
    fig.update_yaxes(title="Time lost to cars that stayed out (s)")
    fig.update_xaxes(title="In-lap")
    return _layout(fig, "What each pit stop really cost",
                   "Measured against the cars that did not stop on those two laps, adjusted for each car's pace. "
                   "Garage repairs left out.", height=440)


# ----------------------------------------------------------------------------- 5. case study
def fig_gap_waterfall(e: dict) -> go.Figure:
    parts = e["parts"]
    labels, vals = list(parts.keys()), list(parts.values())
    total = sum(vals)
    fig = go.Figure(go.Waterfall(
        orientation="h", y=labels + ["Total gap"], x=vals + [total], measure=["relative"] * len(vals) + ["total"],
        text=[f"{v:+.1f} s" for v in vals] + [f"{total:+.1f} s"], textposition="outside", textfont=dict(color=TEXT),
        increasing=dict(marker=dict(color="#e76624")), decreasing=dict(marker=dict(color="#0aac23")),
        totals=dict(marker=dict(color=HIGHLIGHT)), connector=dict(line=dict(color=GRID)),
        hovertemplate="%{y}: %{x:+.1f} s<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    cum = np.cumsum(vals)
    pad = 0.25 * max(abs(v) for v in vals)
    fig.update_xaxes(title=f"Seconds {e['driver']} lost (+) or gained (−) against {e['reference']}",
                     range=[min(cum.min(), total, 0) - pad, max(cum.max(), total, 0) + pad])
    return _layout(fig, f"Where {e['driver']} lost time to {e['reference']}",
                   "Exact split of the real gap. Racing laps are split by the race model; orange = lost, green = gained.",
                   height=440, margin=dict(l=290, r=40, t=78, b=60))


def fig_pit_window(e: dict) -> go.Figure:
    """Modelled race time against first-stop lap, with the plan actually run marked."""
    cf = e["counterfactual"]
    if cf.table.empty:
        fig = go.Figure()
        fig.add_annotation(text="No dry-tyre plan can be priced for this race.<br>" + "<br>".join(cf.notes[-1:]),
                           x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False, font=dict(color=MUTED, size=13))
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        return _layout(fig, f"Pit window - {e['driver']}", "Strategy model not applicable", height=300)
    t = cf.table.assign(first=lambda x: x["pit_laps"].map(lambda p: p[0] if p else np.nan))
    base = t["time_s"].min()
    actual = t[t["is_actual"]]
    lines = [("Best 1-stop", t[t["stops"] == 1], "#d28e05", "solid"),
             ("Best 2-stop", t[t["stops"] == 2], HIGHLIGHT, "dash")]
    if len(actual):
        seq = actual["compounds"].iat[0]
        lines.insert(0, (f"Same compounds as run ({seq.title().replace('-', ' → ')})", t[t["compounds"] == seq], TEXT, "solid"))
    fig = go.Figure()
    for name, g, col, dash in lines:
        if g.empty:
            continue
        b = g.loc[g.groupby("first")["time_s"].idxmin()].sort_values("first")
        fig.add_trace(go.Scatter(x=b["first"], y=b["time_s"] - base, mode="lines", name=name,
                                 line=dict(color=col, width=2.5 if col == TEXT else 2, dash=dash),
                                 customdata=b["plan"], hovertemplate="%{customdata}: +%{y:.1f} s<extra></extra>"))
    if len(actual):
        r = actual.iloc[0]
        fig.add_trace(go.Scatter(x=[r["first"]], y=[r["time_s"] - base], mode="markers+text", name="Plan run",
                                 marker=dict(symbol="x", size=14, color="#e8002d", line=dict(width=1, color=TEXT)),
                                 text=[r["plan"]], textposition="top center", textfont=dict(color=TEXT)))
    top = (actual["time_s"].iat[0] - base + 10) if len(actual) else 40
    fig.update_yaxes(title="Modelled time vs model optimum (s)", range=[-2, max(top, 25)])
    fig.update_xaxes(title="First stop at the end of lap")
    return _layout(fig, f"{e['driver']}: what each first-stop lap would have cost",
                   "Each point: the best plan with that first stop. Uses the real VSC/SC timing, so dips are cheap stops.",
                   height=440)
