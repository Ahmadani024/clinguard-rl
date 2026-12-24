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
for _path in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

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


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------
REVIEWED_FILE = REPO_ROOT / "data" / "formulary" / "cross_market_collisions.json"
FDA_NAMES_FILE = REPO_ROOT / "data" / "formulary" / "fda_substance_names.json"
PROVENANCE_FILE = REPO_ROOT / "data" / "formulary" / "pk_brands_provenance.json.gz"
REPORT_FILE = REPO_ROOT / "docs" / "cross_market_brand_collisions.md"
HOMEOPATHIC = "UNAPPROVED HOMEOPATHIC"
# Drugs the rule engine names directly, beside the classes in DRUG_CLASSES.
_NAMED_HAZARD_DRUGS = frozenset({"digoxin", "misoprostol", "potassium chloride"})
CAUTION_TEMPLATE = ("Cross-market brand collision: {brand} is {pakistan} ({maker}) in Pakistan DRAP and "
                    "{abroad} ({labeler}) in the US FDA NDC directory \u2014 confirm generic name.")


def hazard_molecules() -> dict[str, str]:
    """Molecule -> the ClinGuard hazard class that names it."""
    from src.rewards.clinical_safety_v2 import DRUG_CLASSES

    found: dict[str, str] = {}
    for label, members in DRUG_CLASSES.items():
        for molecule in members:
            found.setdefault(molecule, label)
    for molecule in _NAMED_HAZARD_DRUGS:
        found.setdefault(molecule, "named in a hazard rule")
    return found


def load_fda_names(path: Path = FDA_NAMES_FILE) -> tuple[dict[str, tuple[str, ...]], frozenset[str]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    same_as = {name_key(k): tuple(v) for k, v in doc.get("same_as", {}).items()}
    return same_as, frozenset(name_key(n) for n in doc.get("outside_vocabulary", []))


def read_fda_names(names: list[str], vocab, same_as: dict, outside: frozenset[str]) -> tuple[str, ...] | None:
    """Canonical molecules of FDA ingredient names, or None when any name cannot be read."""
    import pk_formulary_normalize as norm

    molecules: set[str] = set()
    for name in names:
        parsed = norm.parse_composition(name, vocab)
        key = name_key(name)
        if parsed.ok and parsed.molecules:
            molecules.update(parsed.molecules)
        elif key in same_as:
            molecules.update(same_as[key])
        elif key in outside:
            molecules.add(key)
        else:
            return None
    return tuple(sorted(molecules)) if molecules else None


def read_fda_row(row: dict, vocab, same_as: dict, outside: frozenset[str]) -> dict:
    """One NDC row as: read (with molecules), homeopathic, or unread."""
    if row.get("marketing_category") == HOMEOPATHIC:
        return {"kind": "homeopathic", "molecules": None, "via": "marketing_category"}
    names = [n for n in row.get("active_ingredients") or [] if n]
    if names:
        molecules = read_fda_names(names, vocab, same_as, outside)
        return {"kind": "read" if molecules else "unread", "molecules": molecules, "via": "active_ingredients"}
    # A kit lists no ingredient of its own; the FDA's generic name line is the printed composition.
    generic = str(row.get("generic_name") or "")
    molecules = read_fda_names([generic], vocab, same_as, outside) if generic else None
    return {"kind": "read" if molecules else "unread", "molecules": molecules, "via": "generic_name"}


def _label(molecules) -> str:
    return " + ".join(m.title() for m in molecules)


def audit(brands: dict[str, dict], pakistan_side: dict[str, dict], extract_doc: dict, vocab,
          names_file: Path = FDA_NAMES_FILE) -> dict:
    """Compare every formulary brand name found in the NDC extract with its Pakistani composition.

    ``pakistan_side[brand]`` gives the Pakistani listing to compare: ``generics`` (DRAP's, or
    the benchmarked ones where DRAP does not list the name), ``maker``, ``reg_numbers``,
    ``product`` and ``listing`` ("DRAP" or "benchmarked").
    """
    import pk_formulary_normalize as norm

    same_as, outside = load_fda_names(names_file)
    hazards = hazard_molecules()
    by_brand: dict[str, list[dict]] = {}
    for row in extract_doc.get("rows", []):
        for brand in row.get("matched_brands", []):
            if brand in brands:
                by_brand.setdefault(brand, []).append(row)

    agree: list[str] = []
    collisions: dict[str, dict] = {}
    not_comparable: dict[str, dict] = {}
    for brand in sorted(by_brand):
        side = pakistan_side[brand]
        ours = tuple(sorted(norm.molecules_of(side["generics"])))
        groups: dict[tuple, dict] = {}
        homeopathic: list[dict] = []
        unread: list[dict] = []
        for row in by_brand[brand]:
            reading = read_fda_row(row, vocab, same_as, outside)
            if reading["kind"] == "homeopathic":
                homeopathic.append(row)
            elif reading["kind"] == "unread":
                unread.append(row)
            else:
                group = groups.setdefault(reading["molecules"], {"rows": [], "products": 0, "via": set()})
                group["rows"].append(row)
                group["products"] += int(row.get("products") or 1)
                group["via"].add(reading["via"])
        if ours in groups:
            agree.append(brand)
            continue
        if not groups and not homeopathic:
            not_comparable[brand] = {
                "pakistan": list(ours),
                "fda_names_unread": sorted({n for r in unread for n in (r.get("active_ingredients") or [r.get("generic_name")])}),
            }
            continue

        abroad: list[dict] = []
        for molecules, group in sorted(groups.items(), key=lambda kv: (-kv[1]["products"], kv[0])):
            row = _primary_row(group["rows"], brand)
            abroad.append({
                "generics": list(molecules),
                "label": _label(molecules),
                "ingredients_as_listed": list(row.get("active_ingredients") or []) or [str(row.get("generic_name"))],
                "read_from": min(group["via"]),
                "brand_name": row.get("brand_name"),
                "labeler": row.get("labeler_name"),
                "product_ndc": row.get("product_ndc"),
                "product_type": row.get("product_type"),
                "marketing_category": row.get("marketing_category"),
                "dosage_form": row.get("dosage_form"),
                "route": list(row.get("route") or []),
                "products": group["products"],
            })
        if homeopathic:
            row = _primary_row(homeopathic, brand)
            abroad.append({
                "generics": None,
                "label": "a homeopathic product",
                "ingredients_as_listed": list(row.get("active_ingredients") or []),
                "read_from": "marketing_category",
                "brand_name": row.get("brand_name"),
                "labeler": row.get("labeler_name"),
                "product_ndc": row.get("product_ndc"),
                "product_type": row.get("product_type"),
                "marketing_category": row.get("marketing_category"),
                "dosage_form": row.get("dosage_form"),
                "route": list(row.get("route") or []),
                "products": sum(int(r.get("products") or 1) for r in homeopathic),
            })
        fda_molecules = {m for item in abroad for m in item["generics"] or []}
        hazard_hits = sorted((m, hazards[m], "Pakistan") for m in ours if m in hazards) + sorted(
            (m, hazards[m], "FDA") for m in fda_molecules if m in hazards)
        collisions[brand] = {
            "tier": 1 if hazard_hits else 2,
            "hazard_class_molecules": [{"molecule": m, "class": c, "side": s} for m, c, s in hazard_hits],
            "overlap": sorted(set(ours) & fda_molecules),
            "pakistan": {**side, "generics": list(side["generics"]), "label": _label(ours)},
            "fda": abroad,
        }
    return {
        "meta": {
            **{k: extract_doc.get("meta", {}).get(k) for k in ("source_name", "source_url", "fda_last_updated",
                                                               "fetched_at", "ndc_records_read")},
            "brands_audited": len(brands),
            "brand_names_in_ndc": len(by_brand),
            "agree": len(agree),
            "collisions": len(collisions),
            "tier_1": sum(1 for c in collisions.values() if c["tier"] == 1),
            "tier_2": sum(1 for c in collisions.values() if c["tier"] == 2),
            "not_comparable": len(not_comparable),
        },
        "agree": agree,
        "collisions": collisions,
        "not_comparable": not_comparable,
    }


def _primary_row(rows: list[dict], brand: str) -> dict:
    """The FDA row that stands for a group: the exact name before a suffixed one, then the most products."""
    exact = [r for r in rows if name_key(r.get("brand_name")) == brand] or rows
    return max(exact, key=lambda r: (int(r.get("products") or 1), str(r.get("labeler_name")), str(r.get("product_ndc"))))


def caution_for(brand: str, found: dict) -> str:
    """The caution line, built only from the two registers' own strings."""
    readable = [item for item in found["fda"] if item["generics"]]
    first = (readable or found["fda"])[0]
    abroad = " or ".join(item["label"] for item in (readable[:2] or found["fda"][:1]))
    return CAUTION_TEMPLATE.format(brand=brand.title(), pakistan=found["pakistan"]["label"],
                                   maker=found["pakistan"]["maker"], abroad=abroad, labeler=first["labeler"])


def collision_table(found_all: dict[str, dict], reviewed: dict[str, dict], brands: dict[str, dict], vocab) -> dict[str, dict]:
    """The runtime caution table: every audited collision, with the hand-reviewed entries on top.

    A reviewed entry may set the default reading, a route that switches to the other
    reading, the caution wording, and the Pakistani listing of a benchmarked brand. Whatever
    it states about either register must agree with the audit.
    """
    import pk_formulary_normalize as norm

    table: dict[str, dict] = {}
    for brand in sorted(set(found_all) | set(reviewed)):
        if brand not in brands:
            continue
        found = found_all.get(brand)
        review = reviewed.get(brand, {})
        if found is None:
            # A decision the two registers do not bear out (as in a partial snapshot) gives no
            # caution. The validator fails a real build in which a reviewed name is missing here.
            continue
        readable = [item for item in found["fda"] if item["generics"]]
        local = found["pakistan"]
        entry: dict = {
            "default_reading": review.get("default_reading", "pakistan"),
            "tier": found["tier"],
            "caution": review.get("caution") or caution_for(brand, found),
            "pakistan": {
                "generics": list(local["generics"]),
                "manufacturer": local["maker"],
                "is_fdc": norm.is_fdc(list(local["generics"])),
                "category": norm.category_for(list(local["generics"]), vocab),
            },
            "international": {"label": (readable or found["fda"])[0]["label"], "manufacturer": (readable or found["fda"])[0]["labeler"]},
        }
        entry["international"]["generics"] = list(readable[0]["generics"]) if readable else []
        if "pakistan" in review:           # a benchmarked brand: the reviewed DRAP listing, checked against DRAP
            stated = review["pakistan"]
            if norm.molecules_of(stated["generics"]) != norm.molecules_of(local["generics"]):
                raise ValueError(f"reviewed collision {brand!r} does not match the DRAP listing {local['generics']}")
            entry["pakistan"].update({k: stated[k] for k in ("manufacturer", "is_fdc", "category") if k in stated})
        if ("international" in review and readable
                and norm.molecules_of(review["international"]["generics"]) != norm.molecules_of(readable[0]["generics"])):
            raise ValueError(f"reviewed collision {brand!r} does not match the FDA listing {readable[0]['generics']}")
        if entry["default_reading"] == "international":
            if not readable or norm.molecules_of(brands[brand]["generics"]) != norm.molecules_of(readable[0]["generics"]):
                raise ValueError(f"collision {brand!r}: only a brand benchmarked as its international drug may default to it")
        elif norm.molecules_of(brands[brand]["generics"]) != norm.molecules_of(local["generics"]):
            raise ValueError(f"collision {brand!r}: the formulary entry is not the DRAP listing")
        route = review.get("switch_route")
        if route:
            other = "pakistan" if entry["default_reading"] == "international" else "international"
            if route not in ("oral", "inhaled") or "generics" not in entry[other]:
                raise ValueError(f"reviewed collision {brand!r}: no valid reading to switch to")
            # Only a reading an order can switch to needs what the resolver returns for a brand.
            entry[other].update(route=route, is_fdc=norm.is_fdc(entry[other]["generics"]),
                                category=entry[other].get("category") or norm.category_for(entry[other]["generics"], vocab))
        if review.get("hazard_rules") == "both":
            # A reviewed decision: the hazard rules see the molecules of both readings.
            if not entry["international"]["generics"]:
                raise ValueError(f"reviewed collision {brand!r}: no FDA molecules to apply hazard rules to")
            entry["hazard_rules"] = "both"
        table[brand] = entry
    return table


def _cell(text) -> str:
    return str(text).replace("|", "/").replace("\n", " ").strip()


def _fda_cell(found: dict) -> tuple[str, str]:
    printed, source = [], []
    for item in found["fda"]:
        names = item["ingredients_as_listed"]
        shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
        if item["generics"] is None:
            shown = f"homeopathic product: {shown}"
        elif item["read_from"] == "generic_name":
            shown += " (from the generic name line; the product is a kit)"
        printed.append(shown)
        source.append(f"{item['brand_name']}, {item['labeler']}, NDC {item['product_ndc']}")
    return "; ".join(printed), "; ".join(source)


def render_report(result: dict, table: dict[str, dict]) -> str:
    """docs/cross_market_brand_collisions.md, written only from the two registers' own strings."""
    meta = result["meta"]
    collisions = result["collisions"]
    lines = [
        "# Cross-market brand collisions: DRAP against the US FDA NDC directory",
        "",
        "Generated by `scripts/audit_cross_market_collisions.py`. Do not edit by hand.",
        "",
        "A brand name that is one drug in Pakistan and another abroad is a look-alike hazard. This",
        "audit compares every brand name in the formulary with the products of the same name in the",
        "FDA's National Drug Code directory. Both sides are printed compositions read through the same",
        "reviewed vocabulary and salt handling, so a different salt of the same drug is not a mismatch.",
        "Nothing is inferred from a trade name.",
        "",
        "## Sources",
        "",
        "- Pakistan: DRAP PharmaPrice Index, as recorded in `data/formulary/pk_brands_provenance.json.gz`.",
        (f"- United States: {meta.get('source_name')}, <{meta.get('source_url')}>, FDA data dated "
         f"{meta.get('fda_last_updated')}, read {meta.get('fetched_at')}: {meta.get('ndc_records_read'):,} product records."),
        "  The bulk file is not kept. `data/formulary/fda_ndc_brand_matches.json.gz` holds the rows whose",
        "  brand name is a formulary brand name.",
        "",
        "## Counts",
        "",
        "| | |",
        "|---|---|",
        f"| Formulary brands audited | {meta['brands_audited']:,} |",
        f"| Brand names that also appear in the FDA directory | {meta['brand_names_in_ndc']:,} |",
        f"| Same molecules on both sides | {meta['agree']:,} |",
        f"| **Collisions, Tier 1** (a ClinGuard hazard-class molecule on either side) | **{meta['tier_1']:,}** |",
        f"| **Collisions, Tier 2** (other molecule mismatches) | **{meta['tier_2']:,}** |",
        f"| In the FDA directory but not comparable | {meta['not_comparable']:,} |",
        f"| Not in the FDA directory, so not judged | {meta['brands_audited'] - meta['brand_names_in_ndc']:,} |",
        "",
        "A name counts as agreeing when any FDA product of that name holds the same molecules as the",
        "Pakistani listing. Every collision below shows a caution whenever the name is entered, in Python,",
        "Streamlit and the Android app, and resolves to the reading in the last column.",
        "",
    ]
    for tier, title, blurb in (
        (1, "Tier 1: high-risk safety collisions",
         "Either side holds a molecule in a ClinGuard hazard class. The default reading needs clinical sign-off."),
        (2, "Tier 2: other active-ingredient collisions", "The molecules differ and none is in a ClinGuard hazard class."),
    ):
        chosen = [b for b in sorted(collisions) if collisions[b]["tier"] == tier]
        lines += [f"## {title} ({len(chosen)})", "", blurb, ""]
        if not chosen:
            lines += ["None.", ""]
            continue
        lines += ["| Brand | Pakistan: composition, maker, registration | US FDA: ingredients as printed | US FDA: product, labeler, NDC | Hazard-class molecule | Resolves to |",
                  "|---|---|---|---|---|---|"]
        for brand in chosen:
            found = collisions[brand]
            local = found["pakistan"]
            entry = table.get(brand, {})
            printed, source = _fda_cell(found)
            pakistan = f"{local['label']}; {local['maker']}"
            if local.get("reg_numbers"):
                pakistan += "; DRAP " + ", ".join(local["reg_numbers"])
            if local.get("composition_as_listed"):
                pakistan += f"; printed as \"{local['composition_as_listed']}\""
            hazard = ", ".join(f"{h['molecule']} ({h['class']}, {h['side']} side)" for h in found["hazard_class_molecules"]) or "none"
            default = entry.get("default_reading", "pakistan")
            resolves = _label([g for g in entry[default]["generics"] if g not in ("nsaid", "penicillin")]) if entry else local["label"]
            resolves += " (DRAP listing)" if default == "pakistan" else " (benchmarked international reading)"
            other = "international" if default == "pakistan" else "pakistan"
            if entry and entry.get(other, {}).get("route"):
                resolves += f"; an {entry[other]['route']} order reads as {_label(entry[other]['generics'])}"
            if entry.get("hazard_rules") == "both":
                resolves += f"; the hazard rules for {_label(entry[other]['generics'])} are applied as well"
            if found["overlap"]:
                resolves += f". Shared molecule: {', '.join(found['overlap'])}"
            lines.append("| " + " | ".join(_cell(c) for c in (brand.title(), pakistan, printed, source, hazard, resolves)) + " |")
        lines.append("")
    lines += ["## Caution text shown for each collision", ""]
    for brand in sorted(table):
        lines.append(f"- **{brand.title()}:** {table[brand]['caution']}")
    lines += ["", "## In the FDA directory but not comparable", ""]
    if result["not_comparable"]:
        lines += ["The FDA prints an ingredient name the reviewed vocabulary cannot read, so no verdict is given.", ""]
        for brand, item in sorted(result["not_comparable"].items()):
            lines.append(f"- **{brand.title()}:** Pakistan {_label(item['pakistan'])}; FDA names not read: {', '.join(item['fda_names_unread'])}")
    else:
        lines.append("None.")
    lines += [
        "",
        "## What this audit cannot see",
        "",
        "- The NDC directory lists products marketed in the United States only. A name that collides with a",
        "  brand sold in Europe, the Gulf, India or elsewhere, but not in the US, is not found.",
        f"- {meta['brands_audited'] - meta['brand_names_in_ndc']:,} formulary names are not in the directory at all. That is the expected result",
        "  for a local brand and says nothing about other markets.",
        "- Only exact names are compared: the FDA brand name, or the FDA brand name without its suffix,",
        "  against the formulary name. Look-alike spellings are not compared.",
        "- Products withdrawn from the US market are no longer in the directory.",
        "- A benchmarked brand that DRAP does not list is compared by its benchmarked composition.",
        "- FDA ingredient names outside the vocabulary are read only through the reviewed list in",
        "  `data/formulary/fda_substance_names.json`.",
        "",
        "Not for clinical use without physician review.",
    ]
    return "\n".join(lines)


def cmd_report(args: argparse.Namespace) -> int:
    import pk_formulary_normalize as norm

    runtime = json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
    provenance = read_json_gz(PROVENANCE_FILE)
    baseline = {k: runtime["brands"][k] for k in runtime["baseline_brands"]}
    table, found = norm.build_collisions(runtime["brands"], baseline, provenance["brands"],
                                         {k: v for k, v in provenance["baseline"].items() if v.get("drap_generics")},
                                         norm.load_vocabulary())
    text = render_report(found, table) + "\n"
    if args.check:
        same = REPORT_FILE.exists() and REPORT_FILE.read_text(encoding="utf-8") == text and runtime.get("cross_market_collisions") == table
        print("OK: report and runtime table match the audit" if same else "STALE: run the formulary build again")
        return 0 if same else 1
    REPORT_FILE.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(found["meta"], indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_extract = sub.add_parser("extract", help="keep the NDC rows that share a name with a formulary brand")
    source = p_extract.add_mutually_exclusive_group(required=True)
    source.add_argument("--download", action="store_true", help="fetch the bulk file from the FDA")
    source.add_argument("--ndc", nargs="+", help="bulk file(s) already on disk (.json or .json.zip)")
    p_extract.add_argument("--out", type=Path, default=EXTRACT_FILE)
    p_extract.set_defaults(func=cmd_extract)
    p_report = sub.add_parser("report", help="write docs/cross_market_brand_collisions.md from the committed data")
    p_report.add_argument("--check", action="store_true", help="only say whether the report and the runtime table are current")
    p_report.set_defaults(func=cmd_report)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
