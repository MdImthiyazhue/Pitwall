"""Structured facts from Wikipedia infoboxes: team principal, owner, base, founders, drivers, birth date...

Prose search cannot tell a current team principal from a former one; the infobox can. Each field keeps the
references the editors attached to it (e.g. the BBC report of a resignation), so the app can say where a
fresh fact comes from. Answers built from these fields are the app's own lookups, cited to the article.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from ..data.catalog import fold
from .index import kb_dir

FIELD_WORDS: dict[str, list[str]] = {
    "principal": ["team principal", "principal", "team boss", "boss", "in charge", "runs the team", "who leads", "head of the team"],
    "owner": ["owner", "owners", "ownership", "owns", "owned", "parent company", "parent"],
    "base": ["base", "based", "headquarters", "headquartered", "factory"],   # not bare "where": "where is he going"
    "founder": ["founder", "founded by", "who founded", "who started", "created by"],
    "founded": ["when was it founded", "established", "founded in", "year founded"],
    "key people": ["ceo", "chairman", "chief executive", "president", "key people"],
    "drivers": ["drivers", "driver line-up", "line-up", "who drives"],
    "engineering head": ["technical director", "chief designer", "engineering head"],
    "birth": ["born", "birthday", "how old", "age"],
    "nationality": ["nationality", "what nationality"],
    "engine": ["engine", "power unit supplier", "engine supplier"],
    "championships": ["titles", "championships", "how many titles"],
}


# --------------------------------------------------------------------------- parsing
def _template_end(w: str, start: int) -> int:
    depth, i = 0, start
    while i < len(w) - 1:
        two = w[i:i + 2]
        if two == "{{":
            depth += 1
            i += 2
            continue
        if two == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return i
            continue
        i += 1
    return len(w)


def _split_fields(body: str) -> list[str]:
    """Split an infobox body on top-level '|', ignoring pipes inside nested templates and links."""
    out, cur, depth_t, depth_l, i = [], [], 0, 0, 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("{{", "}}", "[[", "]]"):
            depth_t += two == "{{"
            depth_t -= two == "}}"
            depth_l += two == "[["
            depth_l -= two == "]]"
            cur.append(two)
            i += 2
            continue
        if body[i] == "|" and depth_t == 0 and depth_l == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(body[i])
        i += 1
    out.append("".join(cur))
    return out


def _refs(value: str) -> list[dict]:
    refs = []
    for m in re.finditer(r"<ref[^>/]*>(.*?)</ref>", value, re.S):
        cite = m.group(1)
        get = lambda k: (re.search(rf"\|\s*{k}\s*=\s*([^|}}]+)", cite) or [None, None])[1]  # noqa: E731
        title, url = get("title"), get("url")
        if title or url:
            refs.append({"title": (title or "").strip(), "url": (url or "").strip(), "date": (get("date") or "").strip(),
                         "publisher": (get("publisher") or get("work") or get("website") or "").strip()})
    return refs


def clean(value: str) -> str:
    v = re.sub(r"<!--.*?-->", "", value, flags=re.S)
    v = re.sub(r"<ref[^>]*/>", "", v)
    v = re.sub(r"<ref[^>]*>.*?</ref>", "", v, flags=re.S)
    v = re.sub(r"<br\s*/?>", "; ", v)
    v = re.sub(r"\{\{\s*(?:flagicon|flag icon|flagdeco|nowrap|nobr)\s*\|[^{}]*?\}\}", lambda m: "" if "flag" in m.group(0).lower() else m.group(0).split("|", 1)[1][:-2], v, flags=re.I)
    v = re.sub(r"\{\{\s*(?:url|URL)\s*\|\s*([^|}]+)[^}]*\}\}", r"\1", v)
    v = re.sub(r"\{\{\s*(?:birth date and age|birth date|start date|start date and age|death date and age)\s*\|([^}]*)\}\}",
               lambda m: "-".join(x.strip() for x in m.group(1).split("|") if x.strip().isdigit()), v, flags=re.I)
    for _ in range(3):
        v = re.sub(r"\{\{[^{}]*\}\}", "", v)
    v = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", v)
    v = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", v)
    v = re.sub(r"'''?|<[^>]+>", "", v)
    v = re.sub(r"\s*;\s*(;\s*)*", "; ", v)
    return re.sub(r"\s+", " ", v).strip(" ;,")


def infobox(wikitext: str) -> dict[str, dict]:
    i = wikitext.find("{{Infobox")
    if i < 0:
        return {}
    body = wikitext[i + 2:_template_end(wikitext, i) - 2]
    fields = {}
    for part in _split_fields(body)[1:]:
        if "=" not in part:
            continue
        key, _, raw = part.partition("=")
        key = re.sub(r"[_\s]+", " ", key).strip().lower()
        value = clean(raw)
        if key and value and len(value) < 600 and not key.startswith(("image", "logo", "caption", "isin", "website", "flag")):
            fields[key] = {"value": value, "refs": _refs(raw)[:3]}
    return fields


# --------------------------------------------------------------------------- lookup
@lru_cache(maxsize=1)
def _facts() -> list[dict]:
    p = kb_dir() / "facts.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def reload() -> None:
    _facts.cache_clear()


TEAM_TITLES = {"ferrari": "Scuderia Ferrari", "mclaren": "McLaren", "mercedes": "Mercedes-AMG Petronas F1 Team",
               "red bull": "Red Bull Racing", "aston martin": "Aston Martin in Formula One", "alpine": "Alpine F1 Team",
               "williams": "Williams Racing", "haas": "Haas F1 Team", "racing bulls": "Racing Bulls", "audi": "Audi in Formula One",
               "sauber": "Sauber Motorsport", "cadillac": "Cadillac Formula 1 Team"}


def entity(question: str) -> dict | None:
    """The article a question is about: a team, the sport's owner, or a person named in it."""
    q = fold(question)
    facts = {f["title"]: f for f in _facts()}
    for alias, title in sorted(TEAM_TITLES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(alias)}\b", q) and title in facts:
            return facts[title]
    if re.search(r"\b(formula one|formula 1|f1|the sport)\b", q) and re.search(r"\b(own|owner|owners|ownership|owns|owned|parent)\b", q):
        return facts.get("Formula One Group")
    best = None
    for f in facts.values():
        name = fold(re.sub(r"\s*\(.*?\)", "", f["title"]))
        parts = name.split()
        if len(parts) >= 2 and (name in q or (len(parts[-1]) > 3 and re.search(rf"\b{re.escape(parts[-1])}\b", q)
                                               and f.get("category") == "people")):
            if best is None or len(name) > len(fold(best["title"])):
                best = f
    return best


def wanted_fields(question: str) -> list[str]:
    q = fold(question)
    return [k for k, words in FIELD_WORDS.items() if any(re.search(rf"\b{re.escape(w)}\b", q) for w in words)]


def lookup(question: str) -> tuple[dict, list[tuple[str, dict]]] | None:
    """(article facts, matching fields) for a question, or None."""
    f = entity(question)
    if not f:
        return None
    want = wanted_fields(question)
    fields = f["fields"]
    hits = [(k, v) for k, v in fields.items() if any(w in k for w in want)] if want else []
    return f, hits
