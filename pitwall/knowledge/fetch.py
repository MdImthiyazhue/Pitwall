"""Polite, cached downloads for the knowledge base.

Every response is stored under <data_dir>/knowledge/raw/ so a source is downloaded once. Requests to
the same host are spaced by that host's crawl delay (the FIA's robots.txt asks for 10 s).
Downloaded files are only ever parsed as data (PDF text, HTML, JSON), never executed.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from ..config import SETTINGS

log = logging.getLogger(__name__)
USER_AGENT = "Pitwall/2.0 (Formula 1 post-race analysis app; knowledge-base builder)"
CRAWL_DELAY = {"www.fia.com": 10.0, "fia.com": 10.0, "en.wikipedia.org": 1.0}
_last: dict[str, float] = {}
_lock = threading.Lock()


def raw_dir() -> Path:
    d = SETTINGS.data_dir / "knowledge" / "raw"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_path(url: str, suffix: str = "") -> Path:
    host = urlparse(url).netloc.replace(":", "_")
    h = hashlib.sha1(url.encode()).hexdigest()[:20]
    ext = suffix or Path(urlparse(url).path).suffix[:6] or ".bin"
    return raw_dir() / host / f"{h}{ext}"


def get(url: str, *, suffix: str = "", params: dict | None = None, refresh: bool = False, timeout: int = 60,
        max_age_s: float | None = None, attempts: int = 4) -> bytes:
    """Download (politely) or return the cached copy. max_age_s: re-download a copy older than this, falling back
    to it if the site cannot be reached. attempts: 1 for a lookup a user is waiting on."""
    key = url + ("?" + "&".join(f"{k}={v}" for k, v in sorted(params.items())) if params else "")
    path = cache_path(key, suffix)
    stale_ok = path.exists()
    if path.exists() and not refresh and (max_age_s is None or time.time() - path.stat().st_mtime < max_age_s):
        return path.read_bytes()
    try:
        return _download(url, params, path, timeout, attempts)
    except Exception:
        if stale_ok and max_age_s is not None:
            return path.read_bytes()
        raise


def _download(url: str, params: dict | None, path, timeout: int, attempts: int) -> bytes:
    host = urlparse(url).netloc
    for attempt in range(attempts):
        with _lock:
            wait = CRAWL_DELAY.get(host, 1.0) - (time.monotonic() - _last.get(host, 0.0))
            if wait > 0:
                time.sleep(wait)
            _last[host] = time.monotonic()
        try:
            r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
        except requests.RequestException as exc:
            log.warning("fetch %s failed: %s", url, exc)
            if attempt + 1 < attempts:
                time.sleep(5 * (attempt + 1))
            continue
        if r.status_code in (429, 503):
            if attempt + 1 < attempts:
                time.sleep(30 * (attempt + 1))
            continue
        if r.status_code == 404:
            raise FileNotFoundError(url)
        r.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
        return r.content
    raise RuntimeError(f"Could not download {url}")
