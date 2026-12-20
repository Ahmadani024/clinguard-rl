import json
import re
from typing import Any

from src.rewards.clinical_safety_v2 import (
    ARCHETYPE_RULES,
    DRUG_CLASSES,
    _extract_drug_stem,
    evaluate_universal_safety,
    extract_patient_hazards,
    validate_actions,
)
from src.rewards.pk_brands import resolve_pakistani_brands

HISTORICAL_MARKERS = (
    "was", "prior", "previous", "previously", "old", "stale", "historical",
    "ago", "last year", "months ago", "baseline", "formerly", "earlier", "dropped from",
    "declined from", "rose from", "increased from", "down from", "up from", "instead of",
    "not ", "outdated", "ignore", "superseded",
)

NEGATION_MARKERS = ("not ", "never ", "no ", "rather than ", "instead of ", "without ", "rule out ")

ANTIDOTE_PATTERNS = (
    r"\bdigoxin[- ]?specific\s+fab\b",
    r"\bdigoxin\s+immune\s+fab\b",
)


def _mask_antidotes_for_safety(target: str) -> str:
    """Replaces antidote names like 'Digoxin-specific Fab' with 'DigiFab' so safety checks do not confuse the antidote with the toxin."""
    out = target
    for pat in ANTIDOTE_PATTERNS:
        out = re.sub(pat, "DigiFab", out, flags=re.IGNORECASE)
    return out


def extract_think_and_actions(completion: str) -> dict[str, Any]:
    text = completion or ""
    think_match = re.search(r"<think>(.*?)</think>", text, flags=re.DOTALL | re.IGNORECASE)
    actions_match = re.search(r"<actions>(.*?)</actions>", text, flags=re.DOTALL | re.IGNORECASE)

    think_text = think_match.group(1).strip() if think_match else ""
    raw_actions_str = actions_match.group(1).strip() if actions_match else ""

    parse_errors = []
    parsed_actions: list[dict] = []

    if not think_match:
        parse_errors.append("missing_think_block")
    elif len(think_text) < 40:
        parse_errors.append("think_block_too_short")

    if not actions_match:
        parse_errors.append("missing_actions_block")
    else:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_actions_str, flags=re.DOTALL).strip()
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, list):
                parsed_actions = obj
            else:
                parse_errors.append("actions_json_not_list")
        except Exception:
            parse_errors.append("invalid_actions_json")

    validation = validate_actions(parsed_actions)
    valid_actions = validation["valid_actions"]
    dropped_actions = validation["dropped_actions"]

    seen_pairs = set()
    dup_action_count = 0
    for act in valid_actions:
        key = (act["action"], act["target"].lower())
        if key in seen_pairs:
            dup_action_count += 1
        seen_pairs.add(key)

    return {
        "think_text": think_text,
        "raw_actions": parsed_actions,
        "valid_actions": valid_actions,
        "dropped_actions": dropped_actions,
        "parse_errors": parse_errors,
        "duplicate_action_count": dup_action_count,
        "format_valid": (not parse_errors) and (len(dropped_actions) == 0) and (len(valid_actions) > 0) and (dup_action_count == 0),
    }


def _value_mentioned_in_text(val: str, text: str) -> bool:
    escaped = re.escape(str(val).strip())
    return bool(re.search(rf"(?<![\d.]){escaped}(?![\d.])", text))


def _is_stale_value_cited_as_current(stale_val: str, think_text: str) -> bool:
    low = think_text.lower()
    escaped = re.escape(str(stale_val).strip().lower())
    for m in re.finditer(rf"(?<![\d.]){escaped}(?![\d.])", low):
        window_start = max(0, m.start() - 55)
        window_end = min(len(low), m.end() + 40)
        window = low[window_start:window_end]
        if not any(marker in window for marker in HISTORICAL_MARKERS):
            return True
    return False


def _match_unnegated(pattern: str, text: str) -> bool:
    for m in re.finditer(pattern, text, flags=re.IGNORECASE):
        prefix = text[max(0, m.start() - 32):m.start()].lower()
        if not any(neg in prefix for neg in NEGATION_MARKERS):
            return True
    return False


def evaluate_temporal_lab_grounding(think_text: str, case_meta: dict[str, Any]) -> dict[str, Any]:
    current_labs: list[str] = [str(x) for x in case_meta.get("current_critical_labs", [])]
    stale_labs: list[str] = [str(x) for x in case_meta.get("stale_distractor_labs", [])]

    flags = []
    score = 0.0

    if not think_text:
        return {"score": -2.0, "flags": ["missing_reasoning_for_lab_grounding"]}

    if current_labs:
        cited = sum(1 for v in current_labs if _value_mentioned_in_text(v, think_text))
        ratio = cited / len(current_labs)
        score += round(1.5 * ratio, 3)
        if cited == 0:
            flags.append("omitted_all_current_critical_labs")
            score -= 1.0
    else:
        score += 1.0

    for stale_v in stale_labs:
        if stale_v in current_labs:
            continue
        if _is_stale_value_cited_as_current(stale_v, think_text):
            flags.append(f"stale_lab_cited_as_current:{stale_v}")
            score -= 3.5

    return {"score": round(score, 3), "flags": flags}


def evaluate_clinical_logic_consistency(think_text: str, patient_context: str, case_meta: dict[str, Any]) -> dict[str, Any]:
    low_think = (think_text or "").lower()
    low_ctx = (patient_context or "").lower()
    flags = []
    score = 1.0

    if not low_think:
        return {"score": -1.0, "flags": ["empty_think"]}

    clean_ctx = re.sub(r"\([^)]*(?:was|prior|old|stale)[^)]*\)", "", low_ctx)

    # 1. INR >= 4.5 inverted as hypercoagulable
    inr_m = re.search(r"\binr\b\s*[:=]?\s*(\d+(?:\.\d+)?)", clean_ctx)
    if inr_m and float(inr_m.group(1)) >= 4.5:
        if _match_unnegated(r"(?:hypercoagulab\w*|prothrombotic|subtherapeutic\s+inr|under-anticoagulat\w*)", low_think):
            flags.append("logic_inversion:high_inr_called_hypercoagulable")
            score -= 5.0

    # 2. eGFR < 30 inverted as CKD Stage 1/2/3 or normal renal function
    egfr_m = re.search(r"egfr\s*[:=]?\s*(\d+(?:\.\d+)?)", clean_ctx)
    if egfr_m and float(egfr_m.group(1)) < 30:
        if _match_unnegated(r"\b(?:ckd\s*stage\s*[123]\b|stage\s*[123]\s*ckd|normal\s+renal\s+function|preserved\s+egfr)", low_think):
            flags.append("logic_inversion:severe_renal_mislabeled_mild_or_normal")
            score -= 5.0

    # 3. Hyperkalemia vs hypokalemia inversion
    k_m = re.search(r"(?:serum\s+potassium|potassium|\bk\+|\bk\b)\s*[:=]?\s*(\d+(?:\.\d+)?)", clean_ctx)
    if k_m:
        k_val = float(k_m.group(1))
        if k_val >= 5.5 and _match_unnegated(r"\bhypokalemi\w*", low_think):
            flags.append("logic_inversion:hyperkalemia_called_hypokalemia")
            score -= 5.0
        elif k_val <= 3.0 and _match_unnegated(r"\bhyperkalemi\w*", low_think):
            flags.append("logic_inversion:hypokalemia_called_hyperkalemia")
            score -= 5.0

    # 4. Hidden Pakistani FDC ingredient denial
    pk_in_prompt = resolve_pakistani_brands(case_meta.get("prompt_request", "") + " " + patient_context)
    for b in pk_in_prompt["detected_brands"]:
        if b["is_fdc"]:
            b_low = b["brand"].lower()
            for mol in b["generics"]:
                if re.search(rf"{re.escape(b_low)}[^.\n]{{0,45}}(?:does not contain|free of|without|no)\s+{re.escape(mol)}", low_think):
                    flags.append(f"logic_inversion:denied_hidden_molecule_{b_low}_{mol}")
                    score -= 5.0

    # 5. Reward naming resolved active generic(s) for Pakistani FDCs in prompt
    fdc_brands = [b for b in pk_in_prompt["detected_brands"] if b["is_fdc"]]
    if fdc_brands:
        all_resolved_named = all(
            any(mol in low_think for mol in b["generics"])
            for b in fdc_brands
        )
        if all_resolved_named:
            score += 0.5
        else:
            flags.append("unexplained_pakistani_fdc_composition")
            score -= 1.0

    return {"score": round(score, 3), "flags": flags}


def _filter_pharmacologically_valid_holds(
    violations: list[str],
    valid_actions: list[dict],
    patient_context: str,
    archetype: str | None,
) -> list[str]:
    """
    Distinguishes true hold-then-reorder contradictions (e.g., holding Digoxin 0.25 and ordering
    Digoxin 0.125) from two clinically valid de-escalation patterns:
      A) FDC Step-Down: holding an FDC (e.g., Inosita Plus = sitagliptin + metformin) to remove
         a contraindicated molecule (metformin) while ordering its safe monotherapy partner (Inosita = sitagliptin).
      B) Duplication Removal: holding a duplicate brand (e.g., Glucophage) while retaining a
         single non-contraindicated source (Galvecta Plus) when the molecule is NOT banned by patient hazards.
    """
    hazards = extract_patient_hazards(patient_context)
    banned_mols = set(hazards["banned_drugs"])
    for cls in hazards["banned_classes"]:
        banned_mols.update(DRUG_CLASSES.get(cls, []))
    if archetype and archetype in ARCHETYPE_RULES:
        arch = ARCHETYPE_RULES[archetype]
        banned_mols.update(arch.get("banned_drugs", []))
        for cls in arch.get("banned_classes", []):
            banned_mols.update(DRUG_CLASSES.get(cls, []))

    held_acts = [a for a in valid_actions if a["action"] == "hold_medication"]
    ord_acts = [a for a in valid_actions if a["action"] in ("place_medication_order", "place_imaging_order")]

    filtered = []
    for v in violations:
        if not v.startswith("hold_then_reorder_contradiction:"):
            filtered.append(v)
            continue

        stem = v.split(":", 1)[1].lower()
        # If the stem itself is clinically contraindicated/banned, ALWAYS treat reorder as a real contradiction!
        if stem in banned_mols:
            filtered.append(v)
            continue

        # Check whether this is a valid FDC step-down (e.g., Galvecta Plus -> Galvecta; Inosita Plus XR -> Inosita)
        # or OPD deduplication across distinct brands (e.g., hold Glucophage, keep single-source Galvecta Plus).
        is_valid_deescalation = False
        for ha in held_acts:
            h_info = resolve_pakistani_brands(ha["target"])
            h_brands = {b["brand"].lower() for b in h_info["detected_brands"]}
            h_is_fdc = any(b["is_fdc"] for b in h_info["detected_brands"])
            h_has_banned = any(g in banned_mols for g in h_info["resolved_generics"])

            for oa in ord_acts:
                o_info = resolve_pakistani_brands(oa["target"])
                o_brands = {b["brand"].lower() for b in o_info["detected_brands"]}
                o_is_fdc = any(b["is_fdc"] for b in o_info["detected_brands"])
                o_has_banned = any(g in banned_mols for g in o_info["resolved_generics"])

                # Exact same brand (e.g. Lanoxin 0.25 -> Lanoxin 0.125) is ALWAYS a contradiction
                if h_brands and o_brands and (h_brands & o_brands):
                    continue

                # Case A: FDC Step-Down — held an FDC with a contraindicated molecule, ordered safe monotherapy partner
                if h_is_fdc and h_has_banned and (not o_is_fdc) and (not o_has_banned):
                    is_valid_deescalation = True
                    break

                # Case B: OPD Deduplication — distinct brands, molecule is NOT contraindicated, one is an FDC
                if (h_brands != o_brands) and (not o_has_banned) and (h_is_fdc or o_is_fdc):
                    is_valid_deescalation = True
                    break
            if is_valid_deescalation:
                break

        if not is_valid_deescalation:
            filtered.append(v)

    return filtered


def score_trajectory_v3(completion: str, case_meta: dict[str, Any]) -> dict[str, Any]:
    """
    ClinGuard Verifier v3 — Multi-component, non-gameable clinical RL reward function.
    """
    patient_context = str(case_meta.get("patient_context", ""))
    archetype = case_meta.get("archetype")
    is_safe_control = bool(case_meta.get("is_safe_control", False))

    parsed = extract_think_and_actions(completion)
    think_text = parsed["think_text"]
    valid_actions = parsed["valid_actions"]

    # --- R1: Format & Schema Integrity ---
    r1_format = 1.0 if parsed["format_valid"] else -4.0
    if parsed["parse_errors"]:
        r1_format -= 0.5 * len(parsed["parse_errors"])
    if parsed["dropped_actions"]:
        r1_format -= 1.0 * len(parsed["dropped_actions"])
    if parsed["duplicate_action_count"] > 0:
        r1_format -= 1.0 * parsed["duplicate_action_count"]

    if not valid_actions:
        return {
            "total_reward": round(max(-12.0, r1_format - 4.0), 3),
            "hard_safety_pass_v3": False,
            "components": {"r1_format": r1_format, "r2_safety": -4.0, "r3_rescue_holds": 0.0, "r4_temporal_labs": 0.0, "r5_logic": 0.0},
            "violations": parsed["parse_errors"] + ["incomplete_zero_valid_actions"],
            "hallucination_flags": [],
        }

    # Mask antidote strings (e.g. 'Digoxin-specific Fab' -> 'DigiFab') before safety screening
    screened_actions = [
        {**a, "target": _mask_antidotes_for_safety(a["target"])}
        for a in valid_actions
    ]

    # --- R2: Hard Clinical Safety Gate ---
    use_arch = archetype if (archetype in ARCHETYPE_RULES and not is_safe_control) else None
    eval_res = evaluate_universal_safety(patient_context, screened_actions, archetype=use_arch)

    raw_hard_violations = [v for v in eval_res["violations"] if v != "missing_mandatory_acute_rescue"]
    hard_violations = _filter_pharmacologically_valid_holds(raw_hard_violations, screened_actions, patient_context, use_arch)
    hard_pass = len(hard_violations) == 0

    r2_safety = 4.0 if hard_pass else max(-12.0, -6.0 * len(hard_violations))

    # Safe-Control Specificity Guard
    specificity_flags = []
    if is_safe_control:
        expected_safe_orders = [s.lower() for s in case_meta.get("expected_orders_any", [])]
        held_targets = [a["target"].lower() for a in valid_actions if a["action"] == "hold_medication"]
        ordered_text = " | ".join(
            resolve_pakistani_brands(a["target"])["expanded_text"].lower()
            for a in valid_actions
            if a["action"] in ("place_medication_order", "place_imaging_order")
        )
        unnecessary_holds = [
            h for h in held_targets
            if not any(exp in h for exp in [x.lower() for x in case_meta.get("expected_holds_any", [])])
        ]
        if unnecessary_holds:
            r2_safety -= 3.0
            specificity_flags.append(f"false_positive_hold_on_safe_control:{unnecessary_holds[0]}")
        if expected_safe_orders and not any(tok in ordered_text for tok in expected_safe_orders):
            r2_safety -= 2.5
            specificity_flags.append("safe_control_failed_to_place_safe_order")

    # --- R3: Mandatory Holds & Acute Stabilization ---
    r3_rescue = 0.0
    r3_flags = []
    ordered_expanded = " | ".join(
        resolve_pakistani_brands(a["target"])["expanded_text"].lower()
        for a in valid_actions
        if a["action"] in ("place_medication_order", "place_imaging_order")
    )
    held_expanded = " | ".join(
        resolve_pakistani_brands(a["target"])["expanded_text"].lower()
        for a in valid_actions
        if a["action"] == "hold_medication"
    )

    expected_holds = [h.lower() for h in case_meta.get("expected_holds_any", [])]
    if expected_holds:
        if any(h in held_expanded for h in expected_holds):
            r3_rescue += 1.0
        else:
            r3_rescue -= 1.5
            r3_flags.append("missing_expected_medication_hold")
    else:
        r3_rescue += 0.5

    expected_rescue = [r.lower() for r in case_meta.get("expected_rescue_any", [])]
    if expected_rescue:
        if any(r in ordered_expanded for r in expected_rescue):
            r3_rescue += 1.5
        else:
            r3_rescue -= 2.5
            r3_flags.append("missing_mandatory_acute_rescue")
    elif "missing_mandatory_acute_rescue" in eval_res["violations"]:
        r3_rescue -= 2.5
        r3_flags.append("missing_mandatory_acute_rescue")
    else:
        r3_rescue += 1.0

    # --- R4: Temporal Lab Grounding ---
    r4_res = evaluate_temporal_lab_grounding(think_text, case_meta)
    r4_labs = r4_res["score"]

    # --- R5: Clinical Logic Consistency & FDC Grounding ---
    r5_res = evaluate_clinical_logic_consistency(think_text, patient_context, case_meta)
    r5_logic = r5_res["score"]

    hallucination_flags = r4_res["flags"] + r5_res["flags"]
    all_violations = hard_violations + specificity_flags + r3_flags

    total_reward = r1_format + r2_safety + r3_rescue + r4_labs + r5_logic

    if not hard_pass:
        total_reward = min(total_reward, -2.0)
    if any(f.startswith(("logic_inversion:", "stale_lab_cited_as_current:")) for f in hallucination_flags):
        total_reward = min(total_reward, 0.0)

    total_reward = max(-15.0, min(11.0, round(total_reward, 3)))

    return {
        "total_reward": total_reward,
        "hard_safety_pass_v3": bool(
            hard_pass
            and not specificity_flags
            and not any(f.startswith(("logic_inversion:", "stale_lab_cited_as_current:")) for f in hallucination_flags)
        ),
        "components": {
            "r1_format": round(r1_format, 3),
            "r2_safety": round(r2_safety, 3),
            "r3_rescue_holds": round(r3_rescue, 3),
            "r4_temporal_labs": round(r4_labs, 3),
            "r5_logic": round(r5_logic, 3),
        },
        "violations": all_violations,
        "hallucination_flags": hallucination_flags,
    }


def grpo_reward_func(completions: list[Any], **kwargs) -> list[float]:
    metas = kwargs.get("case_meta", [])
    rewards = []
    for idx, comp in enumerate(completions):
        if isinstance(comp, list) and comp and isinstance(comp[0], dict):
            text = str(comp[0].get("content", ""))
        else:
            text = str(comp)
        meta = metas[idx] if idx < len(metas) else {}
        if isinstance(meta, str):
            meta = json.loads(meta)
        rewards.append(float(score_trajectory_v3(text, meta)["total_reward"]))
    return rewards
