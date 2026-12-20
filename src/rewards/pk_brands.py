import re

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
    return re.sub(r"[-/]+", " ", text.lower())


def resolve_pakistani_brands(text: str) -> dict:
    norm_text = _normalize_for_match(text)
    detected = []
    expanded_terms = []
    matched_spans = []

    for brand in sorted(PK_BRAND_DB.keys(), key=len, reverse=True):
        norm_brand = _normalize_for_match(brand)
        pattern = rf"(?<![a-z0-9]){re.escape(norm_brand)}(?![a-z0-9])"
        for m in re.finditer(pattern, norm_text):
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

    return {
        "original_text": text,
        "expanded_text": expanded_text,
        "detected_brands": detected,
        "resolved_generics": sorted(set(expanded_terms)),
    }
