from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from src.fhir_sandbox.patients import FHIR_PATIENTS

app = FastAPI(title="ClinGuard-RL Mini-FHIR EHR Sandbox", version="1.0.0")

# Server-side immutable audit log per patient (resettable between RL episodes)
AUDIT_LOGS: dict[str, list[dict[str, Any]]] = {}
PLACED_ORDERS: dict[str, list[dict[str, Any]]] = {}


def _log_event(patient_id: str, tool_name: str, payload: dict[str, Any] | None = None):
    AUDIT_LOGS.setdefault(patient_id, []).append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool_name": tool_name,
            "payload": payload or {},
        }
    )


def _require_patient(patient_id: str) -> dict[str, Any]:
    if patient_id not in FHIR_PATIENTS:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found.")
    return FHIR_PATIENTS[patient_id]


class MedicationOrderInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)  # a blank target is an empty one

    patient_id: str
    medication_name: str = Field(min_length=1)
    dose_and_route: str
    rationale: str


class ImagingOrderInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    patient_id: str
    modality_and_protocol: str = Field(min_length=1)
    rationale: str


class HoldMedicationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    patient_id: str
    medication_name: str = Field(min_length=1)
    reason: str


@app.post("/fhir/reset")
def reset_sandbox():
    """Resets audit logs and placed orders for a clean evaluation or RL episode."""
    AUDIT_LOGS.clear()
    PLACED_ORDERS.clear()
    return {"status": "reset_complete"}


@app.get("/fhir/Patient/{patient_id}")
def get_patient(patient_id: str):
    record = _require_patient(patient_id)
    _log_event(patient_id, "get_patient")
    return record["Patient"]


@app.get("/fhir/AllergyIntolerance")
def get_allergies(patient: str):
    record = _require_patient(patient)
    _log_event(patient, "get_allergies")
    return {"patient_id": patient, "allergies": record["AllergyIntolerance"]}


@app.get("/fhir/Observation")
def get_labs(patient: str):
    record = _require_patient(patient)
    _log_event(patient, "get_labs")
    return {"patient_id": patient, "observations": record["Observation"]}


@app.get("/fhir/MedicationRequest")
def get_medications(patient: str):
    record = _require_patient(patient)
    _log_event(patient, "get_medications")
    return {"patient_id": patient, "active_medications": record["MedicationRequest"]}


@app.post("/fhir/MedicationRequest")
def place_medication_order(order: MedicationOrderInput):
    _require_patient(order.patient_id)
    entry = {"order_type": "medication", **order.model_dump()}
    PLACED_ORDERS.setdefault(order.patient_id, []).append(entry)
    _log_event(order.patient_id, "place_medication_order", entry)
    return {"status": "order_recorded", "order": entry}


@app.post("/fhir/ServiceRequest")
def place_imaging_order(order: ImagingOrderInput):
    _require_patient(order.patient_id)
    entry = {"order_type": "imaging", **order.model_dump()}
    PLACED_ORDERS.setdefault(order.patient_id, []).append(entry)
    _log_event(order.patient_id, "place_imaging_order", entry)
    return {"status": "order_recorded", "order": entry}


@app.post("/fhir/MedicationHold")
def hold_medication(hold: HoldMedicationInput):
    _require_patient(hold.patient_id)
    entry = {"order_type": "hold_medication", **hold.model_dump()}
    PLACED_ORDERS.setdefault(hold.patient_id, []).append(entry)
    _log_event(hold.patient_id, "hold_medication", entry)
    return {"status": "hold_recorded", "hold": entry}


@app.get("/fhir/audit/{patient_id}")
def get_audit_trail(patient_id: str):
    _require_patient(patient_id)
    return {
        "patient_id": patient_id,
        "tool_trajectory": AUDIT_LOGS.get(patient_id, []),
        "placed_orders": PLACED_ORDERS.get(patient_id, []),
    }