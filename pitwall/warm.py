"""Pre-download a season so the app answers instantly (run before building the deploy image).

    python -m pitwall.warm 2026            # every finished session: timing, results, standings
    python -m pitwall.warm 2026 --telemetry  # also pole-lap telemetry for the top 10 in each qualifying
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from .data import catalog, store
from .data.session import load

ENDPOINTS = ["drivers", "laps", "stints", "pit", "race_control", "weather", "session_result"]
RACE_ONLY = ["overtakes", "championship_drivers", "championship_teams"]


def warm(year: int, telemetry: bool = False) -> None:
    s = catalog.completed(year)
    t0 = time.time()
    for i, r in enumerate(s.itertuples(), 1):
        eps = ENDPOINTS + (RACE_ONLY if r.session_name in ("Race", "Sprint") else [])
        if r.session_name in ("Qualifying", "Sprint Qualifying"):
            eps = eps + ["starting_grid"]
        for ep in eps:
            try:
                store.get(ep, session_key=int(r.session_key))
            except store.DataUnavailable as exc:
                print(f"  ! {r.gp} {r.session_name} {ep}: {exc}", flush=True)
        if telemetry and r.session_name == "Qualifying":
            from .data import telemetry as T
            ses = load(int(r.session_key))
            for code in ses.finishing_order()[:10]:
                try:
                    n = int(ses.driver(code)["driver_number"])
                    T.lap_telemetry(ses, n, T.fastest_lap_number(ses, n))
                except Exception as exc:  # noqa: BLE001 - keep warming the rest
                    print(f"  ! telemetry {code}: {exc}", flush=True)
        if r.session_name == "Race":
            try:
                from .analysis.tyres import _compute
                _compute(year, int(r.round))              # precompute the race's tyre and strategy model
            except Exception as exc:  # noqa: BLE001
                print(f"  ! model {r.gp}: {exc}", flush=True)
        print(f"[{i}/{len(s)}] {r.gp} · {r.session_name} ({time.time() - t0:.0f}s)", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("year", type=int)
    p.add_argument("--telemetry", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    warm(a.year, a.telemetry)
    return 0


if __name__ == "__main__":
    sys.exit(main())
