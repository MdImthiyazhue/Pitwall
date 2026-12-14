"""Offline tests for the knowledge base (regulations, stewards' decisions, search) and the agent loop."""
import json

import pytest

from pitwall.agent import agent, tools
from pitwall.knowledge import index as kb
from pitwall.knowledge import regulations, stewards

DECISION = """2026 ABU DHABI GRAND PRIX
04 - 06 December 2026
From The Stewards
To The Team Manager,
Oracle Red Bull Racing
Document 51
Date 06 December 2026
Time 18:07
The Stewards, having received a report from the Race Director, have considered the following
matter and determine the following:
No / Driver 6 - Isack Hadjar
Competitor Oracle Red Bull Racing
Time 17:39
Session Race
Fact Car 6 left the track at turn 7 and allegedly gained a lasting advantage
Infringement Alleged breach of Article B1.8.6 of the FIA F1 Regulations.
Decision No further action.
Reason The Stewards reviewed video evidence.
Car 6, when defending position against Car 63, left the track and retained position.
However within one lap Car 6 gave the position back, therefore no further action was
deemed to be necessary.
Competitors are reminded that they have the right to appeal certain decisions of the
Stewards, in accordance with Article 15 of the FIA International Sporting Code and
Chapter 5 of the FIA Judicial and Disciplinary Rules, within the applicable time limits.
Garry Connelly Mathieu Remmerie
Vitantonio Liuzzi Mohammed Al Hashmi"""


def test_decision_fields_are_parsed():
    meta = {"year": 2026, "event": "Abu Dhabi Grand Prix", "url": "https://x/doc.pdf",
            "file": "2026_abu_dhabi_grand_prix_-_decision_-_car_6_-_alleged_leaving_the_track.pdf"}
    r = stewards.parse_text(DECISION, meta)
    assert (r["car"], r["driver"], r["competitor"], r["session"]) == (6, "Isack Hadjar", "Oracle Red Bull Racing", "Race")
    assert r["decision"] == "No further action."
    assert r["reason"].endswith("deemed to be necessary.")          # footer and signatures stripped
    assert r["penalties"] == ["no further action"]
    assert r["articles"] == ["B1.8.6"]                             # the appeal footer's ISC 15 is not cited
    assert r["kind"] == "decision" and r["document"] == 51


@pytest.mark.parametrize("decision,expected", [
    ("5 second time penalty and 1 penalty point (total of 3 points in the 12-month period)", ["5s time penalty", "1 penalty point"]),
    ("Drop of 10 grid positions at the driver's next race.", ["10-place grid drop"]),
    ("Reprimand (driving).", ["reprimand"]),
    ("A fine of €5,000.", ["fine €5,000"]),
    ("Disqualification from the Qualifying session.", ["disqualification"]),
    ("Drive-through penalty.", ["drive-through"]),
])
def test_penalties_are_classified(decision, expected):
    assert stewards.classify_penalty(decision) == expected


def test_regulation_page_cleaning_and_contents_detection():
    page = ("SECTION B: SPORTING REGULATIONS\n\n0\n\nB\n\nB12\n2026 Formula 1 Regulations - Section B [Sporting]\n"
            "©2026 Fédération Internationale de l’Automobile\n01 October 2026\nIssue 09\nB1.8.6 Drivers must use the track.")
    assert regulations._clean_page(page) == ["B1.8.6 Drivers must use the track."]
    toc = ["ARTICLE B1: ORGANISATION OF A COMPETITION 4", "B1.1 General Principles & Provisions 4", "B1.2 FIA Delegates 4"]
    assert regulations._is_contents(toc)
    assert len(regulations._split("A sentence. " * 400, 500)) > 5


@pytest.fixture()
def small_index(monkeypatch):
    chunks = [
        {"id": "r1", "kind": "regulation", "category": "B", "year": 2026, "ref": "B1.8.6", "title": "Sporting – Art. B1.8.6 (Driving)",
         "heading": "B1.8 Driving", "article": "", "text": "Drivers must use the track at all times and may not leave the track "
         "without a justifiable reason. Any driver leaving the track may rejoin, however, this may only be done when it is safe "
         "and without gaining any lasting advantage.", "url": "https://fia/b.pdf#page=12", "page": 12},
        {"id": "r2", "kind": "regulation", "category": "D", "year": 2026, "ref": "D2.1", "title": "Financial – Art. D2.1 (Cost Cap)",
         "heading": "D2.1 Cost Cap", "article": "", "text": "The Cost Cap for each Full Year Reporting Period shall be USD 215 million.",
         "url": "https://fia/d.pdf#page=5", "page": 5},
        {"id": "s1", "kind": "stewards", "category": "decision", "year": 2026, "ref": "Doc 51", "title": "2026 Abu Dhabi – stewards: "
         "Decision – car 6 – alleged leaving the track (Car 6, Isack Hadjar)", "heading": "", "article": "",
         "text": "Fact: Car 6 left the track and allegedly gained a lasting advantage. Decision: No further action.",
         "url": "https://x/doc.pdf", "page": 1, "meta": {"driver": "Isack Hadjar", "event": "Abu Dhabi Grand Prix"}},
        {"id": "w1", "kind": "wiki", "category": "business", "year": None, "ref": "", "title": "Formula One Group – Introduction",
         "heading": "Introduction", "article": "", "text": "The Formula One Group is owned by Liberty Media.", "url": "https://w/F1G", "page": None},
    ]
    idx = kb.Index(chunks)
    dec = [{"year": 2026, "event": "Abu Dhabi Grand Prix", "url": "https://x/doc.pdf", "title": "Decision – car 6", "document": 51,
            "car": 6, "driver": "Isack Hadjar", "competitor": "Oracle Red Bull Racing", "session": "Race",
            "fact": "Car 6 left the track", "infringement": "Alleged breach of Article B1.8.6", "decision": "No further action.",
            "reason": "Gave the position back within one lap.", "penalties": ["no further action"], "articles": ["B1.8.6"],
            "kind": "decision", "body": ""}]
    monkeypatch.setattr(kb, "index", lambda: idx)
    monkeypatch.setattr(kb, "decisions", lambda: dec)
    return idx


def test_search_uses_f1_synonyms_and_filters(small_index):
    top = small_index.search("what are the track limits rules", k=1, kinds=["regulation"])
    assert top[0][1]["ref"] == "B1.8.6"                              # "track limits" -> "leaving the track"
    assert small_index.search("budget cap", k=1)[0][1]["ref"] == "D2.1"
    assert small_index.search("B1.8.6", k=1)[0][1]["id"] == "r1"
    assert small_index.search("left the track", kinds=["stewards"], driver="Hadjar")[0][1]["id"] == "s1"
    assert small_index.search("left the track", kinds=["stewards"], driver="Norris") == []


def test_tools_cite_their_sources(small_index):
    r = tools.regulations_tool("leaving the track advantage")
    assert r.sources[0]["url"].endswith("#page=12") and "[1]" in r.summary
    s = tools.stewards_tool("left the track", driver="Hadjar")
    assert "No further action" in s.summary and s.blocks[0]["type"] == "table"
    k = tools.knowledge_tool("who owns formula one")
    assert "Liberty Media" in k.summary


def test_agent_loop_runs_tools_and_renumbers_citations(small_index, monkeypatch):
    """A simulated model: first asks for two searches, then writes the answer citing both results."""
    calls = []

    def fake_generate(contents, system, tool_decls, temperature=0.3, on_text=None, allow_tools=True):
        calls.append(contents)
        if len(calls) == 1:
            return {"role": "model", "parts": [
                {"functionCall": {"name": "search_regulations", "args": {"query": "leaving the track"}}},
                {"functionCall": {"name": "search_stewards_decisions", "args": {"query": "left the track", "driver": "Hadjar"}}}]}
        returned = json.dumps(contents[-1])
        assert "[1]" in returned and "[2]" in returned                # stewards results were shifted past the rule's [1]
        return {"role": "model", "parts": [{"text": "Hadjar gave the place back, so no action [2], as B1.8.6 allows [1].\n"
                                                     "FOLLOW-UPS: What is B1.8.6? | Other track-limit cases? | Who won?"}]}

    monkeypatch.setattr(agent.llm, "generate", fake_generate)
    events = list(agent.answer("Why was Hadjar not penalised in Abu Dhabi?"))
    kinds = [e["event"] for e in events]
    assert kinds.count("tool") == 4                                 # running + done for each tool
    ans = next(e for e in events if e["event"] == "answer")["markdown"]
    assert "FOLLOW-UPS" not in ans and "[2]" in ans
    src = next(e for e in events if e["event"] == "block" and e["block"]["type"] == "sources")["block"]["items"]
    assert [s["n"] for s in src] == [1, 2] and all(s["cited"] for s in src)
    assert next(e for e in events if e["event"] == "suggestions")["items"][0] == "What is B1.8.6?"
    assert events[-1]["event"] == "done"


def test_agent_reports_tool_errors_to_the_model(monkeypatch, small_index):
    seen = []

    def fake_generate(contents, system, tool_decls, temperature=0.3, on_text=None, allow_tools=True):
        seen.append(contents[-1])
        if len(seen) == 1:
            return {"role": "model", "parts": [{"functionCall": {"name": "session_results", "args": {"grand_prix": "Atlantis"}}}]}
        return {"role": "model", "parts": [{"text": "There is no such Grand Prix."}]}

    monkeypatch.setattr(agent.llm, "generate", fake_generate)
    monkeypatch.setattr(tools, "_session", lambda *a, **k: (_ for _ in ()).throw(LookupError("No 2026 Grand Prix matches 'Atlantis'")))
    events = list(agent.answer("Who won in Atlantis?"))
    assert any(e["event"] == "tool" and e["state"] == "error" for e in events)
    assert "Atlantis" in json.dumps(seen[-1])
    assert next(e for e in events if e["event"] == "answer")["markdown"] == "There is no such Grand Prix."
