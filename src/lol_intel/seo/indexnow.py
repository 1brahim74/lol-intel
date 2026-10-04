"""Build and submit IndexNow URL notifications.

The IndexNow key is intentionally supplied by the caller. Production keeps it
in the server-local ``.env`` file; it must never be committed or logged.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import urlparse
from xml.etree import ElementTree

import httpx

INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
KEY_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,128}$")


def sitemap_urls(xml: str) -> list[str]:
    """Return non-empty ``loc`` values from an XML sitemap."""

    root = ElementTree.fromstring(xml)
    return [
        element.text.strip()
        for element in root.findall(".//{*}loc")
        if element.text and element.text.strip()
    ]


def build_payload(
    urls: Iterable[str],
    *,
    key: str,
    site_origin: str = "https://laninglab.com",
) -> dict[str, object]:
    """Build a validated IndexNow bulk payload for one canonical host."""

    if not KEY_PATTERN.fullmatch(key):
        raise ValueError("INDEXNOW_KEY must be 8-128 letters, numbers, or dashes")

    origin = site_origin.rstrip("/")
    parsed_origin = urlparse(origin)
    if parsed_origin.scheme not in {"http", "https"} or not parsed_origin.netloc:
        raise ValueError("site_origin must be an absolute HTTP(S) URL")

    clean_urls: list[str] = []
    seen: set[str] = set()
    for raw_url in urls:
        url = raw_url.strip()
        if not url or url in seen:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or parsed.netloc != parsed_origin.netloc:
            raise ValueError(f"URL does not belong to {parsed_origin.netloc}: {url}")
        seen.add(url)
        clean_urls.append(url)

    if not clean_urls:
        raise ValueError("at least one URL is required")
    if len(clean_urls) > 10_000:
        raise ValueError("IndexNow accepts at most 10,000 URLs per request")

    return {
        "host": parsed_origin.netloc,
        "key": key,
        "keyLocation": f"{origin}/indexnow/{key}.txt",
        "urlList": clean_urls,
    }


def submit_urls(
    urls: Iterable[str],
    *,
    key: str,
    site_origin: str = "https://laninglab.com",
    endpoint: str = INDEXNOW_ENDPOINT,
    timeout: float = 15.0,
) -> int:
    """Submit URLs and return the successful HTTP status code."""

    payload = build_payload(urls, key=key, site_origin=site_origin)
    response = httpx.post(endpoint, json=payload, timeout=timeout)
    if response.status_code not in {200, 202}:
        raise RuntimeError(f"IndexNow rejected the request with HTTP {response.status_code}")
    return response.status_code
