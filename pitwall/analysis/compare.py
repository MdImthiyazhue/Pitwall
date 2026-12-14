"""Team against team in one session: who came out ahead, and the reasons, ranked by how much time each cost.

Reasons considered: starting position, the first lap, number and timing of pit stops (with this race's
measured pit loss), pit-crew time, clean-lap race pace, retirements and penalties. For races the gap
between each team's lead car is also split exactly (start, pit stops, safety cars, pace, tyres, traffic)
by the tyre-strategy engine.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .. import blocks as B
from ..data.session import Session
from . import race
from .common import clean_race_laps, positions_by_lap


def resolve_teams(ses: Session, names: list[str]) -> list[str]:
    """Map 'Ferrari', 'Red Bull'... to the team names used in this session."""
    teams = list(ses.drivers["team"].dropna().unique())
    out = []
    for n in names:
        hit = [t for t in teams if n.lower() in t.lower()]
        if hit and hit[0] not in out:
            out.append(hit[0])
    return out


def _plan(st: pd.DataFrame, code: str) -> str:
    g = st[st["code"] == code].sort_values("stint")
    return " → ".join(f"{r.compound[0]} {r.lap_end - r.lap_start + 1}" for r in g.itertuples()) or "–"


def _rival(ses: Session, team: str) -> str | None:
    """For a one-team question: the team that finished just ahead (or just behind, for the best team)."""
    c = race.classification(ses) if ses.ref.is_race else ses.results
    if c.empty:
        return None
    pts = c.groupby("team")["points"].sum() if "points" in c and c["points"].notna().any() else None
    best = c.groupby("team")["position"].min()
    order = (pd.DataFrame({"pts": pts if pts is not None else 0, "best": best})
             .sort_values(["pts", "best"], ascending=[False, True]).index.tolist())
    if team not in order or len(order) < 2:
        return None
    i = order.index(team)
    return order[i - 1] if i > 0 else order[1]


def team_battle(ses: Session, teams: list[str], text: str = "", **_) -> list[dict]:
    teams = resolve_teams(ses, teams)
    if not teams:
        return [B.notice("I couldn't find those teams in this session.", "warning")]
    if len(teams) == 1:
        rival = _rival(ses, teams[0])
        if rival is None:
            return [B.notice(f"Not enough results to compare {teams[0]} with another team.", "warning")]
        teams = [teams[0], rival]
    if not ses.ref.is_race:
        return _quali_battle(ses, teams[:2])
    return _race_battle(ses, teams[:2], text)


def _race_battle(ses: Session, teams: list[str], text: str) -> list[dict]:
    c = race.classification(ses)
    if c.empty:
        return [B.notice("No classification published for this race yet.", "warning")]
    st = ses.stints
    clean = clean_race_laps(ses)
    med = clean.groupby("code")["lap_time_s"].median()
    pits = ses.pits
    pos = positions_by_lap(ses)
    lap1 = pos[pos["lap"] == 1].set_index("code")["position"]

    rows = []
    for t in teams:
        for r in c[c["team"] == t].itertuples():
            stops = int(st.loc[st["code"] == r.code, "stint"].max() - 1) if (st["code"] == r.code).any() else np.nan
            rows.append({"team": t, "code": r.code, "grid": r.grid, "lap1": lap1.get(r.code, np.nan),
                         "finish": r.position if r.status == "Finished" else np.nan, "status": r.status,
                         "time": r.time, "points": r.points or 0, "stops": stops, "plan": _plan(st, r.code),
                         "pace": med.get(r.code, np.nan),
                         "stationary": pits.loc[pits["code"] == r.code, "stop_s"].sum(min_count=1) if len(pits) else np.nan})
    D = pd.DataFrame(rows)
    T = D.groupby("team").agg(points=("points", "sum"), best=("finish", "min"), grid=("grid", "mean"), lap1=("lap1", "mean"),
                              stops=("stops", "mean"), pace=("pace", "mean"), stationary=("stationary", "sum"),
                              dnf=("status", lambda s: int((s != "Finished").sum()))).reindex(teams)
    ahead = T.sort_values(["points", "best"], ascending=[False, True]).index[0]
    behind = [t for t in teams if t != ahead][0]
    A, Bt = T.loc[ahead], T.loc[behind]
    da, db = D[D["team"] == ahead], D[D["team"] == behind]

    def who(d: pd.DataFrame) -> str:
        return " and ".join(f"{r.code} {('P' + str(int(r.finish))) if pd.notna(r.finish) else r.status}" for r in d.itertuples())

    lines = [f"**{ahead}** finished ahead of **{behind}** at the {ses.ref.year} {ses.ref.gp}"
             + (" sprint" if ses.ref.name == "Sprint" else "")
             + f": {who(da)} ({A.points:g} points) against {who(db)} ({Bt.points:g} points)."]
    # "How did X finish ahead of Y?" when Y was actually ahead: say so rather than explain a false premise.
    if re.search(r"\b(ahead of|in front of|beat|beaten|outscored?|better than)\b", text.lower()) and teams[0] != ahead:
        lines.insert(0, f"Actually it was the other way round: {ahead} came out ahead of {teams[0]}.")

    # ---- reasons, each with a rough time value so they can be ranked
    green = _green_pit_loss(ses)
    reasons: list[tuple[float, str]] = []
    if pd.notna(A.stops) and pd.notna(Bt.stops) and A.stops != Bt.stops:
        diff = Bt.stops - A.stops
        plan_a, plan_b = ", ".join(sorted(set(da["plan"]))), ", ".join(sorted(set(db["plan"])))
        verb = "one fewer stop per car" if diff == 1 else f"{abs(diff):g} {'fewer' if diff > 0 else 'more'} stops per car"
        reasons.append((abs(diff) * green, f"**Strategy:** {ahead} made {verb} ({plan_a}) than {behind} ({plan_b}). "
                                           f"A stop cost about {green:.0f} s here, worth roughly {abs(diff) * green:.0f} s per car"
                                           + (" in their favour." if diff > 0 else " against them, which they made up elsewhere.")))
    if pd.notna(A.grid) and pd.notna(Bt.grid) and abs(A.grid - Bt.grid) >= 0.5:
        better = ahead if A.grid < Bt.grid else behind
        reasons.append((abs(A.grid - Bt.grid) * 4, f"**Qualifying:** {better} started higher, average grid "
                                                   f"P{min(A.grid, Bt.grid):.1f} vs P{max(A.grid, Bt.grid):.1f}."))
    if pd.notna(A.lap1) and pd.notna(Bt.lap1) and pd.notna(A.grid) and pd.notna(Bt.grid):
        ga, gb = A.grid - A.lap1, Bt.grid - Bt.lap1
        if abs(ga - gb) >= 1:
            better, val = (ahead, ga) if ga > gb else (behind, gb)
            reasons.append((abs(ga - gb) * 3, f"**Start:** {better} gained more on lap 1 ({val:+.1f} places per car on average)."))
    if pd.notna(A.pace) and pd.notna(Bt.pace):
        dp = Bt.pace - A.pace
        laps = int(clean["lap"].max()) if len(clean) else 0
        quicker = ahead if dp > 0 else behind
        reasons.append((abs(dp) * laps * 0.6, f"**Race pace:** on clean laps {quicker} was {abs(dp):.3f} s/lap quicker on average "
                                              f"(median lap {B.fmt_lap(min(A.pace, Bt.pace))} vs {B.fmt_lap(max(A.pace, Bt.pace))})."
                                              + (" Fresher tyres from extra stops flatter this number." if quicker == behind and Bt.stops > A.stops else "")))
    per_stop = {}
    if len(pits) and "stop_s" in pits:
        team_of = dict(zip(D["code"], D["team"]))
        p = pits[pits["code"].isin(team_of)].dropna(subset=["stop_s"])
        p = p[p["stop_s"] < 15]                                 # repairs and penalties are not pit-crew speed
        per_stop = p.groupby(p["code"].map(team_of))["stop_s"].mean().to_dict()
    if ahead in per_stop and behind in per_stop and abs(per_stop[ahead] - per_stop[behind]) >= 0.2:
        quick = ahead if per_stop[ahead] < per_stop[behind] else behind
        d = abs(per_stop[ahead] - per_stop[behind])
        reasons.append((d * max(A.stops, Bt.stops, 1) * 2, f"**Pit crew:** {quick} was {d:.1f} s quicker per stop "
                                                           f"(average stationary {per_stop[ahead]:.1f} s for {ahead}, {per_stop[behind]:.1f} s for {behind})."))
    if Bt.dnf > A.dnf:
        out = db[db["status"] != "Finished"]["code"].tolist()
        reasons.append((60.0, f"**Reliability / incidents:** {behind} lost {', '.join(out)} ({'/'.join(db[db['status'] != 'Finished']['status'])})."))
    pens = _penalties(ses, D["code"].tolist())
    if pens:
        reasons.append((5.0, "**Penalties:** " + "; ".join(pens) + "."))
    reasons.sort(key=lambda x: -x[0])

    blocks = [B.text(" ".join(lines) + ("\n\nWhat made the difference, biggest first:\n\n" + "\n".join(f"- {r}" for _, r in reasons) if reasons else ""))]
    blocks.append(B.kpis([(f"{ahead} points", f"{A.points:g}", who(da)), (f"{behind} points", f"{Bt.points:g}", who(db)),
                          ("Stops per car", f"{A.stops:g} vs {Bt.stops:g}", f"{ahead} vs {behind}"),
                          ("Average grid", f"P{A.grid:.1f} vs P{Bt.grid:.1f}" if pd.notna(A.grid) and pd.notna(Bt.grid) else "–", None),
                          ("Clean-lap pace", f"{(Bt.pace - A.pace):+.3f} s/lap" if pd.notna(A.pace) and pd.notna(Bt.pace) else "–", f"{behind} vs {ahead}")]))
    blocks += _lead_car_split(ses, da, db)
    focus = D["code"].tolist()
    blocks += [b for b in race.gaps(ses, focus) if b["type"] == "chart"][:1]
    blocks += [b for b in race.strategy(ses, focus) if b["type"] == "chart"]
    blocks += [b for b in race.pace(ses, focus) if b["type"] == "chart"]
    tab = pd.DataFrame({"Team": D["team"], "Driver": D["code"], "Grid": D["grid"], "After lap 1": D["lap1"],
                        "Finish": D["finish"].map(lambda v: f"P{int(v)}" if pd.notna(v) else "–"), "Result": D["time"],
                        "Points": D["points"], "Plan (laps per tyre)": D["plan"], "Median clean lap": D["pace"].map(B.fmt_lap),
                        "Stationary (s)": D["stationary"]})
    blocks.append(B.table(tab, "Car by car", formats={"Grid": "{:.0f}", "After lap 1": "{:.0f}", "Points": "{:g}", "Stationary (s)": "{:.1f}"}))
    return blocks


def _lead_car_split(ses: Session, da: pd.DataFrame, db: pd.DataFrame) -> list[dict]:
    """Exact split of the gap between each team's best finisher (tyre-strategy engine, Grand Prix only)."""
    if ses.ref.name != "Race":
        return []
    lead_a = da.dropna(subset=["finish"]).sort_values("finish")
    lead_b = db.dropna(subset=["finish"]).sort_values("finish")
    if lead_a.empty or lead_b.empty:
        return []
    a, b = lead_a["code"].iat[0], lead_b["code"].iat[0]
    try:
        from tyredeg import plots
        from tyredeg.analysis import explain
        from .tyres import _chart, analysis_for
        an = analysis_for(ses.ref)
        e = explain(an, b, a)
    except Exception:  # noqa: BLE001 - the team view still stands without the split
        return []
    parts = sorted(((k, v) for k, v in e["parts"].items() if abs(v) >= 0.5), key=lambda kv: -abs(kv[1]))
    total = e["decomposition"]["components"]["total"]
    txt = (f"Between the lead cars, **{b}** finished {abs(total):.1f} s {'behind' if total > 0 else 'ahead of'} **{a}**. "
           "Where that came from (positive = lost by " + b + "): "
           + "; ".join(f"{k.lower()} {v:+.1f} s" for k, v in parts[:5]) + ".")
    return [B.text(txt), _chart(plots.fig_gap_waterfall(e))]


def _green_pit_loss(ses: Session) -> float:
    if ses.ref.name == "Race":
        try:
            from .tyres import analysis_for
            g = analysis_for(ses.ref).stops.attrs.get("green_median_loss_s")
            if g and np.isfinite(g):
                return float(g)
        except Exception:  # noqa: BLE001
            pass
    lane = ses.pits["lane_s"].dropna() if len(ses.pits) else pd.Series(dtype=float)
    return float(lane.median()) if len(lane) else 22.0


def _penalties(ses: Session, codes: list[str]) -> list[str]:
    rc = ses.race_control
    if rc.empty:
        return []
    nums = {int(ses.driver(c)["driver_number"]): c for c in codes}
    out = []
    for m in rc["message"].fillna(""):
        u = m.upper()
        if "PENALTY" in u and "NO FURTHER" not in u and "SERVED" not in u:
            for n, code in nums.items():
                if re.search(rf"\bCAR {n}\b", u):
                    out.append(f"{code}: {m.split(' - ')[-1].capitalize()[:90]}")
    return list(dict.fromkeys(out))[:4]


def _quali_battle(ses: Session, teams: list[str]) -> list[dict]:
    best = ses.best_laps()
    best = best[best["team"].isin(teams)]
    if best.empty:
        return [B.notice("No timed laps for those teams.", "warning")]
    r = ses.results.set_index("code")["position"] if len(ses.results) else pd.Series(dtype=float)
    best = best.assign(pos=best["code"].map(r))
    tb = best.groupby("team")["lap_time_s"].min().reindex(teams)
    ahead = tb.idxmin()
    behind = [t for t in teams if t != ahead][0]
    gap = tb[behind] - tb[ahead]
    line = (f"**{ahead}** was quicker than **{behind}** in {ses.ref.label}: best laps {B.fmt_lap(tb[ahead])} vs "
            f"{B.fmt_lap(tb[behind])} ({gap:.3f} s). "
            + ", ".join(f"{x.code} {B.fmt_lap(x.lap_time_s)}" + (f" (P{int(x.pos)})" if pd.notna(x.pos) else "") for x in best.sort_values("lap_time_s").itertuples())
            + ". Ask for a telemetry comparison of the two fastest cars to see where the time was.")
    tab = best[["team", "code", "pos", "lap_time_s", "compound"]].rename(columns={"team": "Team", "code": "Driver", "pos": "Pos",
                                                                                 "lap_time_s": "Best lap", "compound": "Tyre"})
    tab["Best lap"] = tab["Best lap"].map(B.fmt_lap)
    return [B.text(line), B.table(tab, "Best laps", formats={"Pos": "{:.0f}"})]


def driver_race(ses: Session, code: str, **_) -> list[dict]:
    """One driver's session: result, strategy, pace rank, teammate, and (races) where time went to the car ahead."""
    if not ses.ref.is_race:
        best = ses.best_laps()
        row = best[best["code"] == code]
        if row.empty:
            return [B.notice(f"{code} set no timed lap in {ses.ref.label}.", "warning")]
        r = row.iloc[0]
        rank = int(best.index[best["code"] == code][0]) + 1
        mate = best[(best["team"] == r["team"]) & (best["code"] != code)]
        txt = (f"**{code}** was P{rank} in {ses.ref.label} with {B.fmt_lap(r['lap_time_s'])} "
               f"({r['lap_time_s'] - best['lap_time_s'].min():+.3f} s to the fastest)"
               + (f"; teammate {mate['code'].iat[0]} {mate['lap_time_s'].iat[0] - r['lap_time_s']:+.3f} s." if len(mate) else "."))
        return [B.text(txt)]
    c = race.classification(ses)
    row = c[c["code"] == code]
    if row.empty:
        return [B.notice(f"{code} is not in the {ses.ref.label} classification.", "warning")]
    r = row.iloc[0]
    st = ses.stints
    clean = clean_race_laps(ses)
    med = clean.groupby("code")["lap_time_s"].median().sort_values()
    finishers = set(c.loc[c["status"] == "Finished", "code"])
    med_f = med[med.index.isin(finishers)]
    rank = int(list(med_f.index).index(code)) + 1 if code in med_f.index else None
    mate = c[(c["team"] == r["team"]) & (c["code"] != code)]
    res = f"P{int(r['position'])}" if r["status"] == "Finished" else r["status"]
    parts = [f"**{r['name']}** ({r['team']}) {'finished ' + res if r['status'] == 'Finished' else 'did not finish (' + r['status'] + ')'}"
             + (f" from P{int(r['grid'])} on the grid ({int(r['gained']):+d} places)" if pd.notna(r.get("grid")) else "")
             + (f", scoring {r['points']:g} points" if r.get("points") else "") + "."]
    parts.append(f"Strategy: {_plan(st, code)} (laps per tyre).")
    if rank:
        parts.append(f"Clean-lap race pace: {rank}{'st' if rank == 1 else 'nd' if rank == 2 else 'rd' if rank == 3 else 'th'} of "
                     f"{len(med_f)} finishers ({B.fmt_lap(med[code])}, {med[code] - med_f.iat[0]:+.3f} s/lap to the quickest).")
    if len(mate):
        m = mate.iloc[0]
        mres = f"P{int(m['position'])}" if m["status"] == "Finished" else m["status"]
        parts.append(f"Teammate {m['code']}: {mres}" + (f", {med.get(m['code'], np.nan) - med[code]:+.3f} s/lap on clean laps."
                                                        if code in med.index and m["code"] in med.index else "."))
    blocks = [B.text(" ".join(parts))]
    if ses.ref.name == "Race" and r["status"] == "Finished":
        from . import tyres
        try:
            blocks += tyres.strategy_cost(ses.ref, drivers=[code])
        except Exception:  # noqa: BLE001
            pass
    blocks += [b for b in race.gaps(ses, [code] + mate["code"].tolist()[:1]) if b["type"] == "chart"][:1]
    return blocks
