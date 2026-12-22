"""HTTP API and web app host.

    uvicorn pitwall.api:app --port 8000

Built-in answers (the app's own engine) are unlimited. Answers that use the optional external model
are limited per visitor and per day unless the request carries a valid X-Access-Key.
"""
from __future__ import annotations

import functools
import hmac
import json
import logging
import re
import threading
import time
from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, report
from . import blocks as B
from .agent import agent, llm
from .analysis import quali, race, season, telemetry, tyres
from .config import SETTINGS
from .data import catalog, freshness
from .data.session import load
from .data.store import DataUnavailable
from .engine import answer as engine
from .knowledge import index as kb
from .knowledge import refresh

log = logging.getLogger("pitwall")


def warm_up() -> None:
    """Prepare the latest race in the background so the first visitor gets an instant answer."""
    def run():
        try:
            ref = catalog.latest_race(SETTINGS.default_year)
            ses = load(ref.key)
            _ = ses.laps, ses.results, ses.stints
            tyres.scorecard(ref)                          # builds the race's tyre model on the way
            engine.nlu.roster(SETTINGS.default_year)
            log.info("warm-up done: %s", ref.label)
        except Exception as exc:  # noqa: BLE001 - offline or no data: the app still starts
            log.warning("warm-up skipped: %s", exc)
    threading.Thread(target=run, daemon=True).start()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    warm_up()
    refresh.start_background()
    yield


app = FastAPI(title="Pitwall", version=__version__, docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2048)
app.add_middleware(CORSMiddleware, allow_origins=SETTINGS.cors_origins, allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type", "X-Access-Key"])


# --------------------------------------------------------------------------- limits
class Limiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._hits: dict[str, deque] = defaultdict(deque)
        self._swept = time.monotonic()

    def _sweep(self, now: float) -> None:
        """Forget visitors not seen for a day, so the table does not grow for as long as the server runs."""
        if now - self._swept > 3600:
            self._swept = now
            for k in [k for k, q in self._hits.items() if not q or now - q[-1] > 86400]:
                del self._hits[k]

    def allow(self, key: str, limit: int, window_s: float) -> bool:
        now = time.monotonic()
        with self._lock:
            self._sweep(now)
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def remaining(self, key: str, limit: int, window_s: float) -> int:
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key, ())
            return max(0, limit - sum(1 for t in q if now - t <= window_s))


LIMITS = Limiter()


def client_ip(request: Request) -> str:
    # Behind a proxy uvicorn (--proxy-headers, see the Dockerfile) already puts the visitor's address here. Reading
    # X-Forwarded-For directly would let anyone dodge the limits by sending a made-up one.
    return request.client.host if request.client else "unknown"


def has_access(request: Request) -> bool:
    key = request.headers.get("x-access-key", "")
    return bool(key) and any(hmac.compare_digest(key.encode(), k.encode()) for k in SETTINGS.access_keys)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path != "/api/health":
        if not has_access(request) and not LIMITS.allow("req:" + client_ip(request), SETTINGS.requests_per_ip_per_minute, 60):
            return JSONResponse({"detail": "Too many requests; slow down a little."}, status_code=429)
    return await call_next(request)


# --------------------------------------------------------------------------- meta
@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


@app.get("/api/meta")
def meta(request: Request):
    ip = client_ip(request)
    return {"version": __version__, "default_year": SETTINGS.default_year, "years": SETTINGS.seasons,
            "knowledge": _kb_stats(),
            "ai": {"enabled": llm.available(), "model": SETTINGS.gemini_model if llm.available() else None, "unlimited": has_access(request),
                   "remaining": None if has_access(request) else LIMITS.remaining("ai:" + ip, SETTINGS.ai_per_ip_per_hour, 3600)},
            "examples": engine.EXAMPLES}


def _kb_stats() -> dict:
    try:
        return kb.stats()
    except Exception:  # noqa: BLE001
        return {"chunks": 0, "by_kind": {}, "decisions": 0}


@app.get("/api/auth")
def auth(request: Request):
    return {"valid": has_access(request)}


# --------------------------------------------------------------------------- news
@app.get("/api/news")
def news_feed(days: int = 7):
    from . import news
    return news.feed(max(1, min(days, 30)))


@app.get("/api/latest")
def latest():
    """The latest race's podium for the home page."""
    try:
        ref = catalog.latest_race(SETTINGS.default_year)
        ses = load(ref.key)
        r = ses.results.head(3)
        return {"session": ref.to_dict(), "podium": [{"position": int(x.position), "code": x.code, "name": x.name, "team": x.team,
                                                      "colour": x.colour} for x in r.itertuples()]}
    except Exception as exc:  # noqa: BLE001 - the page works without this card
        log.warning("latest race unavailable: %s", exc)
        return {"session": None, "podium": []}


# --------------------------------------------------------------------------- catalogue
def _safe(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except LookupError as exc:                          # KeyError is a LookupError too, but its text means nothing to a reader
        raise HTTPException(404, str(exc) if type(exc) is LookupError else "Not found") from exc
    except DataUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/api/seasons/{year}")
def season_gps(year: int):
    return {"year": year, "grands_prix": _safe(catalog.grands_prix, year)}


@app.get("/api/sessions/{key}")
def session_info(key: int):
    ses = _safe(load, key)
    d = ses.drivers
    order = ses.finishing_order()
    rank = {c: i for i, c in enumerate(order)}
    drivers = [{"code": r.code, "name": r.name, "team": r.team, "colour": r.colour, "number": int(r.driver_number),
                "headshot": r.headshot if isinstance(r.headshot, str) else None}
               for r in d.itertuples()]
    drivers.sort(key=lambda x: rank.get(x["code"], 99))
    return {"session": ses.ref.to_dict(), "drivers": drivers}


@app.get("/api/sessions/{key}/laps/{code}")
def driver_laps(key: int, code: str):
    ses = _safe(load, key)
    L = ses.laps
    L = L[(L["code"] == code.upper())].dropna(subset=["lap_time_s"])
    best = L["lap_time_s"].min() if len(L) else None
    return {"laps": [{"lap": int(r.lap), "time": B.fmt_lap(r.lap_time_s), "seconds": float(r.lap_time_s), "compound": r.compound,
                      "best": bool(r.lap_time_s == best), "pit": bool(r.pit_in or r.pit_out)} for r in L.itertuples()]}


# --------------------------------------------------------------------------- dashboard views
SESSION_VIEWS = {
    "overview": lambda ses, d, l: quali.results(ses) if ses.ref.is_quali else quali.practice(ses) if ses.ref.type == "Practice" else race.overview(ses),
    "positions": lambda ses, d, l: race.positions(ses, d),
    "gaps": lambda ses, d, l: race.gaps(ses, d),
    "pace": lambda ses, d, l: race.pace(ses, d),
    "strategy": lambda ses, d, l: race.strategy(ses, d),
    "fastest": lambda ses, d, l: race.fastest(ses, d),
    "race_control": lambda ses, d, l: race.race_control(ses),
    "overtakes": lambda ses, d, l: race.overtakes(ses),
    "telemetry": lambda ses, d, l: telemetry.compare(ses, d or ses.finishing_order()[:2], l),
    "degradation": lambda ses, d, l: tyres.degradation(ses.ref, d),
    "strategy_cost": lambda ses, d, l: tyres.strategy_cost(ses.ref, d),
    "pit_losses": lambda ses, d, l: tyres.pit_losses(ses.ref),
    "confounders": lambda ses, d, l: tyres.confounders(ses.ref),
    "scorecard": lambda ses, d, l: tyres.scorecard(ses.ref),
}


def _csv(v: str | None) -> tuple:
    return tuple(x.strip().upper() for x in (v or "").split(",") if x.strip())


@functools.lru_cache(maxsize=96)                        # each entry holds a view's charts: up to ~1 MB
def _view(key: int, view: str, drivers: tuple, laps: tuple, _version: float = 0.0) -> str:
    ses = load(key)
    blocks = SESSION_VIEWS[view](ses, list(drivers) or None, [int(x) for x in laps] or None)
    return json.dumps({"blocks": blocks})


@app.get("/api/sessions/{key}/views/{view}")
def session_view(key: int, view: str, drivers: str | None = None, laps: str | None = None):
    if view not in SESSION_VIEWS:
        raise HTTPException(404, f"Unknown view '{view}'")
    lap_t = tuple(x for x in _csv(laps) if x.isdigit())
    try:
        # versioned by when the session's data was loaded: a race still settling is re-read every few minutes
        return Response(_view(key, view, _csv(drivers), lap_t, load(key).loaded_at), media_type="application/json")
    except Exception as exc:  # noqa: BLE001 - a view that fails must not take the page down
        return _failed_view(view, exc)


def _failed_view(view: str, exc: Exception) -> dict:
    if type(exc) is LookupError or isinstance(exc, DataUnavailable):
        return {"blocks": [B.notice(str(exc), "warning")]}
    log.error("view %s failed", view, exc_info=exc)
    return {"blocks": [B.notice("This view could not be built from the published data.", "error")]}


SEASON_VIEWS = {
    "drivers": lambda y, d: season.standings(y, False, d),
    "constructors": lambda y, d: season.standings(y, True),
    "teammates": lambda y, d: season.teammates(y, d),
    "driver": lambda y, d: season.driver_season(y, d or []),
    "tyres": lambda y, d: season.tyre_season(y),
}


@functools.lru_cache(maxsize=64)
def _season_view(year: int, view: str, drivers: tuple, _version: tuple = ()) -> str:
    return json.dumps({"blocks": SEASON_VIEWS[view](year, list(drivers) or None)})


@app.get("/api/season/{year}/views/{view}")
def season_view(year: int, view: str, drivers: str | None = None):
    if view not in SEASON_VIEWS:
        raise HTTPException(404, f"Unknown view '{view}'")
    try:
        return Response(_season_view(year, view, _csv(drivers), freshness.season_stamp(year)), media_type="application/json")
    except Exception as exc:  # noqa: BLE001
        return _failed_view(view, exc)


# --------------------------------------------------------------------------- chat
class ChatIn(BaseModel):
    message: str = Field(..., max_length=800)
    context: dict | None = None
    history: list[dict] = Field(default_factory=list)
    mode: str = "auto"          # auto: the AI agent when configured and within limits, else the built-in engine | engine


def _sse(events: Iterator[dict]) -> Iterator[str]:
    try:
        for ev in events:
            yield "data: " + json.dumps(ev, default=str) + "\n\n"
    except Exception:  # noqa: BLE001
        log.exception("chat stream failed")
        sorry = B.notice("Something went wrong while answering. Please ask again.", "error")
        yield "data: " + json.dumps({"event": "block", "block": sorry}) + "\n\n"
        yield "data: " + json.dumps({"event": "done", "query": None}) + "\n\n"


def _ai_allowed(request: Request) -> tuple[bool, str]:
    if not llm.available():
        return False, "The AI assistant is not configured on this server."
    if has_access(request):
        return True, ""
    if not LIMITS.allow("ai:" + client_ip(request), SETTINGS.ai_per_ip_per_hour, 3600):
        return False, "You've reached the hourly limit for AI answers. Built-in answers are still unlimited."
    if not LIMITS.allow("ai:day", SETTINGS.ai_per_day, 86400):
        return False, "Today's AI budget is used up. Built-in answers are still unlimited."
    return True, ""


def _engine_events(body: ChatIn, prefix: dict | None = None) -> Iterator[dict]:
    yield {"event": "source", "source": "engine"}
    if prefix:
        yield {"event": "block", "block": prefix}
    yield from (e for e in engine.answer(body.message, engine.query_from_dict(body.context)) if e.get("event") != "understood")


def _chat_events(body: ChatIn, request: Request) -> Iterator[dict]:
    """The AI agent plans and writes when configured; the built-in engine answers otherwise (and as a fallback)."""
    if body.mode == "engine" or not llm.available():
        yield from _engine_events(body)
        return
    ok, why = _ai_allowed(request)
    if not ok:
        yield from _engine_events(body, B.notice(why + " This answer comes from the built-in engine.", "info"))
        return
    yield {"event": "source", "source": "ai"}
    produced = False
    try:
        for ev in agent.answer(body.message, body.context, body.history):
            produced = produced or ev.get("event") in ("block", "answer")
            yield ev
    except Exception as exc:  # noqa: BLE001 - whatever goes wrong with the assistant, the visitor still gets an answer
        known = isinstance(exc, llm.LLMError)
        log.warning("agent failed: %s", exc, exc_info=None if known else exc)
        if produced:
            yield {"event": "done", "query": body.context}
        else:
            yield {"event": "answer_reset"}                    # clear any half-written text
            why = str(exc) if known else "The AI assistant could not finish this answer."
            yield from _engine_events(body, B.notice(f"{why} This answer comes from the built-in engine.", "warning"))


@app.post("/api/chat")
def chat(body: ChatIn, request: Request):
    return StreamingResponse(_sse(_chat_events(body, request)), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --------------------------------------------------------------------------- reports
class ReportIn(BaseModel):
    title: str = Field("Pitwall report", max_length=200)
    subtitle: str | None = Field(None, max_length=300)
    blocks: list[dict] = Field(default_factory=list, max_length=400)


@app.post("/api/report")
def make_report(body: ReportIn):
    doc = report.build(body.title, body.blocks, body.subtitle)
    name = re.sub(r"[^a-z0-9]+", "-", body.title.lower()).strip("-")[:60] or "report"
    return Response(doc, media_type="text/html; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.html"'})


# --------------------------------------------------------------------------- web app
if SETTINGS.web_dir.exists():
    app.mount("/assets", StaticFiles(directory=SETTINGS.web_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        f = SETTINGS.web_dir / path
        if path and f.is_file() and SETTINGS.web_dir in f.resolve().parents:
            return FileResponse(f)
        # index.html must never be cached: after a deploy it points at new, differently named chunks.
        return FileResponse(SETTINGS.web_dir / "index.html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
