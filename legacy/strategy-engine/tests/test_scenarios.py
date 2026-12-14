import pytest
from fastapi.testclient import TestClient
from pitwall.api import app
from pitwall.config import DEFAULT_PRIORS
from pitwall.scenarios import scenario_table
from pitwall.service import context
from pitwall.synthetic import make_race


def table(**kw):
    df = make_race(seed=5, **kw)
    return scenario_table(context(df, DEFAULT_PRIORS, "D3", 15), DEFAULT_PRIORS, n=1500)


def test_world_probabilities_sum_to_one():
    t = table(); assert abs(sum(w["p"] for w in t["worlds"]) - 1) < 1e-6


def test_structure_and_bounds():
    t = table()
    assert t["recommend"] in ("pit", "stay") and t["most_probable"]["event"] == "clear"
    for w in t["worlds"]:
        for a in ("pit", "stay"):
            if w[a]: assert 0 <= w[a]["p_ahead"] <= 1


def test_red_flag_makes_pitting_free():
    t = table(); red = next(w for w in t["worlds"] if w["event"] == "red_flag")
    assert red["pit"]["margin_s"] >= red["stay"]["margin_s"] - 1.0


def test_api_demo_endpoints():
    c = TestClient(app); q = "year=2025&gp=X&driver=D3&lap=15&demo=true"
    for ep in ("scenarios", "board", "map", "telemetry", "weather", "compare", "feed", "gaps"):
        r = c.get(f"/api/{ep}?{q}"); assert r.status_code == 200, (ep, r.text)
    assert c.get("/api/scenarios?" + q).json()["worlds"]
