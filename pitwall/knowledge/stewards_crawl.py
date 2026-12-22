"""Find and download the FIA stewards' decision documents for Formula 1 seasons.

The FIA publishes every event's documents at
  fia.com/documents/championships/fia-formula-one-world-championship-14/season/<season>/event/<event>
This module lists the events of a season, keeps the documents that record a decision (infringements,
decisions, offences, reprimands, right-of-review and appeal rulings) and downloads them to the raw cache,
writing a manifest. Parsing happens separately (stewards.py), offline.

    python -m pitwall.knowledge.stewards_crawl 2026 2025 2024 2023 2022 2021
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from urllib.parse import unquote, urljoin

from ..config import SETTINGS
from . import fetch

BASE = "https://www.fia.com"
CHAMP = "/documents/championships/fia-formula-one-world-championship-14"
SEASON_PATH = {2021: "season-2021-1108", 2022: "season-2022-2005", 2023: "season-2023-2042",
               2024: "season-2024-2043", 2025: "season-2025-2071", 2026: "season-2026-2072"}
KEEP = re.compile(r"decision|infringement|offence|offense|reprimand|penalt|right_of_review|right-of-review|appeal|"
                  r"breach|stewards|investigation", re.I)
SKIP = re.compile(r"summons|deposit|withdrawal|classification|entry_list|timetable|scrutineering|starting_grid|"
                  r"championship_points|fuel_samples|tyre_allocation|notes|map|lap_chart|history_chart|"
                  r"pit_stop_summary|maximum_speeds|speed_trap|fastest_laps|sector|best_sector|parc_ferme_notes|"
                  r"pu_elements|gearbox|car_presentation|race_director|team_principals|press|weather|deleted_lap|"
                  r"media_commitment|media_activit", re.I)


def manifest_path():
    p = SETTINGS.data_dir / "knowledge" / "stewards_manifest.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load_manifest() -> dict:
    p = manifest_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def season_events(year: int, refresh: bool = False) -> list[tuple[str, str]]:
    page = fetch.get(f"{BASE}{CHAMP}/season/{SEASON_PATH[year]}", suffix=".html", refresh=refresh).decode("utf-8", "replace")
    vals = re.findall(rf'value="({re.escape(CHAMP)}/season/{SEASON_PATH[year]}/event/[^"]+)"', page)
    out = []
    for v in dict.fromkeys(vals):
        name = unquote(v.rsplit("/event/", 1)[1])
        if "test" in name.lower():
            continue
        out.append((name, v))
    return out


def event_documents(path: str, refresh: bool = False) -> list[dict]:
    page = fetch.get(BASE + path, suffix=".html", refresh=refresh).decode("utf-8", "replace")
    docs = []
    for m in re.finditer(r'href="([^"]+\.pdf)"', page):
        url = urljoin(BASE, html.unescape(m.group(1)))
        name = unquote(url.rsplit("/", 1)[1])
        if KEEP.search(name) and not SKIP.search(name):
            docs.append({"url": url, "file": name})
    seen, out = set(), []
    for d in docs:
        if d["url"] not in seen:
            seen.add(d["url"])
            out.append(d)
    return out


def download_regulations() -> None:
    from .sources import REGULATIONS
    for r in REGULATIONS:
        try:
            fetch.get(r["url"], suffix=".pdf")
            print(f"regulations: {r['title']}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {r['title']}: {exc}", flush=True)


def crawl(years: list[int], only=None) -> int:
    """Download new decision documents. only(year, event_name) -> True limits the crawl to those events and
    re-reads their (and the season's) listing pages, so documents published since the last crawl are found.
    Returns the number of new documents."""
    from .refresh import touch_lock
    man = load_manifest()
    total = 0
    for year in years:
        events = season_events(year, refresh=only is not None)
        if only is not None:
            events = [(n, pth) for n, pth in events if only(year, n)]
        print(f"{year}: {len(events)} events", flush=True)
        for name, path in events:
            try:
                docs = event_documents(path, refresh=only is not None)
            except Exception as exc:  # noqa: BLE001 - keep going with the other events
                print(f"  ! {name}: {exc}", flush=True)
                continue
            new = 0
            for d in docs:
                if d["url"] in man:
                    continue
                try:
                    fetch.get(d["url"], suffix=".pdf")
                except Exception as exc:  # noqa: BLE001
                    print(f"  ! {d['file']}: {exc}", flush=True)
                    continue
                man[d["url"]] = {"year": year, "event": name, "file": d["file"], "path": str(fetch.cache_path(d["url"], ".pdf"))}
                new += 1
                touch_lock()
                if new % 10 == 0:
                    manifest_path().write_text(json.dumps(man, indent=1), encoding="utf-8")
            manifest_path().write_text(json.dumps(man, indent=1), encoding="utf-8")
            total += new
            print(f"  {year} {name}: {len(docs)} decision documents ({new} new)", flush=True)
    return total


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("years", type=int, nargs="+")
    p.add_argument("--with-regulations", action="store_true", help="download the rulebooks first (same polite queue)")
    a = p.parse_args(argv)
    from .refresh import Lock
    with Lock() as lock:                        # never two crawls on the FIA site at once
        if not lock.held:
            print("Another crawl or knowledge refresh is running; try again when it has finished.")
            return 1
        if a.with_regulations:
            download_regulations()
        crawl(a.years)
    return 0


if __name__ == "__main__":
    sys.exit(main())
