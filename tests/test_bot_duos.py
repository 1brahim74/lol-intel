"""Best supports for each ADC (counters/bot_duos.py and its endpoint)."""

from __future__ import annotations

from lol_intel.counters.bot_duos import MIN_DUO_GAMES, DuoRow, build_bot_duos
from tests.test_counters_api import FakeCounterStore, make_client

JINX, KAISA = 222, 145
LULU, NAMI, THRESH, YUUMI = 117, 267, 412, 350


def test_supports_are_ranked_by_what_the_sample_can_carry_not_the_raw_rate():
    rows = [
        DuoRow(JINX, LULU, 9_000, 5_040),   # 56.0% over 9,000 games
        DuoRow(JINX, NAMI, 510, 291),       # 57.1% over 510: wide interval
        DuoRow(JINX, THRESH, 4_000, 2_000),
        DuoRow(JINX, YUUMI, MIN_DUO_GAMES - 1, 400),  # under the floor
    ]

    [jinx] = build_bot_duos(rows)

    assert [s["support_id"] for s in jinx["supports"]] == [LULU, NAMI, THRESH]
    assert jinx["games"] == 9_000 + 510 + 4_000 + MIN_DUO_GAMES - 1
    lulu = jinx["supports"][0]
    assert lulu["win_rate"] == 0.56 and lulu["delta"] == round(0.56 - jinx["win_rate"], 3)


def test_an_adc_without_any_qualifying_support_is_left_out_and_order_is_by_games():
    rows = [
        DuoRow(JINX, LULU, 600, 300),
        DuoRow(KAISA, NAMI, 2_000, 1_000),
        DuoRow(99, LULU, 499, 250),
    ]

    assert [adc["adc_id"] for adc in build_bot_duos(rows)] == [KAISA, JINX]


def test_the_endpoint_serves_the_newest_patches_and_is_cached():
    store = FakeCounterStore()
    store.duo_rows = [DuoRow(JINX, LULU, 600, 330)]
    with make_client(store) as http:
        first = http.get("/api/v1/counters/bot-duos")
        store.duo_rows = []
        second = http.get("/api/v1/counters/bot-duos")

    assert first.status_code == 200
    body = first.json()
    assert body["patches"] == ["16.23", "16.22", "16.21"]
    assert body["minimum_games"] == MIN_DUO_GAMES
    assert body["adcs"][0]["supports"][0]["support_id"] == LULU
    assert second.json() == body
