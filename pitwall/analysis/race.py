"""Race and sprint analyses. Every function returns a list of answer blocks with a written summary."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .. import blocks as B
from ..charts import ACCENT, COMPOUND_SYMBOL, MUTED, driver_line, driver_marker, lap_tick, style
from ..data.session import COMPOUND_COLOURS, Session
from .common import clean_race_laps, gaps_to_leader, neutralised_laps, pick_drivers, positions_by_lap


def _hms(seconds: float) -> str:
    h, rem = divmod(float(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:06.3f}" if h else f"{int(m)}:{s:06.3f}"


def classification(ses: Session) -> pd.DataFrame:
    r = ses.results
    if r.empty:
        return r
    out = r.copy()
    g = ses.grid
    out = out.merge(g, on="driver_number", how="left") if len(g) else out.assign(grid=np.nan)
    win_laps = out["number_of_laps"].max()
    win_time = out.loc[out["position"] == 1, "duration"]
    win_time = float(win_time.iat[0]) if len(win_time) and pd.notna(win_time.iat[0]) else np.nan

    def time_txt(row):
        if row["status"] != "Finished":
            return row["status"]
        if row["position"] == 1:
            return _hms(win_time) if np.isfinite(win_time) else "–"
        down = int(win_laps - row["number_of_laps"]) if pd.notna(row["number_of_laps"]) else 0
        if down > 0:
            return f"+{down} lap{'s' if down > 1 else ''}"
        gap = pd.to_numeric(row["gap_to_leader"], errors="coerce")
        return f"+{gap:.3f}s" if pd.notna(gap) else "–"

    out["time"] = out.apply(time_txt, axis=1)
    out["gained"] = out["grid"] - out["position"]
    return out


def overview(ses: Session, **_) -> list[dict]:
    c = classification(ses)
    if c.empty:
        return [B.notice(f"No classification is published for {ses.ref.label} yet.", "warning")]
    fin = c[c["status"] == "Finished"]
    w = c.iloc[0]
    p2 = c.iloc[1] if len(c) > 1 else None
    best = ses.best_laps()
    fl = best.iloc[0] if len(best) else None
    _, periods = neutralised_laps(ses)
    kinds = pd.Series([p.kind for p in periods]).value_counts().to_dict()
    gain = c.dropna(subset=["gained"]).sort_values("gained", ascending=False)
    top_gain = gain.iloc[0] if len(gain) and gain["gained"].iat[0] > 0 else None
    dnfs = c[c["status"] != "Finished"]["code"].tolist()
    finishers = set(c.loc[c["status"] == "Finished", "driver_number"])
    st_fin = ses.stints[ses.stints["driver_number"].isin(finishers)]
    stops = st_fin.groupby("driver_number")["stint"].max().sub(1)

    lines = [f"**{w['name']}** ({w['team']}) won the {ses.ref.year} {ses.ref.gp}"
             + (f" {ses.ref.name.lower()}" if ses.ref.name == "Sprint" else "")
             + (f" from P{int(w['grid'])} on the grid" if pd.notna(w.get("grid")) else "")
             + (f", {float(p2['gap_to_leader']):.3f} s ahead of {p2['name']}" if p2 is not None and pd.notna(pd.to_numeric(p2['gap_to_leader'], errors='coerce')) else "")
             + "."]
    if len(c) > 2:
        lines.append(f"Podium: {', '.join(c['code'].head(3))}.")
    if fl is not None:
        lines.append(f"Fastest lap: **{fl['code']}** {B.fmt_lap(fl['lap_time_s'])} on lap {int(fl['lap'])}"
                     + (f" ({fl['compound'].title()}, {int(fl['tyre_age'])} laps old)." if pd.notna(fl.get("tyre_age")) else "."))
    if top_gain is not None:
        lines.append(f"Biggest climber: **{top_gain['code']}**, P{int(top_gain['grid'])} → P{int(top_gain['position'])} "
                     f"(+{int(top_gain['gained'])}).")
    neut = [f"{v} × {k.replace('_', ' ').replace('vsc', 'VSC').replace('safety car', 'safety car')}" for k, v in kinds.items()]
    if neut:
        lines.append("Neutralisations: " + ", ".join(neut) + ".")
    if dnfs:
        lines.append(f"Did not finish: {', '.join(dnfs)}.")
    if len(stops):
        lines.append(f"Typical strategy: {int(stops.median())} stop{'s' if stops.median() != 1 else ''} "
                     f"({(stops == 1).mean():.0%} of finishers one-stopped).")

    pod = [{"position": int(r["position"]), "code": r["code"], "name": r["name"], "team": r["team"], "colour": r["colour"],
            "time": r["time"]} for _, r in c.head(3).iterrows()]
    k = [("Winner", w["code"], w["team"]), ("Margin", f"{float(p2['gap_to_leader']):.3f}s" if p2 is not None and pd.notna(pd.to_numeric(p2['gap_to_leader'], errors='coerce')) else "–", f"to {p2['code']}" if p2 is not None else None),
         ("Fastest lap", B.fmt_lap(fl["lap_time_s"]) if fl is not None else "–", fl["code"] if fl is not None else None),
         ("Finishers", f"{len(fin)}/{len(c)}", None)]
    if kinds:
        k.append(("SC / VSC / Red", f"{kinds.get('safety_car', 0)} / {kinds.get('vsc', 0)} / {kinds.get('red_flag', 0)}", None))
    table = c[["position", "code", "name", "team", "grid", "gained", "number_of_laps", "time", "points"]].rename(columns={
        "position": "Pos", "code": "Code", "name": "Driver", "team": "Team", "grid": "Grid", "gained": "+/-",
        "number_of_laps": "Laps", "time": "Time / gap", "points": "Pts"})
    return [B.text("\n\n".join(lines)), B.kpis(k), B.podium(pod),
            *positions(ses, height=520),
            B.table(table, "Classification", formats={"Grid": "{:.0f}", "+/-": "{:+.0f}", "Pts": "{:g}"}, max_rows=30)]


def positions(ses: Session, drivers: list[str] | None = None, height: int = 520, **_) -> list[dict]:
    P = positions_by_lap(ses)
    if P.empty:
        return [B.notice("No lap timing to build a position chart from.", "warning")]
    d = ses.drivers.set_index("code")
    order = ses.finishing_order()
    focus = set(drivers or [])
    fig = go.Figure()
    for code in order:
        g = P[P["code"] == code].sort_values("lap")
        if g.empty or code not in d.index:
            continue
        dim = bool(focus) and code not in focus
        fig.add_trace(go.Scatter(
            x=g["lap"], y=g["position"], mode="lines", name=code, opacity=0.25 if dim else 1,
            line=driver_line(d.at[code, "colour"], bool(d.at[code, "second"]), 1.5 if dim else 2.2),
            hovertemplate=f"{code} · lap %{{x}}: P%{{y}}<extra></extra>"))
    style(fig, height=height, x_title="Lap", y_title="Position")
    fig.update_yaxes(autorange="reversed", dtick=1, range=[len(order) + 0.5, 0.5])
    fig.update_layout(hovermode="x unified" if len(order) <= 6 else "closest")
    return [B.chart(fig, "Lap-by-lap positions", "Lap 0 is the starting grid. Dashed = second driver of a team.")]


def gaps(ses: Session, drivers: list[str] | None = None, **_) -> list[dict]:
    G = gaps_to_leader(ses)
    if G.empty:
        return [B.notice("No lap timing to build a gap chart from.", "warning")]
    pick = pick_drivers(ses, drivers, 8)
    d = ses.drivers.set_index("code")
    fig = go.Figure()
    for code in pick:
        g = G[G["code"] == code].sort_values("lap")
        fig.add_trace(go.Scatter(x=g["lap"], y=g["gap"], mode="lines", name=code,
                                 line=driver_line(d.at[code, "colour"], bool(d.at[code, "second"])),
                                 hovertemplate=f"{code} · lap %{{x}}: +%{{y:.1f}} s<extra></extra>"))
    _, periods = neutralised_laps(ses)
    _shade_periods(fig, ses, periods)
    style(fig, 460, x_title="Lap", y_title="Gap to leader (s)")
    fig.update_yaxes(autorange="reversed")
    blocks = [B.chart(fig, "Gap to the leader", "Shaded: safety car (orange), VSC (yellow), red flag (red).")]
    if drivers and len(drivers) == 2:
        a, b = drivers
        ga = G[G["code"] == a].set_index("lap")["cross"]
        gb = G[G["code"] == b].set_index("lap")["cross"]
        diff = (gb - ga).dt.total_seconds().dropna()
        if len(diff):
            f2 = go.Figure(go.Scatter(x=diff.index, y=diff.values, mode="lines", fill="tozeroy",
                                      line=dict(color=d.at[a, "colour"], width=2),
                                      hovertemplate=f"lap %{{x}}: {b} %{{y:+.2f}} s behind {a}<extra></extra>"))
            style(f2, 320, legend=False, x_title="Lap", y_title=f"{b} behind {a} (s)")
            final = diff.iat[-1]
            blocks.append(B.text(f"At the flag **{b}** was {abs(final):.1f} s {'behind' if final > 0 else 'ahead of'} **{a}**; "
                                 f"the largest gap was {diff.abs().max():.1f} s on lap {int(diff.abs().idxmax())}."))
            blocks.append(B.chart(f2, f"{b} vs {a}, lap by lap"))
    return blocks


def _shade_periods(fig: go.Figure, ses: Session, periods) -> None:
    C = gaps_to_leader(ses)
    if C.empty:
        return
    lead = C.groupby("lap")["cross"].min().sort_index()
    colours = {"safety_car": "rgba(255,140,0,0.13)", "vsc": "rgba(255,210,46,0.12)", "red_flag": "rgba(255,42,42,0.16)"}
    for p in periods:
        laps = lead[(lead >= p.start) & (lead <= p.end + pd.Timedelta(seconds=90))].index
        if len(laps):
            fig.add_vrect(x0=laps.min() - 0.5, x1=laps.max() + 0.5, fillcolor=colours[p.kind], line_width=0, layer="below")


def pace(ses: Session, drivers: list[str] | None = None, **_) -> list[dict]:
    C = clean_race_laps(ses) if ses.ref.is_race else ses.laps.dropna(subset=["lap_time_s"])
    pick = pick_drivers(ses, drivers, 10)
    C = C[C["code"].isin(pick)]
    if C.empty:
        return [B.notice("Not enough clean laps to compare pace.", "warning")]
    d = ses.drivers.set_index("code")
    med = C.groupby("code")["lap_time_s"].median().reindex(pick).dropna().sort_values()
    fig = go.Figure()
    for code in med.index:
        g = C[C["code"] == code]
        col = d.at[code, "colour"]
        fig.add_trace(go.Box(y=g["lap_time_s"], name=code, boxpoints="all", jitter=0.4, pointpos=0,
                             marker=dict(color=col, size=4, opacity=0.55), line=dict(color=col, width=1.5),
                             fillcolor="rgba(0,0,0,0)", customdata=np.stack([g["lap"], g["compound"]], axis=1),
                             hovertemplate=f"{code} lap %{{customdata[0]}} (%{{customdata[1]}}): %{{y:.3f}} s<extra></extra>"))
    style(fig, 460, legend=False, y_title="Lap time (s)")
    lead = med.index[0]
    gap = (med - med.iat[0])
    lines = [f"On clean laps (no pit laps, safety cars or lap 1), **{lead}** had the best median pace at "
             f"{B.fmt_lap(med.iat[0])}."]
    if len(med) > 1:
        lines.append("Gap to that pace: " + ", ".join(f"{c} +{v:.3f}s" for c, v in gap.iloc[1:6].items()) + ".")
    spread = C.groupby("code")["lap_time_s"].std().reindex(med.index)
    lines.append(f"Most consistent: **{spread.idxmin()}** (σ {spread.min():.3f} s). Fuel burn makes laps quicker through "
                 "the race, so compare medians, not the fastest laps.")
    tab = pd.DataFrame({"Driver": med.index, "Median": [B.fmt_lap(v) for v in med], "Gap": [f"+{v:.3f}" for v in gap],
                        "σ (s)": spread.round(3).values, "Clean laps": C.groupby("code").size().reindex(med.index).values})
    return [B.text(" ".join(lines)), B.chart(fig, "Race pace distribution", "Each dot is one clean lap; box = middle 50%."),
            B.table(tab, "Pace ranking")]


def strategy(ses: Session, drivers: list[str] | None = None, **_) -> list[dict]:
    st = ses.stints
    if st.empty:
        return [B.notice("No stint data published.", "warning")]
    order = [c for c in ses.finishing_order() if c in set(st["code"])]
    if drivers:
        order = [c for c in order if c in drivers] or order
    fig = go.Figure()
    seen = set()
    for code in order[::-1]:
        g = st[st["code"] == code]
        for r in g.itertuples():
            comp = r.compound if r.compound in COMPOUND_COLOURS else "UNKNOWN"
            fig.add_trace(go.Bar(
                y=[code], x=[r.lap_end - r.lap_start + 1], base=[r.lap_start - 1], orientation="h",
                marker=dict(color=COMPOUND_COLOURS[comp], line=dict(color="#15151c", width=2)),
                name=comp.title(), legendgroup=comp, showlegend=comp not in seen,
                hovertemplate=f"{code} stint {r.stint}: {comp.title()} laps {r.lap_start}-{r.lap_end}"
                              f"{' (used, ' + str(r.age_start) + ' laps)' if r.age_start else ' (new)'}<extra></extra>"))
            seen.add(comp)
    style(fig, max(360, 26 * len(order) + 120), x_title="Lap")
    fig.update_layout(barmode="overlay", bargap=0.35)
    res = ses.results
    fin = set(res.loc[res["status"] == "Finished", "code"]) if len(res) else set(st["code"])
    st_fin = st[st["code"].isin(fin)]
    stops = st_fin.groupby("code")["stint"].max().sub(1)
    seq = st_fin.groupby("code")["compound"].apply(lambda s: "-".join(x[0] for x in s))
    common = seq.value_counts()
    lines = [f"Most common plan among finishers: **{common.index[0]}** ({common.iat[0]} cars). "
             f"{(stops == 1).mean():.0%} one-stopped, {(stops == 2).mean():.0%} two-stopped. "
             "A tyre change during a red flag counts as a stint."]
    blocks = [B.text(" ".join(lines)), B.chart(fig, "Tyre strategy", "Bars show each stint; ordered by finishing position.")]
    p = ses.pits.dropna(subset=["stop_s"]) if "stop_s" in ses.pits else pd.DataFrame()
    if len(p):
        fastest = p.sort_values("stop_s").head(10)
        blocks.append(B.table(fastest[["code", "lap", "stop_s", "lane_s"]].rename(columns={
            "code": "Driver", "lap": "Lap", "stop_s": "Stationary (s)", "lane_s": "Pit lane (s)"}),
            "Quickest pit stops", formats={"Stationary (s)": "{:.1f}", "Pit lane (s)": "{:.1f}"}))
    return blocks


def fastest(ses: Session, drivers: list[str] | None = None, **_) -> list[dict]:
    L = ses.laps.dropna(subset=["lap_time_s"])
    if L.empty:
        return [B.notice("No timed laps.", "warning")]
    best = ses.best_laps()
    if drivers:
        best = best[best["code"].isin(drivers)]
    sec = L.groupby("code")[["s1", "s2", "s3"]].min()
    ideal = sec.sum(axis=1)
    top = L.groupby("code")[["st_speed", "i1_speed", "i2_speed"]].max()
    t = best[["code", "team", "lap", "lap_time_s", "compound", "tyre_age"]].copy()
    t["ideal"] = t["code"].map(ideal)
    t["lost"] = t["lap_time_s"] - t["ideal"]
    t["top_speed"] = t["code"].map(top["st_speed"])
    t["gap"] = t["lap_time_s"] - t["lap_time_s"].min()
    tab = pd.DataFrame({"Driver": t["code"], "Team": t["team"], "Best": t["lap_time_s"].map(B.fmt_lap),
                        "Gap": t["gap"].map(lambda v: f"+{v:.3f}" if v > 0 else "–"), "Lap": t["lap"],
                        "Tyre": t["compound"].str.title() + " (" + t["tyre_age"].fillna(0).astype(int).astype(str) + ")",
                        "Ideal (best sectors)": t["ideal"].map(B.fmt_lap), "Left on table": t["lost"].map(lambda v: f"{v:.3f}"),
                        "Speed trap (km/h)": t["top_speed"]})
    d = ses.drivers.set_index("code")
    ts = top["st_speed"].dropna().sort_values(ascending=False).head(20)
    fig = go.Figure(go.Bar(x=ts.index, y=ts.values, marker_color=[d.at[c, "colour"] if c in d.index else MUTED for c in ts.index],
                           hovertemplate="%{x}: %{y} km/h<extra></extra>"))
    style(fig, 340, legend=False, y_title="Speed trap (km/h)")
    fig.update_yaxes(range=[ts.min() - 8, ts.max() + 3])
    b = t.iloc[0]
    sec_best = {s: (sec[s].idxmin(), sec[s].min()) for s in ("s1", "s2", "s3")}
    text = (f"Fastest lap: **{b['code']}** {B.fmt_lap(b['lap_time_s'])} (lap {int(b['lap'])}). "
            f"Best sectors: S1 {sec_best['s1'][0]} {sec_best['s1'][1]:.3f}, S2 {sec_best['s2'][0]} {sec_best['s2'][1]:.3f}, "
            f"S3 {sec_best['s3'][0]} {sec_best['s3'][1]:.3f}; the ideal lap from the best sectors of anyone is "
            f"{B.fmt_lap(sum(v for _, v in sec_best.values()))}. Top speed: **{ts.index[0]}** {ts.iat[0]:.0f} km/h.")
    return [B.text(text), B.table(tab, "Fastest laps"), B.chart(fig, "Speed trap")]


def race_control(ses: Session, **_) -> list[dict]:
    rc = ses.race_control
    if rc.empty:
        return [B.notice("No race control messages published.", "warning")]
    msg = rc["message"].fillna("").str.upper()
    key = msg.str.contains("SAFETY CAR|VSC|RED FLAG|PENALTY|INVESTIGAT|DISQUALIF|RETIRED|BLACK AND|CHEQUERED|DELETED")
    key &= ~msg.str.contains("NO FURTHER|NOTED")
    k = rc[key].copy()
    pen = rc[msg.str.contains("PENALTY") & ~msg.str.contains("NO FURTHER")]
    _, periods = neutralised_laps(ses)
    lines = [f"{len(rc)} race control messages; {len(periods)} neutralisation period(s), "
             f"{len(pen)} penalty decision(s), {msg.str.contains('DELETED').sum()} lap time(s) deleted for track limits."]
    tab = k[["lap", "category", "message"]].rename(columns={"lap": "Lap", "category": "Type", "message": "Message"})
    blocks = [B.text(" ".join(lines)), B.table(tab, "Key race control messages", max_rows=60)]
    if len(ses.weather):
        blocks += weather(ses)
    return blocks


def weather(ses: Session, **_) -> list[dict]:
    w = ses.weather
    if w.empty:
        return [B.notice("No weather data published.", "warning")]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=w["date"], y=w["track_temperature"], name="Track °C", line=dict(color=ACCENT, width=2)))
    fig.add_trace(go.Scatter(x=w["date"], y=w["air_temperature"], name="Air °C", line=dict(color="#4aa3ff", width=2, dash="dash")))
    rain = w[w["rainfall"].fillna(0) > 0]
    if len(rain):
        fig.add_trace(go.Scatter(x=rain["date"], y=rain["track_temperature"], mode="markers", name="Rain",
                                 marker=dict(color="#7fd0ff", symbol="triangle-down", size=9)))
    style(fig, 300, y_title="°C")
    txt = (f"Track {w['track_temperature'].min():.0f}–{w['track_temperature'].max():.0f} °C, air "
           f"{w['air_temperature'].min():.0f}–{w['air_temperature'].max():.0f} °C, humidity ~{w['humidity'].median():.0f}%, "
           f"wind up to {w['wind_speed'].max():.1f} m/s. "
           + ("Rain was recorded." if len(rain) else "No rain recorded."))
    return [B.text(txt), B.chart(fig, "Weather")]


def overtakes(ses: Session, **_) -> list[dict]:
    o = ses.overtakes
    c = classification(ses)
    blocks = []
    if len(o):
        made = o["overtaker"].value_counts()
        lost = o["overtaken"].value_counts()
        codes = list(dict.fromkeys(list(made.index) + list(lost.index)))
        df = pd.DataFrame({"made": made.reindex(codes).fillna(0), "lost": lost.reindex(codes).fillna(0)})
        df = df.sort_values("made", ascending=False).head(20)
        fig = go.Figure([go.Bar(x=df.index, y=df["made"], name="Overtakes made", marker_color="#2fd17a"),
                         go.Bar(x=df.index, y=-df["lost"], name="Times overtaken", marker_color="#ff5c5c")])
        style(fig, 360, y_title="Count")
        fig.update_layout(barmode="relative")
        blocks += [B.text(f"{len(o)} on-track position changes recorded. Most overtakes: **{made.index[0]}** ({int(made.iat[0])})."),
                   B.chart(fig, "Overtakes", "Position changes between timing loops, including some lapped cars and pit-cycle moves.")]
    if len(c) and c["grid"].notna().any():
        g = c.dropna(subset=["grid"]).sort_values("gained", ascending=False)
        fig = go.Figure(go.Bar(x=g["code"], y=g["gained"], marker_color=np.where(g["gained"] >= 0, "#2fd17a", "#ff5c5c"),
                               hovertemplate="%{x}: %{y:+} places<extra></extra>"))
        style(fig, 320, legend=False, y_title="Places gained (grid → finish)")
        blocks.append(B.chart(fig, "Places gained from the grid"))
    return blocks or [B.notice("No overtaking data for this session.", "warning")]


LAP_METRICS = {"lap_time": ("Lap time (s)", "lap_time_s"), "sector_1": ("Sector 1 (s)", "s1"), "sector_2": ("Sector 2 (s)", "s2"),
               "sector_3": ("Sector 3 (s)", "s3"), "speed_trap": ("Speed trap (km/h)", "st_speed"),
               "position": ("Position", None), "gap_to_leader": ("Gap to leader (s)", None), "gap_between": ("Gap (s)", None),
               "tyre_age": ("Tyre age (laps)", "tyre_age")}


def lap_chart(ses: Session, drivers: list[str] | None = None, metric: str = "lap_time", lap_from: int | None = None,
              lap_to: int | None = None, include_pit_laps: bool = False, **_) -> list[dict]:
    """One metric per lap for chosen drivers and laps: the chart a user describes in words."""
    metric = metric if metric in LAP_METRICS else "lap_time"
    label, col = LAP_METRICS[metric]
    pick = pick_drivers(ses, drivers, 4)
    d = ses.drivers.set_index("code")
    if metric in ("position",):
        data = positions_by_lap(ses).rename(columns={"position": "value"})
    elif metric in ("gap_to_leader", "gap_between"):
        data = gaps_to_leader(ses).rename(columns={"gap": "value"})
    else:
        L = ses.laps.copy()
        if not include_pit_laps:
            L = L[~L["pit_in"] & ~L["pit_out"]]
        data = L.assign(value=L[col])
    data = data[data["code"].isin(pick)].dropna(subset=["value"])
    if lap_from:
        data = data[data["lap"] >= int(lap_from)]
    if lap_to:
        data = data[data["lap"] <= int(lap_to)]
    fig = go.Figure()
    if metric == "gap_between" and len(pick) >= 2:
        a, b = pick[:2]
        xa = data[data["code"] == a].set_index("lap")["cross"]
        xb = data[data["code"] == b].set_index("lap")["cross"]
        diff = (xb - xa).dt.total_seconds().dropna()
        fig.add_trace(go.Scatter(x=diff.index, y=diff.values, mode="lines+markers", name=f"{b} behind {a}",
                                 line=dict(color=d.at[a, "colour"], width=2), fill="tozeroy",
                                 hovertemplate=f"lap %{{x}}: {b} %{{y:+.2f}} s behind {a}<extra></extra>"))
        summary = (f"Gap between {a} and {b}" + (f", laps {lap_from or diff.index.min()}-{lap_to or diff.index.max()}" if len(diff) else "")
                   + (f": from {diff.iat[0]:+.1f} s to {diff.iat[-1]:+.1f} s, largest {diff.abs().max():.1f} s on lap {int(diff.abs().idxmax())}." if len(diff) else ": no data."))
        title = f"Gap: {b} to {a}"
    else:
        for code in pick:
            g = data[data["code"] == code].sort_values("lap")
            fig.add_trace(go.Scatter(x=g["lap"], y=g["value"], mode="lines+markers", name=code,
                                     line=driver_line(d.at[code, "colour"], bool(d.at[code, "second"])),
                                     marker=dict(size=5, color=d.at[code, "colour"]),
                                     hovertemplate=f"{code} lap %{{x}}: %{{y:.3f}}<extra></extra>"))
        stats = data.groupby("code")["value"].agg(["mean", "min", "max", "count"]).reindex(pick).dropna()
        summary = f"{label} per lap" + (f", laps {lap_from or int(data['lap'].min())}-{lap_to or int(data['lap'].max())}" if len(data) else "") + ": " + \
            "; ".join(f"{c} average {r['mean']:.3f}, best {r['min']:.3f} over {int(r['count'])} laps" for c, r in stats.iterrows()) + "."
        title = f"{label}: {' vs '.join(pick)}"
    style(fig, 420, x_title="Lap", y_title=label)
    if metric == "position":
        fig.update_yaxes(autorange="reversed", dtick=1)
    return [B.text(summary), B.chart(fig, title, None if include_pit_laps or metric in ("position", "gap_to_leader", "gap_between")
                                     else "Pit in- and out-laps left out.")]


def without_penalty(ses: Session, code: str, seconds: float) -> dict | None:
    """Where a driver would have been classified without a time penalty added to their race time.

    Only cars on the same lap can be reordered; the counterfactual keeps everything else as it happened
    (the driver might have driven differently without the penalty hanging over them).
    """
    c = classification(ses)
    if c.empty or code not in set(c["code"]):
        return None
    c = c[c["status"] == "Finished"].copy()
    c["gap"] = pd.to_numeric(c["gap_to_leader"], errors="coerce")
    me = c[c["code"] == code]
    if me.empty or pd.isna(me["gap"].iat[0]):
        return None
    laps = me["number_of_laps"].iat[0]
    same = c[(c["number_of_laps"] == laps) & c["gap"].notna()].copy()
    same.loc[same["code"] == code, "gap"] -= seconds
    if code == c.loc[c["position"] == 1, "code"].iat[0]:
        return None
    same = same.sort_values("gap")
    new_pos = int(same.index.get_loc(same.index[same["code"] == code][0])) + int(c[c["number_of_laps"] > laps].shape[0]) + 1
    old_pos = int(me["position"].iat[0])
    i = list(same["code"]).index(code)
    ahead = same.iloc[i - 1] if i > 0 else None
    behind = same.iloc[i + 1] if i + 1 < len(same) else None
    return {"code": code, "seconds": seconds, "actual": old_pos, "without": new_pos,
            "beaten": [x for x in same["code"].iloc[i + 1:] if int(c.loc[c["code"] == x, "position"].iat[0]) < old_pos],
            "margin_behind": float(behind["gap"] - same["gap"].iat[i]) if behind is not None else None,
            "behind": behind["code"] if behind is not None else None,
            "margin_ahead": float(same["gap"].iat[i] - ahead["gap"]) if ahead is not None else None,
            "ahead": ahead["code"] if ahead is not None else None}
