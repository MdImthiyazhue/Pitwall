"""The agent: Pitwall does the work; a language model plans the lookups and writes the result up clearly.

  1. plan     the model reads the question and chooses Pitwall's analyses / searches (one round, in parallel)
  2. compute  Pitwall runs them: timing analyses, tyre models, rulebook, stewards' decisions, facts
  3. write    the model writes a clear answer using ONLY Pitwall's results (streamed to the user)
  4. verify   Pitwall checks every number in the written answer against its own results; sentences with a
              number it did not produce are removed, and if too much fails the answer falls back to
              Pitwall's own text

Event stream: status, tool (progress), answer_delta / answer (the text), block (charts, optional extras,
sources), suggestions, done.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from queue import Queue
from threading import Thread

from .. import present
from ..config import SETTINGS
from ..data.store import DataUnavailable
from . import llm, tools

log = logging.getLogger(__name__)

PLAN = """You plan lookups for Pitwall, a Formula 1 analysis application. Today is {today}; default season {season}.
Read the question and call the Pitwall tools that answer it. Call ALL the tools you need in this single step
(they run in parallel). Do not write an answer: Pitwall computes it and it is written up afterwards.

- results / who won / what happened -> session_results
- one driver's race, "how did X do / win / recover" -> driver_session (add session_results for context)
- driver vs driver, "how did X beat Y" -> driver_comparison
- team vs team or how a team did -> team_comparison
- why a driver lost time, strategy right or wrong -> tyre_strategy_analysis(strategy_cost) and driver_comparison
- penalties, incidents, stewards, was it fair, "what if X hadn't been penalised", "has anyone been penalised for the
  same" -> session_incidents with the driver (adds the rule, precedent and what the penalty cost in positions)
- how offences are judged in general -> search_stewards_decisions
- rules -> search_regulations; people, teams, business, ownership, history -> search_f1_knowledge
- who holds a role (race engineer, team principal, seat), signings, transfers, announcements, "next season", "latest"
  -> search_f1_knowledge AND search_news (news is newer than the encyclopedia)
- telemetry, braking, where faster -> telemetry_comparison; tyre wear -> tyre_strategy_analysis(degradation)
- telemetry of an incident / "the lap where X got the penalty" -> incident_telemetry (it finds the lap, turn and other car)
- charts: build exactly what the user describes. Telemetry: pass the drivers, laps, channels (e.g. only speed and
  brake), highlight_turns and zoom they ask for. Per-lap charts (lap times, sectors, gaps, positions over chosen laps)
  -> lap_chart with metric, drivers, lap_from, lap_to.
- championship, standings, teammates, one driver's season -> season_analysis
- season-wide rankings and "who did X most / best / worst all season" (lap-1 gains, places gained, best or most
  underrated drives, pit stops / pit lane, overtakes, wins / podiums / DNFs) -> season_leaderboard
- "corner by corner", "where did X lose time" on a lap -> telemetry_comparison
- creative formats (posts, threads, scripts, carousels, debriefs) need the same facts: plan the analyses that
  produce them (e.g. driver_session + session_results for a race story, driver_comparison for a rivalry)
- hypotheticals across eras or about the future cannot be computed: call the tools that give the real facts behind
  them (e.g. both drivers' seasons) so the answer can compare what is known
If the message is small talk or not about F1, call no tools.

Season calendar: {calendar}
Conversation context: {context}"""

WRITE = """You are Pitwall's writer. Write the answer to the user's question for an F1 fan, clearly and naturally, like a
knowledgeable journalist. Use ONLY the facts and numbers in "Pitwall's results" below: they are the only source
of truth. Never add facts, numbers, names or dates that are not in the results. If the results do not answer the
question, say briefly what Pitwall cannot work out and then give the closest thing it did find.

Style:
- Start with the direct answer in one or two sentences.
- Then explain the main reasons in short paragraphs or 3-5 bullets. Plain English: explain jargon briefly.
- Prefer the few numbers that matter (positions, gaps, penalties, laps); do not list every statistic.
- Never write "the provided results", "the data provided" or mention tools, models or citations. About {words} words.
- If the user asks for a format (a tweet or thread, a script with timings, a carousel, captions, a debrief, a list of
  stats, a headline), write in that format and length instead of the default, still with only Pitwall's facts.
  Use drivers' names rather than three-letter codes in prose. Never mention item ids (b4) in the answer text.
- News items are reports: attribute them ("Autosport reported on 7 December that..."). If news and encyclopedia
  passages differ, say which is newer.
- For stewards' decisions give what happened, the rule, the stewards' reasoning, and how similar cases were
  judged; if asked whether it was fair, compare with those cases. State how their outcomes split exactly as Pitwall
  counts them ("of N similar cases, X got ..., Y got ..."). Call a penalty consistent only when
  Pitwall says it matches every comparable case.
- The charts and tables listed under "Items" are drawn by Pitwall and shown right under your answer. When the user
  asked for a chart or telemetry and one is listed, it IS available: say in a sentence what it shows (which drivers,
  lap and turns) and what to look for, using the numbers in the results. Never say a listed chart is unavailable.

After the answer, add exactly these two lines:
CHART: the id of the one chart that best supports the answer (e.g. b4); if the user asked for a chart, graph or
telemetry, the ids of the charts that match their request (several, comma-separated, most specific first);
"none" for a simple fact
FOLLOW-UPS: three short follow-up questions separated by " | \""""


def _context_note(ctx: dict | None) -> str:
    if not ctx:
        return "none yet."
    parts = []
    if ctx.get("year"):
        parts.append(f"season {ctx['year']}")
    if ctx.get("round"):
        try:
            from ..data import catalog
            s = catalog.season(ctx["year"])
            gp = s.loc[s["round"] == ctx["round"], "gp"]
            parts.append(f"Grand Prix: {gp.iat[0] if len(gp) else 'round ' + str(ctx['round'])}")
        except Exception:  # noqa: BLE001
            parts.append(f"round {ctx['round']}")
    if ctx.get("session"):
        parts.append(f"session {ctx['session']}")
    if ctx.get("drivers"):
        parts.append("drivers " + ", ".join(ctx["drivers"]))
    if ctx.get("teams"):
        parts.append("teams " + ", ".join(ctx["teams"]))
    return "last discussed " + "; ".join(parts) + "." if parts else "none yet."


def _calendar_note(year: int) -> str:
    try:
        from ..data import catalog
        gps = catalog.grands_prix(year)
    except Exception:  # noqa: BLE001
        return "unavailable."
    if not gps:
        return f"no finished {year} sessions yet."
    lines = [f"R{g['round']} {g['gp']} ({g['location']}, {g['date'][:10]})" for g in gps]
    return f"{year}: " + "; ".join(lines) + f". Latest: {gps[-1]['gp']} (round {gps[-1]['round']})."


# --------------------------------------------------------------------------- verification
# Any number not glued to a preceding letter (so "22nd" and "5s" are checked, "B1.8.6" and "MCL40" are not)
_NUM = re.compile(r"(?<![\w.:])(\d+(?:[.,:]\d+)*)")


def _numbers(text: str) -> list[str]:
    return [m.group(1).rstrip(".,") for m in _NUM.finditer(text)]


def _as_float(tok: str) -> float | None:
    t = tok.replace(",", "")
    if ":" in t:                                     # lap time 1:29.481 -> seconds
        try:
            m, s = t.split(":", 1)
            return int(m) * 60 + float(s)
        except ValueError:
            return None
    try:
        return float(t)
    except ValueError:
        return None


# Format scaffolding is not a claim: thread counters (2/4), tweet/slide labels, script timestamps (0:10-0:20),
# list numbering at the start of a line.
_SCAFFOLD = re.compile(r"\b\d{1,2}\s*/\s*\d{1,2}\b(?!\s*(?:laps?|races?|s\b))|\b(?:tweet|slide|part|stat|scene|card|post)\s*#?\d+\b"
                       r"|\b0?\d:\d{2}\s*[-–]\s*0?\d:\d{2}\b|\b0:\d{2}\b|^\s*(?:[-*]\s*)?\(?\d{1,2}[.)]\s", re.I | re.M)


def verify(answer: str, evidence: str, question: str = "") -> tuple[str, int, int]:
    """Drop sentences that contain a number Pitwall did not produce. Returns (text, kept, dropped).

    Numbers the user wrote themselves ("5 stats", "4 tweets") and format scaffolding are not checked.
    """
    ev_tokens = set(_numbers(evidence)) | set(_numbers(question))
    ev_vals = [v for v in (_as_float(t) for t in ev_tokens) if v is not None]

    def known(tok: str) -> bool:
        if tok in ev_tokens:
            return True
        v = _as_float(tok)
        if v is None:
            return False
        tol = max(0.051, abs(v) * 0.005)               # allow rounding (3.857 -> 3.9)
        return any(abs(v - e) <= tol for e in ev_vals)

    kept, dropped, out_lines = 0, 0, []
    for line in answer.split("\n"):
        sents = re.split(r"(?<=[.!?])\s+(?=[A-Z*\"“(])", line)
        good = []
        for s in sents:
            if all(known(t) for t in _numbers(_SCAFFOLD.sub(" ", s))):
                good.append(s)
                kept += 1 if s.strip() else 0
            else:
                dropped += 1
        if good:
            out_lines.append(" ".join(good))
        elif not line.strip():
            out_lines.append("")
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(ln for ln in out_lines if ln.strip() not in ("-", "*"))).strip()
    return text, kept, dropped


def _evidence(items: dict[str, dict], summaries: list[str]) -> str:
    parts = list(summaries)
    for b in items.values():
        parts.append(json.dumps(b.get("markdown") or b.get("items") or b.get("rows") or b.get("entries") or "",
                                ensure_ascii=False, default=str))
    return "\n".join(parts)


# --------------------------------------------------------------------------- the loop
_WANTS_TRACE = re.compile(r"\btelemetry\b|\btraces?\b|\bbrak(?:e|ing) (?:point|trace)|\bthrottle\b", re.I)
_INCIDENT = re.compile(r"\bincident|\bpenal|\bcollision|\bcrash|\bclash|\bcontact\b|\bleft the track|\binvestigat", re.I)
_TRACE_TOOLS = {"telemetry_comparison", "incident_telemetry"}


def _ensure_lookup(message: str, calls: list[dict]) -> list[dict]:
    """An F1 question the model planned nothing for is still looked up, so it is never answered from memory."""
    if calls:
        return calls
    from ..engine import nlu
    q = nlu.parse(message)
    if q.intent == "help" or (q.intent == "unknown" and not q.explicit and not q.teams):
        return calls                                              # small talk, or nothing to do with F1
    return [{"name": "search_f1_knowledge", "args": {"query": message[:200]}},
            {"name": "search_news", "args": {"query": message[:200]}}]


def _shift_citations(text: str, offset: int) -> str:
    """Tools number their sources from 1; the answer lists all tools' sources together."""
    return re.sub(r"\[(\d+)\]", lambda m: f"[{int(m.group(1)) + offset}]", text) if offset else text


def _ensure_chart(message: str, calls: list[dict]) -> list[dict]:
    """The user asked for telemetry: make sure the matching chart is computed, whatever else was planned."""
    names = {c.get("name") for c in calls}
    if not _WANTS_TRACE.search(message) or names & _TRACE_TOOLS:
        return calls
    if _INCIDENT.search(message):
        base = next((c.get("args") or {} for c in calls if c.get("name") in ("session_incidents", "search_stewards_decisions")), {})
        driver = base.get("driver") or next((d for d in (base.get("drivers") or [])), None)
        q = None
        if not driver or not base.get("grand_prix"):               # read them from the question itself
            from ..engine import nlu
            q = nlu.parse(message)
            driver = driver or next(iter(q.drivers or []), None)
        if driver:
            args = {k: base[k] for k in ("year", "grand_prix", "session") if base.get(k)}
            if q is not None and not args.get("grand_prix") and q.round:
                from ..data import catalog
                args["grand_prix"] = catalog.find(q.year or SETTINGS.default_year, q.round, "Race").gp
            return [{"name": "incident_telemetry", "args": {"driver": driver, **args}}] + calls
    return calls


def answer(message: str, context: dict | None = None, history: list[dict] | None = None) -> Iterator[dict]:
    year = int((context or {}).get("year") or SETTINGS.default_year)
    today = datetime.now(timezone.utc).strftime("%d %B %Y")
    hist = []
    for h in (history or [])[-6:]:
        text = str(h.get("content") or "")[:1500]
        if text:
            hist.append({"role": "user" if h.get("role") == "user" else "model", "parts": [{"text": text}]})

    # 1. plan
    yield {"event": "status", "text": "Looking it up…"}
    plan_system = PLAN.format(today=today, season=SETTINGS.default_year, context=_context_note(context),
                              calendar=_calendar_note(year))
    content = llm.generate(hist + [{"role": "user", "parts": [{"text": message[:2000]}]}], plan_system,
                           [{"functionDeclarations": [t.schema() for t in tools.TOOLS]}])
    calls = _ensure_lookup(message, [p["functionCall"] for p in content["parts"] if "functionCall" in p])
    calls = _ensure_chart(message, calls)[:5]

    # 2. compute
    items: dict[str, dict] = {}
    sources: list[dict] = []
    summaries: list[str] = []
    last_ref, last_args = None, {}
    if calls:
        labels = []
        for n, call in enumerate(calls):
            tool = tools.BY_NAME.get(call.get("name", ""))
            labels.append(tool.label(call.get("args") or {}) if tool else call.get("name", ""))
            yield {"event": "tool", "id": str(n), "label": labels[-1], "state": "running"}
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            results = list(pool.map(lambda c: _run_tool(c, message), calls))
        for n, (call, (res, state)) in enumerate(zip(calls, results, strict=True)):
            offset = len(sources)
            sources += res.sources
            ids = []
            for b in res.blocks:
                if b["type"] == "text" and res.sources:
                    b = {**b, "markdown": _shift_citations(b["markdown"], offset)}
                bid = f"b{len(items) + 1}"
                items[bid] = {**b, "origin": labels[n]}
                ids.append(f"{bid} = {_describe(b)}")
            summaries.append(f"### {labels[n]}" + (f" ({res.session.label})" if res.session is not None else "")
                             + "\n" + re.sub(r"\[\d+\]", "", res.summary)[:5000] + ("\nItems: " + "; ".join(ids) if ids else ""))
            if res.session is not None:
                last_ref, last_args = res.session, call.get("args") or {}
            yield {"event": "tool", "id": str(n), "label": labels[n], "state": state}

    # 3. write (streamed)
    yield {"event": "status", "text": "Writing the answer…"}
    words = 350 if present.guess_format(message) == "full_report" else 170
    results_text = "\n\n".join(summaries) if summaries else "(nothing: the question is not about F1 data, or Pitwall has nothing on it)"
    write_contents = hist + [{"role": "user", "parts": [{"text": f"Question: {message[:2000]}\n\nPitwall's results:\n{results_text}"}]}]
    q: Queue = Queue()
    Thread(target=_write_into, args=(q, write_contents, WRITE.format(words=words)), daemon=True).start()
    streamed, sent = "", 0
    while True:
        kind, value = q.get()
        if kind == "text":
            streamed += value
            visible = re.split(r"\n\s*(?:CHART|FOLLOW-?UPS?)\s*:", streamed, maxsplit=1, flags=re.I)[0]
            # hold back a short tail so a "CHART:" line is never shown half-written
            safe = len(visible) if len(visible) < len(streamed) else max(sent, len(visible) - 12)
            if safe > sent:
                yield {"event": "answer_delta", "text": visible[sent:safe]}
                sent = safe
        elif kind == "error":
            raise value
        else:
            final = "".join(p.get("text", "") for p in value["parts"] if not p.get("thought")) or streamed
            break

    # 4. verify
    body, chart_ids, follow = _split_tail(final)
    if calls:
        text, kept, dropped = verify(body, _evidence(items, summaries), message)
        if kept == 0 or dropped >= kept:
            log.info("written answer failed verification (%s kept, %s dropped); using Pitwall's text", kept, dropped)
            text = "\n\n".join(b["markdown"] for b in items.values() if b["type"] == "text") or text
    else:
        text = body
    yield {"event": "answer", "markdown": text}

    # The chart that supports the answer is shown; everything else Pitwall produced is one click away.
    shown = [i for i in chart_ids if i in items and items[i]["type"] in ("chart", "table")]
    if not shown and not chart_ids and present.guess_format(message) in ("comparison", "visual"):
        shown = [i for i, b in items.items() if b["type"] == "chart"][:1]
    for i in shown:
        yield {"event": "block", "block": {**items[i], "optional": False}}
    for i, b in items.items():
        if i not in shown and b["type"] in ("chart", "table", "kpis", "podium", "text"):
            yield {"event": "block", "block": {**b, "optional": True}}
    if sources:
        yield {"event": "block", "block": {"type": "sources", "items": [{**s, "n": i + 1, "cited": True} for i, s in enumerate(sources)]}}
    if follow:
        yield {"event": "suggestions", "items": follow}
    yield {"event": "done", "query": _query(last_ref, last_args, context)}


def _describe(b: dict) -> str:
    if b["type"] in ("chart", "table"):
        cap = f" ({b['caption']})" if b.get("caption") else ""
        return f"{b['type']} '{b.get('title') or ''}'{cap}"
    return "written detail" if b["type"] == "text" else b["type"]


def _write_into(q: Queue, contents, system) -> None:
    try:
        q.put(("content", llm.generate(contents, system, [], on_text=lambda t: q.put(("text", t)), temperature=0.4)))
    except Exception as exc:  # noqa: BLE001 - re-raised in the loop
        q.put(("error", exc))


_ITEM_ID = re.compile(r"\s*\(\s*(?:(?:chart|table|item)s?\s+)?b\d+(?:\s*(?:,|and|&)\s*b\d+)*\s*\)|(?<=chart|table)\s+b\d+\b", re.I)


def _split_tail(text: str) -> tuple[str, list[str], list[str]]:
    chart = re.search(r"^\s*\**CHART\**\s*:\s*(.+)$", text, re.I | re.M)
    follow = re.search(r"^\s*\**FOLLOW-?UPS?\**\s*:\s*(.+)$", text, re.I | re.M)
    cut = min([m.start() for m in (chart, follow) if m] or [len(text)])
    ids = re.findall(r"b\d+", chart.group(1)) if chart else []
    items = [x.strip(" -*•") for x in re.split(r"\s*\|\s*", follow.group(1))] if follow else []
    body = _ITEM_ID.sub("", text[:cut])                  # "the positions chart (b4)": ids are for Pitwall, not the reader
    return body.strip(), ids, [x for x in items if x][:3]


def _run_tool(call: dict, question: str = "") -> tuple[tools.ToolResult, str]:
    try:
        return tools.call(call.get("name", ""), call.get("args") or {}, question), "done"
    except Exception as exc:  # noqa: BLE001
        log.info("tool %s failed: %s", call.get("name"), exc)
        # Our own LookupErrors explain themselves; KeyError and IndexError are subclasses but mean a bug, not a reason.
        said = type(exc) is LookupError or isinstance(exc, DataUnavailable)
        why = str(exc) if said else "this analysis could not be computed for that request"
        return tools.ToolResult(f"Not available: {why}"), "error"


def _query(ref, args: dict, prev: dict | None) -> dict | None:
    if ref is None:
        return prev
    drivers = [str(d).upper()[:3] for d in (args.get("drivers") or ([args["driver"]] if args.get("driver") else []))]
    return {"intent": "overview", "year": ref.year, "round": ref.round, "session": ref.name, "drivers": drivers,
            "teams": list(args.get("teams") or []), "laps": []}

