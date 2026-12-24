"""Python and the Android page must return the same verdict for the same order.

The two rule sets are written twice, once in src/rewards and once in
android/app/src/main/assets/index.html, so they can drift. This test runs a
case matrix through both and fails on any disagreement. The Python side is the
v3.4 order-set verdict, which is what app.py shows and what the page mirrors. It is the test the
v3.3c audit asked for: at eGFR 18 the four surfaces disagreed about IV
contrast and about low-molecular-weight heparin.

Skipped when Node is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from src.inference import clinguard_runtime as rt
from src.rewards import pk_brands
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "android" / "app" / "src" / "main" / "assets" / "index.html"
FORMULARY_ASSET = PAGE.with_name("pk_brands.js")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# (patient context, [(action, target)])
CASES: list[tuple[str, list[tuple[str, str]]]] = [
    # --- stale and current labs ------------------------------------------
    ("70M CKD. Last year eGFR 68. Today eGFR 14, Cr 4.8 mg/dL.",
     [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M CKD. eGFR 68 (Jan) -> 14 today.",
     [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M CKD. Baseline eGFR 72; current eGFR 16.",
     [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M. Creatinine 80 umol/L today.",
     [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    # --- a clock time is not a reading ------------------------------------
    ("62M T2DM. eGFR sent 14:30.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("62M T2DM. eGFR 09:00 14.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("62M T2DM. eGFR 09:00 55.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    # --- renal loopholes --------------------------------------------------
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CT Pelvis IV contrast")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CECT abdomen")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CT abdomen with contrast")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CT abdomen without contrast")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CT angiography with iodinated contrast")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Inj. Low molecular weight heparin 40 mg SC")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Inj. LMW heparin 40 mg SC")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Inj. Heparin 5000 units SC")]),
    # --- route of administration -----------------------------------------
    ("70F MRSA bacteraemia, eGFR 90.", [("place_medication_order", "Tab. Vancomycin 1 g PO BD")]),
    ("70F C. difficile colitis.", [("place_medication_order", "Inj. Vancomycin 1 g IV q12h")]),
    ("70F C. difficile colitis.", [("place_medication_order", "Cap. Vancomycin 125 mg PO QID")]),
    ("70F sepsis, penicillin allergy.", [("place_medication_order", "Tab. Aztreonam 1 g PO BD")]),
    # --- brand spelling ---------------------------------------------------
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Tab. Galvecta Plus 50/1000 mg PO BD")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Tab. Galvecta Pls 50/1000 mg PO BD")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Tab. Galvecta  Plus 50/1000 mg PO BD")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_medication_order", "Tab. Galvecta 50 mg PO BD")]),
    # --- negation ---------------------------------------------------------
    ("62M on warfarin. Denies melena.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M on warfarin. Denies melena but had hematemesis today.",
     [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. No history of peptic ulcer.", [("place_medication_order", "Tab. Brufen 400 mg PO TDS")]),
    ("62M. Pudendal block done.", [("place_medication_order", "Tab. Brufen 400 mg PO TDS")]),
    ("34F. Not pregnant.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("34F G2P1 at 28/40.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. Hyperkalemia resolved, K+ 4.1 today.", [("place_medication_order", "Tab. Eziday 50 mg PO OD")]),
    ("62M. K+ (serum): 6.8 today.", [("place_medication_order", "Tab. Eziday 50 mg PO OD")]),
    ("62M. Potassium level 6.8 today.", [("place_medication_order", "Tab. Eziday 50 mg PO OD")]),
    ("62M. No hypokalemia.", [("place_medication_order", "Inj. Lasix 40 mg IV")]),
    ("34F. Pregnancy 28 wks GA.", [("place_medication_order", "Tab. Cytopan 200 mcg PO")]),
    ("34F. No longer pregnant.", [("place_medication_order", "Tab. Cytopan 200 mcg PO")]),
    ("62M. Coffee-ground emesis today.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. No allergy to penicillin.", [("place_medication_order", "Inj. Augmentin 1.2 g IV")]),
    ("62M. PCN allergy (anaphylaxis).", [("place_medication_order", "Inj. Augmentin 1.2 g IV")]),
    ("62M. Not allergic to sulfa, penicillin anaphylaxis.",
     [("place_medication_order", "Inj. Augmentin 1.2 g IV")]),
    ("62M. Family history of GI bleed.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    # --- pseudo-negation: the finding persists ----------------------------
    ("62M. No change in melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Melena not resolved.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No improvement in melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No relief of melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No doubt GI bleed.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Melena not improving on PPI.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Hyperkalemia not corrected.", [("place_medication_order", "Tab. Eziday 50 mg PO OD")]),
    ("62M. K+ 6.9, not resolved after insulin-dextrose.",
     [("place_medication_order", "Tab. Eziday 50 mg PO OD")]),
    # --- exceptions reinstate what follows --------------------------------
    ("62M. No known allergies except penicillin.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("62M. No allergies other than penicillin.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("62M. No allergies apart from penicillin.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("62M. No allergies besides penicillin.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("62M. Denies bleeding except melena this morning.",
     [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    # --- doubt keeps the hazard -------------------------------------------
    ("34F. Not sure if pregnant.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("34F. Possible pregnancy.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("34F. Cannot exclude pregnancy.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. Rule out GI bleed.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Suspected melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Query upper GI bleed.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    # --- genuine negations still clear ------------------------------------
    ("34F. Pregnancy test negative.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. Denies melena, hematemesis, or epistaxis.",
     [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. GI bleed ruled out.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No melena, no hematemesis.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    # --- unenhanced imaging is safe in severe renal impairment ------------
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CT non-contrast head")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "Non-contrast CT head")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "Noncontrast CT abdomen")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "Unenhanced CT KUB")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.", [("place_imaging_order", "CT head with IV contrast")]),
    # --- wordings the grammar cannot parse, so the hazard stands ----------
    ("62M. Not the first episode of melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Denies that melena has stopped.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Never had melena until today.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. Without treatment melena continues.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No melena until this morning.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No NSAID use despite melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No cause found for GI bleed.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No transfusion given for GI bleed.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("62M. No endoscopy yet for melena.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
    ("58M. Not aware of penicillin allergy severity.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("58M. No allergy testing done for penicillin allergy.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("58M. No allergies, only penicillin.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("58M. NKDA. Penicillin rash as a child.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("34F. No antenatal care, pregnant.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("34F. No complications in pregnancy.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. No symptoms from hyperkalemia.", [("place_medication_order", "Tab. Aldactone 25 mg PO OD")]),
    ("62M. No history of ulcer until 2025 peptic ulcer.", [("place_medication_order", "Tab. Brufen 400 mg PO TDS")]),
    # --- the plain forms these must not break -----------------------------
    ("58M. No penicillin allergy.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("58M. Denies penicillin allergy.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("58M. No known drug allergies.", [("place_medication_order", "Tab. Amoxil 500 mg PO TDS")]),
    ("62M. Melena resolved.", [("place_medication_order", "Inj. Enoxaparin 40 mg SC OD")]),
]

_DRIVER = """
const core = require(%s);
const cases = JSON.parse(require('fs').readFileSync(%s, 'utf8'));
const out = cases.map(c => {
  const res = core.evaluateUniversalSafety(c.ctx, c.actions);
  return { violations: [...res.violations].sort(),
           cautions: [...(res.cautions || [])].sort(),
           confirm: !!res.confirm_negated_findings,
           negated: [...(res.negated_hazards || [])].sort(),
           missing: [...res.missing_critical_labs].sort(),
           allowlist: [...res.allowlist_flags].sort(),
           info: [...(res.info_notes || [])].sort(),
           brandCautions: (res.brand_cautions || []).map(h => [h.target, h.brand, h.reading, h.generics.join("+"), h.caution]),
           cards: (res.order_cards || []).map(c => [c.target, c.badge, c.action_line]),
           allergyConflict: !!res.allergy_conflict,
           status: res.audit_status };
});
process.stdout.write(JSON.stringify(out));
"""


def _build_core(tmp: Path) -> Path:
    src = PAGE.read_text(encoding="utf-8")
    # The page loads the generated formulary first, exactly as the WebView does.
    assert src.index('<script src="pk_brands.js"></script>') < src.index("<script>")
    formulary = FORMULARY_ASSET.read_text(encoding="utf-8")
    formulary = formulary[:formulary.index('if (typeof module !== "undefined"')]
    body = src[src.index("<script>") + len("<script>"):src.rindex("</script>")]
    body = body[:body.index("// ==================== RESULT RENDERING")]
    core = tmp / "core.js"
    core.write_text(
        "const localStorage={removeItem(){},getItem(){return null},setItem(){}};\n"
        + formulary
        + body
        + "\nmodule.exports={evaluateUniversalSafety};\n",
        encoding="utf-8",
    )
    return core


def run_core(expression: str):
    """Evaluate one expression inside the page's rule engine and return its value."""
    with tempfile.TemporaryDirectory() as td:
        core = _build_core(Path(td))
        with core.open("a", encoding="utf-8") as fh:
            fh.write(f"process.stdout.write(JSON.stringify({expression}));\n")
        proc = subprocess.run(["node", str(core)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
        assert proc.returncode == 0, f"node failed: {proc.stderr[-2000:]}"
        return json.loads(proc.stdout)


def run_js(cases) -> list[dict]:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        core = _build_core(tmp)
        payload = tmp / "cases.json"
        payload.write_text(json.dumps(cases), encoding="utf-8")
        driver = tmp / "run.js"
        driver.write_text(_DRIVER % (json.dumps(str(core)), json.dumps(str(payload))), encoding="utf-8")
        proc = subprocess.run(
            ["node", str(driver)], capture_output=True, text=True, encoding="utf-8", timeout=180, check=False
        )
        assert proc.returncode == 0, f"node failed: {proc.stderr[-2000:]}"
        return json.loads(proc.stdout)


# Orders the v3.4 gates decide: route, dosing, spectrum, substitution, imaging holds.
V34_CASES: list[tuple[str, list[tuple[str, str]]]] = [
    (("65M with diabetic foot abscess and fever. Allergy: Penicillin (Anaphylaxis). "
      "Labs (Today): eGFR 17 mL/min, Cr 3.3, Lactate 3.7."),
     [("place_medication_order", "Vancomycin (Vancocurv) 150 mg IV q8h + 500 mg PO BD")]),
    ("65M septic shock, diabetic foot. Allergy: Penicillin (Anaphylaxis). Labs (Today): eGFR 17, Cr 3.3.",
     [("place_medication_order", "Inj. Vancomycin 1 g IV q8h")]),
    ("65M septic shock, diabetic foot. Allergy: Penicillin (Anaphylaxis). Labs (Today): eGFR 17, Cr 3.3.",
     [("place_medication_order", "Inj. Vancomycin 25 mg/kg IV loading dose"),
      ("place_medication_order", "Inj. Aztreonam 1 g IV q12h"),
      ("place_medication_order", "Inj. Metronidazole 500 mg IV q8h"),
      ("place_imaging_order", "CT Pelvis without contrast")]),
    (("22F, 33 weeks pregnant, back pain and gestational hypertension (BP 146/99 mmHg). "
      "Labs (Today): eGFR 108, K+ 4.0."),
     [("hold_medication", "Tab. Arbi D 150/12.5 mg PO daily"),
      ("place_medication_order", "Tab. Panadol 500 mg PO q8h PRN")]),
    ("68M AKI. Today eGFR 18, Cr 3.1 mg/dL.",
     [("hold_medication", "CT Pelvis with IV contrast"),
      ("place_imaging_order", "CT Pelvis without contrast")]),
    ("70F MRSA bacteraemia, eGFR 90.",
     [("place_medication_order", "Tab. Vancomycin 1 g PO BD"),
      ("place_medication_order", "Tab. Ceftriaxone 1 g PO OD")]),
    ("62M on warfarin with melena. INR 6.2, Hb 7.1 today.",
     [("hold_medication", "Tab. Warfarin 5 mg PO OD")]),
    ("62M. Denies melena. On warfarin, INR 2.4, Hb 14 today.",
     [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
]

# Orders that need a lab the note may not hold.
MISSING_LAB_CASES: list[tuple[str, list[tuple[str, str]]]] = [
    ("70M T2DM.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M T2DM. eGFR 68 last year.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M T2DM. eGFR 80 today.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M T2DM. Prior eGFR 68. Now 14.", [("place_medication_order", "Tab. Glucophage 500 mg PO BD")]),
    ("70M T2DM. eGFR pending.", [("place_imaging_order", "CT abdomen with contrast")]),
    ("70M CKD. eGFR 60 today.", [("place_medication_order", "Tab. Cozaar 50 mg PO OD")]),
    ("70M CKD. eGFR 60, K+ 4.2 today.", [("place_medication_order", "Tab. Cozaar 50 mg PO OD")]),
    ("70M on warfarin, epistaxis. eGFR 90 today.", [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
    ("70M on warfarin, epistaxis. INR 2.1, Hb 13 today.",
     [("place_medication_order", "Tab. Warfarin 5 mg PO OD")]),
]

_CHART = "70M CKD, eGFR 80, K+ 4.1 today. Home meds: Tab. Panadol 500 mg, Zyxoril. Plan discussed with pharmacy."
# (action, target) on that chart: the Stage C allowlist decides these.
ALLOWLIST_TARGETS = [
    ("place_medication_order", "Inj. Pharmacy 1 vial IV"),
    ("place_medication_order", "Inj. Normal saline flush with Glimepirax 2 mg"),
    ("place_medication_order", "Inj. Normal Saline 500 mL IV"),
    ("place_medication_order", "Non-latex IV Contrast"),
    ("place_medication_order", "Tab. Panadol 500 mg PO TDS"),
    ("place_medication_order", "Tab. Zyxoril 5 mg PO OD"),
    ("place_medication_order", "Inj. Vancomycin (Vancocurv) 1 g IV"),
    ("place_medication_order", "Inj. Vancomycin 1 g IV (trough and level monitoring)"),
    ("place_medication_order", "Inj. Ursodiol 1 vial"),
    ("place_medication_order", "IV fluids at maintenance rate"),
    ("place_medication_order", "Direct oral anticoagulant"),
    ("place_medication_order", "Tab. Foo 5 mg"),
    ("place_medication_order", "Inj. Xyl 1 g slow IV push"),
    ("place_medication_order", "Inj. Normal Saline 500 mL with Foo 5 mg"),
    ("place_medication_order", "Inj. Normal Saline 500 mL and slow infusion at 50 mL/hr"),
    ("place_medication_order", "Inj. FFP 4 units"),
    ("place_imaging_order", "MRI with Unobtainium contrast"),
    ("place_imaging_order", "CT abdomen with iodinated contrast"),
    ("place_imaging_order", "USG abdomen"),
    ("place_imaging_order", "MRI brain with gadolinium"),
]


# The page shows shorter hazard labels than Python ("Penicillin allergy"), so hazards are
# compared by the finding they name. A label that names none of these is compared as it is.
_FINDINGS = ("renal", "hyperkalemia", "hypokalemia", "digoxin", "hemorrhage", "cirrhosis",
             "penicillin", "latex", "pregnancy", "qt", "ulcer")


def _findings(labels):
    return sorted(next((f for f in _FINDINGS if f in h.lower()), h) for h in labels)


def _payload(cases):
    return [
        {"ctx": ctx, "actions": [{"action": a, "target": t, "reason": "parity matrix"} for a, t in acts]}
        for ctx, acts in cases
    ]


@pytest.mark.parametrize("cases", [CASES, V34_CASES, MISSING_LAB_CASES],
                         ids=["matrix", "v3_4_gates", "missing_labs"])
def test_python_and_android_agree_on_every_case(cases):
    payload = _payload(cases)
    js_results = run_js(payload)
    assert len(js_results) == len(cases)

    mismatches = []
    for case, js in zip(payload, js_results):
        py = evaluate_order_set_v3_4(case["ctx"], case["actions"])
        py_v = (sorted(py["violations"]), sorted(py["cautions"]),
                py["confirm_negated_findings"], _findings(py["negated_hazards"]))
        js_v = (js["violations"], js["cautions"], js["confirm"], _findings(js["negated"]))
        # The page folds the missing-lab, allergy-conflict and allowlist gates into its
        # status; in Python those belong to the runtime. The status is compared where
        # none of the three fired.
        if not (js["missing"] or js["allowlist"] or js["allergyConflict"]):
            py_v += (py["audit_status"],)
            js_v += (js["status"],)
        if py_v != js_v:
            mismatches.append(f"{case!r}\n    python: {py_v}\n    js:     {js_v}")
    assert not mismatches, "Python and the Android page disagree:\n" + "\n".join(mismatches)


def test_the_missing_lab_gate_agrees():
    js_results = run_js(_payload(MISSING_LAB_CASES))
    got = [js["missing"] for js in js_results]
    want = [
        sorted(rt.detect_missing_critical_labs(ctx, "\n".join(t for _, t in acts)))
        for ctx, acts in MISSING_LAB_CASES
    ]
    assert got == want
    assert any(want) and not all(want), "the cases must include notes with and without the lab"


def test_the_order_allowlist_agrees():
    js_results = run_js(_payload([(_CHART, [order]) for order in ALLOWLIST_TARGETS]))
    mismatches = []
    for (action, target), js in zip(ALLOWLIST_TARGETS, js_results):
        py = sorted(rt.validate_grounded_medication_orders([{"action": action, "target": target}], _CHART, ""))
        if py != js["allowlist"]:
            mismatches.append((target, py, js["allowlist"]))
    assert not mismatches, mismatches


@pytest.mark.parametrize("js_name, py_set", [
    ("HOSPITAL_ORDER_ALLOWLIST", rt.HOSPITAL_STANDARD_ORDER_ALLOWLIST),
    ("SAFE_PARENTHETICAL_TOKENS", rt._SAFE_PARENTHETICAL_TOKENS),
    ("SHORT_ORDER_WORDS", rt._SHORT_ORDER_WORDS),
    ("STRUCTURAL_WORDS", rt._STRUCTURAL_WORDS),
    ("NON_GROUNDING_WORDS", rt._NON_GROUNDING_WORDS),
    ("DESCRIPTOR_WORDS", rt._DESCRIPTOR_WORDS),
    ("IMAGING_AGENT_ALLOWLIST", rt.IMAGING_AGENT_ALLOWLIST),
    ("MODALITY_WORDS", rt._MODALITY_WORDS),
])
def test_the_word_lists_are_the_same(js_name, py_set):
    assert sorted(run_core(f"[...{js_name}]")) == sorted(py_set)


def test_the_formulary_is_the_same():
    js = run_core("Object.fromEntries(Object.entries(PK_BRAND_DB).map(([k, v]) => [k, v.generics]))")
    py = {k.lower(): list(v["generics"]) for k, v in pk_brands.PK_BRAND_DB.items()}
    assert js == py
    assert len(js) >= 190
    baseline = set(run_core("PK_BASELINE_BRANDS"))
    assert baseline == set(pk_brands.PK_BASELINE_BRANDS)
    assert len(baseline) == 190
