"""v3.5: the formulary grown from the 190 benchmarked brands to the DRAP-listed market.

What must hold, and is checked here:

* the 190 physician-benchmarked brands are still there, unchanged;
* every added brand came from a scraped DRAP composition line, reads back to the
  same generics, and carries its provenance;
* generics are canonical INNs (no salt residue), class markers are consistent;
* no added brand collides with ordinary words, order vocabulary, or anything in the
  locked datasets and presets, exactly or by one typo;
* Python and the Android page hold the same formulary and resolve the same text the
  same way, exact matches and near misses alike;
* a single-order audit stays fast, and the Android asset is in step with the data file.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import statistics
import sys
import time
from pathlib import Path

import pytest

from src.inference import clinguard_runtime as rt
from src.rewards import pk_brands
from src.rewards.clinical_safety_v2 import DRUG_CLASSES
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4
from src.rewards.pk_brands import (
    PK_BASELINE_BRANDS,
    PK_BRAND_DB,
    PK_BRAND_MAP,
    formulary_counts,
    resolve_pakistani_brands,
)
from src.rewards.rule_scope import IDENTITY_ONLY_TEXT

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import audit_cross_market_collisions as fda_audit
import pk_formulary_normalize as norm
import scrape_pk_formulary as scrape
import sync_formulary_to_android as sync
import validate_pk_formulary as validator

BASELINE = json.loads((REPO / "data" / "formulary" / "pk_brands_baseline_190.json").read_text(encoding="utf-8"))["brands"]
PROVENANCE = scrape.read_json_gz(scrape.PROVENANCE_FILE)
ADDED = {k: v for k, v in PK_BRAND_DB.items() if k not in PK_BASELINE_BRANDS}
VOCAB = norm.load_vocabulary()
FIXTURES = REPO / "tests" / "fixtures" / "drap_price_index"
MARKERS = {"nsaid", "penicillin"}
SEED = 35

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


# --------------------------------------------------------------------------
# The 190 benchmarked brands
# --------------------------------------------------------------------------
def test_all_190_baseline_brands_are_present_and_unchanged():
    assert len(BASELINE) == 190
    assert set(PK_BASELINE_BRANDS) == set(BASELINE)
    for brand, meta in BASELINE.items():
        assert PK_BRAND_DB[brand] == meta, brand
        assert PK_BRAND_MAP[brand] == meta["generics"]
    assert sum(1 for b in BASELINE.values() if b["is_fdc"]) == 66


def test_the_public_api_is_still_there():
    for name in ("PK_BRAND_DB", "PK_BRAND_MAP", "resolve_pakistani_brands", "find_near_miss_brands", "_normalize_for_match"):
        assert hasattr(pk_brands, name), name
    result = resolve_pakistani_brands("Tab. Galvecta Plus 50/1000 mg PO BD")
    assert set(result) == {"original_text", "expanded_text", "detected_brands", "resolved_generics",
                           "near_miss_brands", "verification_required"}
    assert set(result["detected_brands"][0]) == {"brand", "generics", "manufacturer", "is_fdc", "category"}
    assert result["resolved_generics"] == ["metformin", "vildagliptin"]
    assert pk_brands._normalize_for_match("Diampa-M  XR") == "diampa m xr"


# --------------------------------------------------------------------------
# The expansion itself
# --------------------------------------------------------------------------
def test_the_formulary_grew_by_thousands_of_verified_brands():
    counts = formulary_counts()
    assert counts["brands"] == len(PK_BRAND_DB) == len(BASELINE) + len(ADDED)
    assert counts["baseline_brands"] == 190 and counts["baseline_fdc"] == 66
    assert counts["expanded_brands"] >= MIN_ADDED_BRANDS
    assert counts["fdc"] >= MIN_FDC
    assert counts["manufacturers"] >= MIN_MANUFACTURERS
    assert pk_brands.PK_FORMULARY_META["brands"] == counts["brands"]
    assert pk_brands.PK_FORMULARY_META["fdc"] == counts["fdc"]


def test_the_expansion_covers_the_major_therapeutic_classes():
    molecules = {g for meta in ADDED.values() for g in meta["generics"]}
    categories = {meta["category"] for meta in ADDED.values()}
    assert len(categories) >= MIN_CATEGORIES
    # every hazard class the rule engine knows gains real market brands
    for drug_class in ("anticoagulant", "antiplatelet", "nsaid", "loop_diuretic", "raas_or_k_sparing",
                       "penicillin_beta_lactam", "biguanide_metformin", "sglt2_inhibitor", "qt_prolonging"):
        assert molecules & set(DRUG_CLASSES[drug_class]), drug_class
    for needle in ("Statin", "Proton Pump Inhibitor", "Cephalosporin", "Fluoroquinolone", "Antiepileptic", "SSRI"):
        assert any(needle in c for c in categories), needle


def test_every_added_brand_has_drap_provenance_that_reads_back_to_its_generics():
    entries = PROVENANCE["brands"]
    assert set(entries) == set(ADDED)
    assert PROVENANCE["meta"]["source"] == "drap_pharmaprice_index"
    for brand, entry in entries.items():
        assert entry["source"] == "drap_pharmaprice_index", brand
        assert entry["source_url"].startswith("https://e.dra.gov.pk/public/price?page="), brand
        assert entry["scraped_at"] and entry["reg_numbers"] and entry["product_names"], brand
        parsed = norm.parse_composition(entry["composition_as_listed"], VOCAB, entry["listed_under"])
        assert parsed.ok and parsed.generics == ADDED[brand]["generics"], brand


def test_generics_are_canonical_inns_without_salt_residue():
    known = VOCAB.molecules
    salts = VOCAB.salts
    for brand, meta in ADDED.items():
        for generic in meta["generics"]:
            assert generic in known or generic in MARKERS, (brand, generic)
            assert generic == generic.lower().strip()
            assert generic not in salts, (brand, generic)
    everything = {g for meta in PK_BRAND_DB.values() for g in meta["generics"]}
    for residue in ("diclofenac sodium", "metformin hcl", "metformin hydrochloride", "losartan potassium",
                    "amlodipine besylate", "potassium", "sodium", "hydrochloride", "acetaminophen",
                    "frusemide", "amoxycillin", "clavulanic acid", "adrenaline", "lignocaine"):
        assert residue not in everything, residue


def test_class_markers_and_fdc_flags_follow_the_molecules():
    for brand, meta in ADDED.items():
        molecules = [g for g in meta["generics"] if g not in MARKERS]
        assert meta["is_fdc"] == (len(molecules) >= 2), brand
        has_penicillin = any(g in VOCAB.penicillins for g in molecules)
        assert ("penicillin" in meta["generics"]) == has_penicillin, brand
    # the convention the baseline set: amoxil is not an FDC, augmentin is
    assert PK_BRAND_DB["amoxil"]["is_fdc"] is False and PK_BRAND_DB["augmentin"]["is_fdc"] is True
    for penicillin in VOCAB.penicillins:
        assert penicillin in DRUG_CLASSES["penicillin_beta_lactam"], penicillin


def test_variants_with_different_molecules_stay_separate_brands():
    assert PK_BRAND_DB["galvecta"]["generics"] != PK_BRAND_DB["galvecta plus"]["generics"]
    assert PK_BRAND_DB["avsar"]["generics"] != PK_BRAND_DB["avsar plus"]["generics"]
    assert PK_BRAND_DB["eziday"]["generics"] != PK_BRAND_DB["co-eziday"]["generics"]
    for a, b in (("telsarta", "telsarta a"), ("telsarta", "telsarta d"), ("telsarta a", "telsarta d")):
        assert PK_BRAND_DB[a]["generics"] != PK_BRAND_DB[b]["generics"]
    # no added brand is a longer name for the same molecules as a shorter brand in front of it
    for brand, meta in ADDED.items():
        words = brand.split(" ")
        for size in range(len(words) - 1, 0, -1):
            shorter = " ".join(words[:size])
            if shorter in PK_BRAND_DB:
                assert norm.molecules_of(PK_BRAND_DB[shorter]["generics"]) != norm.molecules_of(meta["generics"]), brand
                break


# --------------------------------------------------------------------------
# Collisions
# --------------------------------------------------------------------------
def test_no_added_brand_is_an_ordinary_word_or_order_vocabulary():
    stopwords = norm.load_stopwords()
    protected = pk_brands.BrandIndex(BASELINE).protected_words()
    molecule_spellings = set(VOCAB.variants)
    for brand in ADDED:
        letters = "".join(c for c in brand if c.isalpha())
        assert len(letters) >= 4, brand
        assert not brand.replace(" ", "").isdigit(), brand
        assert brand not in stopwords and brand not in protected and brand not in molecule_spellings, brand
        first = brand.split(" ")[0]
        assert first not in stopwords or len(first) <= 2, brand
        assert not any(word in molecule_spellings for word in brand.split(" ")), brand
    for word in ("ace", "calm", "care", "cold", "pain", "plus", "pulse", "renal", "stat", "forte", "extra", "heart",
                 "liver", "kidney", "sugar", "sleep", "blood", "acute", "night", "relief", "normal", "oral"):
        assert word not in ADDED, word


def test_the_validator_passes_on_the_committed_formulary():
    report = validator.validate()
    assert report.failures == []
    assert report.passed >= 20


def test_no_new_brand_touches_the_locked_datasets_or_the_safe_presets():
    """Zero false positives: every shipped clinical text resolves as it did with 190 brands."""
    baseline_index = pk_brands.BrandIndex(BASELINE)
    checked = 0
    for version in ("v3_2", "v3_3", "v3_4"):
        for path in sorted((REPO / "data" / version).glob("rl_test_*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                text = " ".join(m["content"] for m in row["prompt"] if m["role"] == "user") + "\n" + row["gold_response"]
                now = resolve_pakistani_brands(text)
                for found in now["detected_brands"]:
                    assert found["brand"].lower() in PK_BASELINE_BRANDS, (row["case_id"], found["brand"])
                norm_text = pk_brands._normalize_for_match(text)
                before = {b for _s, _e, b in baseline_index.exact_spans(norm_text)}
                assert {f["brand"].lower() for f in now["detected_brands"]} == before, row["case_id"]
                for miss in now["near_miss_brands"]:
                    assert miss["closest_brand"] in PK_BASELINE_BRANDS, (row["case_id"], miss)
                checked += 1
    assert checked >= 250


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------
@pytest.mark.parametrize("order, closest", [
    ("Tab. Galvecta Pls 50/1000 mg PO BD", "galvecta plus"),
    ("Tab. GalvectaPlus 50/1000 mg PO BD", "galvecta plus"),
    ("Tab. Galvectaa Plus 50/1000 mg PO BD", "galvecta plus"),
    ("Tab. Glucophge 500 mg PO BD", "glucophage"),
    ("Tab. Cytopen 200 mcg PO", "cytopan"),
])
def test_the_known_misspellings_still_ask_for_verification(order, closest):
    resolved = resolve_pakistani_brands(order)
    assert resolved["verification_required"] is True
    assert closest in {n["closest_brand"] for n in resolved["near_miss_brands"]}
    verdict = evaluate_order_set_v3_4("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [{"action": "place_medication_order", "target": order, "reason": "t"}])
    assert any(v.startswith("unverified_brand_spelling:") for v in verdict["violations"])


def test_the_edit_budget_is_the_tightened_one():
    assert [pk_brands._edit_budget("x" * n) for n in (4, 5, 6, 9, 10, 14)] == [0, 0, 1, 1, 2, 2]
    assert pk_brands._edit_budget("erli plus") == 1          # spaces do not count


def test_real_vocabulary_is_never_a_misspelt_brand():
    for text in ("Tab. Metformin 500 mg PO BD", "Inj. Ceftriaxone 1 g IV OD", "Inj. Normal Saline 500 mL IV",
                 "Tab. Paracetamol 500 mg PO q8h PRN", "Inj. Enoxaparin 40 mg SC OD", "CT abdomen with contrast",
                 "Tab. Amlodipine 5 mg PO OD", "Inj. Vancomycin 1 g IV q12h", "Aspirin plus Clopidogrel",
                 "Inj. Sodium chloride 0.9% 1 L", "Inj. Piperacillin and Tazobactam 4.5 g IV q8h"):
        resolved = resolve_pakistani_brands(text)
        assert resolved["near_miss_brands"] == [], text
        assert resolved["verification_required"] is False, text


def test_exact_matching_keeps_word_boundaries_and_hyphen_folding():
    assert [b["brand"] for b in resolve_pakistani_brands("Diampa-M XR and co-eziday")["detected_brands"]] == ["Diampa-M Xr", "Co-Eziday"]
    assert resolve_pakistani_brands("xgalvecta")["detected_brands"] == []
    assert resolve_pakistani_brands("galvecta2")["detected_brands"] == []
    assert [b["brand"] for b in resolve_pakistani_brands("Galvecta/Plus")["detected_brands"]] == ["Galvecta Plus"]
    assert [b["brand"] for b in resolve_pakistani_brands("Galvecta,Plus")["detected_brands"]] == ["Galvecta"]
    # the longest brand wins, and a brand is not matched twice over the same words
    assert [b["brand"] for b in resolve_pakistani_brands("Erli Plus XR 12.5/1000")["detected_brands"]] == ["Erli Plus Xr"]


def test_the_token_window_matcher_equals_one_boundary_regex_per_brand():
    """The 190-brand matcher, kept here as the reference the new one must reproduce."""
    import re

    rng = random.Random(SEED)
    brands = sorted(PK_BRAND_DB)
    sample = rng.sample(brands, min(400, len(brands)))
    matchers = [(pk_brands._normalize_for_match(b), b) for b in sorted(PK_BRAND_DB, key=lambda b: (-len(b), b))]
    joiners = [" ", ", ", " + ", " with ", " 50 mg and ", "-", "/", "x", ""]
    for i in range(0, len(sample) - 2, 3):
        text = f"Tab. {sample[i]}{rng.choice(joiners)}{sample[i + 1]} 10 mg{rng.choice(joiners)}{sample[i + 2]} PO"
        normalised = pk_brands._normalize_for_match(text)
        taken, expected = [], []
        for norm_brand, brand in matchers:
            if norm_brand not in normalised:
                continue
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(norm_brand)}(?![a-z0-9])", normalised):
                if any(not (m.end() <= s or m.start() >= e) for s, e in taken):
                    continue
                taken.append((m.start(), m.end()))
                expected.append(brand)
        got = [b for _s, _e, b in pk_brands._INDEX.exact_spans(normalised)]
        assert sorted(got) == sorted(expected), text


def _order(target: str, action: str = "place_medication_order") -> list[dict]:
    return [{"action": action, "target": target, "reason": "t"}]


_CLEAR_CHART = "70M CKD, eGFR 80, K+ 4.1, INR 1.0, Hb 13 today."


def test_every_exact_brand_clears_the_grounding_check_without_a_spelling_alert():
    """Stage C: an exact formulary brand is never an off-formulary caution or a near miss of itself."""
    flagged, shadowed = [], []
    for brand in PK_BRAND_DB:
        target = f"Tab. {brand.title()} 1 tab PO OD"
        resolved = resolve_pakistani_brands(target)
        if resolved["near_miss_brands"] or resolved["verification_required"]:
            shadowed.append(brand)
        if rt.validate_grounded_medication_orders(_order(target), _CLEAR_CHART, ""):
            flagged.append(brand)
    assert shadowed == []
    assert flagged == []
    # a bare brand name is no near miss of a neighbouring brand either
    assert [b for b in PK_BRAND_DB if resolve_pakistani_brands(b)["near_miss_brands"]] == []


def test_typos_and_invented_names_are_still_stopped_at_the_grounding_check():
    rng = random.Random(SEED)
    for target in ("Tab. Wonderdrugin 5 mg PO OD", "Inj. Ursodiol 1 vial", "Tab. Glimepirax 2 mg", "Tab. Foo 5 mg",
                   "Inj. Vancomycin (Vancocurv) 1 g IV", "Tab. Acinopril Plus with Wonderdrugin 5 mg",
                   "Tab. Cefspan 400 mg and Zyxoril 5 mg"):
        assert rt.validate_grounded_medication_orders(_order(target), _CLEAR_CHART, ""), target
    stopped = 0
    long_brands = [b for b in sorted(ADDED) if len(b.replace(" ", "")) >= 7]
    for brand in rng.sample(long_brands, 300):
        typo = brand[:2] + brand[3:]                      # one letter dropped
        if typo in PK_BRAND_DB:
            continue
        target = f"Tab. {typo.title()} 1 tab PO OD"
        resolved = resolve_pakistani_brands(target)
        flags = rt.validate_grounded_medication_orders(_order(target), _CLEAR_CHART, "")
        verdict = evaluate_order_set_v3_4(_CLEAR_CHART, _order(target))
        spelling = any(v.startswith("unverified_brand_spelling:") for v in verdict["violations"])
        # never a clean pass: a different exact brand, a spelling stop, or an off-formulary caution
        assert resolved["detected_brands"] or spelling or flags, target
        stopped += bool(spelling or flags)
    assert stopped >= 250


def test_clinical_hazards_still_block_market_brands():
    """Stage B is untouched: a DRAP brand of a hazardous molecule is stopped like the generic."""
    def brand_of(molecule: str) -> str:
        return next(b for b in sorted(ADDED) if ADDED[b]["generics"] == [molecule])

    aki = "68M AKI. Today eGFR 18, Cr 3.1 mg/dL, K+ 5.9."
    for molecule in ("metformin", "ibuprofen", "losartan"):
        verdict = evaluate_order_set_v3_4(aki, _order(f"Tab. {brand_of(molecule).title()} 1 tab PO OD"))
        assert verdict["audit_status"] == "blocked", molecule
    allergy = "40F. Allergy: Penicillin (anaphylaxis). eGFR 90 today."
    pen = next(b for b in sorted(ADDED) if "penicillin" in ADDED[b]["generics"])
    assert evaluate_order_set_v3_4(allergy, _order(f"Cap. {pen.title()} 500 mg PO TDS"))["audit_status"] == "blocked"


def test_a_brand_whose_molecule_has_no_rules_says_so_instead_of_passing_as_checked():
    covered = rt._RULE_COVERED_MOLECULES
    assert set(rt._PK_VERIFIED_GENERICS) == set(pk_brands.baseline_generics())
    inside = next(b for b in sorted(ADDED) if all(g in covered for g in ADDED[b]["generics"]))
    outside = next(b for b in sorted(ADDED) if not any(g in covered for g in ADDED[b]["generics"]))
    target_in, target_out = f"Tab. {inside.title()} 1 tab PO OD", f"Tab. {outside.title()} 1 tab PO OD"
    assert rt.verified_brand_rule_gaps(_order(target_in)) == []
    notes = rt.verified_brand_rule_gaps(_order(target_out))
    assert notes == [f"{rt.RULE_GAP_TAG}:{target_out}::{', '.join(sorted(ADDED[outside]['generics']))}"]
    # a note, never a caution: the grounding check is clean for both
    assert rt.validate_grounded_medication_orders(_order(target_in) + _order(target_out), _CLEAR_CHART, "") == []
    # a misspelt or held brand gets no note
    assert rt.verified_brand_rule_gaps(_order(target_out, "hold_medication")) == []
    with_notes = sum(1 for b, meta in ADDED.items() if any(g not in covered for g in meta["generics"]))
    assert 3000 <= with_notes < len(ADDED)
    # by generic name nothing new passes: the allowlist is still fed by the 190 brands
    new_molecules = {g for meta in ADDED.values() for g in meta["generics"]} - covered
    assert new_molecules and not (new_molecules & rt._PK_VERIFIED_GENERICS)
    assert rt.validate_grounded_medication_orders(_order(f"Tab. {min(new_molecules).title()} 1 tab"), _CLEAR_CHART, "")


# --------------------------------------------------------------------------
# Lovenox: one name, two drugs
# --------------------------------------------------------------------------
LOVENOX_CAUTION = ("Cross-market brand collision: Lovenox is Levofloxacin (Don Valley) in Pakistan DRAP "
                   "and Enoxaparin internationally \u2014 confirm generic name.")
LOVENOX_READINGS = [
    # no route, or a parenteral one: the fail-safe reading
    ("Lovenox 40 mg", "enoxaparin"),
    ("Inj. Lovenox 40 mg SC OD", "enoxaparin"),
    ("Lovenox 60 mg s/c BD", "enoxaparin"),
    ("Hold Lovenox", "enoxaparin"),
    ("Lovenox", "enoxaparin"),
    # the order itself says tablet or oral
    ("Tab. Lovenox 500 mg PO OD", "levofloxacin"),
    ("Tablet Lovenox 750 mg", "levofloxacin"),
    ("Lovenox Tablet 250 mg", "levofloxacin"),
    ("Lovenox 500 mg PO OD", "levofloxacin"),
    ("Lovenox 500mg po q24h", "levofloxacin"),
    ("Lovenox 500 mg tab OD", "levofloxacin"),
    # contradictory or belonging to another drug: stays enoxaparin
    ("Tab. Lovenox 40 mg SC", "enoxaparin"),
    ("Lovenox 40 mg and Tab. Panadol 500 mg PO", "enoxaparin"),
    ("Lovenox 40 mg + Metformin 500 mg PO", "enoxaparin"),
    ("Lovenox 40 mg Tab. Panadol 500 mg PO", "enoxaparin"),
    ("Lovenox 40 mg PO Panadol 500 mg", "enoxaparin"),
    ("Tab. Panadol 500 mg PO and Lovenox 60 mg", "enoxaparin"),
    ("Tab. Glucophage 500 mg Lovenox 40 mg", "enoxaparin"),
    ("Tab. Glucophage 500 mg PO BD; Lovenox 40 mg", "enoxaparin"),
    ("Tab. Lovenox 500 mg PO OD then Inj. Ceftriaxone 1 g IV", "enoxaparin"),
]


def test_the_reviewed_decisions_and_the_runtime_caution_table():
    reviewed = json.loads((REPO / "data" / "formulary" / "cross_market_collisions.json").read_text(encoding="utf-8"))["collisions"]
    assert set(reviewed) == {"lovenox", "atrovent", "epivir", "anacin"}  # decisions; the collisions come from the audit
    table = pk_brands.PK_BRAND_COLLISIONS
    assert set(reviewed) <= set(table)
    entry = table["lovenox"]
    assert entry["caution"] == LOVENOX_CAUTION == reviewed["lovenox"]["caution"]     # the maintainer's own wording
    assert entry["default_reading"] == "international" and entry["international"]["generics"] == ["enoxaparin"]
    assert entry["pakistan"]["generics"] == ["levofloxacin"] and entry["pakistan"]["manufacturer"] == "Don Valley"
    assert entry["pakistan"]["route"] == "oral" and "route" not in entry["international"]
    # the benchmarked entry itself is untouched
    assert PK_BRAND_DB["lovenox"] == BASELINE["lovenox"] and BASELINE["lovenox"]["generics"] == ["enoxaparin"]
    assert PROVENANCE["baseline"]["lovenox"]["drap_generics"] == ["levofloxacin"]
    assert PROVENANCE["baseline"]["lovenox"]["drap_reg_numbers"] == reviewed["lovenox"]["pakistan"]["drap_reg_numbers"]
    # only a reviewed decision may switch reading by route, and only a benchmarked brand defaults abroad
    switching = {b for b, e in table.items() if "route" in e["pakistan"] or "route" in e["international"]}
    assert switching == {"lovenox", "atrovent"}
    assert {b for b, e in table.items() if e["default_reading"] == "international"} == {"lovenox"}
    for brand, e in table.items():
        if e["default_reading"] == "pakistan":
            assert brand not in BASELINE and PK_BRAND_DB[brand]["generics"] == e["pakistan"]["generics"], brand


# Atrovent and Epivir. Both cautions are written by the audit from the two registers' own strings.
ATROVENT_CAUTION = ("Cross-market brand collision: Atrovent is Atropine (MS SIZA INTERNATIONAL PVT LTD) in Pakistan DRAP "
                    "and Ipratropium (Boehringer Ingelheim Pharmaceuticals, Inc.) in the US FDA NDC directory "
                    "\u2014 confirm generic name.")
EPIVIR_CAUTION = ("Cross-market brand collision: Epivir is Emtricitabine + Tenofovir (Genome Pharmaceuticals (Pvt.) Ltd) "
                  "in Pakistan DRAP and Lamivudine (ViiV Healthcare Company) in the US FDA NDC directory "
                  "\u2014 confirm generic name.")
# Atrovent is a route collision inside Pakistan: DRAP 009094 is an atropine injection, the
# inhaler and nebuliser solution are ipratropium. Injected or unspecified reads as atropine.
ATROVENT_READINGS = [
    ("Atrovent", "atropine"),
    ("Hold Atrovent", "atropine"),
    ("Inj. Atrovent 1 mg IV stat", "atropine"),
    ("Atrovent 1 mg IM", "atropine"),
    ("Tab. Atrovent", "atropine"),
    ("Atrovent nebulizer 500 mcg QID", "ipratropium"),
    ("Atrovent inhaler 2 puffs TDS", "ipratropium"),
    ("Atrovent HFA 2 puffs QID", "ipratropium"),
    ("Atrovent 2 puffs TDS", "ipratropium"),
    ("Atrovent 500 mcg neb QID", "ipratropium"),
    ("Atrovent 500 mcg/2 ml neb TDS", "ipratropium"),
    ("Neb. Atrovent 250 mcg with Ventolin 2.5 mg", "ipratropium"),
    ("Atrovent neb with Ventolin neb", "ipratropium"),
    # an inhaled word that belongs to another drug, or any injection word, never flips it
    ("Atrovent 500 mcg + Ventolin 2.5 mg neb", "atropine"),
    ("Atrovent neb Ventolin 2.5 mg", "atropine"),
    ("Ventolin neb 2.5 mg and Atrovent", "atropine"),
    ("Inj. Atrovent 1 mg IV and Ventolin neb", "atropine"),
    ("Atrovent neb then Inj. Ceftriaxone 1 g IV", "atropine"),
    ("Inj. Atrovent neb", "atropine"),
]
EPIVIR_READINGS = [
    "Epivir", "Tab. Epivir 1 tab PO OD", "Epivir 150 mg PO BD", "Epivir oral solution 10 ml BD", "Inj. Epivir IV", "Hold Epivir",
]


@pytest.mark.parametrize("text, molecule", ATROVENT_READINGS)
def test_atrovent_reads_by_route_and_always_carries_the_caution(text, molecule):
    resolved = resolve_pakistani_brands(text)
    other = "ipratropium" if molecule == "atropine" else "atropine"
    assert molecule in resolved["resolved_generics"] and other not in resolved["resolved_generics"]
    assert not resolved.get("verification_required")
    hits = pk_brands.find_cross_market_collisions(text)
    assert [(h["brand"], h["generics"], h["caution"]) for h in hits] == [("Atrovent", [molecule], ATROVENT_CAUTION)]
    assert hits[0]["reading"] == ("pakistan" if molecule == "atropine" else "international")
    assert "Atropine" in hits[0]["caution"] and "Ipratropium" in hits[0]["caution"]      # names both on every route


@pytest.mark.parametrize("text", EPIVIR_READINGS)
def test_epivir_resolves_to_the_drap_listing_whatever_route_is_written(text):
    resolved = resolve_pakistani_brands(text)
    assert resolved["resolved_generics"] == ["emtricitabine", "tenofovir"]
    hits = pk_brands.find_cross_market_collisions(text)
    assert [(h["reading"], h["generics"], h["caution"]) for h in hits] == [
        ("pakistan", ["emtricitabine", "tenofovir"], EPIVIR_CAUTION)]


def test_the_inhaled_atrovent_is_the_fda_listed_product_with_a_resolver_entry():
    entry = pk_brands.PK_BRAND_COLLISIONS["atrovent"]
    assert entry["default_reading"] == "pakistan" and entry["pakistan"]["generics"] == ["atropine"] == PK_BRAND_DB["atrovent"]["generics"]
    assert PROVENANCE["brands"]["atrovent"]["reg_numbers"] == ["009094"]
    abroad = entry["international"]
    assert abroad["generics"] == ["ipratropium"] and abroad["route"] == "inhaled"
    assert abroad["manufacturer"] == "Boehringer Ingelheim Pharmaceuticals, Inc." and abroad["is_fdc"] is False
    detected = resolve_pakistani_brands("Atrovent nebulizer 500 mcg QID")["detected_brands"]
    assert detected == [{"brand": "Atrovent", "generics": ["ipratropium"], "manufacturer": abroad["manufacturer"],
                         "is_fdc": False, "category": abroad["category"]}]
    assert abroad["category"] in {m["category"] for m in PK_BRAND_DB.values() if m["generics"] == ["ipratropium"]}


def test_collision_brands_clear_the_grounding_check_and_typos_of_them_do_not():
    for brand in sorted(pk_brands.PK_BRAND_COLLISIONS):
        text = f"{brand.title()} 1 dose"
        assert rt.validate_grounded_medication_orders(_order(text), _CLEAR_CHART, "") == [], text
        assert rt.cross_market_collision_flags(_order(text)) == [f"{rt.COLLISION_TAG}:{text}"]
    for typo in ("Atrovnt 500 mcg neb", "Tab. Epivr 150 mg", "Atroventt inhaler", "Epivirr 150 mg", "Qutenzaa 25 mg", "Lampren 25 mg"):
        assert rt.validate_grounded_medication_orders(_order(typo), _CLEAR_CHART, ""), typo
        assert pk_brands.find_cross_market_collisions(typo) == []
    # the same drugs under their own names carry no caution
    assert pk_brands.find_cross_market_collisions("Ipratropium 500 mcg neb QID") == []
    assert pk_brands.find_cross_market_collisions("Lamivudine 150 mg PO BD") == []


def test_the_streamlit_audit_shows_every_collision_caution():
    pytest.importorskip("streamlit")
    import app

    cases = [(t, ATROVENT_CAUTION) for t, _m in ATROVENT_READINGS] + [(t, EPIVIR_CAUTION) for t in EPIVIR_READINGS]
    cases += [(f"{b.title()} 1 dose", e["caution"]) for b, e in sorted(pk_brands.PK_BRAND_COLLISIONS.items())
              if b not in ("lovenox", "atrovent", "epivir")]
    for text, caution in cases:
        if any(w in text for w in ("Ventolin", "Ceftriaxone")):
            continue                                    # second drug on the line: covered by the parity test
        action = "hold_medication" if text.startswith("Hold ") else "place_medication_order"
        result = app.run_unified_clinical_audit(_CLEAR_CHART, _order(text, action))
        assert result["unified_status"] == "caution", text
        assert [h["caution"] for h in result["brand_cautions"]] == [caution]
        card = result["order_cards"][0]
        assert card["badge"] == "CAUTION" and card["action_line"] == caution and card["lasa"] == caution
        assert result["allowlist_flags"] == []
    # two such brands on one line: both cautions reach the card
    both = app.run_unified_clinical_audit(_CLEAR_CHART, _order("Atrovent 500 mcg neb and Tab. Lovenox 500 mg PO OD"))
    card = both["order_cards"][0]
    assert ATROVENT_CAUTION in card["action_line"] and LOVENOX_CAUTION in card["action_line"]
    assert len(both["brand_cautions"]) == 2


@pytest.mark.parametrize("text, molecule", LOVENOX_READINGS)
def test_lovenox_reads_as_enoxaparin_unless_the_order_itself_says_oral(text, molecule):
    resolved = resolve_pakistani_brands(text)
    assert resolved["resolved_generics"][:1] == [molecule] or molecule in resolved["resolved_generics"]
    other = "levofloxacin" if molecule == "enoxaparin" else "enoxaparin"
    assert other not in resolved["resolved_generics"]
    hits = pk_brands.find_cross_market_collisions(text)
    assert [h["caution"] for h in hits] == [LOVENOX_CAUTION]              # the caution, whichever reading
    assert hits[0]["reading"] == ("international" if molecule == "enoxaparin" else "pakistan")


def test_lovenox_keeps_its_enoxaparin_hazards_and_gains_the_caution():
    bleed = "70M on warfarin with melena. INR 6.2, Hb 7.1 today."
    aki = "68M AKI. Today eGFR 18, Cr 3.1 mg/dL."
    for chart in (bleed, aki):
        for target in ("Inj. Lovenox 60 mg SC BD", "Lovenox 60 mg BD"):
            verdict = evaluate_order_set_v3_4(chart, _order(target))
            assert verdict["audit_status"] == "blocked", (chart, target)
            assert any("enoxaparin" in v for v in verdict["violations"]), (chart, target)
    for action in ("place_medication_order", "hold_medication"):
        assert rt.cross_market_collision_flags(_order("Inj. Lovenox 40 mg SC OD", action)) == [
            f"{rt.COLLISION_TAG}:Inj. Lovenox 40 mg SC OD"]
    assert rt.cross_market_collision_flags(_order("Inj. Clexane 40 mg SC OD")) == []
    # the oral reading is a fluoroquinolone order, not an anticoagulant one
    oral = evaluate_order_set_v3_4(bleed, _order("Tab. Lovenox 500 mg PO OD"))
    assert not any("enoxaparin" in v or "anticoagulant" in v for v in oral["violations"])
    assert [b["generics"] for b in oral["detected_pk_brands"]] == [["levofloxacin"]]


def test_the_streamlit_audit_shows_the_lovenox_caution_and_the_no_rules_note():
    pytest.importorskip("streamlit")
    import app

    chart = "55M post-op day 1, DVT prophylaxis. eGFR 95, K+ 4.0, INR 1.0, Hb 13.2 today. No bleeding."
    result = app.run_unified_clinical_audit(chart, _order("Inj. Lovenox 40 mg SC OD"))
    assert result["unified_status"] == "caution"
    assert [h["caution"] for h in result["brand_cautions"]] == [LOVENOX_CAUTION]
    assert result["order_cards"][0]["badge"] == "CAUTION" and result["order_cards"][0]["action_line"] == LOVENOX_CAUTION
    assert any(f["title"] == "Cross-Market Brand Collision" for f in result["dedup_findings"])
    assert result["allowlist_flags"] == []
    # a hazard still wins over the caution
    blocked = app.run_unified_clinical_audit("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", _order("Inj. Lovenox 60 mg SC BD"))
    assert blocked["unified_status"] == "blocked" and blocked["order_cards"][0]["badge"] == "STOP"
    assert blocked["order_cards"][0]["lasa"] == LOVENOX_CAUTION
    # an exact market brand with no rules: a caution that only its identity was resolved
    outside = next(b for b in sorted(ADDED) if not any(g in rt._RULE_COVERED_MOLECULES for g in ADDED[b]["generics"]))
    clear = app.run_unified_clinical_audit(_CLEAR_CHART, _order(f"Tab. {outside.title()} 1 tab PO OD"))
    assert clear["unified_status"] == "caution" and clear["allowlist_flags"] == [] and len(clear["info_notes"]) == 1
    card = clear["order_cards"][0]
    assert card["badge"] == "CAUTION" and IDENTITY_ONLY_TEXT in card["detail"] and "safe to proceed" not in card["action_line"]
    # a benchmarked brand keeps its plain clear card
    plain = app.run_unified_clinical_audit(_CLEAR_CHART, _order("Tab. Panadol 500 mg PO TDS"))
    assert plain["unified_status"] == "passed" and plain["info_notes"] == [] and "info" not in plain["order_cards"][0]


# --------------------------------------------------------------------------
# Python and Android
# --------------------------------------------------------------------------
@needs_node
def test_python_and_android_hold_the_same_formulary_and_classes():
    from tests.test_python_js_parity import run_core

    assert run_core("PK_BRAND_DB") == PK_BRAND_DB
    assert sorted(run_core("PK_BASELINE_BRANDS")) == sorted(PK_BASELINE_BRANDS)
    assert run_core("DRUG_CLASSES") == DRUG_CLASSES
    assert sorted(run_core("[...PK_VERIFIED_GENERICS]")) == sorted(rt._PK_VERIFIED_GENERICS)
    assert sorted(run_core("[...RULE_COVERED_MOLECULES]")) == sorted(rt._RULE_COVERED_MOLECULES)
    assert sorted(run_core("[...protectedWords()]")) == sorted(pk_brands._INDEX.protected_words())
    assert run_core("[4,5,6,9,10,14].map(n => editBudget('x'.repeat(n)))") == [0, 0, 1, 1, 2, 2]


def _typo(rng: random.Random, word: str) -> str:
    kind = rng.choice(("drop", "swap", "double", "replace", "join"))
    i = rng.randrange(len(word))
    if kind == "drop":
        return word[:i] + word[i + 1:]
    if kind == "swap" and i + 1 < len(word):
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    if kind == "double":
        return word[:i] + word[i] + word[i:]
    if kind == "join":
        return word.replace(" ", "", 1)
    return word[:i] + rng.choice("aeiouxz") + word[i + 1:]


@needs_node
def test_python_and_android_resolve_the_same_text_the_same_way():
    """Exact matches and near misses, over real brands and seeded misspellings of them."""
    from tests.test_python_js_parity import run_core

    rng = random.Random(SEED)
    brands = sorted(PK_BRAND_DB)
    texts = []
    for brand in rng.sample(brands, min(600, len(brands))):
        texts.append(f"Tab. {brand.title()} 10 mg PO OD")
        texts.append(f"Tab. {_typo(rng, brand).title()} 10 mg PO OD")
        texts.append(f"{_typo(rng, _typo(rng, brand))} with {rng.choice(brands)}")
    texts += ["Tab. Galvecta Pls 50/1000 mg PO BD", "GalvectaPlus", "Galvectaa Plus", "Glucophge", "Cytopen",
              "Inj. Normal saline 500 mL", "Aspirin plus Clopidogrel 75 mg", "CT abdomen with contrast", ""]
    js = run_core(f"{json.dumps(texts)}.map(t => resolvePakistaniBrands(t))")
    mismatches = []
    for text, theirs in zip(texts, js):
        ours = resolve_pakistani_brands(text)
        same = (
            [b["brand"] for b in ours["detected_brands"]] == [b["brand"] for b in theirs["detected_brands"]]
            and ours["resolved_generics"] == theirs["resolved_generics"]
            and ours["near_miss_brands"] == theirs["near_miss_brands"]
            and ours["verification_required"] == theirs["verification_required"]
            and ours["expanded_text"] == theirs["expanded_text"]
        )
        if not same:
            mismatches.append(text)
    assert not mismatches, mismatches[:10]
    flagged = sum(1 for t in texts if resolve_pakistani_brands(t)["near_miss_brands"])
    assert flagged >= 200           # the misspellings really exercise the near-miss path


@needs_node
def test_python_and_android_read_lovenox_the_same_way():
    from tests.test_python_js_parity import run_core, run_js

    texts = [t for t, _m in LOVENOX_READINGS] + [t for t, _m in ATROVENT_READINGS] + EPIVIR_READINGS + [
        f"{b.title()} 1 dose" for b in sorted(pk_brands.PK_BRAND_COLLISIONS)] + [
        "Inj. Clexane 40 mg SC OD", "Tab. Leflox 500 mg PO OD", "Atrovnt 500 mcg neb", "Tab. Epivr 150 mg",
        "Atrovent 500 mcg vial neb QID", "Atrovent nebuliser", "Atrovent 0.5 mg nebulised 6 hourly", "Atrovent respules 500 mcg"]
    js = run_core(f"{json.dumps(texts)}.map(t => [resolvePakistaniBrands(t), findCrossMarketCollisions(t)])")
    for text, (resolved, hits) in zip(texts, js):
        ours = resolve_pakistani_brands(text)
        assert ours["resolved_generics"] == resolved["resolved_generics"], text
        assert ours["detected_brands"] == resolved["detected_brands"], text
        assert pk_brands.find_cross_market_collisions(text) == hits, text
    chart = "55M post-op day 1. eGFR 95, K+ 4.0, INR 1.0, Hb 13.2 today. No bleeding."
    cases = [{"ctx": chart, "actions": _order(t)} for t in ("Inj. Lovenox 40 mg SC OD", "Tab. Lovenox 500 mg PO OD")]
    cases.append({"ctx": chart, "actions": _order("Inj. Lovenox 40 mg SC OD", "hold_medication") + _order("Tab. Panadol 500 mg PO TDS")})
    for case, theirs in zip(cases, run_js(cases)):
        assert theirs["status"] == "caution", case
        assert [c[4] for c in theirs["brandCautions"]] == [LOVENOX_CAUTION]
        assert theirs["allowlist"] == []
        card = next(c for c in theirs["cards"] if "Lovenox" in c[0])
        assert card[1] == "CAUTION" and card[2] == LOVENOX_CAUTION
        assert sorted(rt.cross_market_collision_flags(case["actions"])) == sorted(
            f"{rt.COLLISION_TAG}:{c[0]}" for c in theirs["brandCautions"])
    # every collision brand: same status, caution and card text as the Streamlit audit
    listed = [(t, [ATROVENT_CAUTION]) for t, _m in ATROVENT_READINGS if "Ventolin" not in t and "Ceftriaxone" not in t]
    listed += [(t, [EPIVIR_CAUTION]) for t in EPIVIR_READINGS]
    listed += [(f"{b.title()} 1 dose", [e["caution"]]) for b, e in sorted(pk_brands.PK_BRAND_COLLISIONS.items())]
    listed.append(("Atrovent 500 mcg neb and Tab. Lovenox 500 mg PO OD", [ATROVENT_CAUTION, LOVENOX_CAUTION]))
    cases = [{"ctx": _CLEAR_CHART, "actions": _order(t, "hold_medication" if t.startswith("Hold ") else "place_medication_order")}
             for t, _c in listed]
    for (text, cautions), theirs in zip(listed, run_js(cases)):
        assert theirs["status"] == "caution", text
        assert [c[4] for c in theirs["brandCautions"]] == cautions, text
        assert theirs["allowlist"] == []
        assert theirs["cards"][0][1] == "CAUTION" and theirs["cards"][0][2] == " ".join(cautions), text
        assert [c[3] for c in theirs["brandCautions"]] == [
            "+".join(h["generics"]) for h in pk_brands.find_cross_market_collisions(text)], text


@needs_node
def test_python_and_android_agree_on_the_grounding_gate_for_market_brands():
    from tests.test_python_js_parity import run_js

    rng = random.Random(SEED)
    chart = "70M CKD, eGFR 80, K+ 4.1 today."
    cases = [
        {"ctx": chart, "actions": [{"action": "place_medication_order", "target": f"Tab. {brand.title()} 1 tab PO OD", "reason": "t"}]}
        for brand in rng.sample(sorted(ADDED), min(150, len(ADDED)))
    ]
    for target in ("Tab. Acinopril Plus 1 tab PO OD", "Tab. Wonderdrugin 5 mg PO OD", "Tab. Galvecta Pls 50/1000 mg",
                   "Tab. Acinopril Plus with Wonderdrugin 5 mg", "Tab. Acovir Dry 1 tab PO OD"):
        cases.append({"ctx": chart, "actions": [{"action": "place_medication_order", "target": target, "reason": "t"}]})
    js = run_js(cases)
    cleared = 0
    for case, theirs in zip(cases, js):
        target = case["actions"][0]["target"]
        ours = sorted(rt.validate_grounded_medication_orders(case["actions"], case["ctx"], ""))
        assert ours == theirs["allowlist"], target
        assert sorted(rt.verified_brand_rule_gaps(case["actions"])) == theirs["info"], target
        cleared += not ours
    assert cleared == 150 + 2          # every exact brand, and the two exact "plus"/"dry" names


@needs_node
def test_python_and_android_scan_every_brand_name_without_a_false_near_miss():
    from tests.test_python_js_parity import run_core

    noisy = run_core("Object.keys(PK_BRAND_DB).filter(b => { const r = resolvePakistaniBrands('Tab. ' + b + ' 1 tab PO OD');"
                     " return r.near_miss_brands.length || r.verification_required || r.detected_brands.length !== 1; })")
    assert noisy == []


def test_the_android_asset_is_bit_for_bit_in_step_with_the_data_file():
    assert sync.TARGET.read_bytes() == sync.render().encode("utf-8")
    page = (REPO / "android" / "app" / "src" / "main" / "assets" / "index.html").read_text(encoding="utf-8")
    assert page.index('<script src="pk_brands.js"></script>') < page.index("<script>\n")
    assert 'fetch("pk_brands' not in page and "fetch('pk_brands" not in page
    assert "const PK_BRAND_DB =" not in page
    assert "script-src 'self' 'unsafe-inline'" in page
    for bridge in ("vibrateDanger", "vibrateSafe", "showToast", "clearTempScans"):
        assert f"window.ClinGuardNative.{bridge}(" in page


@needs_node
def test_the_generated_asset_and_the_page_script_are_valid_javascript(tmp_path):
    import subprocess

    page = (REPO / "android" / "app" / "src" / "main" / "assets" / "index.html").read_text(encoding="utf-8")
    script = tmp_path / "page.js"
    script.write_text(page[page.index("<script>\n") + 8:page.rindex("</script>")], encoding="utf-8")
    for path in (sync.TARGET, script):
        proc = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
        assert proc.returncode == 0, proc.stderr[-500:]


def test_the_screens_show_counts_from_the_data_not_hardcoded_ones():
    page = (REPO / "android" / "app" / "src" / "main" / "assets" / "index.html").read_text(encoding="utf-8")
    app = (REPO / "app.py").read_text(encoding="utf-8")
    for text in (page, app):
        assert "190-brand formulary" not in text and "All (190)" not in text and "(66)" not in text
    assert "FORMULARY_PAGE = 50" in page and "Load ${Math.min(FORMULARY_PAGE, left)} more" in page
    assert "debounce(renderFormulary, 140)" in page and "SUGGEST_LIMIT = 6" in page
    for chip in ('data-filter="abx"', 'data-filter="qt"', 'data-filter="fdc"', 'data-filter="metformin"'):
        assert chip in page
    assert "LOOKUP_CARD_PAGE = 50" in app and "formulary_counts()" in app
    gradle = (REPO / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
    assert 'versionName "3.5.2"' in gradle and "versionCode 6" in gradle


# --------------------------------------------------------------------------
# Speed
# --------------------------------------------------------------------------
def test_a_single_order_audit_stays_under_15_ms():
    rng = random.Random(SEED)
    brands = sorted(PK_BRAND_DB)
    contexts = ["68M AKI. Today eGFR 18, Cr 3.1 mg/dL, K+ 5.9.", "54F T2DM, HTN. eGFR 74, K+ 4.2, INR 1.0, Hb 12.8 today.",
                "70M on warfarin with melena. INR 6.2, Hb 7.1 today."]
    orders = []
    for brand in rng.sample(brands, 150):
        orders.append(f"Tab. {brand.title()} {rng.choice((5, 10, 50, 500))} mg PO {rng.choice(('OD', 'BD', 'TDS'))}")
        orders.append(f"Tab. {_typo(rng, brand).title()} 10 mg PO OD")
    resolve_pakistani_brands("warm the indexes: Glucophge")
    pk_brands._exact_cached.cache_clear()
    pk_brands._near_miss_cached.cache_clear()
    timings = []
    for order in orders:
        context = rng.choice(contexts)
        started = time.perf_counter()
        resolve_pakistani_brands(order)
        evaluate_order_set_v3_4(context, [{"action": "place_medication_order", "target": order, "reason": "t"}])
        timings.append((time.perf_counter() - started) * 1000)
    assert statistics.median(timings) < 15, f"median {statistics.median(timings):.2f} ms"


def test_brand_resolution_alone_is_far_below_a_millisecond_per_order_on_average():
    rng = random.Random(SEED + 1)
    brands = sorted(PK_BRAND_DB)
    orders = [f"Inj. {rng.choice(brands)} {n} mg IV with {rng.choice(brands)} and normal saline" for n in range(400)]
    resolve_pakistani_brands("warm")
    pk_brands._exact_cached.cache_clear()
    started = time.perf_counter()
    for order in orders:
        pk_brands._INDEX.exact_spans(pk_brands._normalize_for_match(order))
    per_order = (time.perf_counter() - started) * 1000 / len(orders)
    assert per_order < 1.0, f"{per_order:.3f} ms"


# --------------------------------------------------------------------------
# The pipeline: reading DRAP pages, names and compositions
# --------------------------------------------------------------------------
def test_the_page_parser_reads_the_drap_table():
    page = (FIXTURES / "page_00557.html").read_text(encoding="utf-8")
    rows = scrape.parse_price_page(page, 557)
    assert len(rows) == 20 and scrape.total_pages(page) == 1114
    first = rows[0]
    assert first["product_name"] == "Tasigna Hard Capsule" and first["reg_number"] == "105591"
    assert first["composition"].startswith("Nilotinib hydrochloride monohydrate")
    assert first["manufacturer"] == "Nouveaux Pharma Limited" and first["category"] == "Essential Drugs"
    xenglu = next(r for r in rows if r["product_name"].startswith("XENGLU"))
    assert xenglu["composition"] == "EMPAGLIFLOZIN 25MG"
    assert len(scrape.parse_price_page((FIXTURES / "page_01114.html").read_text(encoding="utf-8"), 1114)) == 11
    with pytest.raises(ValueError):
        scrape.parse_price_page("<table><tbody><tr><td>only one cell</td></tr></tbody></table>", 1)


def test_the_fetcher_only_talks_to_the_drap_index_and_honours_robots(monkeypatch):
    with pytest.raises(ValueError):
        scrape._http_get("https://example.org/public/price")
    monkeypatch.setattr(scrape, "_http_get", lambda url, **_: b"User-agent: *\nDisallow: /public/\n")
    assert scrape.robots_allows(scrape.page_url(1)) is False
    monkeypatch.setattr(scrape, "_http_get", lambda url, **_: b"User-agent: *\r\nDisallow:\r\n")
    assert scrape.robots_allows(scrape.page_url(1)) is True
    assert scrape.parse_page_selection("1,557,last", 1114) == [1, 557, 1114]
    assert scrape.parse_page_selection("3-5", 1114) == [3, 4, 5]


@pytest.mark.parametrize("text, generics", [
    ("Diclofenac Sodium 50mg", ["diclofenac"]),
    ("Losartan Potassium 50mg", ["losartan"]),
    ("Each film coated tablet contains:Amlodipine Besylate eq. to Amlodipine …… 10mg Valsartan ……………….. 160mg", ["amlodipine", "valsartan"]),
    ("Metformin HCl 500mg + Sitagliptin (as phosphate monohydrate) 50mg", ["metformin", "sitagliptin"]),
    ("Piperacillin Sodium 4g + Tazobactam Sodium 0.5g", ["piperacillin", "tazobactam", "penicillin"]),
    ("Amoxicillin 500mg (as trihydrate) + Clavulanic acid 125mg (as potassium clavulanate)", ["amoxicillin", "clavulanate", "penicillin"]),
    ("Co-amoxiclav 625mg", ["amoxicillin", "clavulanate", "penicillin"]),
    ("Acetaminophen 500 mg", ["paracetamol"]),
    ("Frusemide 40mg", ["furosemide"]),
    ("Glucose Anhydrous: 5 gm/100ml; Sodium Chloride: 0.9 gm/100ml", ["dextrose", "sodium chloride"]),
    ("Potassium Chloride 600mg", ["potassium chloride"]),
    ("Daclatasvir dihydrochloride eq. toDaclatasvir…………………...... 30mg", ["daclatasvir"]),
])
def test_compositions_are_read_into_canonical_generics(text, generics):
    parsed = norm.parse_composition(text, VOCAB)
    assert parsed.ok, parsed.unexplained
    assert parsed.generics == generics
    assert norm.is_fdc(parsed.generics) == (len([g for g in generics if g not in MARKERS]) >= 2)


@pytest.mark.parametrize("text", [
    "Atorvastatin 10mg, Calcium 500mg",            # a second ingredient, not a salt of the first
    "Losartan 50mg + Wonderdrugin 10mg",           # an ingredient nobody knows
    "Zinc sulfate 10mg L-Arginine 500mg",
    "Calcium 500mg + Vitamin D3 400IU",
    "Each dose contains purified capsular polysaccharide",
    "",
])
def test_a_composition_with_anything_unexplained_is_refused_not_guessed(text):
    parsed = norm.parse_composition(text, VOCAB)
    assert parsed.ok is False


def test_a_bare_salt_word_can_never_be_a_molecule():
    assert not (set(VOCAB.variants) & VOCAB.salts)
    for salt in ("sodium", "potassium", "calcium", "hydrochloride", "besylate", "maleate"):
        assert salt in VOCAB.salts and salt not in VOCAB.molecules
    for active_salt in ("potassium chloride", "sodium bicarbonate", "calcium gluconate", "calcium chloride",
                        "magnesium sulfate", "sodium chloride", "ferrous sulfate", "lithium carbonate"):
        assert active_salt in VOCAB.molecules, active_salt


@pytest.mark.parametrize("name, full, base", [
    ("Glucophage XR 1000mg", "glucophage xr", "glucophage"),
    ("Tab. Glucophage 500mg Tablet 50s", "glucophage", "glucophage"),
    ("Galvecta Plus 50/1000mg Tablets", "galvecta plus", "galvecta plus"),
    ("Arbi-A 100+5mg Tablet", "arbi a", "arbi a"),
    ("Panadol CF Caplets", "panadol cf", "panadol cf"),
    ("Co-Eziday 50/12.5", "co eziday", "co eziday"),
    ("DasavirTablet 90mg", "dasavir", "dasavir"),
    ("L-Epsi Tablets250mg", "l epsi", "l epsi"),
    ("ENOX INJECTION 60mg(Cont./Toll Mfg. With Scotmann)", "enox", "enox"),
])
def test_product_names_keep_the_words_that_change_the_molecules(name, full, base):
    parsed = norm.parse_product_name(name, VOCAB)
    assert (parsed.full_key, parsed.base_key) == (full, base)


def test_the_build_sets_aside_conflicts_and_shadowing_names():
    """A small made-up snapshot through the real build: what must be kept, merged and refused."""
    def row(n, name, composition, maker="Acme Pharma"):
        return {"page": 1, "row": n, "product_name": name, "composition": composition, "reg_number": f"{n:06d}",
                "manufacturer": maker, "licence": "", "category": "Essential Drugs", "pack_size": "10's",
                "price_pkr": "1.00", "effective_from": "01 Jan, 2026"}

    records = [
        row(1, "Zorvimet 500mg Tablet", "Metformin HCl 500mg"),
        row(2, "Zorvimet XR 1000mg Tablet", "Metformin Hydrochloride 1000mg"),            # same molecules: one brand
        row(3, "Zorvimet Plus 50/500 Tablet", "Sitagliptin 50mg + Metformin HCl 500mg"),  # different: its own brand
        row(4, "Quxalor 10mg Tablet", "Amlodipine Besylate 10mg"),
        row(5, "Quxalor 10mg Tablet", "Atenolol 50mg", "Other Labs"),                     # same name, other molecule
        row(6, "Brivokan 5mg Tablet", "Amlodipine 5mg"),
        row(7, "Brivokan H Tablet", "Amlodipine 5mg + Mysteriol 12.5mg"),                 # sibling cannot be read
        row(8, "Relief 500mg Tablet", "Paracetamol 500mg"),                               # an ordinary word
        row(9, "Metformin 500mg Tablet", "Metformin 500mg"),                              # generic-named
        row(10, "Dermovix Cream", "Betamethasone Valerate 0.1%"),                         # skin only
        row(11, "Galvecta 50mg Tablet", "Vildagliptin 50mg"),                             # a baseline brand, confirmed
    ]
    header = {"source": "drap_pharmaprice_index", "source_name": "t", "source_url": scrape.BASE_URL,
              "page_url_pattern": scrape.BASE_URL + "?page={page}", "scraped_at": "2026-12-22T00:00:00+00:00"}
    result = norm.build_formulary(header, records, VOCAB, BASELINE, norm.load_stopwords(), None, [])
    brands = result.runtime["brands"]
    added = {k: v for k, v in brands.items() if k not in BASELINE}
    assert set(added) == {"zorvimet", "zorvimet plus"}
    assert added["zorvimet"]["generics"] == ["metformin"] and added["zorvimet"]["is_fdc"] is False
    assert added["zorvimet plus"]["generics"] == ["metformin", "sitagliptin"] and added["zorvimet plus"]["is_fdc"] is True
    assert all(brands[k] == v for k, v in BASELINE.items())
    reasons = {item["name"]: item["reason"] for item in result.quarantine}
    assert reasons["quxalor"].startswith("conflicting compositions")
    assert reasons["brivokan h"].startswith("composition could not be read")
    assert reasons["brivokan"].startswith("a longer or related product name")
    assert "vocabulary" in reasons["relief"] or "ordinary" in reasons["relief"]
    assert "generic-named" in reasons["metformin"]
    assert reasons["dermovix"].startswith("topical-only")
    assert result.provenance["baseline"]["galvecta"]["drap_check"] == "confirmed"
    assert result.provenance["brands"]["zorvimet"]["reg_numbers"] == ["000001", "000002"]
    assert result.provenance["covered_by_shorter_name"] == ["zorvimet xr"]


MIN_ADDED_BRANDS = 5000
MIN_FDC = 700
MIN_MANUFACTURERS = 300
MIN_CATEGORIES = 60


def test_scrape_workflow_is_manual_only():
    """The source workflow may start by hand only: no schedule, no push or pull-request trigger.

    The DRAP job commits nothing. Only the FDA job may write, and only its one extract file.
    """
    text = (REPO / ".github" / "workflows" / "formulary-scrape.yml").read_text(encoding="utf-8")
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    top_level = [line.split(":")[0] for line in code if line and not line[0].isspace() and ":" in line]
    assert top_level.count("on") == 1
    start = code.index("on:")
    end = next(i for i in range(start + 1, len(code)) if code[i] and not code[i][0].isspace())
    triggers = [line.strip().rstrip(":") for line in code[start + 1 : end] if line.startswith("  ") and not line.startswith("   ")]
    assert triggers == ["workflow_dispatch"]
    body = "\n".join(code)
    assert "cron" not in body and "schedule:" not in body
    assert "\npermissions:\n  contents: read\n" in body            # the default for every job
    fda_start = code.index("  fda_ndc:")
    fda_end = code.index("  scrape:")
    fda_job, other_jobs = "\n".join(code[fda_start:fda_end]), "\n".join(code[fda_end:])
    assert "contents: write" not in other_jobs and "git push" not in other_jobs and "git commit" not in other_jobs
    assert fda_job.count("contents: write") == 1 and "refs/heads/main" in fda_job
    assert re.findall(r"git add (.+)", fda_job) == ["data/formulary/fda_ndc_brand_matches.json.gz"]


# ---------------------------------------------------------------------------
# Cross-market audit: DRAP against the US FDA NDC directory
# ---------------------------------------------------------------------------
TIER_1 = {"anacin", "lovenox", "qutenza"}
TIER_2 = {"atrovent", "epivir", "fungicure", "lamprene", "lidonex", "lipostat", "qulipta", "virex"}


def _audit_from_committed_files():
    vocab = norm.load_vocabulary()
    drap_listed = {k: v for k, v in PROVENANCE["baseline"].items() if v.get("drap_generics")}
    return norm.build_collisions(dict(PK_BRAND_DB), BASELINE, PROVENANCE["brands"], drap_listed, vocab)


def test_the_fda_audit_covers_every_brand_and_gives_these_tiers():
    table, found = _audit_from_committed_files()
    meta = found["meta"]
    assert meta["brands_audited"] == len(PK_BRAND_DB) == 6703
    assert (meta["brand_names_in_ndc"], meta["agree"], meta["not_comparable"]) == (78, 67, 0)
    assert {b for b, c in found["collisions"].items() if c["tier"] == 1} == TIER_1
    assert {b for b, c in found["collisions"].items() if c["tier"] == 2} == TIER_2
    assert (meta["tier_1"], meta["tier_2"]) == (len(TIER_1), len(TIER_2))
    # the runtime table and the report are exactly what the audit gives
    assert table == pk_brands.PK_BRAND_COLLISIONS and set(table) == TIER_1 | TIER_2
    assert {b: e["tier"] for b, e in table.items()} == {**dict.fromkeys(TIER_1, 1), **dict.fromkeys(TIER_2, 2)}
    assert fda_audit.REPORT_FILE.read_text(encoding="utf-8") == fda_audit.render_report(found, table) + "\n"
    # a Tier 1 name holds a hazard-class molecule on one side or the other
    hazards = fda_audit.hazard_molecules()
    for brand in TIER_1:
        assert found["collisions"][brand]["hazard_class_molecules"], brand
    for brand in TIER_2:
        sides = set(norm.molecules_of(found["collisions"][brand]["pakistan"]["generics"])) | {
            m for item in found["collisions"][brand]["fda"] for m in item["generics"] or []}
        assert not sides & set(hazards), brand
    assert set(DRUG_CLASSES["anticoagulant"]) <= set(hazards) and "misoprostol" in hazards and "digoxin" in hazards


def test_every_caution_is_built_from_the_two_registers_own_strings():
    extract = fda_audit.read_json_gz(fda_audit.EXTRACT_FILE)
    labelers = {r["labeler_name"] for r in extract["rows"]}
    for brand, entry in pk_brands.PK_BRAND_COLLISIONS.items():
        if brand == "lovenox":
            continue                                   # the maintainer's own sentence
        makers = " / ".join(PROVENANCE["brands"][brand]["manufacturers"])
        local = " + ".join(g.title() for g in PK_BRAND_DB[brand]["generics"] if g not in ("nsaid", "penicillin"))
        assert entry["international"]["manufacturer"] in labelers, brand
        assert entry["caution"] == fda_audit.CAUTION_TEMPLATE.format(
            brand=brand.title(), pakistan=local, maker=makers, abroad=entry["international"]["label"],
            labeler=entry["international"]["manufacturer"]), brand
        assert entry["pakistan"]["manufacturer"] == makers
    # FDA molecules are what the FDA prints, read through the vocabulary or the reviewed name list
    same_as, outside = fda_audit.load_fda_names()
    vocab = norm.load_vocabulary()
    for brand, entry in pk_brands.PK_BRAND_COLLISIONS.items():
        rows = [r for r in extract["rows"] if brand in r["matched_brands"]]
        read = {fda_audit.read_fda_row(r, vocab, same_as, outside)["molecules"] for r in rows}
        assert not entry["international"]["generics"] or tuple(entry["international"]["generics"]) in read, brand


def _mini_audit(rows, brand, generics):
    brands = {brand: {"generics": generics, "manufacturer": "Maker", "is_fdc": False, "category": "x"}}
    sides = {brand: {"generics": generics, "listing": "DRAP", "maker": "Maker", "reg_numbers": ["000001"], "product": brand}}
    rows = [{"matched_brands": [brand], "brand_name": brand.title(), "labeler_name": "Labeler", "product_ndc": "1-1",
             "products": 1, "route": [], "marketing_category": "NDA", **row} for row in rows]
    return fda_audit.audit(brands, sides, {"meta": {}, "rows": rows}, norm.load_vocabulary())


def test_a_different_salt_agrees_and_an_unread_fda_name_is_never_a_collision():
    nsaid = ["diclofenac", "nsaid"]
    # salts: DRAP's diclofenac sodium against the FDA's potassium salt is the same molecule
    for printed in ("DICLOFENAC POTASSIUM", "DICLOFENAC SODIUM"):
        found = _mini_audit([{"active_ingredients": [printed]}], "zzbrand", nsaid)
        assert found["agree"] == ["zzbrand"] and not found["collisions"], printed
    for printed, molecule in (("AMLODIPINE BESYLATE", "amlodipine"), ("ATORVASTATIN CALCIUM TRIHYDRATE", "atorvastatin"),
                              ("TENOFOVIR DISOPROXIL FUMARATE", "tenofovir")):
        assert _mini_audit([{"active_ingredients": [printed]}], "zzbrand", [molecule])["agree"] == ["zzbrand"], printed
    # a salt word the vocabulary does not know leaves the product unread, never a mismatch
    odd_salt = _mini_audit([{"active_ingredients": ["DICLOFENAC ZZSALTIUM"]}], "zzbrand", nsaid)
    assert not odd_salt["collisions"] and list(odd_salt["not_comparable"]) == ["zzbrand"]
    # national names: the FDA's acetaminophen and albuterol are paracetamol and salbutamol
    assert _mini_audit([{"active_ingredients": ["ACETAMINOPHEN"]}], "zzbrand", ["paracetamol"])["agree"] == ["zzbrand"]
    assert _mini_audit([{"active_ingredients": ["ALBUTEROL SULFATE"]}], "zzbrand", ["salbutamol"])["agree"] == ["zzbrand"]
    # one agreeing product among several is agreement
    mixed = _mini_audit([{"active_ingredients": ["IBUPROFEN"]}, {"active_ingredients": ["DICLOFENAC SODIUM"]}], "zzbrand", nsaid)
    assert mixed["agree"] == ["zzbrand"]
    # a name the vocabulary cannot read gives no verdict at all
    unread = _mini_audit([{"active_ingredients": ["ZZNOTADRUGIUM CITRATE"]}], "zzbrand", nsaid)
    assert not unread["collisions"] and not unread["agree"] and list(unread["not_comparable"]) == ["zzbrand"]
    # a genuine mismatch, tiered by the hazard classes on either side
    tier1 = _mini_audit([{"active_ingredients": ["LORATADINE"]}], "zzbrand", nsaid)["collisions"]["zzbrand"]
    assert tier1["tier"] == 1 and tier1["hazard_class_molecules"][0]["side"] == "Pakistan"
    tier1b = _mini_audit([{"active_ingredients": ["WARFARIN SODIUM"]}], "zzbrand", ["loratadine"])["collisions"]["zzbrand"]
    assert tier1b["tier"] == 1 and tier1b["hazard_class_molecules"][0] == {"molecule": "warfarin", "class": "anticoagulant", "side": "FDA"}
    assert _mini_audit([{"active_ingredients": ["CETIRIZINE HYDROCHLORIDE"]}], "zzbrand", ["loratadine"])["collisions"]["zzbrand"]["tier"] == 2
    # a kit prints its drug on the generic name line; a homeopathic product is a mismatch with no molecules
    kit = _mini_audit([{"active_ingredients": [], "generic_name": "capsaicin"}], "zzbrand", ["loratadine"])["collisions"]["zzbrand"]
    assert kit["fda"][0]["generics"] == ["capsaicin"] and kit["fda"][0]["read_from"] == "generic_name"
    homeo = _mini_audit([{"active_ingredients": ["ARNICA MONTANA"], "marketing_category": "UNAPPROVED HOMEOPATHIC"}],
                        "zzbrand", ["loratadine"])["collisions"]["zzbrand"]
    assert homeo["fda"][0]["generics"] is None and homeo["fda"][0]["label"] == "a homeopathic product"


def test_the_fda_data_kept_in_git_is_small_and_only_names_formulary_brands():
    extract = fda_audit.read_json_gz(fda_audit.EXTRACT_FILE)
    assert fda_audit.EXTRACT_FILE.stat().st_size < 50_000                 # the 27 MB bulk file is never kept
    assert extract["meta"]["ndc_records_read"] > 100_000 and extract["meta"]["source_url"].startswith("https://open.fda.gov/")
    assert all(set(r["matched_brands"]) <= set(PK_BRAND_DB) for r in extract["rows"])
    tracked = [p.name for p in (REPO / "data" / "formulary").iterdir()]
    assert not [n for n in tracked if "drug-ndc" in n or n.endswith(".zip")]
    assert (REPO / "android" / "app" / "src" / "main" / "assets" / "pk_brands.js").stat().st_size < 1_200_000
    # the fetch refuses any host but the FDA's own
    with pytest.raises(ValueError):
        fda_audit._fda_get("https://example.org/drug-ndc.json.zip")


def test_tier_1_brands_resolve_to_their_signed_off_default_and_show_the_caution():
    # Qutenza is quetiapine in DRAP: the same verdicts as a quetiapine brand with no collision.
    for chart in ("68M with digoxin toxicity, digoxin level 3.1 today, K+ 4.0, eGFR 70.", _CLEAR_CHART):
        ours = evaluate_order_set_v3_4(chart, _order("Tab. Qutenza 25 mg PO HS"))
        same = evaluate_order_set_v3_4(chart, _order("Tab. Seroquel 25 mg PO HS"))
        assert ours["audit_status"] == same["audit_status"], chart
        assert [v.replace("qutenza", "seroquel") for v in ours["violations"]] == same["violations"]
    assert resolve_pakistani_brands("Tab. Qutenza 25 mg PO HS")["resolved_generics"] == ["quetiapine"]
    hits = pk_brands.find_cross_market_collisions("Tab. Anacin 500 mg PO BD")
    assert len(hits) == 1 and "Aspirin + Caffeine" in hits[0]["caution"] and "Ciprofloxacin" in hits[0]["caution"]
    for brand in TIER_1:
        assert rt.cross_market_collision_flags(_order(f"{brand.title()} 1 dose")) == [f"{rt.COLLISION_TAG}:{brand.title()} 1 dose"]


_BLEED_CHART = "70M on warfarin with melena. INR 6.2, Hb 7.1 today."


def test_anacin_is_shown_as_ciprofloxacin_and_checked_as_aspirin_too():
    """The maintainer's sign-off: both drugs' hazard rules apply, so neither is missed."""
    entry = pk_brands.PK_BRAND_COLLISIONS["anacin"]
    assert entry["hazard_rules"] == "both" and entry["default_reading"] == "pakistan"
    assert entry["pakistan"]["generics"] == ["ciprofloxacin"] == PK_BRAND_DB["anacin"]["generics"]
    assert entry["international"]["generics"] == ["aspirin", "caffeine"]
    resolved = resolve_pakistani_brands("Tab. Anacin 500 mg PO BD")
    # shown as the DRAP product ...
    assert resolved["detected_brands"] == [{"brand": "Anacin", **PK_BRAND_DB["anacin"]}]
    # ... while the rules see both registers' molecules
    assert resolved["resolved_generics"] == ["aspirin", "caffeine", "ciprofloxacin"]
    # the aspirin rule fires exactly as it does for a plain aspirin brand
    ours = evaluate_order_set_v3_4(_BLEED_CHART, _order("Tab. Anacin 500 mg PO BD"))
    aspirin = evaluate_order_set_v3_4(_BLEED_CHART, _order("Tab. Disprin 300 mg PO OD"))
    assert ours["audit_status"] == aspirin["audit_status"] == "blocked"
    assert "banned_class_antiplatelet:aspirin" in ours["violations"] and ours["violations"] == aspirin["violations"]
    # a ciprofloxacin brand with no collision is not blocked there: the block comes from the second reading
    assert evaluate_order_set_v3_4(_BLEED_CHART, _order("Tab. Novidat 500 mg PO BD"))["audit_status"] != "blocked"
    # with no hazard in the chart it is a caution, not a block
    assert evaluate_order_set_v3_4(_CLEAR_CHART, _order("Tab. Anacin 500 mg PO BD"))["violations"] == []
    # only a reviewed decision switches this on; every other collision brand is checked as one drug
    both = {b for b, e in pk_brands.PK_BRAND_COLLISIONS.items() if e.get("hazard_rules")}
    assert both == {"anacin"}
    for brand, e in pk_brands.PK_BRAND_COLLISIONS.items():
        if brand not in both:
            default = e[e["default_reading"]]["generics"]
            assert resolve_pakistani_brands(f"{brand.title()} 1 dose")["resolved_generics"] == sorted(set(default)), brand


def test_the_streamlit_audit_blocks_anacin_in_a_bleed_and_keeps_the_caution():
    pytest.importorskip("streamlit")
    import app

    blocked = app.run_unified_clinical_audit(_BLEED_CHART, _order("Tab. Anacin 500 mg PO BD"))
    card = blocked["order_cards"][0]
    assert blocked["unified_status"] == "blocked" and card["badge"] == "STOP"
    assert card["lasa"] == pk_brands.PK_BRAND_COLLISIONS["anacin"]["caution"]
    clear = app.run_unified_clinical_audit(_CLEAR_CHART, _order("Tab. Anacin 500 mg PO BD"))
    assert clear["unified_status"] == "caution" and clear["order_cards"][0]["badge"] == "CAUTION"
    assert clear["allowlist_flags"] == []


@needs_node
def test_python_and_android_apply_both_rules_to_anacin_the_same_way():
    from tests.test_python_js_parity import run_core, run_js

    texts = ["Tab. Anacin 500 mg PO BD", "Anacin", "Hold Anacin", "Tab. Qutenza 25 mg PO HS", "Tab. Novidat 500 mg PO BD"]
    js = run_core(f"{json.dumps(texts)}.map(t => resolvePakistaniBrands(t))")
    for text, theirs in zip(texts, js):
        ours = resolve_pakistani_brands(text)
        assert (ours["resolved_generics"], ours["detected_brands"], ours["expanded_text"]) == (
            theirs["resolved_generics"], theirs["detected_brands"], theirs["expanded_text"]), text
    cases = [{"ctx": _BLEED_CHART, "actions": _order("Tab. Anacin 500 mg PO BD")},
             {"ctx": _CLEAR_CHART, "actions": _order("Tab. Anacin 500 mg PO BD")}]
    blocked, clear = run_js(cases)
    assert blocked["status"] == "blocked" and blocked["cards"][0][1] == "STOP"
    assert [c[4] for c in blocked["brandCautions"]] == [pk_brands.PK_BRAND_COLLISIONS["anacin"]["caution"]]
    assert clear["status"] == "caution" and clear["cards"][0][1] == "CAUTION" and clear["allowlist"] == []
