from __future__ import annotations

import pytest

from lol_intel.seo.indexnow import build_payload, sitemap_urls


KEY = "0123456789abcdef0123456789abcdef"


def test_sitemap_urls_reads_namespaced_locations() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://laninglab.com/</loc></url>
      <url><loc>https://laninglab.com/tier-list</loc></url>
    </urlset>
    """

    assert sitemap_urls(xml) == [
        "https://laninglab.com/",
        "https://laninglab.com/tier-list",
    ]


def test_build_payload_deduplicates_and_uses_server_key_location() -> None:
    payload = build_payload(
        [
            "https://laninglab.com/tier-list",
            "https://laninglab.com/tier-list",
            "https://laninglab.com/counters",
        ],
        key=KEY,
    )

    assert payload == {
        "host": "laninglab.com",
        "key": KEY,
        "keyLocation": f"https://laninglab.com/indexnow/{KEY}.txt",
        "urlList": [
            "https://laninglab.com/tier-list",
            "https://laninglab.com/counters",
        ],
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/tier-list",
        "ftp://laninglab.com/tier-list",
        "/tier-list",
    ],
)
def test_build_payload_rejects_urls_outside_the_canonical_host(url: str) -> None:
    with pytest.raises(ValueError, match="does not belong"):
        build_payload([url], key=KEY)
