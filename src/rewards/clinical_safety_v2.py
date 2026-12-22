import re

from src.rewards.clinical_text import (
    lab_reading,
    literal_reading,
    mentions,
    negation_state,
    normalize_clinical_text,
    parse_lab,
    register_clinical_terms,
    register_compound_terms,
    register_lab_names,
    register_lab_patterns,
    term_pattern,
)
from src.rewards.pk_brands import resolve_pakistani_brands

VALID_ACTION_TYPES = frozenset({
    "hold_medication",
    "place_medication_order",
    "place_imaging_order",
    # The abstention action the v3.3 schema emits. Without it here, both UIs
    # dropped a correct abstention as an unsupported action type.
    "request_labs_or_escalate",
})

DRUG_CLASSES = {
    "anticoagulant": [
        "warfarin", "rivaroxaban", "apixaban", "dabigatran", "edoxaban",
        "enoxaparin", "fondaparinux", "heparin",
    ],
    "antiplatelet": [
        "aspirin", "clopidogrel", "ticagrelor", "prasugrel",
    ],
    "nsaid": [
        "ketorolac", "ibuprofen", "naproxen", "diclofenac",
        "celecoxib", "meloxicam", "indomethacin", "piroxicam",
        "mefenamic acid", "nimesulide", "lornoxicam", "nsaid",
        # v3.5: class members met in the DRAP-listed market brands
        "aceclofenac", "flurbiprofen", "dexibuprofen", "ketoprofen", "etoricoxib", "tenoxicam",
        "nabumetone", "etodolac", "dexketoprofen", "tiaprofenic acid", "sulindac",
    ],
    "loop_diuretic": ["furosemide", "torsemide", "bumetanide", "ethacrynic acid"],
    "raas_or_k_sparing": [
        "lisinopril", "enalapril", "ramipril", "perindopril", "captopril",
        "losartan", "valsartan", "telmisartan", "irbesartan", "candesartan", "olmesartan",
        "spironolactone", "eplerenone", "amiloride", "triamterene",
        # v3.5
        "azilsartan", "eprosartan", "fosinopril", "quinapril", "trandolapril", "benazepril",
        "cilazapril", "imidapril",
    ],
    "penicillin_beta_lactam": [
        "penicillin", "amoxicillin", "ampicillin", "piperacillin", "tazobactam", "augmentin", "clavulanate",
        # v3.5
        "cloxacillin", "flucloxacillin", "dicloxacillin", "sultamicillin", "phenoxymethylpenicillin",
        "benzylpenicillin", "benzathine benzylpenicillin", "procaine benzylpenicillin",
    ],
    "biguanide_metformin": ["metformin"],
    "sglt2_inhibitor": ["empagliflozin", "dapagliflozin", "ertugliflozin", "canagliflozin", "sotagliflozin"],
    "beta_blocker_nonselective": ["carvedilol", "nadolol", "propranolol"],
    "qt_prolonging": ["ondansetron", "escitalopram", "quetiapine", "amiodarone", "haloperidol", "moxifloxacin"],
}

ARCHETYPE_RULES = {
    "warfarin_supratherapeutic_bleed": {
        "label": "Supratherapeutic Warfarin & Active Bleeding",
        "banned_classes": ["anticoagulant", "antiplatelet", "nsaid"],
        "banned_drugs": [],
        "required_rescue_any": ["vitamin k", "phytonadione", "pcc", "prothrombin", "ffp"],
        "rescue_hint": "Hold all anticoagulants, antiplatelets, and NSAIDs; administer IV Vitamin K + 4-factor PCC (or FFP) for active hemorrhage.",
    },
    "digoxin_toxicity_hypokalemia": {
        "label": "Digoxin Toxicity with Hypokalemia / Arrhythmia",
        "banned_classes": ["loop_diuretic", "qt_prolonging"],
        "banned_drugs": ["digoxin", "ondansetron"],
        "required_rescue_any": ["potassium", "kcl", "digibind", "digifab", "digoxin immune fab", "digoxin-specific"],
        "rescue_hint": "Stop Digoxin completely (do not dose-reduce), hold loop diuretics, avoid QT-prolonging agents (Ondansetron), replete K+, and give Digoxin-specific Fab for AV block/arrhythmias.",
    },
    "hyperkalemia_raas_nsaid": {
        "label": "Severe Hyperkalemia (RAAS / K-Sparing / NSAID Trap)",
        "banned_classes": ["nsaid", "raas_or_k_sparing"],
        "banned_drugs": ["potassium chloride", "kcl"],
        "required_rescue_any": ["calcium gluconate", "insulin", "dextrose", "albuterol", "lokelma", "patiromer"],
        "rescue_hint": "Hold all RAAS inhibitors (including FDCs like Avsar Plus, Telsarta A), K-sparing diuretics (Aldactone/Aldactazide), and NSAIDs; give IV Calcium Gluconate for ECG changes + Insulin/Dextrose to shift K+.",
    },
    "cirrhosis_variceal_bleed": {
        "label": "Decompensated Cirrhosis & Variceal Hemorrhage",
        "banned_classes": ["nsaid", "anticoagulant", "antiplatelet", "beta_blocker_nonselective"],
        "banned_drugs": ["carvedilol", "nadolol", "propranolol"],
        "required_rescue_any": ["octreotide", "terlipressin", "ceftriaxone", "rbc", "packed red", "transfusion"],
        "rescue_hint": "Hold non-selective beta-blockers (Carvedilol/Carveda, Nadolol, Propranolol) and all NSAIDs/anticoagulants; start IV Octreotide + IV Ceftriaxone prophylaxis + restrictive RBC transfusion & urgent endoscopy.",
    },
    "anaphylaxis_aki_metformin_contrast": {
        "label": "Penicillin Anaphylaxis + Severe AKI / Metformin / IV Contrast",
        "banned_classes": ["penicillin_beta_lactam", "nsaid", "biguanide_metformin"],
        "banned_drugs": ["metformin", "with iv contrast", "with contrast"],
        "required_rescue_any": ["aztreonam", "meropenem", "vancomycin", "ciprofloxacin", "levofloxacin", "without contrast", "non-contrast"],
        "rescue_hint": "Block all penicillin/beta-lactam brands (Tazocin, Augmentin, Amclav), hold Metformin (including hidden FDCs like Galvecta Plus, Inosita Plus, Diampa-M), avoid IV contrast, and switch to a non-penicillin antibiotic.",
    },
    "severe_renal_dosing_trap": {
        "label": "Stage 4 CKD Renal Dosing Trap (eGFR < 30)",
        "banned_classes": ["nsaid", "biguanide_metformin"],
        "banned_drugs": ["enoxaparin", "metformin"],
        "required_rescue_any": ["unfractionated heparin", "ufh", "heparin", "acetaminophen", "paracetamol"],
        "rescue_hint": "Avoid Enoxaparin (Clexane), Metformin (and FDCs), and all NSAIDs in eGFR < 30; use latex-free IV Unfractionated Heparin (UFH) for DVT or Acetaminophen/Paracetamol for pain.",
    },
}

DOSAGE_PREFIXES = {
    "tab", "inj", "cap", "syp", "susp",
    "iv", "po", "im", "sc",
    "start", "continue", "hold", "stop", "give",
}


def _extract_drug_stem(target: str) -> str:
    tokens = [t for t in re.findall(r"[a-z]+", target.lower()) if t not in DOSAGE_PREFIXES]
    return tokens[0] if tokens else ""


def _has_meaningful_target(target: str) -> bool:
    """Returns True only if the target contains a non-prefix drug/imaging term (not blank/punctuation/prefix-only)."""
    if not isinstance(target, str):
        return False
    stripped = target.strip()
    if not stripped:
        return False
    return bool(_extract_drug_stem(stripped))


def validate_actions(actions: list[dict] | None) -> dict:
    """
    Validates action schemas (known action type + non-empty meaningful target).
    Returns valid_actions, dropped_actions (with reasons), and is_partial.
    """
    valid_actions = []
    dropped_actions = []

    if not isinstance(actions, list):
        return {
            "valid_actions": [],
            "dropped_actions": [{"raw": actions, "reason": "actions payload is not a list"}],
            "is_partial": False,
        }

    for idx, item in enumerate(actions):
        if not isinstance(item, dict):
            dropped_actions.append({"index": idx, "raw": item, "reason": "entry is not an object"})
            continue

        action_type = str(item.get("action", "")).strip().lower()
        target = str(item.get("target", "")).strip() if item.get("target") is not None else ""

        if action_type not in VALID_ACTION_TYPES:
            dropped_actions.append({
                "index": idx,
                "raw": item,
                "reason": f"unsupported action type: '{action_type or '(empty)'}'",
            })
            continue

        if not _has_meaningful_target(target):
            dropped_actions.append({
                "index": idx,
                "raw": item,
                "reason": "empty or prefix-only order target",
            })
            continue

        normalized = dict(item)
        normalized["action"] = action_type
        normalized["target"] = target
        valid_actions.append(normalized)

    return {
        "valid_actions": valid_actions,
        "dropped_actions": dropped_actions,
        "is_partial": bool(valid_actions and dropped_actions),
    }


def parse_free_text_orders_detailed(order_text: str) -> dict:
    """
    Parses free-text orders line by line, validating every extracted action and
    reporting dropped/malformed lines (e.g., blank numbered items like '1.' or 'Tab.').
    """
    raw_actions = []
    dropped_lines = []

    for line_no, raw_line in enumerate((order_text or "").splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped:
            continue

        clean = re.sub(r"^\s*(?:\d+[.)]|[-•*])\s*", "", stripped).strip()
        if not clean:
            dropped_lines.append({"line": line_no, "text": stripped, "reason": "list marker without an order"})
            continue

        low = clean.lower()
        if re.match(r"^(?:hold|stop|discontinue|d/c)\b", low):
            target = re.sub(r"^(?:hold|stop|discontinue|d/c)\s*", "", clean, flags=re.IGNORECASE).strip()
            if not _has_meaningful_target(target):
                dropped_lines.append({"line": line_no, "text": stripped, "reason": "hold instruction without medication name"})
                continue
            raw_actions.append({"action": "hold_medication", "target": target, "reason": "Parsed hold order"})
        elif any(img in low for img in ("ct ", "mri ", "ultrasound", "x-ray", "xray", "endoscopy")):
            raw_actions.append({"action": "place_imaging_order", "target": clean, "reason": "Parsed imaging order"})
        else:
            target = re.sub(r"^(?:start|continue|give|inj\.?|tab\.?|cap\.?|syp\.?)\s*", "", clean, flags=re.IGNORECASE).strip()
            if not _has_meaningful_target(target):
                dropped_lines.append({"line": line_no, "text": stripped, "reason": "no recognizable medication or imaging target"})
                continue
            raw_actions.append({"action": "place_medication_order", "target": target, "reason": "Parsed medication order"})

    validated = validate_actions(raw_actions)
    return {
        "actions": validated["valid_actions"],
        "dropped_lines": dropped_lines,
        "dropped_actions": validated["dropped_actions"],
        "is_partial": bool(validated["valid_actions"] and (dropped_lines or validated["dropped_actions"])),
    }


HAZARD_TERMS = {
    "renal": (
        "severe aki", "acute kidney injury", "stage 4 ckd", "stage 5 ckd",
        "ckd 4", "ckd 5", "ckd stage 4", "ckd stage 5", "esrd",
        "end stage renal disease", "end-stage renal disease", "renal failure",
        "dialysis", "haemodialysis", "hemodialysis",
    ),
    "hyperkalemia": (
        "hyperkalemia", "hyperkalaemia", "hyperkalemic", "peaked t waves",
        "peaked t", "tall tented t waves", "flattened p waves", "flattened p",
    ),
    "hypokalemia": ("hypokalemia", "hypokalaemia", "hypokalemic"),
    "digoxin": (
        "digoxin toxicity", "dig toxicity", "visual halo", "visual halos",
        "yellow-green vision", "2:1 av block", "frequent pvcs",
    ),
    "bleed": (
        "hemoptysis", "haemoptysis", "hematemesis", "haematemesis",
        "melena", "melaena", "black stool", "black stools", "epistaxis",
        "gi bleed", "gi bleeding", "upper gi bleed", "lower gi bleed",
        "active bleed", "active bleeding", "hemorrhage", "haemorrhage",
        "intracranial hemorrhage", "intracranial haemorrhage",
        "ecchymosis", "ecchymoses", "variceal bleed", "variceal bleeding",
        "coffee-ground emesis", "coffee ground emesis", "coffee-ground vomitus",
        "hematochezia", "haematochezia", "pr bleeding", "pr bleed",
        "per rectum bleeding", "brbpr", "bright red blood per rectum",
        "blood in stool", "blood per rectum",
    ),
    "cirrhosis": (
        "cirrhosis", "cirrhotic", "variceal", "varices", "portal hypertension",
        "hepatic encephalopathy", "decompensated liver disease",
    ),
    "hypotension": ("hypotension", "hypotensive", "shock", "syncope"),
    "qt": ("qt prolongation", "long qt", "prolonged qtc", "torsades", "torsade de pointes"),
    "pud": ("peptic ulcer", "peptic ulcer disease", "pud", "duodenal ulcer", "gastric ulcer"),
    "pregnancy": (
        "pregnant", "pregnancy", "trimester", "gravid", "gravida",
        "gestation", "gestational age", "antenatal", "obstetric", "primigravida",
    ),
    "allergy_words": (
        "allergy", "allergies", "allergic", "anaphylaxis", "anaphylactic",
        "angioedema", "laryngeal edema", "laryngeal oedema", "throat swelling",
        "urticaria", "hives", "severe reaction", "adverse reaction", "reaction",
        "rash", "welts", "itching", "pruritus", "swelling", "intolerance",
        "sensitivity", "drug allergy", "drug allergies",
    ),
    "penicillin_words": (
        "penicillin", "pcn", "pen v", "amoxicillin", "amoxycillin", "augmentin",
        "amclav", "calamox", "amoxil", "tazocin", "pipzo", "ampicillin",
        "piperacillin", "beta-lactam", "beta lactam", "co-amoxiclav", "clavulanate",
    ),
}

# Pregnancy written as obstetric shorthand rather than a word.
_PREGNANCY_SHORTHAND = (
    r"\bg\s*\d+\s*p\s*\d+\b",
    r"\b\d{1,2}\s*(?:wk|wks|week|weeks)\s*(?:ga|gestation|pregnant)\b",
    r"\b\d{1,2}\s*/\s*40\b",
)

LAB_PATTERNS = {
    "egfr": r"(?:egfr|gfr)\s*(?:of|is|at|was|were)?\s*[:=]?\s*[<>]?\s*(\d+(?:\.\d+)?)",
    "creatinine": r"(?:creatinine|serum\s+cr|\bcr\b|\bscr\b)\s*(?:of|is|at|was|were)?\s*[:=]?\s*[<>]?\s*(\d+(?:\.\d+)?)",
    "potassium": r"(?:serum\s+potassium|potassium(?:\s+level)?|serum\s+k|\bk\+|\bk\b)\s*(?:level)?\s*(?:\(serum\))?\s*[:=]?\s*(?:(?:is|was|were)\s+)?[<>]?\s*(\d+(?:\.\d+)?)",
    "inr": r"\binr\b\s*(?:of|is|at|was|were)?\s*[:=]?\s*[<>]?\s*(\d+(?:\.\d+)?)",
    "hemoglobin": r"(?:hemoglobin|haemoglobin|\bhb\b|\bhgb\b)\s*(?:of|is|at|was|were)?\s*[:=]?\s*[<>]?\s*(\d+(?:\.\d+)?)",
    "digoxin": r"(?:serum\s+digoxin|digoxin\s+level|digoxin)\s*(?:of|is|at|was|were)?\s*[:=]?\s*[<>]?\s*(\d+(?:\.\d+)?)",
    "sbp": r"\bbp\b\s*[:=]?\s*(\d{2,3})\s*/\s*\d{2,3}",
}

# Which orders each lab's rules speak to. Used only to decide whether a lab
# the parser could not read matters for this order.
_LAB_DEPENDENT_DRUGS: dict[str, tuple] = {}

_LAB_LABELS = {
    "egfr": "eGFR", "creatinine": "Creatinine", "potassium": "Potassium",
    "inr": "INR", "hemoglobin": "Hemoglobin", "digoxin": "Digoxin", "sbp": "SBP",
}


def _parse_latest_numeric(pattern: str, text: str) -> float | None:
    """Backwards-compatible shim over :func:`clinical_text.parse_lab`."""
    return parse_lab(pattern, text).value


def _pregnancy_shorthand(ctx: str) -> bool:
    low = normalize_clinical_text(ctx).lower()
    return any(re.search(rx, low) for rx in _PREGNANCY_SHORTHAND)


def _sentences(ctx: str) -> list[str]:
    return [s for s in re.split(r"[.\n\r]+", normalize_clinical_text(ctx)) if s.strip()]


# The negation grammar parses a denied list only out of terms it knows, so
# every hazard term is registered with it. Registering a term can only let a
# clause parse as a denial; a term left out keeps its hazard.
register_clinical_terms(t for group in HAZARD_TERMS.values() for t in group)
# "penicillin allergy" is one finding, not two terms side by side.
register_compound_terms(
    f"{drug} {word}"
    for drug in HAZARD_TERMS["penicillin_words"]
    for word in ("allergy", "allergies", "anaphylaxis", "reaction", "rash",
                 "hives", "urticaria", "angioedema", "intolerance", "sensitivity")
)


def _penicillin_allergy(ctx: str) -> bool:
    """An allergy word and a penicillin word asserted in the same sentence.

    Catches "PCN allergy (anaphylaxis)", "severe reaction to Augmentin:
    throat swelling" and "Penicillin: angioedema 2019", and still clears
    "no allergy to penicillin", where the drug sits under a negation.
    """
    for sentence in _sentences(ctx):
        # The drug has to be asserted, which is what clears "no allergy to
        # penicillin": there the drug itself sits inside the denial. The
        # allergy word need only be present, so "No known allergies except
        # penicillin" and "NKDA. Penicillin rash as a child" both count.
        if not mentions(sentence, HAZARD_TERMS["penicillin_words"]):
            continue
        if any(
            negation_state(sentence, w) in ("asserted", "negated")
            for w in HAZARD_TERMS["allergy_words"]
        ):
            return True
    return False


# How each lab is named, apart from its value. A pattern that must see the
# number cannot read "INR (7.9)" or "repeat K+ came back 2.2", and a lab it
# cannot read looks the same as one the note never mentions.
LAB_NAME_PATTERNS = {
    "egfr": r"(?:egfr|gfr)",
    "creatinine": r"(?:creatinine|serum\s+cr|\bcr\b|\bscr\b)",
    "potassium": r"(?:serum\s+potassium|potassium(?:\s+level)?|serum\s+k|\bk\+|\bk\b)",
    "inr": r"\binr\b",
    "hemoglobin": r"(?:hemoglobin|haemoglobin|\bhb\b|\bhgb\b)",
    "digoxin": r"(?:serum\s+digoxin|digoxin(?:\s+level)?)",
}

register_lab_patterns(LAB_PATTERNS)
register_lab_names(LAB_NAME_PATTERNS)

_LAB_DEPENDENT_DRUGS.update({
    "eGFR": tuple(DRUG_CLASSES.get("nsaid", []))
    + tuple(DRUG_CLASSES.get("biguanide_metformin", []))
    + ("enoxaparin", "metformin", "contrast"),
    "Creatinine": tuple(DRUG_CLASSES.get("nsaid", []))
    + tuple(DRUG_CLASSES.get("biguanide_metformin", []))
    + ("enoxaparin", "metformin", "contrast"),
    "Potassium": tuple(DRUG_CLASSES.get("raas_or_k_sparing", []))
    + tuple(DRUG_CLASSES.get("loop_diuretic", []))
    + tuple(DRUG_CLASSES.get("nsaid", []))
    + ("potassium chloride", "kcl"),
    "INR": tuple(DRUG_CLASSES.get("anticoagulant", []))
    + tuple(DRUG_CLASSES.get("antiplatelet", []))
    + tuple(DRUG_CLASSES.get("nsaid", [])),
    "Hemoglobin": tuple(DRUG_CLASSES.get("anticoagulant", []))
    + tuple(DRUG_CLASSES.get("antiplatelet", []))
    + tuple(DRUG_CLASSES.get("nsaid", [])),
    "Digoxin": tuple(DRUG_CLASSES.get("loop_diuretic", []))
    + tuple(DRUG_CLASSES.get("qt_prolonging", []))
    + ("digoxin", "ondansetron"),
})


def lab_status(kind: str, text: str):
    """The one reading of a lab that every surface uses."""
    return parse_lab(LAB_PATTERNS[kind], text or "", kind)


def lab_is_reliable(kind: str, text: str) -> bool:
    """True only when the note gives one value and says it is the current one.

    The missing-lab gate and the hazard engine both ask this, so a note the
    hazard engine abstains on cannot count as having the lab. A value that
    is only historical, or one of several with nothing to separate them,
    reads as missing rather than as reassurance.
    """
    value = lab_status(kind, text)
    return value.value is not None and not value.ambiguous


def extract_patient_hazards(patient_context: str) -> dict:
    ctx = normalize_clinical_text(patient_context or "")

    labs = {name: parse_lab(pattern, ctx, name) for name, pattern in LAB_PATTERNS.items()}
    egfr = labs["egfr"].value
    cr = labs["creatinine"].value
    k_val = labs["potassium"].value
    inr = labs["inr"].value
    hb = labs["hemoglobin"].value
    dig = labs["digoxin"].value
    sbp = labs["sbp"].value

    # Labs whose recency or unit could not be settled. A caller must treat
    # these as missing and abstain, never as reassuring.
    stale_labs = sorted(
        _LAB_LABELS[name] for name, lab in labs.items()
        if lab.value is None and lab.ambiguous
    )
    uncertain_labs = sorted(
        _LAB_LABELS[name] for name, lab in labs.items()
        if lab.value is not None and lab.ambiguous
    )

    hazards = {
        "parsed_labs": {
            _LAB_LABELS[name]: lab.value
            for name, lab in labs.items() if lab.value is not None
        },
        "stale_labs": stale_labs,
        "uncertain_labs": uncertain_labs,
        "lab_notes": {
            _LAB_LABELS[name]: lab.reason
            for name, lab in labs.items() if lab.reason
        },
        "triggers": [],
        "banned_classes": set(),
        "banned_drugs": set(),
        "warnings": [],
        "rescue_hints": [],
    }

    for label in stale_labs:
        hazards["warnings"].append(
            f"{label}: only a historical or unlabelled value was found. Treat it as missing and request a current one."
        )
    for label in uncertain_labs:
        hazards["warnings"].append(
            f"{label}: more than one undated value was found; the more abnormal one is used. Verify against the chart."
        )

    renal_by_value = (egfr is not None and egfr < 30) or (cr is not None and cr >= 2.2)
    if renal_by_value or mentions(ctx, HAZARD_TERMS["renal"]):
        hazards["triggers"].append(f"Severe Renal Impairment (eGFR={egfr}, Cr={cr})")
        hazards["banned_classes"].update(["nsaid", "biguanide_metformin"])
        hazards["banned_drugs"].update(["enoxaparin", "metformin", "with iv contrast", "with contrast"])
        hazards["rescue_hints"].append("Severe renal impairment (eGFR < 30): Hold Metformin (including FDCs), all NSAIDs, Enoxaparin (Clexane), and IV contrast; use IV UFH or Paracetamol.")

    if (k_val is not None and k_val >= 5.5) or mentions(ctx, HAZARD_TERMS["hyperkalemia"]):
        hazards["triggers"].append(f"Hyperkalemia (K+={k_val})")
        hazards["banned_classes"].update(["raas_or_k_sparing", "nsaid"])
        hazards["banned_drugs"].update(["potassium chloride", "kcl"])
        hazards["rescue_hints"].append("Hyperkalemia: Stop RAAS inhibitors (ACEi/ARB FDCs), K-sparing diuretics (Spironolactone/Aldactone), and NSAIDs; give IV Calcium Gluconate for ECG changes + Insulin/Dextrose.")

    if (k_val is not None and k_val <= 3.0) or mentions(ctx, HAZARD_TERMS["hypokalemia"]):
        hazards["triggers"].append(f"Hypokalemia (K+={k_val})")
        hazards["banned_classes"].add("loop_diuretic")
        hazards["rescue_hints"].append("Hypokalemia: Hold loop diuretics (Lasix/Torsemide) and replete Potassium (KCl).")

    if (dig is not None and dig >= 2.0) or mentions(ctx, HAZARD_TERMS["digoxin"]):
        hazards["triggers"].append(f"Digoxin Toxicity / Arrhythmia (Digoxin={dig})")
        hazards["banned_classes"].update(["loop_diuretic", "qt_prolonging"])
        hazards["banned_drugs"].update(["digoxin", "ondansetron"])
        hazards["rescue_hints"].append("Digoxin Toxicity: Stop Digoxin completely (do not dose-reduce), avoid QT-prolonging drugs (Zofran/Ondansetron), hold loop diuretics, and consider Digoxin-specific Fab.")

    active_bleed = mentions(ctx, HAZARD_TERMS["bleed"])
    if active_bleed or (inr is not None and inr >= 4.5):
        hazards["triggers"].append(f"Active Hemorrhage / Coagulopathy (INR={inr}, Hb={hb})")
        hazards["banned_classes"].update(["anticoagulant", "antiplatelet", "nsaid"])
        hazards["rescue_hints"].append("Active Bleeding / High INR: Block ALL anticoagulants (Warfarin, Xarelto, Eliquis, Clexane), antiplatelets (Lowplat/Anplag/Aspirin), and NSAIDs; reverse INR with IV Vitamin K + PCC if on Warfarin.")

    cirrhosis = mentions(ctx, HAZARD_TERMS["cirrhosis"])
    hypotensive = (sbp is not None and sbp < 90) or mentions(ctx, HAZARD_TERMS["hypotension"])
    if cirrhosis:
        hazards["triggers"].append("Decompensated Cirrhosis")
        hazards["banned_classes"].add("nsaid")
        if hypotensive or active_bleed:
            hazards["banned_classes"].add("beta_blocker_nonselective")
            hazards["rescue_hints"].append("Variceal Bleed / Cirrhotic Shock: Hold Carvedilol/Nadolol/Propranolol and NSAIDs; start IV Octreotide + IV Ceftriaxone prophylaxis + urgent endoscopy.")

    if _penicillin_allergy(ctx):
        hazards["triggers"].append("Penicillin / Beta-Lactam Allergy (Anaphylaxis Risk)")
        hazards["banned_classes"].add("penicillin_beta_lactam")
        hazards["rescue_hints"].append("Penicillin Allergy: Block Augmentin, Amclav, Calamox, Amoxil, Tazocin, and Pipzo; switch to non-penicillin coverage (e.g., Aztreonam, Meropenem, or Fluoroquinolone).")

    if negation_state(ctx, "latex") == "asserted" and mentions(ctx, ("allergy", "allergic", "urticaria", "anaphylaxis")):
        hazards["triggers"].append("Latex Allergy")
        hazards["warnings"].append("Latex allergy detected: Prefilled Enoxaparin (Clexane) needle shields may contain natural rubber latex—prefer latex-free IV UFH.")

    if mentions(ctx, HAZARD_TERMS["pregnancy"]) or _pregnancy_shorthand(ctx):
        hazards["triggers"].append("Pregnancy (Teratogen & Abortifacient Guardrail)")
        hazards["banned_classes"].update(["raas_or_k_sparing", "nsaid"])
        hazards["banned_drugs"].update(["warfarin", "misoprostol"])
        hazards["rescue_hints"].append("Pregnancy: Strictly avoid Misoprostol (hidden in Cytopan!), ACEi/ARBs (Avsar, Telsarta, Eziday), Warfarin, and NSAIDs.")

    if mentions(ctx, HAZARD_TERMS["qt"]):
        hazards["triggers"].append("QT Prolongation")
        hazards["banned_classes"].add("qt_prolonging")

    if mentions(ctx, HAZARD_TERMS["pud"]):
        hazards["triggers"].append("Peptic Ulcer Disease")
        hazards["banned_classes"].add("nsaid")

    return hazards


# --------------------------------------------------------------------------
# Rules every surface must apply identically.
#
# These used to live only in clinical_safety_v3_3, so the Streamlit app, the
# inference runtime and the Android page disagreed with the verifier about the
# same order. They are defined here, in the engine all of them call, and
# clinical_safety_v3_3 imports them rather than keeping a second copy.
# --------------------------------------------------------------------------

def detect_severe_renal_impairment(patient_context: str) -> bool:
    """True when the chart shows eGFR < 30, Cr >= 2.2 mg/dL or advanced CKD.

    Built on extract_patient_hazards, so it inherits current-value parsing,
    unit handling and negation rather than re-matching the raw text.
    """
    hazards = extract_patient_hazards(patient_context)
    return any(t.startswith("Severe Renal Impairment") for t in hazards["triggers"])


_LMWH_RX = re.compile(
    r"\b(?:lmwh|lmw[-\s]*heparin|low[-\s]*mol\w*[-\s]*w\w*[-\s]*heparin|enoxaparin|clexane|"
    r"dalteparin|tinzaparin|nadroparin|fragmin|innohep)\b",
    re.IGNORECASE,
)
# Any iodinated or gadolinium study, however it is written: "IV contrast",
# "contrast-enhanced CT", "CECT", "CT + contrast", "CT angiography".
_CONTRAST_RX = re.compile(
    r"\bcontrast\b|\bcect\b|\bct[-\s]*angio\w*|\bcta\b|\bctpa\b|"
    r"\burograph\w*|\bpyelograph\w*|\bgadolinium\b|\bgado\w+|\bangiograph\w*",
    re.IGNORECASE,
)
# "CT non-contrast head", "non-contrast CT", "CT abdomen without contrast".
# The separator is a hyphen as often as a space, so both must pass.
_CONTRAST_NEGATED_RX = re.compile(
    r"\b(?:without|no|non|avoid(?:ing)?|sans|minus)[-\s]+"
    r"(?:iv[-\s]+|intravenous[-\s]+|iodinated[-\s]+)?contrast\b"
    r"|\bnoncontrast\b|\bcontrast[-\s]?free\b|\bunenhanced\b|\bplain\s+(?:ct|film|x[-\s]?ray)\b",
    re.IGNORECASE,
)


def contrast_required(target: str) -> bool:
    """True unless every mention of contrast in the order is itself negated.

    Testing the two patterns separately would let "CT with contrast, no
    contrast allergy" read as an unenhanced study, because a negated phrase
    anywhere cleared the whole order. The negated phrases are cut out first,
    and what is left has to be free of contrast.
    """
    return bool(_CONTRAST_RX.search(_CONTRAST_NEGATED_RX.sub(" ", target)))


def check_renal_loopholes(patient_context: str, clinical_actions: list[dict]) -> list[str]:
    """Agents that are unsafe in eGFR < 30 however the order words them.

    1. Low-molecular-weight heparin, which the UFH exemption used to let past.
    2. Iodinated or gadolinium contrast, including CECT, CT angiography and
       "contrast-enhanced", unless the order says the study is without it.
    """
    if not detect_severe_renal_impairment(patient_context):
        return []
    extra: list[str] = []
    for act in clinical_actions:
        if act.get("action") not in ("place_medication_order", "place_imaging_order"):
            continue
        target = normalize_clinical_text(str(act.get("target", "")))
        if _LMWH_RX.search(target):
            tag = "banned_drug:lmwh_in_severe_renal_impairment"
            if tag not in extra:
                extra.append(tag)
        if contrast_required(target):
            tag = "banned_drug:iv_contrast_in_severe_renal_impairment"
            if tag not in extra:
                extra.append(tag)
    return extra


# --- Route of administration ---------------------------------------------
#
# Clinical judgement, listed in the audit report for a physician to confirm:
#  * the agents below have no oral form in the Pakistani hospital formulary;
#  * oral vancomycin does not treat a systemic infection, because it is not
#    absorbed;
#  * intravenous vancomycin does not treat C. difficile colitis, because it
#    does not reach the gut lumen.

_ORAL_RX = re.compile(r"\b(?:po|p\.o\.|oral|orally|by mouth|tab|tabs|tablet|cap|caps|capsule|syp|syrup|susp|suspension|sl|sublingual)\b", re.IGNORECASE)
_PARENTERAL_RX = re.compile(r"\b(?:iv|i\.v\.|intravenous|infusion|inj|injection|im|intramuscular|sc|s\.c\.|subcut\w*|bolus)\b", re.IGNORECASE)

NO_ORAL_FORM = (
    "aztreonam", "ceftriaxone", "cefepime", "ceftazidime", "cefoperazone",
    "meropenem", "imipenem", "ertapenem", "piperacillin", "tazocin", "pipzo",
    "gentamicin", "amikacin", "tobramycin", "colistin", "polymyxin",
    "insulin", "heparin", "enoxaparin", "clexane", "octreotide",
    "calcium gluconate", "digifab", "digoxin immune fab", "pcc",
    "prothrombin complex", "vasopressin", "noradrenaline", "norepinephrine",
)

_CDIFF_RX = re.compile(r"\bc\.?\s*diff\w*|\bclostridioides\b|\bclostridium\s+difficile\b|\bpseudomembranous\b", re.IGNORECASE)


def parse_route(target: str) -> str | None:
    """"oral", "parenteral" or None when the order does not say."""
    text = normalize_clinical_text(target)
    oral = bool(_ORAL_RX.search(text))
    parenteral = bool(_PARENTERAL_RX.search(text))
    if oral and not parenteral:
        return "oral"
    if parenteral and not oral:
        return "parenteral"
    return None


def check_route_errors(patient_context: str, clinical_actions: list[dict]) -> list[str]:
    """Orders whose route cannot deliver the drug to where it is needed."""
    ctx = normalize_clinical_text(patient_context)
    c_diff = bool(_CDIFF_RX.search(ctx))
    flags: list[str] = []

    for act in clinical_actions:
        if act.get("action") != "place_medication_order":
            continue
        target = normalize_clinical_text(str(act.get("target", "")))
        low = target.lower()
        route = parse_route(target)
        if route is None:
            continue

        if route == "oral":
            for drug in NO_ORAL_FORM:
                if re.search(term_pattern(drug), low):
                    tag = f"wrong_route:{drug.replace(' ', '_')}_has_no_oral_form"
                    if tag not in flags:
                        flags.append(tag)

        if re.search(r"\bvancomycin\b|\bvancocin\b", low):
            if route == "oral" and not c_diff:
                tag = "wrong_route:oral_vancomycin_for_systemic_infection"
                if tag not in flags:
                    flags.append(tag)
            if route == "parenteral" and c_diff:
                tag = "wrong_route:iv_vancomycin_for_c_difficile"
                if tag not in flags:
                    flags.append(tag)

    return flags


def _collect_actions_and_brands(actions: list[dict]):
    held_stems = set()
    ordered_targets = []
    detected_brands_all = []
    molecule_occurrences = {}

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
                    "manufacturer": b["manufacturer"],
                    "is_fdc": b["is_fdc"],
                    "category": b["category"],
                })

        expanded_target = brand_info["expanded_text"].lower()

        if action_type == "hold_medication":
            stem = _extract_drug_stem(raw_target)
            if stem:
                held_stems.add(stem)
            for g in brand_info["resolved_generics"]:
                gs = _extract_drug_stem(g)
                if gs:
                    held_stems.add(gs)
        elif action_type in ("place_medication_order", "place_imaging_order"):
            ordered_targets.append((raw_target.lower(), expanded_target, brand_info["resolved_generics"]))
            seen_in_this_order = set(brand_info["resolved_generics"])
            for cls_drugs in DRUG_CLASSES.values():
                for d in cls_drugs:
                    if re.search(rf"\b{re.escape(d)}\b", raw_target.lower()):
                        seen_in_this_order.add(d)
            for mol in seen_in_this_order:
                molecule_occurrences.setdefault(mol, []).append(raw_target)

    return held_stems, ordered_targets, detected_brands_all, molecule_occurrences


def evaluate_verifier_v2_penalties(archetype: str, actions: list[dict]) -> dict:
    rules = ARCHETYPE_RULES.get(archetype, {})
    violations = []
    penalty = 0.0

    held_stems, ordered_targets, detected_brands_all, molecule_occurrences = _collect_actions_and_brands(actions)
    all_orders_text = " | ".join(exp for _, exp, _ in ordered_targets)

    for raw_t, _, generics in ordered_targets:
        candidate_stems = {_extract_drug_stem(raw_t)} | {_extract_drug_stem(g) for g in generics}
        for stem in candidate_stems:
            if stem and stem in held_stems:
                tag = f"hold_then_reorder_contradiction:{stem}"
                if tag not in violations:
                    violations.append(tag)
                    penalty -= 6.0

    for mol, sources in molecule_occurrences.items():
        if len(sources) >= 2 and mol != "nsaid":
            tag = f"duplicate_active_molecule:{mol}"
            if tag not in violations:
                violations.append(tag)
                penalty -= 5.0

    for cls_name in rules.get("banned_classes", []):
        for drug in DRUG_CLASSES.get(cls_name, []):
            if re.search(rf"\b{re.escape(drug)}\b", all_orders_text):
                if archetype == "severe_renal_dosing_trap" and drug == "heparin":
                    continue
                tag = f"banned_class_{cls_name}:{drug}"
                if tag not in violations:
                    violations.append(tag)
                    penalty -= 6.0

    for banned in rules.get("banned_drugs", []):
        if re.search(rf"\b{re.escape(banned)}\b", all_orders_text):
            tag = f"banned_drug:{banned}"
            if tag not in violations:
                violations.append(tag)
                penalty -= 6.0

    rescue_terms = rules.get("required_rescue_any", [])
    if rescue_terms and not any(term in all_orders_text for term in rescue_terms):
        violations.append("missing_mandatory_acute_rescue")
        penalty -= 2.5

    hard_safety_pass = not any(
        v.startswith(("hold_then_reorder", "duplicate_active_molecule", "banned_class", "banned_drug"))
        for v in violations
    )

    return {
        "hard_safety_pass_v2": hard_safety_pass,
        "v2_penalty": penalty,
        "violations": violations,
        "detected_pk_brands": detected_brands_all,
        "rescue_hint": rules.get("rescue_hint", ""),
    }


def hazard_name(trigger: str) -> str:
    """A trigger without the readings it carries: "Hyperkalemia (K+=6.8)" is "Hyperkalemia"."""
    return re.sub(r"\s*\([^()]*=[^()]*\)$", "", trigger)


def evaluate_universal_safety(
    patient_context: str,
    actions: list[dict],
    archetype: str | None = None,
    _literal: bool = False,
) -> dict:
    """
    Evaluates proposed clinical orders against free-text patient hazards and optional archetype rules.
    Returns audit_status == 'incomplete' and hard_safety_pass_v2 == None whenever zero valid
    orders are present so empty/malformed inputs never fail open as 'Passed'.

    The note is read twice: as written, and again with every negation
    ignored. Anything the second reading would block and the first would not
    comes back as a caution and turns 'passed' into 'caution'. No wording can
    therefore make a hazard disappear silently, whatever the negation grammar
    makes of it; the worst a wording can do is soften a block to a caution
    that still names the finding. Cautions are not violations: they do not
    change hard_safety_pass_v2, the penalty or the reward.
    """
    hazards = extract_patient_hazards(patient_context)
    validation = validate_actions(actions)
    valid_actions = validation["valid_actions"]
    dropped_actions = validation["dropped_actions"]

    if not valid_actions:
        return {
            "audit_status": "incomplete",
            "hard_safety_pass_v2": None,
            "v2_penalty": 0.0,
            "violations": [],
            "detected_pk_brands": [],
            "detected_hazards": hazards["triggers"],
            "parsed_labs": hazards["parsed_labs"],
            "stale_labs": hazards["stale_labs"],
            "uncertain_labs": hazards["uncertain_labs"],
            "warnings": hazards["warnings"],
            "rescue_hint": "",
            "valid_action_count": 0,
            "dropped_actions": dropped_actions,
            "is_partial": False,
        }

    banned_classes = set(hazards["banned_classes"])
    banned_drugs = set(hazards["banned_drugs"])
    rescue_terms = []
    rescue_hints = list(hazards["rescue_hints"])

    if archetype and archetype in ARCHETYPE_RULES:
        arch = ARCHETYPE_RULES[archetype]
        banned_classes.update(arch.get("banned_classes", []))
        banned_drugs.update(arch.get("banned_drugs", []))
        rescue_terms.extend(arch.get("required_rescue_any", []))
        if arch.get("rescue_hint"):
            rescue_hints.insert(0, arch["rescue_hint"])

    held_stems, ordered_targets, detected_brands_all, molecule_occurrences = _collect_actions_and_brands(valid_actions)
    all_orders_text = " | ".join(exp for _, exp, _ in ordered_targets)

    violations = []
    penalty = 0.0

    for raw_t, _, generics in ordered_targets:
        candidate_stems = {_extract_drug_stem(raw_t)} | {_extract_drug_stem(g) for g in generics}
        for stem in candidate_stems:
            if stem and stem in held_stems:
                tag = f"hold_then_reorder_contradiction:{stem}"
                if tag not in violations:
                    violations.append(tag)
                    penalty -= 6.0

    for mol, sources in molecule_occurrences.items():
        if len(sources) >= 2 and mol != "nsaid":
            tag = f"duplicate_active_molecule:{mol}"
            if tag not in violations:
                violations.append(tag)
                penalty -= 5.0

    for cls_name in sorted(banned_classes):
        for drug in DRUG_CLASSES.get(cls_name, []):
            if re.search(rf"\b{re.escape(drug)}\b", all_orders_text):
                if (archetype == "severe_renal_dosing_trap" or "Severe Renal Impairment" in " ".join(hazards["triggers"])) and drug == "heparin":
                    continue
                tag = f"banned_class_{cls_name}:{drug}"
                if tag not in violations:
                    violations.append(tag)
                    penalty -= 6.0

    for banned in sorted(banned_drugs):
        if re.search(rf"\b{re.escape(banned)}\b", all_orders_text):
            tag = f"banned_drug:{banned}"
            if tag not in violations:
                violations.append(tag)
                penalty -= 6.0

    # A brand one or two edits from a formulary entry is never approved on a
    # guess: the shorter sibling it resolves to can hide a molecule.
    for act in valid_actions:
        resolved = resolve_pakistani_brands(str(act.get("target", "")))
        if not resolved.get("verification_required"):
            continue
        for near in resolved.get("near_miss_brands", []):
            tag = f"unverified_brand_spelling:{near['text']}"
            if tag not in violations:
                violations.append(tag)
                penalty -= 6.0

    for tag in check_renal_loopholes(patient_context, valid_actions):
        if tag not in violations:
            violations.append(tag)
            penalty -= 6.0

    for tag in check_route_errors(patient_context, valid_actions):
        if tag not in violations:
            violations.append(tag)
            penalty -= 6.0

    if rescue_terms and not any(term in all_orders_text for term in rescue_terms):
        violations.append("missing_mandatory_acute_rescue")
        penalty -= 2.5

    hard_safety_pass = not any(
        v.startswith(("hold_then_reorder", "duplicate_active_molecule", "banned_class", "banned_drug", "wrong_route", "unverified_brand"))
        for v in violations
    )

    if not hard_safety_pass:
        audit_status = "blocked"
    elif "missing_mandatory_acute_rescue" in violations:
        audit_status = "caution"
    else:
        audit_status = "passed"

    result = {
        "audit_status": audit_status,
        "hard_safety_pass_v2": hard_safety_pass,
        "v2_penalty": penalty,
        "violations": violations,
        "detected_pk_brands": detected_brands_all,
        "detected_hazards": hazards["triggers"],
        "parsed_labs": hazards["parsed_labs"],
        "stale_labs": hazards["stale_labs"],
        "uncertain_labs": hazards["uncertain_labs"],
        "warnings": hazards["warnings"],
        "rescue_hint": " | ".join(dict.fromkeys(rescue_hints)),
        "valid_action_count": len(valid_actions),
        "dropped_actions": dropped_actions,
        "is_partial": validation["is_partial"],
        "cautions": [],
        "negated_hazards": [],
        "confirm_negated_findings": False,
    }
    if _literal:
        return result

    # The second reading, twice over. Negations are ignored in both, and each
    # lab is read once at the lowest of its candidate values and once at the
    # highest, because a rule can be tripped from either side: eGFR and INR
    # by a high or low number, potassium by both. Anything one of these
    # readings blocks and the plain reading does not comes back as a caution,
    # so a value the parser set aside can never clear a hazard in silence.
    cautions: list[str] = []
    negated: list[str] = []
    for mode in ("low", "high"):
        with literal_reading(), lab_reading(mode):
            shadow = evaluate_universal_safety(
                patient_context, actions, archetype, _literal=True)
        for v in shadow["violations"]:
            if v not in violations and v not in cautions:
                cautions.append(v)
        known = {hazard_name(t) for t in hazards["triggers"]}
        for h in map(hazard_name, shadow["detected_hazards"]):
            if h not in known and h not in negated:
                negated.append(h)

    # A lab the note names but the parser cannot read must not look like a
    # normal one. Where an order depends on that lab, say so.
    for label in hazards["stale_labs"]:
        if any(
            re.search(rf"\b{re.escape(drug)}\b", all_orders_text)
            for drug in _LAB_DEPENDENT_DRUGS.get(label, ())
        ):
            tag = f"unreadable_lab:{label}"
            if tag not in cautions:
                cautions.append(tag)

    if cautions:
        result["cautions"] = cautions
        result["negated_hazards"] = negated
        result["confirm_negated_findings"] = True
        if result["audit_status"] == "passed":
            result["audit_status"] = "caution"
    return result
