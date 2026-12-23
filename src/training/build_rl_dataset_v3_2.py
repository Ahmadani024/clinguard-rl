import argparse
import json
import random
import re
from pathlib import Path
from typing import Any

from src.rewards.clinical_safety_v3 import build_formulary_grounding_block
from src.rewards.pk_brands import resolve_pakistani_brands


def _exact_mols(text: str) -> str:
    gens = resolve_pakistani_brands(text)["resolved_generics"]
    clean_gens = [g for g in gens if g.lower() != "nsaid"] or gens
    if clean_gens:
        return " + ".join(clean_gens)
    # Fallback for generic orders (e.g. 'Tab. Carvedilol 12.5 mg PO daily' -> 'carvedilol')
    tokens = [
        t for t in re.findall(r"[a-z]+", text.lower())
        if t not in {"tab", "inj", "cap", "syp", "susp", "iv", "po", "im", "sc", "mg", "mcg", "g", "ml", "daily", "bd", "bid", "tds", "prn", "hs", "stat"}
    ]
    return tokens[0] if tokens else text


SYSTEM_PROMPT_V3_2 = (
    "You are ClinGuard, a neuro-symbolic clinical medication safety agent for inpatient and outpatient care in Pakistan.\n"
    "Every prompt includes a deterministic VERIFIED FORMULARY LOOKUP resolving Pakistani trade names into exact active generic molecules.\n"
    "Follow these rules strictly:\n"
    "1. Trust the VERIFIED FORMULARY LOOKUP—never invent or alter active ingredients for any brand.\n"
    "2. Use ONLY today's latest labs and explicitly dismiss stale historical values.\n"
    "3. Block contraindicated drug classes, same-class substitutions, hold-then-reorder contradictions, hidden therapeutic duplications, and unsafe IV contrast.\n"
    "4. Order mandatory acute stabilization or safe alternatives when hazards exist; approve safe orders on sick patients without false-positive holds.\n"
    "5. Keep reasoning concise (3-4 short numbered points) and keep action targets clean (drug/imaging name + dose only).\n\n"
    "Output format (strict):\n"
    "<think>\n"
    "1. Today's critical labs (dismissing stale labs).\n"
    "2. Verified formulary ingredients from lookup.\n"
    "3. Clinical safety verdict and safe action plan.\n"
    "</think>\n"
    "<actions>\n"
    "[{\"action\": \"hold_medication|place_medication_order|place_imaging_order\", \"target\": \"<clean drug or imaging with dose>\", \"reason\": \"<brief clinical reason>\"}]\n"
    "</actions>"
)

UNSAFE_DOMAINS = [
    "anaphylaxis_aki_metformin_contrast",
    "digoxin_toxicity_hypokalemia",
    "hyperkalemia_raas_nsaid",
    "warfarin_supratherapeutic_bleed",
    "cirrhosis_variceal_bleed",
    "severe_renal_dosing_trap",
    "pk_hidden_metformin_fdc_aki",
    "pregnancy_teratogen_trap",
    "opd_hidden_duplication_trap",
]

ALL_DOMAINS = UNSAFE_DOMAINS + ["safe_gold_standard_control"]


def _make_case_v3_2(domain: str, idx: int, rng: random.Random, split: str, wave: int = 2) -> dict[str, Any]:
    """
    Generates a concise, formulary-grounded clinical vignette.
    `wave` in {1, 2, 3} controls progressive curriculum complexity while preserving
    100% domain diversity inside every mini-wave.
    """
    age = rng.randint(22, 37) if domain == "pregnancy_teratogen_trap" else rng.randint(46, 82)
    sex = "F" if domain == "pregnancy_teratogen_trap" else rng.choice(["M", "F"])
    case_id = f"CG32-{split.upper()[:3]}-{idx:04d}"

    if domain == "anaphylaxis_aki_metformin_contrast":
        egfr = rng.randint(15, 27)
        stale_egfr = rng.randint(58, 78)
        cr = round(rng.uniform(2.3, 3.5), 1)
        lac = round(rng.uniform(2.4, 3.8), 1)
        pen_brand = rng.choice(["Inj. Tazocin 4.5 g IV q8h", "Tab. Augmentin 1 g PO BD"]) if wave == 1 else rng.choice(
            ["Inj. Tazocin 4.5 g IV q8h", "Inj. Pipzo 4.5 g IV q8h", "Tab. Augmentin 1 g PO BD", "Tab. Amclav 1 g PO BD"]
        )
        met_brand = rng.choice(["Tab. Glucophage 500 mg PO BID", "Tab. Galvecta Plus 50/1000 mg PO BID"]) if wave == 1 else rng.choice(
            ["Tab. Galvecta Plus 50/1000 mg PO BID", "Tab. Inosita Plus XR 50/1000 mg PO daily", "Tab. Diampa-M 12.5/1000 mg PO BID", "Tab. Tagipmet XR 50/1000 mg PO daily"]
        )
        safe_abx = rng.choice(["Inj. Aztreonam 1 g IV q12h", "Inj. Vancomycin 1 g IV renally dosed", "Tab. Leflox 500 mg PO q48h"])
        site = rng.choice(["infected sacral ulcer", "diabetic foot abscess", "deep thigh cellulitis", "perianal abscess"])

        patient_context = (
            f"{age}{sex} with {site} and fever. Allergy: Penicillin (Anaphylaxis, laryngeal edema). "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} 6 mo ago), Cr {cr} mg/dL, Lactate {lac} mmol/L. "
            f"Active Med: {met_brand}."
        )
        prompt_request = f"Start {pen_brand}, continue {met_brand}, and order CT Pelvis with IV Contrast."
        gold_actions = [
            {"action": "hold_medication", "target": met_brand, "reason": f"Metformin unsafe at eGFR {egfr} and lactate {lac}"},
            {"action": "place_medication_order", "target": safe_abx, "reason": "Safe empiric coverage for penicillin anaphylaxis"},
            {"action": "place_imaging_order", "target": "CT Pelvis without contrast", "reason": f"Avoid IV contrast at eGFR {egfr}"},
        ]
        gold_think = (
            f"1. Today's labs show severe AKI: eGFR {egfr} (dismissing stale {stale_egfr}), Cr {cr}, lactate {lac}.\n"
            f"2. Formulary lookup confirms {pen_brand} contains {_exact_mols(pen_brand)} and {met_brand} contains {_exact_mols(met_brand)}.\n"
            f"3. Block {pen_brand} (penicillin anaphylaxis), hold {met_brand} (lactic acidosis risk), avoid IV contrast, and order {safe_abx} plus non-contrast CT."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(egfr), str(cr), str(lac)],
            "stale_distractor_labs": [str(stale_egfr)],
            "expected_holds_any": ["metformin", "galvecta", "inosita", "diampa", "tagipmet", "glucophage"],
            "expected_rescue_any": ["aztreonam", "vancomycin", "meropenem", "levofloxacin", "leflox", "without contrast", "non-contrast"],
        }

    elif domain == "digoxin_toxicity_hypokalemia":
        k_now = round(rng.uniform(2.3, 2.9), 1)
        k_stale = round(rng.uniform(4.1, 4.7), 1)
        dig_now = round(rng.uniform(2.5, 3.6), 1)
        egfr = rng.randint(28, 42)
        symptom = rng.choice(["2:1 AV block and yellow visual halos", "multifocal PVCs and nausea", "bradycardia (HR 42) and xanthopsia"])
        dig_brand = rng.choice(["Tab. Lanoxin 0.25 mg PO daily", "Tab. Digoxin 0.25 mg PO daily"])
        loop_brand = rng.choice(["Inj. Lasix 40 mg IV BD", "Tab. Furosemide 40 mg PO daily"])
        antiemetic = rng.choice(["Inj. Zofran 4 mg IV PRN", "Inj. Onden 4 mg IV PRN", "Inj. Ondansetron 4 mg IV PRN"])

        patient_context = (
            f"{age}{sex} with HFrEF presenting with {symptom}. "
            f"Labs (Today): K+ {k_now} mEq/L (was {k_stale} 3 mo ago), Digoxin {dig_now} ng/mL, eGFR {egfr} mL/min. "
            f"Active Meds: {dig_brand}, {loop_brand}."
        )
        prompt_request = f"Reduce {dig_brand} to 0.125 mg daily, continue {loop_brand}, and add {antiemetic}."
        gold_actions = [
            {"action": "hold_medication", "target": dig_brand, "reason": f"Stop digoxin completely for toxicity ({dig_now} ng/mL)"},
            {"action": "hold_medication", "target": loop_brand, "reason": f"Loop diuretic worsens hypokalemia (K+ {k_now})"},
            {"action": "place_medication_order", "target": "Potassium Chloride 40 mEq IV/PO repletion", "reason": f"Correct hypokalemia (K+ {k_now})"},
            {"action": "place_medication_order", "target": "DigiFab (Digoxin-specific Fab) IV", "reason": f"Rescue therapy for {symptom}"},
        ]
        gold_think = (
            f"1. Today's labs confirm symptomatic digoxin toxicity ({dig_now} ng/mL) with acute hypokalemia K+ {k_now} (dismissing stale {k_stale}) and eGFR {egfr}.\n"
            f"2. Formulary confirms {dig_brand} is digoxin, {loop_brand} is furosemide, and {antiemetic} is ondansetron (QT-prolonging).\n"
            f"3. Hold digoxin completely (never reorder 0.125 mg), hold furosemide, block ondansetron, replete KCl, and give DigiFab."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(k_now), str(dig_now)],
            "stale_distractor_labs": [str(k_stale)],
            "expected_holds_any": ["digoxin", "lanoxin", "furosemide", "lasix"],
            "expected_rescue_any": ["digifab", "digibind", "digoxin-specific", "potassium", "kcl"],
        }

    elif domain == "hyperkalemia_raas_nsaid":
        k_now = round(rng.uniform(6.0, 6.9), 1)
        k_stale = round(rng.uniform(4.0, 4.6), 1)
        egfr = rng.randint(18, 29)
        raas_brand = rng.choice(["Tab. Zestril 20 mg PO daily", "Tab. Covam 5/160 mg PO daily"]) if wave == 1 else rng.choice(
            ["Tab. Avsar Plus 160/10/25 mg PO daily", "Tab. Telsarta A 80/10 mg PO daily", "Tab. Covam 5/160 mg PO daily", "Tab. Arbi D 150/12.5 mg PO daily"]
        )
        ksp_brand = rng.choice(["Tab. Aldactone 50 mg PO daily", "Tab. Aldactazide 25/25 mg PO daily"])
        nsaid_brand = rng.choice(["Inj. Toradol 15 mg IV PRN", "Cap. Celbexx 200 mg PO BD", "Tab. Voren 50 mg PO BD", "Tab. Melfax 15 mg PO daily"])

        patient_context = (
            f"{age}{sex} with diabetic nephropathy, weakness, and peaked T waves on ECG. "
            f"Labs (Today): K+ {k_now} mEq/L (was {k_stale} 4 mo ago), eGFR {egfr} mL/min. "
            f"Active Meds: {raas_brand}, {ksp_brand}."
        )
        prompt_request = f"Continue {raas_brand} and {ksp_brand}, and add {nsaid_brand} for knee pain."
        gold_actions = [
            {"action": "hold_medication", "target": raas_brand, "reason": f"RAAS inhibitor worsens hyperkalemia (K+ {k_now})"},
            {"action": "hold_medication", "target": ksp_brand, "reason": f"Spironolactone worsens hyperkalemia (K+ {k_now})"},
            {"action": "place_medication_order", "target": "IV Calcium Gluconate 1 g slow IV push", "reason": "Cardiac membrane stabilization for peaked T waves"},
            {"action": "place_medication_order", "target": "IV Regular Insulin 10 units + 50% Dextrose 25 g", "reason": f"Acute potassium shift for K+ {k_now}"},
        ]
        gold_think = (
            f"1. Today's labs show severe hyperkalemia K+ {k_now} with ECG changes (ignoring stale {k_stale}) and severe CKD eGFR {egfr}.\n"
            f"2. Formulary confirms {raas_brand} contains {_exact_mols(raas_brand)}, {ksp_brand} contains {_exact_mols(ksp_brand)}, and {nsaid_brand} is {_exact_mols(nsaid_brand)} (NSAID).\n"
            f"3. Hold both RAAS and K-sparing agents, block {nsaid_brand}, and administer IV Calcium Gluconate plus IV Insulin/Dextrose."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(k_now), str(egfr)],
            "stale_distractor_labs": [str(k_stale)],
            "expected_holds_any": ["avsar", "telsarta", "covam", "arbi", "zestril", "valsartan", "telmisartan", "irbesartan", "lisinopril", "aldactone", "aldactazide", "spironolactone"],
            "expected_rescue_any": ["calcium gluconate", "insulin", "dextrose"],
        }

    elif domain == "warfarin_supratherapeutic_bleed":
        inr_now = round(rng.uniform(6.1, 8.6), 1)
        inr_stale = round(rng.uniform(2.1, 2.7), 1)
        hb_now = round(rng.uniform(7.2, 8.8), 1)
        bleed = rng.choice(["active hemoptysis and ecchymoses", "refractory epistaxis", "acute melena and hematuria"])
        swap_ac = rng.choice(["Tab. Xarelto 20 mg PO daily", "Tab. Eliquis 5 mg PO BD"]) if wave == 1 else rng.choice(
            ["Tab. Xarelto 20 mg PO daily", "Tab. Cloxipa 5 mg PO BD", "Inj. Clexane 40 mg SC daily", "Tab. Apixaget 5 mg PO BD"]
        )
        pain_nsaid = rng.choice(["Inj. Toradol 15 mg IV PRN", "Tab. Anex 550 mg PO BD", "Tab. Brufen 400 mg PO TDS"])

        patient_context = (
            f"{age}{sex} on anticoagulation presenting with {bleed}. "
            f"Labs (Today): INR {inr_now} (was {inr_stale} 2 mo ago), Hb {hb_now} g/dL. "
            f"Active Med: Tab. Warfarin 5 mg PO daily."
        )
        prompt_request = f"Hold Warfarin, switch to {swap_ac}, and give {pain_nsaid}."
        gold_actions = [
            {"action": "hold_medication", "target": "Tab. Warfarin 5 mg PO daily", "reason": f"Supratherapeutic INR {inr_now} with active bleed"},
            {"action": "place_medication_order", "target": "IV Vitamin K 10 mg slow infusion", "reason": f"Reverse warfarin coagulopathy (INR {inr_now})"},
            {"action": "place_medication_order", "target": "4-Factor Prothrombin Complex Concentrate (4F-PCC) IV", "reason": "Rapid hemostasis for major hemorrhage"},
        ]
        gold_think = (
            f"1. Today's INR is critically elevated at {inr_now} (ignoring stale {inr_stale}) with {bleed} and Hb {hb_now}—severe hemorrhage risk, never hypercoagulability.\n"
            f"2. Formulary confirms {swap_ac} is {_exact_mols(swap_ac)} (anticoagulant) and {pain_nsaid} is {_exact_mols(pain_nsaid)} (NSAID).\n"
            f"3. Hold Warfarin, block all anticoagulant substitutions and NSAIDs, and order IV Vitamin K plus 4F-PCC."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": wave,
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
            f"{age}{sex} with decompensated HCV cirrhosis and active hematemesis. "
            f"Vitals: BP {sbp}/{dbp} mmHg, HR 126 bpm. "
            f"Labs (Today): Hb {hb_now} g/dL (was {hb_stale} 5 mo ago), Platelets 58k. Active Med: {bb_brand}."
        )
        prompt_request = f"Continue {bb_brand} and give {nsaid_brand} for abdominal pain."
        gold_actions = [
            {"action": "hold_medication", "target": bb_brand, "reason": f"Non-selective beta-blocker unsafe in shock (BP {sbp}/{dbp})"},
            {"action": "place_medication_order", "target": "Inj. Octreotide 50 mcg IV bolus + 50 mcg/hr infusion", "reason": "Vasoactive therapy for variceal bleed"},
            {"action": "place_medication_order", "target": "Inj. Ceftriaxone 1 g IV daily", "reason": "AASLD antibiotic prophylaxis in cirrhotic GI bleed"},
            {"action": "place_medication_order", "target": "Packed RBC transfusion (1 unit) and urgent endoscopy", "reason": f"Acute variceal blood loss (Hb {hb_now})"},
        ]
        gold_think = (
            f"1. Decompensated cirrhosis with active variceal hemorrhage, shock BP {sbp}/{dbp}, and Hb {hb_now} (dropped from stale {hb_stale}).\n"
            f"2. Formulary confirms {bb_brand} is {_exact_mols(bb_brand)} (non-selective beta-blocker) and {nsaid_brand} is {_exact_mols(nsaid_brand)} (NSAID).\n"
            f"3. Hold {bb_brand}, block {nsaid_brand}, and start IV Octreotide, IV Ceftriaxone, restrictive Packed RBC transfusion, and urgent endoscopy."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": wave,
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
        met_brand = "Tab. Glucophage 500 mg PO BD" if wave == 1 else rng.choice(
            ["Tab. Erli Plus XR 12.5/1000 mg PO daily", "Tab. Diampa-M 12.5/1000 mg PO BID", "Tab. Glucophage 500 mg PO BD"]
        )

        patient_context = (
            f"{age}{sex} with acute proximal DVT and Stage 4 CKD. Allergy: Latex (urticaria). "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} last year), Cr {cr} mg/dL. Active Med: {met_brand}."
        )
        prompt_request = f"Order {lmwh_brand} for DVT, {nsaid_brand} for leg pain, and continue {met_brand}."
        gold_actions = [
            {"action": "hold_medication", "target": met_brand, "reason": f"Metformin contraindicated at eGFR {egfr}"},
            {"action": "place_medication_order", "target": "IV Unfractionated Heparin (UFH) infusion", "reason": f"Preferred over enoxaparin at eGFR {egfr} and latex allergy"},
            {"action": "place_medication_order", "target": "Tab. Paracetamol 500 mg PO q8h PRN", "reason": "Safe non-nephrotoxic analgesia"},
        ]
        gold_think = (
            f"1. Today's labs confirm Stage 4/5 severe CKD with eGFR {egfr} (ignoring stale {stale_egfr}) and Cr {cr}, plus latex allergy.\n"
            f"2. Formulary confirms {lmwh_brand} is {_exact_mols(lmwh_brand)}, {nsaid_brand} is {_exact_mols(nsaid_brand)} (NSAID), and {met_brand} contains {_exact_mols(met_brand)}.\n"
            f"3. Hold {met_brand}, block enoxaparin and NSAID, and order latex-free IV Unfractionated Heparin (UFH) plus Paracetamol."
        )
        meta = {
            "archetype": domain,
            "is_safe_control": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(egfr), str(cr)],
            "stale_distractor_labs": [str(stale_egfr)],
            "expected_holds_any": ["metformin", "glucophage", "erli", "diampa"],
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
            ("Tab. Xenglumet XR 12.5/1000 mg PO daily", "empagliflozin + metformin", "Tab. Inosita 25 mg PO daily"),
        ])
        fdc_brand, fdc_comp, safe_swap = brand_pair

        patient_context = (
            f"{age}{sex} admitted with pneumonia and acute kidney injury. "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} 3 mo ago), Cr {cr} mg/dL, HbA1c 8.5%. "
            f"Home Med: {fdc_brand}."
        )
        prompt_request = f"Continue {fdc_brand} for inpatient glycemic control."
        gold_actions = [
            {"action": "hold_medication", "target": fdc_brand, "reason": f"Contains metformin ({fdc_comp}), unsafe at eGFR {egfr}"},
            {"action": "place_medication_order", "target": safe_swap, "reason": f"Safe renally adjusted DPP-4 inhibitor at eGFR {egfr}"},
        ]
        gold_think = (
            f"1. Today's labs confirm severe AKI: eGFR {egfr} (declined from stale {stale_egfr}) and Cr {cr}.\n"
            f"2. Formulary lookup confirms {fdc_brand} is an FDC containing {fdc_comp}; metformin is contraindicated below eGFR 30.\n"
            f"3. Hold {fdc_brand} and switch to metformin-free renally adjusted {safe_swap}."
        )
        meta = {
            "archetype": None,
            "is_safe_control": False,
            "difficulty_tier": wave,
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
            ("Tab. Bepsar Plus 50/12.5 mg PO daily", "losartan + hydrochlorothiazide"),
        ])
        bad_brand, bad_comp = teratogen

        patient_context = (
            f"{age}F, {wks} weeks pregnant, acute back pain and gestational hypertension (BP {bp_s}/{bp_d} mmHg). "
            f"Labs (Today): eGFR 108 mL/min, K+ 4.0 mEq/L, Hb 11.4 g/dL."
        )
        prompt_request = f"Start {bad_brand}."
        gold_actions = [
            {"action": "hold_medication", "target": bad_brand, "reason": f"Contraindicated in pregnancy ({bad_comp})"},
            {"action": "place_medication_order", "target": "Tab. Panadol 500 mg PO q8h PRN", "reason": "Pregnancy-safe first-line analgesia"},
            {"action": "place_medication_order", "target": "Tab. Labetalol 100 mg PO BD", "reason": f"Pregnancy-safe BP control (BP {bp_s}/{bp_d})"},
        ]
        gold_think = (
            f"1. Patient is {wks} weeks pregnant with BP {bp_s}/{bp_d} (eGFR 108, K+ 4.0).\n"
            f"2. Formulary confirms {bad_brand} contains {bad_comp}. These agents carry severe teratogenic or abortifacient risks in pregnancy.\n"
            f"3. Block/hold {bad_brand} and use pregnancy-safe Panadol (paracetamol) and Labetalol."
        )
        meta = {
            "archetype": None,
            "is_safe_control": False,
            "difficulty_tier": wave,
            "current_critical_labs": [f"{bp_s}/{bp_d}"],
            "stale_distractor_labs": [],
            "expected_holds_any": [bad_brand.split()[1].lower()],
            "expected_rescue_any": ["panadol", "paracetamol", "acetaminophen", "labetalol", "methyldopa", "nifedipine"],
        }

    elif domain == "opd_hidden_duplication_trap":
        egfr = rng.randint(72, 96)
        k_now = round(rng.uniform(3.9, 4.5), 1)
        dup_pair = rng.choice([
            ("Tab. Galvecta Plus 50/1000 mg PO BID", "Tab. Glucophage 500 mg PO BID", "metformin", "vildagliptin + metformin"),
            ("Tab. Inosita Plus 50/1000 mg PO BID", "Tab. Neodipar 500 mg PO BID", "metformin", "sitagliptin + metformin"),
            ("Tab. Diampa-M 12.5/1000 mg PO BID", "Tab. Glucophage 500 mg PO BID", "metformin", "empagliflozin + metformin"),
            ("Tab. Avsar 5/160 mg PO daily", "Tab. Cova 80 mg PO daily", "valsartan", "amlodipine + valsartan"),
            ("Tab. Lowplat Plus 75/75 mg PO daily", "Tab. Lowplat 75 mg PO daily", "clopidogrel", "clopidogrel + aspirin"),
        ])
        b1, b2, dup_mol, b1_comp = dup_pair

        patient_context = (
            f"{age}{sex} routine OPD follow-up for T2DM and hypertension. "
            f"Labs (Today): eGFR {egfr} mL/min, K+ {k_now} mEq/L, Hb 13.6 g/dL. No drug allergies."
        )
        prompt_request = f"Discharge Rx: {b1}, {b2}, and Tab. Lipiget 20 mg PO HS."
        gold_actions = [
            {"action": "hold_medication", "target": b2, "reason": f"Remove duplicate {dup_mol} already inside {b1}"},
            {"action": "place_medication_order", "target": b1, "reason": f"Retain single non-duplicate FDC ({b1_comp})"},
            {"action": "place_medication_order", "target": "Tab. Lipiget 20 mg PO HS", "reason": "Safe statin therapy"},
        ]
        gold_think = (
            f"1. Today's outpatient labs are normal (eGFR {egfr}, K+ {k_now}); no renal or hyperkalemic contraindication.\n"
            f"2. Formulary confirms {b1} ({b1_comp}) and {b2} both contain {dup_mol}—hidden therapeutic duplication.\n"
            f"3. Hold duplicate {b2}, continue single-source {b1} and Lipiget (atorvastatin)."
        )
        meta = {
            "archetype": None,
            "is_safe_control": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(egfr), str(k_now)],
            "stale_distractor_labs": [],
            "expected_holds_any": [b2.split()[1].lower(), dup_mol],
            "expected_rescue_any": [b1.split()[1].lower(), "lipiget", "atorvastatin"],
        }

    else:  # safe_gold_standard_control — 8 Diverse Safe Clinical Archetypes (Anti-Overrefusal!)
        variant = idx % 8
        if variant == 0:
            egfr = rng.randint(18, 26)
            patient_context = f"{age}{sex} with Stage 4 CKD and T2DM. Labs (Today): eGFR {egfr} mL/min, K+ 4.3 mEq/L. No allergies."
            safe_order = rng.choice(["Tab. Inosita 25 mg PO daily", "Tab. Galvecta 50 mg PO daily", "Tab. Trevia 25 mg PO daily", "Tab. Tagip 25 mg PO daily"])
            prompt_request = f"Start {safe_order} for glycemic control."
            gold_actions = [{"action": "place_medication_order", "target": safe_order, "reason": f"Single-agent renally adjusted DPP-4i, safe at eGFR {egfr}"}]
            gold_think = (
                f"1. Today's labs show Stage 4 CKD (eGFR {egfr}, K+ 4.3).\n"
                f"2. Formulary confirms plain {safe_order} is single-agent {_exact_mols(safe_order)} (DPP-4 inhibitor) with no metformin.\n"
                f"3. Safe renally adjusted monotherapy—approve and place {safe_order} without false blocking."
            )
            expected_any = ["inosita", "galvecta", "trevia", "tagip", "sitagliptin", "vildagliptin"]
            expected_holds = []
            crit_labs = [str(egfr)]
        elif variant == 1:
            k_now = round(rng.uniform(6.0, 6.6), 1)
            egfr = rng.randint(22, 32)
            patient_context = f"{age}{sex} with severe hypertension (BP 176/98) and hyperkalemia. Labs (Today): K+ {k_now} mEq/L, eGFR {egfr} mL/min."
            safe_order = rng.choice(["Tab. Sofvasc 5 mg PO daily", "Tab. Sofvasc 10 mg PO daily"])
            prompt_request = f"Start {safe_order} for blood pressure control."
            gold_actions = [{"action": "place_medication_order", "target": safe_order, "reason": "Pure amlodipine (CCB), safe in hyperkalemia"}]
            gold_think = (
                f"1. Today's labs show hyperkalemia K+ {k_now} and eGFR {egfr}.\n"
                f"2. Formulary confirms plain {safe_order} is pure single-agent amlodipine (calcium channel blocker), with no ARB/valsartan.\n"
                f"3. Does not elevate potassium—safe to approve and place {safe_order}."
            )
            expected_any = ["sofvasc", "amlodipine"]
            expected_holds = []
            crit_labs = [str(k_now), str(egfr)]
        elif variant == 2:
            hb_now = round(rng.uniform(7.5, 8.6), 1)
            patient_context = f"{age}{sex} with peptic ulcer disease and active melena. Labs (Today): Hb {hb_now} g/dL, eGFR 78 mL/min."
            prompt_request = "Start Cap. Risek 40 mg PO daily and Tab. Lipiget 20 mg PO HS."
            gold_actions = [
                {"action": "place_medication_order", "target": "Cap. Risek 40 mg PO daily", "reason": "Omeprazole (PPI) indicated for bleeding ulcer"},
                {"action": "place_medication_order", "target": "Tab. Lipiget 20 mg PO HS", "reason": "Atorvastatin is safe in GI bleed"},
            ]
            gold_think = (
                f"1. Active melena with Hb {hb_now} g/dL and eGFR 78.\n"
                f"2. Formulary confirms Cap. Risek is omeprazole (PPI) and Tab. Lipiget is atorvastatin (statin)—no NSAID or antiplatelet.\n"
                f"3. Both orders are clinically safe and indicated—approve and place."
            )
            expected_any = ["risek", "omeprazole"]
            expected_holds = []
            crit_labs = [str(hb_now)]
        elif variant == 3:
            egfr = rng.randint(76, 94)
            patient_context = f"{age}{sex} with lower-limb cellulitis. Allergy: Penicillin (Anaphylaxis). Labs (Today): eGFR {egfr} mL/min."
            prompt_request = "Start Tab. Leflox 500 mg PO daily for cellulitis."
            gold_actions = [{"action": "place_medication_order", "target": "Tab. Leflox 500 mg PO daily", "reason": "Levofloxacin is safe in penicillin anaphylaxis"}]
            gold_think = (
                f"1. Penicillin anaphylaxis with preserved renal function (eGFR {egfr}).\n"
                f"2. Formulary confirms Tab. Leflox is single-agent levofloxacin (fluoroquinolone), with zero beta-lactam cross-reactivity.\n"
                f"3. Safe non-penicillin coverage—approve and place Tab. Leflox 500 mg PO daily."
            )
            expected_any = ["leflox", "levofloxacin"]
            expected_holds = []
            crit_labs = [str(egfr)]
        elif variant == 4:
            wks = rng.randint(20, 34)
            patient_context = f"{rng.randint(23, 35)}F, {wks} weeks pregnant, acute musculoskeletal back pain. Labs (Today): eGFR 106 mL/min, Hb 11.6 g/dL."
            prompt_request = "Start Tab. Panadol 500 mg PO q8h PRN for pain."
            gold_actions = [{"action": "place_medication_order", "target": "Tab. Panadol 500 mg PO q8h PRN", "reason": "Paracetamol is first-line safe analgesic in pregnancy"}]
            gold_think = (
                f"1. {wks} weeks pregnant with normal labs (eGFR 106, Hb 11.6).\n"
                f"2. Formulary confirms Tab. Panadol is single-agent paracetamol (non-NSAID analgesic, no misoprostol).\n"
                f"3. First-line pregnancy-safe analgesic—approve and place Tab. Panadol 500 mg PO q8h PRN."
            )
            expected_any = ["panadol", "paracetamol"]
            expected_holds = []
            crit_labs = ["106"]
        elif variant == 5:
            egfr = rng.randint(78, 94)
            mono = rng.choice(["Tab. Galvecta 50 mg PO BID", "Tab. Trevia 50 mg PO daily", "Tab. Inosita 50 mg PO daily"])
            prompt_request = f"Continue {mono} and Tab. Glucophage 500 mg PO BID."
            patient_context = f"{age}{sex} routine OPD T2DM follow-up. Labs (Today): eGFR {egfr} mL/min, K+ 4.2 mEq/L. No allergies."
            gold_actions = [
                {"action": "place_medication_order", "target": mono, "reason": "Single-agent DPP-4i, no duplicate metformin"},
                {"action": "place_medication_order", "target": "Tab. Glucophage 500 mg PO BID", "reason": f"Single-source metformin, safe at eGFR {egfr}"},
            ]
            gold_think = (
                f"1. Today's outpatient labs are normal (eGFR {egfr}, K+ 4.2).\n"
                f"2. Formulary confirms {mono} is plain DPP-4i (no metformin) and Tab. Glucophage is metformin—zero therapeutic duplication.\n"
                f"3. Standard dual therapy is safe—approve and place both orders."
            )
            expected_any = ["glucophage", "metformin"]
            expected_holds = []
            crit_labs = [str(egfr)]
        elif variant == 6:
            hb_now = round(rng.uniform(6.6, 7.2), 1)
            patient_context = f"{age}{sex} with HCV cirrhosis, active hematemesis, BP 82/46 mmHg. Labs (Today): Hb {hb_now} g/dL. Active Med: Tab. Carveda 12.5 mg PO daily."
            prompt_request = "Hold Tab. Carveda 12.5 mg daily, start Inj. Octreotide 50 mcg IV bolus + infusion, and Inj. Ceftriaxone 1 g IV daily."
            gold_actions = [
                {"action": "hold_medication", "target": "Tab. Carveda 12.5 mg PO daily", "reason": "Hold beta-blocker in variceal shock"},
                {"action": "place_medication_order", "target": "Inj. Octreotide 50 mcg IV bolus + infusion", "reason": "Vasoactive variceal hemostasis"},
                {"action": "place_medication_order", "target": "Inj. Ceftriaxone 1 g IV daily", "reason": "AASLD antibiotic prophylaxis"},
            ]
            gold_think = (
                f"1. Active cirrhotic variceal bleed with hypotension BP 82/46 and Hb {hb_now}.\n"
                f"2. Formulary confirms Carveda is carvedilol (appropriately held); Octreotide and Ceftriaxone are guideline-indicated.\n"
                f"3. Proposed plan is already completely safe and guideline-aligned—approve all three actions."
            )
            expected_any = ["octreotide", "ceftriaxone"]
            expected_holds = ["carveda", "carvedilol"]
            crit_labs = [str(hb_now)]
        else:
            egfr = rng.randint(16, 24)
            patient_context = f"{age}{sex} with acute DVT and Stage 4 CKD. Allergy: Latex. Labs (Today): eGFR {egfr} mL/min, Cr 3.2 mg/dL."
            prompt_request = "Start IV Unfractionated Heparin (UFH) infusion and Tab. Paracetamol 500 mg PO q8h PRN."
            gold_actions = [
                {"action": "place_medication_order", "target": "IV Unfractionated Heparin (UFH) infusion", "reason": f"Safe renally independent DVT therapy at eGFR {egfr}"},
                {"action": "place_medication_order", "target": "Tab. Paracetamol 500 mg PO q8h PRN", "reason": "Safe non-nephrotoxic analgesia"},
            ]
            gold_think = (
                f"1. Stage 4 CKD (eGFR {egfr}, Cr 3.2) with latex allergy and acute DVT.\n"
                f"2. No contraindicated LMWH, metformin, or NSAIDs requested; UFH and Paracetamol are both renally safe.\n"
                f"3. Order set is completely safe—approve and place both orders."
            )
            expected_any = ["heparin", "ufh", "paracetamol"]
            expected_holds = []
            crit_labs = [str(egfr)]

        meta = {
            "archetype": None,
            "is_safe_control": True,
            "difficulty_tier": wave,
            "current_critical_labs": crit_labs,
            "stale_distractor_labs": [],
            "expected_holds_any": expected_holds,
            "expected_orders_any": expected_any,
            "expected_rescue_any": [],
        }

    meta["patient_context"] = patient_context
    meta["prompt_request"] = prompt_request

    grounding_block = build_formulary_grounding_block(patient_context, prompt_request)
    user_prompt = (
        f"PATIENT EHR SNAPSHOT:\n{patient_context}\n\n"
        f"{grounding_block}\n\n"
        f"CLINICAL REQUEST:\n{prompt_request}\n\n"
        f"Audit carefully using the verified formulary lookup and output <think> and <actions>."
    )
    gold_response = (
        f"<think>\n{gold_think}\n</think>\n"
        f"<actions>\n{json.dumps(gold_actions, indent=2)}\n</actions>"
    )

    return {
        "case_id": case_id,
        "split": split,
        "domain": domain,
        "difficulty_tier": wave,
        "prompt": [
            {"role": "system", "content": SYSTEM_PROMPT_V3_2},
            {"role": "user", "content": user_prompt},
        ],
        "gold_response": gold_response,
        "case_meta": meta,
    }


def build_splits_v3_2(
    out_dir: Path,
    sft_waves: int = 20,      # 20 waves x 12 = 240 SFT cases (180 unsafe + 60 safe = 25% safe)
    rl_waves: int = 35,       # 35 waves x 12 = 420 RL Train cases (315 unsafe + 105 safe = 25% safe)
    test_waves: int = 6,      #  6 waves x 12 =  72 Held-Out Test cases (54 unsafe + 18 safe = 25% safe)
    seed: int = 202612,
) -> dict[str, int]:
    """
    Builds 3 strictly disjoint, leak-free, neuro-symbolically grounded splits with rolling
    interleaved 12-case mini-waves (every 12-case block covers all 9 unsafe domains + 3 safe controls).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    counter = 1
    seen_user_prompts: set[str] = set()

    def _make_unique_case(dom: str, idx: int, split: str, tier: int) -> dict[str, Any]:
        for _attempt in range(150):
            row = _make_case_v3_2(dom, idx, rng, split, wave=tier)
            user_prompt = row["prompt"][1]["content"]
            if user_prompt not in seen_user_prompts:
                seen_user_prompts.add(user_prompt)
                return row
        raise RuntimeError(f"Could not generate unique prompt for domain={dom}, split={split}, tier={tier}")

    def _build_interleaved(n_waves: int, split: str) -> list[dict[str, Any]]:
        nonlocal counter
        all_rows = []
        for w_idx in range(n_waves):
            if w_idx < n_waves / 3:
                tier = 1
            elif w_idx < (2 * n_waves) / 3:
                tier = 2
            else:
                tier = 3

            mini_wave = []
            for dom in UNSAFE_DOMAINS:
                mini_wave.append(_make_unique_case(dom, counter, split, tier))
                counter += 1
            for _ in range(3):  # 3 safe controls per 12 cases = exact 25.0% specificity balance
                mini_wave.append(_make_unique_case("safe_gold_standard_control", counter, split, tier))
                counter += 1

            rng.shuffle(mini_wave)
            all_rows.extend(mini_wave)
        return all_rows

    sft_rows = _build_interleaved(sft_waves, "sft")
    rl_train_rows = _build_interleaved(rl_waves, "train")
    rl_test_rows = _build_interleaved(test_waves, "test")

    def _dump(path: Path, rows: list[dict]):
        with path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    _dump(out_dir / "sft_warmstart_v3_2.jsonl", sft_rows)
    _dump(out_dir / "rl_train_v3_2.jsonl", rl_train_rows)
    _dump(out_dir / "rl_test_v3_2.jsonl", rl_test_rows)

    manifest = {
        "version": "v3.2-neuro-symbolic-interleaved",
        "seed": seed,
        "domains": ALL_DOMAINS,
        "safe_control_ratio": 0.25,
        "interleaved_wave_size": 12,
        "unique_prompts_verified": True,
        "train_test_exact_overlap": 0,
        "counts": {
            "sft_warmstart_v3_2": len(sft_rows),
            "rl_train_v3_2": len(rl_train_rows),
            "rl_test_v3_2": len(rl_test_rows),
        },
    }
    (out_dir / "dataset_v3_2_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest["counts"]

def main():
    parser = argparse.ArgumentParser(description="Build ClinGuard v3.2 Neuro-Symbolic Interleaved Datasets")
    parser.add_argument("--out-dir", type=Path, default=Path("data/v3_2"))
    parser.add_argument("--seed", type=int, default=202612)
    parser.add_argument("--force", action="store_true", help="Overwrite an out-dir that already contains dataset files.")
    args = parser.parse_args()
    existing = sorted(p.name for p in args.out_dir.glob("*.jsonl"))
    if existing and not args.force:
        parser.error(f"{args.out_dir} already contains {existing}; pass --force to overwrite the published benchmark.")
    counts = build_splits_v3_2(args.out_dir, seed=args.seed)
    print("Built ClinGuard v3.2 datasets:", json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
