"""FastAPI HTTP layer for viewer deep-history lookups."""

from __future__ import annotations

import logging
from ipaddress import ip_address, ip_network
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Header, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictStr
from starlette.exceptions import HTTPException as StarletteHTTPException

from lol_intel.riot.client import RiotKeyError, RiotNotFound, RiotUnavailable
from lol_intel.viewer.account import (
    AccountNotFound,
    InvalidRiotId,
    cached_account,
    lookup_account,
    parse_riot_id,
)
from lol_intel.viewer.card import build_player_card
from lol_intel.viewer.history import ViewerMatchStore, match_detail_from_summary
from lol_intel.viewer.jobs import ERROR_INTERNAL, run_lookup_job, submit_lookup
from lol_intel.viewer.queues import VALID_FILTERS
from lol_intel.viewer.rank import (
    fetch_rank,
    hash_token,
    lp_changes,
    rank_events,
    rank_history,
    new_token,
    platform_of,
    snapshots_from_rank,
)
from lol_intel.viewer.stats import TZ_OFFSET_MAX, TZ_OFFSET_MIN, build_history

from lol_intel.api.deps import ApiDeps, StoreSession
from lol_intel.api.rate_limit import PerClientTokenBucket
from lol_intel.counters.cache import BoundedResponseCache, TokenBucket
from lol_intel.counters.roster import CHAMPION_IDS
from lol_intel.counters.models import (
    BANDS,
    REGIONS,
    JUNGLE,
    ROLES,
    TIER_LIST_ROLES,
    TIER_LIST_BANDS,
)
from lol_intel.counters.serve import (
    build_champion_builds_response,
    build_counters_response,
    build_item_timeline_response,
    build_provisional_matchup_response,
    build_tier_list_response,
)
from lol_intel.counters.guides import guide_items, matchup_guide
from lol_intel.counters.level_duels import build_level_duel_response
from lol_intel.counters import precompute
from lol_intel.counters.bot_duos import build_bot_duos_response
from lol_intel.counters.champion_tips import build_champion_tips_response
from lol_intel.counters.jungle_guides import build_jungle_guide_response
from lol_intel.counters.support_guides import build_support_guide_response, support_tip_champion_ids
from lol_intel.feedback import CONTACT_MAX, CONTEXT_MAX, MESSAGE_MAX, Feedback, clean
from lol_intel.metrics import WebVitalSample

_LOG = logging.getLogger(__name__)

_INVALID_REQUEST = "Invalid request."
_ACCOUNT_NOT_FOUND = "No Riot account matches that Riot ID."
_JOB_NOT_FOUND = "Job not found."
_PLAYER_NOT_FOUND = "No completed lookup exists for that player."
_RIOT_UNAVAILABLE = "Riot is temporarily unavailable. Please try again shortly."
_INTERNAL_ERROR = "Internal server error."
_COUNTERS_BUSY = "Counter requests are temporarily limited. Please try again shortly."
_COUNTERS_UNAVAILABLE = "Counter data is temporarily unavailable. Please try again shortly."
_SHORTCUT_LIMIT = 6


class ApiError(Exception):
    """An error whose public representation is fixed by the API contract."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


SHARED_DATA_CACHE_CONTROL = (
    "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
)


class _MemoizedPatches:
    """A counter store whose two whole-table patch lookups are remembered."""

    def __init__(self, store: Any, cache: Any, previous_cache: Any) -> None:
        self._store = store
        self._cache = cache
        self._previous_cache = previous_cache

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    # Values are wrapped in a 1-tuple so "the answer is None" (no mature
    # earlier patch yet) is remembered too, and told apart from a cache miss.
    def serving_patch(self) -> str | None:
        key = ("patch", "serving")
        cached = self._cache.get(key)
        if cached is None:
            cached = (self._store.serving_patch(),)
            self._cache.set(key, cached)
        return cached[0]

    def previous_serving_patch(self, patch: str) -> str | None:
        key = ("patch", "previous", patch)
        cached = self._previous_cache.get(key)
        if cached is None:
            cached = (self._store.previous_serving_patch(patch),)
            self._previous_cache.set(key, cached)
        return cached[0]


class LookupRequest(BaseModel):
    # A Riot ID is a name of at most 16 characters, '#', and a tag of at most 5.
    riot_id: StrictStr = Field(max_length=100)
    full_history: StrictBool = False


class FeedbackRequest(BaseModel):
    # The page the message was sent from: a plain site path, nothing else.
    path: StrictStr = Field(pattern=r"^/[A-Za-z0-9/_-]{0,150}$", max_length=200)
    context: StrictStr | None = Field(default=None, max_length=CONTEXT_MAX)
    message: StrictStr = Field(min_length=3, max_length=MESSAGE_MAX)
    contact: StrictStr | None = Field(default=None, max_length=CONTACT_MAX)
    # Hidden from people, so only a script fills it in.
    website: StrictStr | None = Field(default=None, max_length=200)


class WebVitalRequest(BaseModel):
    metric: str = Field(pattern="^(LCP|INP|CLS)$")
    value: float = Field(ge=0, le=3_600_000)
    rating: str = Field(pattern="^(good|needs-improvement|poor)$")
    path: StrictStr = Field(min_length=1, max_length=200)


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": code, "message": message},
    )


def _job_body(job: Any) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "puuid": job.puuid,
        "status": job.status,
        "total": job.total,
        "completed": job.completed,
        "error": job.error if job.status == "FAILED" else None,
    }


def _utc_timestamp(value: datetime | None) -> str | None:
    """Return a browser-safe UTC timestamp for the counter snapshot."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# Riot puuids and match ids are URL-safe tokens. Anything else (NUL bytes, dots,
# slashes) is rejected before it can reach a query, a cache key or a Riot URL.
_ID_PATTERN = r"^[A-Za-z0-9_-]{1,100}$"
# Lookups that may wait for the worker before new ones are refused.
MAX_QUEUED_LOOKUPS = 100
_LOOKUPS_BUSY = "Too many lookups are waiting. Please try again in a minute."
_TRACKING_BUSY = "Too many tracking requests. Please try again later."
_FEEDBACK_BUSY = "Thanks, that is plenty for now. Please try again later."


def _client_key(request: Request) -> str:
    """The visitor identity used for per-client limits.

    The first X-Forwarded-For entry, which the proxy overwrites with the real
    peer address. An IPv6 client is keyed on its /64 prefix: one subscriber
    normally holds a whole /64, so keying on the full address would hand them
    billions of fresh buckets.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    raw = forwarded.split(",", 1)[0].strip()
    if not raw:
        raw = request.client.host if request.client else "unknown"
    try:
        address = ip_address(raw)
    except ValueError:
        return raw
    if address.version == 6:
        return f"{ip_network(f'{raw}/64', strict=False).network_address}/64"
    return str(address)


def _require_champion(*champion_ids: int) -> None:
    """Only champions the product knows about can mint cache keys or rows."""
    if any(champion_id not in CHAMPION_IDS for champion_id in champion_ids):
        raise ApiError(400, "invalid_request", _INVALID_REQUEST)


def create_app(
    deps: ApiDeps,
    *,
    counters_cache: BoundedResponseCache | None = None,
    counters_limiter: TokenBucket | None = None,
    api_limiter: PerClientTokenBucket | None = None,
    lookup_limiter: PerClientTokenBucket | None = None,
    cold_limiter: PerClientTokenBucket | None = None,
    tracking_limiter: PerClientTokenBucket | None = None,
    feedback_limiter: PerClientTokenBucket | None = None,
    feedback_notifier: Any = None,
    heavy_cache_ttl_seconds: float = 120.0,
) -> FastAPI:
    """Build an API from injected clients, caches, stores, and clock.

    `counters_cache` is injectable so tests can pin its bounds; production
    builds one from the settings in the entrypoint. A default is constructed
    here rather than required so a caller that only needs the viewer endpoints
    does not have to think about the counters cache at all.
    """
    response_cache = (
        counters_cache
        if counters_cache is not None
        else BoundedResponseCache(clock=deps.clock)
    )
    # Which patch is serving, and which came before it, only change when a new
    # patch matures, yet each answer scans the whole match table (about 2 s and
    # 6 s in production). The response cache above lives 30 s, so without this
    # one visitor in every half minute waited on those scans, and the rest
    # timed out behind them. Five minutes is well inside how often patches move.
    patch_cache = BoundedResponseCache(
        clock=deps.clock, max_entries=64, ttl_seconds=300.0
    )
    # Which patch came before a given one cannot change until a newer patch
    # matures, and it is the slower of the two scans, so it is kept for longer.
    previous_patch_cache = BoundedResponseCache(
        clock=deps.clock, max_entries=64, ttl_seconds=3600.0
    )

    def counters(session: Any) -> Any:
        store = session.counter_store
        return (
            None
            if store is None
            else _MemoizedPatches(store, patch_cache, previous_patch_cache)
        )

    request_limiter = (
        counters_limiter
        if counters_limiter is not None
        else TokenBucket(clock=deps.clock, capacity=30, refill_per_second=2.0)
    )
    # Per-champion and per-pair reads cost seconds of database time on the
    # busiest champions. They get their own small cache, so a flood of them
    # cannot evict the tier list or counters entries, their own shared budget,
    # and the per-client cold-read cap below.
    heavy_cache = BoundedResponseCache(
        clock=deps.clock, max_entries=512, ttl_seconds=heavy_cache_ttl_seconds
    )
    # A player's current rank changes after every game, so it keeps a short
    # cache of its own; the counters cache above may live much longer because
    # its data only changes when the refresh job runs.
    rank_cache = BoundedResponseCache(clock=deps.clock, max_entries=1024, ttl_seconds=30.0)
    # Share cards are fetched by link-preview bots in bursts; ten minutes keeps
    # one shared link to a handful of store reads and at most one rank call.
    card_cache = BoundedResponseCache(clock=deps.clock, max_entries=512, ttl_seconds=600.0)
    heavy_limiter = TokenBucket(clock=deps.clock, capacity=40, refill_per_second=3.0)
    # The rank lookup is one cheap Riot call per history view. It has its own
    # budget so heavy counters traffic cannot make it silently return nothing
    # (which would also skip saving a rank snapshot for that visit).
    rank_limiter = TokenBucket(clock=deps.clock, capacity=30, refill_per_second=2.0)

    def cold_read_allowed(request: Request) -> bool:
        if cold_limiter is None:
            return True
        # Visitors always arrive through the proxy, which sets X-Forwarded-For.
        # The web app's own server-side renders call the API directly without
        # it and would otherwise all count as one visitor; they stay bound by
        # the shared budgets below instead of a per-visitor cap.
        if "x-forwarded-for" not in request.headers:
            return True
        return cold_limiter.allow(_client_key(request))

    def stored_answer(key: str) -> dict[str, Any] | None:
        """The refresh's finished answer for this request, if it has one.

        One primary-key read on the corpus replica instead of seconds of
        aggregate queries; None (no entry, too old, or any read error) means
        build the answer live as before.
        """
        try:
            with deps.stores() as session:
                store = counters(session)
                lookup = getattr(store, "precomputed_response", None) if store is not None else None
                return lookup(key) if lookup is not None else None
        except Exception:  # noqa: BLE001 - the live path still answers
            _LOG.warning("precomputed lookup failed for %s", key)
            return None

    def heavy_read(key: Any, request: Request, build: Any) -> dict[str, Any]:
        cached = heavy_cache.get(key)
        if cached is not None:
            return cached
        producer, event = heavy_cache.reserve(key)
        if not producer:
            if event.wait(timeout=5.0):
                cached = heavy_cache.get(key)
                if cached is not None:
                    return cached
            raise ApiError(503, "counters_unavailable", _COUNTERS_UNAVAILABLE)
        if not cold_read_allowed(request) or not heavy_limiter.allow():
            heavy_cache.abandon(key)
            raise ApiError(429, "rate_limited", _COUNTERS_BUSY)
        try:
            body = build()
        except Exception:
            heavy_cache.abandon(key)
            raise
        heavy_cache.fulfill(key, body)
        return body

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if deps.fail_unfinished_on_startup:
            with deps.stores() as session:
                unfinished = session.job_store.fail_unfinished(ERROR_INTERNAL)
                if unfinished:
                    _LOG.info("marked %d unfinished lookup job(s) as failed", unfinished)
        yield
        shutdown = getattr(deps.runner, "shutdown", None)
        if callable(shutdown):
            shutdown(wait=False)

    app = FastAPI(lifespan=lifespan)

    @app.middleware("http")
    async def shared_data_cache_headers(request: Request, call_next):
        """Let browsers and a CDN keep corpus-derived answers for a few minutes.

        Everything under /api/v1/counters/ is the same for every visitor and only
        moves when the refresh job runs, so a copy a few minutes old is correct.
        Nothing personal lives there: history, rank and tracking are elsewhere
        and are never given these headers.
        """
        response = await call_next(request)
        if (
            request.method == "GET"
            and response.status_code == 200
            and request.url.path.startswith("/api/v1/counters/")
        ):
            response.headers["Cache-Control"] = SHARED_DATA_CACHE_CONTROL
        return response
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(deps.cors_origins),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "X-Rank-Token"],
    )

    @app.middleware("http")
    async def public_api_rate_limit(request: Request, call_next):
        if api_limiter is not None and request.url.path.startswith("/api/"):
            if request.url.path != "/api/healthz":
                if not api_limiter.allow(_client_key(request)):
                    response = _error_response(
                        429,
                        "rate_limited",
                        "Too many requests. Please try again shortly.",
                    )
                    response.headers["Retry-After"] = "1"
                    return response
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _: Request, __: RequestValidationError
    ) -> JSONResponse:
        return _error_response(400, "invalid_request", _INVALID_REQUEST)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        _: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _error_response(exc.status_code, "invalid_request", _INVALID_REQUEST)

    @app.exception_handler(Exception)
    async def internal_error_handler(_: Request, exc: Exception) -> JSONResponse:
        _LOG.exception("uncaught API exception")
        return _error_response(500, "internal_error", _INTERNAL_ERROR)

    @app.get("/api/healthz", include_in_schema=False)
    def healthcheck() -> dict[str, str]:
        """Cheap process-level liveness check for Compose and the proxy."""
        return {"status": "ok"}

    # Everyone gets a share of this, so a spam run cannot fill the table: a
    # handful of messages a minute site-wide is far above real use.
    feedback_global = TokenBucket(clock=deps.clock, capacity=30, refill_per_second=1 / 20)

    @app.post("/api/v1/feedback", status_code=204)
    def send_feedback(
        request: Request, payload: FeedbackRequest, background: BackgroundTasks
    ) -> Response:
        if payload.website:
            return Response(status_code=204)  # a bot filled the hidden field; drop it quietly
        if feedback_limiter is not None and not feedback_limiter.allow(_client_key(request)):
            raise ApiError(429, "rate_limited", _FEEDBACK_BUSY)
        if not feedback_global.allow():
            raise ApiError(429, "rate_limited", _FEEDBACK_BUSY)
        message = clean(payload.message, MESSAGE_MAX)
        if message is None or len(message) < 3:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        with deps.stores() as session:
            if session.feedback_store is None:
                raise ApiError(503, "metrics_unavailable", _COUNTERS_UNAVAILABLE)
            item = Feedback(
                path=payload.path,
                message=message,
                context=clean(payload.context, CONTEXT_MAX),
                contact=clean(payload.contact, CONTACT_MAX),
            )
            session.feedback_store.record(item)
        if feedback_notifier is not None:
            # After the response, so a slow alert never slows the visitor.
            background.add_task(feedback_notifier, item)
        return Response(status_code=204)

    @app.post("/api/v1/metrics/web-vitals", status_code=204)
    def record_web_vital(payload: WebVitalRequest) -> Response:
        with deps.stores() as session:
            if session.web_vital_store is None:
                raise ApiError(503, "metrics_unavailable", _COUNTERS_UNAVAILABLE)
            session.web_vital_store.record(
                WebVitalSample(
                    metric=payload.metric,
                    value=payload.value,
                    rating=payload.rating,
                    path=payload.path,
                )
            )
        return Response(status_code=204)

    @app.post("/api/v1/lookups", status_code=202)
    def start_lookup(request: Request, payload: LookupRequest) -> JSONResponse:
        # Each new lookup spends real Riot calls, so it has its own tight
        # per-client limit in front of the general API one.
        if lookup_limiter is not None and not lookup_limiter.allow(_client_key(request)):
            raise ApiError(429, "rate_limited", _LOOKUPS_BUSY)
        try:
            parse_riot_id(payload.riot_id)
        except InvalidRiotId as exc:
            raise ApiError(400, "invalid_riot_id", str(exc)) from exc

        try:
            account = lookup_account(deps.client, deps.puuid_cache, payload.riot_id)
        except AccountNotFound as exc:
            raise ApiError(404, "account_not_found", _ACCOUNT_NOT_FOUND) from exc
        except RiotUnavailable as exc:
            raise ApiError(503, "riot_unavailable", _RIOT_UNAVAILABLE) from exc
        except RiotKeyError as exc:
            raise ApiError(500, "internal_error", _INTERNAL_ERROR) from exc

        def work(job_id: str) -> None:
            try:
                with deps.stores() as worker_session:
                    run_lookup_job(
                        job_id,
                        job_store=worker_session.job_store,
                        client=deps.client,
                        route_cache=deps.route_cache,
                        match_store=worker_session.match_store,
                        puuid=account.puuid,
                        tag_line=account.tag_line,
                        full_history=payload.full_history,
                    )
            except Exception:
                # A store context can fail before run_lookup_job gets a chance
                # to apply its normal failure policy. Never leave that thread
                # failure invisible to operators.
                _LOG.exception("lookup job %s could not open its store session", job_id)

        with deps.stores() as session:
            # Asking again while the same player is already queued or running
            # reuses that job instead of queuing more Riot work.
            job = session.job_store.active_for(account.puuid, payload.full_history)
            if job is None:
                if session.job_store.count_queued() >= MAX_QUEUED_LOOKUPS:
                    raise ApiError(429, "rate_limited", _LOOKUPS_BUSY)
                job = submit_lookup(
                    session.job_store,
                    deps.runner,
                    account.puuid,
                    work,
                    tag_line=account.tag_line,
                    full_history=payload.full_history,
                )
        return JSONResponse(
            status_code=202,
            content={
                "job_id": job.job_id,
                "puuid": job.puuid,
                "status": job.status,
            },
        )

    @app.get("/api/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        with deps.stores() as session:
            job = session.job_store.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", _JOB_NOT_FOUND)
        return _job_body(job)

    @app.get("/api/v1/players/card")
    def get_player_card(response: Response, riot_id: str = Query(..., max_length=100)) -> dict[str, Any]:
        """Share-card numbers for a player the site already looked up.

        Link-preview bots fetch this, so it never starts a lookup or resolves an
        unknown Riot ID: only the cached account and stored games are used, and
        the rank is the same rate-limited, cached read the history page makes.
        """
        try:
            account = cached_account(deps.puuid_cache, riot_id)
        except InvalidRiotId as exc:
            raise ApiError(400, "invalid_riot_id", str(exc)) from exc
        if account is None:
            raise ApiError(404, "player_not_found", _PLAYER_NOT_FOUND)
        cached = card_cache.get(account.puuid)
        if cached is None:
            with deps.stores() as session:
                if session.job_store.latest_done(account.puuid) is None:
                    raise ApiError(404, "player_not_found", _PLAYER_NOT_FOUND)
                rows = session.match_store.rows_for(account.puuid)
            rank = current_rank(account.puuid, platform_of(rows))
            cached = build_player_card(account.game_name, account.tag_line, rows, rank)
            card_cache.set(account.puuid, cached)
        response.headers["Cache-Control"] = "public, max-age=300"
        # Riot IDs ignore case, so one account has many spellings: the cached
        # numbers are shared, the name is always the one this request asked for.
        return {**cached, "game_name": account.game_name, "tag_line": account.tag_line}

    @app.get("/api/v1/players/{puuid}/history")
    def get_history(
        puuid: str = Path(..., pattern=_ID_PATTERN),
        x_rank_token: str | None = Header(default=None),
        tz_offset_minutes: int = Query(
            0, ge=TZ_OFFSET_MIN, le=TZ_OFFSET_MAX
        ),
        mode: str = Query("all"),
    ) -> dict[str, Any]:
        if mode not in VALID_FILTERS:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        with deps.stores() as session:
            job = session.job_store.latest_done(puuid)
            if job is None:
                raise ApiError(404, "player_not_found", _PLAYER_NOT_FOUND)
            rows = session.match_store.rows_for(puuid)
            tracking = bool(
                session.rank_store and session.rank_store.is_tracking(puuid)
            )
            # Tracking stays on only while the browser that started it keeps
            # coming back with its token. A stranger's view cannot renew it, so
            # a squatted opt-in lapses unless the squatter keeps returning.
            if (
                tracking
                and x_rank_token
                and session.rank_store.owns(puuid, hash_token(x_rank_token))
            ):
                session.rank_store.touch(puuid)
        body = build_history(
            puuid,
            job.route,
            rows,
            tz_offset_minutes=tz_offset_minutes,
            generated_at=datetime.fromtimestamp(
                deps.clock.now(), tz=timezone.utc
            ),
            other_queue_games=bool(job.other_queue_games),
            mode=mode,
        )
        # Current rank is a convenience beside the history: when Riot cannot
        # answer, the history still loads and the page says rank is unavailable.
        body["rank"] = current_rank(puuid, platform_of(rows), tracking)
        body["rank_tracking"] = tracking
        body["rank_history"] = []
        if tracking:
            with deps.stores() as session:
                snapshots = session.rank_store.snapshots(puuid)
            changes = lp_changes(rows, snapshots)
            events = rank_events(rows, snapshots)
            body["rank_history"] = rank_history(snapshots)
            for match in body["recent_matches"]:
                match["lp_change"] = changes.get(match["match_id"])
                match["rank_event"] = events.get(match["match_id"])
        return body

    def current_rank(
        puuid: str, platform: str | None, tracking: bool = False, force: bool = False
    ) -> dict[str, Any] | None:
        if platform is None:
            return None
        cache_key = ("viewer-rank", puuid)
        cached = None if force else rank_cache.get(cache_key)
        if cached is not None:
            return cached
        if not rank_limiter.allow():
            return None
        try:
            rank = fetch_rank(deps.client, platform, puuid)
        except (RiotUnavailable, RiotKeyError):
            _LOG.warning("rank lookup failed for a history request")
            return None
        rank_cache.set(cache_key, rank)
        if tracking:
            record_snapshots(puuid, rank)
        return rank

    def record_snapshots(puuid: str, rank: dict[str, Any]) -> None:
        captured_at = datetime.fromtimestamp(deps.clock.now(), tz=timezone.utc)
        with deps.stores() as session:
            for snapshot in snapshots_from_rank(rank, captured_at):
                session.rank_store.save_if_changed(puuid, snapshot)

    @app.post("/api/v1/players/{puuid}/rank-tracking")
    def start_rank_tracking(
        request: Request, puuid: str = Path(..., pattern=_ID_PATTERN)
    ) -> dict[str, Any]:
        if tracking_limiter is not None and not tracking_limiter.allow(_client_key(request)):
            raise ApiError(429, "rate_limited", _TRACKING_BUSY)
        with deps.stores() as session:
            job = session.job_store.latest_done(puuid)
            if job is None:
                raise ApiError(404, "player_not_found", _PLAYER_NOT_FOUND)
            rows = session.match_store.rows_for(puuid)
            token = new_token()
            owned = session.rank_store.start_tracking(puuid, hash_token(token))
        platform = platform_of(rows)
        if platform is not None:
            # Take the first snapshot now, bypassing the cache so it is current.
            current_rank(puuid, platform, True, force=True)
        # The token is shown once. When someone else already tracks this player
        # no token is issued: only the browser that started it can stop it.
        return {"rank_tracking": True, "token": token if owned else None}

    @app.delete("/api/v1/players/{puuid}/rank-tracking")
    def stop_rank_tracking(
        puuid: str, x_rank_token: str | None = Header(default=None)
    ) -> dict[str, Any]:
        with deps.stores() as session:
            stopped = session.rank_store.stop_tracking(
                puuid, hash_token(x_rank_token or "")
            )
        if not stopped:
            raise ApiError(
                403,
                "forbidden",
                "Tracking can only be stopped from the browser that started it.",
            )
        return {"rank_tracking": False}

    @app.get("/api/v1/players/{puuid}/matches/{match_id}")
    def get_match_detail(
        puuid: str = Path(..., pattern=_ID_PATTERN),
        match_id: str = Path(..., pattern=_ID_PATTERN),
    ) -> dict[str, Any]:
        """Fetch one expanded scoreboard on demand without persisting players."""
        with deps.stores() as session:
            job = session.job_store.latest_done(puuid)
            known = session.match_store.known_match_ids(puuid, [match_id])
        if job is None or job.route is None or match_id not in known:
            raise ApiError(404, "player_not_found", _PLAYER_NOT_FOUND)

        cache_key = ("viewer-match-detail", match_id, puuid)
        cached = response_cache.get(cache_key)
        if cached is not None:
            return cached
        if not request_limiter.allow():
            raise ApiError(429, "rate_limited", _COUNTERS_BUSY)

        try:
            body = deps.client.get(
                region=job.route,
                method="match-v5.getMatch",
                url=(
                    f"https://{job.route}.api.riotgames.com/lol/match/v5/"
                    f"matches/{match_id}"
                ),
            )
            detail = match_detail_from_summary(
                body, expected_match_id=match_id, viewer_puuid=puuid
            )
        except RiotNotFound as exc:
            raise ApiError(404, "player_not_found", _PLAYER_NOT_FOUND) from exc
        except RiotUnavailable as exc:
            raise ApiError(503, "riot_unavailable", _RIOT_UNAVAILABLE) from exc
        except RiotKeyError as exc:
            raise ApiError(500, "internal_error", _INTERNAL_ERROR) from exc
        response_cache.set(cache_key, detail)
        return detail

    @app.get("/api/v1/counters/shortcuts")
    def get_counter_shortcuts(
        role: str = Query(...), band: str = Query(...)
    ) -> dict[str, Any]:
        """Most-played enemy champions for the lane and band currently chosen."""
        if role not in ROLES or band not in BANDS:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        cache_key = ("shortcuts", role, band)
        cached = response_cache.get(cache_key)
        if cached is not None:
            return cached
        stored = stored_answer(precompute.shortcuts_key(role, band))
        if stored is not None:
            response_cache.set(cache_key, stored)
            return stored
        with deps.stores() as session:
            if counters(session) is None:
                raise ApiError(500, "internal_error", _INTERNAL_ERROR)
            patch = counters(session).serving_patch()
            champion_ids = (
                []
                if patch is None
                else counters(session).popular_champion_ids(
                    patch, role, band, _SHORTCUT_LIMIT
                )
            )
            # Which enemies have any pair data at all. Popularity alone sends a
            # viewer to matchups whose pairs are all withheld, which reads as a
            # broken feature; this list is the one that shows it working.
            pair_ready = (
                []
                if patch is None
                else counters(session).pair_ready_opponent_ids(patch, role)
            )
        body = {
            "patch": patch,
            "role": role,
            "band": band,
            "champion_ids": champion_ids,
            "pair_ready_champion_ids": list(pair_ready),
        }
        response_cache.set(cache_key, body)
        return body

    @app.get("/api/v1/counters/guides/items")
    def get_guide_items() -> dict[str, list[dict[str, Any]]]:
        return {"items": guide_items()}

    @app.post("/api/v1/counters/unavailable-requests")
    def record_unavailable_champion_request(
        champion_id: int = Query(..., ge=1),
        role: str = Query(...),
    ) -> dict[str, Any]:
        """Keep a durable count of a lane request the served corpus lacks."""
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(champion_id)
        with deps.stores() as session:
            store = session.unavailable_champion_request_store
            if store is None:
                raise ApiError(500, "internal_error", _INTERNAL_ERROR)
            request_count = store.record(champion_id=champion_id, role=role)
        return {
            "champion_id": champion_id,
            "role": role,
            "request_count": request_count,
        }

    @app.get("/api/v1/counters/guides/{champion_id}/{enemy_champion_id}")
    def get_matchup_guide(
        champion_id: int = Path(..., ge=1),
        enemy_champion_id: int = Path(..., ge=1),
        role: str = Query(...),
    ) -> dict[str, Any]:
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        guide = matchup_guide(role, champion_id, enemy_champion_id)
        if guide is None:
            raise ApiError(404, "invalid_request", "No guide is available for this matchup.")
        return guide

    @app.get("/api/v1/counters/tier-list")
    def get_tier_list(
        request: Request,
        role: str = Query(...),
        band: str = Query(...),
        region: str = Query("ALL"),
    ) -> dict[str, Any]:
        """Every champion's win rate in one role, band and server, with its
        delta from the mature patch before this one.

        A literal path segment ("tier-list"), not a champion id, so it is
        registered ahead of the `{enemy_champion_id}` routes below for a
        reader's sake even though FastAPI's int converter would never confuse
        the two. Cached and rate-limited the same way `get_counters` is: the
        whole roster for one role, band and server is the same read for every
        visitor, and there are only 48 such reads (three roles, four tier-list
        band choices, four servers) to ever hold at once.
        """
        if (
            role not in TIER_LIST_ROLES
            or band not in TIER_LIST_BANDS
            or region not in REGIONS
        ):
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)

        cache_key = ("tier-list", role, band, region)
        cached = response_cache.get(cache_key)
        if cached is not None:
            return cached
        stored = stored_answer(precompute.tier_list_key(role, band, region))
        if stored is not None:
            response_cache.set(cache_key, stored)
            return stored

        producer, event = response_cache.reserve(cache_key)
        if not producer:
            if event.wait(timeout=5.0):
                cached = response_cache.get(cache_key)
                if cached is not None:
                    return cached
            raise ApiError(503, "counters_unavailable", _COUNTERS_UNAVAILABLE)

        if not cold_read_allowed(request) or not request_limiter.allow():
            response_cache.abandon(cache_key)
            raise ApiError(429, "rate_limited", _COUNTERS_BUSY)

        try:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                body = build_tier_list_response(
                    counters(session), role=role, band=band, region=region
                )
                body["refreshed_at"] = _utc_timestamp(
                    counters(session).last_refresh_at()
                )
        except Exception:
            response_cache.abandon(cache_key)
            raise
        response_cache.fulfill(cache_key, body)
        return body

    @app.get("/api/v1/counters/bot-duos")
    def get_bot_duos(request: Request) -> dict[str, Any]:
        """Best supports for each ADC over the newest patches (counters/bot_duos.py).

        One answer for every visitor, so it is cached, precomputed by the
        refresh, and single-flight like the tier list.
        """
        cache_key = ("bot-duos",)
        cached = response_cache.get(cache_key)
        if cached is not None:
            return cached
        stored = stored_answer(precompute.BOT_DUOS_KEY)
        if stored is not None:
            response_cache.set(cache_key, stored)
            return stored

        producer, event = response_cache.reserve(cache_key)
        if not producer:
            if event.wait(timeout=5.0):
                cached = response_cache.get(cache_key)
                if cached is not None:
                    return cached
            raise ApiError(503, "counters_unavailable", _COUNTERS_UNAVAILABLE)
        if not cold_read_allowed(request) or not request_limiter.allow():
            response_cache.abandon(cache_key)
            raise ApiError(429, "rate_limited", _COUNTERS_BUSY)
        try:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                body = build_bot_duos_response(counters(session))
                body["refreshed_at"] = _utc_timestamp(counters(session).last_refresh_at())
        except Exception:
            response_cache.abandon(cache_key)
            raise
        response_cache.fulfill(cache_key, body)
        return body

    @app.get("/api/v1/counters/published")
    def get_published_counters(role: str = Query(...)) -> dict[str, Any]:
        """Enemies whose counters page lists at least one pick, for the sitemap.

        A page with nothing to list is thin content, so the sitemap leaves it
        out and the page marks itself noindex. The refresh job works the answer
        out (it builds every page) and this only reads it. `ready` is false
        until the first refresh after a patch has stored it.
        """
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        with deps.stores() as session:
            if counters(session) is None:
                raise ApiError(500, "internal_error", _INTERNAL_ERROR)
            store = counters(session)
            patch = store.serving_patch()
            ids, checked = (
                ([], 0) if patch is None else store.published_counter_ids(patch, role)
            )
        return {
            "patch": patch,
            "role": role,
            "champion_ids": ids,
            "checked": checked,
            "ready": checked > 0,
        }

    @app.get("/api/v1/counters/champion-builds")
    def get_champion_builds(
        request: Request,
        role: str = Query(...),
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """Contract 4.3: the builds and runes this champion actually takes,
        high elo, any lane opponent.

        A literal path segment for the same reason `tier-list` is one. This is
        a whole-champion scan (tens of thousands of purchase rows for the most
        played champions), so it is cached, single-flight and throttled like the
        other cold reads: the answer only changes when the counters refresh.
        """
        # Jungle builds come from the jungler's own rows (migration 0036).
        if role not in ROLES and role != JUNGLE:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(champion_id)

        def build() -> dict[str, Any]:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                body = build_champion_builds_response(
                    counters(session), role=role, champion_id=champion_id
                )
                body["refreshed_at"] = _utc_timestamp(
                    counters(session).last_refresh_at()
                )
                return body

        cache_key = ("champion-builds", role, champion_id)
        if heavy_cache.get(cache_key) is None:
            stored = stored_answer(precompute.champion_builds_key(role, champion_id))
            if stored is not None:
                heavy_cache.set(cache_key, stored)
                return stored
        return heavy_read(cache_key, request, build)

    @app.get("/api/v1/counters/jungle-guide")
    def get_jungle_guide(
        request: Request,
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """A jungle champion page: measured jungler matchups and the
        hand-written tips (counters/jungle_guides.py). Precomputed by the
        refresh and cached like the other per-champion reads."""
        _require_champion(champion_id)

        def build() -> dict[str, Any]:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                body = build_jungle_guide_response(counters(session), champion_id)
                body["refreshed_at"] = _utc_timestamp(counters(session).last_refresh_at())
                return body

        cache_key = ("jungle-guide", champion_id)
        if heavy_cache.get(cache_key) is None:
            stored = stored_answer(precompute.jungle_guide_key(champion_id))
            if stored is not None:
                heavy_cache.set(cache_key, stored)
                return stored
        return heavy_read(cache_key, request, build)

    @app.get("/api/v1/counters/champion-tips")
    def get_champion_tips(
        role: str = Query(...),
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """Hand-written tips for a top or mid champion page (no database read)."""
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(champion_id)
        return build_champion_tips_response(role, champion_id)

    @app.get("/api/v1/counters/support-guides")
    def list_support_guides() -> dict[str, Any]:
        """Champion ids with hand-written support tips (the sitemap's list)."""
        return {"champion_ids": support_tip_champion_ids()}

    @app.get("/api/v1/counters/support-guide")
    def get_support_guide(
        request: Request,
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """A support champion page: measured lane matchups, ADC partners and
        the hand-written tips (counters/support_guides.py). Precomputed by the
        refresh and cached like the jungle pages."""
        _require_champion(champion_id)

        def build() -> dict[str, Any]:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                body = build_support_guide_response(counters(session), champion_id)
                body["refreshed_at"] = _utc_timestamp(counters(session).last_refresh_at())
                return body

        cache_key = ("support-guide", champion_id)
        if heavy_cache.get(cache_key) is None:
            stored = stored_answer(precompute.support_guide_key(champion_id))
            if stored is not None:
                heavy_cache.set(cache_key, stored)
                return stored
        return heavy_read(cache_key, request, build)

    @app.get("/api/v1/counters/{enemy_champion_id}/items")
    def get_counter_items(
        request: Request,
        enemy_champion_id: int = Path(..., ge=1),
        role: str = Query(...),
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """Contract 4.1: when high elo buys what, in this exact matchup.

        Not folded into the counters response: it is asked for only when a
        viewer opens that card. It is cached briefly and throttled like the
        other cold reads, because the busiest pairs return thousands of rows.
        """
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(champion_id, enemy_champion_id)

        def build() -> dict[str, Any]:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                body = build_item_timeline_response(
                    counters(session),
                    role=role,
                    champion_id=champion_id,
                    enemy_champion_id=enemy_champion_id,
                )
                body["refreshed_at"] = _utc_timestamp(
                    counters(session).last_refresh_at()
                )
                return body

        return heavy_read(
            ("items", role, champion_id, enemy_champion_id), request, build
        )

    @app.get("/api/v1/counters/{enemy_champion_id}/levels")
    def get_level_duels(
        request: Request,
        enemy_champion_id: int = Path(..., ge=1),
        role: str = Query(...),
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """Contract 4.4: who wins the same-level 1v1 in this lane, per level."""
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(champion_id, enemy_champion_id)

        def build() -> dict[str, Any]:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                return build_level_duel_response(
                    counters(session),
                    role=role,
                    champion_id=champion_id,
                    enemy_champion_id=enemy_champion_id,
                )

        return heavy_read(
            ("level-duels", role, champion_id, enemy_champion_id), request, build
        )

    @app.get("/api/v1/counters/{enemy_champion_id}/provisional")
    def get_provisional_matchup(
        enemy_champion_id: int = Path(..., ge=1),
        role: str = Query(...),
        champion_id: int = Query(..., ge=1),
    ) -> dict[str, Any]:
        """Raw under-floor pair data, requested deliberately by the viewer."""
        if role not in ROLES:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(champion_id, enemy_champion_id)
        with deps.stores() as session:
            if counters(session) is None:
                raise ApiError(500, "internal_error", _INTERNAL_ERROR)
            body = build_provisional_matchup_response(
                counters(session),
                role=role,
                champion_id=champion_id,
                enemy_champion_id=enemy_champion_id,
            )
        return body

    @app.get("/api/v1/counters/{enemy_champion_id}")
    def get_counters(
        request: Request,
        enemy_champion_id: int = Path(..., ge=1),
        role: str = Query(...),
        band: str = Query(...),
    ) -> dict[str, Any]:
        if role not in ROLES or band not in BANDS:
            raise ApiError(400, "invalid_request", _INVALID_REQUEST)
        _require_champion(enemy_champion_id)

        # Bounded by entry count and TTL (counters/cache.py). The key is the
        # whole request: two viewers asking about the same champion, role and
        # band get the same body, and the cached body already carries the
        # patch it was built from, so a stale entry is labelled as stale
        # rather than silently relabelled.
        cache_key = (role, band, enemy_champion_id)
        cached = response_cache.get(cache_key)
        if cached is not None:
            return cached
        stored = stored_answer(precompute.counters_key(role, band, enemy_champion_id))
        if stored is not None:
            response_cache.set(cache_key, stored)
            return stored

        # A miss has one producer. Other simultaneous requests for the same
        # page wait for its response instead of repeating the read chain.
        producer, event = response_cache.reserve(cache_key)
        if not producer:
            if event.wait(timeout=5.0):
                cached = response_cache.get(cache_key)
                if cached is not None:
                    return cached
            raise ApiError(503, "counters_unavailable", _COUNTERS_UNAVAILABLE)

        # A caller can cycle arbitrary champion ids to evade a response cache.
        # This fixed, process-wide budget bounds cold database work without
        # trusting a spoofable forwarded-client header.
        if not cold_read_allowed(request) or not request_limiter.allow():
            response_cache.abandon(cache_key)
            raise ApiError(429, "rate_limited", _COUNTERS_BUSY)

        try:
            with deps.stores() as session:
                if counters(session) is None:
                    raise ApiError(500, "internal_error", _INTERNAL_ERROR)
                # The store reads through this session's connection, so the response
                # has to be assembled before the context closes.
                body = build_counters_response(
                    counters(session),
                    role=role,
                    band=band,
                    enemy_champion_id=enemy_champion_id,
                )
                body["refreshed_at"] = _utc_timestamp(
                    counters(session).last_refresh_at()
                )
        except Exception:
            response_cache.abandon(cache_key)
            raise
        response_cache.fulfill(cache_key, body)
        return body

    return app
