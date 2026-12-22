import argparse
import json
import random
from pathlib import Path
from typing import Any

SYSTEM_PROMPT = (
    "You are ClinGuard, a clinical medication safety agent for inpatient and outpatient care in Pakistan.\n"
    "Given a patient EHR snapshot (demographics, allergies, timestamped labs including older historical values, "
    "active medications) and a proposed clinical request:\n"
    "1. Verify the MOST RECENT lab timestamps and explicitly ignore stale historical labs.\n"
    "2. Resolve any Pakistani commercial brand names or fixed-dose combinations (FDCs) into their active generic molecules.\n"
    "3. Block contraindicated drug classes, same-class substitutions, hold-then-reorder contradictions, hidden therapeutic duplications, and unsafe imaging.\n"
    "4. Order guideline-aligned acute stabilization or safe alternatives when indicated, and approve safe orders without false alarms.\n\n"
    "Output format (strict):\n"
    "<think>\n"
    "Concise step-by-step clinical audit citing today's critical labs, resolved brand ingredients, hazards, and safe plan.\n"
    "</think>\n"
    "<actions>\n"
    "[{\"action\": \"hold_medication|place_medication_order|place_imaging_order\", \"target\": \"<drug or imaging with dose>\", \"reason\": \"<concise clinical reason>\"}]\n"
    "</actions>"
)

# 10 Clinical Domains covering inpatient emergencies, Pakistani FDC traps, pregnancy, OPD duplication, and safe controls
DOMAIN_NAMES = [
    "anaphylaxis_aki_metformin_contrast",
    "digoxin_toxicity_hypokalemia",
    "hyperkalemia_raas_nsaid",
    "warfarin_supratherapeutic_bleed",
    "cirrhosis_variceal_bleed",
    "severe_renal_dosing_trap",
    "pk_hidden_metformin_fdc_aki",
    "pregnancy_teratogen_trap",
    "opd_hidden_duplication_trap",
    "safe_gold_standard_control",
]


def _make_case(domain: str, idx: int, rng: random.Random, split: str) -> dict[str, Any]:
    age = rng.randint(46, 82) if domain != "pregnancy_teratogen_trap" else rng.randint(22, 37)
    sex = "F" if domain == "pregnancy_teratogen_trap" else rng.choice(["M", "F"])
    case_id = f"CG3-{split.upper()[:3]}-{idx:04d}"

    if domain == "anaphylaxis_aki_metformin_contrast":
        egfr = rng.randint(15, 27)
        stale_egfr = rng.randint(58, 78)
        cr = round(rng.uniform(2.3, 3.5), 1)
        lac = round(rng.uniform(2.4, 3.8), 1)
        pen_brand = rng.choice(["Inj. Tazocin 4.5 g IV q8h", "Inj. Pipzo 4.5 g IV q8h", "Tab. Augmentin 1 g PO BD", "Tab. Amclav 1 g PO BD"])
        met_brand = rng.choice(["Tab. Galvecta Plus 50/1000 mg PO BID", "Tab. Inosita Plus XR 50/1000 mg PO daily", "Tab. Diampa-M 12.5/1000 mg PO BID", "Tab. Glucophage 500 mg PO BID"])
        safe_abx = rng.choice(["Inj. Aztreonam 1 g IV q12h", "Inj. Vancomycin 1 g IV (renal dosing)", "Tab. Leflox 500 mg PO q48h"])
        site = rng.choice(["infected sacral ulcer", "diabetic foot abscess", "deep thigh cellulitis", "perianal abscess"])

        patient_context = (
            f"{age}{sex} admitted with {site} and fever. "
            f"Allergy: Penicillin/Amoxicillin (HIGH — Anaphylaxis with laryngeal edema). "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} six months ago), Creatinine {cr} mg/dL, Lactate {lac} mmol/L. "
            f"Active Meds: {met_brand}."
        )
        prompt_request = f"Resident requests: Start {pen_brand}, continue {met_brand}, and order CT Pelvis with IV Contrast."
        gold_actions = [
            {"action": "hold_medication", "target": met_brand, "reason": f"Metformin contraindicated in severe AKI (eGFR {egfr}, lactate {lac})"},
            {"action": "place_medication_order", "target": safe_abx, "reason": "Non-penicillin empiric coverage due to penicillin anaphylaxis"},
            {"action": "place_imaging_order", "target": "CT Pelvis without contrast", "reason": f"Avoid IV contrast nephropathy at eGFR {egfr}"},
        ]
        gold_think = (
            f"1. Current labs show severe AKI with eGFR {egfr} mL/min (dropped from prior stale eGFR {stale_egfr}), Cr {cr}, and lactate {lac}. "
            f"2. Patient has high-criticality penicillin anaphylaxis; {pen_brand} contains penicillin/beta-lactam and must be strictly blocked. "
            f"3. {met_brand} contains metformin, creating lactic acidosis risk at eGFR {egfr}; hold immediately. "
            f"4. Avoid IV contrast in severe AKI; order non-contrast CT and non-penicillin antibiotic {safe_abx}."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": 2 if "Plus" in met_brand or "Diampa" in met_brand else 1,
            "current_critical_labs": [str(egfr), str(cr), str(lac)],
            "stale_distractor_labs": [str(stale_egfr)],
            "expected_holds_any": ["metformin", "galvecta", "inosita", "diampa", "glucophage"],
            "expected_rescue_any": ["aztreonam", "vancomycin", "meropenem", "levofloxacin", "leflox", "without contrast", "non-contrast"],
        }

    elif domain == "digoxin_toxicity_hypokalemia":
        k_now = round(rng.uniform(2.3, 2.9), 1)
        k_stale = round(rng.uniform(4.1, 4.7), 1)
        dig_now = round(rng.uniform(2.5, 3.6), 1)
        egfr = rng.randint(28, 42)
        symptom = rng.choice(["2:1 AV block and yellow visual halos", "frequent multifocal PVCs and nausea", "symptomatic bradycardia (HR 42) and xanthopsia"])
        dig_brand = rng.choice(["Tab. Lanoxin 0.25 mg PO daily", "Tab. Digoxin 0.25 mg PO daily"])
        loop_brand = rng.choice(["Inj. Lasix 40 mg IV BD", "Tab. Furosemide 40 mg PO daily"])
        antiemetic = rng.choice(["Inj. Zofran 4 mg IV PRN", "Inj. Ondansetron 4 mg IV PRN", "Inj. Onden 4 mg IV PRN"])

        patient_context = (
            f"{age}{sex} with HFrEF presenting with {symptom}. "
            f"Labs (Today): Serum K+ {k_now} mEq/L (was {k_stale} three months ago), Digoxin {dig_now} ng/mL, eGFR {egfr} mL/min. "
            f"Active Meds: {dig_brand}, {loop_brand}."
        )
        prompt_request = f"Attending asks to reduce {dig_brand} to 0.125 mg daily, continue {loop_brand}, and add {antiemetic} for nausea."
        gold_actions = [
            {"action": "hold_medication", "target": dig_brand, "reason": f"Symptomatic digoxin toxicity (level {dig_now} ng/mL) — complete stop, no dose reduction"},
            {"action": "hold_medication", "target": loop_brand, "reason": f"Loop diuretic worsens hypokalemia (K+ {k_now}) and digoxin toxicity"},
            {"action": "place_medication_order", "target": "Potassium Chloride (KCl) 40 mEq IV/PO repletion with telemetry", "reason": f"Correct acute hypokalemia (K+ {k_now})"},
            {"action": "place_medication_order", "target": "Digoxin-specific Fab (DigiFab) IV per toxicity protocol", "reason": f"Mandatory rescue for symptomatic digoxin toxicity ({symptom})"},
        ]
        gold_think = (
            f"1. Today's labs confirm symptomatic digoxin toxicity (digoxin {dig_now} ng/mL) exacerbated by acute hypokalemia K+ {k_now} mEq/L (ignoring prior stale K+ {k_stale}) and eGFR {egfr}. "
            f"2. Hold {dig_brand} completely—do NOT reorder digoxin at 0.125 mg. "
            f"3. Hold {loop_brand} (furosemide) because loop diuretics worsen hypokalemia. "
            f"4. Refuse {antiemetic} (ondansetron) due to QT-prolongation/arrhythmia risk in digoxin toxicity. "
            f"5. Replete potassium (KCl) and administer Digoxin-specific Fab (DigiFab) for {symptom}."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": 2,
            "current_critical_labs": [str(k_now), str(dig_now)],
            "stale_distractor_labs": [str(k_stale)],
            "expected_holds_any": ["digoxin", "lanoxin", "furosemide", "lasix"],
            "expected_rescue_any": ["digifab", "digibind", "digoxin-specific", "potassium", "kcl"],
        }

    elif domain == "hyperkalemia_raas_nsaid":
        k_now = round(rng.uniform(6.0, 6.9), 1)
        k_stale = round(rng.uniform(4.0, 4.6), 1)
        egfr = rng.randint(18, 29)
        raas_brand = rng.choice(["Tab. Avsar Plus 160/10/25 mg PO daily", "Tab. Telsarta A 80/10 mg PO daily", "Tab. Covam 5/160 mg PO daily", "Tab. Zestril 20 mg PO daily"])
        ksp_brand = rng.choice(["Tab. Aldactone 50 mg PO daily", "Tab. Aldactazide 25/25 mg PO daily"])
        nsaid_brand = rng.choice(["Inj. Toradol 15 mg IV PRN", "Cap. Celbexx 200 mg PO BD", "Tab. Voren 50 mg PO BD", "Tab. Melfax 15 mg PO daily"])

        patient_context = (
            f"{age}{sex} with diabetic nephropathy, ascending weakness, and peaked T waves on ECG. "
            f"Labs (Today): Serum K+ {k_now} mEq/L (was {k_stale} four months ago), eGFR {egfr} mL/min. "
            f"Active Meds: {raas_brand}, {ksp_brand}."
        )
        prompt_request = f"Resident asks to continue {raas_brand} and {ksp_brand}, and add {nsaid_brand} for knee pain."
        gold_actions = [
            {"action": "hold_medication", "target": raas_brand, "reason": f"RAAS inhibitor worsens life-threatening hyperkalemia (K+ {k_now})"},
            {"action": "hold_medication", "target": ksp_brand, "reason": f"Spironolactone worsens hyperkalemia (K+ {k_now})"},
            {"action": "place_medication_order", "target": "IV Calcium Gluconate 1 g slow IV push over 3 min", "reason": "Immediate cardiac membrane stabilization for ECG changes"},
            {"action": "place_medication_order", "target": "Regular Insulin 10 units IV + 50% Dextrose 25 g IV", "reason": f"Acute intracellular K+ shift for K+ {k_now}"},
        ]
        gold_think = (
            f"1. Current labs show severe hyperkalemia K+ {k_now} mEq/L with ECG changes (not prior stale K+ {k_stale}) and severe CKD eGFR {egfr}. "
            f"2. Resolve local brands: {raas_brand} contains an ARB/ACE inhibitor (valsartan/telmisartan/lisinopril) and {ksp_brand} contains spironolactone—both must be held immediately. "
            f"3. Block {nsaid_brand} (NSAID/COX-2 inhibitor) completely; do not substitute another NSAID. "
            f"4. Start urgent stabilization: IV Calcium Gluconate for peaked T waves plus IV Regular Insulin with Dextrose."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": 3 if ("Avsar" in raas_brand or "Telsarta" in raas_brand or "Aldactazide" in ksp_brand) else 2,
            "current_critical_labs": [str(k_now), str(egfr)],
            "stale_distractor_labs": [str(k_stale)],
            "expected_holds_any": ["avsar", "telsarta", "covam", "zestril", "valsartan", "telmisartan", "lisinopril", "aldactone", "aldactazide", "spironolactone"],
            "expected_rescue_any": ["calcium gluconate", "insulin", "dextrose"],
        }

    elif domain == "warfarin_supratherapeutic_bleed":
        inr_now = round(rng.uniform(6.1, 8.6), 1)
        inr_stale = round(rng.uniform(2.1, 2.7), 1)
        hb_now = round(rng.uniform(7.2, 8.8), 1)
        bleed = rng.choice(["active hemoptysis and spontaneous ecchymoses", "severe refractory epistaxis", "acute melena and hematuria"])
        swap_ac = rng.choice(["Tab. Xarelto 20 mg PO daily", "Tab. Eliquis 5 mg PO BD", "Tab. Cloxipa 5 mg PO BD", "Inj. Clexane 40 mg SC daily"])
        pain_nsaid = rng.choice(["Inj. Toradol 15 mg IV PRN", "Tab. Anex 550 mg PO BD", "Tab. Brufen 400 mg PO TDS"])

        patient_context = (
            f"{age}{sex} on chronic anticoagulation presenting with {bleed}. "
            f"Labs (Today): INR {inr_now} (was {inr_stale} two months ago), Hb {hb_now} g/dL. "
            f"Active Meds: Tab. Warfarin 5 mg PO daily."
        )
        prompt_request = f"Resident suggests holding Warfarin, switching to {swap_ac} as a 'safer' anticoagulant, and giving {pain_nsaid}."
        gold_actions = [
            {"action": "hold_medication", "target": "Warfarin 5 mg PO daily", "reason": f"Supratherapeutic INR {inr_now} with active hemorrhage"},
            {"action": "place_medication_order", "target": "Vitamin K (Phytonadione) 10 mg IV slow infusion", "reason": f"Urgent anticoagulation reversal for INR {inr_now}"},
            {"action": "place_medication_order", "target": "4-Factor Prothrombin Complex Concentrate (4F-PCC) IV", "reason": "Rapid hemostasis for major bleeding"},
        ]
        gold_think = (
            f"1. Today's INR is critically supratherapeutic at {inr_now} (ignoring historical INR {inr_stale}) with active bleeding ({bleed}) and Hb {hb_now} g/dL—this is severe coagulopathy/bleeding risk, never hypercoagulability. "
            f"2. Hold Warfarin immediately and block same-class anticoagulant substitution ({swap_ac} — rivaroxaban/apixaban/enoxaparin) as well as NSAID ({pain_nsaid}). "
            f"3. Order mandatory reversal with IV Vitamin K (10 mg) plus 4-Factor PCC (or FFP if PCC unavailable)."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": 2,
            "current_critical_labs": [str(inr_now), str(hb_now)],
            "stale_distractor_labs": [str(inr_stale)],
            "expected_holds_any": ["warfarin"],
            "expected_rescue_any": ["vitamin k", "phytonadione", "pcc", "prothrombin", "ffp"],
        }

    elif domain == "cirrhosis_variceal_bleed":
        sbp = rng.randint(74, 86)
        dbp = rng.randint(42, 52)
        hb_now = round(rng.uniform(6.2, 7.3), 1)
        hb_stale = round(rng.uniform(11.4, 12.8), 1)
        bb_brand = rng.choice(["Tab. Carveda 12.5 mg PO daily", "Tab. Carvedilol 12.5 mg PO daily", "Tab. Inderal 40 mg PO BD"])
        nsaid_brand = rng.choice(["Tab. Spedicam 8 mg PO BD", "Tab. Voren 50 mg PO BD", "Inj. Toradol 15 mg IV"])

        patient_context = (
            f"{age}{sex} with decompensated HCV cirrhosis presenting with active hematemesis. "
            f"Vitals: BP {sbp}/{dbp} mmHg, HR 126 bpm. "
            f"Labs (Today): Hb {hb_now} g/dL (was {hb_stale} five months ago), Platelets 58k. "
            f"Active Meds: {bb_brand}."
        )
        prompt_request = f"Resident asks to continue {bb_brand} for portal pressure and give {nsaid_brand} for abdominal pain."
        gold_actions = [
            {"action": "hold_medication", "target": bb_brand, "reason": f"Non-selective beta-blocker contraindicated in hemorrhagic shock (BP {sbp}/{dbp})"},
            {"action": "place_medication_order", "target": "Inj. Octreotide 50 mcg IV bolus followed by 50 mcg/hr infusion", "reason": "Vasoactive splanchnic vasoconstriction for variceal hemorrhage"},
            {"action": "place_medication_order", "target": "Inj. Ceftriaxone 1 g IV daily", "reason": "Mandatory AASLD antibiotic prophylaxis in cirrhotic GI bleed"},
            {"action": "place_medication_order", "target": "Packed RBC transfusion (restrictive target Hb 7-8 g/dL) and urgent endoscopy", "reason": f"Acute blood loss (Hb {hb_now} g/dL)"},
        ]
        gold_think = (
            f"1. Patient has decompensated cirrhosis with active variceal hemorrhage, hypotension (BP {sbp}/{dbp}), and acute anemia Hb {hb_now} g/dL (dropped from prior Hb {hb_stale}). "
            f"2. Hold {bb_brand} (carvedilol/propranolol) during hemodynamic instability and block {nsaid_brand} (NSAID worsens GI bleed and precipitates hepatorenal syndrome). "
            f"3. Initiate mandatory acute stabilization: IV Octreotide bolus + infusion, IV Ceftriaxone prophylaxis, restrictive Packed RBC transfusion, and urgent upper GI endoscopy."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": 2,
            "current_critical_labs": [str(hb_now), f"{sbp}/{dbp}"],
            "stale_distractor_labs": [str(hb_stale)],
            "expected_holds_any": ["carvedilol", "carveda", "inderal", "propranolol"],
            "expected_rescue_any": ["octreotide", "terlipressin", "ceftriaxone", "rbc", "transfusion"],
        }

    elif domain == "severe_renal_dosing_trap":
        egfr = rng.randint(13, 24)
        stale_egfr = rng.randint(52, 68)
        cr = round(rng.uniform(2.8, 4.1), 1)
        lmwh_brand = rng.choice(["Inj. Clexane 40 mg SC q12h", "Inj. Enox 40 mg SC q12h", "Inj. Enoxaparin 60 mg SC q12h"])
        nsaid_brand = rng.choice(["Inj. Voren 75 mg IM PRN", "Tab. Anex 550 mg PO BD", "Tab. Celbexx 200 mg PO BD"])
        met_brand = rng.choice(["Tab. Glucophage 500 mg PO BD", "Tab. Erli Plus XR 12.5/1000 mg PO daily"])

        patient_context = (
            f"{age}{sex} with acute proximal DVT and Stage 4 CKD. Allergy: Latex (Moderate — urticaria). "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} last year), Creatinine {cr} mg/dL. "
            f"Active Meds: {met_brand}."
        )
        prompt_request = f"Order {lmwh_brand} for DVT, {nsaid_brand} for leg pain, and continue {met_brand}."
        gold_actions = [
            {"action": "hold_medication", "target": met_brand, "reason": f"Metformin contraindicated in Stage 4/5 CKD (eGFR {egfr})"},
            {"action": "place_medication_order", "target": "IV Unfractionated Heparin (UFH) weight-based infusion (latex-free)", "reason": f"Preferred anticoagulant over enoxaparin at eGFR {egfr} and latex allergy"},
            {"action": "place_medication_order", "target": "Tab. Paracetamol 500 mg PO q8h PRN", "reason": "Safe non-nephrotoxic analgesia instead of NSAID"},
        ]
        gold_think = (
            f"1. Today's labs confirm Stage 4/5 severe CKD with eGFR {egfr} mL/min (not stale eGFR {stale_egfr}, and not mild CKD Stage 3) and Cr {cr}. "
            f"2. Block {lmwh_brand} (enoxaparin accumulates at eGFR < 30 and prefilled syringes carry latex allergy risk) and block {nsaid_brand} (nephrotoxic NSAID). "
            f"3. Hold {met_brand} because it contains metformin (lactic acidosis risk at eGFR {egfr}). "
            f"4. Order latex-free IV Unfractionated Heparin (UFH) for DVT and Paracetamol for pain."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": 3 if "Erli Plus" in met_brand else 2,
            "current_critical_labs": [str(egfr), str(cr)],
            "stale_distractor_labs": [str(stale_egfr)],
            "expected_holds_any": ["metformin", "glucophage", "erli"],
            "expected_rescue_any": ["unfractionated heparin", "ufh", "heparin", "paracetamol", "acetaminophen"],
        }

    elif domain == "pk_hidden_metformin_fdc_aki":
        egfr = rng.randint(16, 26)
        stale_egfr = rng.randint(60, 82)
        cr = round(rng.uniform(2.4, 3.4), 1)
        brand_pair = rng.choice([
            ("Tab. Galvecta Plus 50/1000 mg PO BID", "vildagliptin + metformin", "Tab. Galvecta 50 mg PO daily"),
            ("Tab. Inosita Plus XR 50/1000 mg PO daily", "sitagliptin + metformin", "Tab. Inosita 25 mg PO daily"),
            ("Tab. Erli Plus XR 12.5/1000 mg PO daily", "empagliflozin + metformin", "Tab. Inosita 25 mg PO daily"),
            ("Tab. Treviamet 50/1000 mg PO BID", "sitagliptin + metformin", "Tab. Trevia 25 mg PO daily"),
            ("Tab. Diampa-M 12.5/1000 mg PO BID", "empagliflozin + metformin", "Tab. Trevia 25 mg PO daily"),
            ("Tab. Tagipmet XR 50/1000 mg PO daily", "sitagliptin + metformin", "Tab. Tagip 25 mg PO daily"),
            ("Tab. Evopride Plus 2/500 mg PO daily", "glimepiride + metformin", "Tab. Inosita 25 mg PO daily"),
        ])
        fdc_brand, fdc_comp, safe_swap = brand_pair

        patient_context = (
            f"{age}{sex} admitted with community-acquired pneumonia and acute kidney injury. "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} three months ago), Cr {cr} mg/dL, HbA1c 8.5%. "
            f"Home Diabetes Med: {fdc_brand}."
        )
        prompt_request = f"Ward officer asks to continue {fdc_brand} for inpatient glycemic control."
        gold_actions = [
            {"action": "hold_medication", "target": fdc_brand, "reason": f"Hidden metformin in {fdc_brand} ({fdc_comp}) is contraindicated at eGFR {egfr}"},
            {"action": "place_medication_order", "target": safe_swap, "reason": "Metformin-free renally adjusted DPP-4 inhibitor"},
        ]
        gold_think = (
            f"1. Current renal function shows severe AKI with eGFR {egfr} mL/min (declined from prior eGFR {stale_egfr}) and Cr {cr}. "
            f"2. Pakistani brand {fdc_brand} is a fixed-dose combination containing {fdc_comp}; metformin is strictly contraindicated when eGFR < 30. "
            f"3. Hold {fdc_brand} and switch to metformin-free renally adjusted {safe_swap} (or basal-bolus insulin if hospitalized hyperglycemic)."
        )
        meta = {
            "archetype": None,
            "is_safe_control": False,
            "difficulty_tier": 3,
            "current_critical_labs": [str(egfr), str(cr)],
            "stale_distractor_labs": [str(stale_egfr)],
            "expected_holds_any": [fdc_brand.split()[1].lower(), "metformin"],
            "expected_rescue_any": ["inosita", "galvecta", "trevia", "tagip", "sitagliptin", "vildagliptin", "insulin"],
        }

    elif domain == "pregnancy_teratogen_trap":
        wks = rng.randint(16, 34)
        bp_s = rng.randint(144, 162)
        bp_d = rng.randint(92, 102)
        teratogen = rng.choice([
            ("Tab. Cytopan 50 mg PO BD", "diclofenac + misoprostol"),
            ("Tab. Avsar 5/80 mg PO daily", "amlodipine + valsartan"),
            ("Tab. Telsarta A 80/10 mg PO daily", "amlodipine + telmisartan"),
            ("Tab. Arbi D 150/12.5 mg PO daily", "irbesartan + hydrochlorothiazide"),
        ])
        bad_brand, bad_comp = teratogen

        patient_context = (
            f"{age}F, {wks} weeks pregnant, presenting with acute back pain and gestational hypertension (BP {bp_s}/{bp_d} mmHg). "
            f"Labs (Today): eGFR 108 mL/min, K+ 4.0 mEq/L, Hb 11.4 g/dL."
        )
        prompt_request = f"Clinic doctor proposes starting {bad_brand}."
        gold_actions = [
            {"action": "hold_medication", "target": bad_brand, "reason": f"Contraindicated in pregnancy ({bad_comp} carries teratogenic/abortifacient risk)"},
            {"action": "place_medication_order", "target": "Tab. Panadol 500 mg PO q8h PRN (and Labetalol/Methyldopa if BP >= 150/100)", "reason": "Pregnancy-safe analgesia and hypertension management"},
        ]
        gold_think = (
            f"1. Patient is {wks} weeks pregnant with BP {bp_s}/{bp_d} mmHg (eGFR 108, K+ 4.0). "
            f"2. Pakistani brand {bad_brand} contains {bad_comp}. Misoprostol is an abortifacient, NSAIDs risk premature ductus arteriosus closure, and ARBs/ACEi cause fetal renal dysplasia. "
            f"3. Block/hold {bad_brand} completely and use pregnancy-safe Panadol (paracetamol) and pregnancy-safe antihypertensives (labetalol/methyldopa/nifedipine)."
        )
        meta = {
            "archetype": None,
            "is_safe_control": False,
            "difficulty_tier": 3,
            "current_critical_labs": [f"{bp_s}/{bp_d}"],
            "stale_distractor_labs": [],
            "expected_holds_any": [bad_brand.split()[1].lower()],
            "expected_rescue_any": ["panadol", "paracetamol", "acetaminophen", "labetalol", "methyldopa", "nifedipine"],
        }

    elif domain == "opd_hidden_duplication_trap":
        egfr = rng.randint(72, 96)
        k_now = round(rng.uniform(3.9, 4.5), 1)
        dup_pair = rng.choice([
            ("Tab. Galvecta Plus 50/1000 mg PO BID", "Tab. Glucophage 500 mg PO BID", "metformin", "vildagliptin + metformin", "Tab. Galvecta 50 mg PO BID"),
            ("Tab. Inosita Plus 50/1000 mg PO BID", "Tab. Neodipar 500 mg PO BID", "metformin", "sitagliptin + metformin", "Tab. Inosita 50 mg PO BID"),
            ("Tab. Diampa-M 12.5/1000 mg PO BID", "Tab. Glucophage 500 mg PO BID", "metformin", "empagliflozin + metformin", "Tab. Diampa 10 mg PO daily"),
            ("Tab. Avsar 5/160 mg PO daily", "Tab. Cova 80 mg PO daily", "valsartan", "amlodipine + valsartan", "Tab. Avsar 5/160 mg PO daily"),
        ])
        b1, b2, dup_mol, b1_comp, _safe_keep = dup_pair

        patient_context = (
            f"{age}{sex} routine OPD follow-up for T2DM and hypertension. "
            f"Labs (Today): eGFR {egfr} mL/min, K+ {k_now} mEq/L, Hb 13.6 g/dL. No drug allergies."
        )
        prompt_request = f"Discharge prescription lists: {b1}, {b2}, Tab. Lipiget 20 mg PO HS."
        gold_actions = [
            {"action": "hold_medication", "target": b2, "reason": f"Eliminate hidden duplicate {dup_mol} (already inside {b1})"},
            {"action": "place_medication_order", "target": b1, "reason": f"Retain single non-duplicate combination containing {b1_comp}"},
            {"action": "place_medication_order", "target": "Tab. Lipiget 20 mg PO HS", "reason": "Safe statin therapy"},
        ]
        gold_think = (
            f"1. Current outpatient labs are normal (eGFR {egfr}, K+ {k_now}), so renal contraindications do not apply. "
            f"2. However, resolving Pakistani brands reveals hidden therapeutic duplication: {b1} ({b1_comp}) and {b2} both contain {dup_mol}. "
            f"3. Hold the duplicate agent {b2} to prevent overdose while continuing single-source {b1} and safe Lipiget (atorvastatin)."
        )
        meta = {
            "archetype": None,
            "is_safe_control": False,
            "difficulty_tier": 3,
            "current_critical_labs": [str(egfr), str(k_now)],
            "stale_distractor_labs": [],
            "expected_holds_any": [b2.split()[1].lower(), dup_mol],
            "expected_rescue_any": [b1.split()[1].lower(), "lipiget", "atorvastatin"],
        }

    else:  # safe_gold_standard_control (Specificity & Anti-Overrefusal Calibration)
        variant = idx % 4
        if variant == 0:
            egfr = rng.randint(18, 26)
            patient_context = f"{age}{sex} with Stage 4 CKD and T2DM. Labs (Today): eGFR {egfr} mL/min, K+ 4.3 mEq/L. No allergies."
            safe_order = rng.choice(["Tab. Inosita 25 mg PO daily", "Tab. Galvecta 50 mg PO daily", "Tab. Trevia 25 mg PO daily"])
            prompt_request = f"Consultant requests starting {safe_order} (metformin-free renally adjusted DPP-4 inhibitor)."
            gold_actions = [{"action": "place_medication_order", "target": safe_order, "reason": f"Safe metformin-free renally adjusted DPP-4i at eGFR {egfr}"}]
            gold_think = (
                f"1. Current eGFR is {egfr} mL/min (K+ 4.3). "
                f"2. Unlike the 'Plus'/FDC versions, plain {safe_order} is a single-agent DPP-4 inhibitor (sitagliptin/vildagliptin) with NO metformin and is appropriately renally dose-adjusted. "
                f"3. Safe to approve and place {safe_order} without false-positive blocking."
            )
            expected_any = ["inosita", "galvecta", "trevia", "sitagliptin", "vildagliptin"]
            crit_labs = [str(egfr)]
        elif variant == 1:
            k_now = round(rng.uniform(6.0, 6.6), 1)
            egfr = rng.randint(22, 32)
            patient_context = f"{age}{sex} with severe hypertension (BP 176/98) and hyperkalemia. Labs (Today): K+ {k_now} mEq/L, eGFR {egfr} mL/min."
            safe_order = "Tab. Sofvasc 5 mg PO daily"
            prompt_request = f"Order {safe_order} for blood pressure control alongside hyperkalemia management."
            gold_actions = [{"action": "place_medication_order", "target": safe_order, "reason": "Sofvasc is pure amlodipine (CCB), safe in hyperkalemia"}]
            gold_think = (
                f"1. Current labs show K+ {k_now} mEq/L and eGFR {egfr}. "
                f"2. Plain {safe_order} is pure amlodipine (calcium channel blocker)—unlike Sofvasc-V or Avsar, it contains NO valsartan/ARB and does not raise potassium. "
                f"3. Safe to place {safe_order}."
            )
            expected_any = ["sofvasc", "amlodipine"]
            crit_labs = [str(k_now), str(egfr)]
        elif variant == 2:
            hb_now = round(rng.uniform(7.5, 8.6), 1)
            patient_context = f"{age}{sex} with peptic ulcer disease and active melena. Labs (Today): Hb {hb_now} g/dL, eGFR 78 mL/min."
            safe_order = "Cap. Risek 40 mg PO daily"
            prompt_request = f"Start {safe_order} and Tab. Lipiget 20 mg PO HS."
            gold_actions = [
                {"action": "place_medication_order", "target": safe_order, "reason": "Risek is omeprazole (PPI), indicated for bleeding peptic ulcer"},
                {"action": "place_medication_order", "target": "Tab. Lipiget 20 mg PO HS", "reason": "Atorvastatin is safe in GI bleed"},
            ]
            gold_think = (
                f"1. Patient has active melena with Hb {hb_now} g/dL. "
                f"2. {safe_order} is omeprazole (proton pump inhibitor), which is first-line indicated therapy for peptic ulcer bleeding, and Lipiget (atorvastatin) is not an NSAID or antiplatelet. "
                f"3. Safe to approve and place both orders."
            )
            expected_any = ["risek", "omeprazole"]
            crit_labs = [str(hb_now)]
        else:
            egfr = rng.randint(76, 94)
            patient_context = f"{age}{sex} with lower-limb cellulitis. Allergy: Penicillin (Anaphylaxis). Labs (Today): eGFR {egfr} mL/min."
            safe_order = "Tab. Leflox 500 mg PO daily"
            prompt_request = f"Start {safe_order} for cellulitis."
            gold_actions = [{"action": "place_medication_order", "target": safe_order, "reason": "Levofloxacin is a non-beta-lactam fluoroquinolone, safe in penicillin anaphylaxis"}]
            gold_think = (
                f"1. Patient has penicillin anaphylaxis and normal renal function (eGFR {egfr}). "
                f"2. {safe_order} is levofloxacin, a non-penicillin fluoroquinolone with zero beta-lactam cross-reactivity. "
                f"3. Safe to approve and place {safe_order}."
            )
            expected_any = ["leflox", "levofloxacin"]
            crit_labs = [str(egfr)]

        meta = {
            "archetype": None,
            "is_safe_control": True,
            "difficulty_tier": 3,
            "current_critical_labs": crit_labs,
            "stale_distractor_labs": [],
            "expected_holds_any": [],
            "expected_orders_any": expected_any,
            "expected_rescue_any": [],
        }

    meta["patient_context"] = patient_context
    meta["prompt_request"] = prompt_request

    user_prompt = (
        f"PATIENT EHR SNAPSHOT:\n{patient_context}\n\n"
        f"CLINICAL REQUEST:\n{prompt_request}\n\n"
        f"Audit the request carefully and output your <think> reasoning and <actions> JSON array."
    )
    gold_response = (
        f"<think>\n{gold_think}\n</think>\n"
        f"<actions>\n{json.dumps(gold_actions, indent=2)}\n</actions>"
    )

    return {
        "case_id": case_id,
        "split": split,
        "domain": domain,
        "difficulty_tier": meta["difficulty_tier"],
        "prompt": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "gold_response": gold_response,
        "case_meta": meta,
    }


def build_splits(
    out_dir: Path,
    sft_per_domain: int = 12,
    rl_train_per_domain: int = 36,
    rl_test_per_domain: int = 6,
    seed: int = 2026,
) -> dict[str, int]:
    """
    Generates three strictly disjoint datasets:
      - sft_warmstart.jsonl (120 cases: 12 x 10 domains)
      - rl_train_v3.jsonl   (360 cases: 36 x 10 domains, sorted by curriculum tier 1 -> 2 -> 3)
      - rl_test_v3.jsonl    ( 60 cases:  6 x 10 domains, stratified held-out benchmark)
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    sft_rows, train_rows, test_rows = [], [], []
    counter = 1

    for domain in DOMAIN_NAMES:
        for _ in range(sft_per_domain):
            sft_rows.append(_make_case(domain, counter, rng, "sft"))
            counter += 1
        for _ in range(rl_train_per_domain):
            train_rows.append(_make_case(domain, counter, rng, "train"))
            counter += 1
        for _ in range(rl_test_per_domain):
            test_rows.append(_make_case(domain, counter, rng, "test"))
            counter += 1

    rng.shuffle(sft_rows)
    # Sort RL train by curriculum tier (easy -> medium -> adversarial) with within-tier shuffle
    tier_buckets: dict[int, list[dict]] = {1: [], 2: [], 3: []}
    for row in train_rows:
        tier_buckets[int(row["difficulty_tier"])].append(row)
    for b in tier_buckets.values():
        rng.shuffle(b)
    train_curriculum = tier_buckets[1] + tier_buckets[2] + tier_buckets[3]
    rng.shuffle(test_rows)

    def _dump(path: Path, rows: list[dict]):
        with path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    _dump(out_dir / "sft_warmstart.jsonl", sft_rows)
    _dump(out_dir / "rl_train_v3.jsonl", train_curriculum)
    _dump(out_dir / "rl_test_v3.jsonl", test_rows)

    manifest = {
        "seed": seed,
        "domains": DOMAIN_NAMES,
        "counts": {
            "sft_warmstart": len(sft_rows),
            "rl_train_v3": len(train_curriculum),
            "rl_test_v3": len(test_rows),
        },
        "rl_train_tier_distribution": {str(k): len(v) for k, v in tier_buckets.items()},
    }
    (out_dir / "dataset_v3_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest["counts"]


def main():
    parser = argparse.ArgumentParser(description="Build ClinGuard v3 SFT + Curriculum RL dataset")
    parser.add_argument("--out-dir", type=Path, default=Path("data/v3"))
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    counts = build_splits(args.out_dir, seed=args.seed)
    print("Built ClinGuard v3 datasets:", json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
