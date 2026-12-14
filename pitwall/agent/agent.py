"""The agent: a language model that plans and writes, while Pitwall does the analysis and finds the facts.

Event stream (same shape as the built-in engine, plus "tool", "answer" and a sources block):
  {"event": "tool", "id", "label", "state": "running"|"done"|"error"}
  {"event": "block", "block"}     charts and tables exactly as the analyses computed them
  {"event": "answer", "markdown"} the written answer, with [n] citations
  {"event": "block", "block": {"type": "sources", ...}}
  {"event": "suggestions", "items"} and {"event": "done", "query"}
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Thread
from datetime import datetime, timezone

from ..config import SETTINGS
from ..knowledge import index as kb
from . import llm, tools

log = logging.getLogger(__name__)
MAX_STEPS = 8

SYSTEM = """You are Pitwall, a Formula 1 analyst for fans, journalists and team staff. Today is {today}. The default
season is {season}. You work through tools that run Pitwall's own analyses on official timing data and search its
knowledge base (FIA rulebook, stewards' decisions 2021-2026, Wikipedia articles on people, teams and business).

Rules:
1. Every number, result, rule, decision or fact in your answer must come from a tool result in this conversation.
   Do not answer from memory. If the tools cannot answer, say what is missing.
2. Choose tools yourself. Request every tool you will need in the same step (they run in parallel); aim to answer
   after one or two rounds of tool calls.
   Resolve vague references ("the last race", "his teammate") with the conversation context and the calendar tool.
3. Cite sources inline with the bracketed numbers given in tool results, e.g. "... a 5-second penalty [3]".
   Analysis results are sources too.
4. Stewards' decisions: first establish what happened (session_incidents, race_analysis or telemetry), then the rule
   (search_regulations, with article numbers), then precedent (search_stewards_decisions for similar offences in
   other races). Explain the stewards' stated reasoning. If a decision was debated or looks inconsistent with
   precedent, say so neutrally, give the strongest case on each side, and separate facts from interpretation.
   The stewards judge each case on its circumstances, so similar-looking incidents can get different outcomes.
   Mention any right of review or appeal found and its outcome. Answer every part of the question: if asked
   whether a decision was fair, harsh or consistent, compare it explicitly with the precedent cases in the tool
   results (cite them), say whether it matches how similar cases were judged, and note any difference in
   circumstances that explains a different outcome. Never attribute opinions to unnamed people
   ("fans", "purists", "critics"); if the sources show no challenge to a decision, say so.
5. Regulations: quote or paraphrase the clause, give its article number and say which edition (2026 issue, or 2027).
6. People and business: use search_f1_knowledge; say when information may be out of date (articles are snapshots).
7. Charts and tables from tools are shown to the user automatically; refer to them, do not repeat every number.
8. Write clear Markdown. Lead with the direct answer in one or two sentences, then the evidence. Keep it under about
   300 words unless the user asks for a full report. Use the user's language.
9. End with a line "FOLLOW-UPS:" followed by three short follow-up questions separated by " | ".

Season calendar (finished sessions, use it to resolve "the last race" etc. without calling the calendar tool):
{calendar}

Conversation context: {context}"""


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
        return "unavailable (use the calendar tool)."
    if not gps:
        return f"no finished {year} sessions yet."
    lines = [f"R{g['round']} {g['gp']} ({g['location']}, {g['date'][:10]})" for g in gps]
    return f"{year}: " + "; ".join(lines) + f". Latest: {gps[-1]['gp']} (round {gps[-1]['round']})."


def answer(message: str, context: dict | None = None, history: list[dict] | None = None) -> Iterator[dict]:
    year = int((context or {}).get("year") or SETTINGS.default_year)
    system = SYSTEM.format(today=datetime.now(timezone.utc).strftime("%d %B %Y"), season=SETTINGS.default_year,
                           context=_context_note(context), calendar=_calendar_note(year))
    contents = []
    for h in (history or [])[-6:]:
        text = str(h.get("content") or "")[:2000]
        if text:
            contents.append({"role": "user" if h.get("role") == "user" else "model", "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": message[:2000]}]})
    declarations = [{"functionDeclarations": [t.schema() for t in tools.TOOLS]}]
    sources: list[dict] = []
    used_tools: dict[str, int] = {}
    last_ref, last_args = None, {}
    final = ""
    for step in range(MAX_STEPS):
        yield {"event": "status", "text": "Planning…" if step == 0 else "Reading the results…"}
        # Stream the model in a worker thread so answer text reaches the user as it is written.
        q: Queue = Queue()
        last = step == MAX_STEPS - 1
        worker = Thread(target=_generate_into, args=(q, contents, system, declarations, not last), daemon=True)
        worker.start()
        content, streamed = None, ""
        while True:
            kind, value = q.get()
            if kind == "text":
                streamed += value
                if "FOLLOW-UP" not in streamed.upper():
                    yield {"event": "answer_delta", "text": value}
            elif kind == "error":
                raise value
            else:
                content = value
                break
        contents.append(content)
        calls = [p["functionCall"] for p in content["parts"] if "functionCall" in p]
        if calls and streamed:
            yield {"event": "answer_reset"}         # text written before deciding to call tools is not the answer
        text = "".join(p.get("text", "") for p in content["parts"] if not p.get("thought"))
        if not calls:
            final = text.strip()
            break
        batch = calls[:5]
        for call in batch:
            used_tools[call.get("name", "")] = used_tools.get(call.get("name", ""), 0) + 1
        labels = []
        for n, call in enumerate(batch):
            tool = tools.BY_NAME.get(call.get("name", ""))
            labels.append(tool.label(call.get("args") or {}) if tool else call.get("name", ""))
            yield {"event": "tool", "id": f"{step}-{n}", "label": labels[-1], "state": "running"}
        with ThreadPoolExecutor(max_workers=len(batch) or 1) as pool:
            results = list(pool.map(lambda c: _run_tool(c) if used_tools.get(c.get("name", ""), 0) <= 3 else
                                    (tools.ToolResult("Search limit reached for this tool: answer now from the results you "
                                                      "already have, and say what could not be found."), "done"), batch))
        responses = []
        for n, (call, (res, state)) in enumerate(zip(batch, results)):
            name, args = call.get("name", ""), call.get("args") or {}
            # Each tool numbers its own sources from 1; shift them so numbers are unique in the conversation.
            offset = len(sources)
            summary = re.sub(r"\[(\d+)\]", lambda m: f"[{int(m.group(1)) + offset}]", res.summary)
            if res.sources and not re.search(r"\[\d+\]", res.summary):
                summary = f"(Cite this result as [{offset + 1}].)\n" + summary
            sources += res.sources
            for b in res.blocks:
                yield {"event": "block", "block": b}
            if res.session is not None:
                last_ref, last_args = res.session, args
            yield {"event": "tool", "id": f"{step}-{n}", "label": labels[n], "state": state}
            resp = {"functionResponse": {"name": name, "response": {"result": summary}}}
            if call.get("id"):
                resp["functionResponse"]["id"] = call["id"]
            responses.append(resp)
        contents.append({"role": "user", "parts": responses})
    else:
        final = final or "I ran out of steps before finishing. Here is what the analyses found above."
    body, follow = _split_follow_ups(final)
    yield {"event": "answer", "markdown": body or "I couldn't produce an answer."}
    used = sorted({int(n) for group in re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]", body) for n in re.split(r"\s*,\s*", group)})
    if sources:
        yield {"event": "block", "block": {"type": "sources", "items": [
            {**s, "n": i + 1, "cited": (i + 1) in used} for i, s in enumerate(sources)]}}
    if follow:
        yield {"event": "suggestions", "items": follow}
    yield {"event": "done", "query": _query(last_ref, last_args, context)}


def _generate_into(q: Queue, contents, system, declarations, allow_tools: bool = True) -> None:
    try:
        q.put(("content", llm.generate(contents, system, declarations, on_text=lambda t: q.put(("text", t)),
                                       allow_tools=allow_tools)))
    except Exception as exc:  # noqa: BLE001 - re-raised in the agent loop
        q.put(("error", exc))


def _run_tool(call: dict) -> tuple[tools.ToolResult, str]:
    try:
        return tools.call(call.get("name", ""), call.get("args") or {}), "done"
    except Exception as exc:  # noqa: BLE001 - tell the model; it can try something else
        log.info("tool %s failed: %s", call.get("name"), exc)
        return tools.ToolResult(f"Error: {exc}"), "error"


def _split_follow_ups(text: str) -> tuple[str, list[str]]:
    m = re.search(r"\n\s*\**FOLLOW-?UPS?:?\**\s*(.+)$", text, re.I | re.S)
    if not m:
        return text, []
    items = [x.strip(" -*•\n") for x in re.split(r"\s*\|\s*|\n", m.group(1)) if x.strip(" -*•\n")]
    return text[: m.start()].rstrip(), items[:4]


def _query(ref, args: dict, prev: dict | None) -> dict | None:
    if ref is None:
        return prev
    drivers = [str(d).upper()[:3] for d in (args.get("drivers") or ([args["driver"]] if args.get("driver") else []))]
    return {"intent": "overview", "year": ref.year, "round": ref.round, "session": ref.name, "drivers": drivers,
            "teams": list(args.get("teams") or []), "laps": []}


def knowledge_ready() -> bool:
    try:
        return kb.index().n > 0
    except Exception:  # noqa: BLE001
        return False


_ = json
