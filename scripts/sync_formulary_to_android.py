"""Compile src/rewards/data/pk_brands.json into the offline Android asset pk_brands.js.

The WebView loads the page from file:///android_asset/, where fetch() of a local
JSON file is blocked, so the formulary ships as a plain script that defines
PK_BRAND_DB before the page's own script runs.

    python scripts/sync_formulary_to_android.py          # write the asset
    python scripts/sync_formulary_to_android.py --check  # exit 1 if it is stale
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE = REPO_ROOT / "src" / "rewards" / "data" / "pk_brands.json"
TARGET = REPO_ROOT / "android" / "app" / "src" / "main" / "assets" / "pk_brands.js"

_HEADER = (
    "// GENERATED FILE - do not edit. Source: src/rewards/data/pk_brands.json\n"
    "// Regenerate with: python scripts/sync_formulary_to_android.py\n"
)
_FOOTER = (
    'if (typeof module !== "undefined" && module.exports) {\n'
    "  module.exports = { PK_BRAND_DB, PK_BASELINE_BRANDS, PK_FORMULARY_META, PK_BRAND_COLLISIONS };\n"
    "}\n"
)


def _compact(value) -> str:
    # ensure_ascii keeps the asset plain ASCII, so no encoding can change it on the way to the APK.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def render(source: Path = SOURCE) -> str:
    doc = json.loads(source.read_text(encoding="utf-8"))
    brands = doc["brands"]
    return (
        _HEADER
        + f"const PK_BRAND_DB = {_compact(brands)};\n"
        + f"const PK_BASELINE_BRANDS = {_compact(doc.get('baseline_brands', []))};\n"
        + f"const PK_FORMULARY_META = {_compact(doc.get('meta', {}))};\n"
        + f"const PK_BRAND_COLLISIONS = {_compact(doc.get('cross_market_collisions', {}))};\n"
        + _FOOTER
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="only verify that the asset is up to date")
    args = parser.parse_args(argv)
    wanted = render()
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != wanted:
            print(f"STALE: {TARGET.relative_to(REPO_ROOT)} does not match {SOURCE.relative_to(REPO_ROOT)}", file=sys.stderr)
            return 1
        print(f"OK: {TARGET.relative_to(REPO_ROOT)} is up to date ({len(wanted):,} bytes)")
        return 0
    TARGET.write_text(wanted, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(REPO_ROOT)} ({len(wanted):,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
