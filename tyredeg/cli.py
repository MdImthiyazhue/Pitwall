"""Command line.

    python -m tyredeg race 2026 Australia               # report, case study auto-picked
    python -m tyredeg race 2026 Monza --driver LEC      # report focused on one driver
    python -m tyredeg explain 2026 Monza LEC --vs HAM   # answer in the terminal
    python -m tyredeg season 2026                       # every race + season summary
    python -m tyredeg schedule 2026
"""
from __future__ import annotations

import argparse
import logging
import sys


def _event(x: str):
    return int(x) if x.isdigit() else x


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tyredeg", description="Tyre degradation and strategy-cost analysis on real F1 data.")
    ap.add_argument("--source", default="auto", choices=["auto", "fastf1", "openf1"],
                    help="auto: FastF1 live timing if an F1TV login is configured, else OpenF1")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("race", help="build the HTML report for one race")
    r.add_argument("year", type=int)
    r.add_argument("event", help="round number or name, e.g. 3 or Japan")
    r.add_argument("--driver", help="driver code for the case study (default: biggest strategy loss in the top 10)")
    e = sub.add_parser("explain", help="print why a driver's strategy cost time")
    e.add_argument("year", type=int)
    e.add_argument("event")
    e.add_argument("driver")
    e.add_argument("--vs", help="reference driver (default: the car that finished ahead)")
    s = sub.add_parser("season", help="analyse every completed race of a season")
    s.add_argument("year", type=int)
    s.add_argument("--rounds", type=int, nargs="*")
    s.add_argument("--no-reports", action="store_true")
    c = sub.add_parser("schedule", help="list the season's events")
    c.add_argument("year", type=int)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if a.cmd == "schedule":
        from .sources.fastf1_source import schedule
        print(schedule(a.year).to_string(index=False))
    elif a.cmd == "race":
        from .analysis import analyse
        from .report import build_report
        an = analyse(a.year, _event(a.event), source=a.source)
        print(build_report(an, a.driver.upper() if a.driver else None))
    elif a.cmd == "explain":
        from .analysis import analyse, explain, race_context
        an = analyse(a.year, _event(a.event), source=a.source, sensitivity=False)
        print("\n".join(race_context(an)), "\n")
        ex = explain(an, a.driver.upper(), a.vs.upper() if a.vs else None)
        print("\n".join("- " + x for x in ex["lines"]))
        print("\nGap split (s):")
        for k, v in ex["parts"].items():
            print(f"  {k:<45} {v:+7.1f}")
        print("\n" + "\n".join(ex["counterfactual"].notes))
    elif a.cmd == "season":
        from .season import run_season
        out = run_season(a.year, a.rounds, reports=not a.no_reports, source=a.source)
        if len(out["races"]):
            cols = ["round", "event", "track_temp_c", "soft_wear", "medium_wear", "hard_wear", "green_pit_loss_s",
                    "one_stop_share", "traffic_close_s"]
            print(out["races"][cols].round(3).to_string(index=False))
        if len(out["failures"]):
            print("\nFailed:\n" + out["failures"].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
