"""The frozen seam between the Phase 5 SQL layer and the Phase 5 policy layer.

Phase 5 (the Counter Finder) is two jobs wearing one feature name, and this
module is the boundary between them:

  counters/store.py  -- reads Postgres. Knows SQL, knows nothing about policy.
  counters/serve.py  -- decides policy: how rows are ranked, when a trap badge
                        is warranted, how the agreement pass rate is rounded.
                        Touches no database.

Splitting them is not tidiness. The two halves fail in different ways and are
caught by different tests. The store can only be wrong in ways a database
reveals -- a missing `is_corpus` filter (R13), a materialised view with no
unique index and therefore no legal REFRESH ... CONCURRENTLY, a serving query
that sorts patch strings lexically and so prefers 16.9 to 16.18. The policy half
can only be wrong in ways a table of hand-written numbers reveals, and those are
the failures a viewer actually sees: a `LOW` bucket dropped for a `MID` viewer,
which silently zeroes the Executability Gap for every champion (P5-2b, R11); a
pair-level trap claim made on n=40; a pooled MAJOR baseline served for a
champion that failed the EUW/KR agreement test.

Neither half can be tested without something standing in for the other, so the
boundary is written down once, here, before either side exists. Both sides
import these types. Neither side redefines them.

One rule the two halves share, and the reason `poolable` is carried on every
row rather than recomputed: the SQL views and this module must never disagree
about which basis a champion is served from. The views apply the verdict by
selecting rows, and `serve.py` reports the verdict as `region_sensitive`. Both
read the same column, so they cannot drift.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Sequence

# Band order is load bearing: it matches the `tier_band` enum's declaration
# order (migration 0001), so LOW < MID < HIGH. Section 5.1.1's monotonicity
# check is an ordering over these three, not a membership test.
BANDS: tuple[str, ...] = ("LOW", "MID", "HIGH")

# The tier list's own band set (contract 4.2): `BANDS` plus "ALL", meaning
# every band pooled together into one whole-ladder rate. Kept separate from
# `BANDS` on purpose -- every other endpoint's `band` means one specific skill
# population and must never silently accept a fourth value that means
# something else entirely.
TIER_LIST_BANDS: tuple[str, ...] = (*BANDS, "ALL")

# Riot's `teamPosition` strings. The counters endpoint is TOP/MIDDLE only --
# `lane_matchup` carries no other role by construction, so a JUNGLE request has
# nothing to answer with and must be rejected as invalid rather than served
# empty.
ROLES: tuple[str, ...] = ("TOP", "MIDDLE")

# The tier list also ranks junglers, from `jungle_game` (migration 0032). Only
# the tier list: jungler-vs-jungler matchups were measured as mostly noise, so
# counters, builds and guides stay lane-only and keep validating with ROLES.
JUNGLE = "JUNGLE"
TIER_LIST_ROLES: tuple[str, ...] = (*ROLES, JUNGLE)
# Jungle has far more games per champion than a lane matchup band, so its
# tier list can ask for more: at the lane floors (25 games in High) a 30-game
# off-meta pick topped the list. 200 still keeps every regular jungler.
JUNGLE_MIN_SAMPLE = 200

# The tier list's server filter (contract 4.2). "ALL" is today's existing
# behaviour: EUW+KR pooled when they agree, EUW alone otherwise (section 5.3).
# The three named servers instead read one platform's raw single-patch rows
# with no pooling and no agreement test -- there is nothing to agree or
# disagree about when only one region is being read.
#
# Which bands a named region contains is a deployment crawl-policy decision.
# Production includes Singapore in `COUNTER_CORE_PLATFORMS`, so SEA fills LOW,
# MID and HIGH; the endpoint itself simply reports whichever raw rows exist.
REGIONS: tuple[str, ...] = ("ALL", "EUW", "KR", "SEA")
REGION_PLATFORMS: dict[str, str] = {"EUW": "euw1", "KR": "kr", "SEA": "sg2"}

# Served baseline names. These two strings reach the API response verbatim, and
# the contract requires every baseline to name its source on screen, so they are
# defined once here rather than spelled out in three places.
SOURCE_MAJOR = "MAJOR"
SOURCE_EUW = "EUW"
SOURCE_POLICY = "POLICY"

# Section 5.2: below this, a band's winrate is not shown at all, and a champion
# does not appear until *all three* bands clear it. Section 9.1 reuses the same
# number as a patch's promotion threshold, expressed per band rather than as a
# total -- which is why it lives here as a per-band floor and not a sum.
MIN_BAND_SAMPLES: dict[str, int] = {"LOW": 150, "MID": 75, "HIGH": 25}
MIN_BAND_SAMPLE = MIN_BAND_SAMPLES["LOW"]

# Section 5.2: the L2 pair-level threshold. A pair claim at n=150 is not
# defensible, and section 5.1's own arithmetic says why (a standard error near
# 3.5% at n=200 makes a "4% advantage" indistinguishable from noise). So
# "the pair has data" and "the pair has enough data to act on" are two different
# facts, and the response carries both: `matchup != null` and `matchup.reliable`.
RELIABLE_MATCHUP_SAMPLE = 1000

# A step on the item timeline has to clear both of these. The games floor keeps
# a purchase two players made out of a "build path"; the share keeps the list
# from becoming a purchase log of every ward and potion anyone ever bought.
# Neither is a claim about win rate -- a timing is a distribution, not an
# advantage -- which is why they are looser than MIN_BAND_SAMPLES.
MIN_ITEM_TIMELINE_GAMES = 5
MIN_ITEM_TIMELINE_PICK_RATE = 0.15

# Section 9.1: a patch is promoted INCOMING -> ACTIVE at 25k matches in every
# band. The bootstrap fallback in the store uses the same bar, so the patch the
# endpoint serves is the patch the rollover policy would have promoted.
ACTIVE_PATCH_MIN_MATCHES = 25_000

# Section 5.3: the practical margin the EUW/KR pooling test uses. The plan's
# original test asked only whether the difference in win rates was *statistically
# distinguishable from zero* (`|p_euw - p_kr| < 1.96 * SE_diff`). That is an
# absence of evidence, not evidence of equivalence: with enough games two regions
# can differ by a fraction of a point and still be called "disagreeing", while a
# small sample can hide a real gap. Pooling is only honest when the regions are
# practically interchangeable, so the whole 95% interval on the difference must
# sit inside this margin:
#
#     |p_euw - p_kr| + 1.96 * sqrt(SE_euw^2 + SE_kr^2) <= POOLING_EQUIVALENCE_MARGIN
#
# 5 percentage points is the conservative default. No contract in the repo names
# a different margin, so this is the number the views use.
POOLING_EQUIVALENCE_MARGIN = 0.05

# Section 5.1: the trap badge's gap threshold. 3%, not 5% -- the badge reports a
# *pair-level* difference between the extreme bands, and demanding the stronger
# number would suppress nearly every badge until L2 fills, which section 5.2
# says may never happen at all.
TRAP_GAP_THRESHOLD = 0.03

# The 1.96 in every confidence interval and in the section 5.3 agreement test.
CI_Z = 1.96


@dataclass(frozen=True, slots=True)
class BandRow:
    """One champion-or-pair cell in one band, already pooled across whichever
    platforms its source names.

    `win_rate` is the pooled proportion (total wins over total games), not the
    mean of the per-region winrates -- the two differ whenever the regions
    contributed different sample sizes, which they always do. `ci95` is the
    normal approximation the schema in section 8 specifies,
    1.96 * sqrt(p(1-p)/n), recomputed from the pooled n.
    """

    band: str
    n: int
    win_rate: float
    ci95: float


@dataclass(frozen=True, slots=True)
class SourceBands:
    """Every band a champion (or pair) is served on, on one basis.

    The bands present are exactly the ones that cleared MIN_BAND_SAMPLE on the
    selected basis; a band the database has nothing for is simply absent rather
    than present-and-zero, so "missing" can never be read as "no wins".
    """

    source: str
    bands: tuple[BandRow, ...]

    @property
    def by_band(self) -> dict[str, BandRow]:
        return {row.band: row for row in self.bands}

    @property
    def complete(self) -> bool:
        """True when all three bands cleared the floor.

        This is the gate that decides whether the champion appears at all
        (section 5.2: "n=150 now has to clear in three buckets rather than
        two"). A champion with two bands is not a smaller claim, it is no
        claim, so it is dropped rather than shown with a hole in it.
        """
        return set(self.by_band) == set(BANDS)

    @property
    def n_min_band(self) -> int:
        """The thinnest band behind this row -- the honest sample size.

        Only meaningful on a complete row; callers check `complete` first.
        """
        return min(row.n for row in self.bands)

    @property
    def reliable(self) -> bool:
        """True when every band reaches the L2 pair-level threshold.

        Separate from `complete` on purpose. `complete` means "we are willing
        to show this"; `reliable` means "we are willing to let a screen make a
        claim about the pair". Collapsing the two is how a n=180 pair ends up
        carrying a trap badge.
        """
        return bool(self.bands) and all(
            row.n >= RELIABLE_MATCHUP_SAMPLE for row in self.bands
        )


@dataclass(frozen=True, slots=True)
class ChampionRow:
    """One candidate champion's champion-level record, on its served basis.

    `poolable` is the section 5.3 verdict for this (patch, role, champion):
    True when EUW and KR agree in all three bands, False when practical
    equivalence was not established, and None when there was no verdict at all -- neither region
    cleared the floor, or one of the three bands had only one region in it.

    False and None are deliberately distinct values that lead to different
    presentation. False is a finding ("this champion could not be safely pooled
    across KR and EUW") and is flagged region-sensitive. None is an
    absence of evidence, falls back to EUW like the failures do, and carries no
    flag -- claiming "region-sensitive" from a missing verdict, or treating an
    untested champion as poolable, are both wrong in the same direction: they
    assert something the data never said.
    """

    champion_id: int
    poolable: bool | None
    served: SourceBands


@dataclass(frozen=True, slots=True)
class MatchupRow:
    """One candidate champion's record *against the selected enemy*, same shape
    and same serving rule as ChampionRow.

    Kept a distinct type rather than reusing ChampionRow with a comment: the two
    are the L1 and L2 layers of section 5.2, they have different sample
    requirements (150 versus 1000), and they are the two numbers this feature
    must never conflate. A type that says which one it is costs nothing.
    """

    champion_id: int
    poolable: bool | None
    served: SourceBands


@dataclass(frozen=True, slots=True)
class ChampionPatchBandRow:
    """One champion's win rate in one (patch, role, band), on its served basis.

    The tier list's whole unit: unlike `ChampionRow`, this is scoped to a
    single band rather than all three, because a tier list answers one band at
    a time (the same relaxation `serve.py` already makes for a viewer asking a
    single-band pair question -- see `_selected_pair_stat`). `wins` travels
    with `n` and `win_rate` rather than being re-derived from the rounded rate,
    because the patch-to-patch delta's significance test needs the real counts,
    not a number that has already been rounded for display.
    """

    champion_id: int
    # The basis this row is actually on: "MAJOR" or "EUW" for the pooled/
    # served ("ALL" region) read, or the literal server name ("EUW", "KR",
    # "SEA") for a single-region read. Read straight off the row rather than
    # re-derived from `poolable`, so a single-region row can never be
    # mislabelled with the wrong region's name.
    source: str
    poolable: bool | None
    n: int
    wins: int
    win_rate: float
    ci95: float


@dataclass(frozen=True, slots=True)
class MatchupSampleRow:
    """One (champion, platform, band) game count for the selected pair.

    The type that explains an absence. `MatchupRow` only exists for pairs that
    cleared the floor; this one exists for the pairs that did not, which on a
    young patch is nearly all of them. It carries no win rate by construction:
    below the floor a rate is noise (section 5.2), while the count is a fact,
    and a type that cannot hold a rate cannot leak one.
    """

    champion_id: int
    platform: str
    band: str
    n: int


@dataclass(frozen=True, slots=True)
class RawMatchupSampleRow:
    """One under-floor pair result for an explicit viewer request.

    These rows never enter the normal counter response. They are read only
    after a viewer chooses to inspect a provisional matchup.
    """

    champion_id: int
    platform: str
    band: str
    n: int
    wins: int


@dataclass(frozen=True, slots=True)
class AgreementCounts:
    """The section 5.3 pass rate's numerator and denominator, for one patch and
    role.

    `compared` counts only champions that got a verdict -- all three bands, both
    regions. Champions without the sample to judge are not failures of the
    test, they never sat it, and folding them into the denominator would report
    the crawl's progress as if it were the regions' disagreement.
    """

    compared: int
    poolable: int


@dataclass(frozen=True, slots=True)
class RuneRow:
    """One game's rune page, for contract 4.3's champion builds.

    `keystone_id`, `primary_style`, `sub_style` and `rune_ids` are nullable on
    `lane_matchup` itself -- a very early corpus row, or a game the crawler
    could not read runes from -- so this type carries that honestly rather
    than substituting a fake id. `counters/champion_builds.py` joins this back
    to a build by `match_id`, the same join key `cluster_builds` already
    exposes for the purpose (`PurchaseRow.match_id`), and modes over the whole
    tuple together so a reported page is never a keystone from one game
    spliced onto rune choices from another.
    """

    match_id: str
    keystone_id: int | None
    primary_style: int | None
    sub_style: int | None
    rune_ids: tuple[int, ...] | None


class CounterStore(Protocol):
    """What the serving layer needs from the database, and nothing more.

    Six calls, each answering one question the response needs. Anything the
    policy layer could compute from these it computes itself, which is what
    keeps the policy layer testable with hand-written lists.
    """

    def serving_patch(self) -> str | None:
        """The patch the counters endpoint serves, or None when none qualifies.

        Section 9.1 says to prefer the patch whose `patch_state.status` is
        ACTIVE. Production's `patch_state` is empty -- it has never been
        written -- so the store falls back to the patch the rollover policy
        would have promoted: the newest patch by real elapsed time that has
        ACTIVE_PATCH_MIN_MATCHES corpus matches in every band, EUW and KR
        pooled. None means the crawl has not yet reached one full patch's worth
        of data and there is honestly nothing to serve.

        "Newest by real elapsed time" is not decoration. Patch strings are not
        sortable as text -- '16.9' > '16.18' lexically -- so the ordering has to
        come from `match.game_start`, with the parsed numeric components used
        only to break a tie deterministically.
        """

    def last_refresh_at(self) -> datetime | None:
        """When every counter aggregate last refreshed successfully."""

    def agreement_counts(self, patch: str, role: str) -> AgreementCounts:
        """Champions compared and champions poolable, for the pass rate."""

    def champion_rows(self, patch: str, role: str) -> Sequence[ChampionRow]:
        """Every candidate champion's champion-level record for this patch and
        role, already served on the correct basis.

        Unordered: ranking is policy (see serve.py), not a property of the
        database's favourite index.
        """

    def popular_champion_ids(
        self, patch: str, role: str, band: str, limit: int
    ) -> Sequence[int]:
        """The most-played enemy champions for one lane and skill band."""

    def matchup_rows(
        self, patch: str, role: str, enemy_champion_id: int
    ) -> Sequence[MatchupRow]:
        """The same, restricted to laning against one enemy champion.

        Returned separately from champion_rows rather than joined into it,
        because the two have different sample gates: a champion that is fine at
        the champion level can still have too little pair data to say anything,
        and that champion still belongs on the page (matchup = null) rather
        than being dropped.
        """

    def matchup_sample_rows(
        self, patch: str, role: str, enemy_champion_id: int
    ) -> Sequence[MatchupSampleRow]:
        """Per-band pair game counts against one enemy, floor or no floor.

        Separate from matchup_rows because it answers the opposite question:
        matchup_rows says what can be shown, this says why the rest cannot.
        Every platform is returned; which ones to sum is a policy decision that
        follows the candidate's own pooling verdict.
        """

    def raw_matchup_sample_rows(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[RawMatchupSampleRow]:
        """Raw wins and games for an explicitly revealed provisional pair."""

    def pair_purchases(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[Any]:
        """Every purchase in every High game of this pair, game by game.

        The whole matchup rather than one game: builds are clustered and
        measured in Python (`counters/builds.py`), because "which build did this
        game take" is a policy question and belongs where it can be tested
        against hand-written games rather than a database.
        """

    def pair_summoners(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[tuple[int, int, int, int]]:
        """(spell_a, spell_b, games, wins) for each summoner-spell pair this
        champion took against this opponent, spell ids ordered low to high so
        Flash+Ignite and Ignite+Flash count as one."""

    def pair_lane_kills(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> tuple[Sequence[str], int, Sequence[Any]]:
        """Patches, games, and recorded lane kills for one pair.

        The sample uses one consistent three-patch window across every rank.
        Rows are `LaneKillRow`s from both sides of the lane; the per-level split
        is computed in `counters/level_duels.py`.
        """

    def pair_band_games(
        self, patch: str, role: str, champion_id: int, opponent_id: int, band: str
    ) -> int:
        """Games behind one pair in one band -- the timeline's denominator.

        Summed across the band's platforms, so a pick rate is a share of the
        same games the band's win rates are drawn from.
        """

    def champion_purchases(
        self, patch: str, role: str, champion_id: int
    ) -> Sequence[Any]:
        """Every purchase in every High game of this champion, any opponent
        (contract 4.3).

        Same shape and the same `cluster_builds` consumes it, minus the
        opponent scope `pair_purchases` has: a champion's build is a fact
        about the champion, not about which lane opponent happened to be
        seeded into this particular game.
        """

    def champion_runes(
        self, patch: str, role: str, champion_id: int
    ) -> Sequence[RuneRow]:
        """One row per High game of this champion: its keystone and rune
        trees, joined back to a build by `match_id` (contract 4.3)."""

    def champion_band_games(self, patch: str, role: str, champion_id: int, band: str) -> int:
        """Games behind this champion in one band, any opponent -- the
        champion builds' denominator, the same role `pair_band_games` plays
        for a pair."""

    def pair_ready_opponent_ids(self, patch: str, role: str) -> Sequence[int]:
        """Enemy champion ids that have at least one servable pair.

        Exists so the page can point at the matchups that have pair data. Early
        in a patch this is empty, and that is the honest answer -- a viewer
        should not have to try champions one by one to discover it.
        """

    def previous_serving_patch(self, patch: str) -> str | None:
        """The mature patch immediately before the given one, or None.

        "Mature" is the same bar `serving_patch` itself uses to promote a patch
        (section 9.1: ACTIVE_PATCH_MIN_MATCHES corpus matches in every band,
        EUW and KR) applied to a second, strictly older patch -- so "last
        patch" never means a patch that was itself too thin to trust. A patch
        list has to keep growing for this to ever return a fresher answer, and
        it does: nothing here is hardcoded to a version string.
        """

    def champion_band_rows(
        self, patch: str, role: str, band: str, region: str = "ALL"
    ) -> Sequence[ChampionPatchBandRow]:
        """Every champion's win rate in this one (patch, role, band, region).

        `region="ALL"` is served the way every other champion-level number on
        this site is: the region-pooled rate when EUW and KR agree (section
        5.3), the EUW-only rate and a region-sensitive flag when they do not or
        were never compared. A named region in `REGIONS` instead reads that one
        platform's raw rows, unpooled -- `source` on the row says which.
        `band="ALL"` (`TIER_LIST_BANDS`) sums every band's own games and wins
        for a champion and recomputes the rate from that sum, rather than
        averaging three already-rounded rates -- the same reason every pooled
        number in this app is summed wins over summed games, never a mean of
        proportions. `counters/tierlist.py` turns two calls to this -- one per
        patch -- into the tier list and its patch-to-patch delta.
        """
