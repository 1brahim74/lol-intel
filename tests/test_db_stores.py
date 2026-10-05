"""Postgres store tests (S1-C wiring for S1-E/F/H).

These run without a database. That is not a shortcut -- the things most likely
to be wrong here are things a live connection would not catch any faster:

  * a missing ON CONFLICT DO NOTHING, which looks fine until the restart test;
  * a column list and a placeholder list that have drifted apart, which fails
    on the first real row rather than in CI;
  * perk_ids/final_items passed as tuples, which psycopg adapts to a composite
    type instead of INT[] -- and those are two of the three re-crawl traps;
  * is_corpus quietly left to its FALSE default, which produces a full corpus
    that every aggregate then ignores.

Correctness of the SQL *against real tables* is what scripts/verify_schema.sql
and the exit-gate queries are for.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.crawler.seeders import SeededPlayer
from lol_intel.crawler.worker import DEAD, TERMINAL_FAILURE_STATUSES, LaneMatchupRow, MatchRow
from lol_intel.crawler.timeline import LaneKill, TimelineRows
from lol_intel.viewer.history import ViewerMatchRow
from lol_intel.db.stores import (
    CLAIM_PENDING,
    GIVE_UP_ON_TRANSIENT,
    INSERT_MATCH,
    INSERT_MATCHUP,
    INSERT_QUEUED,
    INSERT_VIEWER_MATCH,
    INSERT_JOB,
    START_JOB,
    PROGRESS_JOB,
    FINISH_JOB,
    FAIL_JOB,
    LATEST_DONE_JOB,
    SELECT_JOB,
    FAIL_UNFINISHED_JOBS,
    MARK_STATUS,
    REQUEUE_TRANSIENT,
    SELECT_VIEWER_MATCH_IDS,
    UPDATE_LANING_END,
    UPSERT_PLAYER,
    PgMatchQueue,
    PgMatchStore,
    PgPlayerStore,
    PgQueueStore,
    PgTimelineStore,
    PgViewerMatchStore,
    PgJobStore,
    normalise_dsn,
)


class FakeCursor:
    def __init__(self, conn, rows):
        self._conn = conn
        self._rows = rows
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self._conn.statements.append((sql, params))
        if self._conn.raise_on_execute:
            raise RuntimeError("boom")
        self.rowcount = 1

    def executemany(self, sql, seq):
        for params in seq:
            self._conn.statements.append((sql, params))
        if self._conn.raise_on_execute:
            raise RuntimeError("boom")
        self.rowcount = len(seq)

    def fetchall(self):
        if self._conn.row_sequence is not None:
            return self._conn.row_sequence.pop(0) if self._conn.row_sequence else []
        return self._rows


class FakeConn:
    """Records SQL and parameters, and whether the transaction was closed.

    `row_sequence`, when given, is a list of row-sets consumed one per
    execute()+fetchall() pair, in order -- for a method like requeue_failed()
    that runs two distinct queries on one cursor and must tell their two
    result sets apart. Existing single-query tests are unaffected: `rows`
    keeps meaning exactly what it always did when row_sequence is omitted.
    """

    def __init__(self, rows=(), row_sequence=None):
        self.statements: list[tuple[str, object]] = []
        self.rows = list(rows)
        self.row_sequence = (
            list(row_sequence) if row_sequence is not None else None
        )
        self.commits = 0
        self.rollbacks = 0
        self.raise_on_execute = False

    def cursor(self):
        return FakeCursor(self, self.rows)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def params_for(self, sql):
        return [p for s, p in self.statements if s == sql]


def match_row(**overrides) -> MatchRow:
    base = dict(
        match_id="EUW1_1",
        platform="euw1",
        queue_id=420,
        patch="26.17",
        band="HIGH",
        game_start=datetime(2025, 9, 4, 12, 0, tzinfo=timezone.utc),
        game_duration_s=1800,
    )
    base.update(overrides)
    return MatchRow(**base)


def matchup_row(**overrides) -> LaneMatchupRow:
    base = dict(
        match_id="EUW1_1",
        participant_id=1,
        puuid="puuid-1",
        role="TOP",
        band="HIGH",
        patch="26.17",
        platform="euw1",
        champion_id=101,
        opponent_id=106,
        win=True,
        gold_earned=12_000,
        cs=210,
        kills=5,
        deaths=3,
        assists=7,
        dmg_to_champs=20_000,
        vision_score=20,
        primary_style=8100,
        sub_style=8300,
        keystone_id=8112,
        perk_ids=(8112, 8126),
        summoner1_id=4,
        summoner2_id=12,
        final_items=(3000, 3001, 0, 0, 0, 0, 3340),
    )
    base.update(overrides)
    return LaneMatchupRow(**base)


def placeholders(sql: str) -> int:
    """Count bind parameters, ignoring the ::tier_band casts."""
    return sql.replace("%s::tier_band", "%s").count("%s")


# --------------------------------------------------------------------- dsn --
class TestDsn:
    """Alembic wants the dialect form; psycopg rejects it. One .env value."""

    def test_sqlalchemy_dialect_is_stripped(self):
        assert (
            normalise_dsn("postgresql+psycopg://u:p@postgres:5432/lolintel")
            == "postgresql://u:p@postgres:5432/lolintel"
        )

    def test_psycopg2_dialect_is_stripped_too(self):
        assert (
            normalise_dsn("postgresql+psycopg2://u:p@host/db")
            == "postgresql://u:p@host/db"
        )

    def test_a_plain_url_is_left_alone(self):
        url = "postgresql://u:p@postgres:5432/lolintel"
        assert normalise_dsn(url) == url

    def test_credentials_containing_the_scheme_are_not_mangled(self):
        """Only a leading dialect is stripped -- a password that happens to
        contain the string must survive intact."""
        url = "postgresql://u:postgresql+psycopg://@host/db"
        assert normalise_dsn(url) == url


# ------------------------------------------------- the load-bearing clauses --
class TestResumabilityClauses:
    """Three clauses, one each, carrying the whole restart guarantee."""

    @pytest.mark.parametrize(
        "sql", [INSERT_QUEUED, INSERT_MATCH, INSERT_MATCHUP], ids=["queue", "match", "matchup"]
    )
    def test_inserts_do_nothing_on_conflict(self, sql):
        assert "ON CONFLICT" in sql
        assert "DO NOTHING" in sql

    def test_player_upsert_refreshes_rank_rather_than_doing_nothing(self):
        """LP and division move constantly; the puuid does not. Re-seeding a
        known player must update them, not skip the row."""
        assert "ON CONFLICT (puuid) DO UPDATE" in UPSERT_PLAYER
        assert "seen_at       = now()" in UPSERT_PLAYER

    def test_claim_is_round_robin_across_slices_not_fifo(self):
        """Seeding evenly is not enough. A Challenger plays ~5x the ranked
        games of a Gold player, so HIGH contributes far more queue rows per
        seeded player -- and a FIFO drain starves LOW and MID behind it. The
        exit gate measures the result (no band under ~15% within its platform),
        so the drain has to round-robin the same way the seeder does."""
        assert "PARTITION BY platform, band" in CLAIM_PENDING
        assert "row_number()" in CLAIM_PENDING
        # rn first: the 1st row of every slice, then the 2nd of every slice...
        assert "ORDER BY rn, platform, band" in CLAIM_PENDING

    def test_claim_is_still_oldest_first_within_a_slice(self):
        """So an interrupted run resumes rather than re-walking the head."""
        assert "ORDER BY updated_at" in CLAIM_PENDING
        assert "status = 'PENDING'" in CLAIM_PENDING

    def test_claim_does_not_row_lock(self):
        """Postgres forbids FOR UPDATE alongside window functions. Safe only
        because re-ingest writes nothing new and replicas are pinned to 1."""
        assert "FOR UPDATE" not in CLAIM_PENDING

    def test_claim_never_steals_a_promoted_corpus_b_row(self):
        """Regression (S2-C/D): ENQUEUE_CORPUS_B flips a finished match to
        corpus='B', status='PENDING' for claim_pending_corpus() to pick up.
        Without this filter, the Corpus A drain's own claim_pending() --
        status='PENDING' with no corpus filter -- would claim that same row
        right back, re-fetch it through the summary endpoint instead of the
        timeline, mark it DONE again, and silently steal it from Corpus B."""
        assert "corpus = 'A'" in CLAIM_PENDING


# -------------------------------------------------------- column/param drift --
class TestStatementShape:
    @pytest.mark.parametrize(
        "sql, expected",
        [
            (UPSERT_PLAYER, 6),
            (INSERT_QUEUED, 4),
            (INSERT_MATCH, 9),
            (INSERT_MATCHUP, 25),
            (MARK_STATUS, 2),
            (CLAIM_PENDING, 1),
        ],
    )
    def test_placeholder_count(self, sql, expected):
        assert placeholders(sql) == expected

    def test_matchup_params_match_matchup_placeholders(self):
        conn = FakeConn()
        PgMatchStore(conn).save(match_row(), [matchup_row()])

        params = conn.params_for(INSERT_MATCHUP)
        assert len(params) == 1
        assert len(params[0]) == placeholders(INSERT_MATCHUP)

    def test_match_params_match_match_placeholders(self):
        conn = FakeConn()
        PgMatchStore(conn).save(match_row(), [])

        params = conn.params_for(INSERT_MATCH)[0]
        assert len(params) == placeholders(INSERT_MATCH)

    def test_every_band_placeholder_is_cast_to_the_enum(self):
        """Postgres will not coerce text to tier_band in an INSERT parameter."""
        for sql in (UPSERT_PLAYER, INSERT_QUEUED, INSERT_MATCH, INSERT_MATCHUP):
            assert "%s::tier_band" in sql


# ------------------------------------------------------------ the adapters --
class TestAdapters:
    def test_array_columns_are_lists_not_tuples(self):
        """psycopg adapts a list to INT[] and a tuple to a composite type.
        These two columns are re-crawl traps -- silently failing to write them
        costs the whole crawl."""
        conn = FakeConn()
        PgMatchStore(conn).save(match_row(), [matchup_row()])

        params = conn.params_for(INSERT_MATCHUP)[0]
        arrays = [p for p in params if isinstance(p, (list, tuple))]
        assert arrays == [[8112, 8126], [3000, 3001, 0, 0, 0, 0, 3340]]
        assert all(isinstance(a, list) for a in arrays)

    def test_is_corpus_is_written_true(self):
        """The crawler is the only write path allowed to set it."""
        conn = FakeConn()
        PgMatchStore(conn).save(match_row(), [])

        assert conn.params_for(INSERT_MATCH)[0][-1] is True

    def test_has_timeline_is_false_for_corpus_a(self):
        conn = FakeConn()
        PgMatchStore(conn).save(match_row(), [])

        assert conn.params_for(INSERT_MATCH)[0][-2] is False


# ------------------------------------------------------------ transactions --
class TestTransactions:
    def test_match_and_matchups_commit_once_together(self):
        """A partial write leaves a match with fewer than four laners, which is
        exactly what the S1-H acceptance query hunts for."""
        conn = FakeConn()
        rows = [matchup_row(participant_id=i) for i in (1, 3, 6, 8)]

        PgMatchStore(conn).save(match_row(), rows)

        assert conn.commits == 1
        assert len(conn.params_for(INSERT_MATCHUP)) == 4

    def test_a_failed_save_rolls_back_and_reraises(self):
        conn = FakeConn()
        conn.raise_on_execute = True

        with pytest.raises(RuntimeError):
            PgMatchStore(conn).save(match_row(), [matchup_row()])

        assert conn.rollbacks == 1
        assert conn.commits == 0


# ----------------------------------------------------------------- stores --
class TestStores:
    def test_queue_insert_carries_platform_band_and_corpus(self):
        conn = FakeConn()

        added = PgMatchQueue(conn).add_many(
            [QueuedMatch("EUW1_1", "euw1", "HIGH"), QueuedMatch("KR_2", "kr", "LOW")]
        )

        assert added == 2
        assert conn.params_for(INSERT_QUEUED) == [
            ("EUW1_1", "euw1", "HIGH", "A"),
            ("KR_2", "kr", "LOW", "A"),
        ]

    def test_empty_writes_touch_no_connection(self):
        """Discovery yields nothing for an inactive player far more often than
        it yields rows. Committing an empty transaction each time is waste."""
        conn = FakeConn()

        assert PgMatchQueue(conn).add_many([]) == 0
        assert PgPlayerStore(conn).upsert_many([]) == 0
        assert conn.statements == []
        assert conn.commits == 0

    def test_player_upsert_sends_rank_detail(self):
        conn = FakeConn()

        PgPlayerStore(conn).upsert_many(
            [
                SeededPlayer(
                    puuid="p-1",
                    platform="euw1",
                    band="MID",
                    tier="EMERALD",
                    division="II",
                    league_points=44,
                )
            ]
        )

        assert conn.params_for(UPSERT_PLAYER) == [
            ("p-1", "euw1", "MID", "EMERALD", "II", 44)
        ]

    def test_claim_returns_queued_matches(self):
        conn = FakeConn(rows=[("EUW1_1", "euw1", "HIGH", "A")])

        claimed = PgQueueStore(conn).claim_pending(10)

        assert claimed == [QueuedMatch("EUW1_1", "euw1", "HIGH", "A")]
        assert conn.params_for(CLAIM_PENDING) == [(10,)]

    def test_mark_records_status_and_counts_the_attempt(self):
        conn = FakeConn()

        PgQueueStore(conn).mark("EUW1_1", "SKIPPED_ROLES")

        assert conn.params_for(MARK_STATUS) == [("SKIPPED_ROLES", "EUW1_1")]
        assert "attempts = attempts + 1" in MARK_STATUS


class TestSliceDepth:
    """Seeding is demand-driven: a slice that has drained to nothing cannot be
    round-robined into, so the crawler has to know which slices are shallow."""

    def test_pending_by_slice_keys_on_platform_and_band(self):
        conn = FakeConn(rows=[("euw1", "LOW", 12), ("kr", "HIGH", 400)])

        depth = PgQueueStore(conn).pending_by_slice()

        assert depth == {("euw1", "LOW"): 12, ("kr", "HIGH"): 400}

    def test_query_counts_only_pending_work(self):
        """DONE rows are not work left to do; counting them would make a
        drained slice look healthy and stop it being topped up."""
        from lol_intel.db.stores import PENDING_BY_SLICE

        assert "status = 'PENDING'" in PENDING_BY_SLICE
        assert "GROUP BY platform, band" in PENDING_BY_SLICE

    def test_a_fully_drained_slice_is_simply_absent(self):
        """Callers use .get(key, 0), so 'no row' has to mean zero -- that is
        the case that most needs seeding."""
        conn = FakeConn(rows=[("euw1", "HIGH", 5)])

        depth = PgQueueStore(conn).pending_by_slice()

        assert depth.get(("kr", "LOW"), 0) == 0


class TestRequeueFailed:
    """S2-A: FAILED is the only status this sweep may touch. worker.py's
    module docstring is explicit that NOT_FOUND/BAD_REQUEST/MALFORMED/
    NO_REGION are permanent by construction -- if either statement here
    widened its WHERE clause to match one of those, a permanently unfetchable
    match would spin through PENDING forever."""

    def test_both_statements_filter_on_failed_only(self):
        """Sourced from worker.TERMINAL_FAILURE_STATUSES rather than a
        hardcoded list, so a status added there without updating this SQL's
        WHERE clause fails this test instead of shipping silently -- that is
        the actual safety net the constant's docstring claims to provide."""
        for sql in (REQUEUE_TRANSIENT, GIVE_UP_ON_TRANSIENT):
            assert "status = 'FAILED'" in sql
            for terminal in TERMINAL_FAILURE_STATUSES:
                if terminal == DEAD:
                    continue  # DEAD is this sweep's own output, not an input
                assert terminal not in sql

    def test_requeue_moves_attempts_under_the_cap_to_pending(self):
        assert "SET status = 'PENDING'" in REQUEUE_TRANSIENT
        assert "attempts < %s" in REQUEUE_TRANSIENT

    def test_give_up_moves_attempts_at_the_cap_to_dead(self):
        """The two comparisons must partition the space exactly -- attempts
        equal to the cap must be DEAD, not silently left in neither bucket."""
        assert "SET status = 'DEAD'" in GIVE_UP_ON_TRANSIENT
        assert "attempts >= %s" in GIVE_UP_ON_TRANSIENT

    def test_requeue_failed_runs_both_statements_and_sums_their_counts(self):
        conn = FakeConn(row_sequence=[[("A",), ("B",)], [("C",)]])

        result = PgQueueStore(conn).requeue_failed(3)

        assert result == {"requeued": 2, "dead": 1}
        assert conn.params_for(REQUEUE_TRANSIENT) == [(3,)]
        assert conn.params_for(GIVE_UP_ON_TRANSIENT) == [(3,)]
        assert conn.commits == 1

    def test_both_statements_share_the_same_cap(self):
        """A row cannot be under the cap for one statement and at it for the
        other -- both must be handed the identical max_attempts value."""
        conn = FakeConn(row_sequence=[[], []])

        PgQueueStore(conn).requeue_failed(5)

        requeue_params = conn.params_for(REQUEUE_TRANSIENT)[0]
        give_up_params = conn.params_for(GIVE_UP_ON_TRANSIENT)[0]
        assert requeue_params == give_up_params == (5,)

    def test_nothing_to_requeue_returns_zero_counts(self):
        conn = FakeConn(row_sequence=[[], []])

        assert PgQueueStore(conn).requeue_failed(3) == {"requeued": 0, "dead": 0}


class TestTimelineStore:
    """PgTimelineStore -- the Corpus B persistence adapter."""

    def test_save_timeline_uses_rows_match_id_even_with_no_frames_or_items(self):
        """Regression: match_id used to be derived from frames[0] or
        item_events[0] at the point of use, which IndexErrors the moment both
        are empty -- a real case, since laning_end_s is computed
        unconditionally from the laner map regardless of whether any frame or
        item actually matched it."""
        conn = FakeConn()
        rows = TimelineRows(
            match_id="EUW1_1",
            item_events=(),
            laning_end_s={1: 652, 3: 840},
        )

        PgTimelineStore(conn).save_timeline(rows)  # must not raise

        params = conn.params_for(UPDATE_LANING_END)
        assert sorted(params, key=lambda p: p[-1]) == [
            (652, [], [], [], "EUW1_1", 1),
            (840, [], [], [], "EUW1_1", 3),
        ]
        assert conn.commits == 1

    def test_save_timeline_writes_lane_kills_as_parallel_arrays(self):
        conn = FakeConn()
        rows = TimelineRows(
            match_id="EUW1_1",
            item_events=(),
            laning_end_s={1: 600, 6: 600},
            lane_kills={
                1: (LaneKill(3, 3, True), LaneKill(6, 5, False)),
                6: (),
            },
        )

        PgTimelineStore(conn).save_timeline(rows)

        assert sorted(conn.params_for(UPDATE_LANING_END), key=lambda p: p[-1]) == [
            (600, [3, 6], [3, 5], [True, False], "EUW1_1", 1),
            (600, [], [], [], "EUW1_1", 6),
        ]

    def test_a_failed_save_rolls_back_and_reraises(self):
        conn = FakeConn()
        conn.raise_on_execute = True
        rows = TimelineRows(
            match_id="EUW1_1", item_events=(),
            laning_end_s={1: 100},
        )

        with pytest.raises(RuntimeError):
            PgTimelineStore(conn).save_timeline(rows)

        assert conn.rollbacks == 1
        assert conn.commits == 0

class TestCorpusScopingOfQueueQueries:
    """Whether a crawl_queue query filters by corpus depends on the question it
    answers -- not on a blanket rule. Both directions are asserted here,
    because getting either one backwards is silent.

    Regression: PENDING_BY_SLICE originally had no corpus filter. With Corpus A
    drained to 0 PENDING and 25,513 Corpus B rows waiting, it reported 4,000+
    per slice, so every slice looked far above MIN_SLICE_DEPTH and the crawler
    seeded and discovered nothing while it backfilled. That trades away
    unrecoverable work (new current-patch matches, section 1.1) to do
    recoverable work (timelines for matches already stored).
    """

    def test_pending_by_slice_counts_only_corpus_a(self):
        """It exists to answer 'does Corpus A need more discovery?'."""
        from lol_intel.db.stores import PENDING_BY_SLICE

        assert "corpus = 'A'" in PENDING_BY_SLICE
        assert "status = 'PENDING'" in PENDING_BY_SLICE

    def test_requeue_queries_are_deliberately_corpus_agnostic(self):
        """A transiently failed Corpus B row deserves its retry exactly as much
        as an A row. Adding a corpus filter here would silently strand every
        failed Corpus B match."""
        for sql in (REQUEUE_TRANSIENT, GIVE_UP_ON_TRANSIENT):
            assert "corpus" not in sql.lower()

    def test_mark_status_is_keyed_on_the_primary_key(self):
        """match_id is unique across both corpora, so corpus is irrelevant."""
        assert "WHERE match_id = %s" in MARK_STATUS
        assert "corpus" not in MARK_STATUS.lower()


class TestCorpusBClaimOrder:
    """Corpus B drains newest game first. Oldest-first spent the timeline
    budget on patches the rollover policy retires first while the INCOMING
    patch sat uncovered (measured 2026-09-14: 168k backlog, 32% coverage)."""

    def test_claim_is_newest_game_first_within_each_slice(self):
        from lol_intel.db.stores import CLAIM_PENDING_CORPUS

        assert "m.game_start DESC" in CLAIM_PENDING_CORPUS
        assert "PARTITION BY q.platform, q.band" in CLAIM_PENDING_CORPUS
        assert "ORDER BY rn, platform, band" in CLAIM_PENDING_CORPUS

    def test_claim_does_not_sort_patch_strings(self):
        """'16.9' sorts after '16.18' as text -- a real mistake made earlier in
        this project. Ordering must use game_start, never the patch label."""
        from lol_intel.db.stores import CLAIM_PENDING_CORPUS

        assert "patch" not in CLAIM_PENDING_CORPUS.lower()


class TestViewerMatchStore:
    def test_statement_shape_and_conflict_clause(self):
        assert INSERT_VIEWER_MATCH.count("%s") == 20
        assert "queue_id = EXCLUDED.queue_id" in INSERT_VIEWER_MATCH
        assert "ON CONFLICT (match_id, puuid) DO UPDATE" in INSERT_VIEWER_MATCH
        assert "details_collected = true" in INSERT_VIEWER_MATCH
        assert SELECT_VIEWER_MATCH_IDS.count("%s") == 2

    def test_known_empty_ids_run_no_query(self):
        conn = FakeConn()

        assert PgViewerMatchStore(conn).known_match_ids("p-1", []) == set()
        assert conn.statements == []

    def test_save_many_records_one_value_for_each_insert_placeholder(self):
        conn = FakeConn()
        row = ViewerMatchRow(
            match_id="m-1", puuid="p-1", platform="euw1", champion_id=1,
            role="TOP", win=True,
            game_start=datetime(2025, 1, 1, tzinfo=timezone.utc),
            game_duration_s=1800,
        )

        PgViewerMatchStore(conn).save_many([row])

        recorded = conn.params_for(INSERT_VIEWER_MATCH)
        assert len(recorded) == 1
        assert len(recorded[0]) == placeholders(INSERT_VIEWER_MATCH)

    def test_save_many_records_the_queue_of_each_row(self):
        conn = FakeConn()
        row = ViewerMatchRow(
            match_id="m-1", puuid="p-1", platform="euw1", champion_id=1,
            role="UNKNOWN", win=True,
            game_start=datetime(2025, 1, 1, tzinfo=timezone.utc),
            game_duration_s=1200, queue_id=450,
        )

        PgViewerMatchStore(conn).save_many([row])

        assert conn.params_for(INSERT_VIEWER_MATCH)[0][-1] == 450

    def test_rows_for_maps_database_tuples_to_viewer_match_rows(self):
        game_start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        expected = ViewerMatchRow(
            match_id="m-1", puuid="p-1", platform="euw1", champion_id=1,
            role="TOP", win=True, game_start=game_start, game_duration_s=1800,
        )
        conn = FakeConn(rows=[(
            "m-1", "p-1", "euw1", 1, "TOP", True, game_start, 1800,
            0, 0, 0, 0, 0, 0, 0, [], [], [], True, 420,
        )])

        assert PgViewerMatchStore(conn).rows_for("p-1") == [expected]
        assert PgViewerMatchStore(conn).rows_for("p-1")[0].queue_id == 420

    def test_save_many_rolls_back_on_failure(self):
        conn = FakeConn()
        conn.raise_on_execute = True
        row = ViewerMatchRow(
            match_id="m-1", puuid="p-1", platform="euw1", champion_id=1,
            role="TOP", win=True,
            game_start=datetime(2025, 1, 1, tzinfo=timezone.utc),
            game_duration_s=1800,
        )
        with pytest.raises(RuntimeError):
            PgViewerMatchStore(conn).save_many([row])
        assert conn.rollbacks == 1
        assert conn.commits == 0


class TestJobStore:
    def test_job_statement_placeholder_counts_match_parameters(self):
        assert placeholders(INSERT_JOB) == 4
        assert placeholders(START_JOB) == 1
        assert placeholders(PROGRESS_JOB) == 3
        assert placeholders(FINISH_JOB) == 3
        assert placeholders(FAIL_JOB) == 2
        assert placeholders(LATEST_DONE_JOB) == 1
        assert placeholders(FAIL_UNFINISHED_JOBS) == 1

    def test_every_transition_statement_has_a_status_guard(self):
        assert "status = 'QUEUED'" in START_JOB
        assert "status = 'RUNNING'" in PROGRESS_JOB
        assert "status = 'RUNNING'" in FINISH_JOB
        assert "other_queue_games = %s" in FINISH_JOB
        assert "status IN ('QUEUED', 'RUNNING')" in FAIL_JOB
        assert "status IN ('QUEUED', 'RUNNING')" in FAIL_UNFINISHED_JOBS

    def test_selects_include_other_queue_games(self):
        assert "other_queue_games" in SELECT_JOB
        assert "other_queue_games" in LATEST_DONE_JOB

    def test_finish_binds_route_boolean_and_job_id(self):
        conn = FakeConn(rows=[("job-1",)])

        PgJobStore(conn).finish("job-1", "europe", True)

        assert conn.params_for(FINISH_JOB) == [("europe", True, "job-1")]
        assert "status = 'RUNNING'" in FINISH_JOB

    def test_returning_no_row_is_an_invalid_transition_and_rolls_back(self):
        from lol_intel.viewer.jobs import InvalidJobTransition

        conn = FakeConn(rows=[])
        with pytest.raises(InvalidJobTransition):
            PgJobStore(conn).start("missing")
        assert conn.rollbacks == 1
        assert conn.commits == 0

    def test_failed_job_write_rolls_back_and_reraises(self):
        conn = FakeConn()
        conn.raise_on_execute = True
        with pytest.raises(RuntimeError):
            PgJobStore(conn).fail("job-1", "internal_error")
        assert conn.rollbacks == 1
        assert conn.commits == 0

    def test_job_write_uses_only_bound_values(self):
        conn = FakeConn(rows=[("job-1",)])
        PgJobStore(conn).start("job-1")
        assert conn.params_for(START_JOB) == [("job-1",)]
        assert "job-1" not in START_JOB

    @pytest.mark.parametrize("job_id", ["not-a-uuid", "", "123", "../jobs"])
    def test_get_with_malformed_id_is_not_found_without_querying(self, job_id):
        # job.job_id is a UUID column: sending a malformed id to Postgres would
        # raise (a 500, not the contract's 404) and abort the transaction.
        conn = FakeConn(rows=[("should", "not", "be", "read")])
        assert PgJobStore(conn).get(job_id) is None
        assert conn.statements == []

    def test_job_rows_map_to_jobs_with_string_ids(self):
        import uuid

        from lol_intel.viewer.jobs import DONE, Job

        job_uuid = uuid.uuid4()
        created = datetime(2026, 9, 14, 3, 0, tzinfo=timezone.utc)
        updated = datetime(2026, 9, 14, 3, 5, tzinfo=timezone.utc)
        row = (
            job_uuid, "p-1", DONE, 150, 150, None, "europe", True,
            created, updated,
        )
        expected = Job(
            job_id=str(job_uuid), puuid="p-1", status=DONE, total=150,
            completed=150, error=None, route="europe",
            created_at=created, updated_at=updated, other_queue_games=True,
        )

        assert PgJobStore(FakeConn(rows=[row])).get(str(job_uuid)) == expected
        assert PgJobStore(FakeConn(rows=[row])).latest_done("p-1") == expected
        assert PgJobStore(FakeConn(rows=[])).latest_done("p-1") is None

    def test_create_returns_the_inserted_row(self):
        import uuid

        from lol_intel.viewer.jobs import QUEUED

        now = datetime(2026, 9, 14, 3, 0, tzinfo=timezone.utc)
        job_uuid = uuid.uuid4()
        conn = FakeConn(
            rows=[(job_uuid, "p-1", QUEUED, 0, 0, None, None, False, now, now)]
        )

        job = PgJobStore(conn).create("p-1")

        assert job.job_id == str(job_uuid)
        assert job.status == QUEUED
        (params,) = conn.params_for(INSERT_JOB)
        assert isinstance(params[0], uuid.UUID) and params[1] == "p-1"
        assert conn.commits == 1

    def test_create_with_no_returned_row_raises_instead_of_inventing_a_job(self):
        # A fabricated QUEUED job would give the viewer an id that polls 404.
        conn = FakeConn(rows=[])
        with pytest.raises(RuntimeError, match="returned no row"):
            PgJobStore(conn).create("p-1")
