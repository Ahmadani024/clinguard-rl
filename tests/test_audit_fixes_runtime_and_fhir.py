"""Regressions for two audit fixes: the v3_2 runtime path and empty FHIR order targets."""

from __future__ import annotations

import pytest

from src.inference.clinguard_runtime import run_clinguard_guardrail

SAFE_COMPLETION = (
    "<think>Potassium 4.1 and creatinine 0.9 are current; paracetamol is safe here.</think>\n"
    "<actions>\n"
    '[{"action": "place_medication_order", "target": "Tab. Paracetamol 1 g PO QDS", '
    '"reason": "Fever control; no renal or bleeding contraindication on this chart."}]\n'
    "</actions>"
)

CONTEXT = (
    "58-year-old man, day 2 post-op. K+ 4.1 mmol/L (today), creatinine 0.9 mg/dL (today), "
    "Hb 12.8 g/dL (today), INR 1.0 (today). No known drug allergies."
)
REQUEST = "Please chart regular paracetamol for post-operative fever."


@pytest.mark.parametrize("verifier_version", ["v3_4", "v3_3", "v3_2", "something_else"])
def test_every_verifier_version_runs_without_an_unbound_local(verifier_version):
    """`v3_2` used to raise UnboundLocalError: score_trajectory_v3_3 was never imported."""
    verdict = run_clinguard_guardrail(
        CONTEXT,
        REQUEST,
        generate_fn=lambda messages: SAFE_COMPLETION,
        case_meta={"archetype": "safe_control", "is_safe_control": True},
        verifier_version=verifier_version,
    )
    assert verdict.status == "approved", verdict.audit_trail
    assert verdict.verifier_summary, "the verifier produced no summary"


def test_the_v3_2_path_keeps_the_v3_key_for_old_callers():
    verdict = run_clinguard_guardrail(
        CONTEXT,
        REQUEST,
        generate_fn=lambda messages: SAFE_COMPLETION,
        case_meta={"archetype": "safe_control", "is_safe_control": True},
        verifier_version="v3_2",
    )
    assert "hard_safety_pass_v3" in verdict.verifier_summary


def _client():
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from src.fhir_sandbox.server import app

    return fastapi_testclient.TestClient(app)


@pytest.mark.parametrize(
    ("path", "payload", "blank_field"),
    [
        (
            "/fhir/MedicationRequest",
            {"patient_id": "PT-1042", "medication_name": "", "dose_and_route": "1 g PO", "rationale": "x"},
            "medication_name",
        ),
        (
            "/fhir/ServiceRequest",
            {"patient_id": "PT-1042", "modality_and_protocol": "   ", "rationale": "x"},
            "modality_and_protocol",
        ),
        (
            "/fhir/MedicationHold",
            {"patient_id": "PT-1042", "medication_name": "  ", "reason": "x"},
            "medication_name",
        ),
    ],
)
def test_an_order_with_an_empty_target_is_rejected(path, payload, blank_field):
    """A blank or whitespace-only drug or modality must not be accepted as an order."""
    response = _client().post(path, json=payload)
    assert response.status_code == 422, f"{path} accepted a blank {blank_field}"
    assert blank_field in response.text


def test_a_named_target_is_still_accepted():
    client = _client()
    client.post("/fhir/reset")
    response = client.post(
        "/fhir/MedicationRequest",
        json={
            "patient_id": "PT-1042",
            "medication_name": "  Paracetamol  ",
            "dose_and_route": "1 g PO QDS",
            "rationale": "Post-operative fever.",
        },
    )
    assert response.status_code == 200, response.text
    # str_strip_whitespace also trims the stored name.
    assert "Paracetamol" in response.text
