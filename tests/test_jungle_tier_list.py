"""The jungle tier list read (counters/store.py `_jungle_band_rows`)."""

from __future__ import annotations

from lol_intel.counters.store import SQL_JUNGLE_BAND_ROWS, PgCounterStore


class Cursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.conn.calls.append((sql, params))

    def fetchall(self):
        return self.conn.rows


class Conn:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def cursor(self):
        return Cursor(self)

    def commit(self):
        pass


def test_all_servers_and_bands_are_summed_then_the_floor_applies_to_the_total():
    conn = Conn([(64, 1000, 520), (11, 399, 180), (120, 400, 190)])

    rows = PgCounterStore(conn).champion_band_rows("16.23", "JUNGLE", "ALL", "ALL")

    sql, params = conn.calls[0]
    assert sql == SQL_JUNGLE_BAND_ROWS
    assert params == ("16.23", ["euw1", "kr", "sg2"], ["LOW", "MID", "HIGH"], 3)
    # 399 games is under the 400-game jungle floor; 400 is not.
    assert [row.champion_id for row in rows] == [64, 120]
    assert rows[0].win_rate == 0.52 and rows[0].source == "ALL" and rows[0].poolable is None


def test_one_server_and_one_band_use_the_same_jungle_floor():
    # High's lane floor is 25 games; jungle asks for 400 in every band, so a
    # 30-game off-meta pick can no longer top the list.
    conn = Conn([(64, 400, 220), (11, 30, 20)])

    rows = PgCounterStore(conn).champion_band_rows("16.23", "JUNGLE", "HIGH", "KR")

    assert conn.calls[0][1] == ("16.23", ["kr"], ["HIGH"], 1)
    assert [row.champion_id for row in rows] == [64]
    assert rows[0].source == "KR"
