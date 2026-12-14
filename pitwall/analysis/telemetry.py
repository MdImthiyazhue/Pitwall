"""Telemetry: lap traces (speed, throttle, brake, gear, RPM), time delta, turn highlights and track maps.

Charts follow the request: which drivers and laps, which channels, which turns to highlight, and whether to
zoom in on them. `incident` finds the lap, turn and other car of a stewards' incident and shows that lap.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .. import blocks as B
from ..charts import MUTED, style
from ..data import circuit
from ..data import telemetry as T
from ..data.session import Session

CHANNELS = {"speed": ("Speed (km/h)", "km/h", 0.32), "delta": ("Gap (s)", "s", 0.14), "throttle": ("Throttle %", "%", 0.14),
            "brake": ("Brake", "", 0.1), "gear": ("Gear", "", 0.15), "rpm": ("RPM", "", 0.15)}
DEFAULT_CHANNELS = ["speed", "delta", "throttle", "brake", "gear", "rpm"]
WINDOW_M = 140          # half-width of a highlighted turn's band


def _lap_for(ses: Session, number: int, lap: int | None) -> int:
    return int(lap) if lap else T.fastest_lap_number(ses, number)


def _channels(channels: list[str] | None) -> list[str]:
    wanted = [c.lower().strip() for c in (channels or []) if c]
    wanted = ["delta" if c in ("gap", "time delta", "delta time") else c for c in wanted]
    out = [c for c in DEFAULT_CHANNELS if c in wanted]
    return out or DEFAULT_CHANNELS


def _turn_stats(g: pd.DataFrame, at: float) -> dict:
    """Entry, minimum and exit speed around a turn, the braking point and throttle pick-up."""
    d = g["distance"].to_numpy()
    win = (d >= at - 300) & (d <= at + 200)
    seg = g[win]
    if seg.empty:
        return {}
    entry = float(np.interp(at - 250, d, g["speed"]))
    vmin_i = seg["speed"].idxmin()
    # Braking point: walk back from the slowest point to where this braking run began (up to 800 m before).
    pos = g.index.get_loc(vmin_i)
    brake = g["brake"].to_numpy() >= 50                 # on the resampled grid: halfway between 4 Hz samples
    k, start = pos, None
    while k > 0 and d[pos] - d[k] < 800:
        if brake[k]:
            start = k
        elif start is not None and d[start] - d[k] > 45:   # a gap longer than one 4 Hz sample: braking began here
            break
        k -= 1
    after = seg[(seg["distance"] > seg.at[vmin_i, "distance"]) & (seg["throttle"] >= 95)]
    return {"entry": entry, "min": float(seg.at[vmin_i, "speed"]), "min_at": float(seg.at[vmin_i, "distance"]),
            "brake_at": float(d[start]) if start is not None else None,
            "full_throttle_at": float(after["distance"].iat[0]) if len(after) else None,
            "exit": float(np.interp(at + 180, d, g["speed"])), "t_in": float(np.interp(at - 250, d, g["t"])),
            "t_out": float(np.interp(at + 180, d, g["t"]))}


def compare(ses: Session, drivers: list[str], laps: list[int] | None = None, channels: list[str] | None = None,
            highlight_turns: list[int] | None = None, zoom: bool = False, title: str | None = None, **_) -> list[dict]:
    if not drivers:
        drivers = ses.finishing_order()[:2]
    if len(drivers) == 1:
        return single(ses, drivers[0], (laps or [None])[0], channels, highlight_turns, zoom)
    a, b = drivers[:2]
    da, db = ses.driver(a), ses.driver(b)
    laps = list(laps or []) + [None, None]
    la = _lap_for(ses, int(da["driver_number"]), laps[0])
    lb = _lap_for(ses, int(db["driver_number"]), laps[1] if laps[1] is not None else laps[0])
    ta = T.lap_telemetry(ses, int(da["driver_number"]), la)
    tb = T.lap_telemetry(ses, int(db["driver_number"]), lb)
    ga, gb, delta = T.align(ta, tb)
    drift = (tb.attrs["lap_time"] - ta.attrs["lap_time"]) - float(delta[-1])
    delta = delta + drift * ga["distance"].to_numpy() / float(ga["distance"].iat[-1])
    ca, cb = da["colour"], db["colour"]
    if ca.lower() == cb.lower():
        cb = "#cfd3dc"                                  # teammates: keep them apart
    lt_a, lt_b = ta.attrs["lap_time"], tb.attrs["lap_time"]
    turns = circuit.corner_distances(ses.ref, ga)
    hl = [t for t in (highlight_turns or []) if t in turns]
    missing = [t for t in (highlight_turns or []) if t not in turns]
    chans = _channels(channels)

    fig = _trace_figure(ga, [(ga, a, ca, "solid"), (gb, b, cb, "dash")], chans, delta, a, b, turns, hl)
    if zoom and hl:
        lo, hi = min(turns[t] for t in hl) - 450, max(turns[t] for t in hl) + 350
        fig.update_xaxes(range=[max(lo, 0), hi])
    lines = [f"{a} lap {la}: {B.fmt_lap(lt_a)}; {b} lap {lb}: {B.fmt_lap(lt_b)} "
             f"({'same lap' if la == lb else 'different laps'})."]
    turn_rows = []
    for grp in circuit.complexes(turns, hl):
        t = circuit.name(grp)
        at = turns[grp[0]] if len(grp) == 1 else (turns[grp[0]] + turns[grp[-1]]) / 2
        sa, sb = _turn_stats(ga, at), _turn_stats(gb, at)
        if not sa or not sb:
            continue
        gain = (sb["t_out"] - sb["t_in"]) - (sa["t_out"] - sa["t_in"])
        quick = a if gain > 0 else b
        lines.append(f"**{t}:** {a} braked at {sa['brake_at']:.0f} m and slowed to {sa['min']:.0f} km/h; "
                     f"{b} braked at {sb['brake_at']:.0f} m and slowed to {sb['min']:.0f} km/h. "
                     f"{quick} was {abs(gain):.2f} s quicker through the corner (from 250 m before to 180 m after)."
                     if sa["brake_at"] is not None and sb["brake_at"] is not None else
                     f"**{t}:** minimum speed {a} {sa['min']:.0f} km/h, {b} {sb['min']:.0f} km/h; {quick} was "
                     f"{abs(gain):.2f} s quicker through it.")
        for code, s in ((a, sa), (b, sb)):
            turn_rows.append({"Corner": t, "Driver": code, "Entry km/h": s["entry"], "Braking at (m)": s["brake_at"],
                              "Min km/h": s["min"], "Full throttle at (m)": s["full_throttle_at"], "Exit km/h": s["exit"]})
    if missing:
        lines.append(f"Turn {', '.join(map(str, missing))} can't be marked: "
                     + ("no corner map is published for this circuit." if not turns else "this circuit has no such corner."))
    sections = corner_sections(ga["distance"].to_numpy(), delta, turns)
    if len(sections):
        best_a = sections[sections["gain"] > 0.005].nlargest(3, "gain")
        best_b = sections[sections["gain"] < -0.005].nsmallest(3, "gain")
        part = []
        if len(best_a):
            part.append(f"{a} gained most at " + ", ".join(f"{r.section} ({r.gain:.3f} s)" for r in best_a.itertuples()))
        if len(best_b):
            part.append(f"{b} gained most at " + ", ".join(f"{r.section} ({-r.gain:.3f} s)" for r in best_b.itertuples()))
        if part:
            lines.append("**Corner by corner:** " + "; ".join(part) + ".")
    if not hl:
        faster = a if lt_a <= lt_b else b
        lines.insert(1, f"**{faster}** was quicker over the lap by {abs(lt_a - lt_b):.3f} s.")
    vmax_a, vmax_b = ta["speed"].max(), tb["speed"].max()
    lines.append(f"Top speed: {a} {vmax_a:.0f} km/h, {b} {vmax_b:.0f} km/h.")
    blocks = [B.text(" ".join(lines[:1]) + ("\n\n" + "\n\n".join(lines[1:]) if len(lines) > 1 else "")),
              B.chart(fig, title or (f"Telemetry: {a} lap {la} vs {b} lap {lb}" + (f", Turn {', '.join(map(str, hl))} highlighted" if hl else "")),
                      f"Solid = {a}, dashed = {b}." + (" Shaded band: the highlighted turn." if hl else "") + " Samples at ~4 Hz.")]
    if zoom is False and hl:
        lo, hi = min(turns[t] for t in hl) - 450, max(turns[t] for t in hl) + 350
        zf = _trace_figure(ga, [(ga, a, ca, "solid"), (gb, b, cb, "dash")], [c for c in chans if c in ("speed", "delta", "throttle", "brake")],
                           delta, a, b, turns, hl, height=560)
        zf.update_xaxes(range=[max(lo, 0), hi])
        blocks.append(B.chart(zf, f"Close-up: Turn {', '.join(map(str, hl))}", "The same traces, zoomed to the highlighted turn."))
    blocks.append(B.chart(_map(ses, ga, gb, delta, a, b, ca, cb, hl), "Track map" + (f" with Turn {', '.join(map(str, hl))} marked" if hl else ""),
                          "Coloured by who was quicker in each of 25 mini-sectors."))
    if turn_rows:
        blocks.append(B.table(pd.DataFrame(turn_rows), "Corner by corner",
                              formats={"Entry km/h": "{:.0f}", "Braking at (m)": "{:.0f}", "Min km/h": "{:.0f}",
                                       "Full throttle at (m)": "{:.0f}", "Exit km/h": "{:.0f}"}))
    if len(sections):
        tab = sections.assign(who=np.where(sections["gain"] >= 0, a, b), amount=sections["gain"].abs())
        blocks.append(B.table(tab[["section", "from_m", "to_m", "who", "amount"]].rename(columns={
            "section": "Section", "from_m": "From (m)", "to_m": "To (m)", "who": "Quicker", "amount": "Time gained (s)"}),
            f"Time gained corner by corner: {a} vs {b}", formats={"From (m)": "{:.0f}", "To (m)": "{:.0f}", "Time gained (s)": "{:.3f}"}))
    blocks.append(B.kpis([(f"{a} lap {la}", B.fmt_lap(lt_a)), (f"{b} lap {lb}", B.fmt_lap(lt_b)),
                          ("Difference", f"{abs(lt_a - lt_b):.3f}s", f"{a if lt_a <= lt_b else b} faster"),
                          ("Top speed", f"{vmax_a:.0f} / {vmax_b:.0f}", f"{a} / {b} km/h")]))
    return blocks


def corner_sections(dist: np.ndarray, delta: np.ndarray, turns: dict[int, float]) -> pd.DataFrame:
    """Split the lap into one section per corner (complex), from the midpoint before it to the midpoint after it,
    and give the time the first driver gained in each (delta = gap of driver 2 behind driver 1)."""
    if not turns:
        return pd.DataFrame(columns=["section", "from_m", "to_m", "gain"])
    groups = circuit.complexes(turns, list(turns))
    centres = [(turns[g[0]] + turns[g[-1]]) / 2 for g in groups]
    edges = [float(dist[0])] + [(centres[i] + centres[i + 1]) / 2 for i in range(len(centres) - 1)] + [float(dist[-1])]
    d_at = np.interp(edges, dist, delta)
    return pd.DataFrame({"section": [circuit.name(g) for g in groups], "from_m": edges[:-1], "to_m": edges[1:],
                         "gain": np.diff(d_at)})


def _trace_figure(ga, series, chans, delta, a, b, turns, hl, height: int | None = None) -> go.Figure:
    heights = [CHANNELS[c][2] for c in chans]
    fig = make_subplots(rows=len(chans), cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        row_heights=[h / sum(heights) for h in heights])
    x = ga["distance"]
    for g, code, col, dash in series:
        show = True
        for row, c in enumerate(chans, start=1):
            if c == "delta":
                continue
            fig.add_trace(go.Scatter(x=x, y=g[c], name=code, legendgroup=code, showlegend=show,
                                     line=dict(color=col, width=1.8 if c == "speed" else 1.4, dash=dash,
                                               shape="hv" if c in ("gear", "brake") else "linear"),
                                     hovertemplate=f"{code} %{{x:.0f}} m: %{{y:.0f}} {CHANNELS[c][1]}<extra></extra>"), row=row, col=1)
            show = False
    if "delta" in chans:
        row = chans.index("delta") + 1
        fig.add_trace(go.Scatter(x=x, y=delta, name=f"Gap {b} − {a}", line=dict(color="#e9e9f0", width=1.6), fill="tozeroy",
                                 fillcolor="rgba(233,233,240,0.07)", showlegend=False,
                                 hovertemplate=f"%{{x:.0f}} m: {b} %{{y:+.3f}} s vs {a}<extra></extra>"), row=row, col=1)
    for row, c in enumerate(chans, start=1):
        name = f"Gap (s), + = {a} ahead" if c == "delta" else CHANNELS[c][0]
        fig.update_yaxes(title_text=name, row=row, col=1, title_font=dict(size=10))
        if c == "brake":
            fig.update_yaxes(showticklabels=False, row=row, col=1)
    for t in hl:
        fig.add_vrect(x0=turns[t] - WINDOW_M, x1=turns[t] + WINDOW_M, fillcolor="rgba(255,42,42,0.12)", line_width=0, layer="below")
        fig.add_annotation(x=turns[t], y=1.02, yref="paper", text=f"<b>T{t}</b>", showarrow=False, font=dict(color="#ff5c4d", size=12))
    last = -1e9
    for t, dist in sorted(turns.items(), key=lambda kv: kv[1]):   # small turn numbers along the top for orientation
        if t in hl or any(abs(dist - turns[h]) < 160 for h in hl) or dist - last < 160:
            continue                                     # keep labels apart where corners come in quick succession
        last = dist
        fig.add_annotation(x=dist, y=1.0, yref="paper", text=f"T{t}", showarrow=False, font=dict(color=MUTED, size=9))
    style(fig, height or (170 + 110 * len(chans)), x_title=None, margin=dict(l=56, r=20, t=34, b=56))
    fig.update_xaxes(title_text="Distance (m)", row=len(chans), col=1)
    fig.update_layout(hovermode="x unified", legend=dict(y=-0.08))
    return fig


def _map(ses: Session, ga, gb, delta, a, b, ca, cb, hl) -> go.Figure:
    rot = circuit.rotation(ses.ref)
    x, y = circuit.rotate(ga["x"].to_numpy(float), ga["y"].to_numpy(float), rot)
    win = T.minisector_winner(ga, gb)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=y, mode="lines", line=dict(color="#2a2a35", width=14), hoverinfo="skip", showlegend=False))
    for who, code, col in ((0, a, ca), (1, b, cb)):
        fig.add_trace(go.Scatter(x=x, y=np.where(win == who, y, np.nan), mode="lines", name=f"{code} quicker",
                                 line=dict(color=col, width=7), connectgaps=False, hoverinfo="skip"))
    c = circuit.corners(ses.ref)
    if len(c):
        cx, cy = circuit.rotate(c["x"].to_numpy(float), c["y"].to_numpy(float), rot)
        marked = c["number"].isin(hl).to_numpy()
        fig.add_trace(go.Scatter(x=cx[~marked], y=cy[~marked], mode="text", text=[f"{n}{l}" for n, l in zip(c["number"][~marked], c["letter"][~marked])],
                                 textfont=dict(color=MUTED, size=10), showlegend=False, hoverinfo="skip"))
        if marked.any():
            fig.add_trace(go.Scatter(x=cx[marked], y=cy[marked], mode="markers+text", text=[f"T{n}" for n in c["number"][marked]],
                                     textposition="top center", marker=dict(size=26, color="rgba(255,42,42,0.25)", line=dict(color="#ff2a2a", width=2)),
                                     textfont=dict(color="#ff5c4d", size=13), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[x[0]], y=[y[0]], mode="markers", marker=dict(color="#e9e9f0", size=9, symbol="line-ns-open", line=dict(width=3)),
                             showlegend=False, hoverinfo="skip"))
    style(fig, 460)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1)
    return fig


def single(ses: Session, code: str, lap: int | None = None, channels: list[str] | None = None,
           highlight_turns: list[int] | None = None, zoom: bool = False) -> list[dict]:
    d = ses.driver(code)
    lap = _lap_for(ses, int(d["driver_number"]), lap)
    t = T.lap_telemetry(ses, int(d["driver_number"]), lap)
    g = T.align(t, t)[0]
    turns = circuit.corner_distances(ses.ref, g)
    hl = [x for x in (highlight_turns or []) if x in turns]
    chans = [c for c in _channels(channels) if c != "delta"]
    fig = _trace_figure(g, [(g, code, d["colour"], "solid")], chans, np.zeros(len(g)), code, code, turns, hl)
    fig.update_layout(showlegend=False)
    if zoom and hl:
        fig.update_xaxes(range=[max(min(turns[x] for x in hl) - 450, 0), max(turns[x] for x in hl) + 350])
    rot = circuit.rotation(ses.ref)
    mx, my = circuit.rotate(t["x"].to_numpy(float), t["y"].to_numpy(float), rot)
    mp = go.Figure(go.Scatter(x=mx, y=my, mode="markers", marker=dict(color=t["speed"], colorscale="Turbo", size=6,
                              colorbar=dict(title=dict(text="km/h", font=dict(color=MUTED)), tickfont=dict(color=MUTED))),
                              hovertemplate="%{marker.color:.0f} km/h<extra></extra>"))
    style(mp, 460, legend=False)
    mp.update_xaxes(visible=False)
    mp.update_yaxes(visible=False, scaleanchor="x", scaleratio=1)
    txt = [f"**{code}** lap {lap}: {B.fmt_lap(t.attrs['lap_time'])}. Top speed {t['speed'].max():.0f} km/h, minimum "
           f"{t['speed'].min():.0f} km/h; full throttle for {(t['throttle'] >= 98).mean():.0%} of samples."]
    for grp in circuit.complexes(turns, hl):
        s = _turn_stats(g, turns[grp[0]] if len(grp) == 1 else (turns[grp[0]] + turns[grp[-1]]) / 2)
        if s:
            txt.append(f"**{circuit.name(grp)}:** entry {s['entry']:.0f} km/h, minimum {s['min']:.0f} km/h, exit {s['exit']:.0f} km/h"
                       + (f", braking from {s['brake_at']:.0f} m." if s["brake_at"] is not None else "."))
    return [B.text("\n\n".join(txt)), B.chart(fig, f"{code} lap {lap} telemetry" + (f", Turn {', '.join(map(str, hl))} highlighted" if hl else "")),
            B.chart(mp, "Speed around the lap")]


# --------------------------------------------------------------------------- incidents
def _local_to_utc(ses: Session, hhmmss: str) -> pd.Timestamp | None:
    """Race-control and stewards' times are local; convert with the session's GMT offset."""
    from ..data import catalog
    s = catalog.season(ses.ref.year)
    row = s[s["session_key"] == ses.ref.key]
    off = str(row["gmt_offset"].iat[0]) if len(row) and "gmt_offset" in row else "00:00:00"
    sign = -1 if off.startswith("-") else 1
    h, m, *_ = (int(x) for x in off.lstrip("+-").split(":"))
    day = ses.ref.date_start.normalize()
    try:
        local = day + pd.to_timedelta(hhmmss)
    except ValueError:
        return None
    utc = local - sign * pd.Timedelta(hours=h, minutes=m)
    if utc < ses.ref.date_start - pd.Timedelta(hours=2):
        utc += pd.Timedelta(days=1)
    return utc


def _lap_at(ses: Session, number: int, when: pd.Timestamp) -> int | None:
    L = ses.laps[ses.laps["driver_number"] == number].dropna(subset=["lap_start"])
    hit = L[(L["lap_start"] <= when) & (L["lap_end"].fillna(L["lap_start"] + pd.Timedelta(minutes=3)) >= when)]
    return int(hit["lap"].iat[0]) if len(hit) else None


def incident(ses: Session, driver: str, other: str | None = None, **opts) -> list[dict]:
    """Find a driver's incident in this session (lap, turn, other car) and show both cars' telemetry on that lap."""
    from ..knowledge import index as kb
    me = ses.driver(driver)
    num = int(me["driver_number"])
    rc = ses.race_control
    msgs = rc[rc["message"].fillna("").str.contains(rf"\bCAR {num}\b|\({driver}\)", case=False)
              & rc["message"].fillna("").str.contains("INCIDENT|INVESTIGAT|NOTED", case=False)] if len(rc) else rc
    decs = [d for d in kb.decisions() if d["year"] == ses.ref.year and d.get("car") == num
            and ses.ref.gp.split()[0].lower() in d["event"].lower() and d["kind"] == "decision"]
    dec = next((d for d in decs if "no further action" not in (d.get("penalties") or [])), decs[0] if decs else None)
    text = " ".join(filter(None, [dec.get("fact") if dec else None, dec.get("reason") if dec else None]
                         + (list(msgs["message"]) if len(msgs) else [])))
    turn = next((int(m) for m in re.findall(r"\bturn\s*(\d{1,2})\b", text, re.I)), None)
    others = [int(c) for c in re.findall(r"\bcar\s*(\d{1,2})\b", text, re.I) if int(c) != num]
    other_code = other.upper()[:3] if other else (ses.code(others[0]) if others else None)
    when = None
    m = re.search(r"\((\d{2}:\d{2}:\d{2})\)", " ".join(msgs["message"]) if len(msgs) else "") or \
        re.search(r"\bat (\d{2}:\d{2}(?::\d{2})?)\b", dec.get("fact") or "" if dec else "")
    if m:
        hhmmss = m.group(1) if len(m.group(1)) == 8 else m.group(1) + ":00"
        when = _local_to_utc(ses, hhmmss)
    lap = _lap_at(ses, num, when) if when is not None else None
    if lap is None and len(msgs):
        lap = int(msgs["lap"].iat[0])
    if lap is None:
        return [B.notice(f"I couldn't find an incident lap for {driver} in {ses.ref.label}.", "warning")]
    other_lap = _lap_at(ses, int(ses.driver(other_code)["driver_number"]), when) if other_code and when is not None else lap
    summary = [f"**The incident:** {driver}"
               + (f" and {other_code}" if other_code else "") + f", lap {lap}" + (f", Turn {turn}" if turn else "")
               + f", {ses.ref.label}."]
    if dec:
        summary.append(f"Stewards: {dec.get('fact') or dec['title']} → **{', '.join(dec.get('penalties') or [])}**.")
    drivers = [driver] + ([other_code] if other_code else [])
    out = compare(ses, drivers, [lap, other_lap or lap], highlight_turns=[turn] if turn else opts.get("highlight_turns"),
                  channels=opts.get("channels"), zoom=bool(opts.get("zoom")),
                  title=f"Telemetry on the incident lap: {' vs '.join(drivers)}, lap {lap}" + (f", Turn {turn}" if turn else ""))
    out[0] = B.text("\n\n".join(summary) + "\n\n" + out[0]["markdown"])
    return out
