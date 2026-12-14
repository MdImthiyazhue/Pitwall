"""Race data is re-checked until the race has settled, fetched once more after that, then kept."""
import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from pitwall.data import freshness, store


@pytest.fixture
def fake_openf1(tmp_path, monkeypatch):
    real = store._cache_path
    monkeypatch.setattr(store, "_cache_path", lambda e, params: tmp_path / real(e, params).relative_to(store.SETTINGS.data_dir))
    calls = []
    answers = {"value": [{"position": 5}]}

    def fetch(endpoint, params):
        calls.append(endpoint)
        return answers["value"]
    monkeypatch.setattr(store, "_fetch", fetch)
    return calls, answers


def _age(endpoint, seconds, **params):
    path = store._cache_path(endpoint, params)
    t = time.time() - seconds
    os.utime(path, (t, t))


def test_unsettled_race_is_rechecked_then_kept_after_settling(fake_openf1):
    calls, answers = fake_openf1
    store.get("session_result", ttl_s=freshness.RECHECK_S, session_key=1)
    store.get("session_result", ttl_s=freshness.RECHECK_S, session_key=1)
    assert len(calls) == 1                                   # within the re-check interval: cached
    _age("session_result", freshness.RECHECK_S + 5, session_key=1)
    answers["value"] = [{"position": 4}]                     # a post-race penalty changed the result
    assert store.get("session_result", ttl_s=freshness.RECHECK_S, session_key=1) == [{"position": 4}]
    # settled since the copy was written: fetched once more, then final
    settled_at = time.time() - 60
    _age("session_result", 120, session_key=1)
    store.get("session_result", final_after=settled_at, session_key=1)
    store.get("session_result", final_after=settled_at, session_key=1)
    assert len(calls) == 3


def test_empty_answer_is_asked_again_unless_final(fake_openf1):
    calls, answers = fake_openf1
    answers["value"] = []
    store.get("starting_grid", session_key=2)
    store.get("starting_grid", session_key=2)
    assert len(calls) == 1                                   # just asked: not hammered
    _age("starting_grid", freshness.EMPTY_S + 5, session_key=2)
    answers["value"] = [{"position": 1}]
    assert store.get("starting_grid", session_key=2) == [{"position": 1}]
    answers["value"] = []
    store.get("overtakes", final_after=time.time() - 3600, session_key=3)   # written after settling: final
    _age("overtakes", freshness.EMPTY_S + 5, session_key=3)
    store.get("overtakes", final_after=time.time() - 3 * 3600, session_key=3)
    assert calls.count("overtakes") == 1


def test_policy_follows_the_race_clock():
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    live = SimpleNamespace(finished=False, date_end=now)
    fresh = SimpleNamespace(finished=True, date_end=now - pd.Timedelta(hours=5))
    old = SimpleNamespace(finished=True, date_end=now - pd.Timedelta(days=10))
    assert freshness.policy(live) == (freshness.LIVE_S, None)
    assert freshness.policy(fresh) == (freshness.RECHECK_S, None)
    ttl, final_after = freshness.policy(old)
    assert ttl is None and final_after == pytest.approx(freshness.settles_at(old))
    assert freshness.is_current(time.time(), fresh) and not freshness.is_current(time.time() - 3 * 3600, fresh)
    assert not freshness.is_current(final_after - 10, old) and freshness.is_current(final_after + 10, old)


def test_knowledge_refresh_runs_at_each_checkpoint_once(monkeypatch):
    from pitwall.knowledge import refresh
    end = pd.Timestamp("2026-12-06 15:00")
    races = pd.DataFrame({"session_name": ["Race"], "date_end": [end]})
    monkeypatch.setattr(refresh.catalog, "completed", lambda year: races)
    assert refresh.due(end + pd.Timedelta(hours=1), {}) is None                 # too early
    first = refresh.due(end + pd.Timedelta(hours=4), {})
    assert first == end + pd.Timedelta(hours=3)
    assert refresh.due(end + pd.Timedelta(hours=5), {"last_run": str(end + pd.Timedelta(hours=4))}) is None
    assert refresh.due(end + pd.Timedelta(hours=30), {"last_run": str(end + pd.Timedelta(hours=4))}) == end + pd.Timedelta(hours=24)
    assert refresh.due(end + pd.Timedelta(days=5), {"last_run": str(end + pd.Timedelta(hours=30))}) == end + freshness.SETTLE
    assert refresh.due(end + pd.Timedelta(days=20), {"last_run": str(end + pd.Timedelta(hours=30))}) is None   # long past


def test_rebuild_keeps_indexed_decisions_whose_pdf_is_absent(tmp_path, monkeypatch):
    import json
    from pitwall.knowledge import ingest
    monkeypatch.setattr(ingest, "kb_dir", lambda: tmp_path)
    url = "https://www.fia.com/x/2026_abu_dhabi_-_decision_-_car_1.pdf"
    (tmp_path / "decisions.jsonl").write_text(json.dumps({"url": url, "year": 2026, "kind": "decision"}), encoding="utf-8")
    old = [{"id": "stw:2026:a:0", "kind": "stewards", "url": url, "text": "Car 1 left the track"},
           {"id": "reg:A:A1:0", "kind": "regulation", "text": "The FIA is responsible"}]
    monkeypatch.setattr(ingest, "load_manifest", lambda: {url: {"path": str(tmp_path / "missing.pdf"), "file": "x.pdf"}})
    chunks, records = ingest.build_stewards(old)
    assert records[0]["url"] == url and chunks == [old[0]]
    monkeypatch.setattr(ingest, "REGULATIONS", [{"id": "A", "url": "https://offline.invalid/a.pdf", "title": "A"}])
    monkeypatch.setattr(ingest.fetch, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert ingest.build_regulations(old) == [old[1]]
