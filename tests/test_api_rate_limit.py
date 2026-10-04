from lol_intel.api.rate_limit import PerClientTokenBucket
from lol_intel.riot.clock import FakeClock


def test_per_client_limit_is_isolated_and_refills():
    clock = FakeClock()
    limiter = PerClientTokenBucket(
        clock=clock, capacity=2, refill_per_second=1.0, max_clients=2
    )

    assert limiter.allow("a")
    assert limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.allow("b")
    clock.advance(1)
    assert limiter.allow("a")


def test_per_client_limit_evicts_oldest_client_at_bound():
    clock = FakeClock()
    limiter = PerClientTokenBucket(
        clock=clock, capacity=1, refill_per_second=1.0, max_clients=1
    )
    assert limiter.allow("old")
    clock.advance(1)
    assert limiter.allow("new")
    assert limiter.allow("old")
