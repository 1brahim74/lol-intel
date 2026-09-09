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
        """Monotonic seconds. Only differences are meaningful."""

    def sleep(self, seconds: float) -> None:
        """Block for `seconds`. Must be a no-op for seconds <= 0."""


class RealClock:
    """Production clock.

    Monotonic on purpose: wall-clock time can jump backwards (NTP correction,
    DST on a misconfigured host) and a backwards jump would make the limiter
    believe its window had reset.
    """

    __slots__ = ()

    def now(self) -> float:
        return time.monotonic()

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
