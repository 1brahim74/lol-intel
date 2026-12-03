"""Corpus A worker tests (S1-H).

The sprint acceptance is "exactly 4 lane_matchup rows per *ingested* match, plus
a skip rate you have actually looked at". The word doing the work is *ingested*:
the original form of this test -- four rows per match, no exceptions -- fails on
real data, because it assumes Riot's role inference is always right. So the
tests below split into two halves: what a good match must produce exactly, and
what a bad match must be rejected as, by name.

The three re-crawl traps (`tier_band`, `perk_ids`, `final_items`) get their own
assertions. A schema that has the columns and a worker that leaves them NULL
costs the same full re-crawl as not having them at all.
"""

from __future__ import annotations

from datetime import timezone

import pytest

from lol_intel.config import CorpusRegion
from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.crawler.worker import (
    BAD_REQUEST,
    DEAD,
    DONE,
    FAILED,
    MALFORMED,
    MAX_ATTEMPTS,
    MIN_DURATION_S,
    NO_REGION,
    NOT_FOUND,
    SKIPPED_QUEUE,
    SKIPPED_ROLES,
    SKIPPED_SHORT,
    InMemoryMatchStore,
    InMemoryQueueStore,
    MatchParseError,
    build_rows,
    duration_seconds,
    ingest_match,
    patch_of,
    run_once,
    select_laners,
)
from lol_intel.riot.client import RiotClient, RiotResponse
from lol_intel.riot.clock import FakeClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
)

EUW = CorpusRegion(platform="euw1", route="europe")
KR = CorpusRegion(platform="kr", route="asia")
REGIONS = {"euw1": EUW, "kr": KR}

QUEUED = QueuedMatch(match_id="EUW1_1", platform="euw1", band="HIGH")

# The five positions Riot infers, in participant order per team.
LINEUP = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


def participant(pid: int, team: int, position: str, **overrides):
    """One participant, shaped like the real summary payload."""
    base = {
        "participantId": pid,
        "teamId": team,
        "teamPosition": position,
        "puuid": f"puuid-{pid}",
        "championId": 100 + pid,
        "win": team == 100,
        "goldEarned": 10_000 + pid,
        "totalMinionsKilled": 200 + pid,
        "neutralMinionsKilled": 10,
        "kills": 5,
        "deaths": 3,
        "assists": 7,
        "totalDamageDealtToChampions": 20_000 + pid,
        "visionScore": 20,
        "summoner1Id": 4,
        "summoner2Id": 12,
        "gameEndedInEarlySurrender": False,
        "perks": {
            "styles": [
                {
                    "description": "primaryStyle",
                    "style": 8100,
                    "selections": [
                        {"perk": 8112},
                        {"perk": 8126},
                        {"perk": 8138},
                        {"perk": 8135},
                    ],
                },
                {
                    "description": "subStyle",
                    "style": 8300,
                    "selections": [{"perk": 8304}, {"perk": 8347}],
                },
            ]
        },
    }
    for slot in range(7):
        base[f"item{slot}"] = 3000 + slot
    base.update(overrides)
    return base


def summary(participants=None, **info_overrides):
    """A full match summary with sane defaults."""
    if participants is None:
        participants = [
            participant(i + 1, 100, LINEUP[i]) for i in range(5)
        ] + [participant(i + 6, 200, LINEUP[i]) for i in range(5)]
    info = {
        "gameVersion": "26.17.123.4567",
        "queueId": 420,
        "gameDuration": 1800,
        "gameEndTimestamp": 1_757_001_800_000,
        "gameStartTimestamp": 1_757_000_000_000,
        "participants": participants,
    }
    info.update(info_overrides)
    return {"metadata": {"matchId": "EUW1_1"}, "info": info}


class OneShotTransport:
    """Returns a scripted response per request, and counts them."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.urls: list[str] = []

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        self.urls.append(url)
        if len(self._responses) > 1:
            return self._responses.pop(0)
        return self._responses[0]

    @property
    def calls(self) -> int:
        return len(self.urls)


def make_client(transport):
    clock = FakeClock()
    limiter = DualWindowLimiter(
        clock=clock,
        store=InMemoryWindowStore(),
        short=RateLimitWindow(16, 1),
        long=RateLimitWindow(80, 120),
    )
    return RiotClient(
        api_key="RGAPI-test", limiter=limiter, transport=transport, clock=clock
    )


def ok(body):
    return OneShotTransport([RiotResponse(status=200, body=body)])


# ------------------------------------------------------------------- patch --
class TestPatch:
    def test_truncates_to_major_minor(self):
        assert patch_of("26.17.123.4567") == "26.17"

    def test_accepts_a_bare_major_minor(self):
        assert patch_of("26.17") == "26.17"

    def test_unparseable_version_fails_rather_than_guessing(self):
        """A wrong truncation silently poisons every aggregate downstream and
        would not be noticed until Phase 5."""
        with pytest.raises(MatchParseError) as exc:
            patch_of("26")
        assert exc.value.status == MALFORMED

    def test_unparseable_version_is_not_retryable(self):
        """A re-fetch returns the exact same gameVersion string. Landing on
        FAILED would have requeue_failed() (S2-A) retry it forever for no
        benefit -- MALFORMED is the permanent bucket instead."""
        with pytest.raises(MatchParseError) as exc:
            patch_of("bad")
        assert exc.value.status != FAILED

    def test_patch_comes_from_the_match_not_the_config(self):
        """The crawler is given no reference patch at all. Rows self-label,
        which is what makes the 9.1 rollover a pure serving decision."""
        match, rows = build_rows(summary(gameVersion="27.01.9.9"), QUEUED)

        assert match.patch == "27.01"
        assert {row.patch for row in rows} == {"27.01"}


# ---------------------------------------------------------------- duration --
class TestDuration:
    def test_seconds_when_game_end_timestamp_is_present(self):
        assert duration_seconds({"gameDuration": 1800, "gameEndTimestamp": 1}) == 1800

    def test_milliseconds_when_game_end_timestamp_is_absent(self):
        """Pre-11.20 semantics. Reading these as seconds would turn a 30-minute
        game into a 1,800,000s one; reading post-11.20 as ms would drop every
        game as a remake."""
        assert duration_seconds({"gameDuration": 1_800_000}) == 1800


# ------------------------------------------------------------------- roles --
class TestRoleValidation:
    def test_a_clean_lineup_yields_four_laners(self):
        laners = select_laners(summary()["info"]["participants"])

        assert set(laners) == {
            (100, "TOP"),
            (100, "MIDDLE"),
            (200, "TOP"),
            (200, "MIDDLE"),
        }

    def test_missing_role_is_skipped_not_guessed(self):
        """teamPosition comes back empty on a real fraction of games. Re-infering
        the role from position data is a research project, not this sprint."""
        participants = [participant(i + 1, 100, LINEUP[i]) for i in range(5)] + [
            participant(i + 6, 200, LINEUP[i]) for i in range(5)
        ]
        participants[0]["teamPosition"] = ""

        with pytest.raises(MatchParseError) as exc:
            select_laners(participants)
        assert exc.value.status == SKIPPED_ROLES

    def test_two_players_in_one_role_is_skipped(self):
        participants = [participant(i + 1, 100, LINEUP[i]) for i in range(5)] + [
            participant(i + 6, 200, LINEUP[i]) for i in range(5)
        ]
        participants[1]["teamPosition"] = "TOP"  # a role swap Riot mis-called

        with pytest.raises(MatchParseError) as exc:
            select_laners(participants)
        assert exc.value.status == SKIPPED_ROLES

    def test_a_skipped_match_writes_nothing(self):
        participants = [participant(i + 1, 100, LINEUP[i]) for i in range(5)] + [
            participant(i + 6, 200, LINEUP[i]) for i in range(5)
        ]
        participants[0]["teamPosition"] = "JUNGLE"
        store = InMemoryMatchStore()
        client = make_client(ok(summary(participants)))

        status = ingest_match(client, EUW, QUEUED, store)

        assert status == SKIPPED_ROLES
        assert store.matches == {}
        assert store.matchups == {}


# -------------------------------------------------------------- short games --
class TestShortGames:
    def test_remake_is_skipped(self):
        """A four-minute game has 0 CS at 10:00 and would poison every p50."""
        with pytest.raises(MatchParseError) as exc:
            build_rows(summary(gameDuration=MIN_DURATION_S - 1), QUEUED)
        assert exc.value.status == SKIPPED_SHORT

    def test_early_surrender_is_skipped_even_when_long_enough(self):
        participants = [participant(i + 1, 100, LINEUP[i]) for i in range(5)] + [
            participant(i + 6, 200, LINEUP[i]) for i in range(5)
        ]
        participants[3]["gameEndedInEarlySurrender"] = True

        with pytest.raises(MatchParseError) as exc:
            build_rows(summary(participants), QUEUED)
        assert exc.value.status == SKIPPED_SHORT

    def test_a_game_exactly_at_the_floor_is_kept(self):
        match, rows = build_rows(summary(gameDuration=MIN_DURATION_S), QUEUED)

        assert match.game_duration_s == MIN_DURATION_S
        assert len(rows) == 4


# ---------------------------------------------------------------- the rows --
class TestRows:
    def test_exactly_four_matchup_rows(self):
        """The S1-H acceptance query, asserted before it can ever run."""
        _, rows = build_rows(summary(), QUEUED)

        assert len(rows) == 4
        assert {(r.role) for r in rows} == {"TOP", "MIDDLE"}
        assert len({r.participant_id for r in rows}) == 4

    def test_both_teams_are_extracted(self):
        _, rows = build_rows(summary(), QUEUED)

        # Participants 1 and 3 are blue TOP/MID; 6 and 8 are red TOP/MID.
        assert {r.participant_id for r in rows} == {1, 3, 6, 8}

    def test_opponent_is_the_same_role_on_the_other_team(self):
        _, rows = build_rows(summary(), QUEUED)
        by_pid = {r.participant_id: r for r in rows}

        # championId is 100 + participantId in the fixture.
        assert by_pid[1].role == by_pid[6].role == "TOP"
        assert by_pid[1].champion_id == 101
        assert by_pid[1].opponent_id == 106
        assert by_pid[6].opponent_id == 101
        assert by_pid[3].opponent_id == 108  # MIDDLE mirrors MIDDLE

    def test_cs_counts_jungle_camps_as_well_as_minions(self):
        """A mid laner who cleared a scuttle farmed that gold."""
        _, rows = build_rows(summary(), QUEUED)
        row = next(r for r in rows if r.participant_id == 1)

        assert row.cs == 201 + 10

    def test_band_and_platform_come_from_the_queue_row(self):
        """Band is the rank slice the crawl is filling. It is not in the match
        payload and must not be inferred from one."""
        match, rows = build_rows(summary(), QUEUED)

        assert match.band == "HIGH"
        assert match.platform == "euw1"
        assert {r.band for r in rows} == {"HIGH"}
        assert {r.platform for r in rows} == {"euw1"}

    def test_game_start_is_utc(self):
        match, _ = build_rows(summary(), QUEUED)

        assert match.game_start.tzinfo is timezone.utc
        assert match.game_start.year == 2025

    def test_corpus_a_leaves_laning_end_null(self):
        """Corpus B fills it at Phase 2. NULL here is expected, not a gap."""
        match, rows = build_rows(summary(), QUEUED)

        assert match.has_timeline is False
        assert all(r.laning_end_s is None for r in rows)


# ------------------------------------------------------------ re-crawl traps --
class TestReCrawlTraps:
    """Columns whose absence -- or emptiness -- costs a full re-crawl."""

    def test_is_corpus_is_true_and_the_crawler_is_what_sets_it(self):
        match, _ = build_rows(summary(), QUEUED)

        assert match.is_corpus is True

    def test_perks_are_populated(self):
        _, rows = build_rows(summary(), QUEUED)
        row = rows[0]

        assert row.primary_style == 8100
        assert row.sub_style == 8300
        assert row.keystone_id == 8112
        assert row.perk_ids == (8112, 8126, 8138, 8135, 8304, 8347)

    def test_styles_are_read_by_description_not_by_position(self):
        """Riot has never promised styles[0] is primary. A swapped pair would
        mislabel every rune row in the corpus."""
        participants = [participant(i + 1, 100, LINEUP[i]) for i in range(5)] + [
            participant(i + 6, 200, LINEUP[i]) for i in range(5)
        ]
        for p in participants:
            p["perks"]["styles"].reverse()

        _, rows = build_rows(summary(participants), QUEUED)

        assert rows[0].primary_style == 8100
        assert rows[0].keystone_id == 8112

    def test_final_items_include_the_trinket(self):
        _, rows = build_rows(summary(), QUEUED)

        assert rows[0].final_items == (3000, 3001, 3002, 3003, 3004, 3005, 3006)

    def test_summoner_spells_are_kept(self):
        _, rows = build_rows(summary(), QUEUED)

        assert rows[0].summoner1_id == 4
        assert rows[0].summoner2_id == 12

    def test_no_trap_column_is_left_empty_on_a_good_match(self):
        """The exit-gate query counts NULL perks and NULL items and expects ~0."""
        _, rows = build_rows(summary(), QUEUED)

        for row in rows:
            assert row.perk_ids
            assert row.final_items
            assert row.keystone_id is not None


# ------------------------------------------------------------------ ingest --
class TestIngest:
    def test_one_api_call_per_match(self):
        """Corpus A is one request. Reaching for the timeline here is Phase 2
        work and would halve the crawl rate."""
        transport = ok(summary())
        client = make_client(transport)

        ingest_match(client, EUW, QUEUED, InMemoryMatchStore())

        assert transport.calls == 1

    def test_fetches_on_the_regional_route(self):
        transport = ok(summary())
        client = make_client(transport)

        ingest_match(client, EUW, QUEUED, InMemoryMatchStore())

        assert transport.urls[0] == (
            "https://europe.api.riotgames.com/lol/match/v5/matches/EUW1_1"
        )

    def test_kr_matches_are_fetched_from_asia(self):
        transport = ok(summary())
        client = make_client(transport)

        ingest_match(
            client, KR, QueuedMatch("KR_9", "kr", "LOW"), InMemoryMatchStore()
        )

        assert transport.urls[0].startswith("https://asia.api.riotgames.com")

    def test_a_good_match_is_saved_and_marked_done(self):
        store = InMemoryMatchStore()
        client = make_client(ok(summary()))

        status = ingest_match(client, EUW, QUEUED, store)

        assert status == DONE
        assert len(store.rows_for("EUW1_1")) == 4

    def test_404_is_not_found_and_never_retried(self):
        """Past Riot's retention window. It will never exist, so this must be
        distinct from FAILED -- otherwise requeue_failed() (S2-A) spends its
        whole sweep retrying a permanent absence."""
        transport = OneShotTransport([RiotResponse(status=404)])
        client = make_client(transport)

        status = ingest_match(client, EUW, QUEUED, InMemoryMatchStore())

        assert status == NOT_FOUND
        assert transport.calls == 1

    def test_persistent_5xx_ends_as_failed_rather_than_stalling(self):
        """FAILED, specifically -- this is the status requeue_failed() (S2-A)
        looks for. Riot itself may have recovered by the next sweep."""
        transport = OneShotTransport([RiotResponse(status=503)])
        client = make_client(transport)

        assert ingest_match(client, EUW, QUEUED, InMemoryMatchStore()) == FAILED

    def test_a_400_is_bad_request_not_failed(self):
        """4xx that is our fault (bad url, bad auth shape...). The client's own
        docstring says retrying cannot fix it -- landing this on FAILED would
        have requeue_failed() retry a bug three more times instead of zero."""
        transport = OneShotTransport([RiotResponse(status=400)])
        client = make_client(transport)

        status = ingest_match(client, EUW, QUEUED, InMemoryMatchStore())

        assert status == BAD_REQUEST
        assert status != FAILED

    def test_re_ingesting_the_same_match_duplicates_nothing(self):
        """The sprint exit gate: a restart resumes with zero duplicate rows.

        A crash between claiming a queue row and marking it leaves the row
        PENDING, so this is the ordinary restart path, not an edge case.
        """
        store = InMemoryMatchStore()
        client = make_client(
            OneShotTransport([RiotResponse(status=200, body=summary())])
        )

        assert ingest_match(client, EUW, QUEUED, store) == DONE
        assert ingest_match(client, EUW, QUEUED, store) == DONE

        assert store.saves == 2
        assert len(store.matches) == 1
        assert len(store.rows_for("EUW1_1")) == 4


# --------------------------------------------------------------- the queue --
class TestRunOnce:
    def test_every_claimed_row_is_marked_exactly_once(self):
        """A row claimed and never marked stops the queue draining while
        looking perfectly healthy."""
        queue = InMemoryQueueStore(
            [
                QueuedMatch("EUW1_1", "euw1", "HIGH"),
                QueuedMatch("EUW1_2", "euw1", "LOW"),
            ]
        )
        client = make_client(ok(summary()))

        report = run_once(client, REGIONS, queue, InMemoryMatchStore(), limit=10)

        assert report.total == 2
        assert "PENDING" not in queue.counts()

    def test_pending_rows_are_not_reclaimed_after_a_pass(self):
        """This is the restart-safety property: a second pass re-ingests
        nothing, so no match is double counted."""
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        store = InMemoryMatchStore()
        client = make_client(ok(summary()))

        first = run_once(client, REGIONS, queue, store, limit=10)
        second = run_once(client, REGIONS, queue, store, limit=10)

        assert first.counts == {DONE: 1}
        assert second.total == 0
        assert len(store.matches) == 1

    def test_limit_caps_the_batch(self):
        queue = InMemoryQueueStore(
            QueuedMatch(f"EUW1_{i}", "euw1", "MID") for i in range(5)
        )
        client = make_client(ok(summary()))

        report = run_once(client, REGIONS, queue, InMemoryMatchStore(), limit=2)

        assert report.total == 2
        assert queue.counts()["PENDING"] == 3

    def test_a_row_from_an_uncrawled_platform_does_not_stay_pending(self):
        """Permanent until a config change -- NO_REGION, not FAILED, or
        requeue_failed() (S2-A) would spend its whole sweep on rows that can
        never succeed without a redeploy."""
        queue = InMemoryQueueStore([QueuedMatch("NA1_1", "na1", "LOW")])
        transport = ok(summary())
        client = make_client(transport)

        report = run_once(client, REGIONS, queue, InMemoryMatchStore(), limit=10)

        assert report.counts == {NO_REGION: 1}
        assert transport.calls == 0

    def test_report_exposes_the_skip_rate(self):
        """Above ~10% means the validation is too strict or the extraction is
        wrong -- which you only find out if the number is in front of you."""
        bad = [participant(i + 1, 100, LINEUP[i]) for i in range(5)] + [
            participant(i + 6, 200, LINEUP[i]) for i in range(5)
        ]
        bad[0]["teamPosition"] = "JUNGLE"
        transport = OneShotTransport(
            [
                RiotResponse(status=200, body=summary()),
                RiotResponse(status=200, body=summary(bad)),
            ]
        )
        queue = InMemoryQueueStore(
            [
                QueuedMatch("EUW1_1", "euw1", "HIGH"),
                QueuedMatch("EUW1_2", "euw1", "HIGH"),
            ]
        )

        report = run_once(
            make_client(transport), REGIONS, queue, InMemoryMatchStore(), limit=10
        )

        assert report.counts == {DONE: 1, SKIPPED_ROLES: 1}
        assert report.skip_rate() == 0.5


class TestQueueValidation:
    """Defence in depth on the value that defines what the corpus is.

    Discovery filters `?queue=420` server-side, so this never fires in normal
    operation. It exists because the guarantee otherwise rests entirely on
    discovery being the only writer -- and a mistyped QUEUE_ID, or Phase 3's
    on-demand viewer lookups writing into these same tables, would let normals
    or ARAM into the baselines while looking like ordinary data.
    """

    def test_a_foreign_queue_is_skipped(self):
        with pytest.raises(MatchParseError) as exc:
            build_rows(summary(queueId=450), QUEUED, expected_queue_id=420)
        assert exc.value.status == SKIPPED_QUEUE

    def test_the_corpus_queue_passes(self):
        match, rows = build_rows(summary(queueId=420), QUEUED, expected_queue_id=420)

        assert match.queue_id == 420
        assert len(rows) == 4

    def test_unchecked_by_default_so_the_parser_stays_usable_alone(self):
        """build_rows is also the Phase 2 entry point; it must not assume a
        corpus queue unless the caller says so."""
        match, _ = build_rows(summary(queueId=440), QUEUED)

        assert match.queue_id == 440

    def test_a_skipped_queue_writes_nothing(self):
        store = InMemoryMatchStore()
        client = make_client(ok(summary(queueId=430)))

        status = ingest_match(client, EUW, QUEUED, store, expected_queue_id=420)

        assert status == SKIPPED_QUEUE
        assert store.matches == {}

    def test_run_once_marks_the_row_rather_than_leaving_it_pending(self):
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        client = make_client(ok(summary(queueId=450)))

        report = run_once(
            client, REGIONS, queue, InMemoryMatchStore(),
            limit=10, expected_queue_id=420,
        )

        assert report.counts == {SKIPPED_QUEUE: 1}
        assert "PENDING" not in queue.counts()

    def test_skip_rate_counts_queue_skips(self):
        report = run_once(
            make_client(ok(summary(queueId=450))),
            REGIONS,
            InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")]),
            InMemoryMatchStore(),
            limit=10,
            expected_queue_id=420,
        )

        assert report.skip_rate() == 1.0


# ----------------------------------------------------------- requeue_failed --
class FlakyTransport:
    """Fails with `fail_status` for the first `failures` calls, then serves
    `body` forever. Used to simulate a transient outage that exhausts the
    client's own 5xx retry budget on one attempt, then clears by the next."""

    def __init__(self, failures: int, fail_status: int, body):
        self._remaining = failures
        self._fail_status = fail_status
        self._body = body
        self.calls = 0

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        self.calls += 1
        if self._remaining > 0:
            self._remaining -= 1
            return RiotResponse(status=self._fail_status)
        return RiotResponse(status=200, body=self._body)


class TestRequeueFailed:
    """S2-A: FAILED is retried up to MAX_ATTEMPTS, then given up on as DEAD.
    Every other status -- DONE, the SKIPPED_* validation skips, and the four
    permanent failure statuses -- is untouched by this sweep; ingest_match()
    and run_once() already decided permanence at the moment they assigned it,
    and the sweep does not get to second-guess that.
    """

    def test_a_failed_row_under_the_cap_goes_back_to_pending(self):
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        queue.mark("EUW1_1", FAILED)  # attempts -> 1

        result = queue.requeue_failed(MAX_ATTEMPTS)

        assert queue.status["EUW1_1"] == "PENDING"
        assert result == {"requeued": 1, "dead": 0}

    def test_a_failed_row_at_the_cap_goes_dead_instead(self):
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        for _ in range(MAX_ATTEMPTS):
            queue.mark("EUW1_1", FAILED)  # attempts -> MAX_ATTEMPTS

        result = queue.requeue_failed(MAX_ATTEMPTS)

        assert queue.status["EUW1_1"] == DEAD
        assert result == {"requeued": 0, "dead": 1}

    def test_repeated_sweeps_eventually_reach_dead(self):
        """The real sequence across separate cycles: fail, sweep, fail again,
        sweep again -- not a single mark() call racking up attempts at once."""
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        for attempt in range(1, MAX_ATTEMPTS + 1):
            queue.mark("EUW1_1", FAILED)
            queue.requeue_failed(MAX_ATTEMPTS)
            if attempt < MAX_ATTEMPTS:
                assert queue.status["EUW1_1"] == "PENDING", f"attempt {attempt}"

        assert queue.status["EUW1_1"] == DEAD

    @pytest.mark.parametrize(
        "status",
        [DONE, SKIPPED_ROLES, SKIPPED_SHORT, SKIPPED_QUEUE,
         NOT_FOUND, BAD_REQUEST, MALFORMED, NO_REGION],
    )
    def test_the_sweep_never_touches_a_non_failed_status(self, status):
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        queue.mark("EUW1_1", status)

        result = queue.requeue_failed(MAX_ATTEMPTS)

        assert queue.status["EUW1_1"] == status
        assert result == {"requeued": 0, "dead": 0}

    def test_a_transient_failure_requeues_and_then_succeeds(self):
        """The point of the whole mechanism, run to its actual conclusion: a
        5xx outage exhausts the client's retries on the first attempt, the
        sweep gives the row back, and the next drain pass completes it --
        with Riot itself having recovered in between, which is exactly the
        case FAILED exists to distinguish from NOT_FOUND/BAD_REQUEST."""
        queue = InMemoryQueueStore([QueuedMatch("EUW1_1", "euw1", "HIGH")])
        store = InMemoryMatchStore()
        # 6 calls (1 + DEFAULT_MAX_RETRIES=5) exhausts the client's own retry
        # budget and raises RiotUnavailable on the first ingest attempt; every
        # call after that succeeds.
        transport = FlakyTransport(failures=6, fail_status=503, body=summary())
        client = make_client(transport)

        first = run_once(client, REGIONS, queue, store, limit=10)
        assert first.counts == {FAILED: 1}
        assert store.matches == {}

        sweep = queue.requeue_failed(MAX_ATTEMPTS)
        assert sweep == {"requeued": 1, "dead": 0}
        assert queue.counts()["PENDING"] == 1

        second = run_once(client, REGIONS, queue, store, limit=10)

        assert second.counts == {DONE: 1}
        assert len(store.rows_for("EUW1_1")) == 4


class TestHostilePayloads:
    """A field Riot sends as null, or in an unexpected shape, ends that match
    only. It used to raise out of ingest_match, end the crawler process, and
    leave the row PENDING so the restarted crawler died on it again."""

    def test_a_null_team_id_marks_that_match_malformed(self):
        body = summary()
        body["info"]["participants"][0]["teamId"] = None

        status = ingest_match(make_client(ok(body)), EUW, QUEUED, InMemoryMatchStore())

        assert status == MALFORMED

    def test_participants_in_the_wrong_shape_are_malformed_not_a_crash(self):
        body = summary()
        body["info"]["participants"] = "not a list"

        status = ingest_match(make_client(ok(body)), EUW, QUEUED, InMemoryMatchStore())

        assert status == MALFORMED

    def test_a_bad_match_does_not_stop_the_rest_of_the_batch(self):
        from lol_intel.crawler.worker import run_once

        class Queue:
            def __init__(self):
                self.marked = []

            def claim_pending(self, limit):
                return [QueuedMatch("EUW1_1", "euw1", "LOW"), QueuedMatch("EUW1_2", "euw1", "LOW")]

            def mark(self, match_id, status):
                self.marked.append((match_id, status))

        bad = summary()
        bad["info"]["participants"][0]["teamId"] = None
        transport = OneShotTransport(
            [RiotResponse(status=200, body=bad), RiotResponse(status=200, body=summary())]
        )

        queue = Queue()
        run_once(make_client(transport), {"euw1": EUW}, queue, InMemoryMatchStore())

        assert [status for _, status in queue.marked] == [MALFORMED, DONE]


class TestBotLaneCollection:
    """The ADC/support duo of each team is stored beside the top and mid rows,
    from the same summary, and never costs a match its top and mid rows."""

    def test_each_team_gets_its_duo_and_the_enemy_duo(self):
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(summary())), EUW, QUEUED, store) == DONE

        blue = store.bot_lane[("EUW1_1", 100)]
        red = store.bot_lane[("EUW1_1", 200)]
        assert (blue.adc_id, blue.support_id) == (104, 105)
        assert (blue.enemy_adc_id, blue.enemy_support_id) == (109, 110)
        assert (red.adc_id, red.support_id) == (109, 110)
        assert (red.enemy_adc_id, red.enemy_support_id) == (104, 105)
        assert blue.win is True and red.win is False
        assert (blue.patch, blue.band, blue.platform) == ("26.17", "HIGH", "euw1")

    def test_no_player_identifier_is_stored_with_a_duo(self):
        from lol_intel.crawler.worker import BotLaneRow

        assert not any("puuid" in name for name in BotLaneRow.__slots__)

    def test_a_missing_support_gives_no_bot_rows_but_keeps_top_and_mid(self):
        body = summary()
        body["info"]["participants"][4]["teamPosition"] = ""
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(body)), EUW, QUEUED, store) == DONE

        assert store.bot_lane == {}
        assert len(store.rows_for("EUW1_1")) == 4

    def test_two_adcs_on_one_team_give_no_bot_rows(self):
        body = summary()
        body["info"]["participants"][4]["teamPosition"] = "BOTTOM"
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(body)), EUW, QUEUED, store) == DONE
        assert store.bot_lane == {}

    def test_a_null_champion_id_on_the_bot_lane_does_not_lose_the_match(self):
        body = summary()
        body["info"]["participants"][3]["championId"] = None
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(body)), EUW, QUEUED, store) == DONE
        assert store.bot_lane == {}
        assert len(store.rows_for("EUW1_1")) == 4

    def test_saving_the_same_match_twice_keeps_one_duo_per_team(self):
        store = InMemoryMatchStore()
        ingest_match(make_client(ok(summary())), EUW, QUEUED, store)
        ingest_match(make_client(ok(summary())), EUW, QUEUED, store)

        assert len(store.bot_lane) == 2


class TestJungleCollection:
    """Each team's jungler is stored beside the lane rows, from the same summary."""

    def test_each_team_gets_its_jungler_and_the_enemy_jungler(self):
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(summary())), EUW, QUEUED, store) == DONE

        blue = store.jungle[("EUW1_1", 100)]
        red = store.jungle[("EUW1_1", 200)]
        assert (blue.champion_id, blue.enemy_champion_id) == (102, 107)
        assert (red.champion_id, red.enemy_champion_id) == (107, 102)
        assert blue.win is True and red.win is False
        assert blue.jungle_cs == 202 + 10
        assert blue.game_duration_s == 1800
        assert (blue.patch, blue.band, blue.platform) == ("26.17", "HIGH", "euw1")

    def test_the_jungler_keeps_its_participant_id_and_rune_page_for_builds(self):
        store = InMemoryMatchStore()

        ingest_match(make_client(ok(summary())), EUW, QUEUED, store)

        blue = store.jungle[("EUW1_1", 100)]
        assert blue.participant_id == 2  # championId is 100 + participantId
        assert blue.keystone_id is not None and blue.perk_ids

    def test_no_player_identifier_is_stored(self):
        from lol_intel.crawler.worker import JungleRow

        assert not any("puuid" in name for name in JungleRow.__slots__)

    def test_a_missing_jungler_gives_no_rows_but_keeps_the_match(self):
        body = summary()
        body["info"]["participants"][1]["teamPosition"] = ""
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(body)), EUW, QUEUED, store) == DONE

        assert store.jungle == {}
        assert len(store.rows_for("EUW1_1")) == 4

    def test_two_junglers_on_one_team_give_no_rows(self):
        body = summary()
        body["info"]["participants"][0]["teamPosition"] = "JUNGLE"
        store = InMemoryMatchStore()

        ingest_match(make_client(ok(body)), EUW, QUEUED, store)

        assert store.jungle == {}

    def test_a_bad_value_in_the_jungler_does_not_lose_the_match(self):
        body = summary()
        body["info"]["participants"][1]["totalMinionsKilled"] = "oops"
        store = InMemoryMatchStore()

        assert ingest_match(make_client(ok(body)), EUW, QUEUED, store) == DONE
        assert store.jungle == {}

    def test_the_same_match_twice_keeps_one_row_per_team(self):
        store = InMemoryMatchStore()
        ingest_match(make_client(ok(summary())), EUW, QUEUED, store)
        ingest_match(make_client(ok(summary())), EUW, QUEUED, store)

        assert len(store.jungle) == 2
