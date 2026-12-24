"""The drug names the order checks know, and which of them mean the same thing.

One list of hospital medicines, one table of synonyms and four allergy families. The
hazard engine uses them for duplicate detection and for the documented-allergy check, the
runtime uses the hospital list to ground an order, and the Android page carries the same
tables (tests/test_healthacon_audit_probes.py holds them equal).

This module imports nothing from the engine, so any of its parts can use it.
"""

from __future__ import annotations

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

# Tags in the formulary that name a class, not an ingredient. They drive the class rules and
# are never shown as an active ingredient or counted as a duplicate molecule.
CLASS_TAGS = frozenset({"nsaid", "penicillin"})

# Another name for the same molecule. A name standing for two molecules lists both.
MOLECULE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "acetaminophen": ("paracetamol",),
    "asa": ("aspirin",),
    "acetylsalicylic acid": ("aspirin",),
    "frusemide": ("furosemide",),
    "adrenaline": ("epinephrine",),
    "noradrenaline": ("norepinephrine",),
    "albuterol": ("salbutamol",),
    "kcl": ("potassium chloride",),
    "ufh": ("heparin",),
    "unfractionated heparin": ("heparin",),
    "phytonadione": ("phytomenadione",),
    "vitamin k": ("phytomenadione",),
    "cotrimoxazole": ("sulfamethoxazole", "trimethoprim"),
    "co-trimoxazole": ("sulfamethoxazole", "trimethoprim"),
    "trimethoprim-sulfamethoxazole": ("sulfamethoxazole", "trimethoprim"),
    "lokelma": ("sodium zirconium",),
    "kayexalate": ("sodium polystyrene sulfonate",),
    "digibind": ("digifab",),
    "digoxin-specific": ("digifab",),
    "digoxin immune": ("digifab",),
    "4f-pcc": ("prothrombin complex",),
    "pcc": ("prothrombin complex",),
    "human albumin": ("albumin",),
    "cephalexin": ("cefalexin",),
    "cephradine": ("cefradine",),
    "amoxycillin": ("amoxicillin",),
}

# Entries of the hospital list that are a test, a procedure, a blood product or a fluid.
NOT_A_MOLECULE = frozenset({
    "blood cultures", "lactate", "ffp", "fresh frozen plasma", "packed rbc", "prbc",
    "rbc transfusion", "transfusion", "blood transfusion", "endoscopy", "endoscopic",
    "gastroscopy", "egd", "band ligation", "ecg", "telemetry", "cardiac monitoring",
    "hemodialysis", "dialysis", "crrt", "normal saline", "0.9% nacl", "0.9% saline",
    "sodium chloride 0.9%", "isotonic saline", "lactated ringer", "ringer's lactate",
    "ringers lactate", "balanced crystalloid", "iv fluids", "iv fluid", "5% dextrose", "d5w",
})
# Carriers and insulin: two lines naming them by generic name are ordinary care (a bolus and a
# maintenance fluid, a basal and a mealtime insulin), so the name alone is not a duplicate.
REPEATABLE_MOLECULES = frozenset({"insulin", "dextrose", "sodium chloride", "sodium lactate", "albumin"})

# An allergy to one member is treated as an allergy to the family, both ways round.
_SULFA = ("sulfamethoxazole", "sulfadiazine", "sulfadoxine", "sulfasalazine")
_CEPHALOSPORINS = (
    "ceftriaxone", "cefepime", "ceftazidime", "cefoperazone", "cefixime", "cefuroxime",
    "cefotaxime", "cefalexin", "cefradine", "cefazolin", "cefaclor", "cefadroxil",
)
# The words a chart uses for a whole family.
FAMILY_WORDS: dict[str, tuple[str, ...]] = {
    "sulfa": ("sulfa", "sulpha", "sulfa drug", "sulfa drugs", "sulfonamide", "sulfonamides",
              "sulphonamide", "sulphonamides"),
    "nsaid": ("nsaid", "nsaids"),
    "cephalosporin": ("cephalosporin", "cephalosporins"),
    "penicillin": ("penicillin", "penicillins", "pcn", "pen v", "beta lactam", "beta lactams"),
}


def allergy_families(drug_classes: dict) -> dict[str, frozenset]:
    """Family name to its molecules. Aspirin counts as an NSAID here: hypersensitivity is shared."""
    return {
        "sulfa": frozenset(_SULFA),
        "nsaid": frozenset(drug_classes["nsaid"]) - CLASS_TAGS | {"aspirin"},
        "cephalosporin": frozenset(_CEPHALOSPORINS),
        "penicillin": frozenset(drug_classes["penicillin_beta_lactam"]) - CLASS_TAGS - {"augmentin"},
    }


def fold_molecule(name: str) -> tuple[str, ...]:
    """The canonical molecule or molecules behind one generic name."""
    low = str(name).strip().lower()
    return MOLECULE_SYNONYMS.get(low, (low,))


def display_ingredients(generics) -> list[str]:
    """The active ingredients to show: class tags left out unless nothing else is known.

    "Augmentin" sits in the penicillin class list as a brand word, so it is left out too."""
    shown = [g for g in generics if str(g).lower() not in CLASS_TAGS | {"augmentin"}]
    return shown or list(generics)
