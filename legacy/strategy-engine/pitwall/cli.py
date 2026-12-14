"""python -m pitwall.cli priors|backtest|demo"""
import argparse
from pathlib import Path
from . import priors as P
from .backtest import decision_backtest, forecast_backtest, summarise_forecast
from .data import load_race


def races(arg):
    return [(int(a.split(":")[0]), a.split(":")[1]) for a in arg]


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("priors"); p.add_argument("races", nargs="+", help="YEAR:GP e.g. 2025:Bahrain"); p.add_argument("--out", default="data/priors.json")
    b = sub.add_parser("backtest"); b.add_argument("races", nargs="+"); b.add_argument("--priors", default="data/priors.json")
    i = sub.add_parser("ingest"); i.add_argument("races", nargs="+"); i.add_argument("--source", default="fastf1", choices=["fastf1", "openf1"])
    sub.add_parser("train"); sub.add_parser("index"); sub.add_parser("demo")
    a = ap.parse_args()
    if a.cmd == "priors":
        pri = P.build_priors([load_race(y, g) for y, g in races(a.races)])
        P.save(pri, a.out); print("saved", a.out); print(pri)
    elif a.cmd == "backtest":
        pri = P.load(a.priors); Path("results").mkdir(exist_ok=True); fs, ds = [], []
        for y, g in races(a.races):
            df = load_race(y, g)
            f = forecast_backtest(df, pri); f["race"] = f"{y} {g}"; fs.append(f)
            d = decision_backtest(df, pri); d["race"] = f"{y} {g}"; ds.append(d)
        import pandas as pd
        f, d = pd.concat(fs), pd.concat(ds)
        f.to_csv("results/forecast.csv", index=False); d.to_csv("results/decisions.csv", index=False)
        print(summarise_forecast(f)); print(d.describe(include="all").T[["count", "mean"]])
    elif a.cmd == "ingest":
        from . import warehouse
        for y, g in races(a.races):
            df = load_race(y, g) if a.source == "fastf1" else __import__("pitwall.openf1", fromlist=["x"]).load_openf1(y, g)
            print(y, g, warehouse.ingest(df, y, g), "laps")
    elif a.cmd == "train":
        from . import warehouse
        from .rival_model import RivalPitModel
        fr = list(warehouse.read_all().values()); RivalPitModel().fit(fr).save("data/rival_pit.joblib"); print("trained rival pit model on", len(fr), "races")
    elif a.cmd == "index":
        import pandas as pd
        from . import warehouse
        from .driver_index import race_index, shrunk_wear
        t = pd.concat([race_index(df, k[0], k[1]) for k, df in warehouse.read_all().items()])
        import sqlite3
        t.to_sql("driver_index", sqlite3.connect("data/pitwall.db"), if_exists="replace", index=False)
        print(t.groupby("Driver")[["pace_delta_s", "wear_ratio", "places_gained"]].mean().round(3).sort_values("pace_delta_s"))
    else:
        from .synthetic import make_race
        from .service import recommend_from_df
        r = recommend_from_df(make_race(), P.load(None), "D3", 14)
        print(r["why"]); print(r["plans"][:3])


if __name__ == "__main__":
    main()
