"""Offline tests: every model is checked against a synthetic race with known ground truth."""
import numpy as np
import pandas as pd
import pytest

from tyredeg import strategy
from tyredeg.analysis import analyse_race, explain
from tyredeg.cleaning import gap_to_car_ahead, neutralisation_periods
from tyredeg.sources.openf1 import assign_stints
from tyredeg.synthetic import make_race


@pytest.fixture(scope="module")
def synth():
    race, truth = make_race()
    return analyse_race(race, sensitivity=False), truth


def test_wear_rates_recovered(synth):
    a, t = synth
    for c, true in t.slopes.items():
        est, se = a.model.slopes[c]
        assert abs(est - true) < max(3 * se, 0.01), (c, est, true)


def test_compound_offsets_recovered(synth):
    a, t = synth
    for c in ("SOFT", "HARD"):
        assert abs(a.model.offset(c) - t.offsets[c]) < 0.15


def test_race_progress_recovered(synth):
    a, t = synth
    p = a.model.progress.dropna()
    slope = -np.polyfit(p.index.to_numpy(float), p.to_numpy(), 1)[0]
    assert abs(slope - t.progress_s_per_lap) < 0.01


def test_vsc_laps_excluded_and_detected(synth):
    a, t = synth
    vsc = a.laps[a.laps["lap"].isin(t.vsc_laps)]
    assert vsc["vsc"].mean() > 0.9
    assert not vsc["clean"].any()
    assert [p.kind for p in a.periods] == ["vsc"]


def test_pit_laps_never_clean(synth):
    a, _ = synth
    assert not a.laps.loc[a.laps["pit_in"] | a.laps["pit_out"], "clean"].any()


def test_pit_loss_close_to_truth(synth):
    a, t = synth
    green = a.stops.attrs["green_median_loss_s"]
    # in-lap + out-lap carry the pit lane time plus 1 s of out-lap warm-up
    assert abs(green - (t.pit_lane_s + 1.0)) < 1.5
    # a stop overlapping the VSC must come out cheaper than a green-flag stop
    vsc = a.stops[a.stops["status"] == "VSC"]
    assert len(vsc) and vsc["loss_s"].min() < green - 3


def test_gap_decomposition_is_exact(synth):
    a, _ = synth
    order = a.finishing_order()
    dec = strategy.gap_decomposition(a.laps, a.terms, order[3], order[0])
    c = dec["components"]
    parts = c["start"] + c["pit_stops"] + c["neutralisation"] + sum(v for k, v in c.items() if k.startswith("racing_") and k != "racing_laps")
    assert parts == pytest.approx(c["total"], abs=1e-6)


def test_counterfactual_ranks_and_flags_actual(synth):
    a, _ = synth
    d = a.finishing_order()[0]
    cf = strategy.counterfactual(a.laps, a.model, a.stints, a.stops, d, a.race.total_laps, n_samples=50)
    assert cf.table["is_actual"].sum() == 1
    assert cf.cost_s >= -1e-9
    assert cf.table["time_s"].is_monotonic_increasing
    assert cf.cost_ci90[0] <= cf.cost_ci90[1]


def test_explain_produces_text(synth):
    a, _ = synth
    e = explain(a, a.finishing_order()[5])
    assert any("stopped on lap" in line for line in e["lines"])


def test_neutralisation_parsing_openf1_wording():
    t = pd.Timestamp("2026-03-08 04:00:00")
    rc = pd.DataFrame({
        "date": [t, t + pd.Timedelta(minutes=2), t + pd.Timedelta(minutes=10), t + pd.Timedelta(minutes=13),
                 t + pd.Timedelta(minutes=14)],
        "lap": [12, 14, 20, 22, 23], "category": ["SafetyCar", "SafetyCar", "SafetyCar", "SafetyCar", "Flag"],
        "flag": [None, None, None, None, "GREEN"], "scope": ["Track"] * 5, "sector": [np.nan] * 5,
        "driver_number": [np.nan] * 5,
        "message": ["VSC DEPLOYED", "VSC ENDING", "SAFETY CAR DEPLOYED", "SAFETY CAR IN THIS LAP", "GREEN LIGHT - PIT EXIT OPEN"]})
    kinds = [(p.kind, p.start, p.end) for p in neutralisation_periods(rc)]
    assert kinds[0][0] == "vsc" and kinds[0][2] > t + pd.Timedelta(minutes=2)
    assert kinds[1][0] == "safety_car" and kinds[1][2] == t + pd.Timedelta(minutes=14)


def test_red_flag_from_message_text_ends_safety_car():
    """Monza 2026: the red flag is only in the message text, there is no 'SC in this lap',
    and 'CHEQUERED FLAG' must not be read as a red flag."""
    t = pd.Timestamp("2026-09-06 13:00:00")
    m = lambda x: t + pd.Timedelta(minutes=x)
    msgs = [(m(6), "SAFETY CAR DEPLOYED"), (m(7), "RED FLAG - RACE SUSPENDED"),
            (m(27), "RACE WILL RESUME AT 15:39"), (m(39), "SESSION STARTED"),
            (m(40), "STANDING START"), (m(50), "INCIDENT INVOLVING CAR 6 (HAD) NOTED - RED FLAG INFRINGEMENT"),
            (m(114), "CHEQUERED FLAG")]
    n = len(msgs)
    rc = pd.DataFrame({"date": [d for d, _ in msgs], "lap": [3, 3, 4, 4, 4, 5, 53],
                       "category": ["Other"] * n, "flag": [None] * (n - 1) + ["CHEQUERED"],
                       "scope": [None] * n, "sector": [np.nan] * n, "driver_number": [np.nan] * n,
                       "message": [x for _, x in msgs]})
    ps = {p.kind: p for p in neutralisation_periods(rc)}
    assert set(ps) == {"safety_car", "red_flag"}
    assert ps["safety_car"].end == m(7)
    assert ps["red_flag"].start == m(7) and ps["red_flag"].end == m(39)


def test_red_flag_tyre_change_is_free():
    laps = pd.DataFrame({"lap": [3, 4, 5] * 2, "vsc": False, "safety_car": False,
                         "red_flag": [False, True, False] * 2})
    cost = strategy.neutralisation_aware_pit_cost(laps, pd.DataFrame(), 5, 22.0)
    assert cost[3] == 0.0 and cost[4] == 0.0 and cost[5] == 22.0


def test_cool_down_lap_after_chequered_flag_is_dropped():
    """Spa 2026: OpenF1 records the winner starting a lap 45 after a 44-lap race."""
    from tyredeg.loader import _chequered_lap, _trim_to_distance
    race, _ = make_race()
    n = race.total_laps
    extra = race.laps[race.laps["lap"] == n].head(1).assign(lap=n + 1, lap_time_s=np.nan)
    race.laps = pd.concat([race.laps, extra], ignore_index=True)
    rc = pd.DataFrame({"lap": [n], "message": ["CHEQUERED FLAG"]})
    assert _chequered_lap(rc, race.laps) == n
    assert _trim_to_distance(race).laps["lap"].max() == n


def test_gap_to_car_ahead_uses_road_order():
    t = pd.Timestamp("2026-01-01")
    laps = pd.DataFrame({"driver": ["A", "B", "A", "B"], "lap": [1, 1, 2, 2],
                         "lap_end": [t + pd.Timedelta(seconds=90), t + pd.Timedelta(seconds=90.8),
                                     t + pd.Timedelta(seconds=180), t + pd.Timedelta(seconds=182)]})
    g = gap_to_car_ahead(laps)
    # B lap 2: 0.8 s behind at the start of the lap, 2.0 s at the end
    assert g.iloc[3] == pytest.approx(1.4)


def test_openf1_stints_rebuilt_from_pit_out_laps():
    """OpenF1 stint 2 starts on the in-lap (lap 11); the real out-lap is 12."""
    laps = pd.DataFrame({"driver_number": [1] * 14, "lap": range(1, 15),
                         "pit_out": [False] * 11 + [True] + [False] * 2})
    stints = pd.DataFrame({"driver_number": [1, 1], "stint_number": [1, 2], "lap_start": [1, 11], "lap_end": [10, 14],
                           "compound": ["MEDIUM", "HARD"], "tyre_age_at_start": [0, 3]})
    d = assign_stints(laps, stints).set_index("lap")
    assert d.loc[11, "compound"] == "MEDIUM" and d.loc[11, "pit_in"]
    assert d.loc[12, "compound"] == "HARD" and d.loc[12, "tyre_age"] == 4
    assert d.loc[14, "stint"] == 2


def test_pit_lane_drive_through_is_not_a_tyre_change():
    """Monaco 2026: sent through the pit lane under SC on lap 9 (same set, age continues), then a
    real stop for new softs on lap 15. The pit-lane laps stay flagged but only one new stint starts."""
    laps = pd.DataFrame({"driver_number": [1] * 20, "lap": range(1, 21),
                         "pit_out": [False] * 9 + [True] + [False] * 5 + [True] + [False] * 4})
    stints = pd.DataFrame({"driver_number": [1, 1, 1], "stint_number": [1, 2, 3], "lap_start": [1, 9, 15],
                           "lap_end": [8, 14, 20], "compound": ["MEDIUM", "MEDIUM", "SOFT"],
                           "tyre_age_at_start": [0, 8, 0]})
    d = assign_stints(laps, stints).set_index("lap")
    assert d.loc[10, "pit_out"] and d.loc[9, "pit_in"]          # still a pit-lane lap
    assert d.loc[10, "stint"] == 1 and d.loc[14, "tyre_age"] == 14
    assert d.loc[16, "stint"] == 2 and d.loc[16, "compound"] == "SOFT"
