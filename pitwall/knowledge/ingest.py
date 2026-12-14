"""Build the knowledge base: regulations + stewards' decisions + Wikipedia -> chunks.jsonl and decisions.jsonl.

    python -m pitwall.knowledge.ingest                 # everything available (downloads what is missing)
    python -m pitwall.knowledge.ingest --skip-wiki     # offline rebuild from the raw cache

Downloading the stewards' decisions is slow (the FIA asks for 10 s between requests), so it is a separate
step: python -m pitwall.knowledge.stewards_crawl --with-regulations 2026 2025 2024 ...
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import fetch, regulations, stewards, wiki
from .index import kb_dir, reload
from .sources import REGULATIONS, WIKI_SEASONS, WIKI_TOPICS
from .stewards_crawl import load_manifest


def build_regulations() -> list[dict]:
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
            print(f"  ! {r['title']}: {exc}", flush=True)
    return out


def build_stewards() -> tuple[list[dict], list[dict]]:
    chunks, records = [], []
    for url, meta in load_manifest().items():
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


def build_wiki(drivers: list[str]) -> list[dict]:
    titles: list[tuple[str, str]] = [(t, cat) for cat, ts in WIKI_TOPICS.items() for t in ts]
    for y in WIKI_SEASONS:
        titles.append((f"{y} Formula One World Championship", "seasons"))
        try:
            titles += [(t, "races") for t in wiki.season_race_titles(y)]
        except Exception as exc:  # noqa: BLE001
            print(f"  ! season links {y}: {exc}", flush=True)
    for name in drivers:
        t = wiki.search_title(f"{name} racing driver Formula One")
        if t:
            titles.append((t, "people"))
    out, seen, facts = [], set(), []
    for t, cat in titles:
        try:
            art = wiki.article(t)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {t}: {exc}", flush=True)
            continue
        if not art or art["title"] in seen:
            continue
        seen.add(art["title"])
        out += _wiki_chunks(art, cat)
        if cat != "races":                       # race reports have no useful infobox facts
            try:
                fields, fetched = wiki.infobox_fields(art["title"])
                if fields:
                    facts.append({"title": art["title"], "url": art["url"], "fetched": fetched, "category": cat, "fields": fields})
            except Exception as exc:  # noqa: BLE001
                print(f"  ! infobox {t}: {exc}", flush=True)
    (kb_dir() / "facts.jsonl").write_text("\n".join(json.dumps(f, ensure_ascii=False) for f in facts), encoding="utf-8")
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
    t0 = time.time()
    chunks = build_regulations()
    st_chunks, records = build_stewards()
    chunks += st_chunks
    wiki_path = kb_dir() / "wiki_chunks.jsonl"
    if a.skip_wiki and wiki_path.exists():
        wiki_chunks = [json.loads(x) for x in wiki_path.read_text(encoding="utf-8").splitlines()]
    elif a.skip_wiki:
        wiki_chunks = []
    else:
        wiki_chunks = build_wiki(grid_drivers())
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
