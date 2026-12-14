"""Live Wikipedia lookup for questions the saved knowledge base does not cover.

The knowledge base holds a fixed set of articles (topics, current drivers, seasons, race reports). People such as
race engineers, team staff and newly signed drivers often live in articles outside that set, and recent changes
may be newer than the saved copies. For those questions Pitwall searches Wikipedia while the user waits (one quick
attempt, cached for a day), keeps the passages that actually match the question, and remembers the article so the
next knowledge-base refresh includes it.
"""
from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

from ..config import SETTINGS
from . import wiki
from .index import expand, tokens

log = logging.getLogger(__name__)
F1_WORDS = re.compile(r"formula one|formula 1|\bf1\b|grand prix|racing|motorsport|race engineer|team principal", re.I)
MAX_ARTICLES = 2


def _discovered_path():
    return SETTINGS.data_dir / "knowledge" / "discovered.json"


def discovered() -> dict[str, str]:
    """Articles found by live lookups: title -> first seen. ingest.build_wiki includes them."""
    p = _discovered_path()
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def _remember(titles: list[str]) -> None:
    if not titles:
        return
    d = discovered()
    new = {t: time.strftime("%Y-%m-%d") for t in titles if t not in d}
    if new:
        p = _discovered_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({**d, **new}, indent=1, ensure_ascii=False), encoding="utf-8")


def _chunks(art: dict) -> list[dict]:
    from .ingest import _wiki_chunks
    return [{**c, "live": True} for c in _wiki_chunks(art, "people")]


def lookup(query: str, question: str = "", known_titles: set[str] | None = None) -> list[dict]:
    """Passages from F1-related Wikipedia articles found by a live search (not already in the knowledge base)."""
    known = known_titles or set()
    try:
        hits = wiki.search(query + " Formula One", limit=5)
    except Exception as exc:  # noqa: BLE001 - offline or Wikipedia busy: the saved knowledge still answers
        log.info("live Wikipedia search failed: %s", exc)
        return []
    titles = [h["title"] for h in hits if h["title"] not in known and F1_WORDS.search(h["title"] + " " + h["snippet"])][:MAX_ARTICLES]
    if not titles:
        return []
    with ThreadPoolExecutor(max_workers=len(titles)) as pool:
        arts = list(pool.map(_safe_article, titles))
    chunks = [c for a in arts if a for c in _chunks(a)]
    if not chunks:
        return []
    _remember([a["title"] for a in arts if a])
    return chunks


def _safe_article(title: str) -> dict | None:
    try:
        return wiki.article_fresh(title)
    except Exception as exc:  # noqa: BLE001
        log.info("live Wikipedia article %s failed: %s", title, exc)
        return None


def rank(query: str, local: list[tuple[float, dict]], live: list[dict], k: int) -> list[tuple[float, dict]]:
    """Rank saved and live passages together against the question; a live passage only wins on merit."""
    pool = [c for _, c in local] + live
    if not live:
        return local[:k]
    # Score with word rarity across the whole knowledge base (stable however few passages are compared).
    # Words naming who the question is about (article titles) say who; the rest say what is asked. A passage that
    # holds what is asked ("engineer", "2027") beats one that only names the subject.
    from .index import index as kb_index
    idf = kb_index().idf
    top = max(idf.values(), default=1.0)
    q = set(tokens(expand(query)))
    names = set().union(*(set(tokens(c.get("title", "").split(" – ")[0])) for c in pool))
    asked = q - names
    weight = {t: idf.get(t, top) * (2.5 if t in asked else 1.0) for t in q}
    out = []
    for c in pool:
        words = tokens(c.get("text", "") + " " + c.get("title", "").split(" – ")[0])
        hit = q & set(words)
        out.append((sum(weight[t] for t in hit) / (1 + 0.002 * len(words)), c))
    out.sort(key=lambda x: -x[0])
    return out[:k]
