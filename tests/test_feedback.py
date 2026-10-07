from __future__ import annotations

import warnings

warnings.filterwarnings("ignore")

from lol_intel.api.deps import in_memory_store_provider
from lol_intel.api.rate_limit import PerClientTokenBucket
from lol_intel.db.retention import RETENTION_RULES
from lol_intel.feedback import PgFeedbackStore, Feedback, clean
from lol_intel.riot.clock import FakeClock
from tests.test_api import ScriptedRiotClient
from tests.test_security_fixes import build

GOOD = {"path": "/counters/zed/middle", "message": "Vladimir W negates the Zed ult", "context": "Vladimir vs Zed middle"}


def stored(provider):
    with provider() as session:
        return list(session.feedback_store.items)


def test_a_message_is_stored_with_its_page_and_optional_contact():
    clock = FakeClock(1_700_000_000)
    provider = in_memory_store_provider(clock)
    with build(ScriptedRiotClient(), clock=clock, stores=provider) as http:
        response = http.post("/api/v1/feedback", json={**GOOD, "contact": "me@example.com"})

    assert response.status_code == 204
    assert stored(provider) == [
        Feedback(path="/counters/zed/middle", message="Vladimir W negates the Zed ult", context="Vladimir vs Zed middle", contact="me@example.com")
    ]


def test_a_filled_hidden_field_marks_a_bot_and_nothing_is_stored():
    clock = FakeClock(1_700_000_000)
    provider = in_memory_store_provider(clock)
    with build(ScriptedRiotClient(), clock=clock, stores=provider) as http:
        response = http.post("/api/v1/feedback", json={**GOOD, "website": "http://spam.example"})

    assert response.status_code == 204  # the bot is told it worked
    assert stored(provider) == []


def test_bad_input_is_rejected_before_it_is_stored():
    clock = FakeClock(1_700_000_000)
    provider = in_memory_store_provider(clock)
    bad = [
        {**GOOD, "message": "hi"},
        {**GOOD, "message": "x" * 1001},
        {**GOOD, "path": "https://evil.example/"},
        {**GOOD, "path": "/a b"},
        {**GOOD, "contact": "c" * 101},
        {**GOOD, "message": "\u202e\u0000  \u202e"},
        {"message": "no path given"},
    ]
    with build(ScriptedRiotClient(), clock=clock, stores=provider) as http:
        codes = [http.post("/api/v1/feedback", json=body).status_code for body in bad]

    assert codes == [400] * len(bad)
    assert stored(provider) == []


def test_control_and_direction_characters_are_removed_from_what_is_kept():
    assert clean("  a\u202eb\x00c\x07 d\n e  ", 100) == "abc d\n e"
    assert clean("\u2066\u2069", 10) is None
    assert clean(None, 10) is None
    assert clean("x" * 50, 10) == "x" * 10


def test_one_visitor_cannot_flood_the_form():
    clock = FakeClock(1_700_000_000)
    limiter = PerClientTokenBucket(clock=clock, capacity=3, refill_per_second=0.001)
    provider = in_memory_store_provider(clock)
    with build(ScriptedRiotClient(), clock=clock, stores=provider, feedback_limiter=limiter) as http:
        mine = [http.post("/api/v1/feedback", json=GOOD, headers={"X-Forwarded-For": "1.1.1.1"}).status_code for _ in range(5)]
        other = http.post("/api/v1/feedback", json=GOOD, headers={"X-Forwarded-For": "2.2.2.2"}).status_code

    assert mine == [204, 204, 204, 429, 429]
    assert other == 204
    assert len(stored(provider)) == 4


def test_the_whole_site_has_a_cap_too():
    clock = FakeClock(1_700_000_000)
    provider = in_memory_store_provider(clock)
    with build(ScriptedRiotClient(), clock=clock, stores=provider) as http:
        codes = [http.post("/api/v1/feedback", json=GOOD, headers={"X-Forwarded-For": f"9.9.{n // 250}.{n % 250}"}).status_code for n in range(40)]

    assert codes.count(204) == 30 and codes.count(429) == 10


def test_feedback_is_deleted_after_180_days():
    rule = next(r for r in RETENTION_RULES if r.table == "feedback")

    assert (rule.timestamp_column, rule.days) == ("created_at", 180)


def test_the_postgres_store_writes_one_parameterized_insert():
    calls = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            calls.append((sql, params))

    class Conn:
        def cursor(self):
            return Cursor()

        def commit(self):
            pass

        def rollback(self):
            pass

    PgFeedbackStore(Conn()).record(Feedback(path="/x", message="abc", context=None, contact=None))

    assert len(calls) == 1
    assert calls[0][0].lstrip().upper().startswith("INSERT INTO FEEDBACK")
    assert calls[0][1] == ("/x", None, "abc", None)


# ----------------------------------------------------------- Discord alert --


def test_only_https_discord_webhook_urls_are_accepted():
    from lol_intel.feedback import valid_webhook_url

    assert valid_webhook_url("https://discord.com/api/webhooks/1/abc")
    assert not valid_webhook_url("")
    assert not valid_webhook_url("http://discord.com/api/webhooks/1/abc")
    assert not valid_webhook_url("https://evil.example/api/webhooks/1/abc")
    assert not valid_webhook_url("https://discord.com.evil.example/api/webhooks/1/abc")
    assert not valid_webhook_url("https://user@discord.com/api/webhooks/1/abc")
    assert not valid_webhook_url("https://discord.com/other")


def test_the_alert_cannot_ping_anyone_and_fits_discord():
    from lol_intel.feedback import Feedback, webhook_payload

    body = webhook_payload(Feedback(path="/x", message="@everyone hi\n" + "a" * 5000, contact="me"))

    assert body["allowed_mentions"] == {"parse": []}
    assert len(body["content"]) <= 1900
    assert "> @everyone hi" in body["content"]


def test_a_failing_alert_is_swallowed():
    from lol_intel.feedback import Feedback, make_webhook_notifier

    def boom(url, body):
        raise RuntimeError("down")

    notify = make_webhook_notifier("https://discord.com/api/webhooks/1/abc", post=boom)
    notify(Feedback(path="/x", message="hello"))  # must not raise
    assert make_webhook_notifier("not a url") is None
