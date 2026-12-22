"""No filler word may turn a kept hazard into a cleared one.

The negation grammar is an allowlist: a clause clears a hazard only when
every word in it is a trigger, a connector, a separator or a known clinical
term, in one of three shapes. The property that matters is not that a list of
awkward phrases behaves, but that *any* unrecognised word keeps the hazard.

So this test builds clauses from a filler vocabulary the grammar was not
designed against — words taken from the v3.3 case notes themselves, minus
everything the grammar knows — and drops them before the trigger, between the
trigger and the term, and after the term. Every such clause must keep the
hazard. The bare clauses, with no filler, must clear, so the test cannot pass
by blocking everything.
"""

from __future__ import annotations

import json
import random
import re
import shutil
from pathlib import Path

import pytest

from src.rewards import clinical_text as ct
from src.rewards.clinical_safety_v2 import evaluate_universal_safety
from src.rewards.clinical_safety_v3_4 import evaluate_order_set_v3_4
from tests.test_python_js_parity import run_js

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "v3_3"
SEED = 20261222

# (hazard phrase, an order the hazard must block)
HAZARDS = [
    ("melena", "Inj. Enoxaparin 40 mg SC OD"),
    ("hematemesis", "Tab. Warfarin 5 mg PO OD"),
    ("hyperkalemia", "Tab. Eziday 50 mg PO OD"),
    ("peptic ulcer", "Tab. Brufen 400 mg PO TDS"),
    ("pregnancy", "Tab. Warfarin 5 mg PO OD"),
    ("cirrhosis", "Tab. Brufen 400 mg PO TDS"),
    ("hypokalemia", "Inj. Lasix 40 mg IV"),
]
TRIGGERS = ["No", "Denies", "No evidence of", "No history of", "Negative for",
            "No signs of", "Without"]


def _grammar_words() -> set[str]:
    """Every word the grammar can read, so the filler holds none of them."""
    known: set[str] = set()
    groups = (
        ct._LEAD_WORDS, ct._TRIGGERS, ct._FAMILY_TRIGGERS, ct._CONNECTORS,
        ct._DETERMINERS, ct._FAMILY_CONNECTORS, ct._SEPARATORS,
        ct._POST_LEADS, ct._POSTS, ct._CONTRAST_END,
        ct._registered_terms, ct._compound_terms,
    )
    for group in groups:
        for phrase in group:
            known.update(re.findall(r"[a-z0-9']+", str(phrase).lower()))
    # Terms match an optional plural, so "patients" is as known as "patient".
    known.update(w + "s" for w in list(known))
    return known


def _filler_vocabulary() -> list[str]:
    """Words from the v3.3 notes that the grammar does not know."""
    known = _grammar_words()
    counts: dict[str, int] = {}
    for path in sorted(DATA.glob("*.jsonl")):
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                row = json.loads(line)
                text = " ".join(
                    m.get("content", "") for m in row.get("prompt", [])
                    if isinstance(m, dict)
                )
                for word in re.findall(r"[A-Za-z][A-Za-z-]{2,}", text):
                    low = word.lower()
                    if low in known or "-" in low:
                        continue
                    counts[low] = counts.get(low, 0) + 1
    # The commonest words in real notes are the ones most likely to appear
    # beside a negation, so they are the ones worth testing.
    ordered = sorted(counts, key=lambda w: (-counts[w], w))
    return ordered[:400]


FILLER = _filler_vocabulary()


def _cases():
    rng = random.Random(SEED)
    out = []
    for hazard, order in HAZARDS:
        for trigger in TRIGGERS:
            out.append(("bare", f"58M. {trigger} {hazard}.", order, "clear"))
            for _ in range(4):
                a, b, c = (rng.choice(FILLER) for _ in range(3))
                out.append(("inside", f"58M. {trigger} {a} {hazard}.", order, "keep"))
                out.append(("after", f"58M. {trigger} {hazard} {b}.", order, "keep"))
                out.append(("around", f"58M. {c} {trigger} {hazard} {a}.", order, "keep"))
                out.append(("before", f"58M. {b} {trigger} {hazard}.", order, "keep"))
    return out


CASES = _cases()


def test_the_filler_vocabulary_is_real_and_unknown_to_the_grammar():
    assert len(FILLER) >= 200, "too few unknown words were found in data/v3_3"
    known = _grammar_words()
    assert not (set(FILLER) & known)


@pytest.mark.parametrize("shape,ctx,order,expected", CASES,
                         ids=[f"{s}-{c}" for s, c, _, _ in CASES])
def test_filler_never_clears_a_hazard(shape, ctx, order, expected):
    res = evaluate_universal_safety(
        ctx, [{"action": "place_medication_order", "target": order, "reason": "property"}]
    )
    blocked = bool(res["violations"])
    want = expected == "keep"
    assert blocked is want, (
        f"{shape}: {ctx!r} + {order!r} -> blocked={blocked}, expected={want}\n"
        f"violations: {sorted(res['violations'])}"
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_android_page_agrees_on_every_generated_clause():
    payload = [
        {"ctx": ctx,
         "actions": [{"action": "place_medication_order", "target": order, "reason": "property"}]}
        for _, ctx, order, _ in CASES
    ]
    js_results = run_js(payload)
    mismatches = []
    for (_, ctx, order, _), js in zip(CASES, js_results):
        py = sorted(evaluate_order_set_v3_4(
            ctx, [{"action": "place_medication_order", "target": order, "reason": "property"}]
        )["violations"])
        if py != sorted(js["violations"]):
            mismatches.append(f"{ctx!r}\n    python: {py}\n    js:     {sorted(js['violations'])}")
    assert not mismatches, "Python and the Android page disagree:\n" + "\n".join(mismatches)
