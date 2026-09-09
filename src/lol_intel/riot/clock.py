"""Time, injectable.

The rate limiter is the component most likely to silently cost weeks of crawl,
so it has to be tested exhaustively -- which means it must never call
time.sleep() directly. A suite that sleeps for real takes minutes, and a suite
that takes minutes is one you stop running.
"""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float:
        """Seconds, on a timebase comparable across processes and reboots."""

    def sleep(self, seconds: float) -> None:
        """Block for `seconds`. Must be a no-op for seconds <= 0."""


class RealClock:
    """Production clock.

    **Wall-clock, not monotonic -- and this was originally the other way
    round.** The first version used `time.monotonic()`, reasoning that
    wall-clock can jump backwards (NTP, DST on a misconfigured host) and a
    backwards jump would make the limiter believe its window had reset. That
    reasoning is correct for a window living entirely inside one process. It is
    wrong here, and it cost a live crawler ~2 hours of silent downtime on
    2026-09-09.

    The limiter's timestamps are written to Redis (`RedisWindowStore`), which
    survives process restarts *and host reboots* by design -- that persistence
    is the whole reason the Redis store exists. `time.monotonic()` counts from
    boot, so after a reboot the persisted scores describe a timebase that no
    longer exists: entries written at monotonic 34,000 are compared against a
    fresh clock reading 995, every one of them looks like it happened "in the
    future", and the limiter concludes its window is permanently saturated.
    Observed exactly that: 13,525 entries counted against a limit of 80, zero
    requests issued, no error, no crash, no log line.

    Wall-clock is the only timebase that stays meaningful across the boundaries
    this data actually crosses. The backwards-jump risk that motivated
    monotonic is now handled where it belongs -- `DualWindowLimiter._wait_needed`
    clamps any single wait to the window length, so no clock anomaly in either
    direction can produce a sleep longer than the window it is enforcing.
    """

    __slots__ = ()

    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class FakeClock:
    """Test clock. `sleep` advances time instead of spending it."""

    __slots__ = ("_now", "sleeps")

    def __init__(self, start: float = 0.0) -> None:
        self._now = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.sleeps.append(seconds)
            self._now += seconds

    def advance(self, seconds: float) -> None:
        """Move time forward without recording a sleep (simulates work)."""
        self._now += seconds

    @property
    def total_slept(self) -> float:
        return sum(self.sleeps)
