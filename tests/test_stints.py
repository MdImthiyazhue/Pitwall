"""Which tyre set a car is on. Cases come from real 2026 races where OpenF1's stint list misleads."""
import pandas as pd
import pytest

from tyredeg import stints


def sets(n_laps, outs, raw, stops=None):
    laps = pd.DataFrame({"driver_number": 1, "lap": range(1, n_laps + 1)})
    laps["pit_out"] = laps["lap"].isin(outs)
    st = pd.DataFrame(raw, columns=["lap_start", "lap_end", "compound", "tyre_age_at_start"]).assign(driver_number=1)
    out = stints.build(laps, st, {(1, k): v for k, v in (stops or {}).items()})
    return laps, out, [(r.compound, r.lap_start, r.lap_end, r.age_start) for r in out.itertuples()]


def test_fresh_set_of_the_same_compound_is_a_new_stint():
    """Antonelli at Monza: hards, a red flag, mediums, then a stop on lap 28 for new mediums (once shown as one 50-lap stint)."""
    _, _, got = sets(53, [4, 29], [(1, 3, "HARD", 0), (4, 28, "MEDIUM", 0), (29, 53, "MEDIUM", 0)], {28: 2.7})
    assert got == [("HARD", 1, 3, 0), ("MEDIUM", 4, 28, 0), ("MEDIUM", 29, 53, 0)]


def test_stint_published_from_the_in_lap_starts_on_the_out_lap():
    laps, out, got = sets(14, [12], [(1, 10, "MEDIUM", 0), (11, 14, "HARD", 3)], {11: 2.4})
    assert got == [("MEDIUM", 1, 11, 0), ("HARD", 12, 14, 3)]
    d = stints.attach(laps, out).set_index("lap")
    assert d.loc[11, "compound"] == "MEDIUM" and d.loc[12, "tyre_age"] == 4 and not d.loc[12, "fresh_tyre"]


def test_drive_through_keeps_the_set():
    """Monaco: sent through the pit lane under the safety car on lap 9; the age carries on. Lap 15 is a real stop."""
    laps, out, got = sets(20, [10, 16], [(1, 8, "MEDIUM", 0), (9, 14, "MEDIUM", 8), (15, 20, "SOFT", 0)], {15: 2.5})
    assert got == [("MEDIUM", 1, 15, 0), ("SOFT", 16, 20, 0)]
    assert stints.attach(laps, out).set_index("lap").loc[14, "tyre_age"] == 14


def test_stop_for_repairs_keeps_the_set_when_the_age_carries_on():
    _, _, got = sets(20, [12], [(1, 11, "HARD", 0), (12, 20, "HARD", 11)], {11: 9.8})
    assert got == [("HARD", 1, 20, 0)]


@pytest.mark.parametrize("stationary,n_sets", [({14: 2.6}, 2), ({}, 1)])
def test_used_set_counts_only_if_the_car_stopped(stationary, n_sets):
    """Same compound, starting age between the two: a used set if the car stopped, else a suspension the feed mis-aged."""
    assert len(sets(30, [15], [(1, 14, "SOFT", 0), (15, 30, "SOFT", 3)], stationary)[2]) == n_sets


def test_stops_missing_from_the_stint_list_are_added():
    """Kuala Lumpur: one published stint from lap 10 to 55, but tyre stops on laps 33 and 43."""
    _, _, got = sets(55, [10, 34, 44], [(1, 9, "INTERMEDIATE", 0), (10, 55, "SOFT", 3)], {9: 2.2, 33: 2.4, 43: 2.2})
    assert got == [("INTERMEDIATE", 1, 9, 0), ("SOFT", 10, 33, 3), ("SOFT", 34, 43, 0), ("SOFT", 44, 55, 0)]


def test_split_without_a_pit_visit_and_the_cool_down_lap_are_ignored():
    _, _, got = sets(20, [], [(1, 1, "MEDIUM", 0), (2, 20, "MEDIUM", 0), (21, 21, "SOFT", 0)])
    assert got == [("MEDIUM", 1, 20, 0)]


def test_pit_records_are_matched_by_time_not_by_their_lap_number():
    t0 = pd.Timestamp("2026-03-08 04:00")
    laps = pd.DataFrame({"driver_number": 1, "lap": [10, 11, 12], "pit_in": [False, True, False],
                         "lap_end": [t0, t0 + pd.Timedelta(seconds=95), t0 + pd.Timedelta(seconds=200)]})
    pits = pd.DataFrame({"driver_number": [1, 1], "date": [t0 + pd.Timedelta(seconds=93), t0 + pd.Timedelta(minutes=30)]})
    assert stints.match_in_laps(pits, laps).tolist() == [11, pd.NA]
