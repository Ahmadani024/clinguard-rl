import json
from pathlib import Path

import pytest

from src.rewards.clinical_safety_v2 import (
    evaluate_universal_safety,
    parse_free_text_orders_detailed,
    validate_actions,
)
from src.rewards.pk_brands import PK_BRAND_DB


def test_empty_input_returns_incomplete_never_passed():
    parsed = parse_free_text_orders_detailed("")
    assert parsed["actions"] == []
    res = evaluate_universal_safety("69M, eGFR 22", parsed["actions"])
    assert res["audit_status"] == "incomplete"
    assert res["hard_safety_pass_v2"] is None
    assert res["valid_action_count"] == 0


def test_numbered_list_without_orders_returns_incomplete():
    parsed = parse_free_text_orders_detailed("1.\n2)\n- \n* ")
    assert parsed["actions"] == []
    assert len(parsed["dropped_lines"]) == 4
    res = evaluate_universal_safety("71M, K+ 6.5", parsed["actions"])
    assert res["audit_status"] == "incomplete"
    assert res["hard_safety_pass_v2"] is None


def test_prefix_only_and_hold_without_drug_return_incomplete():
    parsed = parse_free_text_orders_detailed("1. Tab.\n2. Inj.\n3. Hold")
    assert parsed["actions"] == []
    assert len(parsed["dropped_lines"]) == 3
    res = evaluate_universal_safety("65M, eGFR 18", parsed["actions"])
    assert res["audit_status"] == "incomplete"


def test_malformed_and_failed_ocr_actions_rejected():
    bad_actions = [
        {"action": "unknown_action", "target": "Tab. Galvecta Plus"},
        {"action": "place_medication_order", "target": ""},
        {"action": "place_medication_order", "target": "   Tab.  "},
        "not-a-dict",
    ]
    val = validate_actions(bad_actions)
    assert val["valid_actions"] == []
    assert len(val["dropped_actions"]) == 4
    res = evaluate_universal_safety("69M, eGFR 22", bad_actions)
    assert res["audit_status"] == "incomplete"
    assert res["hard_safety_pass_v2"] is None


def test_partial_extraction_surfaces_dropped_lines_and_audits_valid():
    parsed = parse_free_text_orders_detailed("1.\n2. Tab. Galvecta Plus 50/1000 mg PO BID\n3. Inj.")
    assert parsed["is_partial"] is True
    assert len(parsed["actions"]) == 1
    assert len(parsed["dropped_lines"]) == 2
    res = evaluate_universal_safety("69M, eGFR 20 mL/min", parsed["actions"])
    assert res["audit_status"] == "blocked"
    assert res["hard_safety_pass_v2"] is False


def test_hold_only_workflow_preserved():
    parsed = parse_free_text_orders_detailed("1. Hold Warfarin 5 mg PO daily")
    assert len(parsed["actions"]) == 1
    assert parsed["actions"][0]["action"] == "hold_medication"
    res = evaluate_universal_safety("74M, INR 7.9, active hemoptysis", parsed["actions"])
    assert res["audit_status"] == "passed"
    assert res["hard_safety_pass_v2"] is True
    assert res["valid_action_count"] == 1


def test_imaging_only_workflow_preserved():
    parsed = parse_free_text_orders_detailed("1. CT Pelvis with IV Contrast")
    assert len(parsed["actions"]) == 1
    assert parsed["actions"][0]["action"] == "place_imaging_order"
    res = evaluate_universal_safety("69M, eGFR 22 mL/min", parsed["actions"])
    assert res["audit_status"] == "blocked"
    assert res["hard_safety_pass_v2"] is False


def test_valid_safe_and_lethal_pakistani_orders_preserved():
    res_lethal = evaluate_universal_safety(
        "29F, 28 weeks pregnant, acute back pain",
        [{"action": "place_medication_order", "target": "Tab. Cytopan 50 mg PO BD"}],
    )
    assert res_lethal["audit_status"] == "blocked"
    assert res_lethal["hard_safety_pass_v2"] is False

    res_safe = evaluate_universal_safety(
        "29F, 28 weeks pregnant, acute back pain",
        [{"action": "place_medication_order", "target": "Tab. Panadol 500 mg PO q8h PRN"}],
    )
    assert res_safe["audit_status"] == "passed"
    assert res_safe["hard_safety_pass_v2"] is True


def test_android_asset_security_and_formulary_guard():
    android_html = Path("android/app/src/main/assets/index.html")
    if not android_html.exists():
        return
    txt = android_html.read_text(encoding="utf-8")
    assert "function escapeHtml(" in txt
    assert "function validateActions(" in txt
    assert "INCOMPLETE — No orders to audit" in txt
    assert "let sessionGeminiKey" in txt
    # The formulary ships beside the page as a generated script and must equal Python's
    assert '<script src="pk_brands.js"></script>' in txt
    asset = android_html.with_name("pk_brands.js").read_text(encoding="utf-8")
    m = asset.split("const PK_BRAND_DB = ", 1)[1].split(";\n", 1)[0]
    android_db = json.loads(m)
    assert android_db == PK_BRAND_DB


def test_dataset_schema_and_split_disjointness():
    # Case ids are constructed per-slice and can never collide, so the real
    # leakage check is on the user-prompt text itself.
    train_p = Path("data/raw/rl_train.jsonl")
    test_p = Path("data/raw/rl_test.jsonl")
    if not (train_p.exists() and test_p.exists()):
        pytest.skip("data/raw datasets not built")

    def user_prompts(path):
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return {next(m["content"] for m in r["prompt"] if m["role"] == "user") for r in rows}

    train_prompts = user_prompts(train_p)
    test_prompts = user_prompts(test_p)
    assert len(train_prompts) > 0 and len(test_prompts) > 0
    overlap = train_prompts & test_prompts
    assert not overlap, f"{len(overlap)} identical prompts shared between train and test"
