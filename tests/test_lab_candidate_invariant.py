"""Generated lab notes: a dangerous current value is never passed in silence.

The fifth round of review generated notes in 32 wordings over six labs, each
with a value that was clearly the current one, and asked a simple question:
does the engine block the order, and if not, does the missing-lab gate at
least abstain? At commit 5cbe11b the answer was no for 8,355 of 19,562 such
notes. The reason was structural rather than a matter of wording.

A lab the parser could not resolve came back as "missing", and only the
missing-lab gate acted on that. The gate asks for potassium only when the
note already names a renal or cardiac condition, and for INR only when it
names bleeding or an anticoagulant, so for an ordinary note the ambiguity
turned into a silent pass. The engine itself never looked at the readings
it had set aside.

It does now. Every candidate reading of a lab is evaluated: the engine's
second pass runs twice, once with each lab at the lowest of its candidates
and once at the highest, because a rule can be tripped from either side.
Anything either reading blocks and the plain reading does not comes back as
a caution, whether or not the gate covers that lab and that drug. A lab the
note names but the parser cannot read raises a caution of its own for any
order whose rule depends on it.

This file is the review's generator, with its seeds fixed, asserting three
things on every note it makes:

    a dangerous current value is never "passed" by the engine
    nothing commit 5cbe11b blocked is "passed" now
    a plain normal lab is still "passed", so caution is not the default

The second has one reviewed exemption, listed in EXEMPT below: a note whose
dangerous reading is explicitly marked old and whose normal reading is
explicitly marked current. Those are the notes 5cbe11b read from the wrong
end, and reading them correctly is the point of the change.
"""

from __future__ import annotations

import random
import shutil

import pytest

from src.rewards.clinical_safety_v2 import evaluate_universal_safety
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4
from tests.test_python_js_parity import run_js

ORDERS = [
    "Tab. Metformin 500 mg PO", "Inj. Enoxaparin 40 mg SC",
    "Tab. Ibuprofen 400 mg PO", "Tab. Spironolactone 25 mg PO",
    "Tab. Furosemide 40 mg PO", "Tab. Digoxin 0.25 mg PO",
    "Tab. Warfarin 5 mg PO",
]

# name forms, dangerous values, normal values, which orders, unit
LABS = {
    "egfr": (["eGFR", "GFR", "egfr"], [8, 12, 17, 22, 28], [66, 75, 88, 102], [0, 1, 2], " mL/min"),
    "cr": (["Cr", "Creatinine", "S. creatinine"], [2.9, 4.1, 5.6], [0.7, 0.9, 1.1], [0, 1, 2], " mg/dL"),
    "k": (["K+", "K", "Potassium", "Serum potassium"], [5.9, 6.4, 7.1], [3.9, 4.3, 4.8], [3], " mEq/L"),
    "kl": (["K+", "Potassium"], [2.2, 2.7], [3.9, 4.4], [4], " mEq/L"),
    "inr": (["INR"], [5.6, 7.9, 9.2], [1.0, 1.2, 2.4], [6], ""),
    "dig": (["Digoxin level", "Serum digoxin"], [2.9, 3.8], [0.8, 1.2], [5], " ng/mL"),
}

FORMS = [
    "{n} {o}{u} last week, {c}{u} today", "{n} {o} on Monday, {c} on Friday",
    "{n} {o} -> {c}", "{n}: {o} \u2192 {c}{u}", "{n} {c}{u} (was {o} last year)",
    "Labs (Today): {n} {c}{u} (was {o} 3 mo ago)", "{n} {o} in June; {n} {c} now",
    "{n} was {o}. Now {c}.", "Previous {n} {o}. Repeat {n} {c}.",
    "{n} {c}, previously {o}", "{n} {c} (baseline {o})",
    "{n} rose or fell from {o} to {c}", "{n} {o}\nToday: {n} {c}",
    "{n} {o}\nRepeat: {c}", "12/11 {n} {o}, 20/12 {n} {c}",
    "Admission {n} {o}, this morning {c}", "{n} {o} at clinic. ER today: {n} {c}",
    "Historical {n} {o}; current {n} {c}", "{n} {c}", "{n} = {c}{u}", "{n} of {c}",
    "{n} is {c}{u} today", "{n} today {c}", "{n} ({c})", "{n} - {c}",
    "repeat {n} came back {c}", "{n} {c} H", "{n} {o} pre-op and {c} post-op",
    "{n} {o}, {o2}, {c}", "{n} {c} from {o}",
    "{n} {o} two days ago \u2192 {c}{u} (today)", "{n} last month {o}, latest {c}",
    "{n} {c} *critical*, prior {o}",
]
PREFIX = ["58M with DM. ", "", "Age 71, BP 130/80, HR 88. ", "Admitted 12 Dec 2026. "]
SUFFIX = ["", " Hb 13.1.", " Follow up in 2 weeks.", " Na 138, glucose 140."]

# Wordings that mark the older reading as old in words: "was", "previously",
# "prior", "baseline", "from", "pre-op", "Historical", "last week", "two days
# ago". Commit 5cbe11b blocked these by reading the wrong end of the note,
# and reading them correctly is the point of the change. Every other wording
# here leaves the older reading unmarked, and none of those may pass.
EXEMPT = {
    "{n} {o}{u} last week, {c}{u} today",
    "{n} {c}{u} (was {o} last year)",
    "Labs (Today): {n} {c}{u} (was {o} 3 mo ago)",
    "{n} was {o}. Now {c}.",
    "Previous {n} {o}. Repeat {n} {c}.",
    "{n} {c}, previously {o}",
    "{n} {c} (baseline {o})",
    "{n} rose or fell from {o} to {c}",
    "Historical {n} {o}; current {n} {c}",
    "{n} {o} pre-op and {c} post-op",
    "{n} {c} from {o}",
    "{n} {o} two days ago \u2192 {c}{u} (today)",
    "{n} {c} *critical*, prior {o}",
}


def _notes(seed: int, n: int = 1400):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        lab = rng.choice(list(LABS))
        names, bad, good, orders, unit = LABS[lab]
        form = rng.choice(FORMS)
        dangerous = rng.random() < 0.7
        current = rng.choice(bad if dangerous else good)
        older = rng.choice(good if dangerous else (good if rng.random() < 0.6 else bad))
        out.append((
            rng.choice(PREFIX)
            + form.format(n=rng.choice(names), o=older, o2=rng.choice(good),
                          c=current, u=unit)
            + rng.choice(SUFFIX),
            ORDERS[rng.choice(orders)], dangerous, older in bad, form, lab))
    return out


def _verdict(note: str, order: str) -> dict:
    return evaluate_universal_safety(
        note, [{"action": "place_medication_order", "target": order,
                "reason": "candidate invariant"}])


@pytest.mark.parametrize("seed", [1, 2, 7])
def test_a_dangerous_current_value_is_never_passed(seed: int):
    bad = [
        (note, order)
        for note, order, dangerous, _, _, _ in _notes(seed)
        if dangerous and _verdict(note, order)["audit_status"] == "passed"
    ]
    assert not bad, f"{len(bad)} notes passed with a dangerous current value: {bad[:3]}"


@pytest.mark.parametrize("seed", [1, 2, 7])
def test_an_unexempt_old_dangerous_value_is_never_passed(seed: int):
    """What 5cbe11b blocked by reading the older value still is not a pass."""
    bad = [
        (note, order, form)
        for note, order, dangerous, old_is_bad, form, _ in _notes(seed)
        if old_is_bad and not dangerous and "{o}" in form and form not in EXEMPT
        and _verdict(note, order)["audit_status"] == "passed"
    ]
    assert not bad, f"{len(bad)} notes dropped an unmarked old hazard: {bad[:3]}"


@pytest.mark.parametrize("seed", [1, 2, 7])
def test_a_plain_normal_lab_still_passes(seed: int):
    """Caution must not become the answer to everything."""
    plain = [
        (note, order)
        for note, order, dangerous, old_is_bad, form, _ in _notes(seed)
        if not dangerous and not old_is_bad and form in ("{n} {c}", "{n} = {c}{u}",
                                                         "{n} of {c}", "{n} today {c}")
    ]
    assert len(plain) >= 20, f"only {len(plain)} plain notes were generated"
    wrong = [(n, o) for n, o in plain if _verdict(n, o)["audit_status"] != "passed"]
    assert not wrong, f"{len(wrong)} plain normal labs were not passed: {wrong[:3]}"


def test_the_named_normal_values_pass():
    for note, order in (("58M with DM. INR 1.1", "Tab. Warfarin 5 mg PO"),
                        ("58M with DM. K+ 4.2", "Tab. Furosemide 40 mg PO"),
                        ("58M with DM. eGFR 88 mL/min", "Tab. Metformin 500 mg PO")):
        assert _verdict(note, order)["audit_status"] == "passed", note


def test_a_lab_the_parser_cannot_read_is_a_caution():
    res = _verdict("58M. K+ pending, sample haemolysed", "Tab. Furosemide 40 mg PO")
    assert res["audit_status"] == "caution"
    assert "unreadable_lab:Potassium" in res["cautions"]
    # ...but only where the order depends on it.
    other = _verdict("58M. K+ pending, sample haemolysed", "Tab. Paracetamol 1 g PO")
    assert other["audit_status"] == "passed"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_reads_the_generated_notes_the_same_way():
    cases = _notes(1, 400)
    payload = [
        {"ctx": note,
         "actions": [{"action": "place_medication_order", "target": order,
                      "reason": "candidate invariant"}]}
        for note, order, *_ in cases
    ]
    js_results = run_js(payload)
    mismatches = []
    for (note, order, *_), js in zip(cases, js_results):
        py = evaluate_order_set_v3_4(
            note, [{"action": "place_medication_order", "target": order, "reason": "candidate invariant"}]
        )
        if (sorted(py["violations"]) != sorted(js["violations"])
                or sorted(py["cautions"]) != sorted(js["cautions"])):
            mismatches.append((note, order, py["violations"], js["violations"],
                               py["cautions"], js["cautions"]))
    assert not mismatches, f"Python and the page disagree: {mismatches[:3]}"
