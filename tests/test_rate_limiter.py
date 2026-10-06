"""Rate limiter tests (S1-D).

Every test runs against a fake clock: no real sleeping, no Redis, no network.
The suite finishes in milliseconds, which is the only way it stays run.

Cases 1 and 2 are the sprint plan's acceptance criteria verbatim.
"""

from __future__ import annotations

import pytest

from lol_intel.riot.clock import FakeClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
    _parse_limit_header,
)

REGION = "europe"
METHOD = "match-v5.getMatch"

# Crawler ceilings: 80% of Riot's 20/1s and 100/120s (R14 headroom).
SHORT = RateLimitWindow(16, 1)
LONG = RateLimitWindow(80, 120)


def make_limiter(clock: FakeClock | None = None):
    clock = clock or FakeClock()
    limiter = DualWindowLimiter(
        clock=clock,
        store=InMemoryWindowStore(),
        short=SHORT,
        long=LONG,
    )
    return limiter, clock


class TestAcceptance:
    """The two criteria named in SPRINT_1_PLAN.md S1-D."""

    def test_25_instant_requests_only_16_leave_in_the_first_second(self):
        limiter, clock = make_limiter()
        went_out_immediately = 0

        for _ in range(25):
            waited = limiter.acquire(REGION, METHOD)
            if clock.now() < 1.0:
                went_out_immediately += 1
            assert waited >= 0

        assert went_out_immediately == 16, (
            "exactly the crawler ceiling should leave in the first second"
        )

    def test_81st_request_waits_on_the_long_window(self):
        limiter, clock = make_limiter()

        # Fill the long window without ever tripping the short one.
        for _ in range(80):
            limiter.acquire(REGION, METHOD)
            clock.advance(0.2)

        before = clock.now()
        limiter.acquire(REGION, METHOD)
        waited = clock.now() - before

        assert waited > 0, "the 81st request must wait"
        # It waits on the 120s window, not the 1s one.
        assert waited > LONG.seconds - 80 * 0.2 - 1

    def test_headroom_is_left_unused(self):
        """The crawler must never consume Riot's full budget (R14)."""
        limiter, _ = make_limiter()
        for _ in range(80):
            limiter.acquire(REGION, METHOD)

        usage = limiter.usage(REGION)
        assert usage["long"] == 80
        assert usage["long_limit"] == 80
        # Riot's real ceiling is 100; 20 slots stay free for viewer lookups.
        assert usage["long_limit"] < 100


class TestShortWindow:
    def test_under_the_limit_never_waits(self):
        limiter, clock = make_limiter()
        for _ in range(SHORT.limit):
            assert limiter.acquire(REGION, METHOD) == 0.0
        assert clock.total_slept == 0.0

    def test_wait_is_exact_not_a_guess(self):
        """Sleep precisely until the oldest entry ages out -- no padding."""
        limiter, clock = make_limiter()
        for _ in range(SHORT.limit):
            limiter.acquire(REGION, METHOD)

        clock.advance(0.4)
        waited = limiter.acquire(REGION, METHOD)
        assert waited == pytest.approx(0.6, abs=1e-9)

    def test_window_slides_rather_than_resetting(self):
        """A fixed window would allow a 2x burst across the boundary."""
        limiter, clock = make_limiter()
        for _ in range(SHORT.limit):
            limiter.acquire(REGION, METHOD)

        clock.advance(0.99)
        # A fixed-window impl would let all 16 through again here.
        assert limiter.acquire(REGION, METHOD) > 0


class TestRegionIsolation:
    def test_regions_have_independent_budgets(self):
        """Per-region buckets are why a second corpus region is ~free."""
        limiter, clock = make_limiter()
        for _ in range(SHORT.limit):
            limiter.acquire("europe", METHOD)

        # asia is untouched, so kr proceeds with no wait at all.
        assert limiter.acquire("asia", METHOD) == 0.0
        assert clock.total_slept == 0.0

    def test_method_keys_recorded_alongside_app_key(self):
        limiter, _ = make_limiter()
        limiter.acquire(REGION, "match-v5.getMatch")
        limiter.acquire(REGION, "league-v4.getChallengerLeague")

        assert limiter.usage(REGION)["short"] == 2


class TestReconciliation:
    def test_pads_when_riot_counted_more_than_we_did(self):
        """Trust Riot over ourselves -- drift downward causes 429 storms."""
        limiter, _ = make_limiter()
        limiter.acquire(REGION, METHOD)
        assert limiter.usage(REGION)["short"] == 1

        limiter.reconcile(REGION, "5:1,40:120")

        usage = limiter.usage(REGION)
        assert usage["short"] == 5
        assert usage["long"] == 40

    def test_never_subtracts(self):
        """Being pessimistic costs throughput; optimistic costs the crawl."""
        limiter, _ = make_limiter()
        for _ in range(10):
            limiter.acquire(REGION, METHOD)

        limiter.reconcile(REGION, "2:1,2:120")

        assert limiter.usage(REGION)["short"] == 10

    def test_padding_still_enforces_the_limit(self):
        limiter, clock = make_limiter()
        limiter.reconcile(REGION, f"{SHORT.limit}:1,20:120")
        assert limiter.acquire(REGION, METHOD) > 0

    @pytest.mark.parametrize(
        "header", [None, "", "garbage", "abc:def", "1:", ":120", "5"]
    )
    def test_malformed_header_never_crashes(self, header):
        """A Riot format change must degrade to unreconciled, not stopped."""
        limiter, _ = make_limiter()
        limiter.acquire(REGION, METHOD)
        limiter.reconcile(REGION, header)
        assert limiter.usage(REGION)["short"] >= 1

    def test_partial_header_reconciles_what_it_can(self):
        limiter, _ = make_limiter()
        limiter.reconcile(REGION, "7:1,garbage")
        assert limiter.usage(REGION)["short"] == 7

    def test_padding_survives_a_sleep(self):
        """Regression: padding must not expire the moment it is added.

        Backdating synthetic entries to the oldest edge of the window made them
        age out within moments, so reconciliation silently protected nothing --
        the worst kind of bug in this component, because the crawler would look
        healthy while drifting straight back into 429s. Entries are now spread
        across the window instead.
        """
        limiter, clock = make_limiter()
        limiter.acquire(REGION, METHOD)
        limiter.reconcile(REGION, "10:1,70:120")
        assert limiter.usage(REGION)["long"] >= 70

        clock.sleep(1.0)

        assert limiter.usage(REGION)["long"] >= 69, (
            "long-window padding must still be counted one second later"
        )

    def test_padding_expires_gradually_not_all_at_once(self):
        limiter, clock = make_limiter()
        limiter.reconcile(REGION, "0:1,60:120")
        start = limiter.usage(REGION)["long"]

        clock.sleep(60.0)
        midway = limiter.usage(REGION)["long"]

        clock.sleep(61.0)
        after = limiter.usage(REGION)["long"]

        assert start == 60
        assert 0 < midway < start, "should decay, not survive or vanish whole"
        assert after == 0


class TestHeaderParsing:
    def test_typical(self):
        assert _parse_limit_header("3:1,45:120") == {1.0: 3, 120.0: 45}

    def test_whitespace(self):
        assert _parse_limit_header(" 3:1 , 45:120 ") == {1.0: 3, 120.0: 45}

    def test_unknown_windows_kept(self):
        """Riot may publish windows we do not enforce; parsing must not choke."""
        assert _parse_limit_header("1:10,2:600") == {10.0: 1, 600.0: 2}

    def test_junk_segments_dropped(self):
        assert _parse_limit_header("3:1,,x:y,45:120") == {1.0: 3, 120.0: 45}


class TestConstruction:
    def test_long_window_must_be_longer(self):
        with pytest.raises(ValueError, match="more time"):
            DualWindowLimiter(
                clock=FakeClock(),
                store=InMemoryWindowStore(),
                short=RateLimitWindow(10, 120),
                long=RateLimitWindow(100, 1),
            )

    @pytest.mark.parametrize("limit,seconds", [(0, 1), (-1, 1), (10, 0), (10, -5)])
    def test_nonsense_windows_rejected(self, limit, seconds):
        with pytest.raises(ValueError):
            RateLimitWindow(limit, seconds)


class TestPruning:
    def test_log_does_not_grow_without_bound(self):
        """A 24/7 crawler must not leak memory through the timestamp log."""
        limiter, clock = make_limiter()
        store = InMemoryWindowStore()
        limiter = DualWindowLimiter(
            clock=clock, store=store, short=SHORT, long=LONG
        )

        for _ in range(500):
            limiter.acquire(REGION, METHOD)
            clock.advance(5)

        entries = len(store._log[DualWindowLimiter.app_key(REGION)])
        assert entries <= LONG.seconds / 5 + 2


class TestSurvivesACorruptTimebase:
    """Regression for the 2026-09-09 outage: a live crawler went silent for
    ~2 hours -- container up, 0 restarts, no error, 1 second of CPU.

    Cause: `RealClock` used `time.monotonic()`, which restarts at 0 on reboot,
    while `RedisWindowStore` deliberately persists across reboots. After a
    resize/reboot the persisted scores (up to 34,268, from the previous boot's
    uptime) were all *above* the fresh clock's 995, so every entry counted as
    "within the last 120 seconds" -- 13,525 of them against a limit of 80.

    Two independent defects made that unrecoverable, and both are fixed:
      1. the wrong timebase for a store that outlives its process (clock.py)
      2. an unbounded wait, computed once and slept on, so the process never
         re-checked and could not be woken by the condition clearing
    """

    def test_a_wait_never_exceeds_the_window_it_enforces(self):
        """After one full window with nothing recorded, the window is empty by
        definition -- so a longer wait is never correct, whatever the store
        says."""
        limiter, clock = make_limiter()
        # Timestamps from "another boot": far beyond anything this clock will
        # read, exactly as the persisted Redis scores were.
        for _ in range(LONG.limit + 5):
            limiter._store.record(limiter.app_key(REGION), clock.now() + 34_000)

        delay = limiter._wait_needed(REGION)

        assert delay <= LONG.seconds, (
            f"wait of {delay}s exceeds the {LONG.seconds}s window -- this is the "
            "unbounded sleep that made the outage unrecoverable"
        )

    def test_future_timestamps_cannot_stall_the_crawler_for_hours(self):
        """The end-to-end shape of the outage: acquire() must still return in
        bounded time rather than committing to a single multi-hour sleep."""
        limiter, clock = make_limiter()
        for _ in range(LONG.limit + 5):
            limiter._store.record(limiter.app_key(REGION), clock.now() + 34_000)

        limiter.acquire(REGION, METHOD)

        # It may sleep repeatedly while the bogus entries age out, but no single
        # sleep may exceed the window -- that is what keeps it responsive to the
        # condition clearing.
        assert clock.sleeps, "expected the limiter to throttle at all"
        assert max(clock.sleeps) <= LONG.seconds

    def test_a_backwards_clock_jump_is_bounded_too(self):
        """The original reason monotonic was chosen: wall-clock can jump
        backwards. That risk is now handled by the clamp rather than by the
        timebase, so it must actually hold."""
        limiter, clock = make_limiter()
        for _ in range(LONG.limit + 5):
            limiter._store.record(limiter.app_key(REGION), clock.now())
        clock.advance(-500)  # NTP correction drags the clock backwards

        assert limiter._wait_needed(REGION) <= LONG.seconds


class TestRealClockTimebase:
    def test_real_clock_is_wall_clock_not_monotonic(self):
        """Timestamps land in Redis and must stay comparable across restarts
        and reboots. `time.monotonic()` restarts at 0 on reboot and silently
        invalidates every persisted score."""
        import time

        from lol_intel.riot.clock import RealClock

        now = RealClock().now()

        # Wall-clock epoch seconds, not seconds-since-boot.
        assert abs(now - time.time()) < 5
        assert now > 1_600_000_000  # comfortably after 2020


def test_threads_sharing_a_limiter_never_exceed_the_short_window():
    import threading

    stamps = []

    class SlowStore(InMemoryWindowStore):
        """Widens the gap between checking a window and recording into it."""

        def count_since(self, key, cutoff):
            count = super().count_since(key, cutoff)
            threading.Event().wait(0.001)
            return count

        def record(self, key, ts):
            if key.endswith(":app"):
                stamps.append(ts)
            super().record(key, ts)

    clock = FakeClock()
    limiter = DualWindowLimiter(
        clock=clock, store=SlowStore(), short=SHORT, long=LONG
    )

    def worker():
        for _ in range(8):
            limiter.acquire("europe", "match-v5.getMatch")

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(stamps) == 32
    stamps.sort()
    # No request may have more than SHORT.limit others inside the same second.
    busiest = max(
        sum(1 for other in stamps if start <= other < start + SHORT.seconds)
        for start in stamps
    )
    assert busiest <= SHORT.limit
