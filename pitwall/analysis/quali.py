"""Qualifying and practice: results by part, gap to pole, and practice long-run pace."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .. import blocks as B
from ..charts import COMPOUND_SYMBOL, style
from ..data.session import COMPOUND_COLOURS, Session


def _parts(v) -> list[float]:
    if isinstance(v, (list, tuple)):
        return [float(x) if x is not None else np.nan for x in v]
    return [float(v)] if v is not None and pd.notna(v) else []


def results(ses: Session, **_) -> list[dict]:
    r = ses.results
    if r.empty:
        return [B.notice(f"No results published for {ses.ref.label}.", "warning")]
    rows = []
    for _, x in r.iterrows():
        q = _parts(x["duration"]) + [np.nan] * 3
        best = np.nanmin(q[:3]) if np.isfinite(q[:3]).any() else np.nan
        rows.append({"pos": x["position"], "code": x["code"], "name": x["name"], "team": x["team"], "colour": x["colour"],
                     "q1": q[0], "q2": q[1], "q3": q[2], "best": best, "laps": x.get("number_of_laps")})
    t = pd.DataFrame(rows)
    pole = t["best"].min()
    t["gap"] = t["best"] - pole
    p = t.iloc[0]
    lines = [f"**{p['name']}** took pole for the {ses.ref.year} {ses.ref.gp}"
             + (" sprint" if "Sprint" in ses.ref.name else "") + f" with {B.fmt_lap(p['best'])} ({p['team']})."]
    if len(t) > 1:
        lines.append(f"{t['code'].iat[1]} was {t['gap'].iat[1]:.3f} s back, {t['code'].iat[2]} {t['gap'].iat[2]:.3f} s.")
    if t["q3"].notna().any():
        q3 = t["q3"].notna().sum()
        lines.append(f"Top {q3} reached Q3; the top 10 were covered by {t['gap'].iloc[:10].max():.3f} s.")
    elim_q1 = t[t["q2"].isna() & t["q1"].notna()]["code"].tolist()
    if elim_q1:
        lines.append(f"Out in Q1: {', '.join(elim_q1)}.")
    fig = go.Figure(go.Bar(x=t["code"], y=t["gap"], marker_color=t["colour"],
                           customdata=np.stack([t["best"].map(B.fmt_lap)], axis=1),
                           hovertemplate="%{x}: %{customdata[0]} (+%{y:.3f} s)<extra></extra>"))
    style(fig, 340, legend=False, y_title="Gap to pole (s)")
    tab = pd.DataFrame({"Pos": t["pos"], "Driver": t["code"], "Team": t["team"], "Q1": t["q1"].map(B.fmt_lap),
                        "Q2": t["q2"].map(B.fmt_lap), "Q3": t["q3"].map(B.fmt_lap), "Gap": t["gap"].map(lambda v: f"+{v:.3f}" if v > 0 else "–")})
    pod = [{"position": int(x["pos"]), "code": x["code"], "name": x["name"], "team": x["team"], "colour": x["colour"],
            "time": B.fmt_lap(x["best"])} for _, x in t.head(3).iterrows()]
    return [B.text(" ".join(lines)), B.podium(pod), B.chart(fig, "Gap to pole"), B.table(tab, "Qualifying classification", max_rows=30)]


def practice(ses: Session, **_) -> list[dict]:
    """Practice: one-lap ranking plus long-run pace (the race simulation runs teams do on Friday)."""
    best = ses.best_laps()
    if best.empty:
        return [B.notice("No timed laps.", "warning")]
    best = best.assign(gap=best["lap_time_s"] - best["lap_time_s"].min())
    fig = go.Figure(go.Bar(x=best["code"], y=best["gap"], marker_color=best["colour"],
                           customdata=np.stack([best["lap_time_s"].map(B.fmt_lap), best["compound"]], axis=1),
                           hovertemplate="%{x}: %{customdata[0]} on %{customdata[1]}<extra></extra>"))
    style(fig, 320, legend=False, y_title="Gap to fastest (s)")
    lr = long_runs(ses)
    lines = [f"Fastest one-lap time: **{best['code'].iat[0]}** {B.fmt_lap(best['lap_time_s'].iat[0])} "
             f"({best['compound'].iat[0].title()}). One-lap times in practice depend on fuel and engine modes, so treat them as a guide."]
    blocks = [B.chart(fig, "One-lap pace")]
    if len(lr):
        top = lr.iloc[0]
        lines.append(f"Best long-run pace: **{top['code']}** averaging {B.fmt_lap(top['avg'])} over {int(top['laps'])} laps on "
                     f"{top['compound'].title()} (wear {top['slope']:+.3f} s/lap).")
        f2 = go.Figure()
        for comp, g in lr.groupby("compound"):
            f2.add_trace(go.Scatter(x=g["code"], y=g["avg"], mode="markers", name=comp.title(),
                                    marker=dict(color=COMPOUND_COLOURS.get(comp, "#888"), symbol=COMPOUND_SYMBOL.get(comp, "circle"),
                                                size=11, line=dict(color="#15151c", width=1.5)),
                                    customdata=np.stack([g["laps"], g["slope"]], axis=1),
                                    hovertemplate="%{x}: %{y:.3f} s avg over %{customdata[0]} laps, %{customdata[1]:+.3f} s/lap<extra></extra>"))
        style(f2, 340, y_title="Average long-run lap (s)")
        blocks += [B.chart(f2, "Long-run pace", "Stints of 5+ consecutive timed laps on one tyre, outliers removed."),
                   B.table(lr.rename(columns={"code": "Driver", "compound": "Tyre", "laps": "Laps", "avg": "Average (s)",
                                              "slope": "Wear (s/lap)"})[["Driver", "Tyre", "Laps", "Average (s)", "Wear (s/lap)"]],
                           "Long runs", formats={"Average (s)": "{:.3f}", "Wear (s/lap)": "{:+.3f}"})]
    return [B.text(" ".join(lines)), *blocks]


def long_runs(ses: Session, min_laps: int = 5) -> pd.DataFrame:
    L = ses.laps.dropna(subset=["lap_time_s"])
    L = L[~L["pit_in"] & ~L["pit_out"]]
    rows = []
    for (code, comp), g in L.groupby(["code", "compound"]):
        g = g.sort_values("lap")
        run = (g["lap"].diff() != 1).cumsum()
        for _, r in g.groupby(run):
            t = r["lap_time_s"]
            t = t[t < t.median() * 1.03]
            if len(t) >= min_laps:
                slope = np.polyfit(np.arange(len(t)), t.to_numpy(), 1)[0]
                rows.append({"code": code, "compound": comp, "laps": len(t), "avg": float(t.mean()), "slope": float(slope)})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.sort_values("avg").drop_duplicates("code").reset_index(drop=True)
