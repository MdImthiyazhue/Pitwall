"""Season views: championship progression, teammate head-to-heads, one driver's season, tyre wear by circuit."""
from __future__ import annotations

import functools

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .. import blocks as B
from ..charts import MUTED, driver_line, style
from ..config import ROOT
from ..data import catalog, freshness, store
from ..data.session import load


def _scoring_sessions(year: int) -> pd.DataFrame:
    s = catalog.completed(year)
    return s[s["session_name"].isin(["Race", "Sprint"])].sort_values("date_start") if len(s) else s


def _standings_table(year: int, teams: bool) -> pd.DataFrame:
    # Cached per data version: rebuilt when a session finishes or an unsettled race may have changed.
    return _standings_table_cached(year, teams, freshness.season_stamp(year))


@functools.lru_cache(maxsize=8)
def _standings_table_cached(year: int, teams: bool, _stamp: tuple = ()) -> pd.DataFrame:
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


def championship_points(year: int) -> pd.Series:
    """Official points per driver code, sprints included (race results alone leave sprint points out)."""
    t = _standings_table(year, False)
    if t.empty:
        return pd.Series(dtype=float)
    return t.dropna(subset=["code"]).sort_values("date").groupby("code")["points_current"].last()


def _season_over(year: int) -> bool:
    s = catalog.season(year)
    return len(s) > 0 and len(catalog.completed(year)) == len(s)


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
    title = f"{'constructors' if teams else 'drivers'}' championship with {leader['points_current']:g} points"
    lines = [f"**{leader[key]}** won the {year} {title}" if _season_over(year)
             else f"After round {int(last['round'].max())} of {year}, **{leader[key]}** leads the {title}"]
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


def _season_results(year: int) -> pd.DataFrame:
    # Cached per data version: rebuilt when a session finishes or an unsettled race may have changed.
    return _season_results_cached(year, freshness.season_stamp(year))


@functools.lru_cache(maxsize=8)
def _season_results_cached(year: int, _stamp: tuple = ()) -> pd.DataFrame:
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
    pts = championship_points(year)
    for team_name, g in H.groupby("team"):
        codes = sorted(set(g["ahead"]) | set(g["behind"]))
        if len(codes) != 2:
            codes = list(pd.concat([g["ahead"], g["behind"]]).value_counts().index[:2])
        a, b = codes
        q = g[g["session"] == "Qualifying"]
        r = g[(g["session"] == "Race") & g["counts"]]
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
    for _, r in T.iterrows():
        qa, qb = map(int, r["Quali"].split("–"))
        lead = r["_a"] if qa > qb else r["_b"]
        ra, rb = map(int, r["Race"].split("–"))
        pa, pb = r["Points"].split("–")
        a_, b_ = r["_a"], r["_b"]
        lines.append(f"**{r['Team']}** ({a_} vs {b_}): qualifying, {a_} ahead {qa} times and {b_} {qb}; races both finished, "
                     f"{a_} ahead {ra} times and {b_} {rb}; points {a_} {pa}, {b_} {pb}."
                     + (f" {lead} had the edge on Saturdays." if qa != qb else ""))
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
    points = championship_points(year).get(code, r["points"].sum())
    wins, podiums, out = int((fin["position"] == 1).sum()), int((fin["position"] <= 3).sum()), len(r) - len(fin)
    txt = (f"**{g['name'].iat[0]}** ({g['team'].iat[-1]}) in {year}: {points:g} championship points (sprints included) from {len(r)} "
           f"Grands Prix, {wins} win{'s' if wins != 1 else ''}, {podiums} podium{'s' if podiums != 1 else ''}"
           + (f", best qualifying P{int(q.min())}" if q.notna().any() else "")
           + (f", average finish P{fin['position'].mean():.1f}" if len(fin) else "")
           + f"; {out} non-finish{'es' if out != 1 else ''}.")
    return [B.text(txt), B.chart(fig, f"{code}'s {year} season", "Open circles: qualifying; filled: race finish (non-finishes omitted).")]


def _circuit_wear(dry: pd.DataFrame, min_laps: int = 40) -> pd.Series:
    """Average wear per circuit (s/lap of age) over the compounds raced there, weighted by clean laps."""
    out = {}
    for _, r in dry.iterrows():
        used = [(r[f"{c}_wear"], r[f"{c}_laps"]) for c in ("soft", "medium", "hard") if r[f"{c}_laps"] >= min_laps and pd.notna(r[f"{c}_wear"])]
        if used:
            out[r["event"].replace(" Grand Prix", "")] = sum(w * n for w, n in used) / sum(n for _, n in used)
    return pd.Series(out, dtype=float).sort_values(ascending=False)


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
    wear = _circuit_wear(S["dry"])
    named = lambda s: ", ".join(f"**{gp}** ({v:+.3f})" for gp, v in s.items())  # noqa: E731
    return [B.text((f"Hardest on tyres in {year} (seconds lost per lap of tyre age, average of the compounds raced): {named(wear.head(5))}. "
                    f"Easiest: {named(wear.tail(4)[::-1])}.\n\n" if len(wear) >= 9 else "")
                   + "From the race models, with fuel burn, track evolution and traffic removed. Track temperature against wear:\n\n"
                   + "\n".join(f"- {n}" for n in S["temp_notes"])),
            B.kpis(k[:8]), _chart(fig_wear_by_circuit(S["dry"])), _chart(S["temp_fig"]),
            _chart(fig_circuit_bars(S["races"], "green_pit_loss_s", "Pit stop cost by circuit", "Seconds lost (green flag)", "#8a8a99")),
            _chart(fig_circuit_bars(S["races"], "traffic_close_s", "Cost of following within 1 s", "s/lap vs clear air", "#e76624")),
            B.table(S["worst"], "Costliest strategy calls (top-10 finishers)", formats={"Timing cost (s)": "{:.1f}", "vs field's plan (s)": "{:+.1f}"})]


# --------------------------------------------------------------------------- season leaderboards
def _race_rows(year: int) -> pd.DataFrame:
    # Cached per data version: rebuilt when a session finishes or an unsettled race may have changed.
    return _race_rows_cached(year, freshness.season_stamp(year))


@functools.lru_cache(maxsize=8)
def _race_rows_cached(year: int, _stamp: tuple = ()) -> pd.DataFrame:
    """One row per driver per Grand Prix race: grid, lap-1 and finishing positions, pit stops, overtakes."""
    from .common import positions_by_lap
    from .race import classification
    s = catalog.completed(year)
    rows = []
    for r in s[s["session_name"] == "Race"].itertuples():
        ses = load(int(r.session_key))
        c = classification(ses)
        if c.empty:
            continue
        p = positions_by_lap(ses)
        lap1 = p[p["lap"] == 1].set_index("code")["position"] if len(p) else pd.Series(dtype=float)
        pits = ses.pits
        made = ses.overtakes["overtaker"].value_counts() if len(ses.overtakes) else pd.Series(dtype=int)
        for x in c.itertuples():
            pp = pits[pits["code"] == x.code]
            rows.append({"round": r.round, "gp": r.gp.replace(" Grand Prix", ""), "code": x.code, "name": x.name, "team": x.team,
                         "colour": x.colour, "grid": x.grid, "lap1": lap1.get(x.code, np.nan), "finish": x.position,
                         "status": x.status, "points": x.points, "stops": len(pp),
                         "stop_s": pp["stop_s"].tolist(), "lane_s": pp["lane_s"].tolist(), "overtakes": int(made.get(x.code, 0))})
    return pd.DataFrame(rows)


LEADERBOARDS = {
    "lap1_places_gained": "Places gained on lap 1",
    "places_gained": "Places gained from grid to flag",
    "best_drives": "Biggest single-race climbs",
    "pit_stops": "Pit stop times",
    "overtakes": "On-track overtakes",
    "finishes": "Wins, podiums, points finishes and non-finishes",
}


def leaderboard(year: int, metric: str, drivers: list[str] | None = None, top: int = 10, **_) -> list[dict]:
    """Season-wide rankings computed from every race: who gained most on lap 1, the best drives, pit stops..."""
    R = _race_rows(year)
    if R.empty:
        return [B.notice(f"No {year} race data yet.", "warning")]
    metric = metric if metric in LEADERBOARDS else "places_gained"
    if drivers:
        R = R[R["code"].isin(drivers)]
    colour = R.groupby("code")["colour"].last()
    races = R["round"].nunique()
    if metric == "best_drives":
        f = R[(R["status"] == "Finished") & R["grid"].notna()].assign(gained=lambda d: d["grid"] - d["finish"])
        f = f.sort_values(["gained", "finish"], ascending=[False, True]).head(top)
        lines = [f"{i}. **{r.name}** ({r.team}), {r.gp}: P{int(r.grid)} → P{int(r.finish)}, +{int(r.gained)} places"
                 + (f", {r.points:g} points" if r.points else "") for i, r in enumerate(f.itertuples(), 1)]
        tab = f[["gp", "code", "team", "grid", "finish", "gained", "points"]].rename(columns={
            "gp": "Grand Prix", "code": "Driver", "team": "Team", "grid": "Grid", "finish": "Finish", "gained": "Places gained", "points": "Points"})
        fig = go.Figure(go.Bar(x=[f"{r.code} · {r.gp}" for r in f.itertuples()], y=f["gained"], marker_color=[colour[c] for c in f["code"]],
                               hovertemplate="%{x}: +%{y} places<extra></extra>"))
        style(fig, 380, legend=False, y_title="Places gained")
        return [B.text(f"Biggest climbs from grid to flag in {year} ({races} races, finishers only):\n\n" + "\n".join(lines)),
                B.chart(fig, f"Biggest single-race climbs, {year}"),
                B.table(tab, "Best drives by places gained", formats={"Grid": "{:.0f}", "Finish": "{:.0f}", "Points": "{:g}"})]
    if metric == "pit_stops":
        st = R.explode("stop_s").dropna(subset=["stop_s"]).astype({"stop_s": float})
        long = st[st["stop_s"] >= 15]                     # repairs, red flags, penalties served: not crew speed
        st = st[(st["stop_s"] > 1.5) & (st["stop_s"] < 15)]
        ln = R.explode("lane_s").dropna(subset=["lane_s"]).astype({"lane_s": float})
        g = st.groupby("code")["stop_s"].agg(["count", "median", "min", "max"]).join(ln.groupby("code")["lane_s"].median().rename("lane"))
        g = g[g["count"] >= 3].sort_values("median")
        team = st.groupby("team")["stop_s"].median().sort_values()
        slow = st.sort_values("stop_s", ascending=False).head(3)
        fast = st.sort_values("stop_s").head(3)
        txt = (f"Pit stops in {year} ({len(st)} timed stops, stationary time):\n\n"
               f"- Quickest crew on average: **{team.index[0]}** ({team.iat[0]:.2f} s median); slowest: **{team.index[-1]}** ({team.iat[-1]:.2f} s).\n"
               "- Quickest stops: " + "; ".join(f"{r.code} {r.stop_s:.1f} s ({r.gp})" for r in fast.itertuples()) + ".\n"
               "- Slowest normal stops: " + "; ".join(f"{r.code} {r.stop_s:.1f} s ({r.gp})" for r in slow.itertuples()) + ".\n"
               + (f"- {len(long)} stops of 15 s or more (repairs, red flags or penalties served) are left out.\n" if len(long) else "")
               + f"- Slowest median per driver: **{g.index[-1]}** ({g['median'].iat[-1]:.2f} s); quickest: **{g.index[0]}** ({g['median'].iat[0]:.2f} s).\n"
               f"- Longest median pit-lane time: **{g['lane'].idxmax()}** ({g['lane'].max():.1f} s entry to exit).")
        fig = go.Figure(go.Bar(x=team.index, y=team.values, marker_color="#7c8cff", hovertemplate="%{x}: %{y:.2f} s<extra></extra>"))
        style(fig, 340, legend=False, y_title="Median stationary time (s)")
        tab = g.reset_index().rename(columns={"code": "Driver", "count": "Stops", "median": "Median (s)", "min": "Best (s)", "max": "Slowest (s)", "lane": "Pit lane (s)"})
        return [B.text(txt), B.chart(fig, f"Pit crews, {year}: median stationary time"),
                B.table(tab, "Pit stops by driver", formats={c: "{:.2f}" for c in ("Median (s)", "Best (s)", "Slowest (s)")} | {"Pit lane (s)": "{:.1f}"})]
    if metric == "finishes":
        f = R.assign(win=R["finish"].eq(1) & R["status"].eq("Finished"), podium=R["finish"].le(3) & R["status"].eq("Finished"),
                     pts=R["points"].fillna(0).gt(0), dnf=R["status"].ne("Finished"))
        g = f.groupby("code").agg(team=("team", "last"), races=("round", "nunique"), wins=("win", "sum"), podiums=("podium", "sum"),
                                  points_finishes=("pts", "sum"), non_finishes=("dnf", "sum"), points=("points", "sum"),
                                  avg_finish=("finish", lambda s: s[f.loc[s.index, "status"].eq("Finished")].mean()))
        total = championship_points(year)                 # the official total, sprints included
        g["points"] = [total.get(c, v) for c, v in g["points"].items()]
        g = g.sort_values(["points", "wins"], ascending=False)
        rel = g.sort_values("non_finishes", ascending=False)
        txt = (f"{year} after {races} races: most wins **{g['wins'].idxmax()}** ({int(g['wins'].max())}), most podiums "
               f"**{g['podiums'].idxmax()}** ({int(g['podiums'].max())}), best average finish **{g['avg_finish'].idxmin()}** "
               f"(P{g['avg_finish'].min():.1f}), most non-finishes **{rel.index[0]}** ({int(rel['non_finishes'].iat[0])}).")
        tab = g.reset_index().rename(columns={"code": "Driver", "team": "Team", "races": "Races", "wins": "Wins", "podiums": "Podiums",
                                              "points_finishes": "Points finishes", "non_finishes": "DNF/DSQ", "points": "Points", "avg_finish": "Avg finish"})
        return [B.text(txt), B.table(tab, f"{year} season record", formats={"Points": "{:g}", "Avg finish": "{:.1f}"}, max_rows=24)]
    col = {"lap1_places_gained": "lap1", "places_gained": "finish", "overtakes": "overtakes"}[metric]
    if metric == "overtakes":
        per = R.assign(v=R["overtakes"])
    else:
        per = R[R["grid"].notna() & R[col].notna()]
        if metric == "places_gained":
            per = per[per["status"] == "Finished"]
        per = per.assign(v=per["grid"] - per[col])
    g = per.groupby("code").agg(team=("team", "last"), total=("v", "sum"), avg=("v", "mean"), best=("v", "max"), races=("round", "nunique"))
    g = g.sort_values("total", ascending=False)
    best = per.loc[per["v"].idxmax()]
    label = LEADERBOARDS[metric]
    unit = "overtakes" if metric == "overtakes" else "places"
    sg = "" if metric == "overtakes" else "+"
    lines = [f"{i}. **{c}** ({r.team}): {r.total:{sg}.0f} {unit} over {r.races} races (average {r.avg:{sg}.1f})"
             for i, (c, r) in enumerate(g.head(top).iterrows(), 1)]
    txt = (f"{label}, {year} season ({races} races):\n\n" + "\n".join(lines)
           + f"\n\nBiggest single race: **{best['code']}** at {best['gp']}, {best['v']:{sg}.0f} {unit}"
           + (f" (P{int(best['grid'])} on the grid, P{int(best[col])} {'after lap 1' if col == 'lap1' else 'at the flag'})."
              if metric != "overtakes" else ".")
           + (f" Least: **{g.index[-1]}** ({g['total'].iat[-1]:{sg}.0f})." if len(g) > 3 else "")
           + (" Counts are position changes between timing loops on track, so they include some moves on lapped cars "
              "and around pit stops." if metric == "overtakes" else ""))
    show = g.head(max(top, 12))
    fig = go.Figure(go.Bar(x=show.index, y=show["total"], marker_color=[colour[c] for c in show.index],
                           hovertemplate=f"%{{x}}: %{{y:+.0f}} {unit}<extra></extra>"))
    style(fig, 360, legend=False, y_title=f"{unit.title()} (season total)")
    tab = g.reset_index().rename(columns={"code": "Driver", "team": "Team", "total": "Season total", "avg": "Per race", "best": "Best race", "races": "Races"})
    return [B.text(txt), B.chart(fig, f"{label}, {year}"),
            B.table(tab, label, formats={"Season total": "{:+.0f}", "Per race": "{:+.1f}", "Best race": "{:+.0f}"}, max_rows=24)]
