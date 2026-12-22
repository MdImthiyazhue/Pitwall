"""Turn a parsed question into an answer: pick the session, run the analysis, suggest follow-ups.

`answer()` yields events so the UI can show progress while data loads:
  {"event": "context", ...}   what was understood (season, GP, session, drivers)
  {"event": "status", "text"}  what is being computed
  {"event": "block", "block"}  one piece of the answer (text, chart, table, ...)
  {"event": "suggestions", "items"}
  {"event": "done", "query": {...}}  the resolved query, to send back as context next time
"""
from __future__ import annotations

import logging
import traceback
from collections.abc import Iterator

from .. import blocks as B
from .. import present
from ..analysis import compare, quali, race, season, telemetry, tyres
from ..data import catalog
from ..data.session import load_ref
from ..data.store import DataUnavailable
from . import nlu
from .nlu import KNOWLEDGE_INTENTS, SEASON_INTENTS, Query

log = logging.getLogger(__name__)

TITLES = {
    "overview": "Race summary", "positions": "Positions", "gaps": "Gaps", "pace": "Race pace", "strategy": "Tyre strategy",
    "fastest": "Fastest laps & speed", "race_control": "Race control", "weather": "Weather", "overtakes": "Overtakes",
    "quali": "Qualifying", "practice": "Practice", "telemetry": "Telemetry", "degradation": "Tyre degradation",
    "strategy_cost": "Strategy cost", "pit_losses": "Pit-stop losses", "confounders": "Fuel, traffic & conditions",
    "scorecard": "Strategy scorecard", "team_compare": "Team battle", "stewards": "Stewards & incidents", "rules": "Regulations",
    "knowledge": "F1 knowledge", "driver_race": "Driver's race", "driver_compare": "Driver comparison",
    "standings": "Championship", "teammates": "Teammate head-to-head",
    "driver_season": "Driver season", "tyre_season": "Tyre wear across the season", "report": "Race report",
}
TYRE_INTENTS = {"degradation", "strategy_cost", "pit_losses", "confounders", "scorecard"}
EXAMPLES = [
    "Who won the last race?", "Why did Russell lose to Antonelli at Monza?", "Compare Norris and Verstappen telemetry in Silverstone qualifying",
    "How fast did the tyres degrade in Bahrain?", "Show the tyre strategies in Singapore", "Championship standings",
    "Leclerc vs Hamilton head to head", "Which circuits were hardest on tyres this season?", "Long-run pace in FP2 at Suzuka",
    "Give me a full report on the Las Vegas Grand Prix",
]


def help_blocks(prefix: str | None = None) -> list[dict]:
    md = (prefix + "\n\n" if prefix else "") + (
        "I answer questions about Formula 1 sessions with the official timing data: results, positions, gaps, race pace, "
        "tyre strategy and degradation, pit stops, telemetry (speed, throttle, brake, gears), qualifying, practice long runs, "
        "race control, weather, overtakes and the championship.\n\n"
        "Name a driver, a Grand Prix and what you want to see. I remember the race and drivers you last asked about, so "
        "follow-ups like *\"and his tyre strategy?\"* work.")
    return [B.text(md), B.suggestions(EXAMPLES[:6])]


def resolve_session(q: Query):
    name = nlu.session_for(q)
    if q.intent in TYRE_INTENTS or q.intent == "report":
        name = "Race"
    rnd = None if q.latest else q.round
    try:
        return catalog.find(q.year, rnd, name)
    except LookupError:
        if name.startswith("Practice"):
            for alt in ("Practice 2", "Practice 1", "Practice 3"):
                try:
                    return catalog.find(q.year, rnd, alt)
                except LookupError:
                    continue
        raise


def _run(q: Query, ref, text: str) -> list[dict]:
    i = q.intent
    if i in SEASON_INTENTS or i == "standings":
        if i == "standings":
            teams = bool(q.teams) or "constructor" in text.lower() or "team" in text.lower()
            return season.standings(q.year, teams=teams, drivers=q.drivers or None)
        if i == "teammates":
            return season.teammates(q.year, q.drivers or None, q.teams[0] if q.teams else None)
        if i == "driver_season":
            return season.driver_season(q.year, q.drivers)
        return season.tyre_season(q.year)
    ses = load_ref(ref)
    if i == "team_compare":
        return compare.team_battle(ses, q.teams, text=text)
    if i == "driver_race" and q.drivers:
        return compare.driver_race(ses, q.drivers[0])
    if i == "driver_compare" and len(q.drivers) >= 2:
        return compare.driver_comparison(ses, q.drivers[:2])
    if q.teams and not q.drivers:
        # "McLaren's strategy", "Ferrari pace": the team's drivers in this session
        names = compare.resolve_teams(ses, q.teams)
        q.drivers = ses.drivers[ses.drivers["team"].isin(names)]["code"].tolist()
    if i in TYRE_INTENTS:
        fn = {"degradation": tyres.degradation, "strategy_cost": tyres.strategy_cost, "pit_losses": tyres.pit_losses,
              "confounders": tyres.confounders, "scorecard": tyres.scorecard}[i]
        return fn(ref, drivers=q.drivers)
    if i == "telemetry":
        drivers = q.drivers or ses.finishing_order()[:2]
        out = []
        if not q.drivers:
            out.append(B.notice(f"No drivers named, so comparing the top two: {drivers[0]} and {drivers[1]}."))
        return out + telemetry.compare(ses, drivers, q.laps or None)
    if i == "report":
        return report(q, ref)
    if i == "quali" or (i == "overview" and ref.is_quali):
        return quali.results(ses)
    if i == "practice" or (i == "overview" and ref.type == "Practice"):
        return quali.practice(ses)
    fn = {"overview": race.overview, "positions": race.positions, "gaps": race.gaps, "pace": race.pace, "strategy": race.strategy,
          "fastest": race.fastest, "race_control": race.race_control, "weather": race.weather, "overtakes": race.overtakes}.get(i, race.overview)
    return fn(ses, drivers=q.drivers or None)


def report(q: Query, ref) -> list[dict]:
    """A multi-section debrief, the same pieces a strategy engineer would put in a post-race pack."""
    ses = load_ref(ref)
    out = [B.text(f"# {ref.year} {ref.gp}: post-race report")]
    sections = [("Result", lambda: race.overview(ses)), ("Tyre strategy", lambda: race.strategy(ses)),
                ("Race pace", lambda: race.pace(ses)), ("Gaps to the leader", lambda: race.gaps(ses))]
    if ref.name == "Race":
        sections += [("Tyre degradation", lambda: tyres.degradation(ref, drivers=q.drivers)),
                     ("Strategy cost" + (f": {q.drivers[0]}" if q.drivers else ""), lambda: tyres.strategy_cost(ref, drivers=q.drivers)),
                     ("Pit stops", lambda: tyres.pit_losses(ref))]
    sections += [("Fastest laps and speed", lambda: race.fastest(ses)), ("Race control and weather", lambda: race.race_control(ses))]
    for title, fn in sections:
        out.append(B.text(f"## {title}"))
        try:
            out += fn()
        except Exception as exc:  # noqa: BLE001 - one failed section must not sink the report
            log.warning("report section %s failed: %s", title, exc)
            out.append(B.notice(f"The section “{title}” could not be built for this race.", "warning"))
    return out


def suggest(q: Query, ref) -> list[str]:
    i, d = q.intent, q.drivers
    gp = ref.gp.replace(" Grand Prix", "") if ref else ""
    try:
        order = load_ref(ref).finishing_order() if ref else []
    except Exception:  # noqa: BLE001
        order = []
    a = d[0] if d else (order[1] if len(order) > 1 else "")
    b = d[1] if len(d) > 1 else (order[0] if order else "")
    if a in order and b in order and order.index(a) < order.index(b):
        a, b = b, a                       # "why did <the one behind> lose to <the one ahead>"
    s = {
        "overview": [f"Why did {a} lose to {b}?", "Show the tyre strategies", "How did the tyres degrade?",
                     f"Compare {b} and {a} telemetry in qualifying", "Show the gaps to the leader", "Full report"],
        "strategy": ["How much did a pit stop cost?", "How did the tyres degrade?", f"Why did {a} lose to {b}?", "Strategy scorecard"],
        "degradation": ["What about fuel and traffic?", f"Why did {a} lose to {b}?", "Which circuits were hardest on tyres this season?"],
        "strategy_cost": ["Strategy scorecard for everyone", "How much did a pit stop cost?", f"Show {a} and {b} gaps lap by lap"],
        "telemetry": [f"{a} vs {b} in the race", "Qualifying results", f"Head to head {a} vs teammate"],
        "quali": [f"Compare {order[0] if order else a} and {order[1] if len(order) > 1 else b} telemetry", f"Who won the {gp} race?", "Speed traps"],
        "practice": [f"{gp} qualifying results", "Long-run pace in FP2", "Who won the race?"],
        "driver_race": [f"Compare {a} with his teammate's telemetry", f"How did the tyres degrade in {gp}?", f"Who won the {gp} race?"],
        "team_compare": [f"Show the {gp} tyre strategies", f"{gp} race pace comparison", "Constructors' standings",
                         "Teammate head-to-heads"],
        "standings": ["Constructors' standings", "Teammate head-to-heads", f"How has {a or 'Norris'} done this season?"],
        "teammates": ["Championship standings", f"How has {a or 'Leclerc'} done this season?"],
        "driver_season": [f"{a} vs teammate head to head", "Championship standings"],
        "tyre_season": ["Championship standings", "How did the tyres degrade in Barcelona?"],
    }.get(i, ["Show the tyre strategies", "Race pace comparison", "Full report", "Championship standings"])
    return [x for x in s if x and "  " not in x and not x.startswith(" ")][:5]


def answer(text: str, context: Query | None = None) -> Iterator[dict]:
    text = (text or "").strip()[:500]
    try:
        q = nlu.parse(text, context)
    except DataUnavailable as exc:
        yield {"event": "block", "block": B.notice(str(exc), "error")}
        yield {"event": "done", "query": None}
        return
    if q.intent == "help" or (q.intent == "unknown" and not q.explicit):
        yield {"event": "understood", "confident": q.intent == "help", "query": q.to_dict()}
        for b in help_blocks(None if q.intent == "help" else "I couldn't tell what you'd like to see from that question."):
            yield {"event": "block", "block": b}
        yield {"event": "done", "query": (context.to_dict() if context else None)}
        return
    if q.intent == "unknown":
        q.intent = "overview"
    if q.intent in KNOWLEDGE_INTENTS:
        from . import knowledge
        yield {"event": "context", "label": TITLES[q.intent], "title": TITLES[q.intent], "intent": q.intent,
               "session": None, "drivers": q.drivers, "year": q.year}
        yield {"event": "status", "text": "Searching the rulebook, stewards' decisions and articles…"}
        try:
            for b in present.arrange(knowledge.answer(q, text), None, text):
                yield {"event": "block", "block": b}
        except Exception as exc:  # noqa: BLE001
            log.error("knowledge answer failed: %s", exc)
            yield {"event": "block", "block": B.notice(f"The knowledge search failed ({type(exc).__name__}).", "error")}
        follow = {"rules": ["What is the penalty for an unsafe release?", "How does the cost cap work?", "Who won the last race?"],
                  "stewards": ["What does the rulebook say about leaving the track?", "Penalties in the last race", "Championship standings"],
                  "knowledge": ["Who owns Formula One?", "What is the Concorde Agreement?", "Championship standings"]}[q.intent]
        yield {"event": "suggestions", "items": follow}
        yield {"event": "done", "query": q.to_dict()}
        return
    ref = None
    try:
        if q.intent not in SEASON_INTENTS:
            ref = resolve_session(q)
            q.round, q.session, q.year = ref.round, ref.name, ref.year
        label = ref.label if ref else f"{q.year} season"
        yield {"event": "context", "label": label, "title": TITLES.get(q.intent, "Answer"), "intent": q.intent,
               "session": ref.to_dict() if ref else None, "drivers": q.drivers, "year": q.year}
        yield {"event": "status", "text": f"Loading {label} timing data…" if ref else f"Loading the {q.year} season…"}
        blocks = _run(q, ref, text)
    except (LookupError, DataUnavailable) as exc:
        blocks = [B.notice(str(exc), "warning")]
    except Exception as exc:  # noqa: BLE001 - never crash the conversation
        log.error("analysis failed: %s\n%s", exc, traceback.format_exc())
        blocks = [B.notice(f"Something went wrong while building that answer ({type(exc).__name__}). Try another question "
                           "or a different session.", "error")]
    for b in present.arrange(blocks, None, text):        # show what the question needs, offer the rest
        yield {"event": "block", "block": b}
    yield {"event": "suggestions", "items": suggest(q, ref) if ref or q.intent in SEASON_INTENTS else EXAMPLES[:4]}
    yield {"event": "done", "query": q.to_dict()}


def query_from_dict(d: dict | None) -> Query | None:
    if not d:
        return None
    return Query(text="", intent=d.get("intent") or "unknown", year=d.get("year"), round=d.get("round"),
                 session=d.get("session"), drivers=list(d.get("drivers") or []), teams=list(d.get("teams") or []),
                 laps=list(d.get("laps") or []))
