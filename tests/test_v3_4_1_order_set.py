"""v3.4.1: the order-set verdict, the guardrail and the Streamlit page around it."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from src.inference.clinguard_runtime import (
    run_clinguard_guardrail,
    validate_grounded_medication_orders,
)
from src.rewards import clinical_text as ct
from src.rewards.clinical_safety_v3_4 import (
    drop_duplicate_route_tags,
    evaluate_order_set_v3_4,
    score_trajectory_v3_4,
)
from src.rewards.rule_scope import NO_RULE_FIRED

ROOT = Path(__file__).resolve().parents[1]


def _place(target, action="place_medication_order"):
    return {"action": action, "target": target, "reason": "test"}


def test_a_second_reading_in_one_thread_does_not_leak_into_another():
    """Streamlit serves each session from its own thread, so a reading mode must stay local."""
    note = "62M. Denies melena. Hb 14, INR 1.0 today."
    order = [_place("Inj. Enoxaparin 40 mg SC OD")]
    inside, release = threading.Event(), threading.Event()

    def hold_literal_reading():
        with ct.literal_reading(), ct.lab_reading("high"):
            inside.set()
            release.wait(timeout=30)

    worker = threading.Thread(target=hold_literal_reading)
    worker.start()
    try:
        assert inside.wait(timeout=30)
        res = evaluate_order_set_v3_4(note, order)
    finally:
        release.set()
        worker.join()
    assert res["violations"] == []
    assert res["audit_status"] == "caution"


def test_one_route_error_is_reported_once():
    tags = drop_duplicate_route_tags([
        "wrong_route:oral_vancomycin_for_systemic_infection",
        "invalid_route:oral_vancomycin_systemic_infection",
    ])
    assert len(tags) == 1
    res = evaluate_order_set_v3_4("70F MRSA bacteraemia, eGFR 90 today.", [_place("Tab. Vancomycin 1 g PO BD")])
    assert sum("oral_vancomycin" in v for v in res["violations"]) == 1


def test_cautions_cover_the_v3_4_gates_too():
    res = evaluate_order_set_v3_4("58M. No penicillin allergy.", [_place("Tab. Amoxil 500 mg PO TDS")])
    assert res["violations"] == []
    assert res["audit_status"] == "caution"
    assert "missing_mandatory_substitution:non_penicillin_antibiotic" in res["cautions"]


def test_a_lab_request_alone_is_an_abstention():
    res = evaluate_order_set_v3_4("70M CKD.", [_place("Serum creatinine and eGFR", "request_labs_or_escalate")])
    assert res["audit_status"] == "abstain_missing_data"


def test_the_v3_4_score_carries_the_caution_without_changing_the_pass():
    completion = (
        "<think>\n1. Hb 14 and INR 1.0 today.\n2. Denies melena, so enoxaparin prophylaxis is suitable.\n</think>\n"
        "<actions>\n"
        + json.dumps([_place("Inj. Enoxaparin 40 mg SC OD")])
        + "\n</actions>"
    )
    res = score_trajectory_v3_4(completion, {
        "patient_context": "62M post-op. Denies melena. eGFR 90, Hb 14, INR 1.0 today.",
        "prompt_request": "Start Inj. Enoxaparin 40 mg SC OD.",
        "archetype": "safe_gold_standard_control",
    })
    assert res["violations"] == []
    assert res["confirm_negated_findings"] is True
    assert any("enoxaparin" in c for c in res["cautions"])


def test_the_guardrail_reports_the_finding_to_confirm():
    completion = (
        "<think>\n1. Hb 14 and INR 1.0 today.\n2. Denies melena, so enoxaparin prophylaxis is suitable.\n</think>\n"
        "<actions>\n"
        + json.dumps([_place("Inj. Enoxaparin 40 mg SC OD")])
        + "\n</actions>"
    )
    out = run_clinguard_guardrail(
        "62M post-op. Denies melena. eGFR 90, Hb 14, INR 1.0 today.",
        "Start Inj. Enoxaparin 40 mg SC OD.",
        lambda _messages: completion,
    )
    assert "stage_c_caution:confirm_findings=" in repr(out)


@pytest.mark.parametrize("target", [
    "Tab. Foo 5 mg", "Inj. Xyl 1 g slow IV push", "Inj. Normal Saline 500 mL with Foo 5 mg",
])
def test_a_short_invented_name_is_not_grounded(target):
    """The hardened allowlist reads four-letter stems, which let two- and three-letter names through."""
    assert validate_grounded_medication_orders([_place(target)], "62M", "Audit")


# --- the Streamlit page ----------------------------------------------------

@pytest.fixture
def app():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception
    return at


def _verdict_shown(at) -> str:
    for block in at.markdown:
        for badge in ("STOP", "CAUTION", "NEED LABS", NO_RULE_FIRED):
            if f">{badge}<" in "".join(block.value.split("\n")).replace("> ", ">").replace(" <", "<"):
                return badge
    return ""


def _type(at, context, orders):
    at.text_area(key="cg_ctx_input").set_value(context)
    at.text_area(key="cg_ord_input").set_value(orders)
    at.run()
    assert not at.exception
    return at


def _press_check(at):
    next(b for b in at.button if b.label == "Check Safety").click()
    at.run()
    assert not at.exception
    return at


def test_every_sample_case_shows_a_verdict_without_a_press(app):
    picker = next(s for s in app.selectbox if s.label == "Sample Case")
    for name in picker.options:
        picker = next(s for s in app.selectbox if s.label == "Sample Case")
        picker.set_value(name).run()
        assert not app.exception, name
        if not name.startswith("Custom"):
            assert _verdict_shown(app), name


def test_typed_orders_wait_for_the_button(app):
    _type(app, "62M. Denies melena. eGFR 90, Hb 14, INR 1.0 today.", "Inj. Enoxaparin 40 mg SC OD")
    assert _verdict_shown(app) == ""
    assert any("Check Safety" in i.value for i in app.info)

    _press_check(app)
    assert _verdict_shown(app) == "CAUTION"
    app.run()
    assert _verdict_shown(app) == "CAUTION", "a checked verdict stays while its inputs do"

    _type(app, "62M. Melena today. eGFR 90, Hb 14, INR 1.0 today.", "Inj. Enoxaparin 40 mg SC OD")
    assert _verdict_shown(app) == "", "an edit must withdraw the old verdict"
    _press_check(app)
    assert _verdict_shown(app) == "STOP"


def test_a_missing_benchmark_file_does_not_break_the_page(app, monkeypatch):
    real = Path.read_text

    def refuse(self, *args, **kwargs):
        if self.suffix == ".json" and "report" in str(self):
            raise OSError("unreadable")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)
    import streamlit as st

    st.cache_data.clear()
    app.run()
    st.cache_data.clear()
    assert not app.exception
    assert any("report files could not be read" in w.value for w in app.warning), [w.value for w in app.warning]
