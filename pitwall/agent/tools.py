"""The functions the language model may call. Every fact in an answer comes from one of these.

Each tool runs Pitwall's own analysis or knowledge search and returns:
  summary  compact text the model reads and reasons over
  blocks   charts, tables, KPIs shown to the user exactly as computed
  sources  numbered references (regulation clauses, stewards' documents, articles, analyses) for citations
"""
from __future__ import annotations

from dataclasses import dataclass, field
import inspect
from datetime import datetime
import re
from typing import Any, Callable

import pandas as pd

from .. import blocks as B
from ..analysis import compare, quali, race, season, telemetry, tyres
from ..config import SETTINGS
from ..data import catalog
from ..data.catalog import SessionRef
from ..data.session import load_ref
from ..knowledge import index as kb

SESSIONS = ["Race", "Qualifying", "Sprint", "Sprint Qualifying", "Practice 1", "Practice 2", "Practice 3"]


@dataclass
class ToolResult:
    summary: str
    blocks: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    session: SessionRef | None = None


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, dict]
    required: list[str]
    fn: Callable[..., ToolResult]
    label: Callable[[dict], str]

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description,
                "parameters": {"type": "OBJECT", "properties": self.params, "required": self.required}}


# --------------------------------------------------------------------------- helpers
def _session(year: int | None, grand_prix: str | None, session: str | None) -> SessionRef:
    year = int(year or SETTINGS.default_year)
    name = session if session in SESSIONS else "Race"
    gp = (grand_prix or "").strip()
    if not gp or gp.lower() in ("latest", "last", "most recent", "previous"):
        rnd = None
    else:
        rnd = catalog.match_gp(gp, year)
        if rnd is None:
            raise LookupError(f"No {year} Grand Prix matches '{gp}'. Use the calendar tool to see the races.")
    try:
        return catalog.find(year, rnd, name)
    except LookupError:
        if name.startswith("Practice"):
            for alt in ("Practice 2", "Practice 1", "Practice 3"):
                try:
                    return catalog.find(year, rnd, alt)
                except LookupError:
                    continue
        raise


def summarise(blocks: list[dict], limit: int = 5000) -> str:
    out = []
    for b in blocks:
        if b["type"] in ("text", "notice"):
            out.append(b["markdown"])
        elif b["type"] == "kpis":
            out.append("; ".join(f"{k['label']}: {k['value']}" + (f" ({k['hint']})" if k.get("hint") else "") for k in b["items"]))
        elif b["type"] == "table":
            rows = [" | ".join("" if v is None else str(v) for v in r) for r in b["rows"][:12]]
            out.append(f"Table '{b.get('title') or ''}': " + " | ".join(b["columns"]) + "\n" + "\n".join(rows))
        elif b["type"] == "podium":
            out.append("Podium: " + ", ".join(f"P{e['position']} {e['name']} ({e['team']}) {e.get('time', '')}" for e in b["entries"]))
        elif b["type"] == "chart" and b.get("title"):
            out.append(f"[Chart shown to the user: {b['title']}]")
    return "\n".join(out)[:limit]


def _analysis_result(blocks: list[dict], ref: SessionRef | None, what: str) -> ToolResult:
    label = ref.label if ref else what
    return ToolResult(summarise(blocks), [b for b in blocks if b["type"] != "suggestions"],
                      [{"title": f"Pitwall analysis: {what} – {label}", "url": None, "kind": "analysis",
                        "snippet": "Computed from official F1 timing data (OpenF1)."}], ref)


def _drivers(v) -> list[str]:
    return [str(d).upper()[:3] for d in (v or []) if str(d).strip()]


# --------------------------------------------------------------------------- session tools
def calendar_tool(year: int | None = None) -> ToolResult:
    year = int(year or SETTINGS.default_year)
    gps = catalog.grands_prix(year)
    lines = [f"R{g['round']} {g['gp']} ({g['location']}, {g['date'][:10]}): " + ", ".join(s["name"] for s in g["sessions"]) for g in gps]
    return ToolResult(f"{year} finished sessions:\n" + "\n".join(lines))


def results_tool(year=None, grand_prix=None, session=None) -> ToolResult:
    ref = _session(year, grand_prix, session)
    ses = load_ref(ref)
    blocks = quali.results(ses) if ref.is_quali else quali.practice(ses) if ref.type == "Practice" else race.overview(ses)
    return _analysis_result(blocks, ref, "results")


RACE_ANALYSES = {"positions": race.positions, "gaps": race.gaps, "pace": race.pace, "strategy": race.strategy,
                 "fastest_laps": race.fastest, "overtakes": race.overtakes, "race_control": race.race_control, "weather": race.weather}


def race_analysis_tool(analysis: str, year=None, grand_prix=None, session=None, drivers=None, teams=None) -> ToolResult:
    ref = _session(year, grand_prix, session)
    ses = load_ref(ref)
    d = _drivers(drivers)
    if teams and not d:
        names = compare.resolve_teams(ses, list(teams))
        d = ses.drivers[ses.drivers["team"].isin(names)]["code"].tolist()
    fn = RACE_ANALYSES.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown analysis '{analysis}'")
    return _analysis_result(fn(ses, drivers=d or None), ref, analysis.replace("_", " "))


def driver_session_tool(driver: str, year=None, grand_prix=None, session=None) -> ToolResult:
    ref = _session(year, grand_prix, session)
    return _analysis_result(compare.driver_race(load_ref(ref), driver.upper()[:3]), ref, f"{driver.upper()[:3]}'s session")


def driver_comparison_tool(drivers: list[str], year=None, grand_prix=None, session=None) -> ToolResult:
    ref = _session(year, grand_prix, session)
    d = _drivers(drivers)
    return _analysis_result(compare.driver_comparison(load_ref(ref), d), ref, "driver comparison " + " vs ".join(d))


def team_comparison_tool(teams: list[str], year=None, grand_prix=None, session=None, question: str = "") -> ToolResult:
    ref = _session(year, grand_prix, session)
    return _analysis_result(compare.team_battle(load_ref(ref), list(teams), text=question), ref, "team comparison")


def telemetry_tool(drivers: list[str], year=None, grand_prix=None, session=None, laps=None, channels=None,
                   highlight_turns=None, zoom=False) -> ToolResult:
    ref = _session(year, grand_prix, session or ("Race" if laps else "Qualifying"))
    ses = load_ref(ref)
    d = _drivers(drivers) or ses.finishing_order()[:2]
    blocks = telemetry.compare(ses, d, [int(x) for x in laps or []] or None, channels=channels,
                               highlight_turns=[int(t) for t in highlight_turns or []], zoom=bool(zoom))
    return _analysis_result(blocks, ref, "telemetry " + " vs ".join(d))


def incident_telemetry_tool(driver: str, year=None, grand_prix=None, session=None, other_driver=None, channels=None,
                            zoom=False) -> ToolResult:
    ref = _session(year, grand_prix, session)
    ses = load_ref(ref)
    blocks = telemetry.incident(ses, driver.upper()[:3], other_driver, channels=channels, zoom=bool(zoom))
    return _analysis_result(blocks, ref, f"incident telemetry {driver.upper()[:3]}")


def lap_chart_tool(metric: str = "lap_time", drivers=None, year=None, grand_prix=None, session=None, lap_from=None,
                   lap_to=None, include_pit_laps=False) -> ToolResult:
    ref = _session(year, grand_prix, session)
    return _analysis_result(race.lap_chart(load_ref(ref), _drivers(drivers) or None, metric, lap_from, lap_to, bool(include_pit_laps)),
                            ref, f"lap chart ({metric.replace('_', ' ')})")


TYRE_ANALYSES = {"degradation": tyres.degradation, "strategy_cost": tyres.strategy_cost, "pit_stop_losses": tyres.pit_losses,
                 "fuel_and_traffic": tyres.confounders, "scorecard": tyres.scorecard}


def tyre_tool(analysis: str, year=None, grand_prix=None, drivers=None) -> ToolResult:
    ref = _session(year, grand_prix, "Race")
    fn = TYRE_ANALYSES.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown tyre analysis '{analysis}'")
    return _analysis_result(fn(ref, drivers=_drivers(drivers)), ref, analysis.replace("_", " "))


def _season_year(year) -> int:
    year = int(year or SETTINGS.default_year)
    if catalog.completed(year).empty:
        raise LookupError(f"Pitwall's timing data covers 2023 onwards, so it has no {year} race data; "
                          f"its knowledge base (search_f1_knowledge) covers earlier seasons in words.")
    return year


def season_tool(analysis: str, year=None, drivers=None, team=None) -> ToolResult:
    year = _season_year(year)
    d = _drivers(drivers)
    fn = {"driver_standings": lambda: season.standings(year, False, d or None),
          "constructor_standings": lambda: season.standings(year, True),
          "teammate_head_to_head": lambda: season.teammates(year, d or None, team),
          "driver_season": lambda: season.driver_season(year, d),
          "tyre_wear_by_circuit": lambda: season.tyre_season(year)}.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown season analysis '{analysis}'")
    return _analysis_result(fn(), None, f"{year} {analysis.replace('_', ' ')}")


def season_leaderboard_tool(metric: str, year=None, drivers=None, top=None) -> ToolResult:
    year = _season_year(year)
    return _analysis_result(season.leaderboard(year, metric, _drivers(drivers) or None, int(top or 10)), None,
                            f"{year} {metric.replace('_', ' ')}")


def incidents_tool(year=None, grand_prix=None, session=None, driver=None, question: str | None = None) -> ToolResult:
    """Race-control messages and stewards' decisions for one session, optionally one driver."""
    ref = _session(year, grand_prix, session)
    ses = load_ref(ref)
    if not driver and question:                         # "the same thing as Norris" names the driver in the question
        from ..engine import nlu
        named = nlu.parse(question, default_year=ref.year).drivers
        driver = named[0] if len(named) == 1 else None
    rc = ses.race_control
    lines, num = [], None
    if driver:
        num = int(ses.driver(driver.upper()[:3])["driver_number"])
    if len(rc):
        msg = rc["message"].fillna("")
        keep = msg.str.contains(r"INCIDENT|INVESTIGAT|PENALTY|REPRIMAND|DECISION|STEWARDS|NOTED|COLLISION|UNSAFE|DISQUALIF|BLACK AND WHITE", case=False)
        if num is not None:
            keep &= msg.str.contains(rf"\bCAR {num}\b|\({driver.upper()[:3]}\)", case=False)
        for r in rc[keep].itertuples():
            lines.append(f"Lap {int(r.lap) if pd.notna(r.lap) else '?'}: {r.message}")
    decs = [d for d in kb.decisions() if d["year"] == ref.year and _same_event(d["event"], ref.gp)
            and (num is None or d.get("car") == num)]
    decs += _related_rulings(decs, {d["url"] for d in decs})
    src = [_decision_source(d) for d in decs[:12]]
    text = (f"Race control messages ({ref.label}{', car ' + str(num) if num else ''}):\n" + ("\n".join(lines[:40]) or "none")
            + "\n\nStewards' decisions for this event" + (f" involving car {num}" if num else "") + ":\n"
            + ("\n".join(_decision_line(d, i + 1) for i, d in enumerate(decs[:12])) or "none in the knowledge base"))
    who = f"{driver.upper()[:3]} (car {num})" if num else "the field"
    md = [f"**What happened** ({ref.label}): race control logged {len(lines)} incident message(s) for {who}"
          + (f"; the last one: “{lines[-1].split(': ', 1)[-1]}”." if lines else ".")]
    if decs:
        md.append("\n**The stewards' decisions:**\n" + "\n".join(_decision_bullet(d, i) for i, d in enumerate(decs[:6], 1)))
    else:
        md.append("\nNo stewards' decision for this session is in the knowledge base yet.")
    # For a driver's penalties, add the rule they broke and how comparable cases were judged.
    cf_done = False
    if num is not None:
        for d in [x for x in decs if x["kind"] == "decision" and "no further action" not in (x.get("penalties") or [])][:2]:
            rule = (d.get("articles") or [None])[0]
            clause = _rule_text(rule) if rule and not rule.startswith(("ISC", "App")) else None
            if clause:
                src.append({"title": clause["title"], "url": clause["url"], "kind": "regulation", "snippet": clause["text"][:220]})
                text += f"\n\nThe rule cited ({rule}) [{len(src)}]: {clause['text'][:900]}"
                md.append(f"\n**The rule ({rule}):** “{best_sentences(clause['text'], (d.get('infringement') or '') + ' ' + (d.get('fact') or ''), 3, 520)}” [{len(src)}]")
            secs = next((int(re.match(r"(\d+)s", x).group(1)) for x in d.get("penalties") or [] if re.match(r"\d+s time", x)), None)
            if secs and ref.is_race and not cf_done:
                cf = race.without_penalty(ses, driver.upper()[:3], secs)
                if cf:
                    cf_done = True
                    if cf["without"] < cf["actual"]:
                        what = (f"Without the {secs}-second penalty, {cf['code']} would have been classified **P{cf['without']}** "
                                f"instead of P{cf['actual']}, ahead of {', '.join(cf['beaten'])}"
                                + (f" by {cf['margin_behind']:.1f} s" if cf["behind"] in cf["beaten"] and cf["margin_behind"] is not None else "")
                                + ". That assumes the race ran the same way.")
                    else:
                        what = (f"Without the {secs}-second penalty, {cf['code']} would still have been P{cf['actual']}"
                                + (f": {cf['ahead']} was {cf['margin_ahead']:.1f} s further up the road" if cf["ahead"] else "")
                                + ", so the penalty cost no positions.")
                    text += "\n\n" + what
                    md.append(f"\n**What the penalty cost:** {what}")
            head, cases = precedent(d)
            if head:
                text += "\n\n" + head + " Recent examples:"
                bullets = []
                for c in cases:
                    src.append(_decision_source(c))
                    text += "\n" + _decision_line(c, len(src))
                    bullets.append(_decision_bullet(c, len(src)))
                verdict = _consistency(d, cases)
                md.append(f"\n**{head.split(':', 1)[0]}:**{head.split(':', 1)[1]}" + (f" {verdict}" if verdict else "") + "\n" + "\n".join(bullets))
    table = B.table(pd.DataFrame({"Lap": [ln.split(":")[0].replace("Lap ", "") for ln in lines[:40]],
                                  "Message": [ln.split(": ", 1)[-1] for ln in lines[:40]]}), "Race control messages") if lines else None
    # The write-up (decisions, rule, what the penalty cost, precedent) leads; the raw messages follow.
    return ToolResult("\n".join(md) + "\n\nFull record:\n" + text, [B.text("\n".join(md))] + ([table] if table else []), src, ref)


def _same_event(a: str, b: str) -> bool:
    fa, fb = catalog.fold(a).replace(" grand prix", ""), catalog.fold(b).replace(" grand prix", "")
    return fa in fb or fb in fa or fa.split()[0] == fb.split()[0]


def _decision_line(d: dict, n: int | None = None) -> str:
    who = f"Car {d['car']} {d.get('driver') or ''} ({d.get('competitor') or ''})" if d.get("car") else (d.get("competitor") or "")
    tag = f"[{n}] " if n else ""
    if d["kind"] == "decision":
        return (f"{tag}{d['year']} {d['event']}, {d.get('session') or ''}: {who}. Fact: {d.get('fact')}. Infringement: {d.get('infringement')}. "
                f"Decision: {d.get('decision')}. Reason: {(d.get('reason') or '')[:700]}")
    return f"{tag}{d['year']} {d['event']}: {d['title']}. Outcome: {', '.join(d.get('penalties') or [])}. {(d.get('body') or '')[:1200]}"


_EVIDENCE = re.compile(r"^(The Stewards (heard|reviewed|received|examined|considered|summoned)|Competitors are reminded|"
                       r"Decisions of the Stewards)", re.I)


def _reasoning(reason: str, limit: int = 460) -> str:
    """The stewards' actual reasoning: skip the standard 'we heard / reviewed the evidence' sentences."""
    sents = [x.strip() for x in re.split(r"(?<=[.;])\s+(?=[A-Z(])", reason) if x.strip()]
    keep = [x for x in sents if not _EVIDENCE.match(x)] or sents
    out = " ".join(keep[:3])
    return out[:limit] + ("…" if len(out) > limit else "")


def _decision_bullet(d: dict, n: int) -> str:
    who = f"Car {d['car']} {d.get('driver') or ''}".strip() if d.get("car") else (d.get("competitor") or "")
    if d["kind"] == "decision":
        why = _reasoning(d.get("reason") or "")
        return (f"- **{d['year']} {d['event']}**, {d.get('session') or ''}: {who}, {d.get('infringement') or d['title']} → "
                f"**{', '.join(d.get('penalties') or [])}**. {why} [{n}]")
    return f"- **{d['year']} {d['event']}**: {d['title']} → **{', '.join(d.get('penalties') or [])}**. [{n}]"


def _decision_source(d: dict) -> dict:
    return {"title": f"Stewards: {d['year']} {d['event']} – {d['title']}" + (f" (Doc {d['document']})" if d.get("document") else ""),
            "url": d["url"], "kind": "stewards", "snippet": (d.get("decision") or ", ".join(d.get("penalties") or []))[:200]}


# --------------------------------------------------------------------------- knowledge tools
def best_sentences(text: str, query: str, n: int = 3, limit: int = 600) -> str:
    """The sentences of a passage that best match the question, in their original order (extractive, no rewriting)."""
    sents = [x.strip() for x in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"“])", text) if len(x.strip()) > 20]
    if not sents:
        return text[:limit]
    q = set(kb.tokens(kb.expand(query)))
    scored = sorted(range(len(sents)), key=lambda i: -len(q & set(kb.tokens(sents[i]))))[:n]
    out = " ".join(sents[i] for i in sorted(scored))
    return out[:limit] + ("…" if len(out) > limit else "")


def _opening_passage(c: dict) -> dict | None:
    """The first passage of the article a passage belongs to (ids end in ':Introduction:0')."""
    if c.get("id", "").endswith(":0"):
        return c
    want = c.get("id", "").rsplit(":", 1)[0] + ":0"
    return next((x for x in kb.index().chunks if x.get("id") == want), None)


def _best_sentence(hits: list[tuple[float, dict]], query: str) -> tuple[int, str]:
    """The single sentence across the top passages that best matches the question (quoted, not rewritten)."""
    q = set(kb.tokens(kb.expand(query)))
    who = bool(re.match(r"\s*(who|what) (is|was|are)\b", query, re.I))
    idf = kb.index().idf
    top = max((idf.get(t, 0.0) for t in q), default=1.0) or 1.0
    weight = {t: max(idf.get(t, top), 0.5) / top for t in q}   # rare, telling words ("engineer") count most
    # Words naming the subject (an article title: "Max Verstappen") say who; the rest say what is asked
    # ("race engineer", "2027"): a sentence must answer the what.
    names = set().union(*(set(kb.tokens(c["title"].split(" – ")[0])) for _, c in hits)) if hits else set()
    asked = q - names
    for t in asked:
        weight[t] *= 3.5 if t.isdigit() else 2.5    # a year in the question ("2027") pins the answer down
    if not asked:
        # "Who is Fred Vasseur?": every word names the subject, so the answer is how their article opens.
        for i, (_, c) in enumerate(hits, 1):
            subject = c["title"].split(" – ")[0]
            if q <= set(kb.tokens(subject)):
                # the article's opening passage, even when only a later section matched
                opening = next((x for x in kb.index().chunks if x.get("id") == f"wiki:{subject}:Introduction:0"), None) \
                    or (_opening_passage(c) if c.get("heading") == "Introduction" else None)
                if opening is None:
                    continue
                first = re.split(r"(?<=[.!?])\s+(?=[A-Z(\"“])", opening["text"].strip())[0]
                return i, first[:400]
    best = (-1.0, 1, "")
    for i, (score, c) in enumerate(hits, 1):
        # A passage *about* the subject (its title names it) beats one that merely mentions it.
        title_words = set(kb.tokens(c["title"].split(" – ")[0]))
        about = len(q & title_words)
        for sent in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"“])", c["text"]):
            if len(sent) < 30 or not sent[0].isupper():
                continue
            toks = kb.tokens(sent)
            density = sum(weight[t] for t in q & set(toks)) / (1 + 0.05 * len(toks))
            # being in the subject's own article only matters when the question is about the subject itself
            val = density + (0.6 * min(about, 2) if not asked else 0) + (0.8 if who and c.get("heading") == "Introduction" else 0) + 0.01 * score
            if val > best[0]:
                best = (val, i, sent.strip())
    return best[1], best[2][:400]


def _fact_answer(question: str, offset: int) -> tuple[list[str], list[dict]]:
    """Answer from the subject's Wikipedia infobox when the question asks for a field it holds."""
    from ..knowledge import facts
    found = facts.lookup(question)
    if not found:
        return [], []
    f, hits = found
    src = [{"title": f"{f['title']} (Wikipedia infobox, fetched {f.get('fetched') or 'at build time'})", "url": f["url"],
            "kind": "article", "snippet": "; ".join(f"{k}: {v['value']}" for k, v in list(f["fields"].items())[:4])[:220]}]
    n = offset + 1
    if not hits:
        return [], []
    lines = []
    for key, v in hits[:4]:
        cite = f"[{n}]"
        for r in v.get("refs") or []:
            if r.get("url"):
                src.append({"title": f"{r.get('publisher') or 'Source'}: {r.get('title') or r['url']}" + (f" ({r['date']})" if r.get("date") else ""),
                            "url": r["url"], "kind": "article", "snippet": f"Reference for {f['title']} – {key}"})
                cite += f"[{offset + len(src)}]"
        lines.append(f"**{key.capitalize()} – {f['title']}:** {v['value']} {cite}")
    return [f"From the {f['title']} article's infobox, as of {f.get('fetched') or 'the last build'}:"] + [f"- {x}" for x in lines], src


def _fetched(c: dict) -> str:
    if c.get("fetched"):
        return c["fetched"]
    try:
        from datetime import datetime
        p = kb.kb_dir() / "wiki_chunks.jsonl"
        return datetime.fromtimestamp(p.stat().st_mtime).strftime("%d %b %Y")
    except OSError:
        return "build date unknown"


REG_SECTIONS = {"A": "General", "B": "Sporting", "C": "Technical", "D": "Financial (teams)", "E": "Financial (PU makers)",
                "F": "Operational", "ISC": "International Sporting Code", "B2027": "2027 Sporting"}


def regulations_tool(query: str, section: str | None = None, k: int = 6) -> ToolResult:
    cats = [section] if section in REG_SECTIONS else None
    hits = kb.index().search(query, k=k, kinds=["regulation"], categories=cats)
    if not hits:
        return ToolResult("No matching regulation found in the knowledge base.")
    # A long clause is stored in parts: return every part of each clause found, in order.
    parts_of: dict[tuple, list[dict]] = {}
    for c in kb.index().chunks:
        if c["kind"] == "regulation":
            parts_of.setdefault((c["category"], c["ref"], c["page"]), []).append(c)
    lines, src, shown = [], [], set()
    for _, c in hits:
        key = (c["category"], c["ref"], c["page"])
        if key in shown:
            continue
        shown.add(key)
        text = " ".join(x["text"] for x in parts_of.get(key, [c]))
        src.append({"title": c["title"], "url": c["url"], "kind": "regulation", "snippet": text[:220]})
        lines.append(f"[{len(src)}] {c['title']} (page {c['page']}): {text[:3500]}")
    md = ["What the FIA rulebook says:"]
    for i, key in enumerate(list(shown)[:3], 1):
        text = " ".join(x["text"] for x in parts_of.get(key, []))
        title = src[i - 1]["title"]
        md.append(f"- **{title}**: “{best_sentences(text, query, 4, 700)}” [{i}]")
    return ToolResult("\n\n".join(lines), [B.text("\n".join(md))], src)


def stewards_tool(query: str = "", year: int | None = None, driver: str | None = None, grand_prix: str | None = None,
                  penalty: str | None = None, k: int = 8) -> ToolResult:
    query = query or " ".join(x for x in (driver, grand_prix, penalty, "stewards decision") if x)
    hits = kb.index().search(f"{query} {penalty or ''}", k=k * 3, kinds=["stewards"], year=int(year) if year else None,
                             driver=driver, event=grand_prix)
    seen, decs = set(), []
    by_url = {d["url"]: d for d in kb.decisions()}
    for _, c in hits:
        d = by_url.get(c["url"])
        if d and d["url"] not in seen:
            if penalty and not any(penalty.lower() in p.lower() for p in d.get("penalties") or []):
                continue
            seen.add(d["url"])
            decs.append(d)
        if len(decs) >= k:
            break
    decs += _related_rulings(decs, seen)
    if not decs:
        return ToolResult("No matching stewards' decision found in the knowledge base"
                          f" ({len(kb.decisions())} documents indexed, seasons {sorted({d['year'] for d in kb.decisions()})}).")
    rows = pd.DataFrame([{"Season": d["year"], "Event": d["event"].replace(" Grand Prix", " GP"), "Session": d.get("session") or "",
                          "Car / driver": (f"{d['car']} {d.get('driver') or ''}" if d.get("car") else (d.get("competitor") or "")),
                          "Offence": (d.get("infringement") or d["title"])[:80], "Outcome": ", ".join(d.get("penalties") or [])} for d in decs])
    md = ["Stewards' decisions found (official FIA documents):"] + [_decision_bullet(d, i) for i, d in enumerate(decs[:6], 1)]
    return ToolResult("\n\n".join(_decision_line(d, i + 1) for i, d in enumerate(decs)),
                      [B.text("\n".join(md)),
                       B.table(rows, "Stewards' decisions found", caption="Official FIA documents; open the sources for the full text.")],
                      [_decision_source(d) for d in decs])


_OFFENCE_WORDS = re.compile(r"leaving the track|lasting advantage|collision|unsafe release|impeding|speeding|track limits|"
                            r"false start|safety car|red flag|forcing .* off|overtaking .* yellow|yellow flag|tyre|parc ferm|"
                            r"pit entry|pit exit|blue flag|technical|weight|plank|fuel", re.I)


def precedent(d: dict, limit: int = 5) -> tuple[str, list[dict]]:
    """How comparable cases were judged: same rule cited and the same kind of offence, other events."""
    rule = (d.get("articles") or [None])[0]
    words = {w.lower() for w in _OFFENCE_WORDS.findall(f"{d.get('infringement') or ''} {d.get('fact') or ''} {d['title']}")}
    if not rule and not words:
        return "", []
    scored = []
    for r in kb.decisions():
        if r["url"] == d["url"] or r["kind"] != "decision" or not (rule and rule in (r.get("articles") or [])):
            continue
        text = f"{r.get('infringement') or ''} {r.get('fact') or ''} {r['title']}".lower()
        scored.append((sum(w in text for w in words), r))
    if not scored:
        return "", []
    best = max(n for n, _ in scored)
    same = [r for n, r in scored if n == best]          # cases sharing the most features of this offence
    from collections import Counter
    outcomes = Counter(p for r in same for p in (r.get("penalties") or ["other"]))
    seasons = sorted({r["year"] for r in same})
    head = (f"Precedent: {len(same)} other decisions under {rule}" + (f" for {'/'.join(sorted(words))}" if words else "")
            + (f" in {seasons[0]}: " if seasons[0] == seasons[-1] else f" in {seasons[0]}-{seasons[-1]}: ") + ", ".join(f"{n} × {k}" for k, n in outcomes.most_common(6)) + ".")
    recent = sorted(same, key=lambda r: (r["year"], r.get("document") or 0), reverse=True)[:limit]
    return head, recent


def _consistency(d: dict, cases: list[dict]) -> str:
    """Is this outcome in line with comparable cases? Computed, not judged by a model."""
    mine = set(d.get("penalties") or [])
    if not cases or not mine:
        return ""
    same = [c for c in cases if set(c.get("penalties") or []) & mine]
    other = [c for c in cases if c not in same]
    if not other:
        return f"This outcome ({', '.join(sorted(mine))}) matches every comparable case shown."
    diff = "; ".join(f"{c['event'].replace(' Grand Prix', '')} {c['year']}: {', '.join(c.get('penalties') or [])}" for c in other[:3])
    return (f"{len(same)} of {len(cases)} comparable cases shown ended the same way; the others differ ({diff}). "
            "Their reasons show which circumstances changed the outcome.")


def _rule_text(ref: str) -> dict | None:
    for _, c in kb.index().search(ref, k=5, kinds=["regulation"]):
        if str(c.get("ref", "")).startswith(ref.split(".")[0]) and ref in f"{c.get('ref')} {c['text']}":
            return c
    return None


def _related_rulings(decs: list[dict], seen: set) -> list[dict]:
    """Right-of-review and other rulings that refer to one of these decisions by its document number."""
    out = []
    for d in decs:
        if not d.get("document"):
            continue
        pat = re.compile(rf"document[\s_]*(?:no\.?\s*)?{d['document']}\b", re.I)
        for r in kb.decisions():
            if r["url"] in seen or r["kind"] == "decision" or r["year"] != d["year"] or r["event"] != d["event"]:
                continue
            if pat.search(f"{r['title']} {r['file']} {r.get('body') or ''}"):
                seen.add(r["url"])
                out.append(r)
    return out


TOPICS = {"people": ["people"], "teams": ["teams"], "business": ["business"], "controversies": ["controversies"],
          "seasons_and_races": ["seasons", "races"]}


_KNOWN_TITLES: dict[int, set[str]] = {}


def _known_titles() -> set[str]:
    idx = kb.index()
    if id(idx) not in _KNOWN_TITLES:
        _KNOWN_TITLES.clear()
        _KNOWN_TITLES[id(idx)] = {c["title"].split(" – ")[0] for c in idx.chunks if c.get("kind") == "wiki"}
    return _KNOWN_TITLES[id(idx)]


def _covers(hit: dict | None, query: str) -> bool:
    """Does a saved passage answer the question: from an article about its subject (the article's title shares a
    word with the question, e.g. "Gianpiero Lambiase"), containing all the question's informative words?"""
    if hit is None:
        return False
    q = set(kb.tokens(query)) - {"formula", "one", "f1", "season", "current", "who", "will"}
    about = q & set(kb.tokens(hit["title"].split(" – ")[0]))
    return bool(about) and q <= set(kb.tokens(hit["text"] + " " + hit["title"]))


def knowledge_tool(query: str, topic: str | None = None, k: int = 6, question: str = "") -> ToolResult:
    from ..knowledge import live
    hits = kb.index().search(query, k=8, kinds=["wiki"], categories=TOPICS.get(topic or "", None))
    if not hits and topic:
        hits = kb.index().search(query, k=8, kinds=["wiki"])
    # People, roles and recent changes often live in articles the saved knowledge base does not hold:
    # look them up on Wikipedia now unless a saved passage already covers the question.
    # Facts are looked up from the user's own words first, then the planner's search terms.
    fact_lines, fact_src = _fact_answer(question, 0) if question else ([], [])
    if not fact_lines:
        fact_lines, fact_src = _fact_answer(query, 0)
    # A fact box can answer one field ("principal") while the question is about someone else entirely, so the
    # live lookup runs whenever no saved passage about the subject covers the question.
    if not any(_covers(c, query) for _, c in hits[:3]):
        fresh = live.lookup(query, question, _known_titles())
        hits = live.rank(f"{query} {question}", hits, fresh, k)
    hits = hits[:k]
    if not hits:
        return ToolResult("Nothing found in the knowledge base for that.")
    lines, src = [], []
    for i, (_, c) in enumerate(hits, 1):
        lines.append(f"[{i}] {c['title']}: {c['text'][:1200]}")
        src.append({"title": f"{c['title']} (Wikipedia, {'looked up live' if c.get('live') else 'fetched'} {_fetched(c)})",
                    "url": c["url"], "kind": "article", "snippet": c["text"][:220]})
    lead_i, lead = _best_sentence(hits[:4], f"{question} {query}" if question else query)
    md = []
    if fact_lines:                                   # renumber the facts' citations after the passages
        fact_lines, fact_src = _fact_answer(question, len(src)) if question else ([], [])
        if not fact_lines:
            fact_lines, fact_src = _fact_answer(query, len(src))
    if fact_lines:
        src += fact_src
        md += fact_lines + [""]
    md += [f"**Most relevant passage:** “{lead}” [{lead_i}]", "",
          f"Related passages (Wikipedia, fetched {_fetched(hits[0][1])}; very recent edits may not yet be verified):"]
    md += [f"- **{c['title']}**: {best_sentences(c['text'], query, 3, 520)} [{i}]" for i, (_, c) in enumerate(hits[:4], 1)]
    facts_text = ("Current facts (Wikipedia infobox): " + " ".join(re.sub(r"\[\d+\]", "", x) for x in fact_lines) + "\n\n") if fact_lines else ""
    return ToolResult(facts_text + "\n\n".join(lines), [B.text("\n".join(md))], src)


def news_tool(query: str, days: int | None = None) -> ToolResult:
    """Headlines and summaries from F1 outlets that Pitwall has collected (never the articles themselves)."""
    from .. import news
    found = news.search(query, k=6, days=int(days) if days else None)
    if not found:
        return ToolResult("No collected news matches that.")
    lines, md, src = [], [], []
    for i, x in enumerate(found, 1):
        day = datetime.fromisoformat(x["published"]).strftime("%d %B %Y").lstrip("0")
        outlets = x["source"] + (f" (also {', '.join(x['also'])})" if x["also"] else "")
        lines.append(f"[{i}] {day}, {outlets}: {x['title']}. {x.get('summary') or ''}")
        md.append(f"- **{x['title']}** ({x['source']}, {day}) [{i}]")
        src.append({"title": f"{x['title']} ({x['source']}, {day})", "url": x["url"], "kind": "news",
                    "snippet": (x.get("summary") or "")[:220]})
    note = "News reports collected by Pitwall (headline and summary as published):\n"
    return ToolResult(note + "\n".join(lines), [B.text("**In the news:**\n" + "\n".join(md))], src)


# --------------------------------------------------------------------------- registry
S = {"type": "STRING"}
I = {"type": "INTEGER"}
SESSION_PARAMS = {
    "year": {"type": "INTEGER", "description": "Season, e.g. 2026. Timing data exists from 2023."},
    "grand_prix": {"type": "STRING", "description": "Grand Prix, circuit or country name (e.g. 'Monza', 'Brazil'), or 'latest'"},
    "session": {"type": "STRING", "enum": SESSIONS},
}
DRIVERS = {"type": "ARRAY", "items": S, "description": "Three-letter driver codes, e.g. ['NOR', 'VER']"}

TOOLS: list[Tool] = [
    Tool("calendar", "List the finished Grands Prix and sessions of a season.", {"year": I}, [], calendar_tool,
         lambda a: f"Checking the {a.get('year') or SETTINGS.default_year} calendar"),
    Tool("session_results", "Results of a session: race classification with podium, grid, places gained, fastest lap and "
         "neutralisations; qualifying times by part; or practice one-lap and long-run pace.",
         SESSION_PARAMS, [], results_tool, lambda a: f"Loading results: {a.get('grand_prix') or 'latest'} {a.get('session') or 'Race'}"),
    Tool("race_analysis", "Analyse a session from the timing data: positions (lap-by-lap chart), gaps (to leader / between drivers), "
         "pace (clean-lap distributions), strategy (tyre stints, pit stops), fastest_laps (sectors, speed traps), overtakes, "
         "race_control (flags, penalties, deleted laps), weather.",
         {"analysis": {"type": "STRING", "enum": list(RACE_ANALYSES)}, **SESSION_PARAMS, "drivers": DRIVERS,
          "teams": {"type": "ARRAY", "items": S, "description": "Team names, expanded to their drivers"}},
         ["analysis"], race_analysis_tool, lambda a: f"Analysing {a.get('analysis', '').replace('_', ' ')}: {a.get('grand_prix') or 'latest'}"),
    Tool("driver_session", "One driver's session: grid to finish, points, strategy, pace rank, teammate comparison and (races) "
         "an exact split of where time was lost to the car ahead.",
         {"driver": S, **SESSION_PARAMS}, ["driver"], driver_session_tool, lambda a: f"Analysing {a.get('driver')}'s session"),
    Tool("driver_comparison", "Compare two drivers in a session, written up by Pitwall: verdict, qualifying, who was ahead "
         "and for how long, passes between them, clean-lap pace, strategy and pit stops, and (races) an exact split of the "
         "final gap. In qualifying or practice it compares their fastest laps' telemetry.",
         {"drivers": DRIVERS, **SESSION_PARAMS}, ["drivers"], driver_comparison_tool,
         lambda a: "Comparing " + " vs ".join(a.get("drivers") or [])),
    Tool("team_comparison", "Compare two teams (or one team with its nearest rival) in a session: who finished ahead and why, "
         "with reasons ranked by time (strategy, qualifying, start, pace, pit crew, retirements, penalties).",
         {"teams": {"type": "ARRAY", "items": S}, **SESSION_PARAMS, "question": S}, ["teams"], team_comparison_tool,
         lambda a: "Comparing " + " vs ".join(a.get("teams") or [])),
    Tool("telemetry_comparison", "Car telemetry for one or two drivers' laps, drawn as the user asks: speed, throttle, brake, "
         "gear, RPM and the time gap between them, with chosen turns highlighted on the traces and the track map, and an "
         "optional close-up. Default: each driver's fastest lap; laps = [lap for driver 1, lap for driver 2].",
         {"drivers": DRIVERS, **SESSION_PARAMS, "laps": {"type": "ARRAY", "items": I},
          "channels": {"type": "ARRAY", "items": {"type": "STRING", "enum": ["speed", "delta", "throttle", "brake", "gear", "rpm"]},
                       "description": "Only these traces (default all)"},
          "highlight_turns": {"type": "ARRAY", "items": I, "description": "Corner numbers to highlight, e.g. [6]"},
          "zoom": {"type": "BOOLEAN", "description": "Zoom the traces to the highlighted turns"}},
         ["drivers"], telemetry_tool, lambda a: "Comparing telemetry: " + " vs ".join(a.get("drivers") or [])),
    Tool("incident_telemetry", "Telemetry of the exact lap of a driver's incident (from the stewards' decision and race control): "
         "finds the lap, the turn and the other car involved, then shows both cars' traces on that lap with the turn highlighted "
         "and a corner-by-corner readout. Use for 'the lap where X got the penalty', 'show the incident'.",
         {"driver": S, **SESSION_PARAMS, "other_driver": S,
          "channels": {"type": "ARRAY", "items": {"type": "STRING", "enum": ["speed", "delta", "throttle", "brake", "gear", "rpm"]}},
          "zoom": {"type": "BOOLEAN"}}, ["driver"], incident_telemetry_tool, lambda a: f"Finding {a.get('driver')}'s incident lap"),
    Tool("lap_chart", "A per-lap chart for the drivers and laps the user names: lap_time, sector_1/2/3, speed_trap, position, "
         "gap_to_leader, gap_between (two drivers), tyre_age.",
         {"metric": {"type": "STRING", "enum": ["lap_time", "sector_1", "sector_2", "sector_3", "speed_trap", "position",
                                                "gap_to_leader", "gap_between", "tyre_age"]},
          "drivers": DRIVERS, **SESSION_PARAMS, "lap_from": I, "lap_to": I, "include_pit_laps": {"type": "BOOLEAN"}},
         ["metric"], lap_chart_tool, lambda a: f"Drawing {a.get('metric', 'lap').replace('_', ' ')} by lap"),
    Tool("tyre_strategy_analysis", "Race tyre and strategy models (Grand Prix races only): degradation (wear per compound, corrected "
         "for fuel, traffic, safety cars), strategy_cost (why a driver lost time to another; better pit windows), pit_stop_losses, "
         "fuel_and_traffic, scorecard (every driver's strategy).",
         {"analysis": {"type": "STRING", "enum": list(TYRE_ANALYSES)}, "year": I, "grand_prix": SESSION_PARAMS["grand_prix"], "drivers": DRIVERS},
         ["analysis"], tyre_tool, lambda a: f"Running the tyre model: {a.get('analysis', '').replace('_', ' ')}"),
    Tool("season_analysis", "Season-level views: driver_standings, constructor_standings, teammate_head_to_head, driver_season, "
         "tyre_wear_by_circuit.", {"analysis": {"type": "STRING", "enum": ["driver_standings", "constructor_standings",
         "teammate_head_to_head", "driver_season", "tyre_wear_by_circuit"]}, "year": I, "drivers": DRIVERS, "team": S},
         ["analysis"], season_tool, lambda a: f"Season view: {a.get('analysis', '').replace('_', ' ')}"),
    Tool("season_leaderboard", "Season-wide rankings computed from every race: lap1_places_gained, places_gained (grid to "
         "flag), best_drives (biggest single-race climbs), pit_stops (crew and driver stop times, pit lane), overtakes, "
         "finishes (wins, podiums, points finishes, DNFs, average finish).",
         {"metric": {"type": "STRING", "enum": list(season.LEADERBOARDS)}, "year": I, "drivers": DRIVERS, "top": I},
         ["metric"], season_leaderboard_tool, lambda a: f"Ranking the season: {a.get('metric', '').replace('_', ' ')}"),
    Tool("search_news", "Recent F1 news (headline and summary from BBC Sport, Autosport, Motorsport.com, Formula1.com, "
         "RaceFans, PlanetF1): announcements, signings, staff and engineer changes, contracts, injuries, rumours, "
         "anything after the last race or newer than encyclopedia articles.",
         {"query": S, "days": {"type": "INTEGER", "description": "Only the last N days (optional)"}}, ["query"], news_tool,
         lambda a: f"Searching the news: '{a.get('query', '')}'"),
    Tool("session_incidents", "Race-control messages (investigations, penalties, notes) and the stewards' decisions of one "
         "session, optionally for one driver. Use for 'what happened to X' and before judging a stewards' decision.",
         {**SESSION_PARAMS, "driver": S}, [], incidents_tool, lambda a: f"Reading race control: {a.get('grand_prix') or 'latest'}"),
    Tool("search_regulations", "Search the FIA rulebook: 2026 F1 Regulations sections A (general), B (sporting), C (technical), "
         "D/E (financial, cost cap), F (operational), the International Sporting Code (stewards' powers, penalties, review, "
         "appeals) and the 2027 sporting regulations. Returns clauses with article numbers and page links.",
         {"query": S, "section": {"type": "STRING", "enum": list(REG_SECTIONS)}}, ["query"], regulations_tool,
         lambda a: f"Searching the regulations: '{a.get('query', '')}'"),
    Tool("search_stewards_decisions", "Search official FIA stewards' decisions (2021-2026): the fact, infringement, penalty and the "
         "stewards' reasoning, plus right-of-review rulings. Use for precedent: how similar incidents were judged.",
         {"query": {"type": "STRING", "description": "What happened, e.g. 'leaving the track gaining an advantage'"}, "year": I,
          "driver": {"type": "STRING", "description": "Driver surname"}, "grand_prix": S,
          "penalty": {"type": "STRING", "description": "e.g. 'time penalty', 'grid drop', 'reprimand', 'no further action'"}},
         ["query"], stewards_tool, lambda a: f"Searching stewards' decisions: '{a.get('query', '')}'"),
    Tool("search_f1_knowledge", "Search background knowledge: people (drivers, team principals, officials), teams (history, "
         "ownership), business (Liberty Media, FOM, Concorde Agreement, cost cap, entries), controversies, and season and race reports.",
         {"query": S, "topic": {"type": "STRING", "enum": list(TOPICS)}}, ["query"], knowledge_tool,
         lambda a: f"Searching F1 knowledge: '{a.get('query', '')}'"),
]
BY_NAME = {t.name: t for t in TOOLS}


def call(name: str, args: dict[str, Any], question: str = "") -> ToolResult:
    tool = BY_NAME.get(name)
    if tool is None:
        return ToolResult(f"Unknown tool {name}.")
    clean = {k: v for k, v in (args or {}).items() if k in tool.params and v not in (None, "", [])}
    if question and "question" in inspect.signature(tool.fn).parameters and "question" not in clean:
        clean["question"] = question                 # the user's own words, for tools that use them
    return tool.fn(**clean)
