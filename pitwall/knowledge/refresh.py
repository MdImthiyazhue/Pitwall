"""Keep the knowledge base current after each race weekend, without anyone running a command.

Stewards' decisions keep arriving after the flag (post-race investigations, reviews) and Wikipedia is edited as
news breaks, so after every Grand Prix the server refreshes them in the background three times: 3 hours after
the race, the next day, and when the race has settled (freshness.SETTLE). Each run re-reads the FIA listing pages
of the recent events, downloads new decision documents (politely: the FIA asks for 10 s between requests),
re-downloads the current Wikipedia articles (people, teams, business, the current season and its recent race
reports), rebuilds the search index and reloads it in the running server.

Run once by hand:  python -m pitwall.knowledge.refresh [--force]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time

import pandas as pd

from ..config import SETTINGS
from ..data import catalog, freshness

log = logging.getLogger(__name__)
CHECKPOINTS = (pd.Timedelta(hours=3), pd.Timedelta(hours=24), freshness.SETTLE)
RECENT = pd.Timedelta(days=6)          # events whose pages are re-read
CHECK_EVERY_S = 15 * 60
LOCK_STALE_S = 45 * 60           # a crawl touches the lock with every document (see touch_lock)


def _state_path():
    return SETTINGS.data_dir / "knowledge" / "refresh_state.json"


def _state() -> dict:
    p = _state_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC").tz_localize(None)


def due(now: pd.Timestamp | None = None, state: dict | None = None) -> pd.Timestamp | None:
    """The latest refresh checkpoint that has passed and has not been run yet, if any."""
    now = now if now is not None else _now()
    state = state if state is not None else _state()
    last = pd.Timestamp(state["last_run"]) if state.get("last_run") else pd.Timestamp(0)
    s = catalog.completed(SETTINGS.default_year)
    races = s[s["session_name"] == "Race"] if len(s) else s
    if races.empty:
        return None
    end = races["date_end"].max()
    passed = [end + c for c in CHECKPOINTS if end + c <= now]
    if passed and passed[-1] > last and now - end <= freshness.SETTLE + pd.Timedelta(days=2):
        return passed[-1]
    return None


def _recent_events(now: pd.Timestamp) -> set[str]:
    out = set()
    for g in catalog.grands_prix(SETTINGS.default_year):
        if now - pd.Timestamp(g["date"]).tz_localize(None) <= RECENT:
            out.add(catalog.fold(g["gp"]).replace(" grand prix", ""))
    return out


def _lock_path():
    return SETTINGS.data_dir / "knowledge" / "refresh.lock"


def touch_lock() -> None:
    """Called during long downloads: the lock is in use, not left behind by a crashed run."""
    if _lock_path().exists():
        _lock_path().touch()


class Lock:
    """One refresh at a time, across processes too (a manual crawl may be running)."""

    def __init__(self):
        self.path = _lock_path()
        self.held = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and time.time() - self.path.stat().st_mtime > LOCK_STALE_S:
            self.path.unlink(missing_ok=True)            # left behind by a crashed run
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            self.held = True
        except FileExistsError:
            self.held = False
        return self

    def __exit__(self, *exc):
        if self.held:
            self.path.unlink(missing_ok=True)


def run(now: pd.Timestamp | None = None) -> dict:
    """One refresh: new stewards' documents for recent events, current Wikipedia articles, rebuilt index."""
    from . import ingest, stewards_crawl
    now = now if now is not None else _now()
    year = SETTINGS.default_year
    recent = _recent_events(now)
    with Lock() as lock:
        if not lock.held:
            log.info("knowledge refresh skipped: another refresh or crawl is running")
            return {"skipped": True}
        t0 = time.time()
        new_docs = 0
        if year in stewards_crawl.SEASON_PATH and recent:
            new_docs = stewards_crawl.crawl(
                [year], only=lambda y, name: catalog.fold(name).replace(" grand prix", "") in recent)

        def again(title: str, category: str) -> bool:
            if category == "season list":
                return title == str(year)
            if category == "races":                     # only this season's recent race reports change
                t = catalog.fold(title)
                return t.startswith(str(year)) and any(r in t for r in recent)
            return True                                 # people, teams, business, seasons, controversies

        ingest.rebuild(refresh_wiki=again)
        result = {"last_run": now.isoformat(), "new_stewards_documents": new_docs, "events": sorted(recent),
                  "seconds": round(time.time() - t0)}
        _state_path().write_text(json.dumps(result, indent=1), encoding="utf-8")
        log.info("knowledge refresh done: %s", result)
        return result


def start_background() -> None:
    """Check every 15 minutes whether a post-race refresh is due; run it in this background thread."""
    if not SETTINGS.auto_refresh:
        return

    def loop():
        time.sleep(120)                                 # let the server start and warm up first
        while True:
            try:
                if due() is not None:
                    run()
            except Exception as exc:  # noqa: BLE001 - offline or a source is down: try again next check
                log.warning("knowledge refresh failed: %s", exc)
            time.sleep(CHECK_EVERY_S)

    threading.Thread(target=loop, daemon=True, name="knowledge-refresh").start()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Refresh stewards' decisions and Wikipedia after a race weekend.")
    p.add_argument("--force", action="store_true", help="run even if no refresh is due")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    when = due()
    if when is None and not a.force:
        print("No refresh due (the next one follows the next race).")
        return 0
    print(json.dumps(run(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
