"""Telemetry: lap traces (speed, throttle, brake, gear, RPM), time delta and track dominance maps."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .. import blocks as B
from ..charts import AXIS, GRID, MUTED, style
from ..data import telemetry as T
from ..data.session import Session


def _lap_for(ses: Session, number: int, lap: int | None) -> int:
    return lap if lap else T.fastest_lap_number(ses, number)


def compare(ses: Session, drivers: list[str], laps: list[int] | None = None, **_) -> list[dict]:
    if not drivers:
        drivers = ses.finishing_order()[:2]
    if len(drivers) == 1:
        return single(ses, drivers[0], (laps or [None])[0])
    a, b = drivers[:2]
    da, db = ses.driver(a), ses.driver(b)
    laps = (laps or []) + [None, None]
    want_a = laps[0]
    want_b = laps[1] if laps[1] is not None else laps[0]      # one lap number given: same lap for both
    la = _lap_for(ses, int(da["driver_number"]), want_a)
    lb = _lap_for(ses, int(db["driver_number"]), want_b)
    ta = T.lap_telemetry(ses, int(da["driver_number"]), la)
    tb = T.lap_telemetry(ses, int(db["driver_number"]), lb)
    ga, gb, delta = T.align(ta, tb)
    # Pin the trace to the official lap times: spread the small sampling drift evenly over the lap.
    drift = (tb.attrs["lap_time"] - ta.attrs["lap_time"]) - float(delta[-1])
    delta = delta + drift * ga["distance"].to_numpy() / float(ga["distance"].iat[-1])
    ca, cb = da["colour"], db["colour"]
    if ca.lower() == cb.lower():
        cb = "#cfd3dc"                                  # teammates: keep them apart
    lt_a, lt_b = ta.attrs["lap_time"], tb.attrs["lap_time"]

    fig = make_subplots(rows=6, cols=1, shared_xaxes=True, vertical_spacing=0.025,
                        row_heights=[0.32, 0.14, 0.14, 0.1, 0.15, 0.15])
    x = ga["distance"]
    for g, code, col, dash in ((ga, a, ca, "solid"), (gb, b, cb, "dash")):
        show = True
        for row, col_name, unit in ((1, "speed", "km/h"), (3, "throttle", "%"), (4, "brake", ""), (5, "gear", ""), (6, "rpm", "")):
            fig.add_trace(go.Scatter(x=x, y=g[col_name], name=code, legendgroup=code, showlegend=show,
                                     line=dict(color=col, width=1.8 if row == 1 else 1.4, dash=dash,
                                               shape="hv" if col_name in ("gear", "brake") else "linear"),
                                     hovertemplate=f"{code} %{{x:.0f}} m: %{{y:.0f}} {unit}<extra></extra>"), row=row, col=1)
            show = False
    fig.add_trace(go.Scatter(x=x, y=delta, name=f"Δ {b} − {a}", line=dict(color="#e9e9f0", width=1.6),
                             fill="tozeroy", fillcolor="rgba(233,233,240,0.07)", showlegend=False,
                             hovertemplate=f"%{{x:.0f}} m: {b} %{{y:+.3f}} s vs {a}<extra></extra>"), row=2, col=1)
    for i, name in enumerate(["Speed (km/h)", f"Δ (s), + = {a} ahead", "Throttle %", "Brake", "Gear", "RPM"], start=1):
        fig.update_yaxes(title_text=name, row=i, col=1, title_font=dict(size=10))
    style(fig, 820, x_title=None)
    fig.update_xaxes(title_text="Distance (m)", row=6, col=1)
    fig.update_yaxes(showticklabels=False, row=4, col=1)
    fig.update_layout(hovermode="x unified", legend=dict(y=-0.06))

    win = T.minisector_winner(ga, gb)
    map_fig = _dominance_map(ga, win, a, b, ca, cb)
    n_a = (np.diff(np.r_[-1, win]) != 0).sum()
    final = float(delta[-1])
    faster, slower = (a, b) if lt_a <= lt_b else (b, a)
    seg = np.array_split(np.arange(len(delta)), 3)
    thirds = [float(delta[s[-1]] - delta[s[0]]) for s in seg]
    gains = []
    for name, v in zip(("first", "middle", "final"), thirds):
        if abs(v) >= 0.01:
            gains.append(f"{a if v > 0 else b} gained {abs(v):.3f} s in the {name} third")
    d_delta = np.diff(delta)
    k = 40
    roll = np.convolve(d_delta, np.ones(k), "valid")
    i_max = int(np.argmax(np.abs(roll)))
    where = f"{x.iat[i_max]:.0f}–{x.iat[min(i_max + k, len(x) - 1)]:.0f} m"
    who = a if roll[i_max] > 0 else b
    vmax_a, vmax_b = ta["speed"].max(), tb["speed"].max()
    lines = [f"**{faster}** was quicker: {B.fmt_lap(min(lt_a, lt_b))} vs {B.fmt_lap(max(lt_a, lt_b))} "
             f"({abs(lt_a - lt_b):.3f} s; {a} lap {la}, {b} lap {lb})."]
    if gains:
        sentence = "; ".join(gains)
        lines.append(sentence[0].upper() + sentence[1:] + ".")
    lines.append(f"The biggest single swing was {where}, where **{who}** gained {abs(roll[i_max]):.3f} s.")
    lines.append(f"Top speed: {a} {vmax_a:.0f} km/h, {b} {vmax_b:.0f} km/h. {a} was quicker in "
                 f"{(win == 0).mean():.0%} of the lap distance.")
    if abs(drift) > 0.15:
        lines.append(f"Telemetry is sampled at ~4 Hz; the trace needed a {abs(drift):.2f} s correction to match the official times, "
                     "so read small mid-lap differences with care.")
    k_ = [(f"{a} lap {la}", B.fmt_lap(lt_a)), (f"{b} lap {lb}", B.fmt_lap(lt_b)),
          ("Difference", f"{abs(lt_a - lt_b):.3f}s", f"{faster} faster"), ("Top speed", f"{vmax_a:.0f} / {vmax_b:.0f}", f"{a} / {b} km/h")]
    return [B.text(" ".join(lines)), B.kpis(k_), B.chart(fig, f"Telemetry: {a} vs {b}",
            "Solid = " + a + ", dashed = " + b + ". Brake is on/off as published; samples at ~4 Hz."),
            B.chart(map_fig, "Where each driver was faster", f"Track split into 25 mini-sectors, coloured by the quicker driver.")]


def _dominance_map(ga, win, a, b, ca, cb) -> go.Figure:
    fig = go.Figure()
    x, y = ga["x"].to_numpy(), ga["y"].to_numpy()
    fig.add_trace(go.Scatter(x=x, y=y, mode="lines", line=dict(color="#2a2a35", width=14), hoverinfo="skip", showlegend=False))
    for who, code, col in ((0, a, ca), (1, b, cb)):
        yy = np.where(win == who, y, np.nan)
        fig.add_trace(go.Scatter(x=x, y=yy, mode="lines", name=f"{code} faster", line=dict(color=col, width=7),
                                 connectgaps=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[x[0]], y=[y[0]], mode="markers+text", text=["Start/finish"], textposition="top center",
                             marker=dict(color="#e9e9f0", size=9, symbol="line-ns-open", line=dict(width=3)),
                             textfont=dict(color=MUTED, size=10), showlegend=False, hoverinfo="skip"))
    style(fig, 460)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1)
    return fig


def single(ses: Session, code: str, lap: int | None = None) -> list[dict]:
    d = ses.driver(code)
    lap = _lap_for(ses, int(d["driver_number"]), lap)
    t = T.lap_telemetry(ses, int(d["driver_number"]), lap)
    fig = make_subplots(rows=4, cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[0.45, 0.2, 0.15, 0.2])
    for row, c, name in ((1, "speed", "Speed (km/h)"), (2, "throttle", "Throttle %"), (3, "brake", "Brake"), (4, "gear", "Gear")):
        fig.add_trace(go.Scatter(x=t["distance"], y=t[c], line=dict(color=d["colour"], width=1.6, shape="hv" if c in ("gear", "brake") else "linear"),
                                 showlegend=False, hovertemplate=f"%{{x:.0f}} m: %{{y:.0f}}<extra></extra>"), row=row, col=1)
        fig.update_yaxes(title_text=name, row=row, col=1, title_font=dict(size=10))
    style(fig, 620, legend=False)
    fig.update_xaxes(title_text="Distance (m)", row=4, col=1)
    mp = go.Figure(go.Scatter(x=t["x"], y=t["y"], mode="markers", marker=dict(color=t["speed"], colorscale="Turbo", size=6,
                              colorbar=dict(title=dict(text="km/h", font=dict(color=MUTED)), tickfont=dict(color=MUTED))),
                              hovertemplate="%{marker.color:.0f} km/h<extra></extra>"))
    style(mp, 460, legend=False)
    mp.update_xaxes(visible=False)
    mp.update_yaxes(visible=False, scaleanchor="x", scaleratio=1)
    full = (t["throttle"] >= 98).mean()
    brake = (t["brake"] > 0).mean()
    txt = (f"**{code}** lap {lap}: {B.fmt_lap(t.attrs['lap_time'])}. Top speed {t['speed'].max():.0f} km/h, minimum "
           f"{t['speed'].min():.0f} km/h; full throttle for {full:.0%} of samples and on the brakes for {brake:.0%}.")
    return [B.text(txt), B.chart(fig, f"{code} lap {lap} telemetry"), B.chart(mp, "Speed around the lap")]


def compare_sectors(ses: Session, drivers: list[str], **_) -> list[dict]:
    """Best sectors per driver, as an alternative when telemetry is missing."""
    L = ses.laps
    L = L[L["code"].isin(drivers)] if drivers else L
    sec = L.groupby("code")[["s1", "s2", "s3"]].min()
    sec["ideal"] = sec.sum(axis=1)
    return [B.table(sec.reset_index().rename(columns={"code": "Driver", "s1": "S1", "s2": "S2", "s3": "S3", "ideal": "Ideal lap"}),
                    "Best sectors", formats={"S1": "{:.3f}", "S2": "{:.3f}", "S3": "{:.3f}", "Ideal lap": "{:.3f}"})]


_ = (AXIS, GRID, pd)
