#!/usr/bin/env python3
"""Cross-market brand collisions: DRAP-listed brands against the US FDA NDC directory.

A brand name that means one drug in Pakistan and another abroad is a look-alike hazard
(Lovenox: levofloxacin tablets in DRAP, enoxaparin internationally). This script finds such
names systematically. Nothing here is inferred from a trade name: both sides are printed
compositions, read through the same reviewed vocabulary and salt handling.

  extract   read the openFDA NDC bulk file and keep only the rows whose brand name is a
            formulary brand name (a few hundred KB; the bulk file itself is never kept)
  build     compare the two sides and write the collision table and the report

The FDA host is not reachable from every machine, so ``extract --download`` is run by the
manual GitHub Actions workflow (mode ``fda_ndc``).
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RUNTIME_FILE = REPO_ROOT / "src" / "rewards" / "data" / "pk_brands.json"
EXTRACT_FILE = REPO_ROOT / "data" / "formulary" / "fda_ndc_brand_matches.json.gz"

FDA_INDEX_URL = "https://api.fda.gov/download.json"
FDA_SOURCE_PAGE = "https://open.fda.gov/apis/drug/ndc/download/"
FDA_NDC_FALLBACK_FILE = "https://download.open.fda.gov/drug/ndc/drug-ndc-0001-of-0001.json.zip"
_FDA_HOSTS = ("https://api.fda.gov/", "https://download.open.fda.gov/")
USER_AGENT = "formulary-collision-audit/3.5 (python-urllib)"

_NAME_RX = re.compile(r"[^a-z0-9]+")
EXTRACT_FIELDS = ("brand_name", "brand_name_base", "generic_name", "labeler_name", "product_type",
                  "marketing_category", "dosage_form")


def name_key(text: str) -> str:
    """A product name reduced to lower-case words, as the formulary's brand keys are."""
    return _NAME_RX.sub(" ", str(text or "").lower()).strip()


def write_json_gz(path: Path, doc: dict) -> None:
    """Compact JSON, gzip with no timestamp, so the same content gives the same bytes."""
    raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0, compresslevel=9) as handle:
        handle.write(raw)
    path.write_bytes(buffer.getvalue())


def read_json_gz(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------------------
# extract
# ---------------------------------------------------------------------------
def _fda_get(url: str, target: Path | None = None, timeout: float = 120.0) -> bytes:
    if not url.startswith(_FDA_HOSTS):
        raise ValueError(f"refusing to fetch outside the FDA's own hosts: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    # https only and the host is checked above, so the scheme audit does not apply.
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
        if target is None:
            return response.read()
        with target.open("wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
    return b""


def download_ndc(workdir: Path) -> tuple[list[Path], dict]:
    """The NDC bulk files named by the FDA's own download index."""
    try:
        entry = json.loads(_fda_get(FDA_INDEX_URL))["results"]["drug"]["ndc"]
    except (OSError, KeyError, ValueError) as exc:
        print(f"download index not readable ({exc}); using the documented file name", flush=True)
        entry = {"partitions": [{"file": FDA_NDC_FALLBACK_FILE}]}
    files: list[Path] = []
    for number, part in enumerate(entry["partitions"], 1):
        target = workdir / f"ndc_{number:04d}.json.zip"
        print(f"downloading {part['file']} ({part.get('size_mb', '?')} MB)", flush=True)
        _fda_get(part["file"], target)
        files.append(target)
    return files, {"export_date": entry.get("export_date"), "total_records": entry.get("total_records"),
                   "files": [p["file"] for p in entry["partitions"]]}


def iter_ndc_records(path: Path):
    """Records of one bulk file: a .zip holding one JSON document, or the JSON itself."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                if member.lower().endswith(".json"):
                    with archive.open(member) as handle:
                        doc = json.load(handle)
                    yield doc.get("meta", {}), doc.get("results", [])
    else:
        doc = json.loads(path.read_text(encoding="utf-8"))
        yield doc.get("meta", {}), doc.get("results", [])


def extract(files: list[Path], brand_keys: frozenset[str], source: dict) -> dict:
    """Keep the NDC rows whose brand name, or brand name without its suffix, is a formulary brand."""
    rows: dict[tuple, dict] = {}
    total = 0
    last_updated = None
    for path in files:
        for meta, results in iter_ndc_records(path):
            last_updated = meta.get("last_updated", last_updated)
            for record in results:
                total += 1
                keys = {name_key(record.get("brand_name")), name_key(record.get("brand_name_base"))} & brand_keys
                if not keys:
                    continue
                # Ingredient names as printed; strengths are left out to keep the extract small.
                ingredients = [str(i.get("name", "")) for i in record.get("active_ingredients") or []]
                row = {field: record.get(field) for field in EXTRACT_FIELDS}
                row["route"] = sorted(record.get("route") or [])
                row["active_ingredients"] = ingredients
                row["matched_brands"] = sorted(keys)
                identity = (json.dumps(row, sort_keys=True),)
                seen = rows.get(identity)
                if seen is None:
                    rows[identity] = {**row, "product_ndc": record.get("product_ndc"), "products": 1,
                                      "finished": record.get("finished")}
                else:
                    seen["products"] += 1
    ordered = sorted(rows.values(), key=lambda r: (r["matched_brands"], str(r["brand_name"]), str(r["labeler_name"]),
                                                   str(r["product_ndc"])))
    return {
        "meta": {
            "source": "openfda_ndc",
            "source_name": "openFDA National Drug Code directory (US Food and Drug Administration)",
            "source_url": FDA_SOURCE_PAGE,
            "fda_last_updated": last_updated,
            "fda_export_date": source.get("export_date"),
            "fda_files": source.get("files", []),
            "fetched_at": source.get("fetched_at"),
            "ndc_records_read": total,
            "formulary_brand_names": len(brand_keys),
            "rows_kept": len(ordered),
            "brand_names_matched": len({k for r in ordered for k in r["matched_brands"]}),
        },
        "rows": ordered,
    }


def cmd_extract(args: argparse.Namespace) -> int:
    brand_keys = frozenset(json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))["brands"])
    fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with tempfile.TemporaryDirectory() as tmp:
        if args.download:
            files, source = download_ndc(Path(tmp))
        else:
            files, source = [Path(p) for p in args.ndc], {"files": [Path(p).name for p in args.ndc]}
        source["fetched_at"] = fetched_at
        doc = extract(files, brand_keys, source)
    write_json_gz(args.out, doc)
    print(json.dumps(doc["meta"], indent=1))
    print(f"wrote {args.out} ({args.out.stat().st_size:,} bytes)")
    return 0 if doc["meta"]["ndc_records_read"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_extract = sub.add_parser("extract", help="keep the NDC rows that share a name with a formulary brand")
    source = p_extract.add_mutually_exclusive_group(required=True)
    source.add_argument("--download", action="store_true", help="fetch the bulk file from the FDA")
    source.add_argument("--ndc", nargs="+", help="bulk file(s) already on disk (.json or .json.zip)")
    p_extract.add_argument("--out", type=Path, default=EXTRACT_FILE)
    p_extract.set_defaults(func=cmd_extract)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
