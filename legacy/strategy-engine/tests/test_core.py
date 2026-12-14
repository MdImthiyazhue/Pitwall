import numpy as np
from pitwall.model import DegModel
from pitwall.synthetic import make_race
from pitwall.service import recommend_from_df
from pitwall.config import DEFAULT_PRIORS


def test_bayes_moves_toward_truth_and_shrinks():
    m = DegModel(); rng = np.random.default_rng(1)
    prior_sd = m.post["SOFT"].sd; a = np.arange(1, 16)
    for _ in range(4):
        m.update_stint("SOFT", a, 0.16 * a + rng.normal(0, .3, len(a)))
    assert abs(m.post["SOFT"].mean - 0.16) < abs(0.10 - 0.16)
    assert m.post["SOFT"].sd < prior_sd


def test_pipeline_runs_and_is_consistent():
    df = make_race(seed=2)
    r = recommend_from_df(df, DEFAULT_PRIORS, "D3", 14, n=1500)
    assert r["plans"] and 0 <= r["plans"][0]["p_beat"] <= 1
    assert r["posterior"]["HARD"]["laps"] >= 0 and r["why"]


def test_no_lookahead():
    df = make_race(seed=3); df2 = df.copy()
    df2.loc[df2["LapNumber"] > 14, "fuel_corr"] += 5      # corrupt the future
    a = recommend_from_df(df, DEFAULT_PRIORS, "D3", 14, n=800)["posterior"]
    b = recommend_from_df(df2, DEFAULT_PRIORS, "D3", 14, n=800)["posterior"]
    assert a["SOFT"]["mean"] == b["SOFT"]["mean"]


def test_faster_wear_pulls_stop_earlier():
    slow = recommend_from_df(make_race(seed=4, true={"SOFT": .09, "MEDIUM": .05, "HARD": .03}), DEFAULT_PRIORS, "D2", 12, "pace", 1500)
    fast = recommend_from_df(make_race(seed=4, true={"SOFT": .22, "MEDIUM": .16, "HARD": .1}), DEFAULT_PRIORS, "D2", 12, "pace", 1500)
    assert fast["plans"][0]["pit_lap"] <= slow["plans"][0]["pit_lap"]
