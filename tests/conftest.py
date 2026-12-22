import os

import pytest
import requests

os.environ.setdefault("PITWALL_AUTO_REFRESH", "0")      # no background knowledge refresh during tests


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Tests never reach the network: one that needs a download fails here instead of passing on one machine only.

    The two downloaders retry with long pauses, so they are answered directly as "unreachable".
    """
    from pitwall.data import store
    from pitwall.knowledge import fetch

    def refuse(*a, **k):
        raise requests.ConnectionError("tests are offline")
    monkeypatch.setattr(requests.sessions.Session, "request", refuse)
    monkeypatch.setattr(store, "_fetch", lambda endpoint, params: None)
    monkeypatch.setattr(fetch, "_download", refuse)
