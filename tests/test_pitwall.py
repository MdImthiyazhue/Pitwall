"""Offline tests for the Pitwall app: no network, the calendar and entry list are stubbed."""
import json

import numpy as np
import pandas as pd
import pytest

from pitwall.data import catalog
from pitwall.data.session import _merge_drive_throughs
from pitwall.data import telemetry as T
from pitwall.engine import nlu


@pytest.fixture()
def stub_season(monkeypatch):
    gps = [("Australian Grand Prix", "Melbourne", "Australia", "Melbourne"), ("Italian Grand Prix", "Monza", "Italy", "Monza"),
           ("Singapore Grand Prix", "Marina Bay", "Singapore", "Singapore"), ("São Paulo Grand Prix", "São Paulo", "Brazil", "Interlagos"),
           ("British Grand Prix", "Silverstone", "United Kingdom", "Silverstone")]
    rows = []
    for i, (gp, loc, country, circuit) in enumerate(gps, 1):
        for j, name in enumerate(["Practice 1", "Practice 2", "Qualifying", "Race"]):
            start = pd.Timestamp("2026-03-01") + pd.Timedelta(days=14 * i + j)
            rows.append({"session_key": i * 10 + j, "meeting_key": i, "year": 2026, "round": i, "gp": gp, "session_name": name,
                         "session_type": "Race" if name == "Race" else name.split()[0], "location": loc, "country_name": country,
                         "circuit_short_name": circuit, "date_start": start, "date_end": start + pd.Timedelta(hours=2)})
    df = pd.DataFrame(rows)
    monkeypatch.setattr(catalog, "season", lambda year: df.copy())
    roster = pd.DataFrame({
        "code": ["RUS", "ANT", "HAM", "LEC", "NOR", "VER", "PIA"],
        "name": ["George Russell", "Kimi Antonelli", "Lewis Hamilton", "Charles Leclerc", "Lando Norris", "Max Verstappen", "Oscar Piastri"],
        "first_name": ["George", "Kimi", "Lewis", "Charles", "Lando", "Max", "Oscar"],
        "last_name": ["Russell", "Antonelli", "Hamilton", "Leclerc", "Norris", "Verstappen", "Piastri"],
        "team": ["Mercedes", "Mercedes", "Ferrari", "Ferrari", "McLaren", "Red Bull Racing", "McLaren"],
        "driver_number": [63, 12, 44, 16, 1, 3, 81]})
    nlu.roster.cache_clear()
    monkeypatch.setattr(nlu, "roster", lambda year: roster)
    return df


@pytest.mark.parametrize("text,intent,round_,drivers", [
    ("Why did Russell lose to Antonelli at Monza?", "strategy_cost", 2, ["RUS", "ANT"]),
    ("Compare Norris and Verstappen telemetry in Silverstone qualifying", "telemetry", 5, ["NOR", "VER"]),
    ("who was on pole in Brazil", "quali", 4, []),
    ("How fast did the tyres degrade in Singapore?", "degradation", 3, []),
    ("Championship standings", "standings", None, []),
    ("Leclerc vs Hamilton head to head", "teammates", None, ["LEC", "HAM"]),
    ("Max vs Lando lap 20 at Monza", "telemetry", 2, ["VER", "NOR"]),
    ("penalties in Melbourne", "race_control", 1, []),
    ("How has Piastri done this season?", "driver_season", None, ["PIA"]),
])
def test_questions_are_understood(stub_season, text, intent, round_, drivers):
    q = nlu.parse(text)
    assert q.intent == intent
    assert q.round == round_
    assert q.drivers == drivers


@pytest.mark.parametrize("text,intent,teams,drivers", [
    ("How did Mclaren finished ahead of Ferrari in the last race?", "team_compare", ["McLaren", "Ferrari"], []),
    ("Why did Ferrari lose to McLaren at Silverstone?", "team_compare", ["Ferrari", "McLaren"], []),
    ("How did Ferrari do at Monza?", "team_compare", ["Ferrari"], []),
    ("McLaren strategy in Singapore", "strategy", ["McLaren"], []),
    ("How did Norris finish ahead of Verstappen at Silverstone?", "strategy_cost", [], ["NOR", "VER"]),
    ("How did Verstappen do at Monza?", "driver_race", [], ["VER"]),
    ("Hamilton in Melbourne", "driver_race", [], ["HAM"]),
    ("Who won in Melbourne?", "overview", [], []),
])
def test_team_and_driver_questions(stub_season, text, intent, teams, drivers):
    q = nlu.parse(text)
    assert (q.intent, q.teams, q.drivers) == (intent, teams, drivers)


def test_red_bull_ring_is_not_the_team(stub_season):
    assert nlu.parse("How did Verstappen do at the Red Bull Ring?").teams == []


def test_team_follow_up_keeps_the_teams(stub_season):
    first = nlu.parse("How did McLaren finish ahead of Ferrari at Monza?")
    q = nlu.parse("and in Singapore?", first)
    assert (q.intent, q.round, q.teams) == ("team_compare", 3, ["McLaren", "Ferrari"])


def test_session_follows_the_question(stub_season):
    assert nlu.session_for(nlu.parse("pole at Monza")) == "Qualifying"
    assert nlu.session_for(nlu.parse("compare Russell and Antonelli at Monza")) in ("Race", "Qualifying")
    assert nlu.session_for(nlu.parse("Russell vs Antonelli lap 12 at Monza")) == "Race"
    assert nlu.session_for(nlu.parse("long runs in FP2 at Monza")) == "Practice 2"


def test_follow_ups_keep_the_conversation(stub_season):
    first = nlu.parse("Why did Russell lose to Antonelli at Monza?")
    q = nlu.parse("what about Hamilton?", first)
    assert (q.intent, q.round, q.drivers) == ("strategy_cost", 2, ["HAM"])
    q = nlu.parse("and in Singapore?", first)
    assert (q.intent, q.round, q.drivers) == ("strategy_cost", 3, ["RUS", "ANT"])
    q = nlu.parse("show his telemetry", first)
    assert q.intent == "telemetry" and q.round == 2 and q.drivers == ["RUS", "ANT"]


def test_unknown_question_is_not_guessed(stub_season):
    assert nlu.parse("asdf qwerty").intent == "unknown"


def test_pit_lane_drive_through_is_merged():
    st = pd.DataFrame({"driver_number": [23] * 4, "stint": [1, 2, 3, 4], "compound": ["MEDIUM", "SOFT", "SOFT", "SOFT"],
                       "lap_start": [1, 43, 59, 67], "lap_end": [42, 58, 66, 78], "age_start": [0, 0, 16, 0]})
    out = _merge_drive_throughs(st)
    assert out["lap_end"].tolist() == [42, 66, 78]          # lap-59 drive-through joined to the soft stint
    assert out["stint"].tolist() == [1, 2, 3]


def _synthetic_lap(offset_s: float, lap_s: float = 60.0, n: int = 600):
    """A car going round a 3 km circle at 50 m/s, sampled irregularly (0.1-0.95 s gaps, like OpenF1)."""
    rng = np.random.default_rng(1)
    t = np.cumsum(np.r_[offset_s, rng.uniform(0.1, 0.95, n)])
    t = t[t <= lap_s]
    ang = 2 * np.pi * t / lap_s
    radius = 3000 / (2 * np.pi)
    x, y = radius * np.cos(ang) * 10, radius * np.sin(ang) * 10          # OpenF1 units: 0.1 m
    return t, x, y


def test_distance_from_positions_survives_sampling_gaps():
    t, x, y = _synthetic_lap(0.3)
    t0 = pd.Timestamp("2026-01-01")
    pos = pd.DataFrame({"date": t0 + pd.to_timedelta(t, unit="s"), "x": x, "y": y})
    d = T._distance_from_positions(pos, t0, 60.0, t, np.full(len(t), 50.0))
    assert d is not None
    expected = 50.0 * t
    assert np.abs(d - expected).max() < 10            # chord error on a 3 km circle stays within metres
    assert d[0] == pytest.approx(15.0, abs=1)         # 0.3 s before the first sample, extrapolated


def test_align_gives_zero_delta_for_identical_laps():
    t = np.linspace(0, 80, 400)
    df = pd.DataFrame({"t": t, "distance": t * 60, "speed": 216.0, "throttle": 100.0, "brake": 0, "rpm": 11000.0,
                       "gear": 7.0, "drs": 0.0, "x": t, "y": t})
    ga, gb, delta = T.align(df, df.copy())
    assert np.abs(delta).max() < 1e-9
    win = T.minisector_winner(ga, gb)
    assert set(np.unique(win)) <= {0, 1}


def test_report_renders_every_block_type():
    from pitwall import blocks as B, report
    import plotly.graph_objects as go
    blocks = [B.text("# Title\n\n**Bold** and *italic*\n\n- one\n- two"), B.notice("Careful", "warning"),
              B.kpis([("Winner", "ANT", "Mercedes")]), B.podium([{"position": 1, "code": "ANT", "name": "Kimi Antonelli", "team": "Mercedes", "colour": "#00d2be", "time": "1:20:00"}]),
              B.table(pd.DataFrame({"a": [1.23456], "b": ["x"]}), "T", formats={"a": "{:.2f}"}),
              B.chart(go.Figure(go.Scatter(x=[1, 2], y=[3, 4])), "Chart")]
    doc = report.build("Test report", blocks)
    for needle in ("<h1>Title</h1>", "<b>Bold</b>", "<li>one</li>", "notice warning", "Kimi Antonelli", "1.23", "Plotly.newPlot"):
        assert needle in doc


def test_api_health_report_and_help(stub_season, monkeypatch):
    from fastapi.testclient import TestClient
    from pitwall import api
    monkeypatch.setattr(api, "warm_up", lambda: None)
    monkeypatch.setattr(api.llm, "available", lambda: False)      # offline: never call the real model
    c = TestClient(api.app)
    assert c.get("/api/health").json()["ok"]
    r = c.post("/api/report", json={"title": "My report", "blocks": [{"type": "text", "markdown": "hello"}]})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and b"hello" in r.content
    r = c.post("/api/chat", json={"message": "asdf qwerty"})
    events = [json.loads(line[6:]) for line in r.text.split("\n\n") if line.startswith("data: ")]
    assert events[0] == {"event": "source", "source": "engine"}
    assert any(e["event"] == "block" and e["block"]["type"] == "suggestions" for e in events)
    assert events[-1]["event"] == "done"


def test_rate_limiter_window():
    from pitwall.api import Limiter
    lim = Limiter()
    assert all(lim.allow("k", 3, 60) for _ in range(3))
    assert not lim.allow("k", 3, 60)
    assert lim.remaining("k", 3, 60) == 0


def test_corner_complexes_group_chicanes():
    from pitwall.data import circuit
    turns = {1: 892.0, 2: 950.0, 3: 1460.0, 6: 2526.0}
    assert circuit.complexes(turns, [2, 1, 6, 9]) == [[1, 2], [6]]
    assert circuit.name([1, 2]) == "Turns 1-2" and circuit.name([6]) == "Turn 6"


def test_turn_stats_braking_point_survives_a_dropped_sample():
    import numpy as np
    import pandas as pd
    from pitwall.analysis import telemetry
    d = np.arange(0, 1500, 10.0)
    speed = np.where(d < 700, 320, np.where(d < 900, 320 - (d - 700) * 1.2, 80 + (d - 900) * 0.3))
    brake = ((d >= 700) & (d < 900)).astype(float) * 100
    brake[(d >= 760) & (d < 790)] = 0                  # a 4 Hz dropout in the middle of the braking zone
    g = pd.DataFrame({"distance": d, "speed": speed, "brake": brake, "throttle": np.where(brake > 0, 0, 100),
                      "t": np.cumsum(10 / (speed / 3.6))})
    s = telemetry._turn_stats(g, 900)
    assert s["brake_at"] == 700 and round(s["min"]) == 80

