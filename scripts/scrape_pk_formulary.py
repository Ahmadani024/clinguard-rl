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
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _path in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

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

    def write_manifest() -> dict:
        manifest = {
            "source": SOURCE_ID,
            "source_name": SOURCE_NAME,
            "base_url": BASE_URL,
            "total_pages": last,
            "pages_requested": pages,
            "pages_fetched": len(fetched),
            "pages_already_cached": len(skipped),
            "pages_missing": [p for p in wanted if not (cache_dir / f"page_{p:05d}.html").exists()][:200],
            "started_at": started,
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "user_agent": USER_AGENT,
            "delay_seconds": delay,
        }
        (cache_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest

    for page in wanted:
        target = cache_dir / f"page_{page:05d}.html"
        if page == 1:
            continue
        if target.exists() and target.stat().st_size > 2000:
            skipped.append(page)
            continue
        time.sleep(delay)
        try:
            page_html = _http_get(page_url(page)).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 429):
                write_manifest()
                raise ScrapeRefused(f"the site answered HTTP {exc.code} on page {page}; stopping") from exc
            failures += 1
            if failures >= max_failures:
                write_manifest()
                raise ScrapeRefused(f"{failures} failed pages in a row (last: HTTP {exc.code}); stopping") from exc
            time.sleep(delay * 5)
            continue
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failures += 1
            if failures >= max_failures:
                write_manifest()
                raise ScrapeRefused(f"{failures} failed pages in a row ({exc}); stopping") from exc
            time.sleep(delay * 5)
            continue
        failures = 0
        target.write_text(page_html, encoding="utf-8")
        fetched.append(page)
        if len(fetched) % 50 == 0:
            print(f"  fetched {len(fetched)} pages (at page {page} of {last})", flush=True)

    return write_manifest()


# --------------------------------------------------------------------------
# Parsing: one cached page -> rows exactly as DRAP prints them
# --------------------------------------------------------------------------
RECORD_FIELDS = (
    "product_name", "composition", "reg_number", "manufacturer", "licence",
    "category", "pack_size", "price_pkr", "effective_from",
)


class _PriceTableParser(HTMLParser):
    """Collects the text of every cell of the price table, block by block."""

    _BLOCKS = frozenset({"div", "span", "p"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[list[str]]] = []
        self._in_tbody = False
        self._row: list[list[str]] | None = None
        self._cell: list[str] | None = None
        self._buffer: list[str] = []

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
        self._buffer = []
        if text and self._cell is not None:
            self._cell.append(text)

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self._in_tbody = True
        elif not self._in_tbody:
            return
        elif tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []
            self._buffer = []
        elif tag in self._BLOCKS or tag == "br":
            self._flush()

    def handle_endtag(self, tag):
        if tag == "tbody":
            self._in_tbody = False
        elif not self._in_tbody:
            return
        elif tag == "td" and self._cell is not None and self._row is not None:
            self._flush()
            self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None
        elif tag in self._BLOCKS:
            self._flush()

    def handle_data(self, data):
        if self._cell is not None:
            self._buffer.append(data)


def parse_price_page(page_html: str, page: int) -> list[dict]:
    """Rows of one index page. Raises when the layout is not the one we know."""
    parser = _PriceTableParser()
    parser.feed(page_html)
    parser.close()
    records: list[dict] = []
    for row_no, cells in enumerate(parser.rows, 1):
        if len(cells) != 7:
            raise ValueError(f"page {page} row {row_no}: expected 7 cells, found {len(cells)}")
        name_cell, reg, maker, category, pack, price, effective = cells
        if not name_cell or not reg:
            raise ValueError(f"page {page} row {row_no}: product name or registration number is empty")
        records.append({
            "page": page,
            "row": row_no,
            "product_name": html.unescape(name_cell[0]),
            # The composition is the second line of the cell; DRAP leaves it empty for a few rows.
            "composition": html.unescape(" ".join(name_cell[1:])),
            "reg_number": " ".join(reg),
            "manufacturer": maker[0] if maker else "",
            "licence": " ".join(maker[1:]),
            "category": " ".join(category),
            "pack_size": " ".join(pack),
            "price_pkr": price[-1] if price else "",
            "effective_from": " ".join(effective),
        })
    return records


def parse_cache(cache_dir: Path, snapshot: Path, merge: bool = False) -> dict:
    """Every cached page -> one gzipped JSON-lines snapshot (first line is the header).

    With ``merge`` the pages already in ``snapshot`` are kept unless the cache
    holds a newer copy of the same page, so an interrupted crawl can be resumed.
    """
    manifest_path = cache_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    pages = sorted(cache_dir.glob("page_*.html"))
    if not pages:
        raise FileNotFoundError(f"no cached pages under {cache_dir}; run 'fetch' first")
    by_page: dict[int, list[dict]] = {}
    previous: dict = {}
    if merge and snapshot.exists():
        previous, old_records = load_snapshot(snapshot)
        for record in old_records:
            by_page.setdefault(record["page"], []).append(record)
    for path in pages:
        page = int(path.stem.split("_")[1])
        by_page[page] = parse_price_page(path.read_text(encoding="utf-8"), page)
    records = [record for page in sorted(by_page) for record in by_page[page]]
    header = {
        "_header": True,
        "source": SOURCE_ID,
        "source_name": SOURCE_NAME,
        "source_url": BASE_URL,
        "page_url_pattern": BASE_URL + "?page={page}",
        "scraped_at": previous.get("scraped_at") or manifest.get("started_at"),
        "scrape_finished_at": manifest.get("finished_at") or previous.get("scrape_finished_at"),
        "total_pages": manifest.get("total_pages") or previous.get("total_pages"),
        "pages_in_snapshot": len(by_page),
        "records": len(records),
        "fields": list(RECORD_FIELDS),
    }
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    with snapshot.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
        gz.write((json.dumps(header, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
        for record in records:
            gz.write((json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
    return header


def load_snapshot(snapshot: Path) -> tuple[dict, list[dict]]:
    with gzip.open(snapshot, "rt", encoding="utf-8") as handle:
        lines = [json.loads(line) for line in handle if line.strip()]
    if not lines or not lines[0].get("_header"):
        raise ValueError(f"{snapshot} has no header line")
    return lines[0], lines[1:]


# --------------------------------------------------------------------------
# Build: snapshot -> runtime formulary, provenance, quarantine report
# --------------------------------------------------------------------------
BASELINE_FILE = REPO_ROOT / "data" / "formulary" / "pk_brands_baseline_190.json"
RUNTIME_FILE = REPO_ROOT / "src" / "rewards" / "data" / "pk_brands.json"
# The two audit files are kept compact and gzip-compressed: one small file each, no line bloat.
PROVENANCE_FILE = REPO_ROOT / "data" / "formulary" / "pk_brands_provenance.json.gz"
QUARANTINE_FILE = REPO_ROOT / "data" / "formulary" / "pk_brands_quarantine.json.gz"
QUARANTINE_REPORT = REPO_ROOT / "docs" / "formulary_quarantine_report.md"


def _write_json(path: Path, doc, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(doc, ensure_ascii=False, indent=1)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def write_json_gz(path: Path, doc) -> None:
    """Compact JSON, gzip-compressed with a fixed header so the same data gives the same bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), sort_keys=False).encode("utf-8")
    with path.open("wb") as handle, gzip.GzipFile(filename="", mode="wb", fileobj=handle, mtime=0, compresslevel=9) as zipped:
        zipped.write(raw)


def read_json_gz(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def quarantine_report(result, header: dict) -> str:
    """Markdown summary of what was left out and why. Conflicts are listed in full."""
    stats = result.stats
    lines = [
        "# Formulary quarantine report",
        "",
        "Generated by `python scripts/scrape_pk_formulary.py build`. Do not edit by hand.",
        "",
        f"Source: {header.get('source_name')} ({header.get('source_url')}), scraped {header.get('scraped_at')}.",
        "",
        "A product name is left out of the runtime formulary whenever its composition could not be",
        "read completely, its listings disagree, its name could be mistaken for an ordinary word, or",
        "keeping it would let another listed product resolve to the wrong molecules. Nothing here",
        "was guessed: every decision below follows from the scraped text and the reviewed vocabulary.",
        "The full machine-readable list is `data/formulary/pk_brands_quarantine.json.gz` (compact JSON, gzip).",
        "",
        "## Summary",
        "",
        "| Reason | Product names |",
        "|---|---:|",
    ]
    for reason, count in stats["quarantine_reasons"].items():
        lines.append(f"| {reason} | {count:,} |")
    lines += [f"| **Total set aside** | **{stats['quarantined']:,}** |", ""]
    by_reason: dict[str, list[dict]] = {}
    for item in result.quarantine:
        by_reason.setdefault(item["reason"], []).append(item)
    for reason in stats["quarantine_reasons"]:
        items = by_reason[reason]
        full = reason.startswith("conflicting")
        shown = items if full else items[:40]
        lines += [f"## {reason[0].upper()}{reason[1:]} ({len(items):,})", ""]
        if not full and len(items) > len(shown):
            lines += [f"First {len(shown)} of {len(items):,}, alphabetically.", ""]
        lines += ["| Name | Listings | Detail |", "|---|---:|---|"]
        for item in shown:
            detail = str(item["detail"]).replace("|", "/")[:160]
            lines.append(f"| {item['name']} | {item['records']} | {detail} |")
        lines.append("")
    return "\n".join(lines)


def build(snapshot: Path, residue: int = 0) -> dict:
    import pk_formulary_normalize as norm

    header, records = load_snapshot(snapshot)
    vocab = norm.load_vocabulary()
    baseline = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))["brands"]
    try:
        english = norm.EnglishWords()
    except ImportError as exc:
        raise SystemExit(
            "The build needs the dev packages 'english-words' and 'wordfreq' for the collision "
            f"filter (pip install english-words wordfreq): {exc}"
        ) from exc
    result = norm.build_formulary(header, records, vocab, baseline, norm.load_stopwords(), english,
                                  norm.collect_corpus_lines(),
                                  clinical_lines=norm.collect_corpus_lines(include_src=False))
    if residue:
        counts: dict[str, int] = {}
        for record in records:
            parsed = norm.parse_composition(record["composition"], vocab, record["product_name"])
            for word in parsed.unexplained:
                counts[word] = counts.get(word, 0) + 1
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:residue]
        print("unexplained composition words:", ", ".join(f"{w}:{n}" for w, n in top))
    _write_json(RUNTIME_FILE, result.runtime, compact=True)
    write_json_gz(PROVENANCE_FILE, result.provenance)
    write_json_gz(QUARANTINE_FILE, {"meta": {"source": header.get("source"), "scraped_at": header.get("scraped_at"),
                                           "reasons": result.stats["quarantine_reasons"]},
                                  "items": result.quarantine})
    QUARANTINE_REPORT.parent.mkdir(parents=True, exist_ok=True)
    QUARANTINE_REPORT.write_text(quarantine_report(result, header) + "\n", encoding="utf-8", newline="\n")
    import audit_cross_market_collisions as audit

    audit.REPORT_FILE.write_text(audit.render_report(result.collision_audit, result.runtime["cross_market_collisions"]) + "\n",
                                 encoding="utf-8", newline="\n")
    return result.stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="download index pages into the local cache")
    p_fetch.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    p_fetch.add_argument("--pages", default="all", help="'all', or e.g. '1,500,last' or '1-40'")
    p_fetch.add_argument("--delay", type=float, default=1.0, help="seconds between requests (min 0.5)")

    p_parse = sub.add_parser("parse", help="turn cached pages into the record snapshot")
    p_parse.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    p_parse.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    p_parse.add_argument("--merge", action="store_true", help="keep pages already in the snapshot")

    p_build = sub.add_parser("build", help="normalise the snapshot into the runtime formulary")
    p_build.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    p_build.add_argument("--residue", type=int, default=0, help="print the N most common unexplained composition words")

    args = parser.parse_args(argv)
    if args.command == "fetch":
        try:
            manifest = fetch(args.cache_dir, args.pages, max(0.5, args.delay))
        except ScrapeRefused as exc:
            print(f"STOPPED: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(manifest, indent=2))
        return 0
    if args.command == "build":
        print(json.dumps(build(args.snapshot, args.residue), indent=2))
        return 0
    if args.command == "parse":
        print(json.dumps(parse_cache(args.cache_dir, args.snapshot, args.merge), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
