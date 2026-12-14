"""The functions the language model may call. Every fact in an answer comes from one of these.

Each tool runs Pitwall's own analysis or knowledge search and returns:
  summary  compact text the model reads and reasons over
  blocks   charts, tables, KPIs shown to the user exactly as computed
  sources  numbered references (regulation clauses, stewards' documents, articles, analyses) for citations
"""
from __future__ import annotations

from dataclasses import dataclass, field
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
    return ToolResult(summarise(blocks), [b for b in blocks if b["type"] not in ("text", "suggestions")],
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


def team_comparison_tool(teams: list[str], year=None, grand_prix=None, session=None, question: str = "") -> ToolResult:
    ref = _session(year, grand_prix, session)
    return _analysis_result(compare.team_battle(load_ref(ref), list(teams), text=question), ref, "team comparison")


def telemetry_tool(drivers: list[str], year=None, grand_prix=None, session=None, laps=None) -> ToolResult:
    ref = _session(year, grand_prix, session or "Qualifying")
    ses = load_ref(ref)
    d = _drivers(drivers) or ses.finishing_order()[:2]
    return _analysis_result(telemetry.compare(ses, d, [int(x) for x in laps or []] or None), ref, "telemetry " + " vs ".join(d))


TYRE_ANALYSES = {"degradation": tyres.degradation, "strategy_cost": tyres.strategy_cost, "pit_stop_losses": tyres.pit_losses,
                 "fuel_and_traffic": tyres.confounders, "scorecard": tyres.scorecard}


def tyre_tool(analysis: str, year=None, grand_prix=None, drivers=None) -> ToolResult:
    ref = _session(year, grand_prix, "Race")
    fn = TYRE_ANALYSES.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown tyre analysis '{analysis}'")
    return _analysis_result(fn(ref, drivers=_drivers(drivers)), ref, analysis.replace("_", " "))


def season_tool(analysis: str, year=None, drivers=None, team=None) -> ToolResult:
    year = int(year or SETTINGS.default_year)
    d = _drivers(drivers)
    fn = {"driver_standings": lambda: season.standings(year, False, d or None),
          "constructor_standings": lambda: season.standings(year, True),
          "teammate_head_to_head": lambda: season.teammates(year, d or None, team),
          "driver_season": lambda: season.driver_season(year, d),
          "tyre_wear_by_circuit": lambda: season.tyre_season(year)}.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown season analysis '{analysis}'")
    return _analysis_result(fn(), None, f"{year} {analysis.replace('_', ' ')}")


def incidents_tool(year=None, grand_prix=None, session=None, driver=None) -> ToolResult:
    """Race-control messages and stewards' decisions for one session, optionally one driver."""
    ref = _session(year, grand_prix, session)
    ses = load_ref(ref)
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
    # For a driver's penalties, add the rule they broke and how comparable cases were judged.
    if num is not None:
        for d in [x for x in decs if x["kind"] == "decision" and "no further action" not in (x.get("penalties") or [])][:2]:
            rule = (d.get("articles") or [None])[0]
            clause = _rule_text(rule) if rule and not rule.startswith(("ISC", "App")) else None
            if clause:
                src.append({"title": clause["title"], "url": clause["url"], "kind": "regulation", "snippet": clause["text"][:220]})
                text += f"\n\nThe rule cited ({rule}) [{len(src)}]: {clause['text'][:900]}"
            head, cases = precedent(d)
            if head:
                text += "\n\n" + head + " Recent examples:"
                for c in cases:
                    src.append(_decision_source(c))
                    text += "\n" + _decision_line(c, len(src))
    table = B.table(pd.DataFrame({"Lap / time": [ln.split(":")[0] for ln in lines[:40]], "Message": [ln.split(": ", 1)[-1] for ln in lines[:40]]}),
                    "Race control messages") if lines else None
    return ToolResult(text, [table] if table else [], src, ref)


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


def _decision_source(d: dict) -> dict:
    return {"title": f"Stewards: {d['year']} {d['event']} – {d['title']}" + (f" (Doc {d['document']})" if d.get("document") else ""),
            "url": d["url"], "kind": "stewards", "snippet": (d.get("decision") or ", ".join(d.get("penalties") or []))[:200]}


# --------------------------------------------------------------------------- knowledge tools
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
    return ToolResult("\n\n".join(lines), [], src)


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
    return ToolResult("\n\n".join(_decision_line(d, i + 1) for i, d in enumerate(decs)),
                      [B.table(rows, "Stewards' decisions found", caption="Official FIA documents; open the sources for the full text.")],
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
            + f" in {seasons[0]}-{seasons[-1]}: " + ", ".join(f"{n} × {k}" for k, n in outcomes.most_common(6)) + ".")
    recent = sorted(same, key=lambda r: (r["year"], r.get("document") or 0), reverse=True)[:limit]
    return head, recent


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


def knowledge_tool(query: str, topic: str | None = None, k: int = 6) -> ToolResult:
    hits = kb.index().search(query, k=k, kinds=["wiki"], categories=TOPICS.get(topic or "", None))
    if not hits and topic:
        hits = kb.index().search(query, k=k, kinds=["wiki"])
    if not hits:
        return ToolResult("Nothing found in the knowledge base for that.")
    lines, src = [], []
    for i, (_, c) in enumerate(hits, 1):
        lines.append(f"[{i}] {c['title']}: {c['text'][:1200]}")
        src.append({"title": c["title"] + " (Wikipedia)", "url": c["url"], "kind": "article", "snippet": c["text"][:220]})
    return ToolResult("\n\n".join(lines), [], src)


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
    Tool("team_comparison", "Compare two teams (or one team with its nearest rival) in a session: who finished ahead and why, "
         "with reasons ranked by time (strategy, qualifying, start, pace, pit crew, retirements, penalties).",
         {"teams": {"type": "ARRAY", "items": S}, **SESSION_PARAMS, "question": S}, ["teams"], team_comparison_tool,
         lambda a: "Comparing " + " vs ".join(a.get("teams") or [])),
    Tool("telemetry_comparison", "Car telemetry for one or two drivers' laps: speed, throttle, brake, gear, RPM traces, time delta "
         "and where on track each was faster. Default: each driver's fastest lap; give laps to pick specific laps.",
         {"drivers": DRIVERS, **SESSION_PARAMS, "laps": {"type": "ARRAY", "items": I}}, ["drivers"], telemetry_tool,
         lambda a: "Comparing telemetry: " + " vs ".join(a.get("drivers") or [])),
    Tool("tyre_strategy_analysis", "Race tyre and strategy models (Grand Prix races only): degradation (wear per compound, corrected "
         "for fuel, traffic, safety cars), strategy_cost (why a driver lost time to another; better pit windows), pit_stop_losses, "
         "fuel_and_traffic, scorecard (every driver's strategy).",
         {"analysis": {"type": "STRING", "enum": list(TYRE_ANALYSES)}, "year": I, "grand_prix": SESSION_PARAMS["grand_prix"], "drivers": DRIVERS},
         ["analysis"], tyre_tool, lambda a: f"Running the tyre model: {a.get('analysis', '').replace('_', ' ')}"),
    Tool("season_analysis", "Season-level views: driver_standings, constructor_standings, teammate_head_to_head, driver_season, "
         "tyre_wear_by_circuit.", {"analysis": {"type": "STRING", "enum": ["driver_standings", "constructor_standings",
         "teammate_head_to_head", "driver_season", "tyre_wear_by_circuit"]}, "year": I, "drivers": DRIVERS, "team": S},
         ["analysis"], season_tool, lambda a: f"Season view: {a.get('analysis', '').replace('_', ' ')}"),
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


def call(name: str, args: dict[str, Any]) -> ToolResult:
    tool = BY_NAME.get(name)
    if tool is None:
        return ToolResult(f"Unknown tool {name}.")
    clean = {k: v for k, v in (args or {}).items() if k in tool.params and v not in (None, "", [])}
    return tool.fn(**clean)
