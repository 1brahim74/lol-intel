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
from lol_intel.crawler.worker import LaneMatchupRow, MatchRow
from lol_intel.db.stores import (
    CLAIM_PENDING,
    INSERT_MATCH,
    INSERT_MATCHUP,
    INSERT_QUEUED,
    MARK_STATUS,
    UPSERT_PLAYER,
    PgMatchQueue,
    PgMatchStore,
    PgPlayerStore,
    PgQueueStore,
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
        self.rowcount = len(seq)

    def fetchall(self):
        return self._rows


class FakeConn:
    """Records SQL and parameters, and whether the transaction was closed."""

    def __init__(self, rows=()):
        self.statements: list[tuple[str, object]] = []
        self.rows = list(rows)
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
