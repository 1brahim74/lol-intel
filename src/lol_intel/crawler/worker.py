"""Corpus A worker (S1-H / P1-8).

One API call per match: fetch the summary, pull the four laners out of it, write
`match` + `lane_matchup`, mark the queue row. No timeline, no second request --
Corpus B is Phase 2 and nothing here may reach for it.

Four rules from the plan drive almost every decision below.

**`patch` comes from the match, never from config.** `info.gameVersion` is
truncated to major.minor on arrival, so every row self-labels. That is what makes
the section 9.1 rollover a pure serving decision with no crawler logic: when the
reference patch moves, the crawler does not change, it simply starts writing rows
with a new label. A patch read from config would mislabel every row crawled
across a rollover boundary, and nothing downstream would notice until Phase 5.

**`is_corpus = TRUE` is set here and nowhere else.** Every on-demand viewer
lookup from Phase 3 onward leaves the FALSE default, which is what keeps
arbitrary-region viewer matches out of the EUW/KR baselines (R13).

**Roles are validated, never inferred.** `teamPosition` is Riot's inference and
it comes back empty or wrong on a real fraction of games -- role swaps, invades,
off-meta picks. We require exactly one TOP and one MIDDLE per team and skip
anything else. Re-deriving roles from position data is a research project and it
would become the whole sprint.

**Short games are dropped.** A four-minute remake has 0 CS at 10:00 and would
poison every p50 computed from it.

Skips are a normal operating condition, not a bug. What matters is that the rate
stays low and that someone has actually looked at it -- hence distinct statuses
rather than one FAILED bucket.

**Failures are split the same way, for a different reason (S2-A).** `FAILED` now
means specifically "transient -- worth trying again": Riot's own 5xx and a
malformed response body. Everything permanent gets its own status --
`NOT_FOUND` (past retention, will never exist), `BAD_REQUEST` (our request was
wrong; the client's own docstring says retrying cannot fix it), `MALFORMED`
(the match's own data is unusable, e.g. an unparseable patch string), and
`NO_REGION` (queued under a platform no longer in the corpus config). Lumping
any of these into `FAILED` would mean `requeue_failed()` spends real budget
retrying a row that will fail identically forever.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Protocol, Sequence

from lol_intel.config import CorpusRegion
from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.riot.client import (
    RiotClient,
    RiotBadRequest,
    RiotNotFound,
    RiotUnavailable,
)

# The two roles this project is about. Riot spells mid "MIDDLE" in teamPosition.
ROLES: tuple[str, ...] = ("TOP", "MIDDLE")
# Collected separately, as duos (see build_bot_lane); not part of ROLES, which the
# top/mid aggregates and the skip rule depend on.
BOT_ROLES: tuple[str, ...] = ("BOTTOM", "UTILITY")
TEAMS: tuple[int, ...] = (100, 200)

# Anything shorter is a remake or an early surrender. Five minutes is the
# threshold the plan sets; below it the per-minute metrics are meaningless
# rather than merely noisy.
MIN_DURATION_S = 300

# Item slots on a participant. 0-5 are the build, 6 is the trinket; all seven
# are stored because "final items" that silently omit the trinket would be a
# quiet lie in any Phase 7 build analysis.
ITEM_SLOTS = 7

# Total tries (the original attempt plus requeues) a FAILED row gets before
# requeue_failed() gives up on it as DEAD. 3 survives a short Riot incident
# without letting one poisoned id spin forever.
MAX_ATTEMPTS = 3


# ---------------------------------------------------------------- statuses --
# These are written to crawl_queue.status verbatim, so they match the values
# documented in migration 0001.
DONE = "DONE"

# Transient -- requeue_failed() (S2-A) moves these back to PENDING while
# attempts < MAX_ATTEMPTS, then to DEAD. Nothing else may return this status;
# a permanent condition returned as FAILED would get retried forever for no
# benefit.
FAILED = "FAILED"
DEAD = "DEAD"

# Permanent, one per distinct cause -- never touched by requeue_failed().
NOT_FOUND = "NOT_FOUND"        # 404: past Riot's retention window
BAD_REQUEST = "BAD_REQUEST"    # 4xx that is our fault; retrying cannot fix it
MALFORMED = "MALFORMED"        # response parsed, but this match's data is unusable
NO_REGION = "NO_REGION"        # queued under a platform no longer crawled

SKIPPED_ROLES = "SKIPPED_ROLES"
SKIPPED_SHORT = "SKIPPED_SHORT"
SKIPPED_QUEUE = "SKIPPED_QUEUE"

# Every status FAILED can transition to (DEAD, via requeue_failed()) plus
# every status a FAILED row must never be confused with. Consumed directly by
# tests/test_db_stores.py's SQL-shape check, so a status added here without
# updating REQUEUE_TRANSIENT/GIVE_UP_ON_TRANSIENT's WHERE clauses fails that
# test instead of shipping a query that silently retries a permanent failure.
TERMINAL_FAILURE_STATUSES = (NOT_FOUND, BAD_REQUEST, MALFORMED, NO_REGION, DEAD)


class MatchParseError(ValueError):
    """The summary is well-formed JSON but not a match we can use."""

    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True, slots=True)
class MatchRow:
    match_id: str
    platform: str
    queue_id: int
    patch: str
    band: str
    game_start: datetime
    game_duration_s: int
    has_timeline: bool = False
    # The crawler is the only write path allowed to set this TRUE.
    is_corpus: bool = True


@dataclass(frozen=True, slots=True)
class LaneMatchupRow:
    match_id: str
    participant_id: int
    puuid: str
    role: str
    band: str
    patch: str
    platform: str
    champion_id: int
    opponent_id: int
    win: bool
    gold_earned: int
    cs: int
    kills: int
    deaths: int
    assists: int
    dmg_to_champs: int
    vision_score: int
    # Free in the summary, and a full re-crawl to add later. Stored from day one
    # even though nothing reads them until Phase 5/7.
    primary_style: int | None = None
    sub_style: int | None = None
    keystone_id: int | None = None
    perk_ids: tuple[int, ...] = ()
    summoner1_id: int | None = None
    summoner2_id: int | None = None
    final_items: tuple[int, ...] = ()
    # Corpus B fills this from the timeline at Phase 2. NULL here is expected.
    laning_end_s: int | None = None


@dataclass(frozen=True, slots=True)
class BotLaneRow:
    """One team's bot lane in one game: our ADC and support, theirs, and the result."""

    match_id: str
    team_id: int
    platform: str
    patch: str
    band: str
    adc_id: int
    support_id: int
    enemy_adc_id: int
    enemy_support_id: int
    win: bool


@dataclass(frozen=True, slots=True)
class JungleRow:
    """One team's jungler in one game, and the enemy jungler. No player id."""

    match_id: str
    team_id: int
    platform: str
    patch: str
    band: str
    champion_id: int
    enemy_champion_id: int
    win: bool
    kills: int
    deaths: int
    assists: int
    gold_earned: int
    jungle_cs: int
    dmg_to_champs: int
    vision_score: int
    game_duration_s: int
    summoner1_id: int | None = None
    summoner2_id: int | None = None
    # For jungle builds (migration 0036): the timeline keeps this participant's
    # purchases, and the rune page is stored like lane_matchup's.
    participant_id: int | None = None
    primary_style: int | None = None
    sub_style: int | None = None
    keystone_id: int | None = None
    perk_ids: tuple[int, ...] = ()


class MatchStore(Protocol):
    """Persistence for one ingested match.

    `save` must write the match row and its four matchup rows in a single
    transaction. A partial write would leave a match with fewer than four
    laners, which is exactly what the S1-H acceptance query looks for.
    """

    def save(
        self,
        match: MatchRow,
        matchups: Sequence[LaneMatchupRow],
        bot_lane: Sequence[BotLaneRow] = (),
        jungle: Sequence[JungleRow] = (),
    ) -> None: ...


class QueueStore(Protocol):
    """The crawl_queue side of the worker's work."""

    def claim_pending(self, limit: int) -> Sequence[QueuedMatch]: ...

    def mark(self, match_id: str, status: str) -> None: ...

    def requeue_failed(self, max_attempts: int) -> dict[str, int]:
        """Sweep every FAILED row: back to PENDING while attempts <
        max_attempts, else to the terminal DEAD. Returns
        {"requeued": n, "dead": n}.

        Must touch FAILED rows only. NOT_FOUND, BAD_REQUEST, MALFORMED and
        NO_REGION are permanent by construction (see the module docstring) and
        this sweep is not what decides that -- ingest_match()/run_once() already
        did, at the moment each status was assigned.
        """
        ...


class InMemoryMatchStore:
    """Test double, and a faithful one: it is idempotent on the same primary
    keys the schema has, which is what the real store's ON CONFLICT DO NOTHING
    does.

    Mirroring that rather than raising is deliberate. A worker can crash between
    claiming a queue row and marking it, leaving the row PENDING and the match
    re-ingested on restart -- and the sprint exit gate requires that to produce
    zero duplicate rows. A double that raised instead would fail a scenario
    production handles, and would never exercise the one that matters.
    """

    def __init__(self) -> None:
        self.matches: dict[str, MatchRow] = {}
        self.matchups: dict[tuple[str, int], LaneMatchupRow] = {}
        self.bot_lane: dict[tuple[str, int], BotLaneRow] = {}
        self.jungle: dict[tuple[str, int], JungleRow] = {}
        self.saves = 0

    def save(
        self,
        match: MatchRow,
        matchups: Sequence[LaneMatchupRow],
        bot_lane: Sequence[BotLaneRow] = (),
        jungle: Sequence[JungleRow] = (),
    ) -> None:
        self.saves += 1
        if match.match_id in self.matches:
            return
        # Committed together, the way the real transaction must be.
        self.matches[match.match_id] = match
        for row in matchups:
            self.matchups.setdefault((row.match_id, row.participant_id), row)
        for duo in bot_lane:
            self.bot_lane.setdefault((duo.match_id, duo.team_id), duo)
        for row in jungle:
            self.jungle.setdefault((row.match_id, row.team_id), row)

    def rows_for(self, match_id: str) -> list[LaneMatchupRow]:
        return [r for r in self.matchups.values() if r.match_id == match_id]


class InMemoryQueueStore:
    """Test double for crawl_queue, including the PENDING claim.

    Tracks `attempts` the same way the real MARK_STATUS does -- incremented on
    every mark(), regardless of status -- because requeue_failed()'s decision
    (retry vs. DEAD) depends on it being accurate, not merely present.
    """

    def __init__(self, rows: Iterable[QueuedMatch] = ()) -> None:
        self.rows: dict[str, QueuedMatch] = {r.match_id: r for r in rows}
        self.status: dict[str, str] = {mid: "PENDING" for mid in self.rows}
        self.attempts: dict[str, int] = {mid: 0 for mid in self.rows}

    def claim_pending(self, limit: int) -> list[QueuedMatch]:
        pending = [
            row for mid, row in self.rows.items() if self.status.get(mid) == "PENDING"
        ]
        return pending[:limit]

    def mark(self, match_id: str, status: str) -> None:
        self.status[match_id] = status
        self.attempts[match_id] = self.attempts.get(match_id, 0) + 1

    def requeue_failed(self, max_attempts: int) -> dict[str, int]:
        requeued = dead = 0
        for mid in list(self.status):
            if self.status[mid] != FAILED:
                continue
            if self.attempts.get(mid, 0) >= max_attempts:
                self.status[mid] = DEAD
                dead += 1
            else:
                self.status[mid] = "PENDING"
                requeued += 1
        return {"requeued": requeued, "dead": dead}

    def pending_by_slice(self) -> dict[tuple[str, str], int]:
        out: dict[tuple[str, str], int] = {}
        for mid, row in self.rows.items():
            if self.status.get(mid) == "PENDING":
                key = (row.platform, row.band)
                out[key] = out.get(key, 0) + 1
        return out

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for status in self.status.values():
            out[status] = out.get(status, 0) + 1
        return out


@dataclass
class IngestReport:
    """What one pass did. Printed rather than inferred from row counts, because
    a skip rate nobody looks at is a skip rate nobody fixes."""

    counts: dict[str, int] = field(default_factory=dict)

    def record(self, status: str) -> None:
        self.counts[status] = self.counts.get(status, 0) + 1

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def skip_rate(self) -> float:
        if not self.total:
            return 0.0
        skipped = sum(
            self.counts.get(s, 0)
            for s in (SKIPPED_ROLES, SKIPPED_SHORT, SKIPPED_QUEUE)
        )
        return skipped / self.total


# ------------------------------------------------------------------ parsing --
def patch_of(game_version: str) -> str:
    """"26.17.123.4567" -> "26.17".

    Truncating to major.minor is what lets aggregates group by patch at all;
    Riot's build and revision components change several times within one live
    patch and would fragment every bucket.
    """
    parts = str(game_version).split(".")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        # Permanent, not transient: a re-fetch returns the exact same string.
        # Returning FAILED here would have requeue_failed() retry this match
        # forever for no benefit (S2-A).
        raise MatchParseError(MALFORMED, f"unparseable gameVersion: {game_version!r}")
    return f"{parts[0]}.{parts[1]}"


def duration_seconds(info: dict[str, Any]) -> int:
    """`gameDuration` changed units at patch 11.20 and the field did not.

    Riot's documented discriminator is `gameEndTimestamp`: when it is present
    the duration is seconds, when it is absent the duration is milliseconds.
    The pinned reference patch is far past 11.20 so this should always take the
    seconds branch -- it is handled anyway because the failure is silent and
    absurd in both directions (a 30-minute game read as 1.8s would be dropped as
    a remake; a remake read as 240,000s would sail through).
    """
    raw = int(info.get("gameDuration", 0))
    if info.get("gameEndTimestamp") is None:
        return raw // 1000
    return raw


def _perk_fields(participant: dict[str, Any]) -> dict[str, Any]:
    """Flatten the nested perks blob into the columns the schema has.

    Styles are read by `description` rather than by position: relying on
    styles[0] being primary is an assumption about ordering that Riot has never
    promised, and a swapped pair would mislabel every rune row.
    """
    perks = participant.get("perks") or {}
    styles = perks.get("styles") or []

    primary = None
    sub = None
    for style in styles:
        description = style.get("description")
        if description == "primaryStyle":
            primary = style
        elif description == "subStyle":
            sub = style
    if primary is None and styles:
        primary = styles[0]
    if sub is None and len(styles) > 1:
        sub = styles[1]

    keystone = None
    if primary:
        selections = primary.get("selections") or []
        if selections:
            keystone = selections[0].get("perk")

    perk_ids: list[int] = []
    for style in styles:
        for selection in style.get("selections") or []:
            perk = selection.get("perk")
            if perk is not None:
                perk_ids.append(int(perk))

    return {
        "primary_style": primary.get("style") if primary else None,
        "sub_style": sub.get("style") if sub else None,
        "keystone_id": keystone,
        "perk_ids": tuple(perk_ids),
    }


def _final_items(participant: dict[str, Any]) -> tuple[int, ...]:
    return tuple(int(participant.get(f"item{slot}", 0) or 0) for slot in range(ITEM_SLOTS))


def _cs(participant: dict[str, Any]) -> int:
    """Lane CS is minions plus jungle camps.

    A mid laner who cleared a scuttle and two raptors has farmed that gold; a CS
    number that counts only lane minions understates exactly the players who
    play the lane well.
    """
    return int(participant.get("totalMinionsKilled", 0) or 0) + int(
        participant.get("neutralMinionsKilled", 0) or 0
    )


def select_laners(participants: Sequence[dict[str, Any]]) -> dict[tuple[int, str], dict]:
    """Return the four laners, keyed by (teamId, role).

    Raises `MatchParseError(SKIPPED_ROLES)` unless there is exactly one TOP and
    exactly one MIDDLE on each team. Anything else is Riot's role inference
    having failed, and the plan is explicit that the response is to skip the
    match rather than to guess.
    """
    found: dict[tuple[int, str], list[dict]] = {}
    for participant in participants:
        role = participant.get("teamPosition") or ""
        if role not in ROLES:
            continue
        team = int(participant.get("teamId", 0))
        if team not in TEAMS:
            continue
        found.setdefault((team, role), []).append(participant)

    laners: dict[tuple[int, str], dict] = {}
    for team in TEAMS:
        for role in ROLES:
            matches = found.get((team, role), [])
            if len(matches) != 1:
                raise MatchParseError(
                    SKIPPED_ROLES,
                    f"expected exactly one {role} on team {team}, found "
                    f"{len(matches)}",
                )
            laners[(team, role)] = matches[0]
    return laners


def build_bot_lane(
    participants: Sequence[dict[str, Any]], queued: QueuedMatch, patch: str
) -> list[BotLaneRow]:
    """Each team's ADC and support, when both teams have exactly one of each.

    Unlike the top and mid rows this never skips the match: a game whose bot
    roles are ambiguous simply contributes no bot-lane rows, and it is still
    ingested for top and mid. Roles are Riot's `teamPosition` (BOTTOM, UTILITY),
    never guessed.
    """
    found: dict[tuple[int, str], list[dict]] = {}
    for participant in participants:
        role = participant.get("teamPosition") or ""
        team = int(participant.get("teamId", 0) or 0)
        if role in BOT_ROLES and team in TEAMS:
            found.setdefault((team, role), []).append(participant)
    for team in TEAMS:
        for role in BOT_ROLES:
            if len(found.get((team, role), [])) != 1:
                return []

    def champion(team: int, role: str) -> int:
        return int(found[(team, role)][0].get("championId", 0) or 0)

    rows = []
    for team in TEAMS:
        enemy = 200 if team == 100 else 100
        ids = (
            champion(team, "BOTTOM"),
            champion(team, "UTILITY"),
            champion(enemy, "BOTTOM"),
            champion(enemy, "UTILITY"),
        )
        if not all(ids):
            return []
        rows.append(
            BotLaneRow(
                match_id=queued.match_id,
                team_id=team,
                platform=queued.platform,
                patch=patch,
                band=queued.band,
                adc_id=ids[0],
                support_id=ids[1],
                enemy_adc_id=ids[2],
                enemy_support_id=ids[3],
                win=bool(found[(team, "BOTTOM")][0].get("win", False)),
            )
        )
    return rows


def build_jungle(
    participants: Sequence[dict[str, Any]],
    queued: QueuedMatch,
    patch: str,
    duration_s: int,
) -> list[JungleRow]:
    """Each team's jungler, when both teams have exactly one JUNGLE.

    Like the bot-lane rows this never skips the match: an ambiguous jungle just
    contributes no rows. Roles are Riot's `teamPosition`, never guessed.
    """
    found: dict[int, list[dict]] = {}
    for participant in participants:
        team = int(participant.get("teamId", 0) or 0)
        if (participant.get("teamPosition") or "") == "JUNGLE" and team in TEAMS:
            found.setdefault(team, []).append(participant)
    if any(len(found.get(team, [])) != 1 for team in TEAMS):
        return []
    rows = []
    for team in TEAMS:
        mine = found[team][0]
        theirs = found[200 if team == 100 else 100][0]
        champion = int(mine.get("championId", 0) or 0)
        enemy = int(theirs.get("championId", 0) or 0)
        if not champion or not enemy:
            return []
        rows.append(
            JungleRow(
                match_id=queued.match_id,
                team_id=team,
                platform=queued.platform,
                patch=patch,
                band=queued.band,
                champion_id=champion,
                enemy_champion_id=enemy,
                win=bool(mine.get("win", False)),
                kills=int(mine.get("kills", 0) or 0),
                deaths=int(mine.get("deaths", 0) or 0),
                assists=int(mine.get("assists", 0) or 0),
                gold_earned=int(mine.get("goldEarned", 0) or 0),
                jungle_cs=_cs(mine),
                dmg_to_champs=int(mine.get("totalDamageDealtToChampions", 0) or 0),
                vision_score=int(mine.get("visionScore", 0) or 0),
                game_duration_s=int(duration_s),
                summoner1_id=mine.get("summoner1Id"),
                summoner2_id=mine.get("summoner2Id"),
                participant_id=int(mine.get("participantId", 0) or 0) or None,
                **_perk_fields(mine),
            )
        )
    return rows


def build_rows(
    body: dict[str, Any],
    queued: QueuedMatch,
    *,
    expected_queue_id: int | None = None,
) -> tuple[MatchRow, list[LaneMatchupRow]]:
    """Turn one match summary into the rows it becomes.

    Pure: no client, no store, no clock. Every rule the plan states about what
    is ingestable is enforced here and testable from a JSON blob alone.

    `expected_queue_id` is checked against the match's own `info.queueId` when
    given. Discovery already filters server-side (`?queue=420`), so in normal
    operation this never fires -- it is defence in depth on the single value
    that defines what the corpus *is*.

    It is worth the four lines because the guarantee currently rests entirely on
    discovery being the only writer, and two things erode that: a mistyped
    QUEUE_ID would silently redirect the whole crawl, and Phase 3 adds a second
    write path (on-demand viewer lookups) into these same tables. A normal game
    has completely different laning behaviour, so a leak would skew every
    baseline while looking like ordinary data.
    """
    info = body.get("info") or {}
    participants = info.get("participants") or []

    queue_id = int(info.get("queueId", 0) or 0)
    if expected_queue_id is not None and queue_id != expected_queue_id:
        raise MatchParseError(
            SKIPPED_QUEUE,
            f"queueId {queue_id} is not the corpus queue {expected_queue_id}",
        )

    duration = duration_seconds(info)
    if duration < MIN_DURATION_S:
        raise MatchParseError(
            SKIPPED_SHORT, f"game lasted {duration}s, under the {MIN_DURATION_S}s floor"
        )
    # Riot flags these per participant; any one of them is the whole game.
    if any(p.get("gameEndedInEarlySurrender") for p in participants):
        raise MatchParseError(SKIPPED_SHORT, "game ended in early surrender")

    patch = patch_of(info.get("gameVersion", ""))
    laners = select_laners(participants)

    started_ms = int(info.get("gameStartTimestamp", 0) or 0)
    match = MatchRow(
        match_id=queued.match_id,
        platform=queued.platform,
        queue_id=queue_id,
        patch=patch,
        band=queued.band,
        game_start=datetime.fromtimestamp(started_ms / 1000, tz=timezone.utc),
        game_duration_s=duration,
        has_timeline=False,
        is_corpus=True,
    )

    rows: list[LaneMatchupRow] = []
    for team in TEAMS:
        enemy = 200 if team == 100 else 100
        for role in ROLES:
            participant = laners[(team, role)]
            opponent = laners[(enemy, role)]
            rows.append(
                LaneMatchupRow(
                    match_id=queued.match_id,
                    participant_id=int(participant.get("participantId", 0)),
                    puuid=str(participant.get("puuid", "")),
                    role=role,
                    band=queued.band,
                    patch=patch,
                    platform=queued.platform,
                    champion_id=int(participant.get("championId", 0) or 0),
                    opponent_id=int(opponent.get("championId", 0) or 0),
                    win=bool(participant.get("win", False)),
                    gold_earned=int(participant.get("goldEarned", 0) or 0),
                    cs=_cs(participant),
                    kills=int(participant.get("kills", 0) or 0),
                    deaths=int(participant.get("deaths", 0) or 0),
                    assists=int(participant.get("assists", 0) or 0),
                    dmg_to_champs=int(
                        participant.get("totalDamageDealtToChampions", 0) or 0
                    ),
                    vision_score=int(participant.get("visionScore", 0) or 0),
                    summoner1_id=participant.get("summoner1Id"),
                    summoner2_id=participant.get("summoner2Id"),
                    final_items=_final_items(participant),
                    **_perk_fields(participant),
                )
            )
    return match, rows


# ------------------------------------------------------------------ ingest --
def ingest_match(
    client: RiotClient,
    region: CorpusRegion,
    queued: QueuedMatch,
    store: MatchStore,
    *,
    expected_queue_id: int | None = None,
) -> str:
    """Fetch, parse and persist one match. Returns the crawl_queue status.

    match-v5 lives on the **regional route**, not the platform id -- the same
    distinction discovery makes, for the same reason.
    """
    url = f"{region.route_host()}/lol/match/v5/matches/{queued.match_id}"
    try:
        body = client.get(
            region=region.route, method="match-v5.getMatch", url=url
        )
    except RiotNotFound:
        # Past Riot's retention window. It will never exist; requeue_failed()
        # must never see this one, or it burns budget retrying a permanent
        # absence forever (S2-A).
        return NOT_FOUND
    except RiotUnavailable:
        # The client already exhausted its own retries, but Riot itself may
        # have recovered by the next sweep -- FAILED is exactly the status
        # requeue_failed() looks for.
        return FAILED
    except RiotBadRequest:
        # 4xx that is our fault (bad url, bad auth shape...). The client's own
        # docstring is explicit that retrying cannot fix it, so this must not
        # share FAILED's fate with RiotUnavailable -- a bug does not become
        # fixable by trying it three more times.
        return BAD_REQUEST

    if not isinstance(body, dict):
        return FAILED

    try:
        match, matchups = build_rows(
            body, queued, expected_queue_id=expected_queue_id
        )
    except MatchParseError as exc:
        return exc.status
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):
        # A field Riot sent as null or in an unexpected shape. It is this one
        # match that is unusable, not a reason to stop the crawler: left
        # uncaught it ended the process, the row stayed PENDING, and the
        # restarted crawler claimed the same row first and died again.
        return MALFORMED

    try:
        info = body.get("info") or {}
        bot_lane = build_bot_lane(info.get("participants") or [], queued, match.patch)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):
        bot_lane = []  # the bot-lane extra never costs a match its top and mid rows

    try:
        jungle = build_jungle(
            info.get("participants") or [], queued, match.patch, match.game_duration_s
        )
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):
        jungle = []  # likewise for the jungle extra

    store.save(match, matchups, bot_lane, jungle)
    return DONE


def run_once(
    client: RiotClient,
    regions: dict[str, CorpusRegion],
    queue: QueueStore,
    store: MatchStore,
    *,
    limit: int = 100,
    expected_queue_id: int | None = None,
) -> IngestReport:
    """Drain up to `limit` PENDING rows. Returns what happened to each.

    Every claimed row gets marked exactly once, whatever the outcome. A row that
    is claimed and never marked is the one bug that would make the queue stop
    draining while looking perfectly healthy.
    """
    report = IngestReport()
    for queued in queue.claim_pending(limit):
        region = regions.get(queued.platform)
        if region is None:
            # Enqueued under a platform we no longer crawl. Permanent until a
            # config change, so NO_REGION rather than FAILED: requeue_failed()
            # would otherwise spend its whole sweep retrying rows that can
            # never succeed without a redeploy.
            queue.mark(queued.match_id, NO_REGION)
            report.record(NO_REGION)
            continue
        status = ingest_match(
            client, region, queued, store,
            expected_queue_id=expected_queue_id,
        )
        queue.mark(queued.match_id, status)
        report.record(status)
    return report
