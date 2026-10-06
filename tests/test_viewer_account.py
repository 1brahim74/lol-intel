"""Offline tests for viewer account lookup."""

from __future__ import annotations

import pytest

from lol_intel.riot.client import RiotKeyError, RiotNotFound, RiotUnavailable
from lol_intel.riot.clock import FakeClock
from lol_intel.viewer.account import (
    ACCOUNT_CACHE_TTL_SECONDS,
    AccountNotFound,
    InMemoryPuuidCache,
    InvalidRiotId,
    lookup_account,
    parse_riot_id,
)


class AccountClient:
    def __init__(self, body=None, error=None):
        self.body = body
        self.error = error
        self.calls = []

    def get(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.body


@pytest.mark.parametrize("raw", ["Faker", "Faker#KR1#extra", "#KR1", "Faker#"])
def test_invalid_riot_ids(raw):
    with pytest.raises(InvalidRiotId):
        parse_riot_id(raw)


def test_riot_id_contract_is_loose_but_trims_and_limits_tag():
    assert parse_riot_id("  Some Name # tag5 ") == ("Some Name", "tag5")
    assert parse_riot_id("name#12345") == ("name", "12345")
    with pytest.raises(InvalidRiotId):
        parse_riot_id("name#123456")


def test_cache_hit_and_case_variants_make_no_second_call():
    clock = FakeClock()
    cache = InMemoryPuuidCache(clock)
    client = AccountClient({"puuid": "p-1"})

    assert lookup_account(client, cache, "Player#EUW").puuid == "p-1"
    assert lookup_account(client, cache, " player#euw ").puuid == "p-1"
    assert len(client.calls) == 1
    assert client.calls[0]["url"].endswith("/Player/EUW")


def test_cache_expires_after_ttl():
    clock = FakeClock()
    cache = InMemoryPuuidCache(clock)
    cache.set("player#euw", "p-1", ACCOUNT_CACHE_TTL_SECONDS)
    assert cache.get("player#euw") == "p-1"
    clock.advance(ACCOUNT_CACHE_TTL_SECONDS)
    assert cache.get("player#euw") is None


def test_not_found_and_anomalous_bodies():
    clock = FakeClock()
    for error in (RiotNotFound("404"),):
        with pytest.raises(AccountNotFound):
            lookup_account(AccountClient(error=error), InMemoryPuuidCache(clock), "x#y")
    for body in ([], {}, {"gameName": "x"}):
        with pytest.raises(RiotUnavailable):
            lookup_account(AccountClient(body), InMemoryPuuidCache(clock), "x#y")


def test_account_url_encodes_space_and_slash():
    client = AccountClient({"puuid": "p-1"})
    lookup_account(client, InMemoryPuuidCache(FakeClock()), "a b/c#EUW")
    assert client.calls[0]["url"].endswith("/a%20b%2Fc/EUW")


def test_key_errors_propagate():
    client = AccountClient(error=RiotKeyError("bad key"))
    with pytest.raises(RiotKeyError):
        lookup_account(client, InMemoryPuuidCache(FakeClock()), "x#y")


def test_unavailable_errors_propagate_unchanged():
    error = RiotUnavailable("service unavailable")
    client = AccountClient(error=error)

    with pytest.raises(RiotUnavailable) as raised:
        lookup_account(client, InMemoryPuuidCache(FakeClock()), "x#y")

    assert raised.value is error


def test_anomalous_body_is_not_cached():
    clock = FakeClock()
    cache = InMemoryPuuidCache(clock)

    with pytest.raises(RiotUnavailable):
        lookup_account(AccountClient({}), cache, "x#y")

    assert cache.get("x#y") is None


def test_account_lookup_uses_europe_account_endpoint():
    client = AccountClient({"puuid": "p-1"})

    lookup_account(client, InMemoryPuuidCache(FakeClock()), "x#y")

    assert client.calls[0]["region"] == "europe"
    assert client.calls[0]["method"] == "account-v1.getByRiotId"


def test_invisible_characters_copied_with_a_name_are_ignored():
    # zero-width space, left-to-right mark, BOM, and a no-break space
    assert parse_riot_id("​Zilean‎Bring#﻿123") == ("ZileanBring", "123")
    assert parse_riot_id(" Name#tag ") == ("Name", "tag")
