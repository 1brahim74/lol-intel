"""Offline tests for the Phase 5 SQL layer.

No database is touched, and that is not a shortcut: the two failures this file
exists to catch are invisible to a live connection. A lexical patch ordering
serves the *wrong patch* without raising, and a materialised view that forgot
m.is_corpus serves a slightly wrong number that looks exactly like a right one.
The first is caught by driving the store through a recording double and by
asserting the named ordering clause; the second by reading the migration's SQL
rather than importing it (alembic is not a test dependency, so the migration is
parsed as source).
"""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

import pytest

from lol_intel.counters import models
from lol_intel.counters.refresh import (
    ADVISORY_LOCK_KEY,
    AGGREGATES,
    RefreshResult,
    refresh_aggregates,
)
from lol_intel.counters.store import (
    ACTIVE_PATCH,
    AGREEMENT_COUNTS,
    CHAMPION_SERVED,
    CORPUS_PLATFORMS,
    MATCHUP_SERVED,
    SERVING_PATCH_BOOTSTRAP,
    SERVING_PATCH_ORDER_BY,
    PgCounterStore,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "0005_phase5_counter_aggregates.py"
)


# ------------------------------------------------------------- the migration --
def _literal(node: ast.AST) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value for part in node.values if isinstance(part, ast.Constant)
        )
    raise AssertionError(f"not a string literal: {ast.dump(node)}")


def statements(function_name: str) -> list[str]:
    """Every string handed to op.execute() in one migration function, in order."""
    tree = ast.parse(MIGRATION_PATH.read_text(encoding="utf-8"))
    func = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == function_name
    )
    calls = [
        node
        for node in ast.walk(func)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "execute"
    ]
    calls.sort(key=lambda node: node.lineno)
    return [_literal(call.args[0]) for call in calls]


def definition(view: str) -> str:
    joined = " ".join(statements("upgrade"))
    assert view in joined
    return next(stmt for stmt in statements("upgrade") if view in stmt)


def upstream() -> str:
    return " ".join(statements("upgrade"))


class TestMigrationIdentity:
    def test_revision_sits_on_top_of_0004(self):
        tree = ast.parse(MIGRATION_PATH.read_text(encoding="utf-8"))
        assigned = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assigned[target.id] = ast.literal_eval(node.value)
        assert assigned["revision"] == "0005"
        assert assigned["down_revision"] == "0004"


class TestCorpusScoping:
    """R13. A viewer's own games are written with is_corpus = FALSE and may
    carry platform 'euw1' -- so every aggregate has to join match and filter on
    it, not merely filter by platform."""

    @pytest.mark.parametrize("view", ["agg_champion_band", "agg_matchup_band"])
    def test_both_materialised_views_exclude_non_corpus_matches(self, view):
        sql = definition(f"CREATE MATERIALIZED VIEW {view} AS")
        assert "JOIN match m USING (match_id)" in sql
        assert "WHERE m.is_corpus" in sql

    def test_each_band_keeps_its_own_sample_floor(self):
        assert f"HAVING count(*) >= {models.MIN_BAND_SAMPLE}" in upstream()
        assert f"{models.CI_Z} * sqrt(" in upstream()


class TestAgreementView:
    def test_a_verdict_needs_both_regions_in_every_band(self):
        sql = definition("CREATE VIEW agg_region_agreement")
        assert "HAVING count(*) = 2" in sql
        assert "HAVING count(*) = 3" in sql
        assert "bool_and(" in sql

    def test_both_regions_are_compared(self):
        sql = definition("CREATE VIEW agg_region_agreement")
        assert "max(winrate) FILTER (WHERE platform = 'euw1')" in sql
        assert "max(winrate) FILTER (WHERE platform = 'kr')" in sql
        assert "min(n)" not in sql

    def test_the_view_reads_the_per_region_aggregate(self):
        assert "FROM agg_champion_band" in definition(
            "CREATE VIEW agg_region_agreement"
        )


class TestServedViews:
    @pytest.mark.parametrize(
        "view", ["agg_champion_served", "agg_matchup_served"]
    )
    def test_pooling_happens_only_on_a_true_verdict(self, view):
        sql = definition(f"CREATE VIEW {view}")
        assert "WHERE v.poolable" in sql
        assert "b.platform IN ('euw1', 'kr')" in sql

    @pytest.mark.parametrize(
        "view", ["agg_champion_served", "agg_matchup_served"]
    )
    def test_euw_is_served_for_a_false_verdict_and_for_no_verdict(self, view):
        sql = definition(f"CREATE VIEW {view}")
        assert "v.poolable IS DISTINCT FROM TRUE" in sql
        assert "b.platform = 'euw1'" in sql
        # `= FALSE` is the tempting wording and it silently drops every
        # champion with no verdict, which is most of them on a young patch.
        assert "= FALSE" not in sql

    def test_the_pooled_baseline_sums_counts_not_winrates(self):
        sql = definition("CREATE VIEW agg_champion_served")
        assert "sum(b.n)" in sql
        assert "sum(b.wins)::numeric" in sql
        assert "pooled.wins / pooled.n AS winrate" in sql

    @pytest.mark.parametrize("view", ["agg_champion_band", "agg_matchup_band"])
    def test_the_materialised_views_carry_wins_for_exact_pooling(self, view):
        assert "sum(lm.win::int) AS wins" in definition(
            f"CREATE MATERIALIZED VIEW {view} AS"
        )

    def test_both_regions_named_by_the_store_are_the_ones_pooled(self):
        expected = "(" + ", ".join(f"'{p}'" for p in CORPUS_PLATFORMS) + ")"
        assert f"b.platform IN {expected}" in upstream()

    def test_the_pairing_view_filters_on_the_enemy_not_the_candidate(self):
        sql = definition("CREATE VIEW agg_matchup_served")
        assert "pooled.opponent_id" in sql
        assert "b.opponent_id" in sql


class TestConcurrentRefreshPreconditions:
    @pytest.mark.parametrize("view", ["agg_champion_band", "agg_matchup_band"])
    def test_each_materialised_view_has_the_unique_index_concurrently_needs(
        self, view
    ):
        assert f"CREATE UNIQUE INDEX uq_{view} ON {view}" in upstream()
        assert definition(f"CREATE UNIQUE INDEX uq_{view} ON {view}")

    def test_views_are_built_populated_and_never_refreshed_here(self):
        assert upstream().count("WITH DATA") == 2
        assert "WITH NO DATA" not in upstream()
        assert "CONCURRENTLY" not in upstream()
        assert "REFRESH" not in upstream()

    def test_downgrade_drops_dependents_before_their_sources(self):
        assert statements("downgrade") == [
            "DROP VIEW IF EXISTS agg_matchup_served",
            "DROP VIEW IF EXISTS agg_champion_served",
            "DROP VIEW IF EXISTS agg_region_agreement",
            "DROP MATERIALIZED VIEW IF EXISTS agg_matchup_band",
            "DROP MATERIALIZED VIEW IF EXISTS agg_champion_band",
        ]


# ---------------------------------------------------------------- recording --
class RecordingCursor:
    """One queued result set per statement, the way a server hands them back.

    execute() takes the next set off the queue, so the queue has to be as long
    as the number of statements the code issues. Too short and the extra
    queries read empty instead of silently reusing an earlier answer -- which
    is the point of modelling it this way.
    """

    def __init__(self, conn):
        self._conn = conn
        self._rows: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self._conn.statements.append((sql, params))
        self._rows = list(self._conn.results.pop(0)) if self._conn.results else []
        for needle in self._conn.raise_on:
            if needle in sql:
                raise RuntimeError("boom")

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class RecordingConn:
    """Records every statement and hands back queued result sets in order."""

    def __init__(self, results=(), raise_on=()):
        self.statements: list[tuple[str, object]] = []
        self.results = [list(rows) for rows in results]
        self.raise_on = tuple(raise_on)
        self.autocommit = False
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return RecordingCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def sql(self):
        return [sql for sql, _ in self.statements]


def served_row(champion_id, band, n, win_rate, ci95, poolable, source):
    return (champion_id, band, n, win_rate, ci95, poolable, source)


class TestServingPatch:
    def test_a_promoted_patch_wins_without_a_bootstrap_scan(self):
        conn = RecordingConn(results=[[("16.18",)]])

        assert PgCounterStore(conn).serving_patch() == "16.18"
        assert len(conn.statements) == 1
        assert "FROM patch_state" in conn.sql()[0]

    def test_an_unwritten_patch_state_falls_back_to_the_bootstrap_scan(self):
        conn = RecordingConn(results=[[], [("16.17",)]])

        assert PgCounterStore(conn).serving_patch() == "16.17"
        assert conn.sql()[1] == SERVING_PATCH_BOOTSTRAP

    def test_nothing_qualifies_and_none_is_served(self):
        """Better an honest empty state than the thinnest slice dressed up."""
        conn = RecordingConn(results=[[], []])

        assert PgCounterStore(conn).serving_patch() is None

    def test_the_bootstrap_scan_is_corpus_scoped_and_band_complete(self):
        sql = SERVING_PATCH_BOOTSTRAP
        assert "is_corpus" in sql
        for platform in CORPUS_PLATFORMS:
            assert f"'{platform}'" in sql
        assert f"count(*) = {len(models.BANDS)}" in sql
        assert f"min(matches) >= {models.ACTIVE_PATCH_MIN_MATCHES}" in sql

    def test_patch_ordering_is_by_time_then_number_never_by_text(self):
        """The bug the constant is named after: '16.9' sorts ABOVE '16.18' as
        text, so a lexical ORDER BY would serve the older patch the moment a
        minor version crossed a digit boundary. game_start is the real order;
        the parsed components only break a tie deterministically."""
        first, *rest = SERVING_PATCH_ORDER_BY.split(",")
        assert first.strip() == "n.game_start DESC NULLS LAST"
        assert "substring(n.patch from '^([0-9]+)')::int" in SERVING_PATCH_ORDER_BY
        assert (
            "substring(n.patch from '^[0-9]+[.]([0-9]+)')::int"
            in SERVING_PATCH_ORDER_BY
        )
        assert rest, "the numeric tie-break must be present, not a bare text sort"
        assert SERVING_PATCH_ORDER_BY in SERVING_PATCH_BOOTSTRAP
        assert sorted(["16.9", "16.18"], reverse=True)[0] == "16.9"

    def test_a_non_numeric_patch_label_cannot_abort_the_scan(self):
        """substring returns NULL on no match and NULL::int is NULL, so a
        preseason tag sorts last instead of raising on every request -- which
        split_part(...)::int would do."""
        assert "split_part" not in SERVING_PATCH_BOOTSTRAP
        assert "CASE WHEN" not in SERVING_PATCH_BOOTSTRAP


class TestAgreementCounts:
    def test_the_pass_rate_reads_its_two_halves(self):
        conn = RecordingConn(results=[[(12, 7)]])

        counts = PgCounterStore(conn).agreement_counts("16.18", "TOP")

        assert counts == models.AgreementCounts(compared=12, poolable=7)

    def test_no_verdicts_is_zero_not_an_error(self):
        conn = RecordingConn(results=[[]])

        counts = PgCounterStore(conn).agreement_counts("16.18", "TOP")

        assert counts == models.AgreementCounts(compared=0, poolable=0)

    def test_the_denominator_is_verdicts_not_candidates(self):
        """A champion with no verdict never sat the test; counting it would
        report the crawl's progress as if it were the regions disagreeing."""
        assert "FROM agg_region_agreement" in AGREEMENT_COUNTS
        assert "count(*)                         AS compared" in AGREEMENT_COUNTS
        assert "count(*) FILTER (WHERE poolable) AS poolable" in AGREEMENT_COUNTS


class TestChampionRows:
    def test_bands_arrive_grouped_under_one_champion(self):
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 1000, 0.52, 0.031, True, "MAJOR"),
            served_row(101, "MID", 1100, 0.53, 0.030, True, "MAJOR"),
            served_row(101, "HIGH", 900, 0.55, 0.033, True, "MAJOR"),
        ]])

        rows = PgCounterStore(conn).champion_rows("16.18", "TOP")

        assert len(rows) == 1
        assert rows[0].champion_id == 101
        assert rows[0].poolable is True
        assert rows[0].served.source == "MAJOR"
        assert [band.band for band in rows[0].served.bands] == ["LOW", "MID", "HIGH"]
        assert rows[0].served.complete is True

    def test_two_champions_stay_two_rows(self):
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 1000, 0.52, 0.031, True, "MAJOR"),
            served_row(102, "LOW", 950, 0.48, 0.032, True, "MAJOR"),
        ]])

        rows = PgCounterStore(conn).champion_rows("16.18", "TOP")

        assert [row.champion_id for row in rows] == [101, 102]

    def test_numbers_arrive_as_python_floats_and_ints(self):
        """Postgres returns numeric as Decimal; the policy layer compares and
        formats these, so they are converted once, here."""
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 1000, Decimal("0.5200"), Decimal("0.0310"), False, "EUW"),
        ]])

        band = PgCounterStore(conn).champion_rows("16.18", "TOP")[0].served.bands[0]

        assert band.n == 1000
        assert isinstance(band.n, int)
        assert band.win_rate == pytest.approx(0.52)
        assert band.ci95 == pytest.approx(0.031)
        assert isinstance(band.ci95, float)

    def test_a_missing_verdict_survives_as_none(self):
        """None is not False: nothing was measured, so nothing may be flagged."""
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 1000, 0.52, 0.031, None, "EUW"),
        ]])

        rows = PgCounterStore(conn).champion_rows("16.18", "TOP")

        assert rows[0].poolable is None
        assert rows[0].served.source == "EUW"

    def test_an_incomplete_champion_is_still_returned_for_policy_to_drop(self):
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 1000, 0.52, 0.031, True, "MAJOR"),
            served_row(101, "MID", 1100, 0.53, 0.030, True, "MAJOR"),
        ]])

        rows = PgCounterStore(conn).champion_rows("16.18", "TOP")

        assert rows[0].served.complete is False

    def test_patch_and_role_are_bound_parameters_not_interpolated(self):
        conn = RecordingConn(results=[[]])

        PgCounterStore(conn).champion_rows("16.18", "TOP")

        sql, params = conn.statements[0]
        assert params == ("16.18", "TOP")
        assert "16.18" not in sql

    def test_the_store_does_not_choose_an_order(self):
        """Ranking is policy (serve.py), not the database's favourite index."""
        assert "ORDER BY" not in CHAMPION_SERVED
        assert "ORDER BY" not in MATCHUP_SERVED


class TestMatchupRows:
    def test_the_selected_enemy_is_the_filter_and_the_candidates_are_the_rows(self):
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 400, 0.48, 0.05, True, "MAJOR"),
            served_row(102, "LOW", 380, 0.51, 0.05, True, "MAJOR"),
        ]])

        rows = PgCounterStore(conn).matchup_rows("16.18", "TOP", 106)

        assert [row.champion_id for row in rows] == [101, 102]
        sql, params = conn.statements[0]
        assert "opponent_id = %s" in sql
        assert params == ("16.18", "TOP", 106)

    def test_the_rows_map_like_champion_rows(self):
        conn = RecordingConn(results=[[
            served_row(101, "LOW", 400, 0.48, 0.05, None, "EUW"),
        ]])

        rows = PgCounterStore(conn).matchup_rows("16.18", "MIDDLE", 106)

        assert rows[0].poolable is None
        assert rows[0].served.source == "EUW"
        assert rows[0].served.reliable is False


class TestStoreIsReadOnly:
    def test_no_statement_in_the_store_writes_anything(self):
        """A request path that can reach a write is a request path that can
        touch patch_state or stall behind a REFRESH."""
        from lol_intel.counters import store as store_module

        banned = ("INSERT", "UPDATE", "DELETE", "REFRESH", "CREATE", "DROP")
        offenders = [
            name
            for name in dir(store_module)
            if name.isupper()
            and isinstance(getattr(store_module, name), str)
            and any(word in getattr(store_module, name).upper() for word in banned)
        ]
        assert offenders == []

    def test_every_query_is_a_select_or_a_cte(self):
        for name in (
            "ACTIVE_PATCH",
            "SERVING_PATCH_BOOTSTRAP",
            "AGREEMENT_COUNTS",
            "CHAMPION_SERVED",
            "MATCHUP_SERVED",
        ):
            from lol_intel.counters import store as store_module

            assert getattr(store_module, name).lstrip().upper().startswith(
                ("SELECT", "WITH")
            )


# ------------------------------------------------------------------ refresh --
ALL_CONCURRENT = [[(True,)], [(True,)], [], [(True,)], [], [(True,)]]
NONE_POPULATED = [[(True,)], [(False,)], [], [(False,)], [], [(True,)]]


class TestRefreshAggregates:
    def test_views_are_refreshed_in_dependency_order(self):
        conn = RecordingConn(results=ALL_CONCURRENT)

        result = refresh_aggregates(conn)

        assert [view.view for view in result.views] == list(AGGREGATES)
        assert result.skipped is False

    def test_a_populated_view_is_refreshed_concurrently(self):
        """The only refresh that does not lock readers out."""
        conn = RecordingConn(results=ALL_CONCURRENT)

        result = refresh_aggregates(conn)

        assert all(view.concurrent for view in result.views)
        assert "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_champion_band" in conn.sql()

    def test_an_unpopulated_view_is_built_with_data_instead(self):
        conn = RecordingConn(results=NONE_POPULATED)

        result = refresh_aggregates(conn)

        assert not any(view.concurrent for view in result.views)
        assert "REFRESH MATERIALIZED VIEW agg_champion_band WITH DATA" in conn.sql()
        assert "REFRESH MATERIALIZED VIEW agg_matchup_band WITH DATA" in conn.sql()

    def test_autocommit_is_on_before_any_refresh_runs(self):
        """CONCURRENTLY is illegal inside a transaction block."""
        conn = RecordingConn(results=ALL_CONCURRENT)

        refresh_aggregates(conn)

        assert conn.autocommit is True

    def test_the_lock_is_taken_and_released(self):
        conn = RecordingConn(results=ALL_CONCURRENT)

        refresh_aggregates(conn)

        assert conn.statements[0] == (
            "SELECT pg_try_advisory_lock(%s)",
            (ADVISORY_LOCK_KEY,),
        )
        assert conn.statements[-1] == (
            "SELECT pg_advisory_unlock(%s)",
            (ADVISORY_LOCK_KEY,),
        )

    def test_a_run_that_cannot_get_the_lock_refreshes_nothing(self):
        conn = RecordingConn(results=[[(False,)]])

        result = refresh_aggregates(conn)

        assert result == RefreshResult(skipped=True, views=())
        assert conn.sql() == ["SELECT pg_try_advisory_lock(%s)"]
        assert not any("REFRESH" in sql for sql in conn.sql())

    def test_the_lock_is_released_even_when_a_refresh_fails(self):
        conn = RecordingConn(results=[[(True,)]], raise_on=("REFRESH",))

        with pytest.raises(RuntimeError):
            refresh_aggregates(conn)

        assert conn.statements[-1] == (
            "SELECT pg_advisory_unlock(%s)",
            (ADVISORY_LOCK_KEY,),
        )
