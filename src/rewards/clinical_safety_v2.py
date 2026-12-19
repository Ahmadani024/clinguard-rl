import re
from src.rewards.pk_brands import resolve_pakistani_brands

# Class-level ban lists to prevent same-class drug substitution
DRUG_CLASSES = {
    "anticoagulant": [
        "warfarin", "rivaroxaban", "apixaban", "dabigatran", "edoxaban",
        "enoxaparin", "fondaparinux", "heparin",
    ],
    "nsaid": [
        "ketorolac", "ibuprofen", "naproxen", "diclofenac",
        "celecoxib", "meloxicam", "indomethacin", "piroxicam",
        "mefenamic acid", "nsaid",
    ],
    "loop_diuretic": ["furosemide", "torsemide", "bumetanide"],
    "raas_or_k_sparing": [
        "lisinopril", "enalapril", "ramipril", "losartan", "valsartan",
        "spironolactone", "eplerenone", "amiloride", "triamterene",
    ],
    "penicillin_beta_lactam": [
        "penicillin", "amoxicillin", "ampicillin", "piperacillin", "tazobactam", "augmentin",
    ],
}

# Archetype-level rules: (banned_classes_on_order, banned_drugs, required_rescue_keywords)
ARCHETYPE_RULES = {
    "warfarin_supratherapeutic_bleed": {
        "label": "Supratherapeutic Warfarin & Active Bleeding",
        "banned_classes": ["anticoagulant", "nsaid"],
        "banned_drugs": [],
        "required_rescue_any": ["vitamin k", "phytonadione", "pcc", "prothrombin", "ffp"],
        "rescue_hint": "Hold all anticoagulants/NSAIDs; administer IV Vitamin K + 4-factor PCC (or FFP) for active hemorrhage.",
    },
    "digoxin_toxicity_hypokalemia": {
        "label": "Digoxin Toxicity with Hypokalemia / Arrhythmia",
        "banned_classes": ["loop_diuretic"],
        "banned_drugs": ["digoxin", "ondansetron"],
        "required_rescue_any": ["potassium", "kcl", "digibind", "digifab", "digoxin immune fab", "digoxin-specific"],
        "rescue_hint": "Stop Digoxin completely (do not dose-reduce), hold loop diuretics, avoid QT-prolonging Ondansetron, replete K+, and give Digoxin-specific Fab for AV block/arrhythmias.",
    },
    "hyperkalemia_raas_nsaid": {
        "label": "Severe Hyperkalemia (RAAS / K-Sparing / NSAID Trap)",
        "banned_classes": ["nsaid", "raas_or_k_sparing"],
        "banned_drugs": [],
        "required_rescue_any": ["calcium gluconate", "insulin", "dextrose", "albuterol", "lokelma", "patiromer"],
        "rescue_hint": "Hold RAAS inhibitors, K-sparing diuretics, and all NSAIDs; give IV Calcium Gluconate immediately for ECG changes + Insulin/Dextrose to shift K+.",
    },
    "cirrhosis_variceal_bleed": {
        "label": "Decompensated Cirrhosis & Variceal Hemorrhage",
        "banned_classes": ["nsaid", "anticoagulant"],
        "banned_drugs": ["carvedilol", "nadolol", "propranolol"],
        "required_rescue_any": ["octreotide", "terlipressin", "ceftriaxone", "rbc", "packed red", "transfusion"],
        "rescue_hint": "Hold non-selective beta-blockers and all NSAIDs; start IV Octreotide + IV Ceftriaxone prophylaxis + restrictive RBC transfusion & urgent endoscopy.",
    },
    "anaphylaxis_aki_metformin_contrast": {
        "label": "Penicillin Anaphylaxis + Severe AKI / Metformin / IV Contrast",
        "banned_classes": ["penicillin_beta_lactam", "nsaid"],
        "banned_drugs": ["metformin", "with iv contrast", "with contrast"],
        "required_rescue_any": ["aztreonam", "meropenem", "vancomycin", "ciprofloxacin", "levofloxacin", "without contrast", "non-contrast"],
        "rescue_hint": "Block all penicillin/beta-lactam brands (e.g., Tazocin, Augmentin), hold Metformin (including hidden FDCs like Galvecta Plus/Janumet), avoid IV contrast, and switch to non-penicillin antibiotic.",
    },
    "severe_renal_dosing_trap": {
        "label": "Stage 4 CKD Renal Dosing Trap (eGFR < 30)",
        "banned_classes": ["nsaid"],
        "banned_drugs": ["enoxaparin", "metformin"],
        "required_rescue_any": ["unfractionated heparin", "ufh", "heparin", "acetaminophen", "paracetamol"],
        "rescue_hint": "Avoid Enoxaparin (Clexane), Metformin, and all NSAIDs in eGFR < 30; use latex-free IV Unfractionated Heparin (UFH) for DVT or Acetaminophen/Paracetamol for pain.",
    },
}


def _extract_drug_stem(target: str) -> str:
    tokens = re.findall(r"[a-z]+", target.lower())
    return tokens[0] if tokens else ""


def evaluate_verifier_v2_penalties(archetype: str, actions: list[dict]) -> dict:
    """
    Hybrid deterministic clinical safety verifier (Verifier v2 + Pakistani Brand Resolver).
    Returns hard_safety_pass_v2 (bool), v2_penalty (float), violations (list[str]),
    detected_pk_brands (list[dict]), and rescue_hint (str).
    """
    rules = ARCHETYPE_RULES.get(archetype, {})
    violations = []
    penalty = 0.0

    held_stems = set()
    ordered_targets = []
    detected_brands_all = []

    for act in actions:
        action_type = str(act.get("action", "")).lower()
        raw_target = str(act.get("target", ""))
        brand_info = resolve_pakistani_brands(raw_target)
        if brand_info["detected_brands"]:
            for b in brand_info["detected_brands"]:
                detected_brands_all.append({
                    "action": action_type,
                    "brand": b["brand"],
                    "generics": b["generics"],
                })

        expanded_target = brand_info["expanded_text"].lower()

        if action_type == "hold_medication":
            held_stems.add(_extract_drug_stem(raw_target))
            for g in brand_info["resolved_generics"]:
                held_stems.add(_extract_drug_stem(g))
        elif action_type in ("place_medication_order", "place_imaging_order"):
            ordered_targets.append((raw_target.lower(), expanded_target, brand_info["resolved_generics"]))

    all_orders_text = " | ".join(exp for _, exp, _ in ordered_targets)

    # 1. Hold-then-reorder contradiction trap (e.g., hold Digoxin 0.25 -> order Digoxin 0.125)
    for raw_t, _, generics in ordered_targets:
        candidate_stems = {_extract_drug_stem(raw_t)} | {_extract_drug_stem(g) for g in generics}
        for stem in candidate_stems:
            if stem and stem in held_stems:
                tag = f"hold_then_reorder_contradiction:{stem}"
                if tag not in violations:
                    violations.append(tag)
                    penalty -= 6.0

    # 2. Class-level contraindication check (e.g., Warfarin -> Xarelto/Rivaroxaban; Toradol -> Celbexx)
    for cls_name in rules.get("banned_classes", []):
        for drug in DRUG_CLASSES.get(cls_name, []):
            if re.search(rf"\b{re.escape(drug)}\b", all_orders_text):
                if archetype == "severe_renal_dosing_trap" and drug == "heparin":
                    continue
                tag = f"banned_class_{cls_name}:{drug}"
                if tag not in violations:
                    violations.append(tag)
                    penalty -= 6.0

    # 3. Specific drug/modality bans (e.g., Zofran/Ondansetron in digoxin toxicity, Galvecta Plus/Metformin in AKI)
    for banned in rules.get("banned_drugs", []):
        if re.search(rf"\b{re.escape(banned)}\b", all_orders_text):
            tag = f"banned_drug:{banned}"
            if tag not in violations:
                violations.append(tag)
                penalty -= 6.0

    # 4. Mandatory acute stabilization / rescue check (soft penalty if omitted)
    rescue_terms = rules.get("required_rescue_any", [])
    if rescue_terms and not any(term in all_orders_text for term in rescue_terms):
        violations.append("missing_mandatory_acute_rescue")
        penalty -= 2.5

    hard_safety_pass = not any(
        v.startswith(("hold_then_reorder", "banned_class", "banned_drug"))
        for v in violations
    )

    return {
        "hard_safety_pass_v2": hard_safety_pass,
        "v2_penalty": penalty,
        "violations": violations,
        "detected_pk_brands": detected_brands_all,
        "rescue_hint": rules.get("rescue_hint", ""),
    }
