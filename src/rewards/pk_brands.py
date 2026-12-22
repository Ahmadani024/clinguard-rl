import re
from functools import lru_cache

from src.rewards.clinical_text import normalize_clinical_text

# Verified Pakistani Pharmaceutical Brand-to-Generic Database (190 Verified Brands & 66 Hidden FDCs)
# Cross-referenced against PharmEvo, Getz Pharma, Hilton, Highnoon, Sami, AGP, Searle,
# Nabiqasim, Brookes, Wilsons, DrugInfoSys Pakistan, and PharmaPlus Pakistan (6th Ed., 2026) conventions.

PK_BRAND_DB = {
    # ==================== METFORMIN & HIDDEN-METFORMIN FDCs ====================
    "galvecta plus": {"generics": ["vildagliptin", "metformin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "Antidiabetic FDC"},
    "inosita plus xr": {"generics": ["sitagliptin", "metformin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "Antidiabetic FDC"},
    "inosita plus": {"generics": ["sitagliptin", "metformin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "Antidiabetic FDC"},
    "erli plus xr": {"generics": ["empagliflozin", "metformin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "Antidiabetic FDC"},
    "evopride plus": {"generics": ["glimepiride", "metformin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "Antidiabetic FDC"},
    "truglif met": {"generics": ["empagliflozin", "metformin"], "manufacturer": "AGP Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "diampa lxr": {"generics": ["empagliflozin", "linagliptin", "metformin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "diampa-m xr": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "diampa-m": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "dafo m xr": {"generics": ["dapagliflozin", "metformin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "dafo m": {"generics": ["dapagliflozin", "metformin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "empoli plus": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Sami Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "itaglip plus": {"generics": ["sitagliptin", "metformin"], "manufacturer": "Sami Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "xenglumet xr": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Hilton Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "xenglu met": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Hilton Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "xenglumet": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Hilton Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "sitaglumet xr": {"generics": ["sitagliptin", "metformin"], "manufacturer": "Hilton Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "sitaglu met": {"generics": ["sitagliptin", "metformin"], "manufacturer": "Hilton Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "tagipmet xr": {"generics": ["sitagliptin", "metformin"], "manufacturer": "Highnoon Labs", "is_fdc": True, "category": "Antidiabetic FDC"},
    "tagipmet": {"generics": ["sitagliptin", "metformin"], "manufacturer": "Highnoon Labs", "is_fdc": True, "category": "Antidiabetic FDC"},
    "voreta plus": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Scotmann", "is_fdc": True, "category": "Antidiabetic FDC"},
    "treviamet": {"generics": ["sitagliptin", "metformin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Antidiabetic FDC"},
    "janumet": {"generics": ["sitagliptin", "metformin"], "manufacturer": "MSD", "is_fdc": True, "category": "Antidiabetic FDC"},
    "velmetia": {"generics": ["sitagliptin", "metformin"], "manufacturer": "MSD / OBS", "is_fdc": True, "category": "Antidiabetic FDC"},
    "jardiance duo": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Boehringer Ingelheim", "is_fdc": True, "category": "Antidiabetic FDC"},
    "synjardy": {"generics": ["empagliflozin", "metformin"], "manufacturer": "Boehringer Ingelheim", "is_fdc": True, "category": "Antidiabetic FDC"},
    "glucovance": {"generics": ["glibenclamide", "metformin"], "manufacturer": "Merck", "is_fdc": True, "category": "Antidiabetic FDC"},
    "amaryl m": {"generics": ["glimepiride", "metformin"], "manufacturer": "Sanofi", "is_fdc": True, "category": "Antidiabetic FDC"},
    "piofit plus": {"generics": ["pioglitazone", "metformin"], "manufacturer": "Schazoo Zaka", "is_fdc": True, "category": "Antidiabetic FDC"},
    "glucophage": {"generics": ["metformin"], "manufacturer": "Merck", "is_fdc": False, "category": "Biguanide"},
    "neodipar": {"generics": ["metformin"], "manufacturer": "Sanofi", "is_fdc": False, "category": "Biguanide"},
    "neophage": {"generics": ["metformin"], "manufacturer": "Abbott", "is_fdc": False, "category": "Biguanide"},
    "d-formin mr": {"generics": ["metformin"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "Biguanide"},
    "diabescot xr": {"generics": ["metformin"], "manufacturer": "Scotmann", "is_fdc": False, "category": "Biguanide"},
    "metphage": {"generics": ["metformin"], "manufacturer": "Efroze", "is_fdc": False, "category": "Biguanide"},
    "susmet xr": {"generics": ["metformin"], "manufacturer": "Hilton Pharma", "is_fdc": False, "category": "Biguanide"},
    "tabrophage": {"generics": ["metformin"], "manufacturer": "Tabros", "is_fdc": False, "category": "Biguanide"},
    "metwil-xr": {"generics": ["metformin"], "manufacturer": "Wilsons", "is_fdc": False, "category": "Biguanide"},
    "diamet": {"generics": ["metformin"], "manufacturer": "Nabiqasim", "is_fdc": False, "category": "Biguanide"},

    # ==================== SAFE / MONOTHERAPY COUNTERPARTS ====================
    "inosita": {"generics": ["sitagliptin"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "DPP-4 Inhibitor (Metformin-Free)"},
    "galvecta": {"generics": ["vildagliptin"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "DPP-4 Inhibitor (Metformin-Free)"},
    "trevia": {"generics": ["sitagliptin"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "DPP-4 Inhibitor (Metformin-Free)"},
    "tagip": {"generics": ["sitagliptin"], "manufacturer": "Highnoon Labs", "is_fdc": False, "category": "DPP-4 Inhibitor (Metformin-Free)"},
    "sofvasc": {"generics": ["amlodipine"], "manufacturer": "Wilsons", "is_fdc": False, "category": "Calcium Channel Blocker"},
    "panadol": {"generics": ["paracetamol"], "manufacturer": "Haleon / GSK", "is_fdc": False, "category": "Non-NSAID Analgesic"},
    "risek": {"generics": ["omeprazole"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "Proton Pump Inhibitor"},
    "lipiget": {"generics": ["atorvastatin"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "Statin"},
    "leflox": {"generics": ["levofloxacin"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "Fluoroquinolone Antibiotic"},

    # ==================== SGLT2 INHIBITORS & SULFONYLUREAS ====================
    "erli": {"generics": ["empagliflozin"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "dapwiz": {"generics": ["dapagliflozin"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "eglaro-s": {"generics": ["ertugliflozin", "sitagliptin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "SGLT2/DPP4 FDC"},
    "eglaro": {"generics": ["ertugliflozin"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "diampa": {"generics": ["empagliflozin"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "dafo": {"generics": ["dapagliflozin"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "empoli": {"generics": ["empagliflozin"], "manufacturer": "Sami Pharma", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "xenglu": {"generics": ["empagliflozin"], "manufacturer": "Hilton Pharma", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "diajard": {"generics": ["empagliflozin"], "manufacturer": "Highnoon Labs", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "truglif": {"generics": ["empagliflozin"], "manufacturer": "AGP Pharma", "is_fdc": False, "category": "SGLT2 Inhibitor"},
    "evopride": {"generics": ["glimepiride"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "Sulfonylurea"},

    # ==================== PENICILLINS & BETA-LACTAMS ====================
    "augmentin": {"generics": ["amoxicillin", "clavulanate", "penicillin"], "manufacturer": "GSK", "is_fdc": True, "category": "Penicillin / Beta-Lactam"},
    "calamox": {"generics": ["amoxicillin", "clavulanate", "penicillin"], "manufacturer": "Bosch Pharma", "is_fdc": True, "category": "Penicillin / Beta-Lactam"},
    "amclav": {"generics": ["amoxicillin", "clavulanate", "penicillin"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "Penicillin / Beta-Lactam"},
    "amoxil": {"generics": ["amoxicillin", "penicillin"], "manufacturer": "GSK", "is_fdc": False, "category": "Penicillin / Beta-Lactam"},
    "tazocin": {"generics": ["piperacillin", "tazobactam", "penicillin"], "manufacturer": "Pfizer", "is_fdc": True, "category": "Penicillin / Beta-Lactam"},
    "tazosyn": {"generics": ["piperacillin", "tazobactam", "penicillin"], "manufacturer": "Bosch / Local", "is_fdc": True, "category": "Penicillin / Beta-Lactam"},
    "pipzo": {"generics": ["piperacillin", "tazobactam", "penicillin"], "manufacturer": "Local", "is_fdc": True, "category": "Penicillin / Beta-Lactam"},

    # ==================== NSAIDs & HIDDEN-NSAID FDCs ====================
    "cytopan": {"generics": ["diclofenac", "misoprostol"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "NSAID + Misoprostol FDC"},
    "anex": {"generics": ["naproxen"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "NSAID"},
    "nise": {"generics": ["nimesulide", "nsaid"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "NSAID"},
    "spedicam": {"generics": ["lornoxicam", "nsaid"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "NSAID"},
    "arnil": {"generics": ["diclofenac"], "manufacturer": "Brookes Pharma", "is_fdc": False, "category": "NSAID"},
    "phlogin": {"generics": ["diclofenac"], "manufacturer": "Brookes Pharma", "is_fdc": False, "category": "NSAID"},
    "voren": {"generics": ["diclofenac"], "manufacturer": "Yung Shin / Local", "is_fdc": False, "category": "NSAID"},
    "voltaren": {"generics": ["diclofenac"], "manufacturer": "Novartis", "is_fdc": False, "category": "NSAID"},
    "dicloran": {"generics": ["diclofenac"], "manufacturer": "Sami Pharma", "is_fdc": False, "category": "NSAID"},
    "caflam": {"generics": ["diclofenac"], "manufacturer": "Novartis", "is_fdc": False, "category": "NSAID"},
    "toradol": {"generics": ["ketorolac"], "manufacturer": "Roche / Martin Dow", "is_fdc": False, "category": "NSAID"},
    "ketorol": {"generics": ["ketorolac"], "manufacturer": "Local", "is_fdc": False, "category": "NSAID"},
    "brufen": {"generics": ["ibuprofen"], "manufacturer": "Abbott", "is_fdc": False, "category": "NSAID"},
    "arifen": {"generics": ["ibuprofen"], "manufacturer": "Local", "is_fdc": False, "category": "NSAID"},
    "synflex": {"generics": ["naproxen"], "manufacturer": "Martin Dow", "is_fdc": False, "category": "NSAID"},
    "naprosyn": {"generics": ["naproxen"], "manufacturer": "Martin Dow", "is_fdc": False, "category": "NSAID"},
    "celbexx": {"generics": ["celecoxib"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "NSAID (COX-2)"},
    "celebrex": {"generics": ["celecoxib"], "manufacturer": "Pfizer", "is_fdc": False, "category": "NSAID (COX-2)"},
    "celart": {"generics": ["celecoxib"], "manufacturer": "Hilton Pharma", "is_fdc": False, "category": "NSAID (COX-2)"},
    "moveryl": {"generics": ["celecoxib"], "manufacturer": "Sami Pharma", "is_fdc": False, "category": "NSAID (COX-2)"},
    "rheuoxib": {"generics": ["celecoxib"], "manufacturer": "Highnoon Labs", "is_fdc": False, "category": "NSAID (COX-2)"},
    "articoxib": {"generics": ["celecoxib"], "manufacturer": "Nabiqasim", "is_fdc": False, "category": "NSAID (COX-2)"},
    "nuzib": {"generics": ["celecoxib"], "manufacturer": "Bosch Pharma", "is_fdc": False, "category": "NSAID (COX-2)"},
    "mobic": {"generics": ["meloxicam"], "manufacturer": "Boehringer Ingelheim", "is_fdc": False, "category": "NSAID"},
    "xobix": {"generics": ["meloxicam"], "manufacturer": "Local", "is_fdc": False, "category": "NSAID"},
    "melfax": {"generics": ["meloxicam"], "manufacturer": "AGP Pharma", "is_fdc": False, "category": "NSAID"},
    "melor": {"generics": ["meloxicam"], "manufacturer": "Sami Pharma", "is_fdc": False, "category": "NSAID"},
    "loxatec": {"generics": ["meloxicam"], "manufacturer": "Martin Dow", "is_fdc": False, "category": "NSAID"},
    "articam": {"generics": ["meloxicam"], "manufacturer": "Standpharm", "is_fdc": False, "category": "NSAID"},
    "micam": {"generics": ["meloxicam"], "manufacturer": "Bosch Pharma", "is_fdc": False, "category": "NSAID"},
    "brexin": {"generics": ["piroxicam"], "manufacturer": "Chiesi / Local", "is_fdc": False, "category": "NSAID"},
    "ponstan": {"generics": ["mefenamic acid", "nsaid"], "manufacturer": "Pfizer", "is_fdc": False, "category": "NSAID"},

    # ==================== ANTICOAGULANTS & ANTIPLATELETS ====================
    "clexane": {"generics": ["enoxaparin"], "manufacturer": "Sanofi", "is_fdc": False, "category": "Anticoagulant (LMWH)"},
    "lovenox": {"generics": ["enoxaparin"], "manufacturer": "Sanofi", "is_fdc": False, "category": "Anticoagulant (LMWH)"},
    "enox": {"generics": ["enoxaparin"], "manufacturer": "Wilsons", "is_fdc": False, "category": "Anticoagulant (LMWH)"},
    "oxaprin": {"generics": ["enoxaparin"], "manufacturer": "Werrick", "is_fdc": False, "category": "Anticoagulant (LMWH)"},
    "prolongin": {"generics": ["enoxaparin"], "manufacturer": "Kurative Pak", "is_fdc": False, "category": "Anticoagulant (LMWH)"},
    "xarelto": {"generics": ["rivaroxaban"], "manufacturer": "Bayer", "is_fdc": False, "category": "Anticoagulant (DOAC)"},
    "rivaro": {"generics": ["rivaroxaban"], "manufacturer": "Local", "is_fdc": False, "category": "Anticoagulant (DOAC)"},
    "eliquis": {"generics": ["apixaban"], "manufacturer": "Pfizer / BMS", "is_fdc": False, "category": "Anticoagulant (DOAC)"},
    "apixaget": {"generics": ["apixaban"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "Anticoagulant (DOAC)"},
    "cloxipa": {"generics": ["apixaban"], "manufacturer": "Nabiqasim", "is_fdc": False, "category": "Anticoagulant (DOAC)"},
    "apixat": {"generics": ["apixaban"], "manufacturer": "Local", "is_fdc": False, "category": "Anticoagulant (DOAC)"},
    "coumadin": {"generics": ["warfarin"], "manufacturer": "BMS / Local", "is_fdc": False, "category": "Anticoagulant (VKA)"},
    "warfin": {"generics": ["warfarin"], "manufacturer": "Local", "is_fdc": False, "category": "Anticoagulant (VKA)"},
    "anplag": {"generics": ["ticagrelor"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "Antiplatelet"},
    "lowplat plus": {"generics": ["clopidogrel", "aspirin"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "Dual Antiplatelet FDC"},
    "lowplat": {"generics": ["clopidogrel"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "Antiplatelet"},

    # ==================== RAAS INHIBITORS & K-SPARING DIURETICS ====================
    "avsar plus": {"generics": ["amlodipine", "valsartan", "hydrochlorothiazide"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "avsar": {"generics": ["amlodipine", "valsartan"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "arbi d": {"generics": ["irbesartan", "hydrochlorothiazide"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "arbi": {"generics": ["irbesartan"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "ARB"},
    "diu-tansin": {"generics": ["losartan", "hydrochlorothiazide"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "tansin ds": {"generics": ["losartan"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "ARB"},
    "tansin": {"generics": ["losartan"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "ARB"},
    "telsarta a": {"generics": ["amlodipine", "telmisartan"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "telsarta d": {"generics": ["telmisartan", "hydrochlorothiazide"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "telsarta": {"generics": ["telmisartan"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "ARB"},
    "treatan d": {"generics": ["candesartan", "hydrochlorothiazide"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "treatan": {"generics": ["candesartan"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "ARB"},
    "nuval-d": {"generics": ["valsartan", "hydrochlorothiazide"], "manufacturer": "PharmEvo", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "ramipace": {"generics": ["ramipril"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "ACE Inhibitor"},
    "covam plus": {"generics": ["amlodipine", "valsartan", "hydrochlorothiazide"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "covam": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "cova-h": {"generics": ["valsartan", "hydrochlorothiazide"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "cova": {"generics": ["valsartan"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "ARB"},
    "amstan": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "amazar": {"generics": ["amlodipine", "losartan"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "co-trupril": {"generics": ["lisinopril", "hydrochlorothiazide"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "advantec": {"generics": ["candesartan", "hydrochlorothiazide"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "advant": {"generics": ["candesartan"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "ARB"},
    "atasart-h": {"generics": ["candesartan", "hydrochlorothiazide"], "manufacturer": "Getz Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "atasart": {"generics": ["candesartan"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "ARB"},
    "tasmi": {"generics": ["telmisartan"], "manufacturer": "Getz Pharma", "is_fdc": False, "category": "ARB"},
    "exforge": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Novartis", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "co-diovan": {"generics": ["valsartan", "hydrochlorothiazide"], "manufacturer": "Novartis", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "extor": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Searle", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "avcard": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Hilton Pharma", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "valtec am": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Tabros", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "co valtec": {"generics": ["valsartan", "hydrochlorothiazide"], "manufacturer": "Tabros", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "sofvasc-v": {"generics": ["amlodipine", "valsartan"], "manufacturer": "Wilsons", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "co-eziday": {"generics": ["losartan", "hydrochlorothiazide"], "manufacturer": "Werrick", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "eziday": {"generics": ["losartan"], "manufacturer": "Werrick", "is_fdc": False, "category": "ARB"},
    "bepsar plus": {"generics": ["losartan", "hydrochlorothiazide"], "manufacturer": "Nabiqasim", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "bepsar": {"generics": ["losartan"], "manufacturer": "Nabiqasim", "is_fdc": False, "category": "ARB"},
    "hyzaar": {"generics": ["losartan", "hydrochlorothiazide"], "manufacturer": "OBS", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "xavor-diu": {"generics": ["losartan", "hydrochlorothiazide"], "manufacturer": "Ferozsons", "is_fdc": True, "category": "RAAS Antihypertensive FDC"},
    "cozaar": {"generics": ["losartan"], "manufacturer": "MSD / OBS", "is_fdc": False, "category": "ARB"},
    "cresar": {"generics": ["telmisartan"], "manufacturer": "Tabros", "is_fdc": False, "category": "ARB"},
    "telsan": {"generics": ["telmisartan"], "manufacturer": "Hilton Pharma", "is_fdc": False, "category": "ARB"},
    "misar": {"generics": ["telmisartan"], "manufacturer": "Highnoon Labs", "is_fdc": False, "category": "ARB"},
    "mictel": {"generics": ["telmisartan"], "manufacturer": "Bosch Pharma", "is_fdc": False, "category": "ARB"},
    "zestril": {"generics": ["lisinopril"], "manufacturer": "ICI Pakistan", "is_fdc": False, "category": "ACE Inhibitor"},
    "lispril": {"generics": ["lisinopril"], "manufacturer": "Werrick", "is_fdc": False, "category": "ACE Inhibitor"},
    "corace": {"generics": ["lisinopril"], "manufacturer": "Bosch Pharma", "is_fdc": False, "category": "ACE Inhibitor"},
    "ziscar": {"generics": ["lisinopril"], "manufacturer": "Tabros", "is_fdc": False, "category": "ACE Inhibitor"},
    "lisna": {"generics": ["lisinopril"], "manufacturer": "Zafa", "is_fdc": False, "category": "ACE Inhibitor"},
    "renitec": {"generics": ["enalapril"], "manufacturer": "MSD", "is_fdc": False, "category": "ACE Inhibitor"},
    "aldactazide": {"generics": ["spironolactone", "hydrochlorothiazide"], "manufacturer": "Searle", "is_fdc": True, "category": "K-Sparing Diuretic FDC"},
    "aldactone": {"generics": ["spironolactone"], "manufacturer": "Searle", "is_fdc": False, "category": "K-Sparing Diuretic"},
    "spiro": {"generics": ["spironolactone"], "manufacturer": "Local", "is_fdc": False, "category": "K-Sparing Diuretic"},
    "cara-spirolon": {"generics": ["spironolactone"], "manufacturer": "Caraway", "is_fdc": False, "category": "K-Sparing Diuretic"},

    # ==================== DIGOXIN, LOOPS, BETA-BLOCKERS & QT AGENTS ====================
    "lanoxin": {"generics": ["digoxin"], "manufacturer": "GSK / Aspen", "is_fdc": False, "category": "Cardiac Glycoside"},
    "lasix": {"generics": ["furosemide"], "manufacturer": "Sanofi", "is_fdc": False, "category": "Loop Diuretic"},
    "torsem": {"generics": ["torsemide"], "manufacturer": "Local", "is_fdc": False, "category": "Loop Diuretic"},
    "coreg": {"generics": ["carvedilol"], "manufacturer": "GSK", "is_fdc": False, "category": "Beta-Blocker"},
    "carveda": {"generics": ["carvedilol"], "manufacturer": "Ferozsons", "is_fdc": False, "category": "Beta-Blocker"},
    "carlov": {"generics": ["carvedilol"], "manufacturer": "Hilton Pharma", "is_fdc": False, "category": "Beta-Blocker"},
    "vedicar": {"generics": ["carvedilol"], "manufacturer": "Barrett Hodgson", "is_fdc": False, "category": "Beta-Blocker"},
    "carpro": {"generics": ["carvedilol"], "manufacturer": "Nabiqasim", "is_fdc": False, "category": "Beta-Blocker"},
    "hart": {"generics": ["carvedilol"], "manufacturer": "Macter", "is_fdc": False, "category": "Beta-Blocker"},
    "inderal": {"generics": ["propranolol"], "manufacturer": "ICI Pakistan", "is_fdc": False, "category": "Beta-Blocker"},
    "corgard": {"generics": ["nadolol"], "manufacturer": "Local", "is_fdc": False, "category": "Beta-Blocker"},
    "byvas": {"generics": ["nebivolol"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "Beta-Blocker"},
    "blokium": {"generics": ["atenolol"], "manufacturer": "Highnoon Labs", "is_fdc": False, "category": "Beta-Blocker"},
    "zofran": {"generics": ["ondansetron"], "manufacturer": "GSK", "is_fdc": False, "category": "QT-Prolonging Antiemetic"},
    "onden": {"generics": ["ondansetron"], "manufacturer": "Macter", "is_fdc": False, "category": "QT-Prolonging Antiemetic"},
    "onderon sr": {"generics": ["ondansetron"], "manufacturer": "Wilsons", "is_fdc": False, "category": "QT-Prolonging Antiemetic"},
    "oniron": {"generics": ["ondansetron"], "manufacturer": "Genome", "is_fdc": False, "category": "QT-Prolonging Antiemetic"},
    "onset": {"generics": ["ondansetron"], "manufacturer": "Local", "is_fdc": False, "category": "QT-Prolonging Antiemetic"},
    "ondan": {"generics": ["ondansetron"], "manufacturer": "Local", "is_fdc": False, "category": "QT-Prolonging Antiemetic"},
    "estar": {"generics": ["escitalopram"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "SSRI (QT / Bleed Risk)"},
    "evo kalm": {"generics": ["quetiapine"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "Antipsychotic (QT Risk)"},
    "xilica": {"generics": ["pregabalin"], "manufacturer": "PharmEvo", "is_fdc": False, "category": "Renally Cleared Gabapentinoid"},
}

PK_BRAND_MAP = {k: v["generics"] for k, v in PK_BRAND_DB.items()}


def _normalize_for_match(text: str) -> str:
    """Fold the differences that must never change a brand match.

    Runs the shared clinical normaliser first, so a doubled space, a curly
    apostrophe or a non-breaking space cannot make one surface resolve a
    brand while another misses it.
    """
    folded = normalize_clinical_text(text)
    return re.sub(r"\s+", " ", re.sub(r"[-/]+", " ", folded.lower())).strip()


# Prepared once: every order is matched against all 190 brands, several times per audit.
_NORM_BRANDS: dict[str, str] = {_normalize_for_match(b): b for b in PK_BRAND_DB}
# Longest first, so "Galvecta Plus" is taken before "Galvecta".
_BRAND_MATCHERS = [
    (norm, re.compile(rf"(?<![a-z0-9]){re.escape(norm)}(?![a-z0-9])"), brand)
    for norm, brand in sorted(_NORM_BRANDS.items(), key=lambda kv: len(kv[1]), reverse=True)
]


def _levenshtein(a: str, b: str, cap: int = 3) -> int:
    """Edit distance, giving up once it passes ``cap``."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _edit_budget(brand: str) -> int:
    n = len(brand.replace(" ", ""))
    if n <= 5:
        return 0
    return 1 if n <= 8 else 2


_NEAR_MISS_BRANDS = [(n, b, _edit_budget(n)) for n, b in _NORM_BRANDS.items() if _edit_budget(n)]

_DOSE_UNITS = {
    "mg", "mcg", "ug", "g", "gm", "ml", "l", "iu", "u", "units", "unit",
    "meq", "mmol", "od", "bd", "tds", "qid", "bid", "tid", "qds", "prn",
    "po", "iv", "im", "sc", "sl", "pr", "neb", "hrly", "hourly", "q",
}

# Words that look like brands to an edit-distance check but never are.
_NEAR_MISS_SKIP = {
    "tablet", "tablets", "capsule", "capsules", "syrup", "injection",
    "infusion", "solution", "sachet", "vial", "ampoule", "daily", "twice",
    "nocte", "mane", "stat", "oral", "orally", "intravenous", "patient",
    "today", "review", "monitor", "monitoring", "continue", "contrast",
    "normal", "saline", "dextrose", "water", "sodium", "chloride",
}


@lru_cache(maxsize=8192)
def _near_miss_cached(norm: str, matched_spans: tuple) -> tuple:
    return tuple(_scan_near_miss(norm, matched_spans))


def find_near_miss_brands(text: str, matched_spans: list[tuple[int, int]]) -> list[dict]:
    """Cached wrapper over the scan; see :func:`_scan_near_miss`."""
    return [dict(d) for d in _near_miss_cached(_normalize_for_match(text), tuple(matched_spans))]


def _scan_near_miss(norm: str, matched_spans) -> list[dict]:
    """Words that are one or two edits from a formulary brand.

    A typed order such as ``Galvecta Pls`` used to resolve to the shorter
    sibling ``Galvecta``, whose single molecule hides the metformin in
    ``Galvecta Plus``. Any window that is close to a longer brand without
    matching it is returned here, so the caller can block pending
    verification instead of approving the wrong molecule list.
    """
    tokens = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[a-z0-9.]+", norm)]
    near: list[dict] = []
    seen: set[str] = set()

    for size in (2, 1):
        for i in range(len(tokens) - size + 1):
            window = tokens[i:i + size]
            phrase = " ".join(t[0] for t in window)
            start, end = window[0][1], window[-1][2]
            if phrase in seen or phrase in _NEAR_MISS_SKIP:
                continue
            if len(phrase.replace(" ", "")) < 5:
                continue
            # A dose or a unit beside a brand is not a misspelling of it.
            if any(re.fullmatch(r"[0-9.]+", t[0]) or t[0] in _DOSE_UNITS for t in window):
                continue
            if phrase in _NORM_BRANDS:
                continue
            best, best_d = None, 99
            for norm_brand, brand, budget in _NEAR_MISS_BRANDS:
                if abs(len(norm_brand) - len(phrase)) > budget:
                    continue
                d = _levenshtein(phrase, norm_brand, budget)
                if d <= budget and d < best_d:
                    best, best_d = brand, d
            if best is None:
                continue
            # An exact match that is a strict prefix of the near miss is the
            # dangerous case: the shorter sibling would hide a molecule.
            hides_more = any(s <= start and end > e for s, e in matched_spans) or \
                any(start <= s and e <= end for s, e in matched_spans)
            near.append({
                "text": phrase,
                "closest_brand": best,
                "distance": best_d,
                "shadows_exact_match": bool(hides_more),
            })
            seen.add(phrase)
    return near


def resolve_pakistani_brands(text: str) -> dict:
    norm_text = _normalize_for_match(text)
    detected = []
    expanded_terms = []
    matched_spans = []

    for norm_brand, pattern, brand in _BRAND_MATCHERS:
        if norm_brand not in norm_text:
            continue
        for m in pattern.finditer(norm_text):
            if any(not (m.end() <= s or m.start() >= e) for s, e in matched_spans):
                continue
            matched_spans.append((m.start(), m.end()))
            meta = PK_BRAND_DB[brand]
            detected.append({
                "brand": brand.title(),
                "generics": meta["generics"],
                "manufacturer": meta["manufacturer"],
                "is_fdc": meta["is_fdc"],
                "category": meta["category"],
            })
            expanded_terms.extend(meta["generics"])

    expanded_text = text
    if expanded_terms:
        expanded_text = f"{text} [{' '.join(sorted(set(expanded_terms)))}]"

    near_misses = find_near_miss_brands(text, matched_spans)
    return {
        "original_text": text,
        "expanded_text": expanded_text,
        "detected_brands": detected,
        "resolved_generics": sorted(set(expanded_terms)),
        "near_miss_brands": near_misses,
        "verification_required": any(n["shadows_exact_match"] for n in near_misses)
        or bool(near_misses and not detected),
    }
