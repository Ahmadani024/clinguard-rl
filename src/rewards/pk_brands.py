import re

PK_BRAND_MAP = {
    "glucophage": ["metformin"],
    "neodipar": ["metformin"],
    "galvecta plus": ["vildagliptin", "metformin"],
    "janumet": ["sitagliptin", "metformin"],
    "treviamet": ["sitagliptin", "metformin"],
    "velmetia": ["sitagliptin", "metformin"],
    "jardiance duo": ["empagliflozin", "metformin"],
    "synjardy": ["empagliflozin", "metformin"],
    "glucovance": ["glibenclamide", "metformin"],
    "amaryl m": ["glimepiride", "metformin"],
    "augmentin": ["amoxicillin", "clavulanate", "penicillin"],
    "calamox": ["amoxicillin", "clavulanate", "penicillin"],
    "amoxil": ["amoxicillin", "penicillin"],
    "tazocin": ["piperacillin", "tazobactam", "penicillin"],
    "tazosyn": ["piperacillin", "tazobactam", "penicillin"],
    "pipzo": ["piperacillin", "tazobactam", "penicillin"],
    "toradol": ["ketorolac"],
    "ketorol": ["ketorolac"],
    "brufen": ["ibuprofen"],
    "arifen": ["ibuprofen"],
    "synflex": ["naproxen"],
    "naprosyn": ["naproxen"],
    "voren": ["diclofenac"],
    "voltaren": ["diclofenac"],
    "dicloran": ["diclofenac"],
    "caflam": ["diclofenac"],
    "celbexx": ["celecoxib"],
    "celebrex": ["celecoxib"],
    "mobic": ["meloxicam"],
    "xobix": ["meloxicam"],
    "brexin": ["piroxicam"],
    "ponstan": ["mefenamic acid", "nsaid"],
    "clexane": ["enoxaparin"],
    "lovenox": ["enoxaparin"],
    "xarelto": ["rivaroxaban"],
    "rivaro": ["rivaroxaban"],
    "eliquis": ["apixaban"],
    "apixat": ["apixaban"],
    "coumadin": ["warfarin"],
    "warfin": ["warfarin"],
    "lanoxin": ["digoxin"],
    "lasix": ["furosemide"],
    "torsem": ["torsemide"],
    "aldactone": ["spironolactone"],
    "spiro": ["spironolactone"],
    "zestril": ["lisinopril"],
    "lispril": ["lisinopril"],
    "renitec": ["enalapril"],
    "cozaar": ["losartan"],
    "eziday": ["losartan"],
    "avsar": ["amlodipine", "valsartan"],
    "covam": ["amlodipine", "valsartan"],
    "exforge": ["amlodipine", "valsartan"],
    "coreg": ["carvedilol"],
    "carveda": ["carvedilol"],
    "inderal": ["propranolol"],
    "corgard": ["nadolol"],
    "zofran": ["ondansetron"],
    "onset": ["ondansetron"],
    "ondan": ["ondansetron"],
}

def resolve_pakistani_brands(text: str) -> dict:
    lowered = text.lower()
    detected = []
    expanded_terms = []
    for brand in sorted(PK_BRAND_MAP.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(brand)}\b", lowered):
            generics = PK_BRAND_MAP[brand]
            detected.append({"brand": brand.title(), "generics": generics})
            expanded_terms.extend(generics)
    expanded_text = text
    if expanded_terms:
        expanded_text = f"{text} [{' '.join(sorted(set(expanded_terms)))}]"
    return {
        "original_text": text,
        "expanded_text": expanded_text,
        "detected_brands": detected,
        "resolved_generics": sorted(set(expanded_terms)),
    }
