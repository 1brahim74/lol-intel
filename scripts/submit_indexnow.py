"""Notify IndexNow about added, changed, or deleted Laning Lab URLs.

Examples:

    python scripts/submit_indexnow.py --core
    python scripts/submit_indexnow.py --url https://laninglab.com/tier-list
    python scripts/submit_indexnow.py --sitemap https://laninglab.com/sitemap.xml

The sitemap mode is intended for the initial integration only. Routine use
should submit only URLs that actually changed.
"""

from __future__ import annotations

import argparse
import os

import httpx

from lol_intel.seo.indexnow import sitemap_urls, submit_urls

SITE_ORIGIN = "https://laninglab.com"
SITEMAP_TIMEOUT_SECONDS = 60.0
CORE_URLS = [
    f"{SITE_ORIGIN}/",
    f"{SITE_ORIGIN}/tier-list",
    f"{SITE_ORIGIN}/counters",
    f"{SITE_ORIGIN}/methodology",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", action="append", default=[], help="changed URL; repeatable")
    parser.add_argument("--core", action="store_true", help="submit the four core public pages")
    parser.add_argument("--sitemap", help="load URLs from a sitemap (initial setup only)")
    parser.add_argument("--dry-run", action="store_true", help="validate and list URLs without submitting")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    key = os.environ.get("INDEXNOW_KEY", "")
    if not key:
        raise SystemExit("INDEXNOW_KEY is required")

    urls = list(args.url)
    if args.core:
        urls.extend(CORE_URLS)
    if args.sitemap:
        # The sitemap is generated from live aggregate data. A cold production
        # read can legitimately exceed the short timeout used for API calls.
        response = httpx.get(args.sitemap, timeout=SITEMAP_TIMEOUT_SECONDS)
        response.raise_for_status()
        urls.extend(sitemap_urls(response.text))
    if not urls:
        raise SystemExit("pass --url, --core, or --sitemap")

    urls = list(dict.fromkeys(urls))
    if args.dry_run:
        print(f"validated {len(urls)} URL(s); no submission made")
        return 0

    status = submit_urls(urls, key=key, site_origin=SITE_ORIGIN)
    print(f"submitted {len(urls)} URL(s) to IndexNow (HTTP {status})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
