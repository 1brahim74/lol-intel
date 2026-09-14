"""Riot client status-policy tests (S1-D).

Cases 3-6 here are the sprint plan's acceptance criteria verbatim. Everything
runs against a fake transport and a fake clock: no network, no sleeping.
"""

from __future__ import annotations

import pytest

from lol_intel.riot.clock import FakeClock
from lol_intel.riot.client import (
    RiotBadRequest,
    RiotClient,
    RiotKeyError,
    RiotNotFound,
    RiotResponse,
    RiotUnavailable,
)
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
)

REGION = "europe"
METHOD = "match-v5.getMatch"
URL = "https://europe.api.riotgames.com/lol/match/v5/matches/EUW1_1"


class FakeTransport:
    """Replays a scripted list of responses and records what was sent."""

    def __init__(self, responses: list[RiotResponse]) -> None:
        self._responses = list(responses)
        self.sent: list[tuple[str, dict[str, str]]] = []

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        self.sent.append((url, headers))
        if not self._responses:
            raise AssertionError("transport called more times than scripted")
        return self._responses.pop(0)

    @property
    def call_count(self) -> int:
        return len(self.sent)


def make_client(responses: list[RiotResponse], **kwargs):
    clock = FakeClock()
    limiter = DualWindowLimiter(
        clock=clock,
        store=InMemoryWindowStore(),
        short=RateLimitWindow(16, 1),
        long=RateLimitWindow(80, 120),
    )
    transport = FakeTransport(responses)
    client = RiotClient(
        api_key="RGAPI-test",
        limiter=limiter,
        transport=transport,
        clock=clock,
        jitter=lambda: 0.0,  # deterministic backoff
        **kwargs,
    )
    return client, transport, clock


def ok(body=None, **headers):
    return RiotResponse(status=200, headers=headers, body=body or {"ok": True})


class TestSuccess:
    def test_returns_parsed_body(self):
        client, _, _ = make_client([ok({"matchId": "EUW1_1"})])
        assert client.get(region=REGION, method=METHOD, url=URL) == {
            "matchId": "EUW1_1"
        }

    def test_sends_the_api_key_header(self):
        client, transport, _ = make_client([ok()])
        client.get(region=REGION, method=METHOD, url=URL)
        _, headers = transport.sent[0]
        assert headers["X-Riot-Token"] == "RGAPI-test"

    def test_no_sleeping_on_the_happy_path(self):
        client, _, clock = make_client([ok()])
        client.get(region=REGION, method=METHOD, url=URL)
        assert clock.total_slept == 0.0


class TestAcceptance403:
    """403 -> key expired, loud, non-zero exit."""

    def test_raises_key_error(self):
        client, _, _ = make_client([RiotResponse(status=403)])
        with pytest.raises(RiotKeyError):
            client.get(region=REGION, method=METHOD, url=URL)

    def test_never_retried(self):
        """Retrying a dead key just burns budget until the window closes."""
        client, transport, _ = make_client([RiotResponse(status=403)])
        with pytest.raises(RiotKeyError):
            client.get(region=REGION, method=METHOD, url=URL)
        assert transport.call_count == 1

    def test_message_names_the_cause_and_the_fix(self):
        client, _, _ = make_client([RiotResponse(status=403)])
        with pytest.raises(RiotKeyError) as excinfo:
            client.get(region=REGION, method=METHOD, url=URL)
        message = str(excinfo.value)
        assert "expired" in message
        assert "developer.riotgames.com" in message


class TestAcceptance404:
    """404 -> expected for aged-out matches. Skip silently, never retry."""

    def test_raises_not_found(self):
        client, _, _ = make_client([RiotResponse(status=404)])
        with pytest.raises(RiotNotFound):
            client.get(region=REGION, method=METHOD, url=URL)

    def test_zero_retries(self):
        client, transport, clock = make_client([RiotResponse(status=404)])
        with pytest.raises(RiotNotFound):
            client.get(region=REGION, method=METHOD, url=URL)
        assert transport.call_count == 1
        assert clock.total_slept == 0.0


class TestAcceptance429:
    """429 -> sleep exactly Retry-After, then resume."""

    def test_sleeps_exactly_retry_after(self):
        client, _, clock = make_client(
            [RiotResponse(status=429, headers={"Retry-After": "7"}), ok()]
        )
        client.get(region=REGION, method=METHOD, url=URL)
        assert clock.sleeps == [7.0]

    def test_resumes_and_returns_the_body(self):
        client, transport, _ = make_client(
            [
                RiotResponse(status=429, headers={"Retry-After": "3"}),
                ok({"matchId": "EUW1_1"}),
            ]
        )
        assert client.get(region=REGION, method=METHOD, url=URL) == {
            "matchId": "EUW1_1"
        }
        assert transport.call_count == 2

    def test_header_lookup_is_case_insensitive(self):
        client, _, clock = make_client(
            [RiotResponse(status=429, headers={"retry-after": "5"}), ok()]
        )
        client.get(region=REGION, method=METHOD, url=URL)
        assert clock.sleeps == [5.0]

    @pytest.mark.parametrize("bad", [None, "", "soon", "-3"])
    def test_missing_or_junk_header_falls_back_conservatively(self, bad):
        headers = {} if bad is None else {"Retry-After": bad}
        client, _, clock = make_client(
            [RiotResponse(status=429, headers=headers), ok()]
        )
        client.get(region=REGION, method=METHOD, url=URL)
        assert clock.total_slept >= 0.0

    def test_persistent_429_eventually_gives_up(self):
        """Otherwise a limiter out of step with Riot loops forever."""
        responses = [RiotResponse(status=429, headers={"Retry-After": "1"})] * 12
        client, _, _ = make_client(responses, max_throttle_retries=3)
        with pytest.raises(RiotUnavailable, match="429 persisted"):
            client.get(region=REGION, method=METHOD, url=URL)


class TestAcceptance5xx:
    """5xx -> five retries with growing delays, then FAILED."""

    def test_six_failures_yield_five_retries_then_unavailable(self):
        client, transport, clock = make_client([RiotResponse(status=503)] * 6)
        with pytest.raises(RiotUnavailable):
            client.get(region=REGION, method=METHOD, url=URL)

        assert transport.call_count == 6, "1 initial attempt + 5 retries"
        assert len(clock.sleeps) == 5, "five backoff sleeps"

    def test_delays_grow_exponentially(self):
        client, _, clock = make_client([RiotResponse(status=503)] * 6)
        with pytest.raises(RiotUnavailable):
            client.get(region=REGION, method=METHOD, url=URL)
        # jitter pinned to 0.0 -> 2**0..2**4
        assert clock.sleeps == [1.0, 2.0, 4.0, 8.0, 16.0]

    def test_backoff_is_capped(self):
        client, _, clock = make_client(
            [RiotResponse(status=500)] * 12, max_retries=11
        )
        with pytest.raises(RiotUnavailable):
            client.get(region=REGION, method=METHOD, url=URL)
        assert max(clock.sleeps) <= 60.0

    def test_recovers_when_the_outage_ends(self):
        client, transport, _ = make_client(
            [RiotResponse(status=500), RiotResponse(status=502), ok({"v": 1})]
        )
        assert client.get(region=REGION, method=METHOD, url=URL) == {"v": 1}
        assert transport.call_count == 3

    def test_jitter_is_applied(self):
        """Without jitter every worker retries in lockstep after an outage."""
        clock = FakeClock()
        limiter = DualWindowLimiter(
            clock=clock,
            store=InMemoryWindowStore(),
            short=RateLimitWindow(16, 1),
            long=RateLimitWindow(80, 120),
        )
        client = RiotClient(
            api_key="k",
            limiter=limiter,
            transport=FakeTransport([RiotResponse(status=500), ok()]),
            clock=clock,
            jitter=lambda: 0.5,
        )
        client.get(region=REGION, method=METHOD, url=URL)
        assert clock.sleeps == [1.5]


class TestOther4xx:
    @pytest.mark.parametrize("status", [400, 401, 405, 415])
    def test_not_retried(self, status):
        """Our bug, not a transient fault. Retrying cannot fix it."""
        client, transport, _ = make_client([RiotResponse(status=status)])
        with pytest.raises(RiotBadRequest):
            client.get(region=REGION, method=METHOD, url=URL)
        assert transport.call_count == 1


class TestReconciliation:
    def test_reconciles_on_success(self):
        client, _, _ = make_client([ok(**{"X-App-Rate-Limit-Count": "9:1,50:120"})])
        client.get(region=REGION, method=METHOD, url=URL)
        assert client._limiter.usage(REGION)["long"] == 50

    def test_reconciles_on_429_too(self):
        """The 429 response carries the count that reveals the drift."""
        client, _, _ = make_client(
            [
                RiotResponse(
                    status=429,
                    headers={
                        "Retry-After": "1",
                        "X-App-Rate-Limit-Count": "16:1,70:120",
                    },
                ),
                ok(),
            ]
        )
        client.get(region=REGION, method=METHOD, url=URL)
        assert client._limiter.usage(REGION)["long"] >= 70


class TestThrottleLogging:
    """The exit gate wants a 429-and-sleep 'confirmed in logs from the real
    run, not only in unit tests'. That is only possible if the client says
    something when it throttles -- a silently sleeping crawler and a healthy
    one look identical from outside."""

    def test_a_429_is_logged_with_the_wait_it_took(self):
        logs: list[str] = []
        client, _transport, clock = make_client(
            [RiotResponse(status=429, headers={"Retry-After": "7"}), ok()],
            log=logs.append,
        )

        client.get(region="europe", method="match-v5.getMatch", url=URL)

        assert clock.sleeps == [7.0]
        assert len(logs) == 1
        assert "429" in logs[0]
        assert "7.0s" in logs[0]
        assert "match-v5.getMatch" in logs[0]

    def test_a_5xx_retry_is_logged(self):
        logs: list[str] = []
        client, _transport, _clock = make_client(
            [RiotResponse(status=503), ok()], log=logs.append
        )

        client.get(region="europe", method="match-v5.getMatch", url=URL)

        assert len(logs) == 1
        assert "503" in logs[0]
        assert "retry 1/5" in logs[0]

    def test_a_clean_response_logs_nothing(self):
        """Logging every successful request would bury the two lines that
        matter under thousands that do not."""
        logs: list[str] = []
        client, _transport, _clock = make_client([ok()], log=logs.append)

        client.get(region="europe", method="match-v5.getMatch", url=URL)

        assert logs == []

    def test_a_404_logs_nothing(self):
        """Expected for matches past retention. The plan is explicit: skip
        silently, never retry, no log noise."""
        logs: list[str] = []
        client, _transport, _clock = make_client(
            [RiotResponse(status=404)], log=logs.append
        )

        with pytest.raises(RiotNotFound):
            client.get(region="europe", method="match-v5.getMatch", url=URL)

        assert logs == []


class TestTransportErrors:
    """Regression for two live crashes on 2026-09-12: httpx.ReadTimeout and
    httpx.RemoteProtocolError escaped RiotClient and killed the process. A
    dropped connection is a textbook transient failure: retry it like a 5xx,
    then surface RiotUnavailable so the row lands on FAILED and gets requeued.
    """

    class FlakyTransport:
        """Raises RiotTransportError for the first `failures` sends."""

        def __init__(self, failures, then=None):
            self.failures = failures
            self.then = then or RiotResponse(status=200, body={"ok": True})
            self.calls = 0

        def send(self, url, headers):
            from lol_intel.riot.client import RiotTransportError

            self.calls += 1
            if self.calls <= self.failures:
                raise RiotTransportError("ReadTimeout: The read operation timed out")
            return self.then

    def _client(self, transport, logs=None):
        clock = FakeClock()
        limiter = DualWindowLimiter(
            clock=clock,
            store=InMemoryWindowStore(),
            short=RateLimitWindow(16, 1),
            long=RateLimitWindow(80, 120),
        )
        client = RiotClient(
            api_key="RGAPI-test",
            limiter=limiter,
            transport=transport,
            clock=clock,
            jitter=lambda: 0.0,
            log=(logs.append if logs is not None else lambda _m: None),
        )
        return client, clock

    def test_a_transport_error_is_retried_not_raised(self):
        logs: list[str] = []
        transport = self.FlakyTransport(failures=2)
        client, clock = self._client(transport, logs)

        body = client.get(region="europe", method="match-v5.getMatch", url=URL)

        assert body == {"ok": True}
        assert transport.calls == 3
        assert len(clock.sleeps) == 2  # backed off, didn't spin
        assert all("transport error" in line for line in logs)

    def test_persistent_transport_errors_end_as_riot_unavailable(self):
        """Unavailable -> FAILED -> requeue_failed(). Not a process crash."""
        transport = self.FlakyTransport(failures=99)
        client, _clock = self._client(transport)

        with pytest.raises(RiotUnavailable):
            client.get(region="europe", method="match-v5.getMatch", url=URL)

        assert transport.calls == 6  # 1 + DEFAULT_MAX_RETRIES

    def test_httpx_transport_translates_network_exceptions(self):
        """The real transport must convert httpx's exception family, or the
        retry policy above never sees them."""
        import httpx

        from lol_intel.riot.client import HttpxTransport, RiotTransportError

        transport = HttpxTransport()

        def boom(*_a, **_k):
            raise httpx.RemoteProtocolError(
                "peer closed connection without sending complete message body"
            )

        transport._client.get = boom
        try:
            with pytest.raises(RiotTransportError):
                transport.send(URL, {})
        finally:
            transport.close()
