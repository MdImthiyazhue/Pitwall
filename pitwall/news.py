"""F1 news from public RSS feeds: headlines grouped by date, the same story merged across outlets, breaking news.

Only what feeds publish for syndication is shown (headline, short summary, image, link); readers go to the
publisher for the article. A story counts as breaking when it is recent (last 8 hours) and either at least
three outlets carry it or the publisher marks it as breaking.
"""
from __future__ import annotations

import email.utils
import html
import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from .config import SETTINGS

log = logging.getLogger(__name__)
FEEDS = [
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/formula1/rss.xml"),
    ("Autosport", "https://www.autosport.com/rss/f1/news/"),
    ("Motorsport.com", "https://www.motorsport.com/rss/f1/news/"),
    ("Formula1.com", "https://www.formula1.com/en/latest/all.xml"),
    ("RaceFans", "https://www.racefans.net/feed/"),
    ("PlanetF1", "https://www.planetf1.com/feed"),
]
TTL_S = 600
BREAKING_HOURS = 8
WATCH_GAP_HOURS = 3         # longer than this without checking the feeds: an undated item's age is unknown
_STOP = set("a an the and or of to in on for at by with from is are was were be as it its his her their after over into "
            "f1 formula 1 one says said new how why what will can could has have had this that than vs".split())
_cache: dict = {"t": 0.0, "items": []}
_lock = threading.Lock()
NS = {"media": "http://search.yahoo.com/mrss/", "dc": "http://purl.org/dc/elements/1.1/",
      "content": "http://purl.org/rss/1.0/modules/content/"}


def _text(el, path: str) -> str:
    x = el.find(path, NS)
    return (x.text or "").strip() if x is not None and x.text else ""


def _clean(s: str, limit: int = 260) -> str:
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def _date(el) -> datetime | None:
    for path in ("pubDate", "dc:date", "updated", "published"):
        raw = _text(el, path)
        if not raw:
            continue
        try:
            d = email.utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            try:
                d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                continue
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return None


def _image(el) -> str | None:
    for path, attr in (("media:content", "url"), ("media:thumbnail", "url"), ("enclosure", "url")):
        x = el.find(path, NS)
        if x is not None and x.get(attr) and (path != "enclosure" or "image" in (x.get("type") or "image")):
            return x.get(attr)
    m = re.search(r'<img[^>]+src="([^"]+)"', _text(el, "description") + _text(el, "content:encoded"))
    return m.group(1) if m else None


def _fetch(source: str, url: str) -> list[dict]:
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Pitwall/2.0 (F1 news reader)"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as exc:  # noqa: BLE001 - one feed down must not empty the page
        log.warning("news feed %s failed: %s", source, exc)
        return []
    out = []
    for it in root.iter("item"):
        title, link = _clean(_text(it, "title"), 220), _text(it, "link")
        title = re.sub(r"\s*[|–-]\s*(Formula 1|F1|RaceFans|PlanetF1|Autosport|Motorsport\.com|BBC Sport)\s*$", "", title)
        when = _date(it)
        if not title or not link:
            continue
        out.append({"source": source, "title": title, "url": link, "summary": _clean(_text(it, "description")),
                    "image": _image(it), "published": (when or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
                    "dated": when is not None})
    return out


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", title.lower()) if w not in _STOP and len(w) > 2}


# Outlets whose feed images are full-size come first; others publish small thumbnails.
_IMAGE_ORDER = ["BBC Sport", "Motorsport.com", "Autosport", "Formula1.com", "PlanetF1", "RaceFans"]


def _best_image(members: list[dict]) -> str | None:
    with_img = [m for m in members if m["image"]]
    with_img.sort(key=lambda m: _IMAGE_ORDER.index(m["source"]) if m["source"] in _IMAGE_ORDER else 99)
    url = with_img[0]["image"] if with_img else None
    if url and "ichef.bbci.co.uk" in url:              # the BBC serves any width from the same address
        url = re.sub(r"/standard/\d+/", "/standard/976/", url)
    return url


def _first_seen(items: list[dict]) -> None:
    """Feeds without dates (Formula1.com) get the time Pitwall first saw the item, remembered across restarts.

    That time only means something while Pitwall has been checking the feed. Items that turn up after a gap (the
    first run, a server that was off) could be days old: they are marked "approx" and never shown as fresh.
    """
    path = SETTINGS.data_dir / "news_seen.json"
    seen = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    now = datetime.now(timezone.utc)
    checked = datetime.fromisoformat(seen["_checked"]) if seen.get("_checked") else None
    watching = checked is not None and now - checked <= timedelta(hours=WATCH_GAP_HOURS)
    for it in items:
        it["approx"] = False
        if not it["dated"]:
            first = seen.setdefault(it["url"], ("" if watching else "~") + now.isoformat())    # "~": seen after a gap
            it["published"], it["approx"] = first.lstrip("~"), first.startswith("~")
    seen["_checked"] = now.isoformat()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(seen), encoding="utf-8")
    except OSError:
        pass


def _cluster(items: list[dict]) -> list[dict]:
    """Merge the same story reported by several outlets (similar headlines within 36 hours)."""
    items = sorted(items, key=lambda x: x["published"], reverse=True)
    groups: list[dict] = []
    for it in items:
        w = _words(it["title"])
        t = datetime.fromisoformat(it["published"])
        for g in groups:
            if abs((g["t"] - t).total_seconds()) < 36 * 3600 and it["source"] not in {m["source"] for m in g["members"]}:
                inter = len(w & g["words"])
                if inter >= 3 and inter / max(1, min(len(w), len(g["words"]))) >= 0.5:
                    g["members"].append(it)
                    g["words"] |= w
                    break
        else:
            groups.append({"members": [it], "words": set(w), "t": t})
    now = datetime.now(timezone.utc)
    out = []
    for g in groups:
        dated = [m for m in g["members"] if m["dated"]] or [m for m in g["members"] if not m.get("approx")]
        # headline from the outlet that reported it first (with a real date when there is one)
        rep = min(dated or g["members"], key=lambda m: m["published"])
        newest = max(datetime.fromisoformat(m["published"]) for m in (dated or g["members"]))
        age_h = (now - newest).total_seconds() / 3600
        n = len(g["members"])
        flagged = any(re.search(r"\bbreaking\b", m["title"], re.I) for m in g["members"])
        story = {**rep, "sources": [m["source"] for m in g["members"]],
                 "also": [{"source": m["source"], "url": m["url"], "title": m["title"]} for m in g["members"] if m is not rep],
                 "image": _best_image(g["members"]),
                 "age_hours": round(age_h, 1),
                 "approx": not dated,
                 "breaking": any(m["dated"] for m in g["members"]) and age_h <= BREAKING_HOURS and (n >= 3 or flagged)}
        out.append(story)
    return sorted(out, key=lambda s: s["published"], reverse=True)


def stories(force: bool = False) -> list[dict]:
    with _lock:
        if not force and _cache["items"] and time.time() - _cache["t"] < TTL_S:
            return _cache["items"]
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        raw = [x for batch in pool.map(lambda f: _fetch(*f), FEEDS) for x in batch]
    path = SETTINGS.data_dir / "news.json"
    if raw:
        _first_seen(raw)
        _archive(raw)
        result = _cluster(raw)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result), encoding="utf-8")
        except OSError:
            pass
    else:                                            # offline: show the last good copy
        result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    with _lock:
        _cache.update(t=time.time(), items=result)
    return result


# --------------------------------------------------------------------------- archive and search
# Feeds only carry their latest few dozen items, so every headline seen is kept (headline, summary, link, outlet,
# date; never the article itself) and the agent can search announcements from before this week.
_archive_lock = threading.Lock()


def _archive_path():
    return SETTINGS.data_dir / "news_archive.jsonl"


def _key(url: str) -> str:
    return url.split("?", 1)[0].rstrip("/")


def _archive(items: list[dict]) -> None:
    keep = ("source", "title", "url", "summary", "published", "dated", "approx")
    with _archive_lock:
        path = _archive_path()
        seen = {_key(json.loads(x)["url"]) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()} \
            if path.exists() else set()
        new = [{k: it.get(k) for k in keep} for it in items if it.get("url") and _key(it["url"]) not in seen]
        if new:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write("".join(json.dumps(n, ensure_ascii=False) + "\n" for n in new))
            _search_cache.clear()


_search_cache: dict = {}


def archive() -> list[dict]:
    path = _archive_path()
    if not path.exists():
        stories()                                    # first use: fill it from the live feeds
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def search(query: str, k: int = 6, days: int | None = None) -> list[dict]:
    """Archived headlines that match the query, best first, recent ones favoured; the same story from several
    outlets is returned once with the other outlets listed."""
    from .knowledge.index import Index, tokens
    stories()                                        # pick up anything published in the last few minutes
    items = archive()
    if days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        items = [x for x in items if datetime.fromisoformat(x["published"]) >= cutoff]
    if not items:
        return []
    key = (len(items), days)
    if key not in _search_cache:
        _search_cache.clear()
        _search_cache[key] = Index([{"kind": "news", "title": x["title"], "text": x.get("summary") or "", **x} for x in items])
    idx = _search_cache[key]
    now = datetime.now(timezone.utc)
    q = set(tokens(query))
    scored = []
    for s, c in idx.search(query, k=40):
        age_d = (now - datetime.fromisoformat(c["published"])).days
        cover = len(q & set(tokens(c["title"] + " " + c.get("text", "")))) / max(len(q), 1)
        scored.append((s * (0.4 + cover) * (1.25 if age_d <= 30 else 1.0), c))
    scored.sort(key=lambda x: -x[0])
    out: list[dict] = []
    for _, c in scored:
        w = _words(c["title"])
        same = next((o for o in out if len(w & o["_w"]) >= 3 and o["source"] != c["source"]
                     and abs((datetime.fromisoformat(o["published"]) - datetime.fromisoformat(c["published"])).total_seconds()) < 48 * 3600), None)
        if same:
            same["also"].append(c["source"])
            continue
        out.append({**{k: c[k] for k in ("source", "title", "url", "summary", "published")}, "approx": bool(c.get("approx")),
                    "also": [], "_w": w})
        if len(out) >= k:
            break
    return [{k: v for k, v in o.items() if k != "_w"} for o in out]


def feed(days: int = 7) -> dict:
    items = stories()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    recent = [s for s in items if datetime.fromisoformat(s["published"]) >= cutoff and not s.get("approx")]
    by_day: dict[str, list[dict]] = {}
    for s in recent:
        by_day.setdefault(s["published"][:10], []).append(s)
    return {"updated": datetime.now(timezone.utc).isoformat(), "sources": [f[0] for f in FEEDS],
            "breaking": [s for s in recent if s["breaking"]][:4],
            "days": [{"date": d, "stories": v} for d, v in sorted(by_day.items(), reverse=True)],
            "undated": [s for s in items if s.get("approx")][:10]}
