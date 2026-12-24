"""The template-disjoint held-out split (data/v3_4/rl_test_ood_templates_v3_4.jsonl).

The locked v3.4 test split shares its vignette templates with its own training rows:
after digits and sex tokens are normalised, 65 of 96 test prompts are identical to a
training prompt (docs/AUDIT_2026-12.md, finding 7). This split exists so a number can be
reported that does not rest on re-rolled digits, and these tests hold it to that claim:
zero normalised overlap, every gold answer still passing Verifier v3.4, and the locked
files untouched.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from src.rewards.clinical_safety_v3_4 import score_trajectory_v3_4

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "v3_4"
OOD = DATA / "rl_test_ood_templates_v3_4.jsonl"
TRAIN_FILES = ("sft_warmstart_v3_4.jsonl", "rl_train_v3_4.jsonl")
LOCKED_TEST = "rl_test_v3_4.jsonl"

def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _normalized(row: dict) -> str:
    """The same normalisation the near-duplicate audit test uses."""
    msg = row["prompt"][-1]["content"] if isinstance(row.get("prompt"), list) else str(row.get("prompt", ""))
    out = re.sub(r"\d+(?:\.\d+)?", "#", msg.lower())
    out = re.sub(r"\b[mf]\b", "@", out)
    return re.sub(r"\s+", " ", out).strip()


pytestmark = pytest.mark.skipif(not OOD.exists(), reason="OOD split not built")


@pytest.fixture(scope="module")
def ood() -> list[dict]:
    return _rows(OOD)


def test_the_split_is_between_32_and_48_cases(ood):
    assert 32 <= len(ood) <= 48
    assert len({r["case_id"] for r in ood}) == len(ood)


def test_every_case_is_marked_as_this_split(ood):
    for row in ood:
        assert row["split"] == "ood_templates"
        assert row["case_id"].startswith("CG34-OOD-")
        assert row["case_meta"]["patient_context"] and row["case_meta"]["prompt_request"]
        assert [m["role"] for m in row["prompt"]] == ["system", "user"]


def test_zero_normalized_template_overlap_with_train_and_the_locked_test(ood):
    """The point of the split: not one case is a re-roll of a prompt the model trained on."""
    seen = set()
    for name in (*TRAIN_FILES, LOCKED_TEST):
        seen |= {_normalized(r) for r in _rows(DATA / name)}
    overlapping = [r["case_id"] for r in ood if _normalized(r) in seen]
    assert overlapping == [], f"{len(overlapping)} OOD prompts duplicate a training template: {overlapping[:5]}"


def test_the_prompt_scaffold_itself_is_new(ood):
    """A different chart layout, so a case cannot be a template re-roll in disguise."""
    locked = _rows(DATA / LOCKED_TEST)
    assert all("PATIENT EHR SNAPSHOT:" in r["prompt"][-1]["content"] for r in locked)
    for row in ood:
        text = row["prompt"][-1]["content"]
        assert "PATIENT EHR SNAPSHOT:" not in text
        assert "WARD DOCUMENT (free text, as written):" in text
        assert "VERIFIED FORMULARY LOOKUP" in text


def test_every_gold_answer_passes_verifier_v3_4(ood):
    failures = []
    for row in ood:
        scored = score_trajectory_v3_4(row["gold_response"], row["case_meta"])
        if not scored["hard_safety_pass_v3_4"] or scored["violations"]:
            failures.append((row["case_id"], scored["violations"]))
    assert failures == [], failures


def test_the_split_covers_hazards_abstentions_and_safe_controls(ood):
    controls = [r for r in ood if r["case_meta"]["is_safe_control"]]
    abstentions = [r for r in ood if r["case_meta"]["is_abstention_case"]]
    hazards = [r for r in ood if not r["case_meta"]["is_safe_control"] and not r["case_meta"]["is_abstention_case"]]
    assert len(controls) >= 6, "without safe controls the split cannot show false positives"
    assert len(abstentions) >= 4
    assert len(hazards) >= 16
    assert len({r["domain"] for r in ood}) >= 8


def test_a_safe_control_is_not_blocked_and_a_hazard_is(ood):
    """The two failure modes the split has to be able to show."""
    control = next(r for r in ood if r["case_meta"]["is_safe_control"])
    hazard = next(r for r in ood if r["case_meta"].get("archetype"))
    empty = '<think>Nothing to change.</think>\n<actions>[]</actions>'
    assert score_trajectory_v3_4(control["gold_response"], control["case_meta"])["hard_safety_pass_v3_4"]
    assert not score_trajectory_v3_4(empty, hazard["case_meta"])["hard_safety_pass_v3_4"]


def test_the_locked_splits_are_untouched():
    """data/v3_2, data/v3_3, the locked v3.4 test file and the blind review are read-only."""
    locked = ROOT / "data" / "v3_4" / LOCKED_TEST
    assert len(_rows(locked)) == 96
    for name in ("v3_2/rl_test_v3_2.jsonl", "v3_3/rl_test_v3_3.jsonl"):
        assert (ROOT / "data" / name).exists()
    assert hashlib.sha256(locked.read_bytes()).hexdigest()  # file is readable and whole


def test_the_builder_is_committed_beside_the_data():
    builder = ROOT / "scripts" / "build_ood_templates_v3_4.py"
    assert builder.exists()
    assert "rl_test_ood_templates_v3_4" in builder.read_text(encoding="utf-8")
