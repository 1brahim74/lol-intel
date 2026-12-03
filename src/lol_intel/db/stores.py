"""Postgres implementations of the storage protocols the crawler is written
against.

Everything above this module talks to Protocols and is tested against in-memory
doubles. This is where those doubles become tables, and the whole file exists to
get four SQL clauses right:

  crawl_queue insert   ON CONFLICT DO NOTHING   -- discovery is re-runnable
  match insert         ON CONFLICT DO NOTHING   -- restart re-ingests nothing
  lane_matchup insert  ON CONFLICT DO NOTHING   -- ...nor duplicates its laners
  is_corpus            written TRUE, here only  -- viewer rows never enter it

The first three are the sprint's entire resumability guarantee, and the exit
gate tests them directly ("restart resumes with zero duplicate rows"). They are
one clause each, which is exactly why they are easy to leave out.

Two adapter details are load bearing and both fail loudly rather than subtly, so
they are handled at the boundary here rather than in the row dataclasses:

  * `band` is the `tier_band` enum, not text. psycopg sends a Python string as
    text and Postgres will not implicitly coerce text to an enum in an INSERT
    parameter, so every placeholder for it carries an explicit ::tier_band.
  * psycopg adapts a Python *list* to an array and a *tuple* to a composite
    type. The row dataclasses hold perk_ids and final_items as tuples because
    they are frozen, so they are converted to lists on the way in -- otherwise
    the two re-crawl-trap columns are the ones that fail to write.
"""

from __future__ import annotations

import uuid
from typing import Any, Iterable, Sequence

from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.crawler.seeders import SeededPlayer
from lol_intel.crawler.worker import BotLaneRow, JungleRow, LaneMatchupRow, MatchRow
from lol_intel.crawler.timeline import ItemEventRow


def normalise_dsn(database_url: str) -> str:
    """Strip SQLAlchemy's dialect suffix from a `DATABASE_URL`.

    Alembic and psycopg disagree about this URL: SQLAlchemy wants
    `postgresql+psycopg://...` and psycopg rejects that form outright. Rather
    than asking whoever writes the .env to keep two nearly-identical values in
    step, one value is configured and each consumer gets the shape it needs.

    Worth its own function because the failure is first-start-only: the crawler
    would come up, connect, and die before writing a row.
    """
    for dialect in ("postgresql+psycopg://", "postgresql+psycopg2://"):
        if database_url.startswith(dialect):
            return "postgresql://" + database_url[len(dialect) :]
    return database_url


def connect(database_url: str, *, statement_timeout_ms: int | None = None) -> Any:
    """Open an autocommit-off connection.

    psycopg is imported here rather than at module scope so the package remains
    importable -- and the whole unit suite remains runnable -- without a
    database driver installed. The crawler's tests are all in-memory by design.
    """
    import psycopg

    if statement_timeout_ms is None:
        return psycopg.connect(normalise_dsn(database_url))
    # Applies to this connection only; the crawler and the refresh job open
    # their own connections and keep their long-running statements.
    return psycopg.connect(
        normalise_dsn(database_url),
        options=f"-c statement_timeout={int(statement_timeout_ms)}",
    )


# ------------------------------------------------------------------ player --
# LP and rank move constantly; the puuid does not. Re-seeding a known player
# refreshes their rank rather than failing, which is what lets the seeders run
# repeatedly without special-casing the first pass.
UPSERT_PLAYER = """
INSERT INTO player (puuid, platform, band, tier, division, league_points)
VALUES (%s, %s, %s::tier_band, %s, %s, %s)
ON CONFLICT (puuid) DO UPDATE SET
    platform      = EXCLUDED.platform,
    band          = EXCLUDED.band,
    tier          = EXCLUDED.tier,
    division      = EXCLUDED.division,
    league_points = EXCLUDED.league_points,
    seen_at       = now()
"""


class PgPlayerStore:
    """Writes seeded players to `player`."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def upsert_many(self, players: Iterable[SeededPlayer]) -> int:
        rows = [
            (p.puuid, p.platform, p.band, p.tier, p.division, p.league_points)
            for p in players
        ]
        if not rows:
            return 0
        with self._conn.cursor() as cur:
            cur.executemany(UPSERT_PLAYER, rows)
        self._conn.commit()
        return len(rows)


# ------------------------------------------------------------- crawl_queue --
# The one clause that carries Sprint 1's resumability: discovery re-run over the
# same puuids must add zero rows the second time.
INSERT_QUEUED = """
INSERT INTO crawl_queue (match_id, platform, band, corpus)
VALUES (%s, %s, %s::tier_band, %s)
ON CONFLICT (match_id) DO NOTHING
"""

# Round-robin across `platform x band`, NOT oldest-first.
#
# This is the same rule the seeder follows, one layer down, and it is not
# stylistic. Seeding balanced -- ten players per slice -- is not enough, because
# the slices are not equally productive: a Challenger plays roughly five times
# as many ranked games per patch as a Gold player, so HIGH contributes far more
# queue rows per seeded player. A plain `ORDER BY updated_at` therefore drains
# HIGH continuously while LOW and MID wait behind it, and the observed result
# was a kr/LOW slice sitting at 75 PENDING and 0 DONE while HIGH passed 450.
#
# `row_number()` per slice, ordered by rn first, takes the 1st row of every
# slice, then the 2nd of every slice, and so on -- an even share regardless of
# how lopsided the queue is. Within a slice it is still oldest-first, so an
# interrupted run resumes rather than re-walking the head.
#
# That balance is what the exit gate measures (no band under ~15% within its
# platform), and an unbalanced crawl does not merely produce a weak pooling
# verdict at Phase 5 -- it produces none.
#
# FOR UPDATE SKIP LOCKED is gone because Postgres forbids row locking alongside
# window functions. It was only ever insurance: the lock lived just as long as
# the claiming transaction, so it never was a claim protocol. What actually
# makes concurrent claims safe is that re-ingesting a match writes nothing new
# (see the ON CONFLICT clauses below) plus compose pinning replicas to 1.
# Raising the replica count needs a real status transition, which this never was.
#
# corpus = 'A' is load bearing, not incidental (S2-C/D): ENQUEUE_CORPUS_B
# flips a finished Corpus A row to corpus='B', status='PENDING' so Corpus B's
# own claim_pending_corpus() can pick it up. Without this filter, this query
# -- which is exactly what the Corpus A drain in run_once() calls -- would
# claim that same PENDING row right back, re-fetch it through the match-v5
# *summary* endpoint (not the timeline), mark it DONE, and silently steal it
# from Corpus B before claim_pending_corpus('B', ...) ever saw it.
CLAIM_PENDING = """
WITH ranked AS (
    SELECT match_id, platform, band, corpus,
           row_number() OVER (PARTITION BY platform, band
                              ORDER BY updated_at) AS rn
    FROM crawl_queue
    WHERE status = 'PENDING' AND corpus = 'A'
)
SELECT match_id, platform, band::text, corpus
FROM ranked
ORDER BY rn, platform, band
LIMIT %s
"""

MARK_STATUS = """
UPDATE crawl_queue
SET status = %s, attempts = attempts + 1, updated_at = now()
WHERE match_id = %s
"""

# How much undrained work each slice has left. Seeding uses this to decide where
# to spend its next requests: a slice at zero cannot be round-robined into, so
# without this the drain quietly reverts to whichever band is most productive.
#
# corpus = 'A' is load bearing here for a different reason than in
# CLAIM_PENDING. This query answers exactly one question -- "does Corpus A need
# more matches discovered?" -- and Corpus B rows are not an answer to it.
#
# Without the filter, the Corpus B backlog masks an empty Corpus A queue:
# observed live with Corpus A at 0 PENDING and Corpus B at 25,513, this
# reported 4,000+ per slice, every slice looked far above MIN_SLICE_DEPTH, and
# the crawler seeded and discovered *nothing* for as long as the backfill took
# (~17 hours at 100 matches/cycle). That inverts the project's own priority:
# section 1.1 says un-crawled current-patch games are gone permanently, while a
# Corpus B backfill is of matches already safely stored, whose timelines stay
# fetchable. Stalling new collection to do recoverable work is the one trade
# this crawler must never make.
#
# Note the requeue queries below deliberately do NOT filter by corpus: a
# transiently failed Corpus B row deserves its retry exactly as much as an A
# row does. "Filter by corpus" is not a blanket rule -- it depends on the
# question the query is answering.
PENDING_BY_SLICE = """
SELECT platform, band::text, count(*)
FROM crawl_queue
WHERE status = 'PENDING' AND corpus = 'A'
GROUP BY platform, band
"""

# S2-A: FAILED is the transient bucket; only transient failures are requeued.
REQUEUE_TRANSIENT = """
UPDATE crawl_queue
SET status = 'PENDING', updated_at = now()
WHERE status = 'FAILED' AND attempts < %s
RETURNING match_id
"""

GIVE_UP_ON_TRANSIENT = """
UPDATE crawl_queue
SET status = 'DEAD', updated_at = now()
WHERE status = 'FAILED' AND attempts >= %s
RETURNING match_id
"""

# Newest game first within each slice, still round-robin across slices.
#
# Oldest-first made sense for Corpus A (resume where you stopped). For Corpus B
# it spent the timeline budget in the wrong order: measured 2026-09-14, the
# backlog was 168,067 matches spanning 16.16, 16.17 and 16.18, covered at 32%,
# and Corpus A was discovering faster than Corpus B drained, so an oldest-first
# drain would spend days on the patches the README's rollover policy retires
# first -- and drops the timeline tables of first -- while the INCOMING patch,
# the one that will actually be served, sat uncovered.
#
# Ordered by match.game_start rather than by patch string on purpose: "16.9"
# sorts after "16.18" as text, which is exactly the mistake a patch probe made
# earlier in this project. game_start is monotonic with patch and has no such
# trap.
CLAIM_PENDING_CORPUS = """
WITH ranked AS (
    SELECT q.match_id, q.platform, q.band, q.corpus,
           row_number() OVER (
               PARTITION BY q.platform, q.band
               ORDER BY m.game_start DESC NULLS LAST, q.updated_at
           ) AS rn
    FROM crawl_queue q
    LEFT JOIN match m ON m.match_id = q.match_id
    WHERE q.status = 'PENDING' AND q.corpus = %s
)
SELECT match_id, platform, band::text, corpus
FROM ranked
ORDER BY rn, platform, band
LIMIT %s
"""


class PgMatchQueue:
    """discovery.MatchQueue -- turns discovered ids into `crawl_queue` rows."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def add_many(self, matches: Iterable[QueuedMatch]) -> int:
        rows = [(m.match_id, m.platform, m.band, m.corpus) for m in matches]
        if not rows:
            return 0
        with self._conn.cursor() as cur:
            cur.executemany(INSERT_QUEUED, rows)
            # rowcount after executemany is the total affected, and ON CONFLICT
            # DO NOTHING contributes 0 for a duplicate -- so this is the count
            # of rows genuinely added, which is what the caller reports.
            added = cur.rowcount
        self._conn.commit()
        return max(0, added)


ENQUEUE_CORPUS_B = """
UPDATE crawl_queue
SET corpus = 'B', status = 'PENDING', attempts = 0, updated_at = now()
WHERE corpus = 'A' AND status = 'DONE'
"""


class PgQueueStore:
    """worker.QueueStore -- claims work and records what happened to it."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def claim_pending(self, limit: int) -> list[QueuedMatch]:
        with self._conn.cursor() as cur:
            cur.execute(CLAIM_PENDING, (limit,))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            QueuedMatch(match_id=r[0], platform=r[1], band=r[2], corpus=r[3])
            for r in rows
        ]

    def mark(self, match_id: str, status: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(MARK_STATUS, (status, match_id))
        self._conn.commit()

    def enqueue_corpus_b(self) -> int:
        """Move completed Corpus A rows into the resumable B stage."""
        with self._conn.cursor() as cur:
            cur.execute(ENQUEUE_CORPUS_B)
            updated = cur.rowcount
        self._conn.commit()
        return max(0, updated)

    def claim_pending_corpus(self, corpus: str, limit: int) -> list[QueuedMatch]:
        with self._conn.cursor() as cur:
            cur.execute(CLAIM_PENDING_CORPUS, (corpus, limit))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            QueuedMatch(match_id=r[0], platform=r[1], band=r[2], corpus=r[3])
            for r in rows
        ]

    def pending_by_slice(self) -> dict[tuple[str, str], int]:
        """Undrained work per `platform x band`. Slices with none are absent."""
        with self._conn.cursor() as cur:
            cur.execute(PENDING_BY_SLICE)
            rows = cur.fetchall()
        self._conn.commit()
        return {(r[0], r[1]): int(r[2]) for r in rows}

    def requeue_failed(self, max_attempts: int) -> dict[str, int]:
        """S2-A: give a transient failure another try, up to `max_attempts`.

        FAILED only -- NOT_FOUND/BAD_REQUEST/MALFORMED/NO_REGION are permanent
        by construction (worker.py's module docstring) and this sweep does not
        get to override that; it only ever reads FAILED rows.

        Two statements in one transaction rather than one CASE expression, so
        each half stays independently readable and testable. Wrapped in
        try/except+rollback like PgMatchStore.save() -- `conn` here is held
        for the crawler's entire lifetime (opened once in run_forever()), so
        an uncaught exception between these two statements would otherwise
        leave it in Postgres's aborted-transaction state, silently failing
        every later call (mark(), claim_pending(), the next sweep) until the
        process is restarted.
        """
        try:
            with self._conn.cursor() as cur:
                cur.execute(REQUEUE_TRANSIENT, (max_attempts,))
                requeued = len(cur.fetchall())
                cur.execute(GIVE_UP_ON_TRANSIENT, (max_attempts,))
                dead = len(cur.fetchall())
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return {"requeued": requeued, "dead": dead}


# ------------------------------------------------- match + lane_matchup --
INSERT_MATCH = """
INSERT INTO match (
    match_id, platform, queue_id, patch, band,
    game_start, game_duration_s, has_timeline, is_corpus
)
VALUES (%s, %s, %s, %s, %s::tier_band, %s, %s, %s, %s)
ON CONFLICT (match_id) DO NOTHING
"""

INSERT_MATCHUP = """
INSERT INTO lane_matchup (
    match_id, participant_id, puuid, role, band, patch, platform,
    champion_id, opponent_id, win, gold_earned, cs,
    kills, deaths, assists, dmg_to_champs, vision_score,
    primary_style, sub_style, keystone_id, perk_ids,
    summoner1_id, summoner2_id, final_items, laning_end_s
)
VALUES (
    %s, %s, %s, %s, %s::tier_band, %s, %s,
    %s, %s, %s, %s, %s,
    %s, %s, %s, %s, %s,
    %s, %s, %s, %s,
    %s, %s, %s, %s
)
ON CONFLICT (match_id, participant_id) DO NOTHING
"""


INSERT_BOT_LANE = """
INSERT INTO bot_lane_game (
    match_id, team_id, platform, patch, band,
    adc_id, support_id, enemy_adc_id, enemy_support_id, win
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (match_id, team_id) DO NOTHING
"""


INSERT_JUNGLE = """
INSERT INTO jungle_game (
    match_id, team_id, platform, patch, band, champion_id, enemy_champion_id,
    win, kills, deaths, assists, gold_earned, jungle_cs, dmg_to_champs,
    vision_score, summoner1_id, summoner2_id, game_duration_s,
    participant_id, primary_style, sub_style, keystone_id, perk_ids
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
          %s, %s, %s, %s, %s)
ON CONFLICT (match_id, team_id) DO NOTHING
"""


class PgMatchStore:
    """worker.MatchStore -- one match and its four laners, one transaction."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def save(
        self,
        match: MatchRow,
        matchups: Sequence[LaneMatchupRow],
        bot_lane: Sequence[BotLaneRow] = (),
        jungle: Sequence[JungleRow] = (),
    ) -> None:
        try:
            with self._conn.cursor() as cur:
                cur.execute(
                    INSERT_MATCH,
                    (
                        match.match_id,
                        match.platform,
                        match.queue_id,
                        match.patch,
                        match.band,
                        match.game_start,
                        match.game_duration_s,
                        match.has_timeline,
                        # TRUE here and in no other write path (R13).
                        match.is_corpus,
                    ),
                )
                cur.executemany(
                    INSERT_MATCHUP, [_matchup_params(row) for row in matchups]
                )
                if bot_lane:
                    cur.executemany(
                        INSERT_BOT_LANE,
                        [
                            (
                                d.match_id, d.team_id, d.platform, d.patch, d.band,
                                d.adc_id, d.support_id, d.enemy_adc_id,
                                d.enemy_support_id, d.win,
                            )
                            for d in bot_lane
                        ],
                    )
                if jungle:
                    cur.executemany(
                        INSERT_JUNGLE,
                        [
                            (
                                j.match_id, j.team_id, j.platform, j.patch, j.band,
                                j.champion_id, j.enemy_champion_id, j.win, j.kills,
                                j.deaths, j.assists, j.gold_earned, j.jungle_cs,
                                j.dmg_to_champs, j.vision_score, j.summoner1_id,
                                j.summoner2_id, j.game_duration_s,
                                j.participant_id, j.primary_style, j.sub_style,
                                j.keystone_id, list(j.perk_ids) or None,
                            )
                            for j in jungle
                        ],
                    )
            # Both statements or neither. A partial write leaves a match with
            # fewer than four laners, which is exactly what the S1-H acceptance
            # query hunts for.
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise


SELECT_LANERS = """
SELECT participant_id, role
FROM lane_matchup
WHERE match_id = %s
ORDER BY participant_id
"""

INSERT_ITEM_EVENT = """
INSERT INTO item_event (match_id, participant_id, ts_ms, item_id)
VALUES (%s, %s, %s, %s)
ON CONFLICT DO NOTHING
"""

UPDATE_LANING_END = """
UPDATE lane_matchup
SET laning_end_s = %s,
    lane_kill_levels = %s::smallint[],
    lane_kill_opp_levels = %s::smallint[],
    lane_kill_solo = %s::boolean[]
WHERE match_id = %s AND participant_id = %s
"""


class PgTimelineStore:
    """Persistence adapter for parsed Corpus B rows."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def laners(self, match_id: str) -> dict[int, str]:
        with self._conn.cursor() as cur:
            cur.execute(SELECT_LANERS, (match_id,))
            return {int(row[0]): row[1] for row in cur.fetchall()}

    def junglers(self, match_id: str) -> list[int]:
        """The junglers' participant ids, where the match recorded them (0036)."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT participant_id FROM jungle_game "
                "WHERE match_id = %s AND participant_id IS NOT NULL",
                (match_id,),
            )
            return [int(row[0]) for row in cur.fetchall()]

    def save_timeline(self, rows: Any) -> None:
        try:
            with self._conn.cursor() as cur:
                cur.executemany(INSERT_ITEM_EVENT, [
                    (r.match_id, r.participant_id, r.ts_ms, r.item_id) for r in rows.item_events
                ])
                # rows.match_id is carried on TimelineRows itself rather than
                # derived from item_events[0]. A timeline can legitimately
                # contain no purchases for the selected participant ids while
                # still having lane-end values to persist.
                cur.executemany(UPDATE_LANING_END, [
                    (
                        end_s,
                        [k.killer_level for k in kills],
                        [k.victim_level for k in kills],
                        [k.solo for k in kills],
                        rows.match_id,
                        participant_id,
                    )
                    for participant_id, end_s in rows.laning_end_s.items()
                    for kills in (rows.lane_kills.get(participant_id, ()),)
                ])
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise


def _matchup_params(row: LaneMatchupRow) -> tuple:
    return (
        row.match_id,
        row.participant_id,
        row.puuid,
        row.role,
        row.band,
        row.patch,
        row.platform,
        row.champion_id,
        row.opponent_id,
        row.win,
        row.gold_earned,
        row.cs,
        row.kills,
        row.deaths,
        row.assists,
        row.dmg_to_champs,
        row.vision_score,
        row.primary_style,
        row.sub_style,
        row.keystone_id,
        # list, not tuple: psycopg adapts a list to INT[] and a tuple to a
        # composite type. These are two of the three re-crawl traps.
        list(row.perk_ids),
        row.summoner1_id,
        row.summoner2_id,
        list(row.final_items),
        row.laning_end_s,
    )


# ----------------------------------------------------------- viewer_match --
SELECT_VIEWER_MATCH_IDS = """
SELECT match_id
FROM viewer_match
WHERE puuid = %s AND match_id = ANY(%s)
  AND details_collected = true
"""

INSERT_VIEWER_MATCH = """
INSERT INTO viewer_match (
    match_id, puuid, platform, champion_id, role, win, game_start,
    game_duration_s, kills, deaths, assists, total_cs, vision_score,
    gold_earned, champion_level, item_ids, summoner_spell_ids, rune_ids,
    details_collected, queue_id
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (match_id, puuid) DO UPDATE SET
    platform = EXCLUDED.platform,
    champion_id = EXCLUDED.champion_id,
    role = EXCLUDED.role,
    win = EXCLUDED.win,
    game_start = EXCLUDED.game_start,
    game_duration_s = EXCLUDED.game_duration_s,
    kills = EXCLUDED.kills,
    deaths = EXCLUDED.deaths,
    assists = EXCLUDED.assists,
    total_cs = EXCLUDED.total_cs,
    vision_score = EXCLUDED.vision_score,
    gold_earned = EXCLUDED.gold_earned,
    champion_level = EXCLUDED.champion_level,
    item_ids = EXCLUDED.item_ids,
    summoner_spell_ids = EXCLUDED.summoner_spell_ids,
    rune_ids = EXCLUDED.rune_ids,
    queue_id = EXCLUDED.queue_id,
    details_collected = true,
    fetched_at = now()
"""

SELECT_VIEWER_MATCH_ROWS = """
SELECT match_id, puuid, platform, champion_id, role, win, game_start,
       game_duration_s, kills, deaths, assists, total_cs, vision_score,
       gold_earned, champion_level, item_ids, summoner_spell_ids, rune_ids,
       details_collected, queue_id
FROM viewer_match
WHERE puuid = %s
ORDER BY game_start DESC
"""


class PgViewerMatchStore:
    """viewer.history.ViewerMatchStore backed by Postgres."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def known_match_ids(
        self, puuid: str, match_ids: Iterable[str]
    ) -> set[str]:
        ids = list(match_ids)
        if not ids:
            return set()
        with self._conn.cursor() as cur:
            cur.execute(SELECT_VIEWER_MATCH_IDS, (puuid, ids))
            rows = cur.fetchall()
        self._conn.commit()
        return {str(row[0]) for row in rows}

    def save_many(self, rows: Iterable[Any]) -> None:
        values = [
            (
                row.match_id,
                row.puuid,
                row.platform,
                row.champion_id,
                row.role,
                row.win,
                row.game_start,
                row.game_duration_s,
                row.kills,
                row.deaths,
                row.assists,
                row.total_cs,
                row.vision_score,
                row.gold_earned,
                row.champion_level,
                list(row.item_ids),
                list(row.summoner_spell_ids),
                list(row.rune_ids),
                row.details_collected,
                row.queue_id,
            )
            for row in rows
        ]
        if not values:
            return
        try:
            with self._conn.cursor() as cur:
                cur.executemany(INSERT_VIEWER_MATCH, values)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def platform_for(self, puuid: str) -> str | None:
        """The platform of the player's newest stored game, if any."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT platform FROM viewer_match WHERE puuid = %s "
                "ORDER BY game_start DESC LIMIT 1",
                (puuid,),
            )
            row = cur.fetchone()
        self._conn.commit()
        return str(row[0]).lower() if row and row[0] else None

    def rows_for(self, puuid: str) -> list[Any]:
        from lol_intel.viewer.history import ViewerMatchRow

        with self._conn.cursor() as cur:
            cur.execute(SELECT_VIEWER_MATCH_ROWS, (puuid,))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            ViewerMatchRow(
                *row[:8],
                *row[8:15],
                tuple(row[15] or ()),
                tuple(row[16] or ()),
                tuple(row[17] or ()),
                bool(row[18]),
                int(row[19]),
            )
            for row in rows
        ]


# ------------------------------------------------------------- rank --


class PgRankStore:
    """viewer.rank.RankStore backed by Postgres (opt-in rank tracking)."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def _run(self, sql: str, params: tuple, fetch: bool = False) -> list[Any]:
        try:
            with self._conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall() if fetch else []
            self._conn.commit()
            return rows
        except Exception:
            self._conn.rollback()
            raise

    def is_tracking(self, puuid: str) -> bool:
        return bool(
            self._run("SELECT 1 FROM rank_tracking WHERE puuid = %s", (puuid,), True)
        )

    def start_tracking(self, puuid: str, token_hash: str) -> bool:
        # An existing opt-in keeps its owner: a second browser cannot take it over.
        rows = self._run(
            "INSERT INTO rank_tracking (puuid, token_hash) VALUES (%s, %s) "
            "ON CONFLICT (puuid) DO UPDATE SET last_seen_at = CASE "
            "WHEN rank_tracking.token_hash = EXCLUDED.token_hash THEN now() "
            "ELSE rank_tracking.last_seen_at END "
            "RETURNING token_hash",
            (puuid, token_hash),
            True,
        )
        return bool(rows) and rows[0][0] == token_hash

    def stop_tracking(self, puuid: str, token_hash: str) -> bool:
        # One statement so the check and the delete cannot be separated.
        rows = self._run(
            "DELETE FROM rank_tracking WHERE puuid = %s AND token_hash = %s "
            "RETURNING 1",
            (puuid, token_hash),
            True,
        )
        if not rows:
            return not self.is_tracking(puuid)
        self._run("DELETE FROM rank_snapshot WHERE puuid = %s", (puuid,))
        return True

    def tracked_puuids(self, limit: int) -> list[str]:
        rows = self._run(
            "SELECT puuid FROM rank_tracking ORDER BY last_seen_at DESC LIMIT %s",
            (int(limit),),
            True,
        )
        return [str(row[0]) for row in rows]

    def owns(self, puuid: str, token_hash: str) -> bool:
        return bool(
            self._run(
                "SELECT 1 FROM rank_tracking WHERE puuid = %s AND token_hash = %s",
                (puuid, token_hash),
                True,
            )
        )

    def touch(self, puuid: str) -> None:
        self._run(
            "UPDATE rank_tracking SET last_seen_at = now() WHERE puuid = %s", (puuid,)
        )

    def save_if_changed(self, puuid: str, snapshot: Any) -> None:
        latest = self._run(
            "SELECT tier, division, lp, wins, losses FROM rank_snapshot "
            "WHERE puuid = %s AND queue = %s ORDER BY captured_at DESC LIMIT 1",
            (puuid, snapshot.queue),
            True,
        )
        if latest and tuple(latest[0]) == tuple(snapshot[2:]):
            return
        self._run(
            "INSERT INTO rank_snapshot "
            "(puuid, queue, captured_at, tier, division, lp, wins, losses) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (puuid, *snapshot),
        )

    def snapshots(self, puuid: str) -> list[Any]:
        from lol_intel.viewer.rank import RankSnapshot

        rows = self._run(
            "SELECT queue, captured_at, tier, division, lp, wins, losses "
            "FROM rank_snapshot WHERE puuid = %s ORDER BY captured_at",
            (puuid,),
            True,
        )
        return [RankSnapshot(*row) for row in rows]


# --------------------------------------------------------------- job --
# A psycopg connection must not be shared across threads. Production wiring
# gives each background lookup job its own connection; this adapter deliberately
# owns only the connection passed to it and never creates a shared one.

INSERT_JOB = """
INSERT INTO job (
    job_id, puuid, status, total, completed, error, route, tag_line, full_history
)
VALUES (%s, %s, 'QUEUED', 0, 0, NULL, NULL, %s, %s)
RETURNING job_id, puuid, status, total, completed, error, route,
          other_queue_games, tag_line, full_history, created_at, updated_at
"""

SELECT_JOB = """
SELECT job_id, puuid, status, total, completed, error, route,
       other_queue_games, tag_line, full_history, created_at, updated_at
FROM job
WHERE job_id = %s
"""

START_JOB = """
UPDATE job
SET status = 'RUNNING', updated_at = now()
WHERE job_id = %s AND status = 'QUEUED'
RETURNING job_id
"""

PROGRESS_JOB = """
UPDATE job
SET completed = %s, total = %s, updated_at = now()
WHERE job_id = %s AND status = 'RUNNING'
RETURNING job_id
"""

FINISH_JOB = """
UPDATE job
SET status = 'DONE', completed = total, route = %s,
    other_queue_games = %s, updated_at = now()
WHERE job_id = %s AND status = 'RUNNING'
RETURNING job_id
"""

FAIL_JOB = """
UPDATE job
SET status = 'FAILED', error = %s, updated_at = now()
WHERE job_id = %s AND status IN ('QUEUED', 'RUNNING')
RETURNING job_id
"""

LATEST_DONE_JOB = """
SELECT job_id, puuid, status, total, completed, error, route,
       other_queue_games, tag_line, full_history, created_at, updated_at
FROM job
WHERE puuid = %s AND status = 'DONE'
ORDER BY created_at DESC
LIMIT 1
"""

ACTIVE_JOB_FOR = """
SELECT job_id, puuid, status, total, completed, error, route,
       other_queue_games, tag_line, full_history, created_at, updated_at
FROM job
WHERE puuid = %s AND full_history = %s AND status IN ('QUEUED', 'RUNNING')
ORDER BY created_at DESC
LIMIT 1
"""

COUNT_QUEUED_JOBS = """
SELECT count(*) FROM job WHERE status = 'QUEUED'
"""

FAIL_UNFINISHED_JOBS = """
UPDATE job
SET status = 'FAILED', error = %s, updated_at = now()
WHERE status IN ('QUEUED', 'RUNNING')
RETURNING job_id
"""

CLAIM_NEXT_JOB = """
WITH next_job AS (
    SELECT job_id
    FROM job
    WHERE status = 'QUEUED'
    ORDER BY created_at, job_id
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
UPDATE job
SET status = 'RUNNING', updated_at = now()
FROM next_job
WHERE job.job_id = next_job.job_id
RETURNING job.job_id, job.puuid, job.status, job.total, job.completed,
          job.error, job.route, job.other_queue_games, job.tag_line,
          job.full_history, job.created_at, job.updated_at
"""

REQUEUE_RUNNING_JOBS = """
UPDATE job
SET status = 'QUEUED', updated_at = now()
WHERE status = 'RUNNING'
RETURNING job_id
"""


def _job_from_row(row: Sequence[Any]) -> Any:
    from lol_intel.viewer.jobs import Job

    # The new column is selected immediately before the timestamps. Keep the
    # old nine-column shape readable for callers holding a pre-migration row;
    # PostgreSQL queries above always use the ten-column shape.
    if len(row) >= 12:
        other_queue_games = bool(row[7])
        tag_line = row[8]
        full_history = bool(row[9])
        created_at = row[10]
        updated_at = row[11]
    elif len(row) >= 10:
        other_queue_games = bool(row[7])
        tag_line = ""
        full_history = False
        created_at = row[8]
        updated_at = row[9]
    else:
        other_queue_games = False
        tag_line = ""
        full_history = False
        created_at = row[7]
        updated_at = row[8]
    return Job(
        job_id=str(row[0]),
        puuid=row[1],
        status=row[2],
        total=int(row[3]),
        completed=int(row[4]),
        error=row[5],
        route=row[6],
        created_at=created_at,
        updated_at=updated_at,
        other_queue_games=other_queue_games,
        tag_line=tag_line,
        full_history=full_history,
    )


def _first_returning_row(cur: Any) -> Any | None:
    rows = cur.fetchall()
    return rows[0] if rows else None


class PgJobStore:
    """Postgres implementation of viewer.jobs.JobStore.

    A psycopg connection must not be shared across threads; service wiring
    gives each background job its own connection. Transition predicates stay
    in SQL so a concurrent worker cannot perform a stale read-then-write.
    """

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def create(
        self, puuid: str, tag_line: str = "", full_history: bool = False
    ) -> Any:
        job_id = uuid.uuid4()
        try:
            with self._conn.cursor() as cur:
                cur.execute(INSERT_JOB, (job_id, puuid, tag_line, full_history))
                row = _first_returning_row(cur)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

        # INSERT ... RETURNING always yields the row on a real database, so an
        # empty result is a genuine fault. Inventing a QUEUED job here would hand
        # the viewer a job_id that does not exist and polls 404 forever.
        if row is None:
            raise RuntimeError(f"INSERT INTO job returned no row for {job_id}")
        return _job_from_row(row)

    def get(self, job_id: str) -> Any | None:
        # job_id arrives from a URL path. job.job_id is a UUID column, so a
        # malformed id would make Postgres raise instead of matching nothing --
        # a 500 where the contract says 404 job_not_found -- and leave this
        # connection's transaction aborted, failing every later call on it.
        try:
            uuid.UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            return None
        with self._conn.cursor() as cur:
            cur.execute(SELECT_JOB, (job_id,))
            row = _first_returning_row(cur)
        self._conn.commit()
        return _job_from_row(row) if row is not None else None

    def start(self, job_id: str) -> None:
        self._transition(START_JOB, (job_id,))

    def progress(self, job_id: str, completed: int, total: int) -> None:
        if completed < 0 or total < 0 or completed > total:
            raise ValueError("completed and total must be non-negative and completed <= total")
        self._transition(PROGRESS_JOB, (completed, total, job_id))

    def finish(
        self,
        job_id: str,
        route: str | None,
        other_queue_games: bool = False,
    ) -> None:
        self._transition(FINISH_JOB, (route, other_queue_games, job_id))

    def fail(self, job_id: str, error: str) -> None:
        self._validate_error(error)
        self._transition(FAIL_JOB, (error, job_id))

    def latest_done(self, puuid: str) -> Any | None:
        with self._conn.cursor() as cur:
            cur.execute(LATEST_DONE_JOB, (puuid,))
            row = _first_returning_row(cur)
        self._conn.commit()
        return _job_from_row(row) if row is not None else None

    def active_for(self, puuid: str, full_history: bool) -> Any | None:
        with self._conn.cursor() as cur:
            cur.execute(ACTIVE_JOB_FOR, (puuid, full_history))
            row = _first_returning_row(cur)
        self._conn.commit()
        return _job_from_row(row) if row is not None else None

    def count_queued(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute(COUNT_QUEUED_JOBS)
            row = cur.fetchone()
        self._conn.commit()
        return int(row[0]) if row else 0

    def fail_unfinished(self, error: str) -> int:
        self._validate_error(error)
        try:
            with self._conn.cursor() as cur:
                cur.execute(FAIL_UNFINISHED_JOBS, (error,))
                rows = cur.fetchall()
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return len(rows)

    def claim_next(self) -> Any | None:
        """Atomically claim the oldest queued job across worker processes."""
        try:
            with self._conn.cursor() as cur:
                cur.execute(CLAIM_NEXT_JOB)
                row = _first_returning_row(cur)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return _job_from_row(row) if row is not None else None

    def requeue_running(self) -> int:
        """Recover jobs left RUNNING when the sole worker was interrupted."""
        try:
            with self._conn.cursor() as cur:
                cur.execute(REQUEUE_RUNNING_JOBS)
                rows = cur.fetchall()
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return len(rows)

    def _transition(self, sql: str, params: tuple[Any, ...]) -> None:
        from lol_intel.viewer.jobs import InvalidJobTransition

        try:
            with self._conn.cursor() as cur:
                cur.execute(sql, params)
                row = _first_returning_row(cur)
                if row is None:
                    raise InvalidJobTransition("job transition was not applicable")
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    @staticmethod
    def _validate_error(error: str) -> None:
        from lol_intel.viewer.jobs import ERROR_INTERNAL, ERROR_RIOT_UNAVAILABLE

        if error not in (ERROR_RIOT_UNAVAILABLE, ERROR_INTERNAL):
            raise ValueError(f"unknown job error code: {error}")
