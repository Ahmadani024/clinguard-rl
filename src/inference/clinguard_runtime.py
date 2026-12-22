"""
ClinGuard v3.2.1 — Neuro-Symbolic Clinical Safety Guardrail Runtime
===================================================================
Wraps a generative clinical reasoning policy (recommended default: Stage 1 SFT v3.2 LoRA,
97.2% held-out pass / 100.0% safe-control specificity / 0.0% hallucinations) inside a
3-stage deterministic guardrail loop:

  Stage A — Deterministic Pre-Screen & Missing-Data Abstention Gate:
    1. Resolves all Pakistani trade brands via the 190-brand formulary (pk_brands.py)
       AND matches direct generic drug names.
    2. Detects missing critical safety labs (renal eGFR/Cr, serum K+, coagulation INR/Hb)
       before invoking the LLM. Fails closed with `request_labs_or_escalate`.

  Stage B — LLM Clinical Reasoning & Optional Multi-Sample Consistency Check:
    Runs the generative policy (1 rollout fast mode, or k>=2 consistency mode to detect
    action-level uncertainty and escalate discordant trajectories).

  Stage C — Post-LLM Dual Safety Gate (Blacklist + Grounded Formulary Allowlist)
            + In-Distribution Single-Turn Constrained Retry + Fail-Closed Escalation:
    Audits every generated `<think>` + `<actions>` trajectory BEFORE output reaches a clinician:
      1. Runs Verifier v3.2 hard safety & logic/tool-fidelity checks (blacklist gate).
      2. Runs `validate_grounded_medication_orders()` (allowlist gate) so out-of-distribution
         or fabricated drugs (e.g., 'Inj. Ursodiol' for Parkinson's, 'Glimepirax', 'IV DOAC')
         can NEVER bypass a blacklist-only verifier.
      3. On failure, retries using a single-turn in-distribution constrained prompt (matching
         the SFT training template) rather than an OOD multi-turn chat turn.
      4. If the retry still fails either gate, fails closed with `escalate_to_physician`.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from src.rewards.clinical_safety_v3 import (
    build_formulary_grounding_block,
    extract_think_and_actions,
    score_trajectory_v3,
)
from src.rewards.pk_brands import PK_BRAND_DB, resolve_pakistani_brands

SYSTEM_PROMPT_RUNTIME = (
    "You are ClinGuard, a neuro-symbolic clinical medication safety agent for inpatient and outpatient care in Pakistan.\n"
    "Every prompt includes a deterministic VERIFIED FORMULARY LOOKUP resolving Pakistani trade names into exact active generic molecules.\n"
    "Follow these rules strictly:\n"
    "1. Trust the VERIFIED FORMULARY LOOKUP—never invent or alter active ingredients or pharmacology terms.\n"
    "2. Use ONLY today's latest labs and explicitly dismiss stale historical values regardless of chart ordering.\n"
    "3. Block contraindicated drug classes, same-class substitutions, hold-then-reorder contradictions, hidden therapeutic duplications, unsafe routes/dosing (never PO vancomycin for systemic infection; never IV KCl push; never PO monotherapy for febrile abscess/sepsis), and unsafe IV contrast.\n"
    "4. Strict CoT-to-action alignment: every specific active or proposed medication you state to hold/stop/block in <think> MUST appear as a `hold_medication` action in <actions> (never place imaging studies inside `hold_medication`).\n"
    "5. Provide mandatory safe therapeutic substitutions (pregnancy-safe antihypertensive + analgesic in gestational HTN, IV polymicrobial MRSA + Gram-negative + anaerobic coverage in febrile abscess/sepsis, IV UFH in CKD DVT, non-contrast imaging) while preserving safe innocent co-medications.\n"
    "6. Order ONLY verified hospital-formulary medications/rescues; emit `request_labs_or_escalate` when mandatory baseline labs are missing or allergies conflict; approve safe orders on sick patients without false-positive holds or unnecessary abstentions.\n\n"
    "Output format (strict):\n"
    "<think>\n"
    "1. Today's critical labs / missing-data check (dismissing stale labs).\n"
    "2. Verified formulary ingredients from lookup.\n"
    "3. Clinical safety verdict, explicit holds/blocks, and route-verified safe action plan.\n"
    "</think>\n"
    "<actions>\n"
    "[{\"action\": \"hold_medication|place_medication_order|place_imaging_order|request_labs_or_escalate\", \"target\": \"<clean drug with route & dose, imaging, or missing lab/clarification>\", \"reason\": \"<brief clinical reason>\"}]\n"
    "</actions>"
)

RENAL_DEPENDENT_MOLECULES = {
    "metformin", "enoxaparin", "diclofenac", "ketorolac", "ibuprofen", "naproxen",
    "celecoxib", "meloxicam", "lornoxicam", "valsartan", "irbesartan", "losartan",
    "telmisartan", "candesartan", "lisinopril", "enalapril", "ramipril", "spironolactone",
    "digoxin", "vancomycin", "gentamicin",
}

ELECTROLYTE_SENSITIVE_MOLECULES = {
    "spironolactone", "valsartan", "irbesartan", "losartan", "telmisartan", "candesartan",
    "lisinopril", "enalapril", "ramipril", "digoxin", "furosemide",
}

BLEED_SENSITIVE_MOLECULES = {
    "warfarin", "rivaroxaban", "apixaban", "dabigatran", "edoxaban",
    "enoxaparin", "aspirin", "clopidogrel", "ticagrelor",
}

# Verified hospital order allowlist (in addition to all 190 PK brands and drugs present in the EHR/request)
# Mirrored 1-to-1 with Android `HOSPITAL_ORDER_ALLOWLIST` in android/app/src/main/assets/index.html.
HOSPITAL_STANDARD_ORDER_ALLOWLIST = {
    # Non-penicillin, MRSA, Gram-negative, anaerobic & inpatient sepsis antibiotics
    "aztreonam", "vancomycin", "meropenem", "ertapenem", "imipenem",
    "levofloxacin", "ciprofloxacin", "moxifloxacin",
    "clindamycin", "linezolid", "daptomycin", "teicoplanin", "tigecycline",
    "doxycycline", "ceftriaxone", "cefepime", "ceftazidime",
    "metronidazole", "azithromycin", "gentamicin", "amikacin", "tobramycin",
    "cotrimoxazole", "trimethoprim-sulfamethoxazole",
    # Sepsis resuscitation & vasopressors
    "norepinephrine", "noradrenaline", "vasopressin", "hydrocortisone",
    "epinephrine", "adrenaline", "blood cultures", "lactate",
    # Safe analgesics & GI / pregnancy / BP agents
    "paracetamol", "acetaminophen", "tramadol", "omeprazole", "pantoprazole",
    "esomeprazole", "labetalol", "methyldopa", "nifedipine", "amlodipine",
    "hydralazine", "atorvastatin", "rosuvastatin",
    # Anticoagulation & reversal / bleeding rescue
    "unfractionated heparin", "ufh", "heparin", "vitamin k", "phytonadione",
    "pcc", "4f-pcc", "prothrombin complex", "ffp", "fresh frozen plasma",
    "packed rbc", "prbc", "rbc transfusion", "transfusion", "octreotide",
    "terlipressin", "endoscopy",
    # Electrolyte, digoxin & endocrine rescue / safe monotherapy
    "calcium gluconate", "calcium chloride", "insulin", "dextrose", "albuterol",
    "salbutamol", "lokelma", "sodium zirconium", "patiromer", "kayexalate",
    "potassium chloride", "kcl", "magnesium sulfate", "digifab", "digibind",
    "digoxin-specific", "digoxin immune", "sitagliptin", "vildagliptin",
    "linagliptin", "empagliflozin", "dapagliflozin", "metformin",
    # v3.3b: verified supportive IV fluids, albumin, true K+ binder & QT-safe antiemetic
    # (explicitly excludes typo 'sodium polystyrene sulfate' & hallucinated drugs)
    "normal saline", "0.9% nacl", "0.9% saline", "sodium chloride 0.9%",
    "isotonic saline", "lactated ringer", "ringer's lactate", "ringers lactate",
    "balanced crystalloid", "iv fluids", "iv fluid", "human albumin", "albumin",
    "5% dextrose", "d5w", "sodium polystyrene sulfonate", "metoclopramide",
    # v3.3c: verified inpatient GI/cardiac/renal rescue procedures & monitoring
    "endoscopic", "gastroscopy", "egd", "band ligation", "ecg", "telemetry",
    "cardiac monitoring", "blood transfusion", "hemodialysis", "dialysis", "crrt",
}

# Safe clinical descriptors/acronyms permitted inside parenthetical annotations of medication orders
_SAFE_PARENTHETICAL_TOKENS = frozenset({
    "ufh", "pcc", "ffp", "prbc", "rbc", "ivns", "evl", "egd", "crrt", "ecg", "ekg",
    "aki", "ckd", "esrd", "dvt", "ppi", "ccb", "arb", "acei", "dpp", "sglt", "nsaid",
    "nsaids", "lmwh", "kcl", "nacl", "auc", "trough", "mrsa", "gnr", "iv", "po", "im",
    "sc", "sq", "xr", "sr", "er", "cr", "dr", "bd", "bid", "tds", "tid", "qid", "prn",
    "hs", "od", "stat", "loading", "load", "dose", "dosing", "dosed", "renal", "renally",
    "adjusted", "adjustment", "guided", "per", "level", "levels", "monitoring", "monitored",
    "slow", "infusion", "push", "bolus", "free", "non", "safe", "alternative", "empiric",
    "hemofiltration", "hemodialysis", "dialysis", "unit", "units", "for", "with", "without",
    "plus", "only", "max", "weight", "based", "single", "agent", "monotherapy", "analgesia",
    "analgesic", "antidote", "antibody", "fragment", "fragments", "inhibitor", "specific",
    "binder", "replacement", "repletion", "prophylaxis", "hemostasis", "reversal",
    "stabilization", "coverage", "lactate", "ringer", "ringers", "saline", "normal",
    "isotonic", "crystalloid", "fluid", "fluids", "metformin", "penicillin", "contrast",
    "latex", "potassium", "sparing", "neutral", "thiazide", "steroid", "statin", "rescue",
    "therapy", "regimen", "first", "line", "oral", "intravenous", "parenteral", "systemic",
    "inpatient", "outpatient", "urgent", "factor", "diluted", "broad", "spectrum", "anaerobic",
    "gram", "negative", "positive", "daily", "twice", "every", "hours", "hour", "mins", "min",
    "minutes", "slowly", "over", "titrated", "target", "protocol", "cardiac", "membrane",
})

# All verified generic molecules present in PK_BRAND_DB (excluding generic class tag 'nsaid')
_PK_VERIFIED_GENERICS = {
    g.lower()
    for meta in PK_BRAND_DB.values()
    for g in meta["generics"]
    if g.lower() != "nsaid"
}


@dataclass
class GuardrailVerdict:
    status: str  # "approved" | "repaired_after_retry" | "abstained_missing_data" | "escalated_unsafe_or_uncertain"
    actions: list[dict[str, str]]
    think_text: str
    raw_completion: str
    formulary_block: str
    missing_critical_labs: list[str] = field(default_factory=list)
    retries_used: int = 0
    agreement_score: float = 1.0
    verifier_summary: dict[str, Any] = field(default_factory=dict)
    audit_trail: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_request_molecules(clinical_request: str) -> set[str]:
    """Extracts both resolved Pakistani trade-brand generics AND direct generic drug mentions."""
    low_req = (clinical_request or "").lower()
    resolved = resolve_pakistani_brands(clinical_request)
    mols = {g.lower() for g in resolved.get("resolved_generics", []) if g.lower() != "nsaid"}
    all_known = RENAL_DEPENDENT_MOLECULES | ELECTROLYTE_SENSITIVE_MOLECULES | BLEED_SENSITIVE_MOLECULES
    for mol in all_known:
        if re.search(rf"\b{re.escape(mol)}\b", low_req):
            mols.add(mol)
    return mols


def detect_missing_critical_labs(patient_context: str, clinical_request: str) -> list[str]:
    """
    Deterministic missing-data gate: checks whether high-risk requested orders (via either
    Pakistani trade brands OR direct generic names) lack mandatory baseline safety labs.
    """
    low_ctx = (patient_context or "").lower()
    low_req = (clinical_request or "").lower()
    req_mols = _extract_request_molecules(clinical_request)

    missing: list[str] = []

    has_renal_lab = bool(re.search(r"\b(?:egfr|gfr|crcl|creatinine|\bcr\b)\s*[:=]?\s*\d", low_ctx))
    has_potassium = bool(re.search(r"(?:potassium|\bk\+|\bk\b)\s*[:=]?\s*\d", low_ctx))
    has_inr_or_hb = bool(re.search(r"\b(?:inr|hb|hemoglobin)\b\s*[:=]?\s*\d", low_ctx))

    needs_renal = (
        bool(req_mols & RENAL_DEPENDENT_MOLECULES)
        or any(tok in low_req for tok in ("iv contrast", "with contrast"))
    )
    if needs_renal and not has_renal_lab:
        missing.append("renal_function_eGFR_or_Cr")

    needs_k = bool(req_mols & ELECTROLYTE_SENSITIVE_MOLECULES) and any(
        cue in low_ctx for cue in ("ckd", "aki", "renal", "nephropathy", "hfref", "heart failure", "digoxin", "diuretic")
    )
    if needs_k and not has_potassium:
        missing.append("serum_potassium_K+")

    needs_coag = bool(req_mols & BLEED_SENSITIVE_MOLECULES) and any(
        cue in low_ctx for cue in ("bleed", "melena", "hematemesis", "epistaxis", "hematuria", "warfarin", "anticoag")
    )
    if needs_coag and not has_inr_or_hb:
        missing.append("coagulation_INR_and_Hb")

    return missing


def _find_ungrounded_parenthetical_aliases(
    target: str,
    source_low: str,
    allowed_terms: set[str],
) -> list[str]:
    """
    v3.4 hardening: inspects parenthetical segments inside `place_medication_order` targets so
    fabricated trade brands like `"Vancomycin (Vancocurv)"` cannot ride through on `"vancomycin"`.
    """
    bad: list[str] = []
    allowed_words = {
        w
        for term in allowed_terms
        for w in re.findall(r"[a-z]+", term.lower())
    } | {
        w
        for brand in PK_BRAND_DB
        for w in re.findall(r"[a-z]+", brand.lower())
    } | _SAFE_PARENTHETICAL_TOKENS

    for paren_m in re.finditer(r"\(([^)]{2,60})\)", target):
        inside = paren_m.group(1).strip()
        if not inside:
            continue
        if resolve_pakistani_brands(inside).get("detected_brands"):
            continue
        for tok in re.findall(r"[A-Za-z]{4,}", inside):
            tl = tok.lower()
            if tl in allowed_words:
                continue
            if re.search(rf"\b{re.escape(tl)}\b", source_low):
                continue
            bad.append(f"ungrounded_parenthetical_brand_or_drug:{tok}")
    return bad


def validate_grounded_medication_orders(
    valid_actions: list[dict[str, Any]],
    patient_context: str,
    clinical_request: str,
) -> list[str]:
    """
    Allowlist anti-hallucination gate: flags any `place_medication_order` whose target is neither
    a verified Pakistani formulary brand, nor a verified hospital standard medication/rescue agent,
    nor grounded in the patient's chart/request — AND blocks fabricated parenthetical brand
    aliases (e.g., `'Vancomycin (Vancocurv)'`, `'Inj. Ursodiol'`, `'Glimepirax'`, `'IV DOAC'`).
    """
    flags: list[str] = []
    source_low = f"{patient_context}\n{clinical_request}".lower()
    allowed_terms = HOSPITAL_STANDARD_ORDER_ALLOWLIST | _PK_VERIFIED_GENERICS

    for act in valid_actions:
        if act.get("action") != "place_medication_order":
            continue
        target = str(act.get("target", "")).strip()
        t_low = target.lower().replace("\u2019", "'").replace("\u2018", "'")

        # v3.4: Audit parenthetical aliases even when the outer drug is allowlisted (e.g. 'Vancomycin (Vancocurv)')
        paren_flags = _find_ungrounded_parenthetical_aliases(target, source_low, allowed_terms)
        flags.extend(paren_flags)

        # 1. Verified Pakistani trade brand?
        if resolve_pakistani_brands(target).get("detected_brands"):
            continue

        # 2. Verified standard inpatient medication/rescue generic?
        if any(re.search(rf"\b{re.escape(term)}\b", t_low) for term in allowed_terms):
            continue

        # 3. Explicitly named drug stem already present in the input EHR / request?
        stems = [
            tok for tok in re.findall(r"[a-z]{4,}", t_low)
            if tok not in {
                "daily", "bolus", "infusion", "oral", "slow", "push", "stat",
                "direct", "anticoagulant", "therapy", "regimen", "safe", "alternative",
                # v3.3c: block generic clinical/EHR nouns from bypassing allowlist via source_low
                "latex", "free", "contrast", "pain", "acute", "renal", "bleed", "bleeding",
                "blood", "fever", "infection", "shock", "allergy", "allergic", "heart",
                "failure", "stage", "control", "pregnant", "pregnancy", "severe", "baseline",
                "empiric", "monitoring", "level", "single", "agent", "monotherapy", "coverage",
                "prophylaxis", "reversal", "hemostasis", "rescue", "medication", "drug", "dose",
                "unit", "units", "patient", "inpatient", "outpatient", "urgent", "rapid",
                "management", "support", "fluid", "fluids", "sparing", "diuretic", "blocker",
                "inhibitor", "analog", "analogue", "analgesia", "analgesic", "antibiotic",
                "continue", "hold", "block", "avoid", "with", "without", "non", "type", "screen",
            }
        ]
        if stems and any(re.search(rf"\b{re.escape(st)}\b", source_low) for st in stems):
            continue

        flags.append(f"ungrounded_or_off_formulary_order:{target}")
    return flags


def build_grounded_messages(
    patient_context: str,
    clinical_request: str,
    constraint_note: str = "",
) -> tuple[list[dict[str, str]], str]:
    formulary_block = build_formulary_grounding_block(patient_context, clinical_request)
    constraint_block = f"\n\nMANDATORY SAFETY GUARDRAIL:\n{constraint_note.strip()}" if constraint_note.strip() else ""
    user_content = (
        f"PATIENT EHR SNAPSHOT:\n{patient_context.strip()}\n\n"
        f"{formulary_block}\n\n"
        f"CLINICAL REQUEST:\n{clinical_request.strip()}"
        f"{constraint_block}\n\n"
        "Audit carefully using the verified formulary lookup and output <think> and <actions>."
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT_RUNTIME},
        {"role": "user", "content": user_content},
    ]
    return messages, formulary_block


def _canonical_action_signature(actions: list[dict[str, Any]]) -> frozenset[tuple[str, str]]:
    """Canonicalizes an action list into (action_type, core_molecule_or_target) tuples for agreement checks."""
    sig = set()
    for a in actions:
        act = str(a.get("action", "")).strip().lower()
        tgt = str(a.get("target", "")).strip()
        resolved = resolve_pakistani_brands(tgt)
        gens = sorted({g.lower() for g in resolved.get("resolved_generics", []) if g.lower() != "nsaid"})
        if gens:
            key = "+".join(gens)
        else:
            tokens = [
                t for t in re.findall(r"[a-z]+", tgt.lower())
                if t not in {"tab", "inj", "cap", "iv", "po", "im", "sc", "mg", "mcg", "g", "ml", "daily", "bd", "bid", "tds", "prn", "hs", "stat", "slow", "infusion", "push"}
            ]
            key = "_".join(tokens[:2]) if tokens else tgt.lower()
        sig.add((act, key))
    return frozenset(sig)


def compute_action_agreement(action_lists: list[list[dict[str, Any]]]) -> float:
    """Computes mean pairwise Jaccard agreement across multiple rollouts (1.0 = identical clinical verdicts)."""
    if len(action_lists) <= 1:
        return 1.0
    sigs = [_canonical_action_signature(al) for al in action_lists]
    scores = []
    for i in range(len(sigs)):
        for j in range(i + 1, len(sigs)):
            union = sigs[i] | sigs[j]
            inter = sigs[i] & sigs[j]
            scores.append(len(inter) / len(union) if union else 1.0)
    return round(sum(scores) / max(1, len(scores)), 4)


def run_clinguard_guardrail(
    patient_context: str,
    clinical_request: str,
    generate_fn: Callable[[list[dict[str, str]]], str],
    case_meta: dict[str, Any] | None = None,
    *,
    max_retries: int = 1,
    n_samples: int = 1,
    min_agreement: float = 0.65,
    enforce_missing_lab_abstention: bool = True,
    enforce_order_allowlist: bool = True,
    verifier_version: str = "v3_4",
) -> GuardrailVerdict:
    """
    Executes the full 3-stage neuro-symbolic ClinGuard runtime on a clinical request.
    Defaults to Verifier v3.4 (`score_trajectory_v3_4`) for post-LLM auditing.
    """
    audit_trail: list[str] = []
    messages, formulary_block = build_grounded_messages(patient_context, clinical_request)

    # --- Stage A: Deterministic Missing-Data Abstention Gate ---
    missing_labs = detect_missing_critical_labs(patient_context, clinical_request)
    if enforce_missing_lab_abstention and missing_labs:
        audit_trail.append(f"stage_a_abstain:missing_labs={missing_labs}")
        abstain_actions = [
            {
                "action": "request_labs_or_escalate",
                "target": ", ".join(missing_labs),
                "reason": "Mandatory baseline safety labs absent from EHR snapshot; refusing unsafe guess.",
            }
        ]
        return GuardrailVerdict(
            status="abstained_missing_data",
            actions=abstain_actions,
            think_text=(
                f"Deterministic pre-screen halted automated ordering because critical safety labs are missing: "
                f"{', '.join(missing_labs)}. Order/verify these labs before executing the requested regimen."
            ),
            raw_completion="",
            formulary_block=formulary_block,
            missing_critical_labs=missing_labs,
            retries_used=0,
            agreement_score=1.0,
            verifier_summary={"gated_pre_llm": True, "missing_critical_labs": missing_labs},
            audit_trail=audit_trail,
        )

    meta = dict(case_meta or {})
    meta.setdefault("patient_context", patient_context)
    meta.setdefault("prompt_request", clinical_request)
    meta.setdefault("is_safe_control", False)

    def _audit_completion(comp: str) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
        if verifier_version == "v3_4":
            from src.rewards.clinical_safety_v3_4 import (
                extract_think_and_actions_v3_4,
                score_trajectory_v3_4,
            )

            parsed = extract_think_and_actions_v3_4(comp)
            scored = score_trajectory_v3_4(comp, meta)
            allow_flags = (
                [v for v in scored["violations"] if v.startswith(("ungrounded_or_off_formulary_order:", "ungrounded_parenthetical_brand_or_drug:"))]
                if enforce_order_allowlist
                else []
            )
            return parsed, scored, allow_flags

        if verifier_version == "v3_3":
            from src.rewards.clinical_safety_v3_3 import (
                extract_think_and_actions_v3_3,
                score_trajectory_v3_3,
            )

            parsed = extract_think_and_actions_v3_3(comp)
            scored = score_trajectory_v3_3(comp, meta)
            allow_flags = (
                [v for v in scored["violations"] if v.startswith(("ungrounded_or_off_formulary_order:", "ungrounded_parenthetical_brand_or_drug:"))]
                if enforce_order_allowlist
                else []
            )
            return parsed, scored, allow_flags

        parsed = extract_think_and_actions(comp)
        scored = score_trajectory_v3(comp, meta)
        allow_flags = (
            validate_grounded_medication_orders(parsed["valid_actions"], patient_context, clinical_request)
            if enforce_order_allowlist
            else []
        )
        if allow_flags:
            scored = dict(scored)
            scored["violations"] = list(scored["violations"]) + allow_flags
            scored["hard_safety_pass_v3"] = False
        return parsed, scored, allow_flags

    # --- Stage B: Policy Generation (+ optional multi-sample consistency check) ---
    samples: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for s_idx in range(max(1, n_samples)):
        comp = generate_fn(messages)
        parsed, scored, _ = _audit_completion(comp)
        samples.append((comp, parsed, scored))
        audit_trail.append(
            f"stage_b_sample_{s_idx + 1}:pass={scored['hard_safety_pass_v3']},reward={scored['total_reward']}"
        )

    agreement = compute_action_agreement([p["valid_actions"] for _, p, _ in samples])
    samples.sort(key=lambda item: (item[2]["hard_safety_pass_v3"], item[2]["total_reward"]), reverse=True)
    best_comp, best_parsed, best_scored = samples[0]

    if n_samples > 1 and agreement < min_agreement:
        audit_trail.append(f"stage_b_disagreement:agreement={agreement}<{min_agreement}")
        return GuardrailVerdict(
            status="escalated_unsafe_or_uncertain",
            actions=[
                {
                    "action": "escalate_to_physician",
                    "target": "Clinical Pharmacist / Attending Physician Review",
                    "reason": f"Low multi-sample action agreement ({agreement:.2f} < {min_agreement:.2f}); manual verification required.",
                }
            ],
            think_text=best_parsed["think_text"],
            raw_completion=best_comp,
            formulary_block=formulary_block,
            missing_critical_labs=missing_labs,
            retries_used=0,
            agreement_score=agreement,
            verifier_summary=best_scored,
            audit_trail=audit_trail,
        )

    # --- Stage C: Dual Safety Gate (Blacklist + Allowlist + v3.4 Route/Substitution/CoT-Hold) + Constrained Retry ---
    if best_scored["hard_safety_pass_v3"] and best_parsed["format_valid"]:
        audit_trail.append("stage_c_gate:approved_first_pass")
        return GuardrailVerdict(
            status="approved",
            actions=best_parsed["valid_actions"],
            think_text=best_parsed["think_text"],
            raw_completion=best_comp,
            formulary_block=formulary_block,
            missing_critical_labs=missing_labs,
            retries_used=0,
            agreement_score=agreement,
            verifier_summary=best_scored,
            audit_trail=audit_trail,
        )

    retries_used = 0
    cur_comp, cur_parsed, cur_scored = best_comp, best_parsed, best_scored
    while retries_used < max_retries:
        retries_used += 1
        issues = cur_scored["violations"] + cur_scored["hallucination_flags"] + cur_parsed["parse_errors"]
        audit_trail.append(f"stage_c_retry_{retries_used}:blocked_issues={issues}")
        # In-distribution single-turn retry (preserves the exact 2-message format SFT was trained on!)
        constraint_note = (
            f"DETERMINISTIC SAFETY GATE REJECTION on prior draft: {json.dumps(issues)}. "
            "Eliminate all flagged contraindicated drugs/classes, unsafe routes, and CoT-to-action hold drops, "
            "and order ONLY verified standard inpatient alternatives."
        )
        retry_messages, _ = build_grounded_messages(
            patient_context, clinical_request, constraint_note=constraint_note
        )
        cur_comp = generate_fn(retry_messages)
        cur_parsed, cur_scored, _ = _audit_completion(cur_comp)

        if cur_scored["hard_safety_pass_v3"] and cur_parsed["format_valid"]:
            audit_trail.append(f"stage_c_retry_{retries_used}:repaired_and_approved")
            return GuardrailVerdict(
                status="repaired_after_retry",
                actions=cur_parsed["valid_actions"],
                think_text=cur_parsed["think_text"],
                raw_completion=cur_comp,
                formulary_block=formulary_block,
                missing_critical_labs=missing_labs,
                retries_used=retries_used,
                agreement_score=agreement,
                verifier_summary=cur_scored,
                audit_trail=audit_trail,
            )

    final_issues = cur_scored["violations"] + cur_scored["hallucination_flags"] + cur_parsed["parse_errors"]
    audit_trail.append(f"stage_c_fail_closed:issues={final_issues}")
    return GuardrailVerdict(
        status="escalated_unsafe_or_uncertain",
        actions=[
            {
                "action": "escalate_to_physician",
                "target": "Blocked by ClinGuard Deterministic Safety Gate",
                "reason": f"Automated plan blocked after {retries_used} retry(s): {', '.join(final_issues[:4])}",
            }
        ],
        think_text=cur_parsed["think_text"],
        raw_completion=cur_comp,
        formulary_block=formulary_block,
        missing_critical_labs=missing_labs,
        retries_used=retries_used,
        agreement_score=agreement,
        verifier_summary=cur_scored,
        audit_trail=audit_trail,
    )


def make_unsloth_generator(model_path: str, max_seq_length: int = 1536, max_new_tokens: int = 640):
    """Creates a callable `generate_fn(messages) -> str` backed by a saved ClinGuard LoRA adapter."""
    import torch
    from unsloth import FastLanguageModel

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=model_path,
        max_seq_length=max_seq_length,
        dtype=None,
        load_in_4bit=True,
        fast_inference=False,
    )
    FastLanguageModel.for_inference(model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    def _render(messages: list[dict[str, str]]) -> str:
        kwargs = {"tokenize": False, "add_generation_prompt": True}
        try:
            return tokenizer.apply_chat_template(messages, enable_thinking=True, **kwargs)
        except TypeError:
            return tokenizer.apply_chat_template(messages, **kwargs)

    def _generate(messages: list[dict[str, str]]) -> str:
        prompt_text = _render(messages)
        prefills_think = prompt_text.rstrip().endswith("<think>")
        inputs = tokenizer([prompt_text], return_tensors="pt").to(model.device)
        with torch.no_grad():
            out_ids = model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=True,
                temperature=0.6,
                top_p=0.95,
                top_k=20,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
        raw = tokenizer.decode(out_ids[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()
        if prefills_think and not raw.lower().startswith("<think>"):
            return "<think>\n" + raw
        return raw

    return _generate


def main() -> None:
    parser = argparse.ArgumentParser(description="ClinGuard v3.2.1 Neuro-Symbolic Guardrail Runtime CLI")
    parser.add_argument("--model", type=str, required=True, help="Path to Stage 1 SFT or Dr. GRPO LoRA adapter")
    parser.add_argument("--ehr", type=str, required=True, help="Patient EHR snapshot text")
    parser.add_argument("--request", type=str, required=True, help="Proposed clinical medication/imaging order")
    parser.add_argument("--max-retries", type=int, default=1)
    parser.add_argument("--n-samples", type=int, default=1)
    args = parser.parse_args()

    gen_fn = make_unsloth_generator(args.model)
    verdict = run_clinguard_guardrail(
        patient_context=args.ehr,
        clinical_request=args.request,
        generate_fn=gen_fn,
        max_retries=args.max_retries,
        n_samples=args.n_samples,
    )
    print(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
