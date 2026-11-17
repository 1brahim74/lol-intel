"""Production entrypoint for the viewer and counter HTTP service."""

from __future__ import annotations

from fastapi import FastAPI

from lol_intel.config import Settings, get_settings
from lol_intel.feedback import make_webhook_notifier
from lol_intel.counters.cache import BoundedResponseCache, TokenBucket
from lol_intel.riot.client import HttpxTransport, RiotClient
from lol_intel.riot.clock import RealClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    RateLimitWindow,
    RedisWindowStore,
)
from lol_intel.viewer.caches import RedisPuuidCache, RedisRouteCache
from lol_intel.viewer.jobs import QueueJobRunner

from lol_intel.api.app import create_app
from lol_intel.api.deps import ApiDeps, pg_store_provider
from lol_intel.api.rate_limit import PerClientTokenBucket


# A normal Riot response takes well under half a second. The general 10 s
# timeout meant one stuck request froze a visitor's lookup for 10 s plus the
# retry wait; at 4 s the retry starts while they are still watching.
VIEWER_REQUEST_TIMEOUT_SECONDS = 4.0


def build_viewer_client(settings: Settings, *, background: bool = False) -> RiotClient:
    """Build the viewer client against the crawler's shared Redis counters.

    Interactive API requests may use Riot's full budget. Background lookups
    (`background=True`) stop at the lookup ceiling so a long history fetch
    cannot make an opened scoreboard wait behind it.
    """
    import redis

    # Both processes use this RedisWindowStore namespace, so their counters are
    # reconciled together instead of each consumer believing it owns Riot's budget.
    limiter = DualWindowLimiter(
        clock=RealClock(),
        store=RedisWindowStore(redis.Redis.from_url(settings.redis_url)),
        short=RateLimitWindow(
            settings.lookup_short_limit if background else settings.rate_short_requests,
            settings.rate_short_seconds,
        ),
        long=RateLimitWindow(
            settings.lookup_long_limit if background else settings.rate_long_requests,
            settings.rate_long_seconds,
        ),
        # A visitor waiting on Riot gets an error, not a parked thread, once the
        # shared budget would make them wait longer than this. Background jobs
        # wait as long as it takes.
        max_wait=None if background else settings.interactive_riot_max_wait_seconds,
    )
    return RiotClient(
        api_key=settings.riot_api_key,
        limiter=limiter,
        transport=HttpxTransport(timeout=VIEWER_REQUEST_TIMEOUT_SECONDS),
        clock=RealClock(),
    )


def create_production_app(settings: Settings) -> FastAPI:
    """Wire viewer and counter clients, caches, Postgres stores, and runner."""
    import redis

    redis_client = redis.Redis.from_url(settings.redis_url)
    clock = RealClock()
    return create_app(
        ApiDeps(
            client=build_viewer_client(settings),
            puuid_cache=RedisPuuidCache(redis_client),
            route_cache=RedisRouteCache(redis_client),
            stores=pg_store_provider(
                settings.database_url,
                statement_timeout_ms=settings.api_statement_timeout_ms,
                corpus_database_url=settings.corpus_database_url or None,
            ),
            runner=QueueJobRunner(),
            clock=clock,
            cors_origins=settings.api_cors_origins,
            fail_unfinished_on_startup=False,
        ),
        counters_cache=BoundedResponseCache(
            clock=clock,
            max_entries=settings.counters_cache_max_entries,
            ttl_seconds=settings.counters_cache_ttl_seconds,
        ),
        heavy_cache_ttl_seconds=settings.heavy_cache_ttl_seconds,
        counters_limiter=TokenBucket(
            clock=clock,
            capacity=settings.counters_request_burst,
            refill_per_second=settings.counters_requests_per_minute / 60.0,
        ),
        api_limiter=PerClientTokenBucket(
            clock=clock,
            capacity=settings.api_request_burst,
            refill_per_second=settings.api_requests_per_minute / 60.0,
        ),
        lookup_limiter=PerClientTokenBucket(
            clock=clock,
            capacity=settings.lookup_request_burst,
            refill_per_second=settings.lookup_requests_per_minute / 60.0,
        ),
        cold_limiter=PerClientTokenBucket(
            clock=clock,
            capacity=settings.cold_read_request_burst,
            refill_per_second=settings.cold_read_requests_per_minute / 60.0,
        ),
        feedback_notifier=make_webhook_notifier(settings.feedback_webhook_url),
        feedback_limiter=PerClientTokenBucket(
            clock=clock,
            capacity=settings.feedback_burst,
            refill_per_second=settings.feedback_per_hour / 3600.0,
        ),
        tracking_limiter=PerClientTokenBucket(
            clock=clock,
            capacity=settings.rank_tracking_starts_per_hour,
            refill_per_second=settings.rank_tracking_starts_per_hour / 3600.0,
        ),
    )


def main() -> None:
    import uvicorn

    uvicorn.run(
        create_production_app(get_settings()),
        host="0.0.0.0",
        port=8000,
        workers=1,
    )


if __name__ == "__main__":
    main()
