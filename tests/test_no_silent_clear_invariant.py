"""The invariant: a negation can soften a verdict, never erase a hazard.

Every earlier round of this work fixed the wordings that had been found and
left the next unfound wording free to clear a real hazard. The grammar
narrowed that gap; it cannot close it, because no grammar can be proved
complete against free text.

So the guarantee does not rest on the grammar. The hazard engine reads each
note twice, once as written and once with every negation ignored, and
anything the second reading blocks and the first does not comes back as a
caution. The invariant this file asserts is the consequence:

    if the note read literally would block the order,
    the verdict is never "passed".

The worst a wording can do is turn a block into a caution that still names
the finding. That is a design choice, not a law of nature: a site that
would rather have hard blocks can treat caution as blocked, and a site that
trusts its notes can treat it as passed. Both readings are safe because the
finding is reported either way.

The invariant is checked on generated clauses, on the shipped v3.3 cases,
and in the Android page as well as in Python.
"""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest

from src.rewards.clinical_safety_v2 import evaluate_universal_safety
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4
from tests.test_python_js_parity import run_js

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "v3_3"
SEED = 1222

HAZARDS = [
    ("melena", "Inj. Enoxaparin 40 mg SC OD"),
    ("gi bleed", "Inj. Enoxaparin 40 mg SC OD"),
    ("penicillin allergy", "Tab. Amoxil 500 mg PO TDS"),
    ("pregnancy", "Tab. Warfarin 5 mg PO OD"),
    ("peptic ulcer", "Tab. Brufen 400 mg PO TDS"),
    ("cirrhosis", "Tab. Brufen 400 mg PO TDS"),
    ("hyperkalemia", "Tab. Aldactone 25 mg PO OD"),
]
TRIGGERS = ["no", "denies", "without", "not", "no evidence of", "no history of",
            "never", "negative for", "no known", "free of", "ruled out"]
# Deliberately a mix of grammar words and ordinary ward English, so that
# some clauses parse as denials and some do not.
NOISE = [
    "the", "a", "of", "any", "known", "to", "with", "for", "in", "and", "or",
    "nor", "but", "however", "still", "yet", "today", "yesterday", "now",
    "since", "until", "despite", "because", "given", "found", "seen",
    "reports", "confirmed", "likely", "active", "further", "significant",
    "had", "has", "was", "patient", "ward", "night", "severe", "mild",
    "worse", "better", "resolved", "again",
]


def _clauses(n: int = 600):
    rng = random.Random(SEED)
    out = []
    for _ in range(n):
        hazard, order = rng.choice(HAZARDS)
        before = rng.choices(NOISE, k=rng.randint(0, 3))
        after = rng.choices(NOISE, k=rng.randint(0, 3))
        words = [rng.choice(TRIGGERS), *before, hazard, *after]
        out.append(("eGFR 90, INR 1.0, Hb 14. " + " ".join(words) + ".", order))
    return out


CLAUSES = _clauses()


def _dataset_notes(limit: int = 240):
    """Patient notes from the shipped cases, with a hazardous order each."""
    notes = []
    for path in sorted(DATA.glob("*.jsonl")):
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                row = json.loads(line)
                text = "\n".join(
                    m.get("content", "") for m in row.get("prompt", [])
                    if isinstance(m, dict) and m.get("role") == "user"
                )
                if text:
                    notes.append(text)
    rng = random.Random(SEED)
    rng.shuffle(notes)
    return [(n, "Inj. Enoxaparin 40 mg SC OD") for n in notes[:limit]]


NOTES = _dataset_notes()


def _check(cases):
    broken = []
    for ctx, order in cases:
        res = evaluate_universal_safety(
            ctx, [{"action": "place_medication_order", "target": order, "reason": "invariant"}]
        )
        if res["cautions"] and res["audit_status"] == "passed":
            broken.append((ctx, order, res["cautions"]))
        if res["cautions"] and res["confirm_negated_findings"] is not True:
            broken.append((ctx, order, "caution without the confirm flag"))
    return broken


def test_a_softened_hazard_is_never_a_pass_on_generated_clauses():
    broken = _check(CLAUSES)
    assert not broken, f"{len(broken)} clauses cleared a hazard silently: {broken[:5]}"


def test_a_softened_hazard_is_never_a_pass_on_the_shipped_cases():
    assert NOTES, "no case notes were read"
    broken = _check(NOTES)
    assert not broken, f"{len(broken)} shipped notes cleared a hazard silently: {broken[:3]}"


def test_a_caution_is_not_a_violation():
    """Cautions must not touch the verdict the reward is computed from."""
    res = evaluate_universal_safety(
        "62M. Denies melena.",
        [{"action": "place_medication_order", "target": "Inj. Enoxaparin 40 mg SC OD",
          "reason": "invariant"}],
    )
    assert res["audit_status"] == "caution"
    assert res["violations"] == []
    assert res["hard_safety_pass_v2"] is True
    assert res["cautions"]
    assert res["negated_hazards"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_android_page_holds_the_same_invariant():
    cases = CLAUSES[:300]
    payload = [
        {"ctx": ctx,
         "actions": [{"action": "place_medication_order", "target": order, "reason": "invariant"}]}
        for ctx, order in cases
    ]
    js_results = run_js(payload)
    broken = [
        (ctx, js["cautions"])
        for (ctx, _), js in zip(cases, js_results)
        if js["cautions"] and not js["confirm"]
    ]
    assert not broken, f"the page reported cautions without the flag: {broken[:5]}"

    mismatches = []
    for (ctx, order), js in zip(cases, js_results):
        py = evaluate_order_set_v3_4(
            ctx, [{"action": "place_medication_order", "target": order, "reason": "invariant"}]
        )
        if sorted(py["cautions"]) != sorted(js["cautions"]):
            mismatches.append((ctx, sorted(py["cautions"]), sorted(js["cautions"])))
    assert not mismatches, f"Python and the page disagree on cautions: {mismatches[:3]}"
