"""Questions the saved knowledge base cannot answer: live Wikipedia lookup and the news archive (no network)."""
import json

from pitwall import news
from pitwall.agent import passages
from pitwall.knowledge import live, wiki

LAMBIASE = {"title": "Gianpiero Lambiase", "url": "https://en.wikipedia.org/wiki/Gianpiero_Lambiase", "fetched": "15 Dec 2026",
            "text": "Gianpiero Lambiase is a British and Italian engineer and motorsport executive. He has worked at Red Bull "
                    "since 2015 and was race engineer to Max Verstappen.\n\n== Career ==\nHe remained as Verstappen's race "
                    "engineer until the end of 2026. In the interim, Tom Hart substituted for Lambiase for the United States, "
                    "São Paulo, and Las Vegas Grands Prix before becoming Verstappen's engineer full-time from 2027. Lambiase "
                    "will join McLaren as chief racing officer after a period of gardening leave."}


def _sample_index():
    """A small stand-in for the saved knowledge base, so word rarity is realistic without this machine's data:
    race, driver names and years are everywhere; 'engineer' is rare."""
    from pitwall.knowledge.index import Index
    filler = [f"Max Verstappen won the {y} race for Red Bull after a strong start." for y in range(2016, 2028)]
    filler += [f"The {y} season had {n} races and Verstappen raced in all of them." for y, n in ((2026, 24), (2027, 24))]
    filler += ["Lando Norris's race engineer Will Joseph celebrated the win."]
    return Index([{"kind": "wiki", "title": f"Season {i}", "text": t} for i, t in enumerate(filler)])


def test_live_lookup_finds_people_outside_the_saved_articles(monkeypatch, tmp_path):
    from pitwall.knowledge import index as kb
    monkeypatch.setattr(kb, "index", _sample_index)              # tests never depend on downloaded data
    monkeypatch.setattr(wiki, "search", lambda q, limit=5, max_age_s=86400: [
        {"title": "Gianpiero Lambiase", "snippet": "race engineer for Red Bull Racing in Formula One"},
        {"title": "Hart (surname)", "snippet": "a list of people with the surname"}])       # not F1: ignored
    monkeypatch.setattr(wiki, "article_fresh", lambda t, max_age_s=86400: LAMBIASE if t == "Gianpiero Lambiase" else None)
    monkeypatch.setattr(live, "_discovered_path", lambda: tmp_path / "discovered.json")
    fresh = live.lookup("Max Verstappen race engineer 2027", "Who will be Max's race engineer in 2027?", set())
    assert fresh and all(c["title"].startswith("Gianpiero Lambiase") for c in fresh)
    assert "Gianpiero Lambiase" in json.loads((tmp_path / "discovered.json").read_text(encoding="utf-8"))
    unrelated = [(5.0, {"kind": "wiki", "title": "Max Verstappen – Sportscar racing", "url": "", "text":
                        "Max Verstappen announced he would race at the 2027 24 Hours of Daytona in a Mercedes GT3."})]
    ranked = live.rank("Max Verstappen race engineer 2027", unrelated, fresh, 3)
    assert "Tom Hart" in ranked[0][1]["text"]                                  # the answer outranks the Daytona passage
    i, lead = passages.best_sentence(ranked, "Who will be the race engineer for Max Verstappen in 2027?")
    assert "Tom Hart" in lead


def test_saved_passage_counts_only_when_it_is_about_the_subject():
    race_report = {"title": "2026 Abu Dhabi Grand Prix – Post-race", "text": "It was the final race with Gianpiero Lambiase at Red Bull."}
    own_article = {"title": "Gianpiero Lambiase – Career", "text": "Gianpiero Lambiase joined Red Bull in 2015."}
    assert not passages.covers(race_report, "Gianpiero Lambiase Red Bull")
    assert passages.covers(own_article, "Gianpiero Lambiase Red Bull")


def test_news_archive_keeps_headlines_and_finds_announcements(monkeypatch, tmp_path):
    monkeypatch.setattr(news, "_archive_path", lambda: tmp_path / "news_archive.jsonl")
    monkeypatch.setattr(news, "stories", lambda force=False: [])
    item = lambda src, title, day: {"source": src, "title": title, "url": f"https://{src}.example/{day}?utm=x",
                                    "summary": title + ". More details in the article.", "published": f"2026-10-{day}T10:00:00+00:00", "dated": True}
    news._archive([item("Autosport", "Red Bull names Tom Hart as Verstappen's new race engineer", "14"),
                   item("PlanetF1", "Red Bull names Tom Hart as Max Verstappen's new race engineer", "14"),
                   item("BBC", "Ferrari unveil new livery for 2027", "15")])
    news._archive([item("Autosport", "Red Bull names Tom Hart as Verstappen's new race engineer", "14")])   # seen: not added twice
    assert len(news.archive()) == 3
    found = news.search("Verstappen race engineer", k=3)
    assert found[0]["title"].startswith("Red Bull names Tom Hart") and found[0]["also"]                # merged across outlets
    assert all("Ferrari" not in f["title"] for f in found[:1])


def test_where_is_he_going_is_not_a_question_about_a_teams_base():
    from pitwall.knowledge import facts
    found = facts.lookup("Who is replacing Lambiase at Red Bull and where is he going?")
    assert not found or "base" not in dict(found[1])


def test_undated_stories_never_pose_as_fresh_news(monkeypatch, tmp_path):
    """Formula1.com gives no dates. After a gap (server off, first run) a new item could be days old."""
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(news, "SETTINGS", type("S", (), {"data_dir": tmp_path})())
    now = datetime.now(timezone.utc)
    fresh = lambda url: {"source": "Formula1.com", "title": f"Story {url}", "url": url, "summary": "", "image": None,
                         "published": now.isoformat(), "dated": False}
    a = [fresh("a")]
    news._first_seen(a)                                                         # first run: age unknown
    assert a[0]["approx"]
    b = [fresh("a"), fresh("b")]
    news._first_seen(b)                                                         # watched since: b really is new
    assert b[0]["approx"] and not b[1]["approx"]
    seen = json.loads((tmp_path / "news_seen.json").read_text(encoding="utf-8"))
    seen["_checked"] = (now - timedelta(days=7)).isoformat()
    (tmp_path / "news_seen.json").write_text(json.dumps(seen), encoding="utf-8")
    c = [fresh("c")]
    news._first_seen(c)                                                         # a week offline: unknown again
    assert c[0]["approx"]
    dated = {**fresh("d"), "source": "BBC Sport", "title": "Ferrari sign a new driver today", "dated": True, "approx": False}
    monkeypatch.setattr(news, "stories", lambda force=False: news._cluster([*c, dated]))
    feed = news.feed()
    assert [s["url"] for d in feed["days"] for s in d["stories"]] == ["d"] and [s["url"] for s in feed["undated"]] == ["c"]
