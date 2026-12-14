"""Scenario engine: enumerate what can happen THIS lap and score PIT NOW vs STAY OUT in every world.
Worlds = {clear, safety car, VSC} x {rival pits now, rival stays out} + red flag.
Inside each world we still sample tyre wear (posterior) and a possible future safety car."""
import numpy as np
from .config import COMPOUNDS, NEXT_COMPOUND, SC_PIT_FACTOR, VSC_PIT_FACTOR, HAZARD
from .simulate import _stint as S, evaluate

EV = {"clear": (0, 1.0), "safety_car": (4, SC_PIT_FACTOR), "vsc": (2, VSC_PIT_FACTOR), "red_flag": (1, 0.0)}
LABEL = {"clear": "Nothing happens", "safety_car": "Safety car this lap", "vsc": "Virtual safety car", "red_flag": "Red flag now"}


def rival_pit_prob(rv, typical, event):
    if rv["stops"] >= 2:
        return 0.0
    p = 0.03 if rv["stops"] >= 1 else 1 / (1 + np.exp(-(rv["age"] - typical[rv["compound"]] + 1) / 2.5))
    return float(min(0.95, p + {"clear": 0.0, "safety_car": 0.5, "vsc": 0.25}.get(event, 0.0)))


def scenario_table(ctx, priors, objective="position", n=3000, seed=7):
    rng = np.random.default_rng(seed)
    N, L, g, PL = ctx["N"], ctx["L"], ctx["gap"], ctx["pit_loss"]
    model, off, car, rv = ctx["model"], ctx["off"], ctx["car"], ctx["rv"]
    left, cc, rc = N - L, car["compound"], rv["compound"]
    d0 = {c: model.sample(c, n, rng) for c in COMPOUNDS}
    d = {c: d0[c] * ctx.get('wear_us', 1.0) for c in COMPOUNDS}      # our car's wear
    dr = {c: d0[c] * ctx.get('wear_rv', 1.0) for c in COMPOUNDS}     # rival's wear
    rm = ctx.get('rival_model')
    haz = priors.get("hazards", HAZARD)
    fsc = np.where(rng.random(n) < priors.get("p_sc", 0.4), rng.integers(L + 6, max(N + 1, L + 7), n), -99)

    def cost(ev, lap):
        w, f = EV[ev]
        base = PL * f if lap <= L + w else PL
        return np.minimum(base, np.where((lap >= fsc) & (lap <= fsc + 3), SC_PIT_FACTOR * PL, PL))

    def rival_t(ev, pits_now):
        nx = NEXT_COMPOUND[rc]
        if ev == "red_flag":
            return rv["base"] * left + S(off[nx], dr[nx], 0, left)
        rl = None
        if pits_now and rv["stops"] < 2:
            rl = L + 1
        elif rv["stops"] == 0 and ctx["stop_in"]:
            rl = L + max(2, ctx["stop_in"])
        if rl and rl <= N - 3:
            return (rv["base"] * left + S(off[rc], dr[rc], rv["age"], rl - 1 - L)
                    + S(off[nx], dr[nx], 0, N - rl + 1) + cost(ev, rl))
        return rv["base"] * left + S(off[rc], dr[rc], rv["age"], left)

    def options(ev):
        pit, stay = [], []
        legal = [c for c in COMPOUNDS if c != cc or len(car["used"]) >= 2]
        if car["stops"] < 2:
            for c in legal:
                pit.append((f"Pit now → {c.title()}", car["base"] * left + S(off[c], d[c], 0, left) + cost(ev, L + 1)))
                for p in range(L + 2, N - 4):
                    stay.append((f"Stay out, pit lap {p} → {c.title()}",
                                 car["base"] * left + S(off[cc], d[cc], car["age"], p - 1 - L) + S(off[c], d[c], 0, N - p + 1) + cost(ev, p)))
        if len(car["used"]) >= 2:
            stay.append(("Stay out to the flag", car["base"] * left + S(off[cc], d[cc], car["age"], left)))
        return pit, stay

    def best(opts, t_r, gw):
        scored = []
        for label, t in opts:
            m = -(t - t_r) - gw
            scored.append((label, float((m > 0).mean()), float(m.mean()), float(m.std()), m))
        key = (lambda x: x[2]) if objective == "pace" else (lambda x: (x[1], x[2]))
        b = max(scored, key=key)
        return {"plan": b[0], "p_ahead": b[1], "margin_s": b[2], "sd_s": b[3]}

    pc = {"safety_car": haz["safety_car"], "vsc": haz["vsc"], "red_flag": haz["red_flag"]}
    pc["clear"] = max(0.0, 1 - sum(pc.values()))
    gap_w = {"clear": g, "safety_car": g * 0.25, "vsc": g, "red_flag": 0.0}
    worlds = []
    for ev in ("clear", "safety_car", "vsc", "red_flag"):
        pit, stay = options(ev)
        splits = [("changes tyres free", 1.0, False)] if ev == "red_flag" else None
        if splits is None:
            pr = (rm.predict(rv["age"], rc, rv["stops"], L + 1, N, ev != "clear") if rm else rival_pit_prob(rv, priors["typical_stint"], ev))
            splits = [("pits now", pr, True), ("stays out", 1 - pr, False)]
        for name, pr, pits_now in splits:
            t_r = rival_t(ev, pits_now)
            w = {"event": ev, "title": LABEL[ev], "rival": name, "p": pc[ev] * pr,
                 "pit": best(pit, t_r, gap_w[ev]) if pit else None, "stay": best(stay, t_r, gap_w[ev]) if stay else None}
            if w["pit"] and w["stay"]:
                w["best"] = "pit" if (w["pit"]["p_ahead"], w["pit"]["margin_s"]) > (w["stay"]["p_ahead"], w["stay"]["margin_s"]) else "stay"
                w["swing"] = w["pit"]["p_ahead"] - w["stay"]["p_ahead"]
            worlds.append(w)
    ok = [w for w in worlds if w["pit"] and w["stay"]]
    tot = lambda a, k: float(sum(w["p"] * w[a][k] for w in ok) / max(1e-9, sum(w["p"] for w in ok)))
    totals = {a: {"p_ahead": tot(a, "p_ahead"), "margin_s": tot(a, "margin_s"), "worst_p_ahead": float(min(w[a]["p_ahead"] for w in ok))} for a in ("pit", "stay")} if ok else {}
    rec = None
    if totals:
        key = "margin_s" if objective == "pace" else "p_ahead"
        rec = "pit" if totals["pit"][key] > totals["stay"][key] else "stay"
    mp = max(worlds, key=lambda w: w["p"])
    sudden = sorted([w for w in worlds if w["event"] != "clear"], key=lambda w: -w["p"] * abs(w.get("swing", 0)))
    head = (f"Most likely ({mp['p']*100:.0f}%): {mp['title'].lower()}, rival {mp['rival']}. "
            + (f"Pit now gives {mp['pit']['p_ahead']*100:.0f}% to finish ahead, staying out {mp['stay']['p_ahead']*100:.0f}%." if mp["pit"] and mp["stay"] else ""))
    pl = evaluate(model, off, PL, N, L, car, rv, g, ctx["stop_in"], priors.get("p_sc", 0.4), n=2000)
    planning = []
    if len(pl):
        pl = pl[pl["pit_lap"].notna() & (pl["pit_lap"] <= L + 8)]
        for p, grp in pl.groupby("pit_lap"):
            r = grp.sort_values("p_beat", ascending=False).iloc[0]
            planning.append({"pit_lap": int(p), "compound": r["compound"], "p_beat": float(r["p_beat"]), "delta_s": float(r["delta_best_s"])})
    return {"recommend": rec, "objective": objective, "headline": head, "totals": totals, "worlds": worlds, "most_probable": mp,
            "sudden": sudden, "planning": planning, "gap_s": g, "rival": ctx["rv_drv"], "pit_loss_s": PL, "lap": L, "total_laps": N,
            "compound": cc, "tyre_age": car["age"], "position": ctx["pos"],
            "posterior": {c: {"mean": model.post[c].mean, "sd": model.post[c].sd, "prior_mean": priors["slopes"][c][0], "laps": model.post[c].n_laps} for c in COMPOUNDS}}
