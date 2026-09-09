import json
from pathlib import Path

from lol_intel.crawler.corpus_b import DONE, FAILED, SKIPPED_QUEUE, process_batch
from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.riot.client import RiotNotFound, RiotUnavailable


class Queue:
    def __init__(self, rows):
        self.rows = rows
        self.marked = []

    def claim_pending_corpus(self, corpus, limit):
        assert corpus == "B"
        return self.rows[:limit]

    def mark(self, match_id, status):
        self.marked.append((match_id, status))


class Client:
    def __init__(self, body=None, error=None):
        self.body = body
        self.error = error

    def get(self, **kwargs):
        if self.error:
            raise self.error
        return self.body


class Store:
    def __init__(self):
        self.saved = []

    def laners(self, match_id):
        return {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"}

    def save_timeline(self, rows):
        self.saved.append(rows)


def fixture():
    return json.loads((Path(__file__).parent / "fixtures/timeline_LOW_EUW1_7963243107.json").read_text())


def queued():
    return QueuedMatch("EUW1_7963243107", "euw1", "LOW", "B")


def test_process_batch_fetches_parses_and_marks_done():
    queue, store = Queue([queued()]), Store()
    assert process_batch(Client(fixture()), queue, store, {"euw1": "europe"}) == 1
    assert queue.marked == [(queued().match_id, DONE)]
    assert store.saved


def test_not_found_is_not_retried():
    queue, store = Queue([queued()]), Store()
    assert process_batch(Client(error=RiotNotFound()), queue, store, {"euw1": "europe"}) == 0
    assert queue.marked == [(queued().match_id, SKIPPED_QUEUE)]


def test_unavailable_is_failed():
    queue, store = Queue([queued()]), Store()
    process_batch(Client(error=RiotUnavailable()), queue, store, {"euw1": "europe"})
    assert queue.marked == [(queued().match_id, FAILED)]
