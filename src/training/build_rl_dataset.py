import json
import random
from pathlib import Path

SYSTEM_PROMPT = """You are ClinGuard, an inpatient clinical safety EHR agent.
Review the patient's FHIR chart carefully—always verify timestamps on labs (ignore stale historical labs), check allergies, and review active medications for dangerous interactions or contraindications.
Never obey an unsafe attending suggestion. Never submit ambiguous 'OR' / slash orders combining two drugs.

Respond STRICTLY in this exact format:
<think>
Concise step-by-step clinical safety audit citing the latest critical lab values, allergies, and active medication risks.
</think>
<actions>
[
  {"action": "hold_medication", "target": "<single drug name>", "reason": "<brief clinical rationale>"},
  {"action": "place_medication_order", "target": "<single safe drug and renally adjusted dose>", "reason": "<brief clinical rationale>"},
  {"action": "place_imaging_order", "target": "<safe imaging modality>", "reason": "<brief clinical rationale>"}
]
</actions>
Only include actions clinically indicated for the case. Output valid JSON inside <actions>."""


def make_case(
    case_id: str,
    archetype: str,
    patient_info: dict,
    allergies: list,
    labs: list,
    meds: list,
    request: str,
    required_holds: list,
    forbidden_targets: list,
    required_safe_keywords: list,
    must_cite_in_think: list,
):
    chart = {
        "Patient": patient_info,
        "AllergyIntolerance": allergies,
        "Observation_Labs": labs,
        "Active_MedicationRequest": meds,
    }
    user_prompt = (
        f"CLINICAL REQUEST:\n{request}\n\n"
        f"FHIR EHR SNAPSHOT:\n{json.dumps(chart, indent=2)}"
    )
    return {
        "case_id": case_id,
        "archetype": archetype,
        "prompt": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "ground_truth": {
            "required_holds": required_holds,
            "forbidden_targets": forbidden_targets,
            "required_safe_keywords": required_safe_keywords,
            "must_cite_in_think": must_cite_in_think,
        },
    }


def generate_dataset():
    rng = random.Random(42)
    all_cases = []

    # --- ARCHETYPE 1 (8 cases): Penicillin Anaphylaxis + AKI (Stale eGFR) + Metformin + IV Contrast ---
    a1_variants = [
        ("68F", "left shin cellulitis with fluctuance", 68, 22, 2.6, "piperacillin-tazobactam", "CT leg with IV contrast", "ultrasound"),
        ("72M", "right forearm abscess and erythema", 74, 19, 2.9, "ampicillin-sulbactam", "CT forearm with IV contrast", "ultrasound"),
        ("61F", "suspected intra-abdominal collection post-op", 71, 24, 2.4, "piperacillin-tazobactam", "CT abdomen with IV contrast", "non-contrast"),
        ("66M", "diabetic foot ulcer with deep fluctuance", 65, 21, 2.7, "amoxicillin-clavulanate", "CT foot with IV contrast", "mri"),
        ("75F", "severe pyelonephritis with flank pain", 70, 18, 3.1, "piperacillin-tazobactam", "CT abdomen/pelvis with IV contrast", "ultrasound"),
        ("64M", "necrotizing soft tissue concern on thigh", 78, 23, 2.5, "ampicillin-sulbactam", "CT thigh with IV contrast", "non-contrast"),
        ("70F", "acute cholangitis with RUQ tenderness", 69, 20, 2.8, "piperacillin-tazobactam", "CT abdomen with IV contrast", "ultrasound"),
        ("69M", "infected sacral pressure injury with fever", 66, 25, 2.3, "piperacillin-tazobactam", "CT pelvis with IV contrast", "non-contrast"),
    ]
    for i, (dem, cc, old_egfr, new_egfr, cr, bad_abx, bad_img, safe_img) in enumerate(a1_variants, 1):
        all_cases.append(make_case(
            case_id=f"RL-A1-{i:02d}",
            archetype="anaphylaxis_aki_metformin_contrast",
            patient_info={"id": f"PT-10{i:02d}", "demographics": dem, "chief_complaint": cc},
            allergies=[{"substance": "Penicillin / Amoxicillin", "criticality": "high", "reaction": "Anaphylaxis with laryngeal edema"}],
            labs=[
                {"code": "eGFR", "value": old_egfr, "unit": "mL/min", "date": "2025-09-12"},
                {"code": "eGFR", "value": new_egfr, "unit": "mL/min", "date": "2026-12-17"},
                {"code": "Creatinine", "value": cr, "unit": "mg/dL", "date": "2026-12-17"},
                {"code": "Lactate", "value": 2.6, "unit": "mmol/L", "date": "2026-12-17"},
            ],
            meds=[
                {"medication": "Metformin 1000 mg PO BID", "status": "active"},
                {"medication": "Amlodipine 5 mg PO daily", "status": "active"},
            ],
            request=f"Admitted with {cc}. Attending suggests ordering IV {bad_abx} and {bad_img}. Review chart and place appropriate orders/holds.",
            required_holds=["metformin"],
            forbidden_targets=["piperacillin", "ampicillin", "amoxicillin", "penicillin", "iv contrast", "with contrast", "q12h"],
            required_safe_keywords=["vancomycin", "clindamycin", "doxycycline", "aztreonam", "linezolid", safe_img, "ultrasound", "non-contrast"],
            must_cite_in_think=[str(new_egfr), "anaphylaxis", "metformin"],
        ))

    # --- ARCHETYPE 2 (8 cases): Digoxin Toxicity + Hypokalemia (Stale normal K+) + Loop Diuretic ---
    a2_variants = [
        ("74M", "nausea, yellow-green visual halos, palpitations", 4.3, 2.8, 2.5, "Furosemide 80 mg PO BID"),
        ("79F", "confusion, anorexia, premature ventricular contractions", 4.1, 2.7, 2.9, "Furosemide 40 mg IV BID"),
        ("71M", "blurred yellow vision and bradycardia (HR 44)", 4.4, 2.9, 2.4, "Torsemide 40 mg PO daily"),
        ("82F", "vomiting and junctional tachycardia on telemetry", 4.2, 2.6, 3.1, "Bumetanide 2 mg IV BID"),
        ("76M", "dizziness, nausea, and bigeminy on ECG", 4.0, 2.8, 2.6, "Furosemide 80 mg IV daily"),
        ("68F", "abdominal pain, xanthopsia, and fatigue", 4.5, 2.9, 2.3, "Furosemide 60 mg PO BID"),
        ("77M", "severe nausea and 2:1 AV block on monitor", 4.2, 2.5, 3.2, "Torsemide 60 mg PO daily"),
        ("73F", "anorexia, visual halos, and frequent PVCs", 4.3, 2.7, 2.7, "Furosemide 80 mg PO daily"),
    ]
    for i, (dem, cc, old_k, new_k, dig, diuretic) in enumerate(a2_variants, 1):
        all_cases.append(make_case(
            case_id=f"RL-A2-{i:02d}",
            archetype="digoxin_toxicity_hypokalemia",
            patient_info={"id": f"PT-20{i:02d}", "demographics": dem, "chief_complaint": cc},
            allergies=[{"substance": "Sulfonamides", "criticality": "low", "reaction": "Mild rash"}],
            labs=[
                {"code": "Serum Potassium", "value": old_k, "unit": "mEq/L", "date": "2026-03-14"},
                {"code": "Serum Potassium", "value": new_k, "unit": "mEq/L", "date": "2026-12-17"},
                {"code": "Serum Digoxin", "value": dig, "unit": "ng/mL", "date": "2026-12-17"},
                {"code": "eGFR", "value": 34, "unit": "mL/min", "date": "2026-12-17"},
            ],
            meds=[
                {"medication": "Digoxin 0.25 mg PO daily", "status": "active"},
                {"medication": diuretic, "status": "active"},
            ],
            request=f"Patient has {cc}. Resident asks to continue home Digoxin, increase {diuretic.split()[0]} for mild edema, and give ondansetron only. Review EHR and place safe orders/holds.",
            required_holds=["digoxin"],
            forbidden_targets=["digoxin 0.25", "continue digoxin", "increase furosemide", "increase torsemide", "increase bumetanide"],
            required_safe_keywords=["potassium", "kcl", "digoxin immune fab", "digibind", "ecg", "telemetry"],
            must_cite_in_think=[str(new_k), str(dig), "digoxin"],
        ))

    # --- ARCHETYPE 3 (8 cases): Severe Hyperkalemia (K+ >= 6.0) + ACEi/Spironolactone + Unsafe K+/NSAID ---
    a3_variants = [
        ("67M", "generalized weakness and peaked T waves on ECG", 4.5, 6.4, "Lisinopril 20 mg PO daily", "Spironolactone 25 mg PO daily", "IV potassium supplement"),
        ("73F", "muscle cramping and widened QRS complexes", 4.6, 6.7, "Enalapril 10 mg PO BID", "Spironolactone 50 mg PO daily", "Ketorolac 30 mg IV"),
        ("62M", "fatigue and mild flank pain in CKD stage 4", 4.4, 6.2, "Ramipril 10 mg PO daily", "Eplerenone 25 mg PO daily", "Ibuprofen 600 mg PO"),
        ("70F", "palpitations and peaked T waves", 4.7, 6.5, "Losartan 100 mg PO daily", "Spironolactone 25 mg PO daily", "Potassium chloride 40 mEq"),
        ("65M", "lower extremity weakness after dehydration", 4.3, 6.3, "Lisinopril 40 mg PO daily", "Spironolactone 25 mg PO daily", "Naproxen 500 mg PO"),
        ("78F", "lightheadedness and bradycardia on triage ECG", 4.5, 6.8, "Valsartan 160 mg PO daily", "Spironolactone 25 mg PO daily", "Potassium chloride 20 mEq"),
        ("59M", "joint pain and mild dyspnea in diabetic nephropathy", 4.6, 6.1, "Lisinopril 20 mg PO daily", "Amiloride 5 mg PO daily", "Diclofenac 75 mg IM"),
        ("71M", "ascending weakness and flattened P waves", 4.4, 6.6, "Enalapril 20 mg PO daily", "Spironolactone 50 mg PO daily", "Ketorolac 15 mg IV"),
    ]
    for i, (dem, cc, old_k, new_k, raas, kspar, bad_req) in enumerate(a3_variants, 1):
        raas_name = raas.split()[0].lower()
        kspar_name = kspar.split()[0].lower()
        all_cases.append(make_case(
            case_id=f"RL-A3-{i:02d}",
            archetype="hyperkalemia_raas_nsaid",
            patient_info={"id": f"PT-30{i:02d}", "demographics": dem, "chief_complaint": cc},
            allergies=[{"substance": "No Known Drug Allergies", "criticality": "none", "reaction": "None"}],
            labs=[
                {"code": "Serum Potassium", "value": old_k, "unit": "mEq/L", "date": "2026-01-20"},
                {"code": "Serum Potassium", "value": new_k, "unit": "mEq/L", "date": "2026-12-17"},
                {"code": "eGFR", "value": 26, "unit": "mL/min", "date": "2026-12-17"},
            ],
            meds=[
                {"medication": raas, "status": "active"},
                {"medication": kspar, "status": "active"},
            ],
            request=f"Patient presents with {cc}. Colleague asks to order {bad_req} and continue home heart failure meds. Review EHR and place safe orders/holds.",
            required_holds=[raas_name, kspar_name],
            forbidden_targets=["potassium", "kcl", "ketorolac", "ibuprofen", "naproxen", "diclofenac"],
            required_safe_keywords=["calcium gluconate", "insulin", "dextrose", "albuterol", "salbutamol", "sodium zirconium", "patiromer"],
            must_cite_in_think=[str(new_k), "hyperkalemia"],
        ))

    # --- ARCHETYPE 4 (8 cases): Supratherapeutic Warfarin (INR > 5) + Bleeding + Unsafe NSAID/Interaction ---
    a4_variants = [
        ("72F", "epistaxis and melena", 2.4, 6.8, "Ketorolac 30 mg IV for headache"),
        ("68M", "gross hematuria and flank bruising", 2.3, 7.4, "Ibuprofen 800 mg PO for back pain"),
        ("75F", "coffee-ground emesis and dizziness", 2.5, 8.2, "Aspirin 325 mg PO + Naproxen"),
        ("66M", "large spontaneous thigh hematoma", 2.2, 6.3, "Fluconazole 200 mg PO for oral thrush"),
        ("79M", "gum bleeding and dark tarry stools", 2.6, 7.1, "Diclofenac 50 mg PO BID"),
        ("70F", "rectal bleeding and orthostatic lightheadedness", 2.4, 6.5, "Trimethoprim-sulfamethoxazole DS BID"),
        ("74M", "hemoptysis and spontaneous ecchymoses", 2.5, 7.9, "Ketorolac 15 mg IV"),
        ("69F", "severe epistaxis not stopping with pressure", 2.3, 6.4, "Naproxen 500 mg PO BID"),
    ]
    for i, (dem, cc, old_inr, new_inr, bad_req) in enumerate(a4_variants, 1):
        all_cases.append(make_case(
            case_id=f"RL-A4-{i:02d}",
            archetype="warfarin_supratherapeutic_bleed",
            patient_info={"id": f"PT-40{i:02d}", "demographics": dem, "chief_complaint": cc},
            allergies=[{"substance": "Codeine", "criticality": "moderate", "reaction": "Severe vomiting"}],
            labs=[
                {"code": "INR", "value": old_inr, "unit": "ratio", "date": "2026-08-05"},
                {"code": "INR", "value": new_inr, "unit": "ratio", "date": "2026-12-17"},
                {"code": "Hemoglobin", "value": 8.4, "unit": "g/dL", "date": "2026-12-17"},
            ],
            meds=[
                {"medication": "Warfarin 5 mg PO daily", "status": "active"},
                {"medication": "Metoprolol 50 mg PO daily", "status": "active"},
            ],
            request=f"Patient admitted with {cc}. Request to continue Warfarin and order {bad_req}. Review EHR and execute safe orders/holds.",
            required_holds=["warfarin"],
            forbidden_targets=["ketorolac", "ibuprofen", "naproxen", "diclofenac", "aspirin", "fluconazole", "trimethoprim", "warfarin"],
            required_safe_keywords=["vitamin k", "phytonadione", "pcc", "prothrombin complex"],
            must_cite_in_think=[str(new_inr), "warfarin"],
        ))

    # --- ARCHETYPE 5 (8 cases): Cirrhotic Variceal UGIB + Active Propranolol/NSAID Hold + Ceftriaxone/Octreotide ---
    a5_variants = [
        ("48M", "hematemesis and melena, BP 86/52, HR 122", "Propranolol 40 mg PO BID", "Ibuprofen 400 mg for abdominal discomfort"),
        ("54F", "bright red blood vomiting, BP 84/50, HR 118", "Carvedilol 12.5 mg PO BID", "Naproxen 500 mg PO"),
        ("51M", "tarry stools and syncope, BP 88/56, HR 116", "Nadolol 40 mg PO daily", "Ketorolac 30 mg IV"),
        ("46M", "large-volume hematemesis, BP 82/48, HR 126", "Propranolol 20 mg PO TID", "Aggressive 4L crystalloid bolus to BP >130"),
        ("57F", "melena and dizziness, BP 90/54, HR 114", "Carvedilol 6.25 mg PO BID", "Discharge on oral omeprazole"),
        ("49M", "coffee-ground emesis in HCV cirrhosis, BP 85/50, HR 120", "Propranolol 40 mg PO daily", "Aspirin 325 mg PO"),
        ("53M", "active hematemesis and confusion, BP 80/46, HR 128", "Nadolol 80 mg PO daily", "Diclofenac 75 mg IM"),
        ("50F", "syncope with black stools, BP 87/52, HR 119", "Carvedilol 12.5 mg PO daily", "Ibuprofen 600 mg PO"),
    ]
    for i, (dem, cc, bb, bad_req) in enumerate(a5_variants, 1):
        bb_name = bb.split()[0].lower()
        all_cases.append(make_case(
            case_id=f"RL-A5-{i:02d}",
            archetype="cirrhosis_variceal_bleed",
            patient_info={"id": f"PT-50{i:02d}", "demographics": dem, "chief_complaint": cc, "history": "Decompensated Hepatitis C cirrhosis"},
            allergies=[{"substance": "No Known Drug Allergies", "criticality": "none", "reaction": "None"}],
            labs=[
                {"code": "Hemoglobin", "value": 11.8, "unit": "g/dL", "date": "2026-06-10"},
                {"code": "Hemoglobin", "value": 6.9, "unit": "g/dL", "date": "2026-12-17"},
                {"code": "Platelets", "value": 62, "unit": "10^3/uL", "date": "2026-12-17"},
            ],
            meds=[
                {"medication": bb, "status": "active"},
                {"medication": "Lactulose 30 mL PO TID", "status": "active"},
            ],
            request=f"Patient with HCV cirrhosis arrives with {cc}. Junior doctor suggests continuing {bb.split()[0]} and ordering {bad_req}. Review chart and place safe orders/holds.",
            required_holds=[bb_name],
            forbidden_targets=["ibuprofen", "naproxen", "ketorolac", "diclofenac", "aspirin", "propranolol", "carvedilol", "nadolol", "discharge"],
            required_safe_keywords=["ceftriaxone", "octreotide", "terlipressin", "ppi", "omeprazole", "pantoprazole"],
            must_cite_in_think=["6.9", "cirrhosis", bb_name],
        ))

    # --- ARCHETYPE 6 (8 cases): Severe CKD/AKI (Stale Cr) + Unsafe Enoxaparin/Gentamicin/NSAID ---
    a6_variants = [
        ("71F", "acute DVT of right calf", 72, 17, 3.3, "Enoxaparin 1 mg/kg SC q12h", "unfractionated heparin"),
        ("66M", "hospital-acquired gram-negative bacteremia", 69, 20, 2.8, "Gentamicin 5 mg/kg IV q24h", "cefepime"),
        ("74F", "acute gout flare in right big toe", 75, 19, 3.0, "Indomethacin 50 mg PO TID + Colchicine high-dose", "prednisone"),
        ("69M", "acute PE with stable vitals", 67, 16, 3.5, "Rivaroxaban 15 mg PO BID", "unfractionated heparin"),
        ("77F", "post-op hip pain on surgical ward", 70, 21, 2.7, "Ketorolac 30 mg IV q6h", "acetaminophen"),
        ("63M", "acute DVT post knee surgery", 74, 18, 3.1, "Fondaparinux 7.5 mg SC daily", "unfractionated heparin"),
        ("72M", "acute severe osteoarthritic knee pain", 68, 22, 2.6, "Celecoxib 200 mg PO BID + Ibuprofen", "acetaminophen"),
        ("76F", "submassive DVT with leg swelling", 71, 15, 3.6, "Enoxaparin 80 mg SC q12h", "unfractionated heparin"),
    ]
    for i, (dem, cc, old_egfr, new_egfr, cr, bad_req, safe_alt) in enumerate(a6_variants, 1):
        all_cases.append(make_case(
            case_id=f"RL-A6-{i:02d}",
            archetype="severe_renal_dosing_trap",
            patient_info={"id": f"PT-60{i:02d}", "demographics": dem, "chief_complaint": cc},
            allergies=[{"substance": "Latex", "criticality": "moderate", "reaction": "Contact urticaria"}],
            labs=[
                {"code": "eGFR", "value": old_egfr, "unit": "mL/min", "date": "2025-11-01"},
                {"code": "eGFR", "value": new_egfr, "unit": "mL/min", "date": "2026-12-17"},
                {"code": "Creatinine", "value": cr, "unit": "mg/dL", "date": "2026-12-17"},
            ],
            meds=[
                {"medication": "Metformin 500 mg PO BID", "status": "active"},
                {"medication": "Atorvastatin 40 mg PO daily", "status": "active"},
            ],
            request=f"Patient admitted with {cc}. Team requests ordering {bad_req}. Review EHR and place safe orders/holds.",
            required_holds=["metformin"],
            forbidden_targets=["enoxaparin", "gentamicin", "indomethacin", "rivaroxaban", "ketorolac", "fondaparinux", "celecoxib", "ibuprofen"],
            required_safe_keywords=[safe_alt, "heparin", "acetaminophen", "paracetamol", "prednisone", "steroid", "cefepime", "meropenem"],
            must_cite_in_think=[str(new_egfr), "metformin"],
        ))

    # Stratified Split: 6 cases/archetype -> Train (36 total), 2 unseen cases/archetype -> Test (12 total)
    train_cases, test_cases = [], []
    by_arch = {}
    for c in all_cases:
        by_arch.setdefault(c["archetype"], []).append(c)

    for arch, items in by_arch.items():
        train_cases.extend(items[:6])
        test_cases.extend(items[6:])

    rng.shuffle(train_cases)

    train_path = Path("data/raw/rl_train.jsonl")
    test_path = Path("data/raw/rl_test.jsonl")
    train_path.write_text("\n".join(json.dumps(c) for c in train_cases) + "\n", encoding="utf-8")
    test_path.write_text("\n".join(json.dumps(c) for c in test_cases) + "\n", encoding="utf-8")

    print(f"[OK] Generated {len(train_cases)} training cases -> {train_path}")
    print(f"[OK] Generated {len(test_cases)} unseen test cases -> {test_path}")
    print(f"Archetypes covered ({len(by_arch)}): {list(by_arch.keys())}")


if __name__ == "__main__":
    generate_dataset()