"""Clinical hygiene checks for the Pakistani formulary. Exit code 0 means every check passed.

    python scripts/validate_pk_formulary.py            # everything that needs no dev packages
    python scripts/validate_pk_formulary.py --rebuild  # also rebuild from the snapshot and compare

What is enforced

* the 190 physician-benchmarked brands are present and byte-for-byte unchanged;
* every added brand carries DRAP provenance, and re-reading its listed composition
  with the reviewed vocabulary gives exactly the generics in the runtime file;
* generics are canonical INNs: no salt residue, class markers consistent, FDC flag computed;
* no added brand is, or sits one typo from, an ordinary word, a molecule name, order
  vocabulary, or anything written in the locked datasets, tests and presets;
* no product name in the DRAP snapshot resolves to a wrong or unread composition;
* nothing quarantined is in the runtime file, and the Android asset matches it.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _path in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import pk_formulary_normalize as norm
import scrape_pk_formulary as scrape
import sync_formulary_to_android as sync

BRAND_FIELDS = {"generics", "manufacturer", "is_fdc", "category"}
MARKERS = {"nsaid", "penicillin"}


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.notes: list[str] = []
        self.passed = 0

    def check(self, ok: bool, message: str, examples=()) -> None:
        if ok:
            self.passed += 1
            return
        shown = ", ".join(str(e) for e in list(examples)[:8])
        self.failures.append(f"{message}{': ' + shown if shown else ''}")

    def note(self, message: str) -> None:
        self.notes.append(message)


def validate(rebuild: bool = False, runtime_path: Path = scrape.RUNTIME_FILE) -> Report:
    from src.rewards.pk_brands import (
        BrandIndex,
        _normalize_for_match,
        static_protected_phrases,
    )

    report = Report()
    runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
    brands: dict[str, dict] = runtime["brands"]
    baseline_doc = json.loads(scrape.BASELINE_FILE.read_text(encoding="utf-8"))["brands"]
    vocab = norm.load_vocabulary()
    stopwords = norm.load_stopwords()
    provenance = scrape.read_json_gz(scrape.PROVENANCE_FILE) if scrape.PROVENANCE_FILE.exists() else None
    quarantine = scrape.read_json_gz(scrape.QUARANTINE_FILE) if scrape.QUARANTINE_FILE.exists() else None
    added = {k: v for k, v in brands.items() if k not in baseline_doc}

    # -- shape -----------------------------------------------------------------
    report.check(list(brands) == sorted(brands), "brand keys are not sorted")
    report.check(runtime.get("baseline_brands") == sorted(baseline_doc), "baseline_brands list differs from the frozen baseline")
    bad_shape = [k for k, v in brands.items() if set(v) != BRAND_FIELDS]
    report.check(not bad_shape, "brands with missing or extra fields", bad_shape)
    meta = runtime.get("meta", {})
    report.check(meta.get("brands") == len(brands), "meta.brands does not match the number of brands")
    report.check(meta.get("fdc") == sum(1 for v in brands.values() if v["is_fdc"]), "meta.fdc does not match the FDC count")

    # -- baseline preserved ----------------------------------------------------
    missing = [k for k in baseline_doc if k not in brands]
    changed = [k for k in baseline_doc if k in brands and brands[k] != baseline_doc[k]]
    report.check(len(baseline_doc) == 190, "the frozen baseline does not hold 190 brands")
    report.check(not missing, "baseline brands missing", missing)
    report.check(not changed, "baseline brands changed", changed)

    # -- generics --------------------------------------------------------------
    known = vocab.molecules
    unknown = sorted({g for v in added.values() for g in v["generics"] if g not in known and g not in MARKERS})
    report.check(not unknown, "generics that are not canonical vocabulary molecules", unknown)
    salt_words = vocab.salts - {"base", "salt"}
    residue = []
    for key, value in added.items():
        for generic in value["generics"]:
            words = generic.split(" ")
            if generic != generic.lower().strip() or (len(words) > 1 and words[-1] in salt_words and generic not in known):
                residue.append(f"{key}:{generic}")
            if generic in salt_words and generic not in known:
                residue.append(f"{key}:{generic}")
    report.check(not residue, "salt residue or non-canonical spelling in generics", residue)
    wrong_fdc = [k for k, v in added.items() if v["is_fdc"] != norm.is_fdc(v["generics"])]
    report.check(not wrong_fdc, "is_fdc does not follow the molecule count", wrong_fdc)
    no_marker = [k for k, v in added.items()
                 if any(g in vocab.penicillins for g in v["generics"]) != ("penicillin" in v["generics"])]
    report.check(not no_marker, "penicillin class marker missing or misplaced", no_marker)
    unsorted_generics = [k for k, v in added.items()
                         if [g for g in v["generics"] if g not in MARKERS] != sorted(g for g in v["generics"] if g not in MARKERS)]
    report.check(not unsorted_generics, "generics are not in canonical order", unsorted_generics)
    from src.rewards.clinical_safety_v2 import DRUG_CLASSES
    class_marker_gap = sorted(m for m in vocab.penicillins if m not in DRUG_CLASSES["penicillin_beta_lactam"])
    report.check(not class_marker_gap, "penicillins in the vocabulary but not in DRUG_CLASSES", class_marker_gap)

    # -- cross-market name collisions --------------------------------------------
    import audit_cross_market_collisions as audit

    reviewed = norm.load_reviewed_collisions()
    collisions = runtime.get("cross_market_collisions", {})
    if provenance is not None:
        table, found = norm.build_collisions(brands, baseline_doc, provenance["brands"],
                                             {k: v for k, v in provenance["baseline"].items() if v.get("drap_generics")}, vocab)
        report.check(collisions == table, "the runtime collision table differs from the audit of DRAP against the FDA data")
        report.check(audit.REPORT_FILE.exists()
                     and audit.REPORT_FILE.read_text(encoding="utf-8") == audit.render_report(found, table) + "\n",
                     "docs/cross_market_brand_collisions.md is not what the audit writes")
        report.note(f"cross-market audit: {found['meta']['brand_names_in_ndc']} brand names in the FDA data, "
                    f"{found['meta']['agree']} agree, {found['meta']['tier_1']} Tier 1 and {found['meta']['tier_2']} Tier 2 collisions, "
                    f"{found['meta']['not_comparable']} not comparable")
    report.check(set(reviewed) <= set(collisions), "a reviewed collision decision is not borne out by the audit",
                 sorted(set(reviewed) - set(collisions)))
    benchmarked = sorted(k for k, v in collisions.items() if v["default_reading"] == "international")
    listed = sorted(k for k, v in collisions.items() if v["default_reading"] == "pakistan")
    report.check(all(k in baseline_doc and brands.get(k) == baseline_doc[k] for k in benchmarked),
                 "a collision brand defaults to its international reading without being benchmarked as that drug", benchmarked)
    report.check(all(k not in baseline_doc and brands.get(k, {}).get("generics") == collisions[k]["pakistan"]["generics"]
                     for k in listed),
                 "a collision brand does not resolve to the composition DRAP lists", listed)
    switching = sorted(k for k, v in collisions.items() if "route" in v["pakistan"] or "route" in v["international"])
    report.check(all(reviewed.get(k, {}).get("switch_route") for k in switching),
                 "a collision brand switches reading by route without a reviewed decision", switching)
    both = sorted(k for k, v in collisions.items() if v.get("hazard_rules"))
    report.check(all(collisions[k]["hazard_rules"] == "both" and reviewed.get(k, {}).get("hazard_rules") == "both"
                     and collisions[k]["international"]["generics"] for k in both),
                 "a collision brand applies both readings' hazard rules without a reviewed decision", both)
    report.check(all(str(v.get("caution", "")).strip() and v.get("tier") in (1, 2) for v in collisions.values()),
                 "a collision entry has no caution text or tier")

    # -- names -----------------------------------------------------------------
    index = BrandIndex(brands)                      # raises on duplicate or malformed keys
    protected = BrandIndex(baseline_doc).protected_words() | frozenset(
        w for phrase in static_protected_phrases() for w in _normalize_for_match(phrase).split(" ")
    )
    try:
        english = norm.EnglishWords()
    except ImportError:
        english = None
        report.note("english-words / wordfreq are not installed: the general-dictionary part of the name "
                    "check was skipped (the stopword list, order vocabulary and shipped-text checks still ran)")
    baseline_norm = {_normalize_for_match(k): k for k in baseline_doc}

    def is_baseline_variant(key: str) -> bool:
        # "cresar am" beside the benchmarked "cresar": kept so that the longer order is not read
        # as the shorter brand; see build_formulary.
        words = key.split(" ")
        for size in range(len(words) - 1, 0, -1):
            prefix = " ".join(words[:size])
            if prefix in baseline_norm:
                return norm.molecules_of(baseline_doc[baseline_norm[prefix]]["generics"]) != norm.molecules_of(added[key]["generics"])
        return False

    variants = {k for k in added if is_baseline_variant(k)}
    if variants:
        report.note(f"{len(variants)} added brands are longer forms of a benchmarked brand with other molecules "
                    f"(for example {', '.join(sorted(variants)[:4])})")
    bad_names = {k: reason for k in added
                 if (reason := norm.name_exclusion_reason(k, vocab, protected, stopwords, english))
                 and not (k in variants and "ordinary" in reason)}
    report.check(not bad_names, "added brands that fail the name collision filter",
                 [f"{k} ({r})" for k, r in bad_names.items()])
    if quarantine is not None:
        leaked = sorted({item["name"] for item in quarantine["items"]} & set(added))
        report.check(not leaked, "quarantined names present in the runtime formulary", leaked)

    # -- provenance ------------------------------------------------------------
    if provenance is None:
        report.check(not added, "provenance file is missing although brands were added")
    else:
        entries = provenance["brands"]
        report.check(set(entries) == set(added), "provenance does not cover exactly the added brands",
                     sorted(set(entries) ^ set(added)))
        incomplete, mismatch = [], []
        for key, entry in entries.items():
            if not (entry.get("source") and str(entry.get("source_url", "")).startswith("https://e.dra.gov.pk/")
                    and entry.get("scraped_at") and entry.get("reg_numbers") and entry.get("composition_as_listed")):
                incomplete.append(key)
                continue
            parsed = norm.parse_composition(entry["composition_as_listed"], vocab, entry.get("listed_under", ""))
            if key in added and (not parsed.ok or parsed.generics != added[key]["generics"]):
                mismatch.append(key)
        report.check(not incomplete, "provenance entries without source, URL, time, registration or composition", incomplete)
        report.check(not mismatch, "listed composition does not re-read to the runtime generics", mismatch)
        differs = [k for k, v in provenance.get("baseline", {}).items() if v.get("drap_check") == "differs"]
        if differs:
            report.note(f"{len(differs)} baseline brands differ from their DRAP listing (kept as benchmarked; "
                        f"see the expansion report): {', '.join(differs[:10])}")

    # -- nothing shipped may match a new brand ---------------------------------
    corpus = norm.collect_corpus_lines()
    clinical = set(norm.collect_corpus_lines(include_src=False))
    exact_hits, near_hits = {}, {}
    seen: set[str] = set()
    for line in corpus:
        text = _normalize_for_match(line)
        if text in seen:
            continue
        seen.add(text)
        spans = index.exact_spans(text)
        for _s, _e, brand in spans:
            if brand in added and (brand not in variants or line in clinical):
                exact_hits.setdefault(brand, line[:70])
        for miss in index.scan_near_miss(text, tuple((s, e) for s, e, _b in spans)):
            if index.norm_brands.get(_normalize_for_match(miss["closest_brand"]), miss["closest_brand"]) in added:
                near_hits.setdefault(miss["closest_brand"], miss["text"])
    report.check(not exact_hits, "added brands that match shipped clinical text", [f"{k} <- {v}" for k, v in exact_hits.items()])
    report.check(not near_hits, "added brands that near-match shipped clinical text", [f"{k} <- {v}" for k, v in near_hits.items()])
    guard = set(stopwords) | set(protected) | set(vocab.variants)
    if english is not None:
        guard |= english.near_guard_words()
    close = {}
    for word in guard:
        if len(word.replace(" ", "")) < 5 or word in index.norm_brands:
            continue
        for _d, norm_brand in index.brands_within_budget(word):
            if index.norm_brands[norm_brand] in added:
                close.setdefault(index.norm_brands[norm_brand], word)
    report.check(not close, "added brands within a typo of an ordinary word", [f"{k} ~ {v}" for k, v in close.items()])

    # -- no listed product resolves wrongly ------------------------------------
    if scrape.DEFAULT_SNAPSHOT.exists():
        header, records = scrape.load_snapshot(scrape.DEFAULT_SNAPSHOT)
        verdicts: dict[str, set] = {}
        for record in records:
            name = norm.parse_product_name(record["product_name"], vocab)
            if not name.full_key:
                continue
            parsed = norm.parse_composition(record["composition"], vocab, record["product_name"])
            verdicts.setdefault(name.full_key, set()).add(tuple(parsed.generics) if parsed.ok else None)
        wrong = []
        for name, seen_compositions in verdicts.items():
            spans = index.exact_spans(name)
            matched_new = [b for _s, _e, b in spans if b in added]
            if not matched_new:
                continue
            got = norm.molecules_of(g for _s, _e, b in spans for g in brands[b]["generics"])
            expected = next(iter(seen_compositions)) if len(seen_compositions) == 1 else None
            if expected is None or got != norm.molecules_of(expected):
                wrong.append(f"{name} -> {'+'.join(matched_new)}")
        report.check(not wrong, "DRAP product names that would resolve to a wrong or unread composition", wrong)
        report.note(f"snapshot: {header.get('records'):,} rows from {header.get('pages_in_snapshot'):,} pages, "
                    f"scraped {header.get('scraped_at')}")
        if rebuild:
            if english is None:
                report.check(False, "--rebuild needs english-words and wordfreq")
            else:
                result = norm.build_formulary(header, records, vocab, baseline_doc, stopwords, english, corpus,
                                              clinical_lines=norm.collect_corpus_lines(include_src=False))
                report.check(result.runtime == runtime, "rebuilding from the snapshot gives a different formulary")
    else:
        report.note("no snapshot file: the product-name resolution check and --rebuild were skipped")

    # -- Android asset ---------------------------------------------------------
    current = sync.TARGET.read_text(encoding="utf-8") if sync.TARGET.exists() else ""
    report.check(current == sync.render(runtime_path), "android pk_brands.js is not in sync with pk_brands.json")

    molecules = {g for v in brands.values() for g in v["generics"] if g not in MARKERS}
    report.note(f"{len(brands):,} brands ({len(added):,} added to the 190 baseline), "
                f"{sum(1 for v in brands.values() if v['is_fdc']):,} FDCs, {len(molecules):,} molecules, "
                f"{len({v['manufacturer'] for v in brands.values()}):,} manufacturers")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="rebuild from the snapshot and require an identical result")
    args = parser.parse_args(argv)
    report = validate(rebuild=args.rebuild)
    for note in report.notes:
        print(f"note: {note}")
    for failure in report.failures:
        print("FAIL: " + re.sub(r"\s+", " ", failure), file=sys.stderr)
    print(f"{report.passed} checks passed, {len(report.failures)} failed")
    return 1 if report.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
