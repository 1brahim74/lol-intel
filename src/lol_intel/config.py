"""Runtime configuration.

The one thing this module exists to prevent: collapsing a *platform ID* and a
*regional route* into a single "region" string. They are different values
addressing different Riot services, and conflating them is the most common 404
in this API. Here they are separate fields on a frozen dataclass, so the type
system carries the distinction instead of a naming convention.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import isfinite

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True, slots=True)
class CorpusRegion:
    """One crawled region.

    platform: league-v4, league-exp-v4, summoner-v4    e.g. 'euw1', 'kr'
    route:    match-v5                                 e.g. 'europe', 'asia'
    """

    platform: str
    route: str

    def platform_host(self) -> str:
        return f"https://{self.platform}.api.riotgames.com"

    def route_host(self) -> str:
        return f"https://{self.route}.api.riotgames.com"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ------------------------------------------------------------- Riot API --
    riot_api_key: str = Field(..., alias="RIOT_API_KEY")

    # Corpus regions as "platform:route" pairs. Baselines come from these and
    # only these. Viewers may be from anywhere (Phase 3); their matches are
    # fetched from their own region and never enter an aggregate.
    corpus_platforms_raw: str = Field(
        "euw1:europe,kr:asia,na1:americas,eun1:europe,sg2:sea",
        alias="CORPUS_PLATFORMS",
    )

    # The corpus regions that feed every skill band. Regions outside this list
    # feed LOW only, which is the serving policy migration 0010 encodes:
    # `counter_patch_window` pools every corpus region for LOW and EUW/KR alone
    # for MID and HIGH. The crawler cuts the same slices here, because a slice
    # whose rows no view may read still costs the rate budget the servable
    # slices need -- and at three bands times three extra regions that is most
    # of the budget for the bands a viewer actually looks at.
    counter_core_platforms_raw: str = Field(
        "euw1,kr", alias="COUNTER_CORE_PLATFORMS"
    )

    reference_patch: str = Field("26.17", alias="REFERENCE_PATCH")

    # Unix seconds. Discovery's `startTime` floor -- the release moment of the
    # pinned patch. This is a *discovery* bound only: rows still self-label from
    # info.gameVersion, so a slightly loose epoch costs a few wasted requests
    # rather than mislabelled data. Zero means "unset"; the crawler refuses to
    # start on it rather than quietly pulling the entire retention window and
    # filling the queue with pre-patch matches no aggregate may ever use.
    reference_patch_epoch: int = Field(0, alias="REFERENCE_PATCH_EPOCH")

    queue_id: int = Field(420, alias="QUEUE_ID")

    # ----------------------------------------------------------- rate limit --
    rate_short_requests: int = Field(20, alias="RIOT_RATE_SHORT_REQUESTS")
    rate_short_seconds: int = Field(1, alias="RIOT_RATE_SHORT_SECONDS")
    rate_long_requests: int = Field(100, alias="RIOT_RATE_LONG_REQUESTS")
    rate_long_seconds: int = Field(120, alias="RIOT_RATE_LONG_SECONDS")

    # Crawler runs below the true ceiling so on-demand viewer lookups sharing
    # the same per-region bucket are not starved (R14). At 1.0 the site appears
    # to hang under crawl load rather than erroring, which is hard to diagnose.
    crawler_utilisation: float = Field(0.8, alias="CRAWLER_UTILISATION")
    # Background lookups stop below Riot's true limit too, so the slice above
    # this ceiling is always free for interactive scoreboard requests.
    lookup_utilisation: float = Field(0.9, alias="LOOKUP_UTILISATION")

    # ------------------------------------------------------------ services --
    database_url: str = Field(..., alias="DATABASE_URL")
    # Read-only copy of the worker's corpus database (docs/WORKER_SPLIT.md).
    # Empty means counters are read from DATABASE_URL, as on a single host.
    corpus_database_url: str = Field("", alias="CORPUS_DATABASE_URL")
    redis_url: str = Field("redis://redis:6379/0", alias="REDIS_URL")

    # Bounds on the counters endpoint's in-process response cache. Both are
    # explicit so the endpoint's protection is a stated number rather than an
    # accident of whatever the process happened to allocate. A zero TTL or a
    # zero-entry cache is not "no cache to worry about": it turns every request
    # into the full nested-query read, which is the thing this exists to stop.
    counters_cache_ttl_seconds: float = Field(
        30.0, alias="COUNTERS_CACHE_TTL_SECONDS"
    )
    counters_cache_max_entries: int = Field(
        1024, alias="COUNTERS_CACHE_MAX_ENTRIES"
    )
    # Per-champion and per-pair reads (builds, level duels, items). Their data
    # also only changes when the refresh runs.
    heavy_cache_ttl_seconds: float = Field(120.0, alias="HEAVY_CACHE_TTL_SECONDS")
    counters_requests_per_minute: int = Field(
        120, alias="COUNTERS_REQUESTS_PER_MINUTE"
    )
    counters_request_burst: int = Field(30, alias="COUNTERS_REQUEST_BURST")
    api_requests_per_minute: int = Field(600, alias="API_REQUESTS_PER_MINUTE")
    api_request_burst: int = Field(120, alias="API_REQUEST_BURST")
    # Starting a lookup costs real Riot calls, so it gets its own much tighter
    # per-client limit than the general API one above.
    lookup_requests_per_minute: int = Field(6, alias="LOOKUP_REQUESTS_PER_MINUTE")
    lookup_request_burst: int = Field(10, alias="LOOKUP_REQUEST_BURST")
    # Per-client cap on cache misses for expensive counters reads, applied before
    # the shared cold-read budget so one client cannot spend it all.
    cold_read_requests_per_minute: int = Field(30, alias="COLD_READ_REQUESTS_PER_MINUTE")
    cold_read_request_burst: int = Field(10, alias="COLD_READ_REQUEST_BURST")
    # Starting rank tracking for someone is rare; keep mass enrolment slow.
    rank_tracking_starts_per_hour: int = Field(5, alias="RANK_TRACKING_STARTS_PER_HOUR")
    # A visitor waiting on Riot gets an error instead of a parked thread once the
    # shared budget would make them wait longer than this.
    interactive_riot_max_wait_seconds: float = Field(
        10.0, alias="INTERACTIVE_RIOT_MAX_WAIT_SECONDS"
    )
    # Optional Discord webhook that gets a message for each new feedback. A
    # secret: it stays in the server .env and is never logged.
    feedback_webhook_url: str = Field("", alias="FEEDBACK_WEBHOOK_URL")
    # "Wrong? Tell me" messages per visitor (burst, then per hour).
    feedback_burst: int = Field(3, alias="FEEDBACK_BURST")
    feedback_per_hour: int = Field(6, alias="FEEDBACK_PER_HOUR")
    # Upper bound for any single API database statement (milliseconds).
    api_statement_timeout_ms: int = Field(20000, alias="API_STATEMENT_TIMEOUT_MS")

    log_level: str = Field("INFO", alias="LOG_LEVEL")

    api_cors_origins_raw: str = Field(
        "http://localhost:3000", alias="API_CORS_ORIGINS"
    )

    @field_validator("crawler_utilisation", "lookup_utilisation")
    @classmethod
    def _sane_utilisation(cls, v: float) -> float:
        if not 0.0 < v <= 1.0:
            raise ValueError("utilisation must be in (0, 1]")
        return v

    @field_validator("counters_cache_ttl_seconds")
    @classmethod
    def _positive_cache_ttl(cls, v: float) -> float:
        if not isfinite(v) or v <= 0:
            raise ValueError("COUNTERS_CACHE_TTL_SECONDS must be greater than zero")
        return v

    @field_validator("counters_cache_max_entries")
    @classmethod
    def _positive_cache_entries(cls, v: int) -> int:
        if v < 1:
            raise ValueError("COUNTERS_CACHE_MAX_ENTRIES must be at least 1")
        return v

    @field_validator(
        "counters_requests_per_minute",
        "counters_request_burst",
        "api_requests_per_minute",
        "api_request_burst",
        "lookup_requests_per_minute",
        "lookup_request_burst",
        "cold_read_requests_per_minute",
        "cold_read_request_burst",
        "rank_tracking_starts_per_hour",
        "feedback_burst",
        "feedback_per_hour",
    )
    @classmethod
    def _positive_counter_request_limit(cls, v: int) -> int:
        if v < 1:
            raise ValueError("counter request limits must be at least 1")
        return v

    @property
    def corpus_regions(self) -> tuple[CorpusRegion, ...]:
        regions: list[CorpusRegion] = []
        for pair in self.corpus_platforms_raw.split(","):
            pair = pair.strip()
            if not pair:
                continue
            if ":" not in pair:
                raise ValueError(
                    f"CORPUS_PLATFORMS entry {pair!r} must be 'platform:route', "
                    "e.g. 'euw1:europe'. Platform ID and regional route are "
                    "different values and both are required."
                )
            platform, route = (p.strip() for p in pair.split(":", 1))
            if not platform or not route:
                raise ValueError(f"CORPUS_PLATFORMS entry {pair!r} is incomplete")
            regions.append(CorpusRegion(platform=platform, route=route))
        if not regions:
            raise ValueError("CORPUS_PLATFORMS is empty; at least one region required")
        return tuple(regions)

    @property
    def counter_core_platforms(self) -> frozenset[str]:
        """Corpus platforms that serve MID and HIGH as well as LOW."""
        platforms = frozenset(
            platform.strip()
            for platform in self.counter_core_platforms_raw.split(",")
            if platform.strip()
        )
        if not platforms:
            raise ValueError(
                "COUNTER_CORE_PLATFORMS is empty; MID and HIGH would have no "
                "region to serve from"
            )
        return platforms

    # Crawler ceilings, derived. Never use the raw limits for crawling -- that
    # is what leaves no headroom for viewers.
    @property
    def crawler_short_limit(self) -> int:
        return max(1, int(self.rate_short_requests * self.crawler_utilisation))

    @property
    def crawler_long_limit(self) -> int:
        return max(1, int(self.rate_long_requests * self.crawler_utilisation))

    @property
    def lookup_short_limit(self) -> int:
        return max(1, int(self.rate_short_requests * self.lookup_utilisation))

    @property
    def lookup_long_limit(self) -> int:
        return max(1, int(self.rate_long_requests * self.lookup_utilisation))

    @property
    def api_cors_origins(self) -> tuple[str, ...]:
        return tuple(
            origin.strip()
            for origin in self.api_cors_origins_raw.split(",")
            if origin.strip()
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
