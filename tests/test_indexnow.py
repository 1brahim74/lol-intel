from __future__ import annotations

import pytest

from lol_intel.seo.indexnow import build_payload, sitemap_urls


KEY = "0123456789abcdef0123456789abcdef"


def test_sitemap_urls_reads_namespaced_locations() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://laning.gg/</loc></url>
      <url><loc>https://laning.gg/tier-list</loc></url>
    </urlset>
    """

    assert sitemap_urls(xml) == [
        "https://laning.gg/",
        "https://laning.gg/tier-list",
    ]


def test_build_payload_deduplicates_and_uses_server_key_location() -> None:
    payload = build_payload(
        [
            "https://laning.gg/tier-list",
            "https://laning.gg/tier-list",
            "https://laning.gg/counters",
        ],
        key=KEY,
    )

    assert payload == {
        "host": "laning.gg",
        "key": KEY,
        "keyLocation": f"https://laning.gg/{KEY}.txt",
        "urlList": [
            "https://laning.gg/tier-list",
            "https://laning.gg/counters",
        ],
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/tier-list",
        "ftp://laning.gg/tier-list",
        "/tier-list",
    ],
)
def test_build_payload_rejects_urls_outside_the_canonical_host(url: str) -> None:
    with pytest.raises(ValueError, match="does not belong"):
        build_payload([url], key=KEY)
