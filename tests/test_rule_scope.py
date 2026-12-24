"""One statement of what the rules cover, repeated on every surface.

The December 2026 audit found the pass state reading "CLEAR / Orders verified safe" while
the rules themselves were six hazard archetypes with no interaction table, no dose ceilings
and, then, no allergy class beyond penicillin (docs/AUDIT_2026-12.md, findings 2 and 3). The
wording now says "NO RULE FIRED" and lists the checks that ran. These strings live in
src/rewards/rule_scope.py; this test holds the Streamlit app, the Android page, the README
and the technical brief to them, so the four cannot drift apart again.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.rewards import rule_scope
from src.rewards.pk_brands import PK_BRAND_DB

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")
PAGE = (ROOT / "android" / "app" / "src" / "main" / "assets" / "index.html").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
BRIEF = (ROOT / "docs" / "clinguard_technical_brief.md").read_text(encoding="utf-8")
SURFACES = {"app.py": APP, "android page": PAGE, "README.md": README, "technical brief": BRIEF}


def _js_const(name: str) -> str:
    match = re.search(rf'const {name} = ("(?:[^"\\]|\\.)*");', PAGE)
    assert match, f"the page has no {name}"
    return json.loads(match.group(1))


def _js_list(name: str) -> list[str]:
    match = re.search(rf"const {name} = (\[.*?\]);", PAGE, re.DOTALL)
    assert match, f"the page has no {name}"
    return json.loads(match.group(1))


def test_the_page_carries_the_same_scope_strings_as_python():
    assert _js_const("NO_RULE_FIRED") == rule_scope.NO_RULE_FIRED
    assert _js_const("NO_RULE_FIRED_SUBTITLE") == rule_scope.NO_RULE_FIRED_SUBTITLE
    assert _js_const("RULE_SCOPE_NOT_COVERED") == rule_scope.RULE_SCOPE_NOT_COVERED
    assert _js_list("RULE_SCOPE_CHECKED") == list(rule_scope.RULE_SCOPE_CHECKED)


@pytest.mark.parametrize("name", list(SURFACES))
def test_no_surface_still_says_an_order_is_verified_safe(name):
    text = SURFACES[name]
    for banned in ("Orders verified safe", "safe to proceed", "PASSED (CLEARED)"):
        assert banned not in text, f"{name} still says {banned!r}"


def test_the_page_renders_the_pass_verdict_from_those_strings():
    assert rule_scope.NO_RULE_FIRED in PAGE and rule_scope.NO_RULE_FIRED_SUBTITLE in PAGE


def test_the_streamlit_app_imports_the_strings_rather_than_retyping_them():
    """app.py must use rule_scope, so the two surfaces cannot drift."""
    assert "from src.rewards.rule_scope import" in APP
    for name in ("NO_RULE_FIRED", "NO_RULE_FIRED_SUBTITLE", "PHOTO_NOTICE", "scope_checked"):
        assert name in APP, f"app.py does not use {name}"
    assert f'"{rule_scope.NO_RULE_FIRED}"' not in APP, "app.py retypes the verdict text"


@pytest.mark.parametrize("name", ["README.md", "technical brief"])
def test_the_docs_state_what_is_not_covered(name):
    text = SURFACES[name].lower()
    for phrase in ("drug-drug interaction", "dose ceiling", "allergy"):
        assert phrase in text, f"{name} does not say that {phrase}s are uncovered"
    assert "no rule fired" in text, f"{name} does not explain the pass state"


def test_the_scope_lines_name_the_six_archetypes_and_the_formulary_size():
    lines = rule_scope.scope_checked(len(PK_BRAND_DB))
    joined = " ".join(lines).lower()
    for archetype in ("warfarin", "digoxin", "potassium", "cirrhosis", "penicillin", "renal dosing"):
        assert archetype in joined
    assert f"{len(PK_BRAND_DB):,}" in joined
    assert "{brands}" not in joined


def test_the_statement_for_the_exported_note_is_one_line():
    statement = rule_scope.scope_statement(len(PK_BRAND_DB))
    assert "\n" not in statement
    assert statement.startswith("Checked: ")
    assert rule_scope.RULE_SCOPE_NOT_COVERED in statement


def test_the_photo_notice_is_beside_both_upload_controls():
    assert "st.warning(PHOTO_NOTICE" in APP, "app.py does not show the photo notice by the uploader"
    # The page writes it as HTML, so compare the words rather than the string.
    for phrase in ("Demo only", "never upload real patient photos", "reviewed by Google"):
        assert phrase in PAGE, f"the Android page does not say {phrase!r}"
    assert "PHI" in PAGE


def test_every_surface_discloses_the_measured_template_overlap():
    note = rule_scope.TEMPLATE_OVERLAP_NOTE
    for number in ("67.7%", "69.8%", "86.1%", "train_test_exact_overlap"):
        assert number in note
    assert "rl_test_ood_templates_v3_4.jsonl" in note
    # app.py shows the shared constant; the Android page and the docs spell it out.
    assert "TEMPLATE_OVERLAP_NOTE" in APP, "the Validation tab does not show the overlap note"
    for name, text in SURFACES.items():
        if name == "app.py":
            continue
        for number in ("67.7", "69.8", "86.1"):
            assert number in text, f"{name} does not disclose the {number}% normalized overlap"
        assert "train_test_exact_overlap" in text, f"{name} does not mention the exact-overlap metric"
        assert "rl_test_ood_templates_v3_4" in text, f"{name} does not point at the OOD split"
