"""Riot API client: status policy and retry behaviour.

The status codes carry more meaning here than in a typical API, and treating any
of them generically costs real crawl time:

  200  fine
  403  the key is dead. Not retryable, not recoverable, and on a dev key it
       happens every 24h. Must be LOUD and must exit non-zero, because the
       failure mode otherwise is an overnight stall nobody notices for days --
       and section 1.1 says that data is gone permanently.
  404  expected, not exceptional. Matches age out of Riot's retention window
       while still appearing in id lists. Retrying them burns budget on rows
       that will never exist. Skip silently.
  429  we exceeded a limit. Sleep exactly Retry-After -- not a backoff, not a
       guess. Riot tells you the number; guessing longer wastes crawl time and
       guessing shorter earns another 429.
  5xx  transient. Exponential backoff with jitter, bounded, then FAILED.

The transport is injectable so this policy is testable without a network, and
the clock is injectable so the retries are testable without sleeping.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from lol_intel.riot.clock import Clock, RealClock
from lol_intel.riot.rate_limiter import DualWindowLimiter, RateLimitWouldBlock

APP_RATE_LIMIT_COUNT = "X-App-Rate-Limit-Count"
RETRY_AFTER = "Retry-After"

DEFAULT_MAX_RETRIES = 5
DEFAULT_MAX_THROTTLE_RETRIES = 10
BACKOFF_CAP_SECONDS = 60.0


def _print_log(message: str) -> None:
    """Default sink. Unbuffered, because a crawler whose logs are stuck in a
    pipe buffer is a crawler you cannot diagnose while it runs."""
    print(f"[riot] {message}", flush=True)


MAX_RETRY_AFTER_SECONDS = 120.0


class RiotError(Exception):
    """Base for Riot API failures."""


class RiotKeyError(RiotError):
    """403 -- the API key is expired, revoked, or wrong.

    Fatal by design. The caller is expected to exit non-zero so the failure is
    visible in process status, not buried in a log nobody reads.
    """


class RiotNotFound(RiotError):
    """404 -- expected for matches past Riot's retention window. Skip it."""


class RiotUnavailable(RiotError):
    """5xx that survived every retry. Mark the queue row FAILED."""


class RiotBadRequest(RiotError):
    """4xx that is our fault (400, 401, 405...). Retrying cannot fix it."""


class RiotTransportError(RiotError):
    """The request never produced an HTTP status: timeout, reset, dropped body.

    Raised by the transport and handled inside `RiotClient.get` exactly like a
    5xx -- retried with backoff, then `RiotUnavailable` once retries run out,
    which lands the row on FAILED for `requeue_failed()` to pick up.

    Before this existed, `httpx.ReadTimeout` and `httpx.RemoteProtocolError`
    escaped straight out of `run_forever()` and killed the process. Observed
    twice on the live droplet (2026-09-12 17:08 and 21:20); the restart
    policy revived it within a second each time, so nothing was lost -- but a
    crawler that dies on the most ordinary network hiccup is not unattended,
    and it meant the queue-level requeue path never once ran for real.
    """


@dataclass(frozen=True, slots=True)
class RiotResponse:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: Any = None

    def header(self, name: str) -> str | None:
        """Case-insensitive lookup -- HTTP header casing is not guaranteed."""
        lowered = name.lower()
        for key, value in self.headers.items():
            if key.lower() == lowered:
                return value
        return None


class Transport(Protocol):
    def send(self, url: str, headers: dict[str, str]) -> RiotResponse: ...


class RiotClient:
    def __init__(
        self,
        *,
        api_key: str,
        limiter: DualWindowLimiter,
        transport: Transport,
        clock: Clock | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_throttle_retries: int = DEFAULT_MAX_THROTTLE_RETRIES,
        jitter: Callable[[], float] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self._api_key = api_key
        self._limiter = limiter
        self._transport = transport
        self._clock = clock or RealClock()
        self._max_retries = max_retries
        self._max_throttle_retries = max_throttle_retries
        # Injectable so backoff is deterministic under test.
        self._jitter = jitter or (lambda: random.random())
        # Injectable so tests can capture what would be logged. structlog
        # arrives at P2-1; until then the crawler prints, and so does this.
        self._log = log or _print_log

    def get(self, *, region: str, method: str, url: str) -> Any:
        """Fetch and return the parsed body, applying the full status policy.

        `region` is the rate-limit bucket (a platform id or a regional route --
        they are separate buckets and both are valid keys here).
        `method` is a stable identifier for the endpoint, used for per-method
        counters. It must not include path parameters, or every request becomes
        its own bucket and the counters mean nothing.
        """
        headers = {"X-Riot-Token": self._api_key}
        retries = 0
        throttles = 0

        while True:
            try:
                self._limiter.acquire(region, method)
            except RateLimitWouldBlock as exc:
                raise RiotUnavailable(
                    f"shared Riot budget is exhausted: {method} on {region}"
                ) from exc
            try:
                response = self._transport.send(url, headers)
            except RiotTransportError as exc:
                # No status, no headers, nothing to reconcile -- treat it as a
                # 5xx. Shares the 5xx retry budget: a connection that keeps
                # dropping is the same "Riot is unwell" signal either way.
                retries += 1
                if retries > self._max_retries:
                    raise RiotUnavailable(
                        f"transport error after {self._max_retries} retries: "
                        f"{method} on {region} ({type(exc).__name__})"
                    ) from exc
                wait = self._backoff_seconds(retries - 1)
                self._log(
                    f"transport error on {method} ({region}): "
                    f"{type(exc).__name__}; retry "
                    f"{retries}/{self._max_retries} in {wait:.1f}s"
                )
                self._clock.sleep(wait)
                continue

            # Reconcile on EVERY response, including errors -- a 429 in
            # particular carries the count that tells us how far we drifted.
            self._limiter.reconcile(region, response.header(APP_RATE_LIMIT_COUNT))

            status = response.status

            if 200 <= status < 300:
                return response.body

            if status == 404:
                raise RiotNotFound(f"404 from {method} on {region}")

            if status == 403:
                raise RiotKeyError(
                    "403 from Riot: API key is expired, revoked, or invalid. "
                    "Dev keys expire every 24h -- regenerate at "
                    "developer.riotgames.com. Exiting non-zero so this is not "
                    "mistaken for a healthy idle crawler."
                )

            if status == 429:
                throttles += 1
                if throttles > self._max_throttle_retries:
                    raise RiotUnavailable(
                        f"429 persisted after {throttles} waits on {method} "
                        f"({region}). "
                        "The limiter is out of step with Riot's count."
                    )
                wait = self._retry_after_seconds(response)
                # Logged, not silent. The sprint exit gate requires a
                # 429-and-sleep to be visible "in logs from the real run, not
                # only in unit tests" -- and more practically, a throttled
                # crawler and a healthy one are indistinguishable otherwise.
                # A 429 also means our count drifted from Riot's, which is the
                # failure that quietly costs weeks of crawl.
                self._log(
                    f"429 on {method} ({region}): sleeping {wait:.1f}s "
                    f"(throttle {throttles}/{self._max_throttle_retries})"
                )
                self._clock.sleep(wait)
                continue

            if status >= 500:
                retries += 1
                if retries > self._max_retries:
                    raise RiotUnavailable(
                        f"{status} after {self._max_retries} retries on "
                        f"{method} ({region})"
                    )
                wait = self._backoff_seconds(retries - 1)
                self._log(
                    f"{status} on {method} ({region}): retry {retries}/"
                    f"{self._max_retries} in {wait:.1f}s"
                )
                self._clock.sleep(wait)
                continue

            raise RiotBadRequest(f"{status} from {method} on {region}")

    # ------------------------------------------------------------ policies --
    def _retry_after_seconds(self, response: RiotResponse) -> float:
        """Exactly what Riot asked for.

        Falls back to 1s only when the header is missing or unparseable --
        never guess a larger number, and never guess a smaller one.
        """
        raw = response.header(RETRY_AFTER)
        if raw is None:
            return 1.0
        try:
            # Riot is trusted, but one absurd value must not park a worker for
            # hours (or forever for inf), so the wait is capped.
            seconds = float(raw)
        except (TypeError, ValueError):
            return 1.0
        if seconds != seconds:  # NaN
            return 1.0
        return min(max(0.0, seconds), MAX_RETRY_AFTER_SECONDS)

    def _backoff_seconds(self, attempt: int) -> float:
        """min(2**attempt + rand(0,1), 60).

        Jitter matters: without it, every worker that hit the same outage
        retries in lockstep and hammers Riot the instant it recovers.
        """
        return min(2.0**attempt + self._jitter(), BACKOFF_CAP_SECONDS)


class HttpxTransport:
    """Production transport."""

    def __init__(self, timeout: float = 10.0) -> None:
        import httpx

        # Never follow redirects: the X-Riot-Token header must not travel to a
        # host Riot did not name, whatever the library default becomes.
        self._client = httpx.Client(timeout=timeout, follow_redirects=False)

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        import httpx

        try:
            response = self._client.get(url, headers=headers)
        except httpx.TransportError as exc:
            # Base class for ReadTimeout, ConnectError, RemoteProtocolError and
            # friends. Translated here so RiotClient never has to import httpx,
            # which keeps its whole retry policy testable against fakes.
            raise RiotTransportError(f"{type(exc).__name__}: {exc}") from exc
        body: Any = None
        if response.status_code < 300:
            try:
                body = response.json()
            except ValueError:
                body = None
        return RiotResponse(
            status=response.status_code,
            headers=dict(response.headers),
            body=body,
        )

    def close(self) -> None:
        self._client.close()
