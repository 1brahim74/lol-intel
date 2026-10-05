from __future__ import annotations

from types import SimpleNamespace

from lol_intel.viewer.rank import parse_rank, platform_of


def entry(queue, tier="GOLD", rank="IV", **extra):
    return {"queueType": queue, "tier": tier, "rank": rank, "leaguePoints": 10, "wins": 3, "losses": 2, **extra}


def test_only_solo_and_flex_entries_are_kept():
    ranks = parse_rank([entry("RANKED_SOLO_5x5"), entry("RANKED_TFT"), entry("CHERRY")])

    assert ranks["solo"]["tier"] == "GOLD"
    assert ranks["flex"] is None


def test_master_and_above_keep_a_missing_division_as_none():
    ranks = parse_rank([entry("RANKED_SOLO_5x5", tier="MASTER", rank=None)])

    assert ranks["solo"]["division"] is None


def test_malformed_responses_are_unranked_not_errors():
    for bad in (None, {}, "x", [None, 3, {"queueType": "RANKED_SOLO_5x5"}]):
        assert parse_rank(bad) == {"solo": None, "flex": None}


def test_counts_are_clamped_to_non_negative_integers():
    ranks = parse_rank([entry("RANKED_FLEX_SR", leaguePoints="12", wins=None, losses=-4)])

    assert (ranks["flex"]["lp"], ranks["flex"]["wins"], ranks["flex"]["losses"]) == (12, 0, 0)


def test_platform_is_the_one_most_games_were_played_on():
    rows = [SimpleNamespace(platform=p) for p in ("sg2", "sg2", "euw1", "../evil")]

    assert platform_of(rows) == "sg2"
    assert platform_of([]) is None
