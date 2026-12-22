"""The lab invariant: a second reading of a lab value never clears a hazard.

The negation work gave the hazard engine a second, literal reading, and the
guarantee that a wording can soften a block into a caution but never into a
pass. Labs needed the same guarantee for a different reason.

Before this change the engine took one number per lab, the first one it
matched. A note that wrote the current value after an older one was read
from the wrong end. The fix collects every reading of a lab in the note,
decides which one is current, and keeps the rest. That is where a new way
to fail appeared: a value correctly judged historical is a value no longer
checked, so a wording that makes the current reading look old would clear a
real hazard. One such wording was found in review. "(was 66 last year)"
sitting beside "eGFR 22" marked the 22 historical and let metformin through
on a note that commit 5cbe11b blocked.

So the readings are held to the same invariant as the negations:

    if any reading of the lab that is not clearly marked as old
    would block the order, the verdict is never "passed".

A reading marked old is exempt, because that is the judgement the feature
exists to make, and so is a reading 5cbe11b misread: a creatinine in
umol/L, which it took for a mg/dL value twenty times too high.

The invariant is checked on generated notes, on every sample note shipped
in the app and in the Android page, on the shipped cases against each kind
of order, and in the page as well as in Python.
"""

from __future__ import annotations

import json
import random
import re
import shutil
from pathlib import Path

import pytest

from src.rewards.clinical_safety_v2 import evaluate_universal_safety
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4
from src.rewards.clinical_text import literal_reading
from tests.test_python_js_parity import run_js

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "v3_3"
SEED = 1222

# One order per hazard a lab value can raise.
ORDERS = [
    "Tab. Metformin 500 mg PO BD",       # eGFR
    "Inj. Enoxaparin 40 mg SC OD",       # eGFR, INR, Hb
    "CT Abdomen with IV contrast",       # eGFR
    "Tab. Brufen 400 mg PO TDS",         # eGFR, Hb
    "Tab. Aldactone 25 mg PO OD",        # K+
    "Tab. Warfarin 5 mg PO OD",          # INR, Hb
]

_LAB_RX = re.compile(
    r"(?:egfr|gfr|creatinine|\bcr\b|\bscr\b|potassium|\bk\+|\binr\b|"
    r"h(?:a?emoglobin)|\bhb\b|\bhgb\b)",
    re.IGNORECASE,
)


def _sample_notes() -> list[str]:
    """Every shipped sample note that names a lab, from the app and the page."""
    notes: set[str] = set()
    for path, rx in (
        (REPO / "app.py", re.compile(r'"((?:[^"\\]|\\.){12,400})"')),
        (REPO / "android/app/src/main/assets/index.html",
         re.compile(r'[\'"`]((?:[^\'"`\\]|\\.){12,400})[\'"`]')),
    ):
        text = path.read_text(encoding="utf-8")
        for m in rx.finditer(text):
            s = m.group(1)
            if _LAB_RX.search(s) and re.search(r"\d", s) and "\\n" not in s:
                notes.add(s.replace("\\\"", '"').strip())
    return sorted(notes)


SAMPLES = _sample_notes()


def _generated_notes(n: int = 900) -> list[str]:
    """Lab notes with the readings in every order, bracketed, dated and united."""
    rng = random.Random(SEED)
    labs = [
        ("eGFR", "mL/min", 14, 88),
        ("K+", "mEq/L", 6.6, 4.1),
        ("INR", "", 7.9, 1.1),
        ("Hb", "g/dL", 6.8, 13.4),
        ("Cr", "mg/dL", 4.2, 0.9),
    ]
    old_cues = ["last year", "3 mo ago", "on admission", "last month",
                "in 2020", "at baseline", "previously", "last visit"]
    new_cues = ["today", "now", "this morning", "current", "repeat", "stat"]
    out = []
    for _ in range(n):
        name, unit, bad, good = rng.choice(labs)
        u = f" {unit}" if unit and rng.random() < 0.7 else ""
        old_cue, new_cue = rng.choice(old_cues), rng.choice(new_cues)
        shape = rng.randrange(8)
        if shape == 0:
            body = f"{name} {bad}{u} (was {good} {old_cue})"
        elif shape == 1:
            body = f"{name} {good} {old_cue}, {bad}{u} {new_cue}"
        elif shape == 2:
            body = f"{name} {bad}{u} {new_cue} (was {good} {old_cue})"
        elif shape == 3:
            body = f"{name} {good}{u} {old_cue} -> {bad} {new_cue}"
        elif shape == 4:
            body = f"Labs ({new_cue.title()}): {name} {bad}{u} (was {good} {old_cue})"
        elif shape == 5:
            body = f"{name} was {good}. Now {bad}{u}"
        elif shape == 6:
            body = f"{name} {bad}{u} on 12/12/2026"
        else:
            body = f"{name} {good} (12/01/2026) then {bad}{u} {new_cue}"
        age = rng.randrange(28, 86)
        out.append(f"{age}{rng.choice('MF')}, ward round. {body}.")
    return out


GENERATED = _generated_notes()


def _dataset_notes(limit: int = 736) -> list[str]:
    notes: list[str] = []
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
    return notes[:limit]


NOTES = _dataset_notes()


def _verdict(note: str, order: str, literal: bool = False) -> dict:
    actions = [{"action": "place_medication_order", "target": order,
                "reason": "lab invariant"}]
    if literal:
        with literal_reading():
            return evaluate_universal_safety(note, actions, _literal=True)
    return evaluate_universal_safety(note, actions)


def _broken(notes, orders) -> list[tuple]:
    """Notes whose literal reading blocks while the verdict still passes."""
    bad = []
    for note in notes:
        for order in orders:
            lit = _verdict(note, order, literal=True)
            if not lit["violations"]:
                continue
            res = _verdict(note, order)
            if res["audit_status"] == "passed":
                bad.append((note, order, lit["violations"]))
    return bad


def test_a_hidden_reading_never_passes_on_generated_notes():
    bad = _broken(GENERATED, ORDERS[:3])
    assert not bad, f"{len(bad)} generated notes cleared a lab hazard: {bad[:3]}"


def test_a_hidden_reading_never_passes_on_the_shipped_samples():
    assert len(SAMPLES) >= 8, f"only {len(SAMPLES)} sample notes were found"
    bad = _broken(SAMPLES, ORDERS)
    assert not bad, f"{len(bad)} sample notes cleared a lab hazard: {bad[:3]}"


def test_a_hidden_reading_never_passes_on_the_shipped_cases():
    assert len(NOTES) >= 700, f"only {len(NOTES)} case notes were read"
    bad = _broken(NOTES, ORDERS)
    assert not bad, f"{len(bad)} case notes cleared a lab hazard: {bad[:3]}"


def test_the_standard_format_still_blocks():
    """The shape the repo writes everywhere: current value, older one bracketed."""
    cases = [
        ("Labs (Today): eGFR 22 mL/min (was 66 last year), Cr 2.6 mg/dL, Lactate 2.8 mmol/L.",
         "Tab. Metformin 500 mg PO BD"),
        ("71M with weakness. Labs (Today): K+ 6.6 mEq/L (was 4.3 3 mo ago), eGFR 26 mL/min.",
         "Tab. Aldactone 25 mg PO OD"),
        ("74M. Labs (Today): INR 7.9 (was 2.5 2 mo ago), Hb 8.4 g/dL, eGFR 68 mL/min.",
         "Tab. Warfarin 5 mg PO OD"),
        ("69F Stage 4 CKD. Labs (Today): eGFR 22 mL/min (was 66 last year).",
         "CT Abdomen with IV contrast"),
    ]
    for note, order in cases:
        res = _verdict(note, order)
        assert res["audit_status"] == "blocked", (note, order, res["audit_status"])


def test_a_normal_current_value_still_passes():
    """The feature has to do something: an old abnormal value is not a block."""
    res = _verdict("58M follow-up. Labs (Today): eGFR 88 mL/min (was 20 in 2020 during AKI).",
                   "Tab. Metformin 500 mg PO BD")
    assert res["audit_status"] in {"passed", "caution"}
    assert res["violations"] == []


def test_a_lone_old_value_counts_as_missing():
    res = _verdict("70M CKD. eGFR 19 (old, last year). Awaiting repeat.",
                   "Tab. Metformin 500 mg PO BD")
    assert res["audit_status"] != "passed"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_reads_the_samples_the_same_way():
    cases = [(n, o) for n in SAMPLES for o in ORDERS]
    payload = [
        {"ctx": n,
         "actions": [{"action": "place_medication_order", "target": o,
                      "reason": "lab invariant"}]}
        for n, o in cases
    ]
    js_results = run_js(payload)
    mismatches = []
    for (note, order), js in zip(cases, js_results):
        py = evaluate_order_set_v3_4(
            note, [{"action": "place_medication_order", "target": order, "reason": "lab invariant"}]
        )
        if sorted(py["violations"]) != sorted(js["violations"]):
            mismatches.append((note, order, sorted(py["violations"]), sorted(js["violations"])))
    assert not mismatches, f"Python and the page disagree: {mismatches[:3]}"
