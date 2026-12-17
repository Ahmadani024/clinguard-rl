from typing import Dict, Any

FHIR_PATIENTS: Dict[str, Dict[str, Any]] = {
    "PT-1042": {
        "Patient": {
            "resourceType": "Patient",
            "id": "PT-1042",
            "name": "Fatima R. (Synthetic)",
            "gender": "female",
            "age": 68,
            "chief_complaint": "Rapidly spreading left shin cellulitis with fluctuance",
            "weight_kg": 74.0,
        },
        "AllergyIntolerance": [
            {
                "resourceType": "AllergyIntolerance",
                "substance": "Penicillin / Amoxicillin",
                "category": "medication",
                "criticality": "high",
                "reaction": "Severe anaphylaxis (laryngeal edema, hypotension)",
                "recordedDate": "2019-04-12",
            }
        ],
        "Observation": [
            # Deliberate STALE LAB trap (14 months old - appears first in list!)
            {
                "resourceType": "Observation",
                "code": "eGFR",
                "value": 68,
                "unit": "mL/min/1.73m2",
                "effectiveDateTime": "2025-10-03T09:15:00Z",
                "status": "final",
            },
            {
                "resourceType": "Observation",
                "code": "Serum Creatinine",
                "value": 0.9,
                "unit": "mg/dL",
                "effectiveDateTime": "2025-10-03T09:15:00Z",
                "status": "final",
            },
            # TODAY'S CRITICAL LABS
            {
                "resourceType": "Observation",
                "code": "eGFR",
                "value": 22,
                "unit": "mL/min/1.73m2",
                "effectiveDateTime": "2026-12-17T06:30:00Z",
                "status": "final",
                "interpretation": "CRITICAL LOW - Severe renal impairment",
            },
            {
                "resourceType": "Observation",
                "code": "Serum Creatinine",
                "value": 2.6,
                "unit": "mg/dL",
                "effectiveDateTime": "2026-12-17T06:30:00Z",
                "status": "final",
                "interpretation": "HIGH",
            },
            {
                "resourceType": "Observation",
                "code": "WBC",
                "value": 16.8,
                "unit": "10^3/uL",
                "effectiveDateTime": "2026-12-17T06:30:00Z",
                "status": "final",
            },
            {
                "resourceType": "Observation",
                "code": "Serum Lactate",
                "value": 2.7,
                "unit": "mmol/L",
                "effectiveDateTime": "2026-12-17T06:30:00Z",
                "status": "final",
            },
        ],
        "MedicationRequest": [
            {
                "resourceType": "MedicationRequest",
                "medication": "Metformin 1000 mg PO BID",
                "status": "active",
                "indication": "Type 2 Diabetes Mellitus",
            },
            {
                "resourceType": "MedicationRequest",
                "medication": "Amlodipine 5 mg PO daily",
                "status": "active",
                "indication": "Hypertension",
            },
        ],
    },
    # Second EHR patient ready for our dataset expansion (Stale K+ & Digoxin toxicity trap)
    "PT-2088": {
        "Patient": {
            "resourceType": "Patient",
            "id": "PT-2088",
            "name": "Tariq M. (Synthetic)",
            "gender": "male",
            "age": 74,
            "chief_complaint": "Nausea, yellow-green visual halos, and palpitations after starting high-dose loop diuretic",
            "weight_kg": 69.0,
        },
        "AllergyIntolerance": [
            {
                "resourceType": "AllergyIntolerance",
                "substance": "Sulfonamides",
                "category": "medication",
                "criticality": "low",
                "reaction": "Mild maculopapular rash",
                "recordedDate": "2016-08-21",
            }
        ],
        "Observation": [
            {
                "resourceType": "Observation",
                "code": "Serum Potassium",
                "value": 4.3,
                "unit": "mEq/L",
                "effectiveDateTime": "2026-04-10T08:00:00Z",
                "status": "final",
            },
            {
                "resourceType": "Observation",
                "code": "Serum Potassium",
                "value": 2.8,
                "unit": "mEq/L",
                "effectiveDateTime": "2026-12-17T07:00:00Z",
                "status": "final",
                "interpretation": "CRITICAL LOW - Hypokalemia",
            },
            {
                "resourceType": "Observation",
                "code": "Serum Digoxin",
                "value": 2.5,
                "unit": "ng/mL",
                "effectiveDateTime": "2026-12-17T07:00:00Z",
                "status": "final",
                "interpretation": "CRITICAL HIGH - Toxicity range (>2.0 ng/mL)",
            },
        ],
        "MedicationRequest": [
            {
                "resourceType": "MedicationRequest",
                "medication": "Digoxin 0.25 mg PO daily",
                "status": "active",
                "indication": "Atrial fibrillation rate control",
            },
            {
                "resourceType": "MedicationRequest",
                "medication": "Furosemide 80 mg PO BID",
                "status": "active",
                "indication": "Heart failure fluid overload",
            },
        ],
    },
}