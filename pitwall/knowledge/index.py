"""Local full-text search over the knowledge base (BM25, no external service).

Chunks come from the FIA regulations, the stewards' decisions and Wikipedia. Queries are expanded with
F1 synonyms ("track limits" -> "leaving the track"), article references ("B1.8.6") get an exact-match
boost, and results can be filtered by kind (regulation, stewards, wiki), category, season, driver or event.
"""
from __future__ import annotations

import json
import math
import re
import threading
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from ..config import SETTINGS

STOP = set("""a an and are as at be been but by can could did do does for from had has have he her his how i if in into is it
its me my no not of on or our she should so than that the their them then there these they this those to was we were what
when where which who whom why will with would you your about after again against all also any because before being below
between both during each few further here just more most other over own same some such too under until up very""".split())

SYNONYMS = {
    "track limits": ["leaving the track", "left the track", "track limits"], "crash": ["collision", "contact"],
    "crashed": ["collision", "contact"], "hit": ["collision", "contact"], "punished": ["penalty"], "punishment": ["penalty"],
    "penalised": ["penalty"], "penalized": ["penalty"], "banned": ["suspension", "disqualification"],
    "budget cap": ["cost cap", "financial regulations"], "cost cap": ["cost cap", "financial regulations"],
    "blocking": ["impeding", "unnecessarily impeding"], "blocked": ["impeding"], "unsafe release": ["unsafe release", "released in an unsafe"],
    "sc": ["safety car"], "vsc": ["virtual safety car"], "red flag": ["race suspension", "suspended"], "drs": ["drag reduction", "overtake mode"],
    "overtake mode": ["overtake mode", "manual override"], "grid penalty": ["grid position", "grid drop"],
    "engine": ["power unit"], "engines": ["power unit elements"], "power units": ["power unit elements", "pu elements", "component limitations"],
    "pu": ["power unit"], "tyres": ["tyre", "tires"], "tires": ["tyre"], "appeal": ["appeal", "right of review"],
    "review": ["right of review", "petition"], "salary": ["remuneration", "salary"], "owner": ["owned", "ownership", "acquired"],
    "boss": ["team principal"], "principal": ["team principal"],
    "replace": ["substituted", "succeeded", "successor", "becoming", "take over"], "replacing": ["substituted", "succeeded", "successor", "becoming", "take over"],
    "replaced": ["substituted", "succeeded", "successor"], "replacement": ["substituted", "successor", "succeeded", "becoming"],
    "successor": ["succeeded", "replacement", "becoming"], "engineer": ["race engineer"],
    "signed": ["signed", "contract", "joined"], "joining": ["join", "joined", "signed"], "leaving": ["leave", "left", "depart"], "rules": ["regulations"], "illegal": ["breach", "infringement"],
    "parc ferme": ["parc fermé", "parc ferme"], "jump start": ["false start"], "speeding": ["pit lane speeding", "speed limit"],
    "points on licence": ["penalty points"], "race ban": ["suspension", "penalty points"], "dsq": ["disqualification", "disqualified"],
}


def _stem(w: str) -> str:
    for suf in ("ations", "ation", "ings", "ing", "edly", "ed", "ies", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> list[str]:
    t = text.lower()
    refs = re.findall(r"\b[a-f]\d{1,2}(?:\.\d{1,2}){1,3}\b", t)            # keep article refs as single tokens
    words = re.findall(r"[a-zà-ÿ0-9]+", t)
    return [_stem(w) for w in words if w not in STOP and len(w) > 1] + refs


def expand(query: str) -> str:
    q = query.lower()
    extra = [" ".join(v) for k, v in SYNONYMS.items() if re.search(rf"\b{re.escape(k)}\b", q)]
    return query + " " + " ".join(extra)


class Index:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.lengths = []
        for i, c in enumerate(chunks):
            toks = tokens(c.get("text", "")) + 2 * tokens(f"{c.get('title', '')} {c.get('heading', '')} {c.get('article', '')}")
            tf = Counter(toks)
            for term, n in tf.items():
                self.postings[term].append((i, n))
            self.lengths.append(len(toks))
        self.n = len(chunks)
        self.avg = (sum(self.lengths) / self.n) if self.n else 1.0
        self.idf = {t: math.log(1 + (self.n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}

    def search(self, query: str, k: int = 8, kinds: list[str] | None = None, categories: list[str] | None = None,
               year: int | None = None, driver: str | None = None, event: str | None = None) -> list[tuple[float, dict]]:
        q_toks = tokens(expand(query))
        if not q_toks:
            return []
        scores: dict[int, float] = defaultdict(float)
        k1, b = 1.4, 0.75
        for term in set(q_toks):
            for i, tf in self.postings.get(term, ()):
                dl = self.lengths[i]
                scores[i] += self.idf[term] * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / self.avg))
        refs = set(re.findall(r"\b[A-Fa-f]\d{1,2}(?:\.\d{1,2}){1,3}\b", query))
        future_ok = bool(re.search(r"\b2027\b|\bnext year\b|\bupcoming\b|\bfuture\b", query.lower()))
        out = []
        for i, s in scores.items():
            c = self.chunks[i]
            if kinds and c["kind"] not in kinds:
                continue
            if categories and c.get("category") not in categories:
                continue
            if year and c.get("year") not in (year, None) and c["kind"] != "regulation":
                continue
            meta = c.get("meta") or {}
            if driver and driver.lower() not in (f"{meta.get('driver') or ''} {c.get('title', '')}").lower():
                continue
            if event and event.lower().split(" grand prix")[0] not in (f"{meta.get('event') or ''} {c.get('title', '')}").lower():
                continue
            if refs and any(str(c.get("ref", "")).upper().startswith(r.upper()) for r in refs):
                s *= 3
            if c["kind"] == "regulation" and (c.get("year") or 0) > SETTINGS.default_year and not future_ok:
                s *= 0.6                                # next season's rules only when the question is about them
            out.append((s, c))
        out.sort(key=lambda x: -x[0])
        return out[:k]


def kb_dir() -> Path:
    return SETTINGS.data_dir / "knowledge"


_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load() -> tuple[Index, list[dict]]:
    path = kb_dir() / "chunks.jsonl"
    chunks = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    dpath = kb_dir() / "decisions.jsonl"
    decisions = [json.loads(line) for line in dpath.read_text(encoding="utf-8").splitlines()] if dpath.exists() else []
    return Index(chunks), decisions


def index() -> Index:
    with _lock:
        return _load()[0]


def decisions() -> list[dict]:
    with _lock:
        return _load()[1]


def reload() -> None:
    _load.cache_clear()


def stats() -> dict:
    idx = index()
    kinds = Counter(c["kind"] for c in idx.chunks)
    return {"chunks": idx.n, "by_kind": dict(kinds), "decisions": len(decisions())}
