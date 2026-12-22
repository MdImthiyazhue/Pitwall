"""Facts Pitwall must not get wrong: points, grids, who finished, which clause a quote belongs to, which source a
citation points at. Each test guards a mistake that was found and fixed."""
from types import SimpleNamespace

import pandas as pd
import pytest

from pitwall import report
from pitwall.agent import agent, passages, rulings, tools
from pitwall.analysis import compare, season
from pitwall.data import catalog, official, session
from pitwall.knowledge import index as kb

RACE = SimpleNamespace(name="Race", is_race=True, year=2026, round=18, gp="United States Grand Prix", key=1, finished=True,
                       label="2026 United States Grand Prix · Race", date_start=pd.Timestamp("2026-10-25 19:00"),
                       date_end=pd.Timestamp("2026-10-25 21:00"))


def test_season_points_include_sprints(monkeypatch):
    t = pd.DataFrame({"code": ["ANT", "RUS", "ANT", "RUS"], "date": pd.to_datetime(["2026-03-07", "2026-03-07", "2026-03-08", "2026-03-08"]),
                      "session": ["Sprint", "Sprint", "Race", "Race"], "points_current": [8, 7, 33, 25]})
    monkeypatch.setattr(season, "_standings_table", lambda year, teams: t)
    assert season.championship_points(2026).to_dict() == {"ANT": 33, "RUS": 25}


def test_unclassified_car_is_not_shown_as_finished(monkeypatch):
    rows = [{"driver_number": 63, "position": 1, "dnf": False, "dns": False, "dsq": False, "number_of_laps": 58},
            {"driver_number": 18, "position": None, "dnf": False, "dns": False, "dsq": False, "number_of_laps": 40},
            {"driver_number": 1, "position": None, "dnf": True, "dns": False, "dsq": False, "number_of_laps": 3}]
    monkeypatch.setattr(session.Session, "_get", lambda self, ep, **k: pd.DataFrame(rows))
    ses = session.Session(RACE)
    ses.__dict__["drivers"] = pd.DataFrame({"driver_number": [63, 18, 1], "code": ["RUS", "STR", "NOR"], "name": "x", "team": "t", "colour": "#fff"})
    assert dict(zip(ses.results["code"], ses.results["status"], strict=True)) == {"RUS": "Finished", "STR": "NC", "NOR": "DNF"}


def test_grid_uses_the_official_start_order(monkeypatch):
    monkeypatch.setattr(official, "_results", lambda ref: [{"number": "63", "grid": "1"}, {"number": "18", "grid": "0"}, {"number": "1", "grid": "2"}])
    assert official.grid(RACE).set_index("driver_number")["grid"].to_dict() == {63: 1.0, 18: 3.0, 1: 2.0}   # pit lane = last
    monkeypatch.setattr(official, "_results", lambda ref: [])
    assert official.grid(RACE).empty                                             # unreachable: the OpenF1 grid is used


@pytest.mark.parametrize("first,second", [("NOR", "RUS"), ("RUS", "NOR")])
def test_a_retired_driver_never_finishes_ahead(monkeypatch, first, second):
    c = pd.DataFrame({"code": ["RUS", "NOR"], "status": ["Finished", "DNF"], "position": [5.0, None], "number_of_laps": [58, 12],
                      "gap_to_leader": [9.5, None], "points": [10, 0], "grid": [3, 1]})
    monkeypatch.setattr(compare.race, "classification", lambda ses: c)
    monkeypatch.setattr(compare, "gaps_to_leader", lambda ses: pd.DataFrame({"code": ["RUS"], "lap": [1], "cross": [RACE.date_start]}))
    monkeypatch.setattr(compare, "clean_race_laps", lambda ses: pd.DataFrame({"code": ["RUS"], "lap_time_s": [90.0]}))
    for fn in ("gaps", "pace", "strategy"):
        monkeypatch.setattr(compare.race, fn, lambda ses, d=None, **k: [])
    empty = pd.DataFrame(columns=["code", "stint", "stop_s", "compound", "lap_start", "lap_end"])
    text = compare.driver_comparison(SimpleNamespace(ref=RACE, stints=empty, pits=empty, overtakes=empty), [first, second])[0]["markdown"]
    assert "RUS finished and NOR did not" in text and "ahead of RUS" not in text


def _clauses(n=6):
    words = ["leaving the track", "unsafe release", "pit lane speed", "formation lap", "parc ferme", "tyre allocation"]
    return [{"id": f"reg:B:B{i}:0", "kind": "regulation", "category": "B", "year": 2026, "ref": f"B{i}", "page": i, "heading": "", "article": "",
             "title": f"2026 F1 Regulations – Art. B{i}", "url": f"https://fia/{i}",
             "text": f"Clause number{i} covers {words[i]} and what drivers must do about the track."} for i in range(n)]


def test_each_quoted_clause_carries_its_own_title(monkeypatch):
    idx = kb.Index(_clauses())
    monkeypatch.setattr(kb, "index", lambda: idx)
    r = rulings.regulations_tool("what must drivers do about the track")
    lines = [ln for ln in r.blocks[0]["markdown"].split("\n") if ln.startswith("- ")]
    assert len(lines) == 3
    for n, line in enumerate(lines, 1):
        art = line.split("Art. B")[1][0]
        assert f"number{art} " in line and line.endswith(f"[{n}]") and r.sources[n - 1]["title"].endswith(f"B{art}")


def test_citations_follow_their_source_when_two_tools_answer(monkeypatch):
    def result(name):
        return tools.ToolResult(f"{name} fact [1]", [{"type": "text", "markdown": f"{name} says so [1]"}], [{"title": name, "url": None, "kind": "article"}])
    monkeypatch.setattr(tools, "call", lambda name, args, question="": result(name))
    monkeypatch.setattr(agent.llm, "generate", lambda contents, system, decl, **k: {"role": "model", "parts": (
        [{"functionCall": {"name": "search_news", "args": {}}}, {"functionCall": {"name": "search_regulations", "args": {}}}] if decl
        else [{"text": "Both agree.\nCHART: none"}])})
    blocks = [e["block"] for e in agent.answer("What do they say?") if e["event"] == "block"]
    assert [b["markdown"] for b in blocks if b["type"] == "text"] == ["search_news says so [1]", "search_regulations says so [2]"]
    assert [s["title"] for s in blocks[-1]["items"]] == ["search_news", "search_regulations"]


def test_item_ids_never_reach_the_reader():
    body, ids, follow = agent._split_tail("The lap chart (b4) and Table b8 show it (chart b2, b3). He won.\nCHART: b4, b8\nFOLLOW-UPS: Why? | How?")
    assert body == "The lap chart and Table show it. He won." and ids == ["b4", "b8"] and follow == ["Why?", "How?"]


def test_internal_errors_are_not_shown_but_reasons_are(monkeypatch):
    def fail(exc):
        def call(*a, **k):
            raise exc
        monkeypatch.setattr(tools, "call", call)
        return agent._run_tool({"name": "x"})[0].summary
    assert "session_name" not in fail(KeyError("session_name"))
    assert "No 2026 Grand Prix matches 'Atlantis'" in fail(LookupError("No 2026 Grand Prix matches 'Atlantis'"))


def test_an_f1_question_is_never_answered_without_a_lookup(monkeypatch):
    from pitwall.engine import nlu
    monkeypatch.setattr(nlu, "roster", lambda year: pd.DataFrame(columns=["code", "name", "first_name", "last_name"]))
    monkeypatch.setattr(catalog, "match_gp", lambda text, year: None)
    assert [c["name"] for c in agent._ensure_lookup("Who owns Formula One?", [])] == ["search_f1_knowledge", "search_news"]
    assert agent._ensure_lookup("hello there", []) == []
    planned = [{"name": "session_results", "args": {}}]
    assert agent._ensure_lookup("Who won?", planned) is planned


def test_reports_list_their_sources_and_survive_script_tags():
    doc = report.build("T", [{"type": "chart", "title": "c", "figure": {"data": [{"name": "</script><b>x"}], "layout": {}}},
                             {"type": "sources", "items": [{"n": 1, "title": "FIA rule", "url": "https://fia.com/a"}, {"n": 2, "title": "Pitwall analysis", "url": None}]}])
    assert "</script><b>x" not in doc and "<a href='https://fia.com/a'>FIA rule</a>" in doc and "Pitwall analysis" in doc


def test_seasons_before_the_timing_data_say_so(monkeypatch):
    monkeypatch.setattr(catalog, "completed", lambda year: pd.DataFrame())
    with pytest.raises(LookupError, match="starts in 2023"):
        catalog.find(2021)


def test_visitors_cannot_dodge_limits_with_a_forged_address():
    from pitwall import api
    req = SimpleNamespace(headers={"x-forwarded-for": "1.2.3.4"}, client=SimpleNamespace(host="9.9.9.9"))
    assert api.client_ip(req) == "9.9.9.9"


def test_any_assistant_failure_still_gets_an_answer(monkeypatch):
    from pitwall import api

    def broken(*a, **k):
        yield {"event": "answer_delta", "text": "half a sen"}
        raise RuntimeError("secret internals")
    monkeypatch.setattr(api.llm, "available", lambda: True)
    monkeypatch.setattr(api, "_ai_allowed", lambda request: (True, ""))
    monkeypatch.setattr(api.agent, "answer", broken)
    monkeypatch.setattr(api.engine, "answer", lambda *a, **k: iter([{"event": "block", "block": {"type": "text", "markdown": "built-in"}}, {"event": "done", "query": None}]))
    events = list(api._chat_events(api.ChatIn(message="Who won?"), None))
    assert {"event": "answer_reset"} in events and events[-1]["event"] == "done" and "secret" not in str(events)


def test_opening_line_answers_who_is_questions(monkeypatch):
    chunks = [{"id": "wiki:Lando Norris:Introduction:0", "kind": "wiki", "category": "people", "heading": "Introduction", "title": "Lando Norris – Introduction",
               "url": "u", "text": "Lando Norris is a British racing driver. He drives for McLaren."},
              {"id": "wiki:Lando Norris:Early life:0", "kind": "wiki", "category": "people", "heading": "Early life", "title": "Lando Norris – Early life",
               "url": "u", "text": "Norris was named Lando Norris by his mother in Bristol."}]
    monkeypatch.setattr(kb, "index", lambda idx=kb.Index(chunks): idx)
    assert passages.best_sentence([(1.0, chunks[1])], "Who is Lando Norris?") == (1, "Lando Norris is a British racing driver.")
