import json
from pathlib import Path

from lol_intel.config import CorpusRegion
from lol_intel.crawler.corpus_b import (
    BAD_REQUEST,
    DONE,
    FAILED,
    NOT_FOUND,
    SKIPPED_ROLES,
    process_batch,
)
from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.riot.client import RiotBadRequest, RiotNotFound, RiotUnavailable

EUW = {"euw1": CorpusRegion(platform="euw1", route="europe")}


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
    assert process_batch(Client(fixture()), queue, store, EUW) == 1
    assert queue.marked == [(queued().match_id, DONE)]
    assert store.saved


def test_not_found_is_permanent_not_a_generic_skip():
    """Must be NOT_FOUND, not SKIPPED_QUEUE -- that name already means
    something else in worker.py (a non-ranked match), and requeue_failed()
    (S2-A) only ever sweeps FAILED, so whatever name a 404 gets here has to
    read unambiguously as "past retention, permanent" to anyone looking at
    the queue, the same way ingest_match()'s NOT_FOUND does."""
    queue, store = Queue([queued()]), Store()
    assert process_batch(Client(error=RiotNotFound()), queue, store, EUW) == 0
    assert queue.marked == [(queued().match_id, NOT_FOUND)]


def test_unavailable_is_failed():
    queue, store = Queue([queued()]), Store()
    process_batch(Client(error=RiotUnavailable()), queue, store, EUW)
    assert queue.marked == [(queued().match_id, FAILED)]


def test_bad_request_is_not_retried():
    """4xx that is our fault. Landing this on FAILED would have
    requeue_failed() retry a bug rather than a transient outage."""
    queue, store = Queue([queued()]), Store()
    process_batch(Client(error=RiotBadRequest()), queue, store, EUW)
    assert queue.marked == [(queued().match_id, BAD_REQUEST)]


def test_a_platform_with_no_configured_region_is_permanent_not_failed():
    """Mirrors run_once()'s NO_REGION handling in worker.py -- this is a
    config-level condition, not a network blip, so retrying it via
    requeue_failed() would spend the whole sweep on rows that can never
    succeed without a redeploy."""
    queue, store = Queue([queued()]), Store()
    process_batch(Client(fixture()), queue, store, {})  # no "euw1" entry
    assert queue.marked == [(queued().match_id, BAD_REQUEST)]


def test_a_non_dict_body_is_retried_not_crashed():
    queue, store = Queue([queued()]), Store()
    process_batch(Client(body=None), queue, store, EUW)
    assert queue.marked == [(queued().match_id, FAILED)]


def test_a_mismatched_laner_count_is_skipped_not_saved():
    """Corpus A's ingest_match() already enforced exactly four laners before
    this match could reach DONE; a different count here means the data
    disagrees with itself, and it must not be silently saved anyway."""

    class BadStore(Store):
        def laners(self, match_id):
            return {1: "TOP", 2: "MIDDLE"}  # only two, not four

    queue, store = Queue([queued()]), BadStore()
    process_batch(Client(fixture()), queue, store, EUW)
    assert queue.marked == [(queued().match_id, SKIPPED_ROLES)]
    assert store.saved == []


def test_process_batch_uses_the_queued_match_id_not_the_payloads():
    """The queued id is what crawl_queue/match/lane_matchup key on. If the
    parser names the rows anything else, every Corpus B row is orphaned and
    laning_end_s never fills -- silently, since the writes all succeed."""
    queue, store = Queue([queued()]), Store()

    assert process_batch(Client(fixture()), queue, store, EUW) == 1

    [saved] = store.saved
    assert saved.match_id == queued().match_id  # "EUW1_7963243107"
    assert all(r.match_id == queued().match_id for r in saved.item_events)


def test_a_timeline_with_null_frames_is_malformed_not_a_crash():
    from lol_intel.crawler.corpus_b import MALFORMED

    broken = fixture()
    broken["info"]["frames"] = None
    queue, store = Queue([queued()]), Store()

    done = process_batch(Client(broken), queue, store, EUW)

    assert queue.marked == [(queued().match_id, MALFORMED)]
    assert store.saved == [] and done == 0
