"""Build the knowledge base: regulations + stewards' decisions + Wikipedia -> chunks.jsonl and decisions.jsonl.

    python -m pitwall.knowledge.ingest                 # everything available (downloads what is missing)
    python -m pitwall.knowledge.ingest --skip-wiki     # offline rebuild from the raw cache

Downloading the stewards' decisions is slow (the FIA asks for 10 s between requests), so it is a separate
step: python -m pitwall.knowledge.stewards_crawl --with-regulations 2026 2025 2024 ...
"""
from __future__ import annotations

import argparse
from pathlib import Path
import json
import sys
import time

from . import fetch, regulations, stewards, wiki
from .index import kb_dir, reload
from .sources import REGULATIONS, WIKI_SEASONS, WIKI_TOPICS
from .stewards_crawl import load_manifest


def _previous_chunks() -> list[dict]:
    path = kb_dir() / "chunks.jsonl"
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def build_regulations(previous: list[dict] | None = None) -> list[dict]:
    """Clauses of every rulebook. A rulebook that cannot be read now (e.g. a server without the PDFs and offline)
    keeps the clauses already in the index."""
    out = []
    for r in REGULATIONS:
        try:
            path = fetch.cache_path(r["url"], ".pdf")
            if not path.exists():
                fetch.get(r["url"], suffix=".pdf")
            ch = regulations.isc_chunks(path, r) if r["id"] == "ISC" else regulations.chunks(path, r)
            out += ch
            print(f"  regulations {r['id']}: {len(ch)} clauses", flush=True)
        except Exception as exc:  # noqa: BLE001 - one bad document must not stop the build
            kept = [c for c in previous or [] if c.get("id", "").startswith(f"reg:{r['id']}:")]
            out += kept
            print(f"  ! {r['title']}: {exc} (kept {len(kept)} indexed clauses)", flush=True)
    return out


def build_stewards(previous: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """Records and passages of every downloaded decision. A document whose PDF is not on this machine (a deployed
    server ships the index, not the PDFs) keeps its already-indexed record and passages."""
    chunks, records = [], []
    old_records = {}
    rec_path = kb_dir() / "decisions.jsonl"
    if rec_path.exists():
        for x in rec_path.read_text(encoding="utf-8").splitlines():
            if x.strip():
                r = json.loads(x)
                old_records[r.get("url")] = r
    old_chunks: dict[str, list[dict]] = {}
    for c in previous or []:
        if c.get("kind") == "stewards":
            old_chunks.setdefault(c.get("url"), []).append(c)
    for url, meta in load_manifest().items():
        if not Path(meta["path"]).exists() and url in old_records:
            records.append(old_records[url])
            chunks += old_chunks.get(url, [])
            continue
        try:
            rec = stewards.parse(meta["path"], {**meta, "url": url})
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {meta['file']}: {exc}", flush=True)
            continue
        records.append({k: v for k, v in rec.items() if k != "body"} | {"body": rec["body"][:4000]})
        chunks += stewards.to_chunks(rec)
    print(f"  stewards: {len(records)} documents", flush=True)
    return chunks, records


def _wiki_chunks(art: dict, category: str, max_chars: int = 1500) -> list[dict]:
    out = []
    for path, body in wiki.sections(art["text"]):
        body = " ".join(body.split())
        if len(body) < 120:
            continue
        for i, part in enumerate(regulations._split(body, max_chars)):      # whole sentences, never mid-word
            out.append({"id": f"wiki:{art['title']}:{path}:{i}", "kind": "wiki", "category": category, "year": None,
                        "fetched": art.get("fetched") or time.strftime("%d %b %Y"),
                        "source": "Wikipedia (CC BY-SA 4.0)", "ref": "", "heading": path, "article": "",
                        "title": f"{art['title']} – {path}", "text": part,
                        "url": art["url"] + ("#" + path.split(" › ")[-1].replace(" ", "_") if path != "Introduction" else "")})
    return out


def build_wiki(drivers: list[str], refresh=None) -> list[dict]:
    """refresh(title, category) -> True re-downloads that article instead of using the cached copy."""
    titles: list[tuple[str, str]] = [(t, cat) for cat, ts in WIKI_TOPICS.items() for t in ts]
    for y in WIKI_SEASONS:
        titles.append((f"{y} Formula One World Championship", "seasons"))
        try:
            titles += [(t, "races") for t in wiki.season_race_titles(y, refresh=bool(refresh and refresh(str(y), "season list")))]
        except Exception as exc:  # noqa: BLE001
            print(f"  ! season links {y}: {exc}", flush=True)
    for name in drivers:
        t = wiki.search_title(f"{name} racing driver Formula One")
        if t:
            titles.append((t, "people"))
    from .live import discovered                     # articles live lookups needed: keep them from now on
    titles += [(t, "people") for t in discovered()]
    out, seen, facts = [], set(), []
    for t, cat in titles:
        try:
            again = bool(refresh and refresh(t, cat))
            art = wiki.article(t, refresh=again)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {t}: {exc}", flush=True)
            continue
        if not art or art["title"] in seen:
            continue
        seen.add(art["title"])
        out += _wiki_chunks(art, cat)
        if cat != "races":                       # race reports have no useful infobox facts
            try:
                fields, fetched = wiki.infobox_fields(art["title"], refresh=again)
                if fields:
                    facts.append({"title": art["title"], "url": art["url"], "fetched": fetched, "category": cat, "fields": fields})
            except Exception as exc:  # noqa: BLE001
                print(f"  ! infobox {t}: {exc}", flush=True)
    facts_path = kb_dir() / "facts.jsonl"
    old = len(facts_path.read_text(encoding="utf-8").splitlines()) if facts_path.exists() else 0
    if len(facts) >= 0.8 * old:                  # a failed download must not shrink the facts store
        facts_path.write_text("\n".join(json.dumps(f, ensure_ascii=False) for f in facts), encoding="utf-8")
    else:
        print(f"  ! only {len(facts)} infoboxes (had {old}): kept the previous facts", flush=True)
    print(f"  wikipedia: {len(seen)} articles, {len(out)} passages, {len(facts)} infoboxes", flush=True)
    return out


def grid_drivers() -> list[str]:
    try:
        from ..engine.nlu import roster
        from ..config import SETTINGS
        return roster(SETTINGS.default_year)["name"].dropna().tolist()
    except Exception:  # noqa: BLE001
        return []


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--skip-wiki", action="store_true")
    a = p.parse_args(argv)
    return rebuild(skip_wiki=a.skip_wiki)


def rebuild(skip_wiki: bool = False, refresh_wiki=None) -> int:
    """Rebuild the search index from the downloaded documents (and Wikipedia, re-downloading what refresh_wiki
    selects), then reload it in this process."""
    t0 = time.time()
    previous = _previous_chunks()
    chunks = build_regulations(previous)
    st_chunks, records = build_stewards(previous)
    chunks += st_chunks
    wiki_path = kb_dir() / "wiki_chunks.jsonl"
    if skip_wiki and wiki_path.exists():
        wiki_chunks = [json.loads(x) for x in wiki_path.read_text(encoding="utf-8").splitlines()]
    elif skip_wiki:
        wiki_chunks = []
    else:
        wiki_chunks = build_wiki(grid_drivers(), refresh_wiki)
        old = [json.loads(x) for x in wiki_path.read_text(encoding="utf-8").splitlines()] if wiki_path.exists() else []
        if len(wiki_chunks) < 0.8 * len(old):        # Wikipedia unreachable or rate-limited: keep what we had
            print(f"  ! only {len(wiki_chunks)} Wikipedia passages (had {len(old)}): kept the previous ones", flush=True)
            wiki_chunks = old
        else:
            wiki_path.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in wiki_chunks), encoding="utf-8")
    chunks += wiki_chunks
    kb_dir().mkdir(parents=True, exist_ok=True)
    (kb_dir() / "chunks.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in chunks), encoding="utf-8")
    (kb_dir() / "decisions.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
    reload()
    from .facts import reload as reload_facts
    reload_facts()
    print(f"knowledge base: {len(chunks)} passages, {len(records)} stewards documents ({time.time() - t0:.0f}s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
