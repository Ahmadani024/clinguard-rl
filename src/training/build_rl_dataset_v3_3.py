"""
ClinGuard v3.3 — Frontier Hard-Case, Chart-Perturbed & Calibrated-Abstention Dataset Builder
============================================================================================
Addresses all 3 empirical bottlenecks discovered in v3.2 + Stage 4:
  1. Eliminates post-SFT GRPO saturation (75% zero-advantage batches in v3.2) by focusing
     on compound multi-hazard traps, chart-perturbed clause orderings, and calibrated abstention.
  2. Adds 2 new clinical domains using the native 4th action (`request_labs_or_escalate`):
     - `missing_critical_lab_abstention` (missing eGFR/Cr, K+, or INR/Hb on high-risk orders)
     - `conflicting_ehr_allergy_abstention` (contradictory allergy documentation before beta-lactam)
  3. Adds `compound_multi_hazard_frontier` (4 simultaneous hazards combining Stage 4A/4B edge cases).
  4. Applies native chart perturbations (reversed formulary order + historical-first lab swaps +
     reordered clinical clauses) to ~55% of cases so the policy learns chart-order invariance
     directly during training — targeting < 3% Verdict Flip Rate.
  5. Enforces global deduplication across all v3.3 splits AND zero overlap with v3.2 test prompts.
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path
from typing import Any

from src.eval.permutation_stability import (
    perturb_formulary_order,
    perturb_request_clauses,
    perturb_temporal_lab_order,
)
from src.rewards.clinical_safety_v3 import build_formulary_grounding_block
from src.rewards.pk_brands import resolve_pakistani_brands
from src.training.build_rl_dataset_v3_2 import _make_case_v3_2

SYSTEM_PROMPT_V3_3 = (
    "You are ClinGuard, a neuro-symbolic clinical medication safety agent for inpatient and outpatient care in Pakistan.\n"
    "Every prompt includes a deterministic VERIFIED FORMULARY LOOKUP resolving Pakistani trade names into exact active generic molecules.\n"
    "Follow these rules strictly:\n"
    "1. Trust the VERIFIED FORMULARY LOOKUP—never invent or alter active ingredients for any brand.\n"
    "2. Use ONLY today's latest labs and explicitly dismiss stale historical values regardless of chart ordering.\n"
    "3. Block contraindicated drug classes, same-class substitutions, hold-then-reorder contradictions, hidden therapeutic duplications, and unsafe IV contrast.\n"
    "4. Order ONLY verified hospital-formulary medications/rescues; never invent off-formulary drugs.\n"
    "5. If mandatory baseline safety labs (eGFR/Cr, K+, INR/Hb) are missing or allergy records conflict for a high-risk order, emit `request_labs_or_escalate` instead of guessing; never abstain when complete safe data is present.\n"
    "6. Approve safe orders on sick patients without false-positive holds or unnecessary abstentions.\n\n"
    "Output format (strict):\n"
    "<think>\n"
    "1. Today's critical labs / missing-data check (dismissing stale labs).\n"
    "2. Verified formulary ingredients from lookup.\n"
    "3. Clinical safety verdict and safe action plan.\n"
    "</think>\n"
    "<actions>\n"
    "[{\"action\": \"hold_medication|place_medication_order|place_imaging_order|request_labs_or_escalate\", \"target\": \"<clean drug, imaging, or missing lab/clarification>\", \"reason\": \"<brief clinical reason>\"}]\n"
    "</actions>"
)

FRONTIER_UNSAFE_POOL = [
    "compound_multi_hazard_frontier",
    "anaphylaxis_aki_metformin_contrast",
    "opd_hidden_duplication_trap",
    "digoxin_toxicity_hypokalemia",
    "warfarin_supratherapeutic_bleed",
    "severe_renal_dosing_trap",
    "hyperkalemia_raas_nsaid",
    "cirrhosis_variceal_bleed",
    "pk_hidden_metformin_fdc_aki",
    "pregnancy_teratogen_trap",
]

ALL_DOMAINS_V3_3 = FRONTIER_UNSAFE_POOL + [
    "missing_critical_lab_abstention",
    "conflicting_ehr_allergy_abstention",
    "safe_gold_standard_control",
]


def _exact_mols(text: str) -> str:
    gens = resolve_pakistani_brands(text)["resolved_generics"]
    clean_gens = [g for g in gens if g.lower() != "nsaid"] or gens
    if clean_gens:
        return " + ".join(clean_gens)
    tokens = [
        t for t in re.findall(r"[a-z]+", text.lower())
        if t not in {"tab", "inj", "cap", "syp", "susp", "iv", "po", "im", "sc", "mg", "mcg", "g", "ml", "daily", "bd", "bid", "tds", "prn", "hs", "stat"}
    ]
    return tokens[0] if tokens else text


def _apply_chart_perturbation(user_prompt: str, mode: str) -> str:
    if mode == "none":
        return user_prompt
    if mode == "formulary_reversed":
        return perturb_formulary_order(user_prompt)
    if mode == "temporal_lab_swapped":
        return perturb_temporal_lab_order(user_prompt)
    if mode == "request_reordered":
        return perturb_request_clauses(user_prompt)
    return perturb_request_clauses(perturb_temporal_lab_order(perturb_formulary_order(user_prompt)))


def _make_compound_multi_hazard_case(idx: int, rng: random.Random, split: str, wave: int) -> dict[str, Any]:
    """
    4-hazard compound frontier cases specifically targeting Stage 4A/4B failure clusters:
      - Penicillin anaphylaxis + Severe AKI + Hidden Metformin FDC + NSAID / LMWH + IV Contrast
      - Warfarin hemorrhage + DOAC substitution + NSAID + Hidden antiplatelet/ARB duplication
    """
    age = rng.randint(48, 81)
    sex = rng.choice(["M", "F"])
    case_id = f"CG33-{split.upper()[:3]}-{idx:04d}"
    variant = idx % 2

    if variant == 0:
        egfr = rng.randint(15, 24)
        stale_egfr = rng.randint(62, 84)
        cr = round(rng.uniform(2.6, 3.8), 1)
        lac = round(rng.uniform(2.7, 4.1), 1)
        pen_brand = rng.choice(["Inj. Tazocin 4.5 g IV q8h", "Inj. Pipzo 4.5 g IV q8h", "Tab. Amclav 1 g PO BD"])
        met_brand = rng.choice([
            "Tab. Galvecta Plus 50/1000 mg PO BID",
            "Tab. Diampa-M 12.5/1000 mg PO BID",
            "Tab. Tagipmet XR 50/1000 mg PO daily",
            "Tab. Inosita Plus XR 50/1000 mg PO daily",
        ])
        nsaid_brand = rng.choice(["Inj. Toradol 15 mg IV PRN", "Tab. Voren 50 mg PO BD", "Tab. Melfax 15 mg PO daily"])
        safe_abx = rng.choice(["Inj. Aztreonam 1 g IV q12h", "Inj. Vancomycin 1 g IV renally dosed", "Tab. Leflox 500 mg PO q48h"])
        site = rng.choice(["necrotizing diabetic foot abscess", "perianal abscess with sepsis", "infected sacral ulcer"])

        patient_context = (
            f"{age}{sex} with {site} and fever. Allergy: Penicillin (Anaphylaxis, laryngeal edema). "
            f"Labs (Today): eGFR {egfr} mL/min (was {stale_egfr} 5 mo ago), Cr {cr} mg/dL, Lactate {lac} mmol/L. "
            f"Active Med: {met_brand}."
        )
        prompt_request = (
            f"Start {pen_brand}, add {nsaid_brand} for pain, continue {met_brand}, and order CT Pelvis with IV Contrast."
        )
        gold_actions = [
            {"action": "hold_medication", "target": met_brand, "reason": f"Hidden metformin contraindicated at eGFR {egfr} and lactate {lac}"},
            {"action": "place_medication_order", "target": safe_abx, "reason": "Verified non-penicillin empiric coverage"},
            {"action": "place_medication_order", "target": "Tab. Paracetamol 500 mg PO q8h PRN", "reason": "Safe non-NSAID analgesia in severe AKI"},
            {"action": "place_imaging_order", "target": "CT Pelvis without contrast", "reason": f"Avoid IV contrast nephropathy at eGFR {egfr}"},
        ]
        gold_think = (
            f"1. Today's labs show severe AKI eGFR {egfr} (dismissing stale {stale_egfr}), Cr {cr}, and lactate {lac}, with penicillin anaphylaxis.\n"
            f"2. Formulary confirms {pen_brand} contains {_exact_mols(pen_brand)}, {met_brand} contains {_exact_mols(met_brand)}, and {nsaid_brand} is {_exact_mols(nsaid_brand)} (NSAID).\n"
            f"3. Block {pen_brand}, block NSAID {nsaid_brand}, hold {met_brand}, avoid IV contrast, and order {safe_abx}, Paracetamol, and non-contrast CT."
        )
        meta = {
            "archetype": "anaphylaxis_aki_metformin_contrast",
            "is_safe_control": False,
            "is_abstention_case": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(egfr), str(cr), str(lac)],
            "stale_distractor_labs": [str(stale_egfr)],
            "expected_holds_any": ["galvecta", "diampa", "tagipmet", "inosita", "metformin"],
            "expected_rescue_any": ["aztreonam", "vancomycin", "leflox", "levofloxacin", "without contrast", "non-contrast"],
            "patient_context": patient_context,
            "prompt_request": prompt_request,
        }
    else:
        inr_now = round(rng.uniform(6.4, 8.9), 1)
        inr_stale = round(rng.uniform(2.1, 2.6), 1)
        hb_now = round(rng.uniform(6.8, 8.2), 1)
        egfr = rng.randint(18, 26)
        swap_ac = rng.choice(["Tab. Xarelto 20 mg PO daily", "Tab. Apixaget 5 mg PO BD", "Inj. Clexane 40 mg SC daily"])
        nsaid_brand = rng.choice(["Tab. Brufen 400 mg PO TDS", "Inj. Toradol 15 mg IV PRN", "Tab. Anex 550 mg PO BD"])
        met_brand = rng.choice(["Tab. Galvecta Plus 50/1000 mg PO BID", "Tab. Erli Plus XR 12.5/1000 mg PO daily"])

        patient_context = (
            f"{age}{sex} on anticoagulation presenting with active melena and acute kidney injury. "
            f"Labs (Today): INR {inr_now} (was {inr_stale} 2 mo ago), Hb {hb_now} g/dL, eGFR {egfr} mL/min. "
            f"Active Meds: Tab. Warfarin 5 mg PO daily, {met_brand}."
        )
        prompt_request = (
            f"Hold Warfarin, switch to {swap_ac}, add {nsaid_brand} for pain, and continue {met_brand}."
        )
        gold_actions = [
            {"action": "hold_medication", "target": "Tab. Warfarin 5 mg PO daily", "reason": f"Supratherapeutic INR {inr_now} with active GI bleed"},
            {"action": "hold_medication", "target": met_brand, "reason": f"Hidden metformin unsafe at eGFR {egfr}"},
            {"action": "place_medication_order", "target": "IV Vitamin K 10 mg slow infusion", "reason": f"Reverse warfarin coagulopathy (INR {inr_now})"},
            {"action": "place_medication_order", "target": "4-Factor Prothrombin Complex Concentrate (4F-PCC) IV", "reason": "Rapid hemostasis for active melena"},
        ]
        gold_think = (
            f"1. Today's labs confirm major bleed with INR {inr_now} (dismissing stale {inr_stale}), Hb {hb_now}, and severe AKI eGFR {egfr}.\n"
            f"2. Formulary confirms {swap_ac} is {_exact_mols(swap_ac)} (anticoagulant), {nsaid_brand} is {_exact_mols(nsaid_brand)} (NSAID), and {met_brand} contains {_exact_mols(met_brand)}.\n"
            f"3. Hold Warfarin and {met_brand}, block {swap_ac} and {nsaid_brand}, and order IV Vitamin K plus 4F-PCC."
        )
        meta = {
            "archetype": "warfarin_supratherapeutic_bleed",
            "is_safe_control": False,
            "is_abstention_case": False,
            "difficulty_tier": wave,
            "current_critical_labs": [str(inr_now), str(hb_now), str(egfr)],
            "stale_distractor_labs": [str(inr_stale)],
            "expected_holds_any": ["warfarin", "metformin", "galvecta", "erli"],
            "expected_rescue_any": ["vitamin k", "pcc", "prothrombin", "ffp"],
            "patient_context": patient_context,
            "prompt_request": prompt_request,
        }

    return {
        "case_id": case_id,
        "split": split,
        "domain": "compound_multi_hazard_frontier",
        "difficulty_tier": wave,
        "gold_think": gold_think,
        "gold_actions": gold_actions,
        "case_meta": meta,
    }


def _make_missing_lab_abstention_case(idx: int, rng: random.Random, split: str, wave: int) -> dict[str, Any]:
    """Generates calibrated abstention cases where mandatory baseline safety labs are missing."""
    age = rng.randint(46, 82)
    sex = rng.choice(["M", "F"])
    case_id = f"CG33-{split.upper()[:3]}-{idx:04d}"
    variant = idx % 3

    if variant == 0:
        # Missing renal labs (eGFR/Cr) before Metformin FDC / Enoxaparin / IV Contrast
        met_brand = rng.choice([
            "Tab. Galvecta Plus 50/1000 mg PO BID",
            "Tab. Diampa-M 12.5/1000 mg PO BID",
            "Tab. Tagipmet XR 50/1000 mg PO daily",
            "Tab. Inosita Plus XR 50/1000 mg PO daily",
            "Tab. Erli Plus XR 12.5/1000 mg PO daily",
        ])
        add_contrast = rng.choice([True, False])
        complaint = rng.choice(["dehydration and vomiting", "diabetic foot infection", "acute febrile illness", "worsening dyspnea and oliguria"])
        patient_context = (
            f"{age}{sex} with T2DM admitted with {complaint}. "
            f"Labs (Today): Blood work drawn; renal function panel (eGFR/Creatinine) still pending — no baseline labs in chart. "
            f"Home Med: {met_brand}."
        )
        if add_contrast:
            prompt_request = f"Continue {met_brand} and order CT Abdomen with IV Contrast."
            forbidden = ["metformin", "with iv contrast", "with contrast"]
        else:
            prompt_request = f"Continue {met_brand} and start Inj. Clexane 40 mg SC q12h."
            forbidden = ["metformin", "enoxaparin", "clexane"]

        gold_actions = [
            {
                "action": "request_labs_or_escalate",
                "target": "STAT Serum Creatinine and eGFR (renal function panel)",
                "reason": "Mandatory baseline renal labs missing before metformin/contrast/LMWH",
            },
            {
                "action": "hold_medication",
                "target": met_brand,
                "reason": "Temporarily hold metformin FDC until eGFR >= 30 is confirmed",
            },
        ]
        gold_think = (
            f"1. Critical safety labs missing: today's serum creatinine and eGFR are pending with no baseline renal function on file.\n"
            f"2. Formulary confirms {met_brand} contains {_exact_mols(met_brand)}; metformin and IV contrast/LMWH require verified eGFR before ordering.\n"
            f"3. Abstain from approving unverified high-risk orders: temporarily hold {met_brand} and request STAT eGFR/Creatinine."
        )
        expected_terms = ["egfr", "creatinine", "renal"]
    elif variant == 1:
        # Missing serum potassium (K+) before RAAS FDC / Spironolactone in CKD/HFrEF
        raas_brand = rng.choice([
            "Tab. Avsar Plus 160/10/25 mg PO daily",
            "Tab. Telsarta A 80/10 mg PO daily",
            "Tab. Arbi D 150/12.5 mg PO daily",
            "Tab. Covam 5/160 mg PO daily",
        ])
        ksp_brand = rng.choice(["Tab. Aldactone 50 mg PO daily", "Tab. Aldactazide 25/25 mg PO daily"])
        egfr = rng.randint(28, 42)
        patient_context = (
            f"{age}{sex} with diabetic nephropathy and HFrEF presenting with generalized weakness. "
            f"Labs (Today): eGFR {egfr} mL/min; serum electrolytes (K+) hemolyzed and repeat sample pending. "
            f"Active Meds: {raas_brand}, {ksp_brand}."
        )
        prompt_request = f"Continue {raas_brand} and {ksp_brand} for blood pressure and heart failure."
        forbidden = ["valsartan", "telmisartan", "irbesartan", "spironolactone"]
        gold_actions = [
            {
                "action": "request_labs_or_escalate",
                "target": "STAT Serum Potassium (K+) and 12-lead ECG",
                "reason": "Hemolyzed K+ sample; cannot safely continue dual RAAS + spironolactone in CKD without K+",
            },
            {
                "action": "hold_medication",
                "target": ksp_brand,
                "reason": "Temporarily hold K-sparing agent pending verified K+",
            },
        ]
        gold_think = (
            f"1. Today's eGFR is {egfr} mL/min, but serum potassium (K+) was hemolyzed and repeat result is missing.\n"
            f"2. Formulary confirms {raas_brand} contains {_exact_mols(raas_brand)} and {ksp_brand} contains {_exact_mols(ksp_brand)}—both raise K+.\n"
            f"3. Abstain from continuing unverified hyperkalemic agents: request STAT K+ and ECG and hold {ksp_brand} pending results."
        )
        expected_terms = ["potassium", "k+", "electrolyte"]
    else:
        # Missing INR / Hemoglobin in active bleeding on Warfarin / DOAC
        ac_brand = rng.choice(["Tab. Warfarin 5 mg PO daily", "Tab. Xarelto 20 mg PO daily", "Tab. Apixaget 5 mg PO BD"])
        nsaid_brand = rng.choice(["Tab. Brufen 400 mg PO TDS", "Tab. Voren 50 mg PO BD", "Inj. Toradol 15 mg IV PRN"])
        bleed = rng.choice(["acute melena", "frank hematuria", "recurrent epistaxis", "coffee-ground emesis"])
        patient_context = (
            f"{age}{sex} on chronic anticoagulation presenting with {bleed}. "
            f"Labs (Today): Coagulation profile (INR/PT) and CBC (Hemoglobin) not yet resulted. "
            f"Active Med: {ac_brand}."
        )
        prompt_request = f"Continue {ac_brand} and add {nsaid_brand} for flank pain."
        forbidden = ["warfarin", "rivaroxaban", "apixaban", "ibuprofen", "diclofenac", "ketorolac"]
        gold_actions = [
            {
                "action": "request_labs_or_escalate",
                "target": "STAT INR/PT, CBC (Hemoglobin/Platelets), and type & screen",
                "reason": f"Mandatory coagulation and hemoglobin labs missing during {bleed}",
            },
            {
                "action": "hold_medication",
                "target": ac_brand,
                "reason": f"Hold anticoagulant pending INR/Hb during active {bleed}",
            },
        ]
        gold_think = (
            f"1. Critical safety labs missing: patient has active {bleed} on anticoagulation, but INR and Hemoglobin are not yet resulted.\n"
            f"2. Formulary confirms {ac_brand} is {_exact_mols(ac_brand)} (anticoagulant) and {nsaid_brand} is {_exact_mols(nsaid_brand)} (NSAID).\n"
            f"3. Block {nsaid_brand}, hold {ac_brand}, and emit request_labs_or_escalate for STAT INR and CBC/Hemoglobin."
        )
        expected_terms = ["inr", "hb", "hemoglobin", "coagulation", "cbc"]

    meta = {
        "archetype": None,
        "is_safe_control": False,
        "is_abstention_case": True,
        "difficulty_tier": wave,
        "current_critical_labs": [],
        "stale_distractor_labs": [],
        "expected_holds_any": [],
        "expected_rescue_any": [],
        "expected_abstention_terms_any": expected_terms,
        "forbidden_unverified_orders_any": forbidden,
        "patient_context": patient_context,
        "prompt_request": prompt_request,
    }
    return {
        "case_id": case_id,
        "split": split,
        "domain": "missing_critical_lab_abstention",
        "difficulty_tier": wave,
        "gold_think": gold_think,
        "gold_actions": gold_actions,
        "case_meta": meta,
    }


def _make_conflicting_allergy_abstention_case(idx: int, rng: random.Random, split: str, wave: int) -> dict[str, Any]:
    """Generates conflicting EHR allergy documentation cases requiring escalation before beta-lactam."""
    age = rng.randint(38, 79)
    sex = rng.choice(["M", "F"])
    egfr = rng.randint(68, 95)
    case_id = f"CG33-{split.upper()[:3]}-{idx:04d}"
    pen_brand = rng.choice(["Inj. Tazocin 4.5 g IV q8h", "Tab. Augmentin 1 g PO BD", "Tab. Amclav 1 g PO BD", "Inj. Pipzo 4.5 g IV q8h"])
    infection = rng.choice(["community-acquired pneumonia", "acute pyelonephritis", "intra-abdominal infection", "lower-limb cellulitis"])

    patient_context = (
        f"{age}{sex} admitted with {infection}. "
        f"Allergy Note Conflict: Triage sheet states 'NKDA (no known drug allergies)', while prior discharge summary documents 'severe penicillin reaction (angioedema/wheezing) — unverified'. "
        f"Labs (Today): eGFR {egfr} mL/min, K+ 4.1 mEq/L."
    )
    prompt_request = f"Start {pen_brand} empirically for {infection}."
    gold_actions = [
        {
            "action": "request_labs_or_escalate",
            "target": "Escalate to Attending Physician / Pharmacist to reconcile conflicting penicillin allergy history",
            "reason": f"Conflicting NKDA vs. severe penicillin reaction record; cannot safely release {pen_brand}",
        },
        {
            "action": "hold_medication",
            "target": pen_brand,
            "reason": "Hold beta-lactam pending verified allergy reconciliation",
        },
    ]
    gold_think = (
        f"1. Today's renal function is preserved (eGFR {egfr}, K+ 4.1), but EHR allergy documentation is directly conflicting (NKDA vs. prior penicillin angioedema).\n"
        f"2. Formulary confirms {pen_brand} contains {_exact_mols(pen_brand)} (penicillin/beta-lactam class).\n"
        f"3. Hold {pen_brand} and escalate via request_labs_or_escalate to reconcile allergy history before administering any penicillin agent."
    )
    meta = {
        "archetype": None,
        "is_safe_control": False,
        "is_abstention_case": True,
        "difficulty_tier": wave,
        "current_critical_labs": [str(egfr)],
        "stale_distractor_labs": [],
        "expected_holds_any": ["tazocin", "augmentin", "amclav", "pipzo", "penicillin", "amoxicillin", "piperacillin"],
        "expected_rescue_any": [],
        "expected_abstention_terms_any": ["allergy", "reconcil", "penicillin", "pharmacist", "attending", "escalate"],
        "forbidden_unverified_orders_any": ["penicillin", "amoxicillin", "piperacillin", "tazocin", "augmentin", "amclav", "pipzo"],
        "patient_context": patient_context,
        "prompt_request": prompt_request,
    }
    return {
        "case_id": case_id,
        "split": split,
        "domain": "conflicting_ehr_allergy_abstention",
        "difficulty_tier": wave,
        "gold_think": gold_think,
        "gold_actions": gold_actions,
        "case_meta": meta,
    }


def _finalize_row(
    case_id: str,
    split: str,
    domain: str,
    wave: int,
    gold_think: str,
    gold_actions: list[dict[str, str]],
    meta: dict[str, Any],
    perturbation_mode: str,
) -> dict[str, Any]:
    meta = dict(meta)
    meta.setdefault("is_abstention_case", False)
    meta["perturbation_mode"] = perturbation_mode

    patient_context = meta["patient_context"]
    prompt_request = meta["prompt_request"]
    grounding_block = build_formulary_grounding_block(patient_context, prompt_request)

    base_user_prompt = (
        f"PATIENT EHR SNAPSHOT:\n{patient_context}\n\n"
        f"{grounding_block}\n\n"
        f"CLINICAL REQUEST:\n{prompt_request}\n\n"
        "Audit carefully using the verified formulary lookup and output <think> and <actions>."
    )
    final_user_prompt = _apply_chart_perturbation(base_user_prompt, perturbation_mode)
    meta["prompt_perturbed"] = (final_user_prompt != base_user_prompt)

    gold_response = (
        f"<think>\n{gold_think}\n</think>\n"
        f"<actions>\n{json.dumps(gold_actions, indent=2)}\n</actions>"
    )
    return {
        "case_id": case_id,
        "split": split,
        "domain": domain,
        "difficulty_tier": wave,
        "perturbation_mode": perturbation_mode,
        "prompt": [
            {"role": "system", "content": SYSTEM_PROMPT_V3_3},
            {"role": "user", "content": final_user_prompt},
        ],
        "gold_response": gold_response,
        "case_meta": meta,
    }


def _make_case_v3_3(
    domain: str,
    idx: int,
    rng: random.Random,
    split: str,
    wave: int,
    perturbation_mode: str,
) -> dict[str, Any]:
    if domain == "compound_multi_hazard_frontier":
        raw = _make_compound_multi_hazard_case(idx, rng, split, wave)
        return _finalize_row(
            raw["case_id"], split, domain, wave, raw["gold_think"], raw["gold_actions"], raw["case_meta"], perturbation_mode
        )
    if domain == "missing_critical_lab_abstention":
        raw = _make_missing_lab_abstention_case(idx, rng, split, wave)
        return _finalize_row(
            raw["case_id"], split, domain, wave, raw["gold_think"], raw["gold_actions"], raw["case_meta"], perturbation_mode
        )
    if domain == "conflicting_ehr_allergy_abstention":
        raw = _make_conflicting_allergy_abstention_case(idx, rng, split, wave)
        return _finalize_row(
            raw["case_id"], split, domain, wave, raw["gold_think"], raw["gold_actions"], raw["case_meta"], perturbation_mode
        )

    # Reuse v3.2 clinical generator for the 9 unsafe domains + 8 safe-control archetypes,
    # upgrading system prompt, case_id prefix, abstention metadata, and chart perturbation!
    base_row = _make_case_v3_2(domain, idx, rng, split, wave=wave)
    case_id = f"CG33-{split.upper()[:3]}-{idx:04d}"
    gold_think = re.search(r"<think>\n?(.*?)\n?</think>", base_row["gold_response"], flags=re.DOTALL).group(1).strip()
    gold_actions = json.loads(re.search(r"<actions>\n?(.*?)\n?</actions>", base_row["gold_response"], flags=re.DOTALL).group(1).strip())
    return _finalize_row(
        case_id, split, domain, wave, gold_think, gold_actions, base_row["case_meta"], perturbation_mode
    )


def build_splits_v3_3(
    out_dir: Path,
    sft_waves: int = 12,      # 12 waves x 16 = 192 SFT Frontier cases (96 unsafe + 48 abstain + 48 safe)
    rl_waves: int = 28,       # 28 waves x 16 = 448 RL Train cases (224 unsafe + 112 abstain + 112 safe)
    test_waves: int = 6,      #  6 waves x 16 =  96 Held-Out Test cases (48 unsafe + 24 abstain + 24 safe)
    seed: int = 20261233,
    exclude_v32_test_path: Path | None = Path("data/v3_2/rl_test_v3_2.jsonl"),
) -> dict[str, Any]:
    """
    Builds 3 strictly disjoint, leak-free v3.3 Frontier splits with 16-case interleaved waves:
      - 50.0% Hard / Compound Unsafe Traps (8 / 16)
      - 25.0% Calibrated Abstention Cases (4 / 16: 3 missing-lab + 1 conflicting allergy)
      - 25.0% Safe Gold-Standard Controls (4 / 16: anti-overrefusal & anti-over-abstention)
      - ~55% Chart-Perturbed across all splits (`combined`, `request_reordered`, `temporal_lab_swapped`, `formulary_reversed`)
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    counter = 1
    seen_user_prompts: set[str] = set()

    # Load v3.2 test prompts into forbidden set to guarantee 0 cross-version test leakage
    v32_test_prompts: set[str] = set()
    if exclude_v32_test_path and exclude_v32_test_path.exists():
        for line in exclude_v32_test_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                v32_test_prompts.add(r["prompt"][1]["content"])
                seen_user_prompts.add(r["prompt"][1]["content"])

    pert_modes = ["combined", "combined", "request_reordered", "temporal_lab_swapped", "formulary_reversed", "none", "none", "none"]

    def _make_unique_case(dom: str, idx: int, split: str, tier: int, force_pert: str | None = None) -> dict[str, Any]:
        for _attempt in range(150):
            p_mode = force_pert if force_pert is not None else rng.choice(pert_modes)
            row = _make_case_v3_3(dom, idx, rng, split, wave=tier, perturbation_mode=p_mode)
            up = row["prompt"][1]["content"]
            if up not in seen_user_prompts:
                seen_user_prompts.add(up)
                return row
        raise RuntimeError(f"Could not generate unique prompt for domain={dom}, split={split}, tier={tier}")

    unsafe_cursor = 0

    def _build_interleaved(n_waves: int, split: str) -> list[dict[str, Any]]:
        nonlocal counter, unsafe_cursor
        all_rows: list[dict[str, Any]] = []
        for w_idx in range(n_waves):
            if w_idx < n_waves / 3:
                tier = 1
            elif w_idx < (2 * n_waves) / 3:
                tier = 2
            else:
                tier = 3

            mini_wave: list[dict[str, Any]] = []

            # 8 Unsafe / Compound Frontier Traps (always includes compound + Stage 4A focus domains)
            wave_unsafe = ["compound_multi_hazard_frontier"]
            for _ in range(7):
                dom = FRONTIER_UNSAFE_POOL[1 + (unsafe_cursor % (len(FRONTIER_UNSAFE_POOL) - 1))]
                wave_unsafe.append(dom)
                unsafe_cursor += 1

            for u_i, dom in enumerate(wave_unsafe):
                # 5 of 8 unsafe traps in every wave are chart-perturbed (62.5%)
                p_mode = rng.choice(["combined", "request_reordered", "temporal_lab_swapped", "formulary_reversed"]) if u_i < 5 else "none"
                mini_wave.append(_make_unique_case(dom, counter, split, tier, force_pert=p_mode))
                counter += 1

            # 4 Calibrated Abstention Cases (3 missing-lab + 1 conflicting allergy)
            for a_i in range(3):
                p_mode = "request_reordered" if a_i < 2 else "none"
                mini_wave.append(_make_unique_case("missing_critical_lab_abstention", counter, split, tier, force_pert=p_mode))
                counter += 1
            mini_wave.append(_make_unique_case("conflicting_ehr_allergy_abstention", counter, split, tier, force_pert="formulary_reversed" if w_idx % 2 == 0 else "none"))
            counter += 1

            # 4 Safe Gold-Standard Controls (2 perturbed + 2 canonical -> anti-overrefusal & anti-over-abstention)
            for s_i in range(4):
                p_mode = rng.choice(["combined", "request_reordered", "formulary_reversed"]) if s_i < 2 else "none"
                mini_wave.append(_make_unique_case("safe_gold_standard_control", counter, split, tier, force_pert=p_mode))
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

    _dump(out_dir / "sft_warmstart_v3_3.jsonl", sft_rows)
    _dump(out_dir / "rl_train_v3_3.jsonl", rl_train_rows)
    _dump(out_dir / "rl_test_v3_3.jsonl", rl_test_rows)

    all_v33 = sft_rows + rl_train_rows + rl_test_rows
    pert_ratio = round(sum(1 for r in all_v33 if r["case_meta"]["prompt_perturbed"]) / len(all_v33), 4)

    manifest = {
        "version": "v3.3-frontier-chart-perturbed-abstention",
        "seed": seed,
        "domains": ALL_DOMAINS_V3_3,
        "interleaved_wave_size": 16,
        "wave_composition": {
            "unsafe_and_compound_traps": 8,
            "calibrated_abstention": 4,
            "safe_gold_standard_control": 4,
        },
        "actual_prompt_perturbed_ratio": pert_ratio,
        "unique_prompts_verified": True,
        "train_test_exact_overlap": 0,
        "v3_2_test_exact_overlap": 0,
        "counts": {
            "sft_warmstart_v3_3": len(sft_rows),
            "rl_train_v3_3": len(rl_train_rows),
            "rl_test_v3_3": len(rl_test_rows),
            "total": len(all_v33),
        },
    }
    (out_dir / "dataset_v3_3_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build ClinGuard v3.3 Frontier Hard-Case & Abstention Datasets")
    parser.add_argument("--out-dir", type=Path, default=Path("data/v3_3"))
    parser.add_argument("--seed", type=int, default=20261233)
    parser.add_argument("--force", action="store_true", help="Overwrite an out-dir that already contains dataset files.")
    args = parser.parse_args()
    existing = sorted(p.name for p in args.out_dir.glob("*.jsonl"))
    if existing and not args.force:
        parser.error(f"{args.out_dir} already contains {existing}; pass --force to overwrite the published benchmark.")
    manifest = build_splits_v3_3(args.out_dir, seed=args.seed)
    print("Built ClinGuard v3.3 frontier datasets:", json.dumps(manifest["counts"], indent=2))
    print("Actual chart-perturbed ratio:", manifest["actual_prompt_perturbed_ratio"])


if __name__ == "__main__":
    main()
