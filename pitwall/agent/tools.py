"""The functions the language model may call. Every fact in an answer comes from one of these.

Each tool runs Pitwall's own analysis or knowledge search and returns a ToolResult:
  summary  compact text the model reads and reasons over
  blocks   charts, tables, KPIs shown to the user exactly as computed
  sources  numbered references (regulation clauses, stewards' documents, articles, analyses) for citations

Session and season analyses are defined here; rules and rulings live in rulings.py, articles and news in
passages.py. TOOLS at the end is the registry the model sees.
"""
from __future__ import annotations

import inspect
from typing import Any

from ..analysis import compare, quali, race, season, telemetry, tyres
from ..config import FIRST_SEASON, SETTINGS
from ..data import catalog
from ..data.session import load_ref
from .base import SESSIONS, Tool, ToolResult, analysis_result, driver_codes, resolve_session
from .passages import TOPICS, knowledge_tool, news_tool
from .rulings import REG_SECTIONS, incidents_tool, regulations_tool, stewards_tool


# --------------------------------------------------------------------------- session tools
def calendar_tool(year: int | None = None) -> ToolResult:
    year = int(year or SETTINGS.default_year)
    gps = catalog.grands_prix(year)
    lines = [f"R{g['round']} {g['gp']} ({g['location']}, {g['date'][:10]}): " + ", ".join(s["name"] for s in g["sessions"]) for g in gps]
    return ToolResult(f"{year} finished sessions:\n" + "\n".join(lines))


def results_tool(year=None, grand_prix=None, session=None) -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    ses = load_ref(ref)
    blocks = quali.results(ses) if ref.is_quali else quali.practice(ses) if ref.type == "Practice" else race.overview(ses)
    return analysis_result(blocks, ref, "results")


RACE_ANALYSES = {"positions": race.positions, "gaps": race.gaps, "pace": race.pace, "strategy": race.strategy,
                 "fastest_laps": race.fastest, "overtakes": race.overtakes, "race_control": race.race_control, "weather": race.weather}


def race_analysis_tool(analysis: str, year=None, grand_prix=None, session=None, drivers=None, teams=None) -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    ses = load_ref(ref)
    d = driver_codes(drivers)
    if teams and not d:
        names = compare.resolve_teams(ses, list(teams))
        d = ses.drivers[ses.drivers["team"].isin(names)]["code"].tolist()
    fn = RACE_ANALYSES.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown analysis '{analysis}'")
    return analysis_result(fn(ses, drivers=d or None), ref, analysis.replace("_", " "))


def driver_session_tool(driver: str, year=None, grand_prix=None, session=None) -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    return analysis_result(compare.driver_race(load_ref(ref), driver.upper()[:3]), ref, f"{driver.upper()[:3]}'s session")


def driver_comparison_tool(drivers: list[str], year=None, grand_prix=None, session=None) -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    d = driver_codes(drivers)
    return analysis_result(compare.driver_comparison(load_ref(ref), d), ref, "driver comparison " + " vs ".join(d))


def team_comparison_tool(teams: list[str], year=None, grand_prix=None, session=None, question: str = "") -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    return analysis_result(compare.team_battle(load_ref(ref), list(teams), text=question), ref, "team comparison")


def telemetry_tool(drivers: list[str], year=None, grand_prix=None, session=None, laps=None, channels=None,
                   highlight_turns=None, zoom=False) -> ToolResult:
    ref = resolve_session(year, grand_prix, session or ("Race" if laps else "Qualifying"))
    ses = load_ref(ref)
    d = driver_codes(drivers) or ses.finishing_order()[:2]
    blocks = telemetry.compare(ses, d, [int(x) for x in laps or []] or None, channels=channels,
                               highlight_turns=[int(t) for t in highlight_turns or []], zoom=bool(zoom))
    return analysis_result(blocks, ref, "telemetry " + " vs ".join(d))


def incident_telemetry_tool(driver: str, year=None, grand_prix=None, session=None, other_driver=None, channels=None,
                            zoom=False) -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    ses = load_ref(ref)
    blocks = telemetry.incident(ses, driver.upper()[:3], other_driver, channels=channels, zoom=bool(zoom))
    return analysis_result(blocks, ref, f"incident telemetry {driver.upper()[:3]}")


def lap_chart_tool(metric: str = "lap_time", drivers=None, year=None, grand_prix=None, session=None, lap_from=None,
                   lap_to=None, include_pit_laps=False) -> ToolResult:
    ref = resolve_session(year, grand_prix, session)
    return analysis_result(race.lap_chart(load_ref(ref), driver_codes(drivers) or None, metric, lap_from, lap_to, bool(include_pit_laps)),
                            ref, f"lap chart ({metric.replace('_', ' ')})")


TYRE_ANALYSES = {"degradation": tyres.degradation, "strategy_cost": tyres.strategy_cost, "pit_stop_losses": tyres.pit_losses,
                 "fuel_and_traffic": tyres.confounders, "scorecard": tyres.scorecard}


def tyre_tool(analysis: str, year=None, grand_prix=None, drivers=None) -> ToolResult:
    ref = resolve_session(year, grand_prix, "Race")
    fn = TYRE_ANALYSES.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown tyre analysis '{analysis}'")
    return analysis_result(fn(ref, drivers=driver_codes(drivers)), ref, analysis.replace("_", " "))


def _season_year(year) -> int:
    year = int(year or SETTINGS.default_year)
    if catalog.completed(year).empty:
        raise LookupError(f"Pitwall's timing data covers {FIRST_SEASON} onwards, so it has no {year} race data; "
                          f"its knowledge base (search_f1_knowledge) covers earlier seasons in words.")
    return year


def season_tool(analysis: str, year=None, drivers=None, team=None) -> ToolResult:
    year = _season_year(year)
    d = driver_codes(drivers)
    fn = {"driver_standings": lambda: season.standings(year, False, d or None),
          "constructor_standings": lambda: season.standings(year, True),
          "teammate_head_to_head": lambda: season.teammates(year, d or None, team),
          "driver_season": lambda: season.driver_season(year, d),
          "tyre_wear_by_circuit": lambda: season.tyre_season(year)}.get(analysis)
    if fn is None:
        raise LookupError(f"Unknown season analysis '{analysis}'")
    return analysis_result(fn(), None, f"{year} {analysis.replace('_', ' ')}")


def season_leaderboard_tool(metric: str, year=None, drivers=None, top=None) -> ToolResult:
    year = _season_year(year)
    return analysis_result(season.leaderboard(year, metric, driver_codes(drivers) or None, int(top or 10)), None,
                            f"{year} {metric.replace('_', ' ')}")


# --------------------------------------------------------------------------- registry
S = {"type": "STRING"}
I = {"type": "INTEGER"}
SESSION_PARAMS = {
    "year": {"type": "INTEGER", "description": f"Season, e.g. {SETTINGS.default_year}. Timing data exists from {FIRST_SEASON}."},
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
