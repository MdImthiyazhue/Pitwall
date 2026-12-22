"""Offline tests for the knowledge base (regulations, stewards' decisions, search) and the agent loop."""

import pytest

from pitwall.agent import agent, passages, rulings, tools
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
    r = rulings.regulations_tool("leaving the track advantage")
    assert r.sources[0]["url"].endswith("#page=12") and "[1]" in r.summary
    s = rulings.stewards_tool("left the track", driver="Hadjar")
    assert "No further action" in s.summary
    assert s.blocks[0]["type"] == "text" and "[1]" in s.blocks[0]["markdown"] and s.blocks[1]["type"] == "table"
    k = passages.knowledge_tool("who owns formula one")
    assert "Liberty Media" in k.summary
    assert "**Most relevant passage:** “The Formula One Group is owned by Liberty Media.”" in k.blocks[0]["markdown"]


def _fake_llm(plan_calls, written):
    """Plan call returns tool calls; the writing call (no tools offered) returns the written answer."""
    def gen(contents, system, tool_decls, temperature=0.3, on_text=None, allow_tools=True):
        if tool_decls:
            return {"role": "model", "parts": [{"functionCall": c} for c in plan_calls]}
        if on_text:
            on_text(written)
        return {"role": "model", "parts": [{"text": written}]}
    return gen


def test_written_answer_keeps_only_numbers_pitwall_produced(small_index, monkeypatch):
    written = ("Hadjar left the track but gave the place back, so the stewards took no further action. "
               "This happened on lap 41 of the race. "                      # 41 is not in Pitwall's results
               "Drivers may rejoin only without gaining a lasting advantage.\n"
               "CHART: b2\nFOLLOW-UPS: What is B1.8.6? | Other cases? | Who won?")
    monkeypatch.setattr(agent.llm, "generate", _fake_llm(
        [{"name": "search_stewards_decisions", "args": {"query": "left the track", "driver": "Hadjar"}}], written))
    events = list(agent.answer("Why was Hadjar not penalised in Abu Dhabi?"))
    final = next(e for e in events if e["event"] == "answer")["markdown"]
    assert "lap 41" not in final and "no further action" in final and "lasting advantage" in final
    assert "CHART" not in "".join(e.get("text", "") for e in events if e["event"] == "answer_delta")
    shown = [e["block"] for e in events if e["event"] == "block" and not e["block"].get("optional")]
    assert [b["type"] for b in shown] == ["table", "sources"]               # the writer's chosen item (b2)
    assert next(e for e in events if e["event"] == "suggestions")["items"][0] == "What is B1.8.6?"


def test_mostly_invented_answer_falls_back_to_pitwall_text(small_index, monkeypatch):
    written = "The cost cap is 500 million. It rose by 12 per cent in 2024. Teams pay 30 million in fines.\nCHART: none"
    monkeypatch.setattr(agent.llm, "generate", _fake_llm([{"name": "search_regulations", "args": {"query": "cost cap"}}], written))
    final = next(e for e in agent.answer("What is the cost cap?") if e["event"] == "answer")["markdown"]
    assert "500 million" not in final and "215 million" in final            # Pitwall's own clause text instead


def test_tool_errors_are_reported_not_invented(monkeypatch, small_index):
    monkeypatch.setattr(agent.llm, "generate", _fake_llm([{"name": "session_results", "args": {"grand_prix": "Atlantis"}}],
                                                         "I could not find a Grand Prix called Atlantis.\nCHART: none"))
    monkeypatch.setattr(tools, "resolve_session", lambda *a, **k: (_ for _ in ()).throw(LookupError("No 2026 Grand Prix matches 'Atlantis'")))
    events = list(agent.answer("Who won in Atlantis?"))
    assert any(e["event"] == "tool" and e["state"] == "error" for e in events)
    assert "Atlantis" in next(e for e in events if e["event"] == "answer")["markdown"]


def test_verify_tolerates_rounding_and_lap_times():
    text, kept, dropped = agent.verify("He won by 3.9 s. His best lap was 1:21.786. He started 22nd.", "gap 3.857 best 1:21.786 grid 19")
    assert "3.9" in text and "1:21.786" in text and "22nd" not in text and (kept, dropped) == (2, 1)


@pytest.mark.parametrize("question,fmt", [
    ("Who won the last race?", "short_fact"), ("Why did Russell lose to Antonelli?", "explanation"),
    ("Compare Norris and Verstappen in Japan", "comparison"), ("Show me the tyre strategy chart", "visual"),
    ("Give me a full report on Monza", "full_report"),
])
def test_answer_format_follows_the_question(question, fmt):
    from pitwall import present
    assert present.guess_format(question) == fmt


def test_arrange_offers_what_the_question_does_not_need():
    from pitwall import present
    blocks = [{"type": "text", "markdown": "x"}, {"type": "kpis", "items": []}, {"type": "chart", "title": "A"},
              {"type": "chart", "title": "B"}, {"type": "table", "title": "T", "columns": [], "rows": []}]
    short = present.arrange(blocks, "short_fact")
    assert [b["optional"] for b in short] == [False, False, True, True, True]
    expl = present.arrange(blocks, "explanation")
    assert [b["optional"] for b in expl] == [False, False, False, True, True]
    assert not any(b["optional"] for b in present.arrange(blocks, "visual"))


INFOBOX = """{{Infobox Formula One constructor
| Constructor_name          = {{Flagicon|ITA}} Ferrari
| Base                      = [[Maranello]], Modena, Italy
| Founders                  = [[Enzo Ferrari]]
| Principal                 = [[Benedetto Vigna]] (''interim'')<ref name="v">{{cite web |title=Vasseur resigns as Ferrari team boss |url=https://www.bbc.com/sport/formula1/x |publisher=BBC |date=14 December 2026}}</ref><br>[[Jérôme d'Ambrosio]] (deputy)
| 2026 Drivers              = 16. {{Flagicon|MON}} [[Charles Leclerc]]<br />44. {{Flagicon|GBR}} [[Lewis Hamilton|Hamilton]]
| Website                   = {{URL|https://ferrari.com/formula1}}
}}
'''Scuderia Ferrari''' is the racing division..."""


def test_infobox_fields_are_clean_and_keep_their_references():
    from pitwall.knowledge import facts
    f = facts.infobox(INFOBOX)
    assert f["principal"]["value"] == "Benedetto Vigna (interim); Jérôme d'Ambrosio (deputy)"
    assert f["principal"]["refs"][0] == {"title": "Vasseur resigns as Ferrari team boss", "url": "https://www.bbc.com/sport/formula1/x",
                                         "date": "14 December 2026", "publisher": "BBC"}
    assert f["2026 drivers"]["value"] == "16. Charles Leclerc; 44. Hamilton"
    assert f["base"]["value"] == "Maranello, Modena, Italy" and "website" not in f


def test_fact_lookup_answers_from_the_infobox(monkeypatch):
    from pitwall.knowledge import facts
    rows = [{"title": "Scuderia Ferrari", "url": "https://w/SF", "fetched": "14 Dec 2026", "category": "teams",
             "fields": facts.infobox(INFOBOX)},
            {"title": "Formula One Group", "url": "https://w/F1G", "fetched": "14 Dec 2026", "category": "business",
             "fields": {"owner": {"value": "Liberty Media", "refs": []}}}]
    monkeypatch.setattr(facts, "_facts", lambda: rows)
    f, hits = facts.lookup("Who is the team principal of Ferrari?")
    assert f["title"] == "Scuderia Ferrari" and hits[0][1]["value"].startswith("Benedetto Vigna")
    f, hits = facts.lookup("Who owns Formula One?")
    assert f["title"] == "Formula One Group" and hits[0][1]["value"] == "Liberty Media"
    lines, src = passages.fact_answer("Who is the team principal of Ferrari?", 0)
    assert "Benedetto Vigna" in lines[1] and "[1][2]" in lines[1] and src[1]["url"] == "https://www.bbc.com/sport/formula1/x"


def test_telemetry_request_always_gets_its_chart():
    q = "Show the telemetry of the lap where Norris got his penalty in Abu Dhabi, highlight the turn"
    calls = agent._ensure_chart(q, [{"name": "session_incidents", "args": {"grand_prix": "Abu Dhabi", "driver": "NOR"}}])
    assert calls[0] == {"name": "incident_telemetry", "args": {"driver": "NOR", "grand_prix": "Abu Dhabi"}}
    planned = [{"name": "telemetry_comparison", "args": {"drivers": ["NOR", "RUS"]}}]
    assert agent._ensure_chart(q, planned) == planned                      # already planned: left alone
    assert agent._ensure_chart("Who won in Abu Dhabi?", []) == []


def test_verify_ignores_format_scaffolding_and_the_users_own_numbers():
    ev = "RUS P4, NOR P5, 4.3 s ahead"
    thread = "1/4 Russell beat Norris to P4.\n2/4 The gap was 4.3 s.\n3/4 Norris was 9.9 s faster."
    text, kept, dropped = agent.verify(thread, ev, "Make a 4 tweet thread")
    assert "1/4" in text and "2/4" in text and "9.9" not in text and dropped == 1
    script = "**0:00-0:10** Russell took P4.\n**0:10-0:20** He was 4.3 s ahead."
    assert agent.verify(script, ev, "30-second script")[2] == 0
