"""Reproducible scrape of the DRAP PharmaPrice Index (official Pakistani source).

Sub-commands
------------
fetch    Download index pages politely into a local cache (never committed).
parse    Turn cached pages into a record-level snapshot (JSON lines, gzipped).
build    Normalise the snapshot into the runtime formulary and its provenance.

Nothing in this file guesses a composition. A brand's generics come only from
the composition line that DRAP prints beside the product name; a line that the
parser cannot read completely is quarantined, never approximated.

The fetch step honours robots.txt, sends one request at a time with a delay,
and stops as soon as the site starts refusing.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SOURCE_ID = "drap_pharmaprice_index"
SOURCE_NAME = "DRAP PharmaPrice Index (Drug Regulatory Authority of Pakistan)"
BASE_URL = "https://e.dra.gov.pk/public/price"
ROBOTS_URL = "https://e.dra.gov.pk/robots.txt"
USER_AGENT = "formulary-research-bot/1.0"
DEFAULT_CACHE = REPO_ROOT / ".cache" / "pk_formulary" / SOURCE_ID
DEFAULT_SNAPSHOT = REPO_ROOT / "data" / "formulary" / "drap_price_index_snapshot.jsonl.gz"

_PAGE_OF_RE = re.compile(r"page\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)


class ScrapeRefused(RuntimeError):
    """The source declined: robots.txt, a block page, or repeated errors."""


def page_url(page: int) -> str:
    return f"{BASE_URL}?page={page}"


def _http_get(url: str, timeout: float = 45.0, attempts: int = 4) -> bytes:
    """GET one page. Network hiccups (DNS, resets) are retried slowly; HTTP answers are not."""
    if not url.startswith("https://e.dra.gov.pk/"):
        raise ValueError(f"refusing to fetch outside the DRAP index: {url}")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9,*/*;q=0.8", "Accept-Encoding": "gzip"},
    )
    for attempt in range(1, attempts + 1):
        try:
            # https only and the host is checked above, so the scheme audit does not apply.
            with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
                body = response.read()
                if response.headers.get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
                return body
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == attempts:
                raise
            print(f"  network error on attempt {attempt} ({exc}); waiting before retry", flush=True)
            time.sleep(10 * attempt)
    raise RuntimeError("unreachable")


def robots_allows(url: str) -> bool:
    """True only when robots.txt was read and allows ``url`` for our agent."""
    try:
        text = _http_get(ROBOTS_URL).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        print(f"robots.txt answered HTTP {exc.code} ({exc.reason}); server={exc.headers.get('Server')}", flush=True)
        # A missing robots.txt means no restrictions; anything else fails closed.
        return exc.code == 404
    print(f"robots.txt ({len(text)} bytes): {text[:200]!r}", flush=True)
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


def total_pages(html: str) -> int | None:
    match = _PAGE_OF_RE.search(re.sub(r"<[^>]+>", " ", html))
    return int(match.group(2)) if match else None


def parse_page_selection(spec: str, last: int) -> list[int]:
    if spec == "all":
        return list(range(1, last + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part == "last":
            pages.add(last)
        elif "-" in part:
            lo, hi = part.split("-", 1)
            pages.update(range(int(lo), int(hi) + 1))
        else:
            pages.add(int(part))
    return sorted(p for p in pages if 1 <= p <= last)


def fetch(cache_dir: Path, pages: str, delay: float, max_failures: int = 3) -> dict:
    cache_dir.mkdir(parents=True, exist_ok=True)
    if not robots_allows(page_url(1)):
        raise ScrapeRefused("robots.txt does not allow the price index for this client")

    first = _http_get(page_url(1)).decode("utf-8", "replace")
    last = total_pages(first)
    if last is None:
        raise ScrapeRefused("page 1 does not show a page count; the layout may have changed")
    (cache_dir / "page_00001.html").write_text(first, encoding="utf-8")

    wanted = parse_page_selection(pages, last)
    fetched, skipped, failures = [1], [], 0
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for page in wanted:
        target = cache_dir / f"page_{page:05d}.html"
        if page == 1:
            continue
        if target.exists() and target.stat().st_size > 2000:
            skipped.append(page)
            continue
        time.sleep(delay)
        try:
            html = _http_get(page_url(page)).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 429):
                raise ScrapeRefused(f"the site answered HTTP {exc.code} on page {page}; stopping") from exc
            failures += 1
            if failures >= max_failures:
                raise ScrapeRefused(f"{failures} failed pages in a row (last: HTTP {exc.code}); stopping") from exc
            time.sleep(delay * 5)
            continue
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failures += 1
            if failures >= max_failures:
                raise ScrapeRefused(f"{failures} failed pages in a row ({exc}); stopping") from exc
            time.sleep(delay * 5)
            continue
        failures = 0
        target.write_text(html, encoding="utf-8")
        fetched.append(page)
        if len(fetched) % 50 == 0:
            print(f"  fetched {len(fetched)} pages (at page {page} of {last})", flush=True)

    manifest = {
        "source": SOURCE_ID,
        "source_name": SOURCE_NAME,
        "base_url": BASE_URL,
        "total_pages": last,
        "pages_requested": pages,
        "pages_fetched": len(fetched),
        "pages_already_cached": len(skipped),
        "started_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "user_agent": USER_AGENT,
        "delay_seconds": delay,
    }
    (cache_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="download index pages into the local cache")
    p_fetch.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    p_fetch.add_argument("--pages", default="all", help="'all', or e.g. '1,500,last' or '1-40'")
    p_fetch.add_argument("--delay", type=float, default=1.0, help="seconds between requests (min 0.5)")

    args = parser.parse_args(argv)
    if args.command == "fetch":
        try:
            manifest = fetch(args.cache_dir, args.pages, max(0.5, args.delay))
        except ScrapeRefused as exc:
            print(f"STOPPED: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(manifest, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
