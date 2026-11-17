"""The counters store can read from a separate corpus database (docs/WORKER_SPLIT.md)."""

from __future__ import annotations

from lol_intel.api import deps


class FakeConn:
    def __init__(self, url):
        self.url = url
        self.closed = False

    def close(self):
        self.closed = True


def test_corpus_connection_opens_only_when_counter_data_is_used(monkeypatch):
    opened = []

    def fake_connect(url, statement_timeout_ms=None):
        conn = FakeConn(url)
        opened.append(conn)
        return conn

    monkeypatch.setattr(deps, "connect", fake_connect)
    provider = deps.pg_store_provider("site-db", corpus_database_url="corpus-db")

    with provider() as session:
        assert [c.url for c in opened] == ["site-db"]
        session.counter_store.serving_patch  # first use opens the corpus link
        assert [c.url for c in opened] == ["site-db", "corpus-db"]
    assert all(c.closed for c in opened)


def test_without_a_corpus_url_one_connection_serves_everything(monkeypatch):
    opened = []
    monkeypatch.setattr(deps, "connect", lambda url, statement_timeout_ms=None: opened.append(url) or FakeConn(url))

    with deps.pg_store_provider("site-db")() as session:
        assert session.counter_store is not None
    assert opened == ["site-db"]
