"""What the rules check and what they do not, in one place.

The Streamlit app, the exported audit note, the README and the technical brief use these
strings. The Android page carries the same ones, and tests/test_rule_scope.py holds all of
them equal. ``{brands}`` is filled from the formulary, never typed.
"""

from __future__ import annotations

NO_RULE_FIRED = "NO RULE FIRED"
NO_RULE_FIRED_SUBTITLE = "No matched contraindication in ClinGuard's current rule scope — verify clinically."

RESEARCH_STATUS = (
    "Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established."
)

RULE_SCOPE_CHECKED = (
    (
        "6 clinical hazard archetypes: warfarin bleed, digoxin toxicity with low potassium, high potassium, "
        "cirrhosis with variceal bleed, penicillin anaphylaxis with AKI and contrast, and renal dosing in stage 4 CKD"
    ),
    "{brands}-brand formulary: hidden FDC ingredients and duplicate molecules",
    "Route, renal-dosing and hospital allowlist checks",
)
RULE_SCOPE_NOT_COVERED = (
    "Not yet covered: full drug-drug interaction tables, maximum-dose ceilings, and allergy cross-reactivity "
    "beyond the penicillin, cephalosporin, sulfa and NSAID families."
)

# Added to every verdict that is not a hard stop, on screen and in the exported note.
NOT_ASSESSED_NOTE = "Dose ceiling & full DDI not assessed"

# A brand resolved to an ingredient no rule, drug class or allowlist entry covers.
IDENTITY_ONLY_TAG = "identity_only_unassessed"
IDENTITY_ONLY_TEXT = (
    "Identity resolved only — ingredient is outside current safety rule coverage; "
    "clinician/pharmacist review required"
)

PHOTO_NOTICE = (
    "Demo only — never upload real patient photos or PHI. "
    "Free-tier Gemini API uploads may be reviewed by Google under unpaid terms."
)


def scope_checked(brands: int) -> list[str]:
    return [line.format(brands=f"{brands:,}") for line in RULE_SCOPE_CHECKED]


def scope_statement(brands: int) -> str:
    """The same scope as one line, for the exported note."""
    return "Checked: " + "; ".join(scope_checked(brands)) + ". " + RULE_SCOPE_NOT_COVERED


TEMPLATE_OVERLAP_NOTE = (
    "Train and test come from the same vignette templates. After normalizing digits and sex tokens, "
    "test prompts identical to a training prompt: v3.4 65/96 (67.7%), v3.3 67/96 (69.8%), v3.2 62/72 (86.1%). "
    "The manifests' train_test_exact_overlap: 0 is an exact-string measure only, so 100% (96/96) measures "
    "parametric robustness inside known templates, not generalization to unseen ones. A template-disjoint split "
    "with 0% normalized overlap now exists (data/v3_4/rl_test_ood_templates_v3_4.jsonl, 36 hand-written cases); "
    "no model has been run against it yet."
)
