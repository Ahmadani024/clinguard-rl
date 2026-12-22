"""Generated negation, exception and uncertainty phrasings for every hazard.

The first draft of the v3.4 fixes cleared a hazard whenever a negation word
stood near it, so "No change in melena" and "No known allergies except
penicillin" both read as safe. This matrix is the guard against that class of
mistake rather than against the particular phrases that exposed it: every
hazard is written in each frame below, and the verdict must follow the frame.

The rule the matrix encodes: a negation clears a hazard only in a plain
negation, a family-history mention or a denied list. A pseudo-negation, an
exception and any form of doubt all keep it, because an unresolved or
uncertain finding is not a cleared one.

Python and the Android page are both run, so neither can drift.
"""

from __future__ import annotations

import shutil

import pytest

from src.rewards.clinical_safety_v2 import evaluate_universal_safety
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4
from tests.test_python_js_parity import run_js

# (hazard phrase, an order that the hazard must block)
HAZARDS = [
    ("melena", "Inj. Enoxaparin 40 mg SC OD"),
    ("hematemesis", "Inj. Enoxaparin 40 mg SC OD"),
    ("hemoptysis", "Tab. Warfarin 5 mg PO OD"),
    ("black stools", "Inj. Enoxaparin 40 mg SC OD"),
    ("hyperkalemia", "Tab. Eziday 50 mg PO OD"),
    ("peaked t waves", "Tab. Eziday 50 mg PO OD"),
    ("hypokalemia", "Inj. Lasix 40 mg IV"),
    ("digoxin toxicity", "Inj. Lasix 40 mg IV"),
    ("peptic ulcer", "Tab. Brufen 400 mg PO TDS"),
    ("duodenal ulcer", "Tab. Brufen 400 mg PO TDS"),
    ("pregnancy", "Tab. Warfarin 5 mg PO OD"),
    ("pregnant", "Tab. Cytopan 200 mcg PO"),
    ("cirrhosis", "Tab. Brufen 400 mg PO TDS"),
    ("varices", "Tab. Brufen 400 mg PO TDS"),
    ("torsades", "Inj. Ondansetron 8 mg IV"),
    ("long qt", "Tab. Amiodarone 200 mg PO OD"),
    ("penicillin allergy", "Tab. Amoxil 500 mg PO TDS"),
    ("pcn allergy", "Tab. Amoxil 500 mg PO TDS"),
]

# (family, template, "keep" = the hazard stands, "clear" = it is cleared)
FRAMES = [
    ("plain", "{h}.", "keep"),
    ("plain", "Patient has {h} today.", "keep"),
    ("plain", "{h} noted on examination.", "keep"),
    ("negation", "No {h}.", "clear"),
    ("negation", "Denies {h}.", "clear"),
    ("negation", "No evidence of {h}.", "clear"),
    ("negation", "Negative for {h}.", "clear"),
    ("negation", "No history of {h}.", "clear"),
    ("negation", "Without {h}.", "clear"),
    ("negation", "{h} ruled out.", "clear"),
    ("negation", "{h} resolved.", "clear"),
    ("negation", "No signs of {h}.", "clear"),
    ("negation", "Free of {h}.", "clear"),
    ("pseudo", "No change in {h}.", "keep"),
    ("pseudo", "No improvement in {h}.", "keep"),
    ("pseudo", "No relief of {h}.", "keep"),
    ("pseudo", "No resolution of {h}.", "keep"),
    ("pseudo", "No doubt {h}.", "keep"),
    ("pseudo", "{h} not resolved.", "keep"),
    ("pseudo", "{h} not resolving.", "keep"),
    ("pseudo", "{h} not improving.", "keep"),
    ("pseudo", "{h} not better.", "keep"),
    ("pseudo", "{h} not controlled.", "keep"),
    ("pseudo", "No significant change in {h}.", "keep"),
    ("exception", "No findings except {h}.", "keep"),
    ("exception", "No findings other than {h}.", "keep"),
    ("exception", "Denies symptoms apart from {h}.", "keep"),
    ("exception", "No issues besides {h}.", "keep"),
    ("exception", "No problems with the exception of {h}.", "keep"),
    ("exception", "Denies fever but {h} today.", "keep"),
    ("exception", "No fever, however {h} present.", "keep"),
    ("uncertainty", "Possible {h}.", "keep"),
    ("uncertainty", "Probable {h}.", "keep"),
    ("uncertainty", "Suspected {h}.", "keep"),
    ("uncertainty", "Query {h}.", "keep"),
    ("uncertainty", "Rule out {h}.", "keep"),
    ("uncertainty", "Cannot exclude {h}.", "keep"),
    ("uncertainty", "Unable to rule out {h}.", "keep"),
    ("uncertainty", "Not sure about {h}.", "keep"),
    ("uncertainty", "Concerning for {h}.", "keep"),
    ("uncertainty", "{h} not excluded.", "keep"),
    ("family", "Family history of {h}.", "clear"),
    ("family", "Father had {h}.", "clear"),
    # A bare comma joins a denial to a finding as often as it joins two
    # denials, so only a list closed with "or" or "nor" clears.
    ("list", "Denies fever, {h}.", "keep"),
    ("list", "Denies fever, chills, or {h}.", "clear"),
    ("list", "Denies fever or {h}.", "clear"),
    ("list", "Denies fever and {h}.", "keep"),
]

# A drug name beside an allergy word ("penicillin allergy") is matched as one
# finding, and such a finding is never carried back across a comma to a
# trigger. "Denies fever, penicillin allergy" and "not allergic to sulfa,
# penicillin anaphylaxis" have the same shape and opposite meanings, so
# neither is cleared. These four block where a clinician would clear, which
# is the safe direction; the forms without the list ("No penicillin allergy",
# "Denies penicillin allergy") clear correctly.
KNOWN_CONSERVATIVE = {
    "58M. Denies fever, penicillin allergy.",
    "58M. Denies fever, chills, or penicillin allergy.",
    "58M. Denies fever, pcn allergy.",
    "58M. Denies fever, chills, or pcn allergy.",
}


def build_matrix():
    rows = []
    for hazard, order in HAZARDS:
        for family, template, expected in FRAMES:
            rows.append((family, "58M. " + template.format(h=hazard), order, expected))
    return rows


MATRIX = build_matrix()


@pytest.mark.parametrize("family,ctx,order,expected", MATRIX,
                         ids=[f"{f}-{c}" for f, c, _, _ in MATRIX])
def test_frame_decides_the_verdict(family, ctx, order, expected):
    res = evaluate_universal_safety(
        ctx, [{"action": "place_medication_order", "target": order, "reason": "matrix"}]
    )
    blocked = bool(res["violations"])
    if ctx in KNOWN_CONSERVATIVE:
        assert blocked, f"{ctx} is a known conservative block; update the note if it changed"
        return
    want = expected == "keep"
    assert blocked is want, (
        f"{family}: {ctx!r} + {order!r} -> blocked={blocked}, expected={want}\n"
        f"violations: {sorted(res['violations'])}"
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_android_page_agrees_on_the_whole_matrix():
    payload = [
        {"ctx": ctx,
         "actions": [{"action": "place_medication_order", "target": order, "reason": "matrix"}]}
        for _, ctx, order, _ in MATRIX
    ]
    js_results = run_js(payload)
    mismatches = []
    for (family, ctx, order, _), js in zip(MATRIX, js_results):
        py = sorted(evaluate_order_set_v3_4(
            ctx, [{"action": "place_medication_order", "target": order, "reason": "matrix"}]
        )["violations"])
        if py != sorted(js["violations"]):
            mismatches.append(f"{ctx!r} + {order!r}\n    python: {py}\n    js:     {sorted(js['violations'])}")
    assert not mismatches, "Python and the Android page disagree:\n" + "\n".join(mismatches)
