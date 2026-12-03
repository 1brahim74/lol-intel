"""Offline invariants for the Phase 5 aggregate SQL and the Phase 5 store.

Nothing here needs a database. The failures these tests are written to catch
are the ones a live database would only reveal as a wrong number, days later:
a materialised view created WITHOUT DATA that makes the first nightly
CONCURRENTLY refresh illegal, a missing is_corpus filter, a served view that
filters by viewer band and silently zeroes every gap, and a serving-patch
fallback that sorts patch text and so prefers 16.9 to 16.18.

The migration is checked as source text rather than by running it, so the
assertions are on whitespace-collapsed SQL: the file is Python that builds
strings, and a fragment split across two adjacent string literals is one
statement to Postgres and two lines to a reader.
"""

from __future__ import annotations

from pathlib import Path

from lol_intel.counters.models import BANDS
from lol_intel.counters.refresh import (
    MATERIALIZED_VIEWS,
    SLOW_MATERIALIZED_VIEWS,
    REFRESH_LOCK_KEY,
    SESSION_SETTINGS,
    refresh_counters,
)
from lol_intel.counters.store import (
    SQL_AGREEMENT_COUNTS,
    SQL_CHAMPION_ROWS,
    SQL_MATCHUP_ROWS,
    SQL_PAIR_PURCHASES,
    SQL_PAIR_LANE_KILLS,
    SQL_PAIR_LANE_KILL_GAMES,
    SQL_MATCHUP_SAMPLE_ROWS,
    SQL_RAW_MATCHUP_SAMPLE_ROWS,
    SQL_PAIR_BAND_GAMES,
    SQL_PAIR_READY_OPPONENT_IDS,
    SQL_PREVIOUS_SERVING_PATCH,
    SQL_CHAMPION_BAND_ROWS,
    SQL_CHAMPION_BAND_ROWS_BY_PLATFORM,
    SQL_CHAMPION_ALL_BANDS_ROWS,
    SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM,
    SQL_CHAMPION_PURCHASES,
    SQL_CHAMPION_RUNES,
    SQL_CHAMPION_BAND_GAMES,
    SQL_SERVING_PATCH,
    SQL_STORED_PREVIOUS_PATCH,
    SQL_STORED_SERVING_PATCH,
    PgCounterStore,
    _group_served_rows,
    patch_sort_key,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0005_phase5_counter_aggregates.py"
).read_text(encoding="utf-8")
STORE_SOURCE = (
    ROOT / "src/lol_intel/counters/store.py"
).read_text(encoding="utf-8")
REFRESH_SOURCE = (
    ROOT / "src/lol_intel/counters/refresh.py"
).read_text(encoding="utf-8")
SCRIPT_SOURCE = (
    ROOT / "scripts/refresh_counters.py"
).read_text(encoding="utf-8")

# Everything after the module docstring. The docstring explains the rules in
# prose and names CONCURRENTLY and WITH NO DATA while doing so, so a check for
# "does the SQL do this" has to look past it.
TRIPLE_QUOTE = chr(34) * 3
MIGRATION_SQL = MIGRATION.split(TRIPLE_QUOTE, 2)[2]
# Comments carry the reasoning, and they also name the very words the
# assertions below search for. Strip them so a match means the SQL says it.
SQL_LINES = [
    line for line in MIGRATION_SQL.splitlines() if not line.strip().startswith("#")
]
FLAT_SQL = " ".join(" ".join(SQL_LINES).split())


def sql(start, end=None):
    """One CREATE statement out of the migration, whitespace-collapsed."""
    assert start in FLAT_SQL, f"missing from migration 0005: {start}"
    chunk = FLAT_SQL.split(start, 1)[1]
    if end is not None:
        assert end in chunk, f"missing end marker after {start}: {end}"
        chunk = chunk.split(end, 1)[0]
    return chunk


# ----------------------------------------------------------- migration SQL --


def test_both_materialised_views_filter_viewer_matches_out_of_the_corpus():
    champion_band = sql("CREATE MATERIALIZED VIEW agg_champion_band AS", "CREATE UNIQUE INDEX")
    matchup_band = sql("CREATE MATERIALIZED VIEW agg_matchup_band AS", "CREATE UNIQUE INDEX")
    for statement in (champion_band, matchup_band):
        assert "JOIN match m USING (match_id) WHERE m.is_corpus" in statement


def test_materialised_views_are_created_populated_so_the_first_concurrent_refresh_is_legal():
    # CONCURRENTLY is rejected on a view that has never been populated. Creating
    # these WITH NO DATA would leave the endpoint empty until an operator
    # discovered a hidden first-refresh step.
    champion_band = sql("CREATE MATERIALIZED VIEW agg_champion_band AS", "CREATE UNIQUE INDEX")
    matchup_band = sql("CREATE MATERIALIZED VIEW agg_matchup_band AS", "CREATE UNIQUE INDEX")
    for statement in (champion_band, matchup_band):
        assert "WITH DATA" in statement
        assert "WITH NO DATA" not in statement
    # The migration itself must not refresh: it cannot, and it does not need to.
    assert "CONCURRENTLY" not in FLAT_SQL


def test_unique_indexes_cover_the_full_grouping_key_of_each_materialised_view():
    # CONCURRENTLY needs a unique index on column names, over the full key.
    assert "CREATE UNIQUE INDEX uq_agg_champion_band" in FLAT_SQL
    assert "(platform, patch, role, champion_id, band)" in FLAT_SQL
    assert "CREATE UNIQUE INDEX uq_agg_matchup_band" in FLAT_SQL
    assert "(platform, patch, role, champion_id, opponent_id, band)" in FLAT_SQL


def test_the_per_band_sample_floor_is_applied_in_sql_not_left_to_callers():
    assert "MIN_BAND_SAMPLE = 150" in MIGRATION
    champion_band = sql("CREATE MATERIALIZED VIEW agg_champion_band AS", "CREATE UNIQUE INDEX")
    matchup_band = sql("CREATE MATERIALIZED VIEW agg_matchup_band AS", "CREATE UNIQUE INDEX")
    assert "HAVING count(*) >= {MIN_BAND_SAMPLE}" in champion_band
    assert "HAVING count(*) >= {MIN_BAND_SAMPLE}" in matchup_band


def test_agreement_requires_both_regions_in_every_band_then_all_three_bands():
    agreement = sql("CREATE VIEW agg_region_agreement AS", "CREATE VIEW agg_champion_pooled AS")
    assert "HAVING count(*) = 2" in agreement
    assert "HAVING count(*) = 3" in agreement
    # The documented proportion-difference test, not a fixed epsilon.
    assert "abs(p_euw - p_kr)" in agreement
    assert "1.96" in agreement
    assert "p_euw * (1 - p_euw) / n_euw + p_kr * (1 - p_kr) / n_kr" in agreement


def test_pooled_views_recompute_the_proportion_from_both_regions():
    pooled = sql("CREATE VIEW agg_champion_pooled AS", "CREATE VIEW agg_matchup_pooled AS")
    assert "WHERE platform IN (" in pooled
    assert "sum(n)" in pooled
    assert "sum(wins)::float8 / sum(n)" in pooled


def test_a_one_region_pair_band_cannot_be_served_as_major():
    # A pair is not a champion. A champion reaching these views has already
    # passed the agreement test, which clears both regions in all three bands;
    # a *pair* has no such verdict, so a band can clear n=150 in EUW and not in
    # KR. Without a region guard in the pooled base, three such bands -- say two
    # from EUW and one from KR -- form a complete three-band pivot, pass
    # bands_on_basis = 3 below, and get served as MAJOR with a total that no
    # single region supports and that was never pooled. The guard is therefore
    # the difference between a pooled number and a mislabelled one.
    matchup_pooled = sql(
        "CREATE VIEW agg_matchup_pooled AS", "CREATE VIEW agg_champion_served AS"
    )
    assert "HAVING count(DISTINCT platform) = 2" in matchup_pooled
    # DISTINCT is the load-bearing word: counting rows would let two rows from
    # one region satisfy a guard that is supposed to mean two regions.
    assert "count(platform) = 2" not in matchup_pooled
    # The guard has to sit on the region-restricted base, after the region
    # filter, or it is guarding a different relation than the one served.
    assert matchup_pooled.index("WHERE platform IN (") < matchup_pooled.index(
        "HAVING count(DISTINCT platform)"
    )
    assert "GROUP BY 1, 2, 3, 4, 5 HAVING count(DISTINCT platform) = 2" in matchup_pooled

    # One band short is still no pair: dropping the single-region band leaves
    # two, and the served view is all-or-nothing by design. So the failure mode
    # of a thin region is a suppressed pair -- matchup null, champion-level gap
    # kept -- and never a MAJOR row built from one region's games.
    matchup = sql("CREATE VIEW agg_matchup_served AS", "CREATE VIEW agg_serving_patch AS")
    assert "WHERE bands_on_basis = 3" in matchup
    assert "FROM agg_matchup_pooled p" in matchup


def test_the_champion_pooled_base_carries_the_same_region_guard_as_the_pair():
    # The champion verdict already implies both regions in every band, so this
    # guard is a restatement rather than a new filter -- which is exactly why
    # it is worth asserting: the two pooled bases must agree about what MAJOR
    # means, and a loosened verdict join must not silently widen either one.
    champion_pooled = sql(
        "CREATE VIEW agg_champion_pooled AS", "CREATE VIEW agg_matchup_pooled AS"
    )
    assert "HAVING count(DISTINCT platform) = 2" in champion_pooled
    assert "GROUP BY 1, 2, 3, 4 HAVING count(DISTINCT platform) = 2" in champion_pooled


def test_served_views_pool_only_a_true_verdict_and_fall_back_to_euw_otherwise():
    served = sql("CREATE VIEW agg_champion_served AS", "CREATE VIEW agg_matchup_served AS")
    assert "WHERE v.poolable IS TRUE" in served
    assert "WHERE b.platform = " in served and "AND v.poolable IS NOT TRUE" in served
    assert "WHERE bands_on_basis = 3" in served


def test_served_views_never_filter_by_viewer_band():
    # LOW is an input to the gap. A band filter here is the bug that silently
    # zeroes the Executability Gap for every MID and HIGH viewer.
    ends = {
        "agg_champion_served": "CREATE VIEW agg_matchup_served AS",
        "agg_matchup_served": "CREATE VIEW agg_serving_patch AS",
    }
    for view, end in ends.items():
        statement = sql(f"CREATE VIEW {view} AS", end)
        for band in BANDS:
            assert f"'{band}'" not in statement, f"{view} filters by band {band}"


def test_matchup_served_pools_on_the_candidate_champions_verdict_not_the_pairs():
    matchup = sql("CREATE VIEW agg_matchup_served AS", "CREATE VIEW agg_serving_patch AS")
    assert "JOIN agg_region_agreement v" in matchup
    assert "v.poolable IS TRUE" in matchup
    assert "v.poolable IS NOT TRUE" in matchup
    # The pair key includes the opponent; the champion key does not.
    assert "PARTITION BY r.patch, r.role, r.champion_id, r.opponent_id" in matchup


def test_serving_patch_prefers_active_then_requires_the_promotion_bar_in_every_band():
    assert "ACTIVE_PATCH_MIN_MATCHES = 25_000" in MIGRATION
    serving = sql("CREATE VIEW agg_serving_patch AS")
    assert "FROM patch_state ps WHERE ps.status = 'ACTIVE'" in serving
    assert "basis_rank" in serving
    for band in BANDS:
        assert (
            f"count(*) FILTER (WHERE m.band = '{band}') >= {{ACTIVE_PATCH_MIN_MATCHES}}"
            in serving
        ), band


def test_serving_patch_orders_by_real_elapsed_time_not_patch_text():
    serving = sql("CREATE VIEW agg_serving_patch AS")
    assert "max(m.game_start)" in serving
    order_by = serving.split("ORDER BY", 1)[1]
    positions = [
        order_by.index("last_game_start DESC NULLS LAST"),
        order_by.index("major DESC"),
        order_by.index("minor DESC"),
        order_by.index("patch DESC"),
    ]
    assert positions == sorted(positions)


def test_patch_text_is_not_lexically_sortable_and_the_fallback_does_not_try():
    # The trap this ordering exists to avoid: as text, 16.9 sorts after 16.18.
    assert "16.18" < "16.9"
    assert patch_sort_key("16.18") > patch_sort_key("16.9")
    assert patch_sort_key("16.17") < patch_sort_key("16.18")
    assert patch_sort_key("16") == (16, 0)
    assert patch_sort_key("nonsense") == (0, 0)


def test_the_fallback_ordering_serves_the_newer_patch_where_lexical_order_would_not():
    # A model of the view's ORDER BY, checked against the case that motivated
    # it: 16.18 is newer, 16.9 is textually "bigger", and only the
    # game_start-based ordering picks the patch the rollover policy would serve.
    candidates = [("16.9", 1_700_000_000, 16, 9), ("16.18", 1_760_000_000, 16, 18)]

    def key(row):
        patch, last_game_start, major, minor = row
        return (1, -last_game_start, -major, -minor)

    assert sorted(candidates, key=key)[0][0] == "16.18"
    assert sorted(candidates, key=lambda row: row[0], reverse=True)[0][0] == "16.9"


def test_the_downgrade_drops_the_dependants_before_the_materialised_views():
    downgrade = MIGRATION.split("def downgrade() -> None:", 1)[1]
    order = [
        downgrade.index("DROP VIEW IF EXISTS agg_serving_patch"),
        downgrade.index("DROP VIEW IF EXISTS agg_champion_served"),
        downgrade.index("DROP VIEW IF EXISTS agg_region_agreement"),
        downgrade.index("DROP MATERIALIZED VIEW IF EXISTS agg_champion_band"),
    ]
    assert order == sorted(order)


# ------------------------------------------------------------- store layer --


def test_every_store_read_comes_from_a_view_that_already_applied_the_filters():
    # The corpus filter and the sample floor live in migration 0005. If a store
    # query reached lane_matchup or match directly it would bypass both.
    for statement in (
        SQL_SERVING_PATCH,
        SQL_AGREEMENT_COUNTS,
        SQL_CHAMPION_ROWS,
        SQL_MATCHUP_ROWS,
    ):
        assert "FROM agg_" in statement
        assert "lane_matchup" not in statement
        assert "FROM match" not in statement
    assert SQL_SERVING_PATCH.strip().startswith("SELECT patch")
    assert "agg_counter_window_serving_patch" in SQL_SERVING_PATCH
    assert "agg_counter_window_matchup_served" in SQL_MATCHUP_ROWS
    assert "opponent_id = %s" in SQL_MATCHUP_ROWS
    assert "agg_counter_window_champion_served" in SQL_CHAMPION_ROWS


def test_nothing_in_the_phase_5_read_path_writes_patch_state():
    # Promotion is the rollover policy's job (section 9.1). An endpoint that
    # promoted a patch as a side effect of a page view would make the served
    # patch depend on who loaded the site.
    for source in (STORE_SOURCE, REFRESH_SOURCE, SCRIPT_SOURCE):
        # The refresh job caches which patch is serving in its own table. That
        # records the rollover policy's answer; it does not decide one.
        source = source.replace("INSERT INTO counter_patch_state", "")
        # Likewise the refresh job's per-page "has a pick to publish" answers.
        source = source.replace("INSERT INTO counter_published", "")
        source = source.replace("DELETE FROM counter_published", "")
        for keyword in (
            "INSERT INTO",
            "DELETE FROM",
            "UPDATE patch_state",
            "UPDATE match",
            "UPDATE lane_matchup",
        ):
            assert keyword not in source, f"{keyword!r} found in a read-only module"


def test_grouping_keeps_missing_bands_absent_rather_than_zero():
    rows = [
        (7, "MAJOR", True, "LOW", 10, 0.4, 0.3),
        (7, "MAJOR", True, "MID", 20, 0.5, 0.2),
        (7, "MAJOR", True, "HIGH", 30, 0.6, 0.1),
        (9, "EUW", False, "LOW", 5, 0.2, 0.4),
        (9, "EUW", False, "HIGH", 6, 0.3, 0.4),
    ]
    grouped = _group_served_rows(rows)

    poolable, served = grouped[7]
    assert poolable is True
    assert served.source == "MAJOR"
    assert served.complete is True
    assert served.n_min_band == 10
    assert [row.band for row in served.bands] == ["LOW", "MID", "HIGH"]
    assert served.by_band["HIGH"].win_rate == 0.6
    assert served.by_band["HIGH"].ci95 == 0.1

    poolable, served = grouped[9]
    assert poolable is False
    assert served.source == "EUW"
    # Two bands is not a smaller claim, it is no claim: MID is absent, not 0.
    assert served.complete is False
    assert set(served.by_band) == {"LOW", "HIGH"}


def test_a_missing_verdict_survives_the_grouping_as_none_not_false():
    grouped = _group_served_rows([(4, "EUW", None, "LOW", 1, 0.5, 0.5)])
    poolable, served = grouped[4]
    assert poolable is None
    assert served.complete is False


class StoreCursor:
    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, params=None):
        self._conn.queries.append(statement)
        self._conn.last_params = params
        self._statement = statement

    def fetchone(self):
        if getattr(self, "_statement", None) in (
            SQL_STORED_SERVING_PATCH,
            SQL_STORED_PREVIOUS_PATCH,
        ):
            return self._conn.stored
        return self._conn.one

    def fetchall(self):
        return list(self._conn.all_rows)


class StoreConn:
    def __init__(self, one=None, all_rows=(), stored=None):
        # `stored` answers the refresh job's one-row patch table; None means it
        # has not been written yet, so readers fall back to the table scans.
        self.stored = stored
        self.one = one
        self.all_rows = list(all_rows)
        self.last_params = None
        self.queries = []
        self.commits = 0

    def cursor(self):
        return StoreCursor(self)

    def commit(self):
        self.commits += 1


def test_serving_patch_is_none_when_no_patch_qualifies():
    conn = StoreConn(one=None)
    assert PgCounterStore(conn).serving_patch() is None
    assert conn.commits == 2  # the stored-state lookup, then the scan


def test_the_stored_patch_state_answers_without_scanning_the_match_table():
    conn = StoreConn(one=("SCAN",), stored=("16.19",))
    store = PgCounterStore(conn)

    assert store.serving_patch() == "16.19"
    assert conn.queries == [SQL_STORED_SERVING_PATCH]

    conn = StoreConn(one=("SCAN",), stored=("16.18",))
    assert PgCounterStore(conn).previous_serving_patch("16.19") == "16.18"
    assert conn.queries == [SQL_STORED_PREVIOUS_PATCH]
    assert conn.last_params == ("16.19",)


def test_a_stored_none_previous_patch_is_trusted_not_rescanned():
    conn = StoreConn(one=("SCAN",), stored=(None,))

    assert PgCounterStore(conn).previous_serving_patch("16.19") is None
    assert conn.queries == [SQL_STORED_PREVIOUS_PATCH]


def test_serving_patch_returns_the_label_the_view_selected():
    conn = StoreConn(one=("16.18",))
    assert PgCounterStore(conn).serving_patch() == "16.18"


def test_previous_serving_patch_is_none_when_nothing_older_qualifies():
    conn = StoreConn(one=None)
    assert PgCounterStore(conn).previous_serving_patch("16.19") is None
    assert conn.commits == 2


def test_previous_serving_patch_passes_the_given_patch_three_times():
    # Once to parse its own version for the comparison, once more for the
    # same reason, and once to exclude it from the candidates -- the query
    # must never silently re-derive "current" from a different source.
    conn = StoreConn(one=("16.18",))
    assert PgCounterStore(conn).previous_serving_patch("16.19") == "16.18"
    assert conn.last_params == ("16.19", "16.19", "16.19")


def test_the_previous_patch_query_excludes_the_given_patch_and_compares_real_versions():
    assert "m.patch <> %s" in SQL_PREVIOUS_SERVING_PATCH
    assert "(q.major, q.minor) < (c.major, c.minor)" in SQL_PREVIOUS_SERVING_PATCH
    # No patch_state override: unlike agg_serving_patch, "previous" is purely
    # data-driven, so this query names no such table.
    assert "patch_state" not in SQL_PREVIOUS_SERVING_PATCH


def test_champion_band_rows_read_the_per_band_served_view():
    assert "FROM agg_champion_served_band" in SQL_CHAMPION_BAND_ROWS
    assert "WHERE patch = %s AND role = %s AND band = %s" in SQL_CHAMPION_BAND_ROWS


def test_champion_band_rows_carry_the_raw_win_count():
    conn = StoreConn(
        all_rows=[
            (122, "MAJOR", True, 340, 178, 0.523, 0.053),
            (14, "EUW", None, 210, 96, 0.457, 0.067),
        ]
    )
    rows = PgCounterStore(conn).champion_band_rows("16.18", "TOP", "HIGH")
    assert conn.last_params == ("16.18", "TOP", "HIGH")
    assert [row.champion_id for row in rows] == [122, 14]
    assert (rows[0].source, rows[0].poolable, rows[0].n, rows[0].wins) == ("MAJOR", True, 340, 178)
    assert (rows[1].source, rows[1].poolable) == ("EUW", None)


def test_champion_band_rows_for_a_named_region_read_the_raw_platform_view():
    assert "FROM agg_champion_band" in SQL_CHAMPION_BAND_ROWS_BY_PLATFORM
    assert "WHERE platform = %s AND patch = %s AND role = %s AND band = %s" in SQL_CHAMPION_BAND_ROWS_BY_PLATFORM

    conn = StoreConn(all_rows=[(122, 210, 108, 0.514, 0.068)])
    rows = PgCounterStore(conn).champion_band_rows("16.18", "TOP", "LOW", region="SEA")
    # The platform mapping, not the human region name, reaches Postgres.
    assert conn.last_params == ("sg2", "16.18", "TOP", "LOW")
    assert (rows[0].source, rows[0].poolable) == ("SEA", None)
    assert (rows[0].n, rows[0].wins) == (210, 108)


def test_all_ranks_sums_bands_and_recomputes_the_statistics():
    assert "sum(n)::bigint AS n" in SQL_CHAMPION_ALL_BANDS_ROWS
    assert "sum(wins)::bigint AS wins" in SQL_CHAMPION_ALL_BANDS_ROWS
    assert "band = %s" not in SQL_CHAMPION_ALL_BANDS_ROWS
    assert "HAVING count(DISTINCT band) = 3" in SQL_CHAMPION_ALL_BANDS_ROWS

    conn = StoreConn(all_rows=[(122, "MAJOR", True, 600, 330)])
    rows = PgCounterStore(conn).champion_band_rows("16.18", "TOP", "ALL")

    assert conn.last_params == ("16.18", "TOP")
    assert conn.commits == 1
    assert (rows[0].n, rows[0].wins) == (600, 330)
    assert (rows[0].win_rate, rows[0].ci95) == (0.55, 0.04)


def test_all_ranks_for_one_server_sums_that_platform_only():
    assert "FROM agg_champion_band" in SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM
    assert (
        "WHERE platform = %s AND patch = %s AND role = %s"
        in SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM
    )
    assert "band = %s" not in SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM
    assert (
        "HAVING count(DISTINCT band) = 3"
        in SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM
    )

    conn = StoreConn(all_rows=[(122, 240, 132)])
    rows = PgCounterStore(conn).champion_band_rows(
        "16.18", "TOP", "ALL", region="SEA"
    )

    assert conn.last_params == ("sg2", "16.18", "TOP")
    assert (rows[0].source, rows[0].poolable) == ("SEA", None)
    assert (rows[0].n, rows[0].wins, rows[0].win_rate) == (240, 132, 0.55)


def test_agreement_counts_default_to_zero_when_there_is_no_row():
    store = PgCounterStore(StoreConn(one=None))
    counts = store.agreement_counts("16.18", "TOP")
    assert (counts.compared, counts.poolable) == (0, 0)


def test_champion_rows_are_grouped_from_the_served_view():
    conn = StoreConn(
        all_rows=[
            (7, "MAJOR", True, "HIGH", 30, 0.6, 0.1),
            (7, "MAJOR", True, "LOW", 10, 0.4, 0.3),
            (7, "MAJOR", True, "MID", 20, 0.5, 0.2),
        ]
    )
    rows = PgCounterStore(conn).champion_rows("16.18", "TOP")
    assert len(rows) == 1
    assert rows[0].champion_id == 7
    assert rows[0].served.source == "MAJOR"
    assert [row.band for row in rows[0].served.bands] == ["LOW", "MID", "HIGH"]
    assert conn.last_params == ("16.18", "TOP")


def test_popular_champion_ids_use_the_requested_role_band_and_limit():
    conn = StoreConn(all_rows=[(266,), (58,), (54,)])
    assert PgCounterStore(conn).popular_champion_ids("16.18", "TOP", "MID", 6) == [266, 58, 54]
    assert conn.last_params == ("16.18", "TOP", "MID", 6)


def test_matchup_rows_are_scoped_to_the_selected_enemy():
    conn = StoreConn(all_rows=[(7, "EUW", False, "LOW", 10, 0.4, 0.3)])
    rows = PgCounterStore(conn).matchup_rows("16.18", "MIDDLE", 58)
    assert rows[0].poolable is False
    assert conn.last_params == ("16.18", "MIDDLE", 58)


# ------------------------------------------------------------ refresh path --


class RefreshCursor:
    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, params=None):
        self._conn.executed.append((statement, params))
        if self._conn.raise_on is not None and self._conn.raise_on in statement:
            raise RuntimeError("refresh failed")
        if "pg_try_advisory_lock" in statement:
            self._conn.pending = self._conn.lock_result
        elif "relispopulated" in statement:
            self._conn.pending = (self._conn.populated.get(params[0], True),)
        elif statement == SQL_SERVING_PATCH:
            self._conn.pending = ("16.19",)
        elif statement == SQL_PREVIOUS_SERVING_PATCH:
            self._conn.pending = ("16.18",)
        else:
            self._conn.pending = None

    def fetchone(self):
        return self._conn.pending

    def fetchall(self):
        return []


class RefreshConn:
    def __init__(self, *, lock=True, populated=None, raise_on=None, autocommit=False):
        self.autocommit = autocommit
        self.lock_result = (lock,)
        self.populated = populated or {}
        self.raise_on = raise_on
        self.executed = []
        self.pending = None

    def cursor(self):
        return RefreshCursor(self)

    def refreshes(self):
        return [
            statement
            for statement, _ in self.executed
            if statement.startswith("REFRESH")
        ]


def test_refresh_declines_when_another_refresh_holds_the_lock():
    conn = RefreshConn(lock=False)
    result = refresh_counters(conn)
    assert result["skipped"] is True
    assert result["refreshed"] == []
    assert conn.refreshes() == []
    assert not any(
        "pg_advisory_unlock" in statement for statement, _ in conn.executed
    )


def test_refresh_is_concurrent_for_populated_views_and_in_dependency_order():
    conn = RefreshConn(lock=True)
    result = refresh_counters(conn)
    assert result["skipped"] is False
    assert conn.refreshes() == [
        f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view}"
        for view in MATERIALIZED_VIEWS
    ]
    # One per view, however many there are: spelling the count out again is a
    # second place for it to drift.
    assert [step["concurrently"] for step in result["refreshed"]] == [True] * len(
        MATERIALIZED_VIEWS
    )
    # The champion view feeds the agreement view that gates pooling, so it is
    # refreshed first. The window views follow their single-patch sources.
    assert list(MATERIALIZED_VIEWS) == [
        "agg_champion_band",
        "agg_matchup_band",
        "agg_matchup_sample",
        "agg_counter_window_champion_band",
        "agg_counter_window_matchup_band",
        "agg_counter_window_matchup_sample",
        "agg_jungle_champion_band",
        "agg_bot_duo",
        "agg_jungle_matchup",
        "agg_support_matchup",
    ]
    assert any(
        "pg_advisory_unlock" in statement for statement, _ in conn.executed
    )
    assert any(
        "UPDATE counter_refresh_state" in statement
        for statement, _ in conn.executed
    )


def test_refresh_records_the_serving_and_previous_patch_for_cheap_reads():
    conn = RefreshConn(lock=True)
    refresh_counters(conn)

    upserts = [
        params for statement, params in conn.executed
        if "INSERT INTO counter_patch_state" in statement
    ]
    assert upserts == [("16.19", "16.18")]
    # Written before the refresh timestamp, so "refreshed" never outruns it.
    order = [statement for statement, _ in conn.executed]
    assert (
        next(i for i, s in enumerate(order) if "INSERT INTO counter_patch_state" in s)
        < next(i for i, s in enumerate(order) if "UPDATE counter_refresh_state" in s)
    )


def test_refresh_uses_bounded_session_memory_without_changing_other_processes():
    conn = RefreshConn(lock=True)
    refresh_counters(conn)
    statements = [statement for statement, _ in conn.executed]
    assert list(SESSION_SETTINGS) == [
        "SET work_mem = '64MB'",
        "SET maintenance_work_mem = '64MB'",
    ]
    assert all(statement in statements for statement in SESSION_SETTINGS)
    first_refresh = next(
        i for i, statement in enumerate(statements) if statement.startswith("REFRESH")
    )
    assert all(statements.index(setting) < first_refresh for setting in SESSION_SETTINGS)


def test_refresh_falls_back_to_a_blocking_refresh_on_an_unpopulated_view():
    conn = RefreshConn(lock=True, populated={"agg_champion_band": False})
    refresh_counters(conn)
    assert conn.refreshes() == [
        "REFRESH MATERIALIZED VIEW agg_champion_band",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_matchup_band",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_matchup_sample",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_counter_window_champion_band",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_counter_window_matchup_band",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_counter_window_matchup_sample",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_jungle_champion_band",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_bot_duo",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_jungle_matchup",
        "REFRESH MATERIALIZED VIEW CONCURRENTLY agg_support_matchup",
    ]


def test_refresh_requires_autocommit_because_concurrently_forbids_a_transaction():
    conn = RefreshConn(lock=True, autocommit=False)
    refresh_counters(conn)
    assert conn.autocommit is True


def test_a_failed_refresh_still_releases_the_lock():
    conn = RefreshConn(lock=True, raise_on="agg_matchup_band")
    try:
        refresh_counters(conn)
    except RuntimeError:
        pass
    else:
        raise AssertionError("the refresh failure should propagate")
    assert any(
        "pg_advisory_unlock" in statement for statement, _ in conn.executed
    )
    assert not any(
        "UPDATE counter_refresh_state" in statement
        for statement, _ in conn.executed
    )


def test_refresh_uses_its_own_advisory_lock_key():
    # A key shared with the crawler would let a nightly refresh block ingest.
    assert REFRESH_LOCK_KEY == int.from_bytes(b"counters", "big")
    assert len(b"counters") == 8


# ------------------------------------------- pair sample reads (0007) --
def test_the_sample_query_has_no_floor_and_selects_no_win_rate():
    # The whole point of the view: it keeps the buckets the 150-game floor
    # rejects. Selecting a rate here would hand callers the noise the floor
    # exists to suppress.
    assert SQL_MATCHUP_SAMPLE_ROWS.count("%s") == 3
    assert "agg_counter_window_matchup_sample" in SQL_MATCHUP_SAMPLE_ROWS
    assert "HAVING" not in SQL_MATCHUP_SAMPLE_ROWS.upper()
    assert "winrate" not in SQL_MATCHUP_SAMPLE_ROWS
    assert "ci95" not in SQL_MATCHUP_SAMPLE_ROWS


def test_raw_sample_query_is_narrow_and_kept_separate_from_normal_page_counts():
    assert SQL_RAW_MATCHUP_SAMPLE_ROWS.count("%s") == 4
    assert "agg_counter_window_matchup_band" in SQL_RAW_MATCHUP_SAMPLE_ROWS
    assert "wins" in SQL_RAW_MATCHUP_SAMPLE_ROWS
    assert "HAVING" not in SQL_RAW_MATCHUP_SAMPLE_ROWS.upper()


def test_pair_readiness_reuses_the_served_view_instead_of_rederiving_the_rule():
    # The window served view already enforces "three bands on one basis"; a second
    # copy of that rule here would be a second place for it to drift.
    assert SQL_PAIR_READY_OPPONENT_IDS.count("%s") == 2
    assert "agg_counter_window_matchup_served" in SQL_PAIR_READY_OPPONENT_IDS
    assert "150" not in SQL_PAIR_READY_OPPONENT_IDS


def test_sample_rows_are_mapped_with_their_platform_and_band():
    conn = StoreConn(
        all_rows=[
            (54, "euw1", "LOW", 142),
            (54, "kr", "LOW", 500),
        ]
    )
    rows = PgCounterStore(conn).matchup_sample_rows("16.18", "TOP", 126)
    assert [(row.champion_id, row.platform, row.band, row.n) for row in rows] == [
        (54, "euw1", "LOW", 142),
        (54, "kr", "LOW", 500),
    ]
    assert conn.last_params == ("16.18", "TOP", 126)
    assert conn.commits == 1


def test_pair_ready_opponent_ids_are_plain_ints():
    conn = StoreConn(all_rows=[(54,), (266,)])
    assert PgCounterStore(conn).pair_ready_opponent_ids("16.18", "TOP") == [54, 266]
    assert conn.last_params == ("16.18", "TOP")


# ------------------------------------------- clustered build reads (4.1) --
def test_the_pair_purchase_read_covers_every_game_of_the_matchup():
    # One query for the whole pair: clustering is a policy decision and happens
    # in Python, where it can be tested against hand-written games.
    assert SQL_PAIR_PURCHASES.count("%s") == 4
    assert "FROM counter_patch_window w" in SQL_PAIR_PURCHASES
    assert "lm.band = 'HIGH'" in SQL_PAIR_PURCHASES
    assert "m.is_corpus" in SQL_PAIR_PURCHASES
    assert "ie.participant_id = lm.participant_id" in SQL_PAIR_PURCHASES
    # Ordered so the caller can walk it game by game without re-sorting.
    assert "ORDER BY lm.match_id, ie.ts_ms, ie.item_id" in SQL_PAIR_PURCHASES


def test_purchase_rows_carry_the_game_and_its_result():
    conn = StoreConn(
        all_rows=[
            ("EUW1_1", True, 1055, 12_000),
            ("EUW1_1", True, 6631, 648_000),
        ]
    )
    rows = PgCounterStore(conn).pair_purchases("16.18", "TOP", 122, 14)
    assert [(r.match_id, r.win, r.item_id, r.ts_ms) for r in rows] == [
        ("EUW1_1", True, 1055, 12_000),
        ("EUW1_1", True, 6631, 648_000),
    ]
    assert conn.last_params == ("16.18", "TOP", 122, 14)
    assert conn.commits == 1


# ---------------------------------------- champion build reads (4.3) --
def test_the_champion_purchase_read_has_no_opponent_scope():
    # Same shape as the pair read, minus the opponent_id filter: a champion's
    # build is a fact about the champion, not the enemy it happened to face.
    assert SQL_CHAMPION_PURCHASES.count("%s") == 3
    assert "opponent_id" not in SQL_CHAMPION_PURCHASES
    assert "lm.band = 'HIGH'" in SQL_CHAMPION_PURCHASES
    assert "m.is_corpus" in SQL_CHAMPION_PURCHASES


def test_champion_purchases_carry_the_game_and_its_result():
    conn = StoreConn(all_rows=[("EUW1_1", True, 6631, 648_000)])
    rows = PgCounterStore(conn).champion_purchases("16.18", "TOP", 122)
    assert [(r.match_id, r.win, r.item_id, r.ts_ms) for r in rows] == [
        ("EUW1_1", True, 6631, 648_000)
    ]
    assert conn.last_params == ("16.18", "TOP", 122)


def test_the_champion_rune_read_has_no_opponent_scope_either():
    assert SQL_CHAMPION_RUNES.count("%s") == 3
    assert "opponent_id" not in SQL_CHAMPION_RUNES
    assert "lm.keystone_id" in SQL_CHAMPION_RUNES
    assert "lm.primary_style" in SQL_CHAMPION_RUNES
    assert "lm.sub_style" in SQL_CHAMPION_RUNES
    assert "lm.perk_ids" in SQL_CHAMPION_RUNES


def test_champion_runes_carry_a_missing_rune_page_as_none_not_zero():
    conn = StoreConn(
        all_rows=[
            ("EUW1_1", 8112, 8100, 8200, [8112, 8126, 8139, 8106, 8234, 8236]),
            ("EUW1_2", None, None, None, None),
        ]
    )
    rows = PgCounterStore(conn).champion_runes("16.18", "TOP", 122)
    assert (rows[0].keystone_id, rows[0].primary_style, rows[0].sub_style) == (
        8112, 8100, 8200,
    )
    assert rows[0].rune_ids == (8112, 8126, 8139, 8106, 8234, 8236)
    assert (rows[1].keystone_id, rows[1].primary_style, rows[1].sub_style, rows[1].rune_ids) == (
        None, None, None, None,
    )


def test_champion_band_games_sums_across_the_windowed_view():
    assert "FROM agg_counter_window_champion_band" in SQL_CHAMPION_BAND_GAMES
    conn = StoreConn(one=(1842,))
    assert PgCounterStore(conn).champion_band_games("16.18", "TOP", 122, "HIGH") == 1842
    assert conn.last_params == ("16.18", "TOP", 122, "HIGH")


def test_nothing_is_left_on_a_slow_refresh_cadence():
    # 0014 drops the item-timeline view: builds are clustered per request now,
    # so no aggregate is worth a 45-second refresh.
    assert list(SLOW_MATERIALIZED_VIEWS) == []
    assert "agg_matchup_item_timeline" not in MATERIALIZED_VIEWS


def test_including_the_slow_views_is_a_no_op_while_there_are_none():
    conn = RefreshConn(lock=True)
    refresh_counters(conn, include_slow=True)
    assert conn.refreshes() == [
        f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view}"
        for view in MATERIALIZED_VIEWS
    ]


# ------------------------------------------------ level duels (4.4) --
def test_lane_kill_reads_use_one_three_patch_window_across_every_rank():
    assert "FROM counter_patch_window w" in SQL_PAIR_LANE_KILLS
    for sql in (SQL_PAIR_LANE_KILLS, SQL_PAIR_LANE_KILL_GAMES):
        assert "band = 'MID'" in sql
        assert "member_patches" in sql
        assert "m.is_corpus" in sql
        assert "lm.band = w.band" not in sql
    # Each kill is stored on the killer's row, so both orientations are read.
    assert "((%(champion)s, %(opponent)s), (%(opponent)s, %(champion)s))" in SQL_PAIR_LANE_KILLS
    # Only games processed since lane kills were recorded form the population.
    assert "lm.lane_kill_levels IS NOT NULL" in SQL_PAIR_LANE_KILL_GAMES


def test_pair_lane_kills_returns_games_and_typed_rows():
    conn = StoreConn(
        one=(240, ["16.17", "16.18", "16.19"]),
        all_rows=[(True, 3, 3, True), (False, 6, 5, False)],
    )

    patches, games, rows = PgCounterStore(conn).pair_lane_kills("16.19", "TOP", 122, 14)

    assert patches == ("16.17", "16.18", "16.19")
    assert games == 240
    assert [(r.by_champion, r.killer_level, r.victim_level, r.solo) for r in rows] == [
        (True, 3, 3, True),
        (False, 6, 5, False),
    ]
    assert conn.last_params == {"patch": "16.19", "role": "TOP", "champion": 122, "opponent": 14}
    assert conn.commits == 1
