"""Season views: championship progression, teammate head-to-heads, one driver's season, tyre wear by circuit."""
from __future__ import annotations

import functools

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .. import blocks as B
from ..charts import MUTED, driver_line, style
from ..config import ROOT
from ..data import catalog, store
from ..data.session import load, readable_colour


def _scoring_sessions(year: int) -> pd.DataFrame:
    s = catalog.completed(year)
    return s[s["session_name"].isin(["Race", "Sprint"])].sort_values("date_start") if len(s) else s


@functools.lru_cache(maxsize=4)
def _standings_table(year: int, teams: bool) -> pd.DataFrame:
    rows = []
    for r in _scoring_sessions(year).itertuples():
        ep = "championship_teams" if teams else "championship_drivers"
        data = pd.DataFrame(store.get(ep, session_key=r.session_key))
        if data.empty:
            continue
        data = data.assign(round=r.round, gp=r.gp, session=r.session_name, date=r.date_start)
        if not teams:
            d = load(int(r.session_key)).drivers.set_index("driver_number")
            data["code"] = data["driver_number"].map(d["code"])
            data["team"] = data["driver_number"].map(d["team"])
            data["colour"] = data["driver_number"].map(d["colour"])
        rows.append(data)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


TEAM_COLOURS_FALLBACK = "#8a8a99"


def standings(year: int, teams: bool = False, drivers: list[str] | None = None, **_) -> list[dict]:
    t = _standings_table(year, teams)
    if t.empty:
        return [B.notice(f"No championship data for {year} yet.", "warning")]
    key = "team_name" if teams else "code"
    last = t[t["date"] == t["date"].max()].sort_values("position_current")
    if not teams:
        last = last.dropna(subset=["code"]).drop_duplicates("code")
    top = last[key].head(10).tolist()
    show = [d for d in (drivers or []) if d in set(t[key])] or top
    fig = go.Figure()
    colours = {}
    if teams:
        d0 = load(int(_scoring_sessions(year)["session_key"].iat[-1])).drivers
        colours = dict(zip(d0["team"], d0["colour"]))
    seen_team = {}
    for k in show:
        g = t[t[key] == k].sort_values("date")
        col = colours.get(k, TEAM_COLOURS_FALLBACK) if teams else (g["colour"].dropna().iat[-1] if g["colour"].notna().any() else TEAM_COLOURS_FALLBACK)
        team = k if teams else g["team"].dropna().iat[-1]
        second = seen_team.get(team, 0) > 0
        seen_team[team] = seen_team.get(team, 0) + 1
        fig.add_trace(go.Scatter(x=g["round"] + np.where(g["session"] == "Sprint", -0.3, 0), y=g["points_current"], name=k,
                                 mode="lines+markers", line=driver_line(col, second), marker=dict(size=5, color=col),
                                 customdata=np.stack([g["gp"], g["session"]], axis=1),
                                 hovertemplate=f"{k} after %{{customdata[0]}} %{{customdata[1]}}: %{{y:g}} pts<extra></extra>"))
    style(fig, 460, x_title="Round", y_title="Points")
    leader = last.iloc[0]
    lines = [f"After round {int(last['round'].max())} of {year}, **{leader[key]}** leads the {'constructors' if teams else 'drivers'}' "
             f"championship with {leader['points_current']:g} points"]
    if len(last) > 1:
        lines[0] += f", {leader['points_current'] - last['points_current'].iat[1]:g} ahead of {last[key].iat[1]}."
    tab = last[[key, "position_current", "points_current"]].rename(columns={key: "Team" if teams else "Driver",
                                                                            "position_current": "Pos", "points_current": "Points"})
    if not teams:
        tab.insert(1, "Team", last["team"].values)
        prev = t[t["date"] < t["date"].max()]
        if len(prev):
            before = prev[prev["date"] == prev["date"].max()].dropna(subset=["code"]).drop_duplicates("code").set_index("code")["points_current"]
            gained = last.drop_duplicates("code").set_index("code")["points_current"] - before
            tab["Last round"] = tab["Driver"].map(gained).map(lambda v: f"+{v:g}" if pd.notna(v) else "–")
    return [B.text(" ".join(lines)), B.chart(fig, f"{year} {'constructors' if teams else 'drivers'}' championship"),
            B.table(tab[["Pos", *[c for c in tab.columns if c != "Pos"]]], "Standings", formats={"Points": "{:g}"}, max_rows=24)]


@functools.lru_cache(maxsize=4)
def _season_results(year: int) -> pd.DataFrame:
    rows = []
    s = catalog.completed(year)
    for r in s[s["session_name"].isin(["Qualifying", "Race"])].itertuples():
        ses = load(int(r.session_key))
        res = ses.results
        if res.empty:
            continue
        rows.append(res[["driver_number", "code", "name", "team", "colour", "position", "status"]].assign(
            round=r.round, gp=r.gp, session=r.session_name, points=res.get("points")))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def teammates(year: int, drivers: list[str] | None = None, team: str | None = None, **_) -> list[dict]:
    R = _season_results(year)
    if R.empty:
        return [B.notice("No results to compare yet.", "warning")]
    out = []
    for (team_name, sess), g in R.groupby(["team", "session"]):
        for rnd, h in g.groupby("round"):
            if len(h) != 2:
                continue
            h = h.sort_values("position")
            ok = h["status"].eq("Finished").all() if sess == "Race" else True
            out.append({"team": team_name, "session": sess, "round": rnd, "ahead": h["code"].iat[0], "behind": h["code"].iat[1], "counts": ok})
    H = pd.DataFrame(out)
    if H.empty:
        return [B.notice("No teammate pairs found.", "warning")]
    rows = []
    for team_name, g in H.groupby("team"):
        codes = sorted(set(g["ahead"]) | set(g["behind"]))
        if len(codes) != 2:
            codes = list(pd.concat([g["ahead"], g["behind"]]).value_counts().index[:2])
        a, b = codes
        q = g[g["session"] == "Qualifying"]
        r = g[(g["session"] == "Race") & g["counts"]]
        pts = R[(R["team"] == team_name) & (R["session"] == "Race")].groupby("code")["points"].sum()
        rows.append({"Team": team_name, "Pair": f"{a} vs {b}", "Quali": f"{(q['ahead'] == a).sum()}–{(q['ahead'] == b).sum()}",
                     "Race": f"{(r['ahead'] == a).sum()}–{(r['ahead'] == b).sum()}",
                     "Points": f"{pts.get(a, 0):g}–{pts.get(b, 0):g}", "_a": a, "_b": b,
                     "_q": (q['ahead'] == a).sum() - (q['ahead'] == b).sum()})
    T = pd.DataFrame(rows)
    if drivers:
        T = T[T["_a"].isin(drivers) | T["_b"].isin(drivers)] if T["_a"].isin(drivers).any() or T["_b"].isin(drivers).any() else T
    if team:
        T = T[T["Team"].str.contains(team, case=False)] if T["Team"].str.contains(team, case=False).any() else T
    lines = []
    for r in T.itertuples():
        qa, qb = map(int, r.Quali.split("–"))
        lead = r._a if qa > qb else r._b
        lines.append(f"**{r.Team}**: {r.Pair} — qualifying {r.Quali}, races {r.Race}, points {r.Points}"
                     + (f" ({lead} ahead on Saturdays)." if qa != qb else "."))
    return [B.text("\n\n".join(lines[:12])), B.table(T.drop(columns=["_a", "_b", "_q"]), f"{year} teammate head-to-heads",
                                                    caption="Race count only includes races both drivers finished.")]


def driver_season(year: int, drivers: list[str], **_) -> list[dict]:
    R = _season_results(year)
    if R.empty or not drivers:
        return [B.notice("Name a driver to see their season.", "info")]
    code = drivers[0]
    g = R[R["code"] == code]
    if g.empty:
        return [B.notice(f"No {year} results for {code}.", "warning")]
    q = g[g["session"] == "Qualifying"].set_index("round")["position"]
    r = g[g["session"] == "Race"].set_index("round")
    rounds = sorted(set(q.index) | set(r.index))
    gp = R.drop_duplicates("round").set_index("round")["gp"]
    col = g["colour"].dropna().iat[-1] if g["colour"].notna().any() else MUTED
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[gp[x].replace(" Grand Prix", "") for x in rounds], y=[q.get(x) for x in rounds], name="Qualifying",
                             mode="markers", marker=dict(color="rgba(0,0,0,0)", size=10, line=dict(color=col, width=2))))
    fig.add_trace(go.Scatter(x=[gp[x].replace(" Grand Prix", "") for x in rounds],
                             y=[r["position"].get(x) if x in r.index and r.at[x, "status"] == "Finished" else None for x in rounds],
                             name="Race finish", mode="lines+markers", line=dict(color=col, width=2), marker=dict(size=9, color=col)))
    style(fig, 380, y_title="Position")
    fig.update_yaxes(autorange="reversed", dtick=2)
    fin = r[r["status"] == "Finished"]
    txt = (f"**{g['name'].iat[0]}** ({g['team'].iat[-1]}) in {year}: {int(r['points'].sum()):g} points from {len(r)} races, "
           f"{(fin['position'] == 1).sum()} wins, {(fin['position'] <= 3).sum()} podiums, best qualifying P{int(q.min()) if len(q) else '–'}, "
           f"average finish P{fin['position'].mean():.1f}; {len(r) - len(fin)} non-finishes.")
    return [B.text(txt), B.chart(fig, f"{code}'s {year} season", "Open circles: qualifying; filled: race finish (non-finishes omitted).")]


def tyre_season(year: int, **_) -> list[dict]:
    races = ROOT / "reports" / f"season_{year}_races.csv"
    cards = ROOT / "reports" / f"season_{year}_scorecards.csv"
    if not races.exists():
        return [B.notice(f"The season-wide tyre study for {year} has not been run yet (`python -m tyredeg season {year}`).", "info")]
    from tyredeg.season_report import fig_circuit_bars, fig_wear_by_circuit, season_summary
    from .tyres import _chart
    S = season_summary(pd.read_csv(races), pd.read_csv(cards) if cards.exists() else pd.DataFrame(
        columns=["pos", "timing_cost_tyres_s", "vs_field_plan_s", "event", "driver", "team", "plan", "field_plan"]))
    k = [(lbl, v) for v, lbl in S["kpis"]]
    return [B.text("Tyre wear, pit loss and traffic cost for every race of the season, from the fuel- and traffic-corrected race models.\n\n"
                   + "\n".join(f"- {n}" for n in S["temp_notes"])),
            B.kpis(k[:8]), _chart(fig_wear_by_circuit(S["dry"])), _chart(S["temp_fig"]),
            _chart(fig_circuit_bars(S["races"], "green_pit_loss_s", "Pit stop cost by circuit", "Seconds lost (green flag)", "#8a8a99")),
            _chart(fig_circuit_bars(S["races"], "traffic_close_s", "Cost of following within 1 s", "s/lap vs clear air", "#e76624")),
            B.table(S["worst"], "Costliest strategy calls (top-10 finishers)", formats={"Timing cost (s)": "{:.1f}", "vs field's plan (s)": "{:+.1f}"})]


_ = readable_colour
