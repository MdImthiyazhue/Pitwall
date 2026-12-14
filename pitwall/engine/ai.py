"""Optional: a language model (Gemini) for questions the built-in engine cannot parse.

The model never answers from its own memory. It may only call `run_analysis`, which runs the same
analyses as the built-in engine; the charts and tables shown come from that call, and the model
writes a short summary grounded in the tool's text output. Without GEMINI_API_KEY this module is
unused and the app works entirely on its own.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator

import requests

from .. import blocks as B
from ..config import SETTINGS
from ..data import catalog
from . import answer as engine
from .nlu import INTENTS, Query

log = logging.getLogger(__name__)
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
INTENT_NAMES = [name for name, _, _ in INTENTS if name not in ("help",)]

SYSTEM = """You are Pitwall, a Formula 1 post-race analyst. You answer ONLY from data returned by the
run_analysis tool, which runs analyses on official F1 timing data (results, lap times, tyres, pit stops,
telemetry, race control, weather, championship). Rules:
- Always call run_analysis before answering a question about a session, driver, team or season.
- Never state a number, result or fact that is not in a tool result. If the tool cannot answer, say so.
- Driver codes are three letters (VER, NOR, LEC...). Seasons with data: 2023 onwards.
- Keep the final answer under 120 words; the charts and tables from the tool are shown to the user
  automatically, so summarise the key insight rather than repeating every number.
- If the question is not about F1 sessions, say what you can help with instead."""

TOOL = {"functionDeclarations": [{
    "name": "run_analysis",
    "description": "Run one analysis on official F1 timing data and return its written findings.",
    "parameters": {"type": "OBJECT", "properties": {
        "intent": {"type": "STRING", "enum": INTENT_NAMES,
                   "description": "overview=results; positions; gaps; pace; strategy=stints; fastest=fastest laps/speed traps; "
                                  "race_control=penalties/flags; weather; overtakes; quali; practice=long runs; telemetry=lap traces "
                                  "for 1-2 drivers; degradation=tyre wear; strategy_cost=why a driver lost time; pit_losses; "
                                  "confounders=fuel/traffic; scorecard; standings; teammates; driver_season; tyre_season; report"},
        "year": {"type": "INTEGER"},
        "grand_prix": {"type": "STRING", "description": "Grand Prix, circuit or country name, or 'latest'"},
        "session": {"type": "STRING", "enum": ["Race", "Qualifying", "Sprint", "Sprint Qualifying", "Practice 1", "Practice 2", "Practice 3"]},
        "drivers": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Three-letter driver codes"},
        "laps": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        "constructors": {"type": "BOOLEAN", "description": "For standings: teams instead of drivers"},
    }, "required": ["intent"]},
}]}


def available() -> bool:
    return SETTINGS.ai_enabled


def _call(contents: list[dict]) -> dict:
    r = requests.post(URL.format(model=SETTINGS.gemini_model), headers={"x-goog-api-key": SETTINGS.gemini_api_key},
                      json={"systemInstruction": {"parts": [{"text": SYSTEM}]}, "contents": contents, "tools": [TOOL],
                            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600}}, timeout=45)
    if r.status_code == 429:
        raise RuntimeError("The AI service is busy (rate limit). Try again in a minute.")
    r.raise_for_status()
    cand = (r.json().get("candidates") or [{}])[0]
    return cand.get("content") or {"role": "model", "parts": []}


def _summarise(blocks: list[dict]) -> str:
    out = []
    for b in blocks:
        if b["type"] in ("text", "notice"):
            out.append(b["markdown"])
        elif b["type"] == "kpis":
            out.append("; ".join(f"{k['label']}: {k['value']}" for k in b["items"]))
        elif b["type"] == "table":
            out.append(f"Table '{b.get('title')}': columns {b['columns']}; first rows {b['rows'][:8]}")
    return "\n".join(out)[:6000]


def _query(args: dict, context: Query | None) -> Query:
    year = int(args.get("year") or (context.year if context and context.year else SETTINGS.default_year))
    gp = str(args.get("grand_prix") or "")
    q = Query(text=gp, intent=str(args.get("intent") or "overview"), year=year,
              session=args.get("session"), drivers=[str(d).upper()[:3] for d in args.get("drivers") or []],
              laps=[int(x) for x in args.get("laps") or []])
    if gp.lower() in ("latest", "last", "most recent"):
        q.latest = True
    elif gp:
        q.round = catalog.match_gp(gp, year)
    elif context and context.round:
        q.round, q.session = context.round, q.session or context.session
    if args.get("constructors"):
        q.teams = ["*"]
    return q


def answer(text: str, context: Query | None, history: list[dict] | None = None) -> Iterator[dict]:
    contents = [{"role": "user" if h.get("role") == "user" else "model", "parts": [{"text": str(h.get("content", ""))[:1500]}]}
                for h in (history or [])[-6:]]
    contents.append({"role": "user", "parts": [{"text": text[:1000]}]})
    last_q: Query | None = None
    for _ in range(3):
        content = _call(contents)
        contents.append(content)
        calls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
        if not calls:
            final = " ".join(p.get("text", "") for p in content.get("parts", [])).strip()
            if final:
                yield {"event": "block", "block": B.text(final)}
            break
        responses = []
        for call in calls[:2]:
            q = _query(call.get("args") or {}, context)
            yield {"event": "status", "text": f"Running {engine.TITLES.get(q.intent, q.intent).lower()}…"}
            try:
                ref = engine.resolve_session(q) if q.intent not in engine.SEASON_INTENTS else None
                if ref:
                    q.round, q.session, q.year = ref.round, ref.name, ref.year
                    yield {"event": "context", "label": ref.label, "title": engine.TITLES.get(q.intent, "Answer"),
                           "intent": q.intent, "session": ref.to_dict(), "drivers": q.drivers, "year": q.year}
                blocks = engine._run(q, ref, q.text + (" constructors" if q.teams == ["*"] else ""))
            except Exception as exc:  # noqa: BLE001 - report the failure to the model, it will explain
                blocks = [B.notice(str(exc), "warning")]
            for b in blocks:
                if b["type"] != "text":                 # the model writes the prose; keep charts, tables, notices
                    yield {"event": "block", "block": b}
            responses.append({"functionResponse": {"name": "run_analysis", "response": {"findings": _summarise(blocks)}}})
            last_q = q
        contents.append({"role": "user", "parts": responses})
    if last_q is not None:
        ref = None
        try:
            ref = engine.resolve_session(last_q) if last_q.intent not in engine.SEASON_INTENTS else None
        except Exception:  # noqa: BLE001
            pass
        yield {"event": "suggestions", "items": engine.suggest(last_q, ref)}
        yield {"event": "done", "query": last_q.to_dict()}
    else:
        yield {"event": "done", "query": context.to_dict() if context else None}
