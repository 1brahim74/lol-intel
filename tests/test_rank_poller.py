from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lol_intel.riot.client import RiotKeyError, RiotUnavailable
from lol_intel.viewer.history import InMemoryViewerMatchStore
from lol_intel.viewer.rank import InMemoryRankStore, hash_token, lp_changes
from lol_intel.viewer.rank_poller import poll_tracked_ranks
from tests.test_viewer_history import summary
from lol_intel.viewer.history import rows_from_summary

NOW = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)


def entry(queue, lp, wins, losses, tier="BRONZE", rank="III"):
    return {"queueType": queue, "tier": tier, "rank": rank, "leaguePoints": lp, "wins": wins, "losses": losses}


class FakeRiot:
    """Answers league-v4 per puuid and records the calls."""

    def __init__(self, entries_by_puuid):
        self.entries = entries_by_puuid
        self.calls = []

    def get(self, *, region, method, url):
        assert method == "league-v4.getLeagueEntriesByPUUID"
        puuid = url.rsplit("/", 1)[-1]
        self.calls.append((region, puuid))
        value = self.entries[puuid]
        if isinstance(value, BaseException):
            raise value
        return value


def stores(*puuids):
    ranks = InMemoryRankStore()
    matches = InMemoryViewerMatchStore()
    for puuid in puuids:
        ranks.start_tracking(puuid, hash_token("t-" + puuid))
        matches.save_many(rows_from_summary(summary("SG2_" + puuid, puuids=[puuid] + [f"o{i}" for i in range(9)]), puuid))
    return ranks, matches


def test_a_snapshot_is_saved_when_a_tracked_players_rank_changed():
    ranks, matches = stores("a")
    riot = FakeRiot({"a": [entry("RANKED_SOLO_5x5", 47, 7, 6)]})

    first = poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, now=lambda: NOW)
    again = poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, now=lambda: NOW)

    assert first["saved"] == 1 and again["saved"] == 0  # unchanged rank adds nothing
    assert [s.lp for s in ranks.snapshots("a")] == [47]
    assert riot.calls[0][0] == "euw1"  # the platform of the player's own games


def test_only_tracked_players_are_polled():
    ranks, matches = stores("a")
    matches.save_many(rows_from_summary(summary("SG2_b", puuids=["b"] + [f"o{i}" for i in range(9)]), "b"))
    riot = FakeRiot({"a": [], "b": AssertionError("must not be polled")})

    result = poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, now=lambda: NOW)

    assert result["polled"] == 1
    assert [puuid for _, puuid in riot.calls] == ["a"]


def test_one_unavailable_player_does_not_stop_the_pass_but_a_bad_key_does():
    ranks, matches = stores("a", "b")
    riot = FakeRiot({"a": RiotUnavailable("down"), "b": [entry("RANKED_SOLO_5x5", 10, 1, 1)]})

    result = poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, now=lambda: NOW, log=lambda _: None)

    assert (result["failed"], result["polled"], result["saved"]) == (1, 1, 1)

    riot = FakeRiot({"a": RiotKeyError("bad key"), "b": []})
    with pytest.raises(RiotKeyError):
        poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, now=lambda: NOW)


def test_a_pass_respects_its_player_limit_and_time_budget():
    ranks, matches = stores("a", "b", "c")
    riot = FakeRiot({p: [] for p in "abc"})

    limited = poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, limit=2, now=lambda: NOW)
    ticks = iter([0, 50, 100, 200, 300, 400, 500])
    timed = poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, max_seconds=150, monotonic=lambda: next(ticks), now=lambda: NOW)

    assert limited["polled"] == 2
    assert timed["polled"] == 2 and timed["skipped"] == 1


def test_polling_between_games_gives_each_game_its_own_lp_change():
    """The gap seen in production: several games between page visits left no LP shown."""
    from types import SimpleNamespace

    ranks, matches = stores("a")
    riot = FakeRiot({"a": [entry("RANKED_SOLO_5x5", 57, 6, 1)]})
    base = datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)
    clock = {"t": base}

    def poll():
        poll_tracked_ranks(client=riot, rank_store=ranks, match_store=matches, now=lambda: clock["t"])

    poll()  # the snapshot taken when tracking started
    games, expected = [], {}
    wins, losses, lp = 6, 1, 57
    # Three ranked games in a row; the player never opens the page.
    for index, (win, delta) in enumerate([(False, -10), (False, -10), (True, 18)]):
        start = base + timedelta(minutes=60 * (index + 1))
        games.append(SimpleNamespace(match_id=f"g{index}", queue_id=420, win=win, game_start=start, game_duration_s=1500))
        wins, losses, lp = wins + win, losses + (not win), lp + delta
        riot.entries["a"] = [entry("RANKED_SOLO_5x5", lp, wins, losses)]
        clock["t"] = start + timedelta(minutes=30)  # a poll shortly after the game ends
        poll()
        expected[f"g{index}"] = delta

    assert lp_changes(games, ranks.snapshots("a")) == expected
