"""Config tests.

Focused on the one thing this config exists to prevent: collapsing a platform ID
and a regional route into a single value. Everything else here is guarding the
crawler's rate ceiling, which silently costs crawl time when wrong.
"""

from __future__ import annotations

import pytest

from lol_intel.config import CorpusRegion, Settings

BASE_ENV = {
    "RIOT_API_KEY": "RGAPI-test",
    "DATABASE_URL": "postgresql+psycopg://u:p@localhost:5432/db",
}


def make(**overrides) -> Settings:
    return Settings(**{**BASE_ENV, **overrides})  # type: ignore[arg-type]


class TestCorpusRegions:
    def test_default_includes_the_counter_corpus_regions(self):
        regions = make().corpus_regions
        assert regions == (
            CorpusRegion(platform="euw1", route="europe"),
            CorpusRegion(platform="kr", route="asia"),
            CorpusRegion(platform="na1", route="americas"),
            CorpusRegion(platform="eun1", route="europe"),
            CorpusRegion(platform="sg2", route="sea"),
        )

    def test_platform_and_route_address_different_hosts(self):
        """The whole point of the split: league-v4 and match-v5 differ."""
        euw = CorpusRegion(platform="euw1", route="europe")
        assert euw.platform_host() == "https://euw1.api.riotgames.com"
        assert euw.route_host() == "https://europe.api.riotgames.com"

        kr = CorpusRegion(platform="kr", route="asia")
        assert kr.platform_host() == "https://kr.api.riotgames.com"
        assert kr.route_host() == "https://asia.api.riotgames.com"

    def test_whitespace_tolerated(self):
        regions = make(CORPUS_PLATFORMS=" euw1:europe , kr:asia ").corpus_regions
        assert [r.platform for r in regions] == ["euw1", "kr"]

    def test_trailing_comma_tolerated(self):
        """Config lists should forgive a trailing comma, not reject the file."""
        regions = make(CORPUS_PLATFORMS="euw1:europe,").corpus_regions
        assert len(regions) == 1

    def test_widening_is_config_only(self):
        """Adding corpus regions must never require a code change (5.3)."""
        raw = "euw1:europe,kr:asia,eun1:europe,tr1:europe"
        assert len(make(CORPUS_PLATFORMS=raw).corpus_regions) == 4

    @pytest.mark.parametrize("bad", ["euw1", "kr", "euw1,kr"])
    def test_bare_platform_rejected(self, bad):
        """A platform with no route is the 404 this config exists to prevent."""
        with pytest.raises(ValueError, match="platform:route"):
            _ = make(CORPUS_PLATFORMS=bad).corpus_regions

    @pytest.mark.parametrize("bad", [":europe", "euw1:", " : "])
    def test_half_empty_pair_rejected(self, bad):
        with pytest.raises(ValueError):
            _ = make(CORPUS_PLATFORMS=bad).corpus_regions

    def test_empty_rejected(self):
        with pytest.raises(ValueError, match="at least one region"):
            _ = make(CORPUS_PLATFORMS="").corpus_regions


class TestCrawlerCeiling:
    def test_default_reserves_headroom_for_viewers(self):
        """80% of the window; the rest is for on-demand lookups (R14)."""
        s = make()
        assert s.crawler_short_limit == 16   # 80% of 20/1s
        assert s.crawler_long_limit == 80    # 80% of 100/120s

    def test_ceiling_is_strictly_below_the_real_limit(self):
        s = make()
        assert s.crawler_short_limit < s.rate_short_requests
        assert s.crawler_long_limit < s.rate_long_requests

    def test_full_utilisation_allowed_but_explicit(self):
        s = make(CRAWLER_UTILISATION="1.0")
        assert s.crawler_short_limit == 20

    def test_never_rounds_down_to_zero(self):
        """A tiny utilisation must still permit progress, not deadlock."""
        s = make(CRAWLER_UTILISATION="0.01")
        assert s.crawler_short_limit == 1

    @pytest.mark.parametrize("bad", ["0", "-0.5", "1.5"])
    def test_out_of_range_rejected(self, bad):
        with pytest.raises(ValueError):
            make(CRAWLER_UTILISATION=bad)


class TestCountersCacheBounds:
    """The counters endpoint's protection is a stated number, not a default."""

    def test_defaults_are_bounded(self):
        s = make()
        assert s.counters_cache_ttl_seconds == 30.0
        assert s.counters_cache_max_entries == 1024

    def test_values_are_read_from_the_environment_aliases(self):
        s = make(
            COUNTERS_CACHE_TTL_SECONDS="5",
            COUNTERS_CACHE_MAX_ENTRIES="10",
            COUNTERS_REQUESTS_PER_MINUTE="50",
            COUNTERS_REQUEST_BURST="6",
        )
        assert s.counters_cache_ttl_seconds == 5.0
        assert s.counters_cache_max_entries == 10
        assert s.counters_requests_per_minute == 50
        assert s.counters_request_burst == 6

    @pytest.mark.parametrize("bad", ["0", "-1"])
    def test_a_ttl_that_never_hits_is_rejected(self, bad):
        with pytest.raises(ValueError):
            make(COUNTERS_CACHE_TTL_SECONDS=bad)

    @pytest.mark.parametrize("bad", ["nan", "inf"])
    def test_a_non_finite_ttl_is_rejected(self, bad):
        with pytest.raises(ValueError):
            make(COUNTERS_CACHE_TTL_SECONDS=bad)

    @pytest.mark.parametrize("bad", ["0", "-3"])
    def test_a_zero_entry_cache_is_rejected(self, bad):
        with pytest.raises(ValueError):
            make(COUNTERS_CACHE_MAX_ENTRIES=bad)

    @pytest.mark.parametrize("field", ["COUNTERS_REQUESTS_PER_MINUTE", "COUNTERS_REQUEST_BURST"])
    def test_a_zero_counter_request_limit_is_rejected(self, field):
        with pytest.raises(ValueError):
            make(**{field: "0"})
