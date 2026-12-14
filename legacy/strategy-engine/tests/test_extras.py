import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score
from pitwall import warehouse
from pitwall.config import DEFAULT_PRIORS
from pitwall.driver_index import race_index, shrunk_wear
from pitwall.openf1 import build_laps
from pitwall.rival_model import RivalPitModel, dataset
from pitwall.scenarios import scenario_table
from pitwall.service import context
from pitwall.synthetic import make_race
from pitwall.telemetry import delta_time


def test_warehouse_roundtrip(tmp_path):
    p = str(tmp_path / "w.db"); df = make_race(seed=1)
    warehouse.ingest(df, 2025, "X", p); warehouse.ingest(df, 2025, "X", p)   # idempotent
    back = warehouse.read(2025, "X", p)
    assert len(back) == len(df) and back["PitInTime"].notna().sum() == df["PitInTime"].notna().sum()


def test_rival_model_learns_pit_timing():
    m = RivalPitModel().fit([make_race(seed=s) for s in range(8)])
    X, y = dataset(make_race(seed=99))
    assert roc_auc_score(y, m.clf.predict_proba(X)[:, 1]) > 0.85
    assert m.predict(24, "MEDIUM", 0, 25, 52, False) > m.predict(4, "MEDIUM", 0, 5, 52, False)


def test_scenarios_use_learned_rival():
    df = make_race(seed=5); ctx = context(df, DEFAULT_PRIORS, "D3", 15)
    ctx["rival_model"] = RivalPitModel().fit([make_race(seed=s) for s in range(6)])
    t = scenario_table(ctx, DEFAULT_PRIORS, n=800)
    assert abs(sum(w["p"] for w in t["worlds"]) - 1) < 1e-6


def test_driver_index_recovers_wear_ratio():
    df = make_race(seed=3); hi = df["Driver"] == "D0"
    df.loc[hi, "fuel_corr"] += 0.05 * df.loc[hi, "TyreLife"]       # D0 wears tyres much faster
    t = race_index(df); r = t.set_index("Driver")["wear_ratio"]
    assert r["D0"] > r.drop("D0").mean() * 1.2 and 0.5 < shrunk_wear(t)["D1"] < 1.5


def test_delta_time_sign():
    d = np.linspace(0, 1000, 50); assert delta_time(d, np.full(50, 200), np.full(50, 220))[-1] > 0


def test_openf1_mapping():
    dr = [{"driver_number": 1, "name_acronym": "AAA", "team_name": "T1"}, {"driver_number": 2, "name_acronym": "BBB", "team_name": "T2"}]
    laps = [{"driver_number": n, "lap_number": l, "lap_duration": 90 + .1 * l + n * .2, "is_pit_out_lap": False} for n in (1, 2) for l in range(1, 9)]
    stints = [{"driver_number": n, "stint_number": 1, "lap_start": 1, "lap_end": 8, "compound": "MEDIUM", "tyre_age_at_start": 0} for n in (1, 2)]
    ctrl = [{"lap_number": 5, "category": "SafetyCar", "message": "SAFETY CAR DEPLOYED", "flag": None}]
    df = build_laps(dr, laps, stints, [], [], ctrl)
    assert set(df["Driver"]) == {"AAA", "BBB"} and df.loc[df.LapNumber == 5, "TrackStatus"].iloc[0] == "4" and df["clean"].sum() > 0
    assert df[df.LapNumber == 3]["Position"].min() == 1.0
