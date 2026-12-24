"""Every finding of the pre-submission audit (25 December 2026), as a probe on all three surfaces.

Each probe runs through the Streamlit app's full audit (``app.run_unified_clinical_audit``) and
through the Android page's own JavaScript under Node, and both must give the same verdict, the
same codes and the same unread lines. The widget crashes are driven with ``AppTest``.
"""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

import pytest

from src.inference import clinguard_runtime as rt
from src.rewards import drug_vocabulary as vocab
from src.rewards import rule_scope
from src.rewards.clinical_safety_v2 import (
    DRUG_CLASSES,
    lab_status,
    parse_free_text_orders_detailed,
)
from src.rewards.pk_brands import PK_BRAND_DB, resolve_pakistani_brands
from tests.test_python_js_parity import run_core

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "android" / "app" / "src" / "main" / "assets" / "index.html").read_text(encoding="utf-8")
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")

MIXED = "Mixed hold and start actions on one line — put each order on its own line"
PANADOL = "Tab. Panadol 500 mg PO q6h"
GLUCOPHAGE = "Tab. Glucophage 500 mg PO BD"
STOP, LABS, CAUTION, CLEAR = "blocked", "abstain_missing_data", "caution", "passed"


def _app():
    """app.py as a module. Imported on use: at import it runs the page once, without a server."""
    import app

    return app


def allergy(molecule: str) -> str:
    return f"banned_drug:documented_allergy_{molecule}"


# (note, orders, verdict, codes that must be present among violations and cautions)
PROBES: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    # C1: a documented reaction to an ordered drug
    "c1_paracetamol": ("48M. Severe anaphylaxis to paracetamol. Today eGFR 90.", PANADOL, STOP, (allergy("paracetamol"),)),
    "c1_sulfa": ("72M. Sulfa allergy (rash). Today eGFR 90, K+ 4.0.", "Tab. Cotrimoxazole 960 mg PO BD", STOP, (allergy("sulfamethoxazole"),)),
    "c1_nsaid": ("50F. NSAID anaphylaxis. Today eGFR 90.", "Tab. Brufen 400 mg PO TDS", STOP, (allergy("ibuprofen"),)),
    "c1_cephalosporin": ("50F. Cephalosporin allergy. Today eGFR 90.", "Inj. Ceftriaxone 1 g IV OD", STOP, (allergy("ceftriaxone"),)),
    "c1_vancomycin": ("50F. Vancomycin anaphylaxis. Today eGFR 90.", "Inj. Vancomycin 1 g IV q12h", STOP, (allergy("vancomycin"),)),
    "c1_brand_named": ("48M. Panadol - angioedema 2019.", "Tab. Paracetamol 500 mg PO", STOP, (allergy("paracetamol"),)),
    "c1_penicillin_still_stops": ("62M. Penicillin anaphylaxis.", "Inj. Augmentin 1.2 g IV", STOP, ()),
    "c1_exception_reinstates": ("48M. No known allergies except paracetamol.", PANADOL, STOP, (allergy("paracetamol"),)),
    # C1 controls: a denial or a relative's reaction never stops the order
    "c1_other_drug": ("48M. Severe anaphylaxis to paracetamol. Today eGFR 90, K+ 4.0.", "Tab. Sofvasc 5 mg PO OD", CLEAR, ()),
    "c1_nkda": ("48M. NKDA. On Panadol.", PANADOL, CLEAR, ()),
    "c1_not_to_this_one": ("48M. Allergic to sulfa, not to paracetamol.", PANADOL, CAUTION, (allergy("paracetamol"),)),
    "c1_not_to_the_other": ("48M. Allergic to paracetamol, not to sulfa.", PANADOL, STOP, (allergy("paracetamol"),)),
    # C2: the same molecule twice, by brand, generic or synonym
    "c2_panadol_paracetamol": ("48M.", "Tab. Panadol 500 mg PO\nTab. Paracetamol 500 mg PO", STOP, ("duplicate_active_molecule:paracetamol",)),
    "c2_synonym": ("48M.", "Tab. Panadol 500 mg PO\nTab. Acetaminophen 500 mg PO", STOP, ("duplicate_active_molecule:paracetamol",)),
    "c2_two_insulins": ("48M.", "Inj. Insulin 10 units SC\nInj. Insulin 6 units SC", CLEAR, ()),
    # C4: comparators and the unit's own number
    "c4_lt_tight": ("65F. T2DM. Today eGFR <30.", GLUCOPHAGE, STOP, ()),
    "c4_lt_spaced": ("65F. T2DM. Today eGFR < 30.", GLUCOPHAGE, STOP, ()),
    "c4_lt_unit": ("65F. T2DM. Today eGFR < 30 mL/min/1.73 m².", GLUCOPHAGE, STOP, ()),
    "c4_unit_low": ("65F. T2DM. Today eGFR 18 mL/min/1.73 m².", GLUCOPHAGE, STOP, ()),
    "c4_unit_normal": ("65F. T2DM. Today eGFR 80 mL/min/1.73 m².", GLUCOPHAGE, CLEAR, ()),
    "c4_gt": ("65F. T2DM. Today eGFR >60 mL/min/1.73 m2.", GLUCOPHAGE, CLEAR, ()),
    "c4_potassium_gt": ("65F. Today K+ >5.5, eGFR 80.", "Tab. Eziday 50 mg PO OD", STOP, ()),
    # C5: nothing on the input may be skipped in silence
    "c5_mixed": ("65F. T2DM. Today eGFR 80.", f"{PANADOL}\nHold Galvecta and start Glucophage 500 mg PO BD", CAUTION, ()),
    "c5_bare_hold": ("48M.", f"{PANADOL}\nHold", CAUTION, ()),
    # C7: an ingredient no rule covers
    "c7_acitretin": ("30F. 24 weeks pregnant.", "Cap. Acitretin 25 mg PO OD", CAUTION, ("identity_only_unassessed:acitretin",)),
    "c7_named_in_the_chart": ("30F. 24 weeks pregnant. Home meds: Methotrexate.", "Tab. Methotrexate 10 mg PO weekly", CAUTION,
                              ("identity_only_unassessed:methotrexate",)),
    # H3: the hard stop outranks the conflict and both are reported
    "h3_priority": ("66M. NKDA. Penicillin rash. Today eGFR 18.", f"Inj. Augmentin 1.2 g IV\n{GLUCOPHAGE}", STOP, ()),
    "h3_missing_labs": ("66M. T2DM.", GLUCOPHAGE, LABS, ()),
}


def audit(note: str, orders: str) -> tuple[dict, dict]:
    parsed = parse_free_text_orders_detailed(orders)
    return _app().run_unified_clinical_audit(note, parsed["actions"], dropped_lines=parsed["dropped_lines"]), parsed


@pytest.fixture(scope="module")
def android() -> dict[str, dict]:
    cases = json.dumps([[k, note, orders] for k, (note, orders, _, _) in PROBES.items()])
    rows = run_core(
        f"({cases}).map(([k, note, orders]) => {{"
        " const p = parseFreeTextOrdersDetailed(orders);"
        " const r = evaluateUniversalSafety(note, p.actions, false, p.dropped_lines);"
        " return { key: k, status: r.audit_status, violations: r.violations, cautions: r.cautions || [],"
        "   missing: r.missing_critical_labs, conflict: !!r.allergy_conflict, dropped: p.dropped_lines,"
        "   note: r.audit_status === 'incomplete' ? '' : buildAuditNote(p.actions, r) }; })"
    )
    return {row["key"]: row for row in rows}


@pytest.mark.parametrize("key", list(PROBES))
def test_probe_verdict_in_python(key):
    note, orders, verdict, codes = PROBES[key]
    result, _ = audit(note, orders)
    assert result["unified_status"] == verdict, (result["violations"], result["cautions"], result["missing_critical_labs"])
    assert set(codes) <= set(result["violations"]) | set(result["cautions"])


@needs_node
@pytest.mark.parametrize("key", list(PROBES))
def test_probe_verdict_is_the_same_on_android(key, android):
    note, orders, verdict, _ = PROBES[key]
    result, parsed = audit(note, orders)
    js = android[key]
    assert js["status"] == verdict == result["unified_status"]
    assert sorted(js["violations"]) == sorted(result["violations"])
    assert sorted(js["cautions"]) == sorted(result["cautions"])
    assert sorted(js["missing"]) == sorted(result["missing_critical_labs"])
    assert js["conflict"] == result["allergy_conflict"]
    assert [(d["line"], d["reason"]) for d in js["dropped"]] == [(d["line"], d["reason"]) for d in parsed["dropped_lines"]]


# --- C1 controls -----------------------------------------------------------
@pytest.mark.parametrize("note", [
    "48M. No allergy to paracetamol.", "48M. Denies paracetamol allergy.", "48M. Father had paracetamol rash.",
    "48M. Mother allergic to paracetamol.", "48M. Allergic to sulfa, not to paracetamol.",
])
def test_c1_a_denied_or_family_reaction_is_never_a_hard_stop(note):
    result, _ = audit(note, PANADOL)
    assert result["unified_status"] in (CLEAR, CAUTION)
    assert not [v for v in result["violations"] if "documented_allergy" in v]


def test_c1_a_drug_the_patient_only_takes_is_not_an_allergen():
    result, _ = audit("72M. On warfarin, sulfa allergy. Today INR 2.0, Hb 13, eGFR 90.", "Tab. Warfarin 5 mg PO OD")
    assert not [v for v in result["violations"] + result["cautions"] if "documented_allergy" in v]


# --- C2, Augmentin ---------------------------------------------------------
def test_class_tags_are_never_a_duplicate_or_a_displayed_ingredient():
    entry = PK_BRAND_DB["augmentin"]
    assert vocab.display_ingredients(entry["generics"]) == ["amoxicillin", "clavulanate"]
    result, _ = audit("48M. Today eGFR 90.", "Inj. Augmentin 1.2 g IV")
    assert "Augmentin -> amoxicillin + clavulanate" in _app().build_clinical_note("48M", result, [])
    cards = _app().render_brand_xray_cards(resolve_pakistani_brands("Augmentin")["detected_brands"])
    assert "Amoxicillin" in cards and "Clavulanate" in cards and ">Penicillin<" not in cards
    result, _ = audit("48M. Today eGFR 90.", "Inj. Augmentin 1.2 g IV\nInj. Tazocin 4.5 g IV")
    assert not [v for v in result["violations"] if v.endswith((":penicillin", ":nsaid"))]


@needs_node
def test_augmentin_shows_two_ingredients_on_android():
    assert run_core('displayIngredients(PK_BRAND_DB["augmentin"].generics)') == ["amoxicillin", "clavulanate"]


# --- C4 --------------------------------------------------------------------
def test_c4_the_body_surface_area_is_never_read_as_a_result():
    assert lab_status("egfr", "eGFR 80 mL/min/1.73 m²").value == 80
    assert lab_status("egfr", "Today eGFR (mL/min/1.73 m²): 22").value == 22


# --- C5 --------------------------------------------------------------------
def test_c5_a_mixed_line_is_rejected_whole_with_its_reason():
    parsed = parse_free_text_orders_detailed("Hold Galvecta and start Glucophage 500 mg PO BD")
    assert parsed["actions"] == [] and [d["reason"] for d in parsed["dropped_lines"]] == [MIXED]
    # a condition on one drug is not a second order
    parsed = parse_free_text_orders_detailed("Tab. Sofvasc 5 mg daily, hold if SBP <90")
    assert len(parsed["actions"]) == 1 and parsed["dropped_lines"] == []


def test_c5_a_dropped_line_is_a_finding_on_the_screen_and_in_the_note():
    result, parsed = audit("48M.", f"{PANADOL}\nHold")
    assert _app().caution_headline(result)[0] == "1 line(s) not checked"
    assert "Line 2 Was Not Checked" in _app().build_clinical_note("48M.", result, parsed["actions"])


# --- C7 --------------------------------------------------------------------
UNCOVERED = sorted(b for b, e in PK_BRAND_DB.items() if any(g.lower() not in rt._RULE_COVERED_MOLECULES for g in e["generics"]))


@needs_node
def test_c7_an_uncovered_brand_in_pregnancy_is_a_caution_on_both():
    brand = next(b for b in UNCOVERED if PK_BRAND_DB[b]["generics"] == ["acitretin"])
    order = f"Cap. {brand.title()} 25 mg PO OD"
    result, parsed = audit("30F. 24 weeks pregnant.", order)
    tag = f"{rule_scope.IDENTITY_ONLY_TAG}:acitretin"
    assert result["unified_status"] == CAUTION and tag in result["cautions"]
    assert rule_scope.IDENTITY_ONLY_TEXT in _app().build_clinical_note("", result, parsed["actions"])
    js = run_core(f"(r => [r.audit_status, r.cautions])(evaluateUniversalSafety('30F. 24 weeks pregnant.', {json.dumps(parsed['actions'])}))")
    assert js[0] == CAUTION and tag in js[1]


def test_c7_the_runtime_does_not_call_an_uncovered_order_approved():
    order = [{"action": "place_medication_order", "target": "Cap. Acitretin 25 mg PO OD", "reason": "psoriasis"}]
    thought = "Psoriasis in a man with normal renal function today. " * 6
    completion = f"<think>\n{thought}\n</think>\n<actions>\n{json.dumps(order)}\n</actions>"
    out = rt.run_clinguard_guardrail("30M psoriasis. eGFR 90 today.", "Start Cap. Acitretin 25 mg.", lambda _messages: completion)
    assert "approved_with_cautions" in repr(out)


def test_c7_the_safe_vibration_needs_a_clean_pass():
    calls = [line.strip() for line in PAGE.splitlines() if "ClinGuardNative.vibrateSafe()" in line]
    assert calls and all('status === "passed"' in line for line in calls)


def test_the_formulary_denominator_is_the_published_one():
    assert (len(PK_BRAND_DB), len(PK_BRAND_DB) - len(UNCOVERED), len(UNCOVERED)) == (6703, 2868, 3835)
    assert all(e["generics"] for e in PK_BRAND_DB.values())
    assert _app().rule_coverage_counts() == (2868, 3835)


# --- H3 and the export -----------------------------------------------------
def _export_checks(status: str, text: str) -> None:
    assert ("Dose ceiling & full DDI not assessed" in text) is (status != STOP)
    for banned in ("verified safe", "safe to proceed"):
        assert banned not in text.lower()


@pytest.mark.parametrize("key", list(PROBES))
def test_h3_the_note_carries_every_finding_on_the_screen(key):
    note, orders, _, _ = PROBES[key]
    result, parsed = audit(note, orders)
    text = _app().build_clinical_note(note, result, parsed["actions"])
    for finding in result["dedup_findings"]:
        assert finding["title"] in text
    for code in result["violations"] + result["cautions"]:
        assert code in text
    assert text.count("- ") >= len(result["missing_critical_labs"])
    _export_checks(result["unified_status"], text)


@needs_node
@pytest.mark.parametrize("key", list(PROBES))
def test_h3_the_android_note_carries_the_same(key, android):
    js = android[key]
    for code in js["violations"] + js["cautions"]:
        assert code in js["note"]
    _export_checks(js["status"], js["note"])


def test_h3_a_stop_still_lists_the_allergy_conflict():
    note, orders, _, _ = PROBES["h3_priority"]
    result, parsed = audit(note, orders)
    assert result["allergy_conflict"] and any("metformin" in v for v in result["violations"])
    text = _app().build_clinical_note(note, result, parsed["actions"])
    assert "BLOCKED" in text and "METFORMIN" in text and "Allergy" in text


# --- one vocabulary --------------------------------------------------------
@needs_node
def test_the_android_page_holds_the_same_drug_tables():
    js = run_core("({tags: [...CLASS_TAGS], syn: MOLECULE_SYNONYMS, not: [...NOT_A_MOLECULE], rep: [...REPEATABLE_MOLECULES],"
                  " words: FAMILY_WORDS, fam: Object.fromEntries(Object.entries(ALLERGY_FAMILIES).map(([k, v]) => [k, [...v].sort()]))})")
    assert set(js["tags"]) == vocab.CLASS_TAGS
    assert js["syn"] == {k: list(v) for k, v in vocab.MOLECULE_SYNONYMS.items()}
    assert set(js["not"]) == vocab.NOT_A_MOLECULE and set(js["rep"]) == vocab.REPEATABLE_MOLECULES
    assert js["words"] == {k: list(v) for k, v in vocab.FAMILY_WORDS.items()}
    assert js["fam"] == {k: sorted(v) for k, v in vocab.allergy_families(DRUG_CLASSES).items()}


# --- the Streamlit page ----------------------------------------------------
@pytest.fixture
def page():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception
    return at


def _click(at, label):
    next(b for b in at.button if b.label == label).click()
    at.run()
    assert not at.exception, label
    return at


def _pick(at, name):
    next(s for s in at.selectbox if s.label == "Sample Case").set_value(name).run()
    assert not at.exception
    return at


def _shown(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _assert_empty(at):
    state = at.session_state
    assert state["cg_ctx_input"] == "" and state["cg_ord_input"] == ""
    assert not state["cg_quick_flags"] and state["ocr_draft"] is None and state["cg_last_audit"] is None


def test_clear_and_ocr_draft_never_crash_the_page(page):
    """The audit's path: preset, edit, check, clear, OCR draft, another preset, clear."""
    names = [n for n in next(s for s in page.selectbox if s.label == "Sample Case").options if not n.startswith("Custom")]
    _pick(page, names[0])
    page.text_area(key="cg_ord_input").set_value(PANADOL).run()
    page.get("button_group")[0].set_value([page.get("button_group")[0].options[0]]).run()
    assert not page.exception
    _click(page, "Check Safety")
    assert page.session_state["cg_last_audit"]
    round_before = page.session_state["cg_upload_round"]
    _click(page, "Clear")
    _assert_empty(page)
    assert page.session_state["cg_upload_round"] == round_before + 1, "the attached photo must go too"

    page.toggle(key="cg_ocr_opt_in").set_value(True)
    page.session_state["ocr_draft"] = {
        "transcription": "Tab Panadol 500 mg", "model_used": "synthetic", "dropped_actions": [],
        "valid_actions": [{"action": "place_medication_order", "target": "Tab. Panadol 500 mg", "reason": "OCR"}],
    }
    page.run()
    assert not page.exception
    _click(page, "Load OCR orders")
    assert "Panadol" in page.session_state["cg_ord_input"]
    assert page.session_state["cg_last_audit"] is None, "a loaded draft is not a checked one"
    _click(page, "Check Safety")

    _pick(page, names[1])
    assert page.session_state["cg_ord_input"]
    _click(page, "Clear")
    _assert_empty(page)


def test_no_uploader_exists_before_the_opt_in(page):
    assert not page.get("file_uploader") and not page.get("camera_input")
    page.toggle(key="cg_ocr_opt_in").set_value(True).run()
    assert not page.exception
    assert page.get("file_uploader")
    assert any(rule_scope.PHOTO_NOTICE in w.value for w in page.warning), "the notice stands beside the uploader"
    page.toggle(key="cg_ocr_opt_in").set_value(False).run()
    assert not page.get("file_uploader")


def test_a_lone_hold_does_not_crash_the_page(page):
    page.text_area(key="cg_ord_input").set_value("Hold").run()
    _click(page, "Check Safety")
    assert "INCOMPLETE" in _shown(page)


def test_a_dropped_line_never_shows_the_green_verdict(page):
    page.text_area(key="cg_ord_input").set_value(f"{PANADOL}\nHold").run()
    _click(page, "Check Safety")
    shown = re.sub(r"\s+", " ", _shown(page))
    assert re.search(r'cg-vpill warn"><span class="cg-vdot"></span>\s*CAUTION<', shown)
    assert 'cg-vpill safe"' not in shown
    assert rule_scope.NOT_ASSESSED_NOTE in html.unescape(shown)
