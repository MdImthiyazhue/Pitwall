"""Wikipedia articles (CC BY-SA 4.0) for people, teams, business, controversies, seasons and race reports."""
from __future__ import annotations

import json
import re
import time

from . import fetch

API = "https://en.wikipedia.org/w/api.php"
SKIP_SECTIONS = {"references", "external links", "see also", "notes", "further reading", "bibliography", "sources",
                 "footnotes", "citations", "gallery", "explanatory notes", "notes and references"}


def _api(refresh: bool = False, max_age_s: float | None = None, attempts: int = 4, **params) -> dict:
    params = {"format": "json", "formatversion": "2", **params}
    raw = fetch.get(API, params=params, suffix=".json", refresh=refresh, max_age_s=max_age_s, attempts=attempts,
                    timeout=60 if attempts > 1 else 8)
    data = json.loads(raw.decode("utf-8"))
    key = API + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    try:                                         # when this response was actually downloaded
        data["_fetched"] = time.strftime("%d %b %Y", time.localtime(fetch.cache_path(key, ".json").stat().st_mtime))
    except OSError:
        data["_fetched"] = time.strftime("%d %b %Y")
    return data


def article(title: str, refresh: bool = False) -> dict | None:
    """Plain text of an article with its canonical title and URL, or None if it does not exist."""
    d = _api(refresh, action="query", prop="extracts|info", explaintext="1", inprop="url", redirects="1", titles=title)
    pages = d.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing") or not pages[0].get("extract"):
        return None
    p = pages[0]
    return {"title": p["title"], "url": p.get("fullurl", f"https://en.wikipedia.org/wiki/{p['title'].replace(' ', '_')}"),
            "text": p["extract"], "fetched": d.get("_fetched")}


def search(query: str, limit: int = 5, max_age_s: float = 86400) -> list[dict]:
    """Live Wikipedia search (cached for a day): [{title, snippet}]."""
    d = _api(max_age_s=max_age_s, attempts=1, action="query", list="search", srsearch=query, srlimit=str(limit))
    return [{"title": h["title"], "snippet": re.sub(r"<[^>]+>", "", h.get("snippet", ""))}
            for h in d.get("query", {}).get("search", [])]


def article_fresh(title: str, max_age_s: float = 86400) -> dict | None:
    """An article for a question someone is waiting on: at most a day old, one quick attempt."""
    d = _api(max_age_s=max_age_s, attempts=1, action="query", prop="extracts|info", explaintext="1", inprop="url",
             redirects="1", titles=title)
    pages = d.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing") or not pages[0].get("extract"):
        return None
    p = pages[0]
    return {"title": p["title"], "url": p.get("fullurl", f"https://en.wikipedia.org/wiki/{p['title'].replace(' ', '_')}"),
            "text": p["extract"], "fetched": d.get("_fetched")}


def search_title(query: str) -> str | None:
    d = _api(action="query", list="search", srsearch=query, srlimit="1")
    hits = d.get("query", {}).get("search", [])
    return hits[0]["title"] if hits else None


def season_race_titles(year: int, refresh: bool = False) -> list[str]:
    """Titles of a season's Grand Prix articles, from the links in the season article."""
    out, cont = [], {}
    for _ in range(5):
        d = _api(refresh, action="query", prop="links", titles=f"{year} Formula One World Championship", plnamespace="0",
                 pllimit="500", **cont)
        for p in d.get("query", {}).get("pages", []):
            for link in p.get("links", []):
                t = link["title"]
                if re.fullmatch(rf"{year} [A-Z][\w .'’-]+ Grand Prix", t):
                    out.append(t)
        if "continue" not in d:
            break
        cont = {"plcontinue": d["continue"]["plcontinue"]}
    return sorted(set(out))


def sections(text: str) -> list[tuple[str, str]]:
    """Split plain-text Wikipedia into (section path, body), dropping reference-type sections."""
    out, path, buf = [], ["Introduction"], []

    def flush():
        body = "\n".join(buf).strip()
        if body and path[-1].lower() not in SKIP_SECTIONS:
            out.append((" › ".join(path), body))
        buf.clear()

    for line in text.split("\n"):
        m = re.match(r"^(={2,5})\s*(.+?)\s*\1\s*$", line)
        if m:
            flush()
            level = len(m.group(1)) - 1                      # "== A ==" is level 1, "=== B ===" level 2
            parents = [] if path == ["Introduction"] else path[:level - 1]
            path = parents + [m.group(2)]
        else:
            buf.append(line)
    flush()
    return out


def infobox_fields(title: str, refresh: bool = False) -> dict:
    """The article's infobox as cleaned fields with their references (see facts.py)."""
    from .facts import infobox
    d = _api(refresh, action="parse", page=title, prop="wikitext", section="0", redirects="1")
    return infobox((d.get("parse") or {}).get("wikitext", "")), d.get("_fetched")
