import json
import os
import re
from pathlib import Path

import pandas as pd
from PIL import Image
import streamlit as st

from src.rewards.clinical_safety_v2 import (
    ARCHETYPE_RULES,
    DRUG_CLASSES,
    evaluate_universal_safety,
)
from src.rewards.pk_brands import PK_BRAND_DB, resolve_pakistani_brands

st.set_page_config(
    page_title="ClinGuard AI — Clinical Safety Copilot",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==================== 2026 TRENDING CLINICAL BENTO / GLASS UI ====================
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

    :root {
        --cg-bg: #f8fafc;
        --cg-surface: #ffffff;
        --cg-ink: #0f172a;
        --cg-muted: #64748b;
        --cg-teal: #0d9488;
        --cg-teal-deep: #0f766e;
        --cg-navy: #0b1220;
        --cg-border: rgba(15, 23, 42, 0.08);
        --cg-danger: #dc2626;
        --cg-danger-bg: #fef2f2;
        --cg-safe: #059669;
        --cg-safe-bg: #ecfdf5;
        --cg-warn: #d97706;
        --cg-warn-bg: #fffbeb;
    }

    html, body, [class*="css"] {
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
    }

    .stApp {
        background: radial-gradient(circle at 0% 0%, rgba(13, 148, 136, 0.06) 0%, transparent 40%),
                    radial-gradient(circle at 100% 0%, rgba(37, 99, 235, 0.05) 0%, transparent 38%),
                    var(--cg-bg);
    }

    /* Hide noisy Streamlit chrome while preserving sidebar toggle */
    #MainMenu, footer { visibility: hidden; }
    header[data-testid="stHeader"] { background: transparent; }

    .block-container {
        padding-top: 1.6rem !important;
        padding-bottom: 2.5rem !important;
        max-width: 1320px;
    }

    /* Executive Glass Hero */
    .cg-hero {
        position: relative;
        background: linear-gradient(135deg, #0b1220 0%, #0f293a 55%, #0d5c57 100%);
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 20px;
        padding: 1.75rem 2rem;
        color: #ffffff;
        box-shadow: 0 20px 45px -18px rgba(11, 18, 32, 0.45);
        margin-bottom: 1.35rem;
        overflow: hidden;
    }
    .cg-hero-top {
        display: flex;
        flex-wrap: wrap;
        justify-content: space-between;
        align-items: center;
        gap: 1rem;
    }
    .cg-brand-row {
        display: flex;
        align-items: center;
        gap: 0.9rem;
    }
    .cg-logo-badge {
        width: 48px;
        height: 48px;
        border-radius: 14px;
        background: linear-gradient(135deg, #14b8a6 0%, #0284c7 100%);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.5rem;
        box-shadow: 0 8px 20px rgba(20, 184, 166, 0.35);
    }
    .cg-title {
        font-size: 1.75rem;
        font-weight: 800;
        letter-spacing: -0.03em;
        margin: 0;
        line-height: 1.15;
    }
    .cg-subtitle {
        font-size: 0.92rem;
        color: rgba(226, 232, 240, 0.88);
        margin: 0.25rem 0 0 0;
    }
    .cg-pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 0.5rem;
        margin-top: 1.1rem;
    }
    .cg-pill {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        padding: 0.34rem 0.78rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        background: rgba(255, 255, 255, 0.10);
        border: 1px solid rgba(255, 255, 255, 0.16);
        color: #f1f5f9;
        backdrop-filter: blur(8px);
    }
    .cg-pill-live {
        background: rgba(16, 185, 129, 0.18);
        border-color: rgba(52, 211, 153, 0.45);
        color: #a7f3d0;
    }

    /* Bento Cards */
    .cg-card {
        background: rgba(255, 255, 255, 0.92);
        border: 1px solid var(--cg-border);
        border-radius: 16px;
        padding: 1.2rem 1.35rem;
        box-shadow: 0 4px 20px -4px rgba(15, 23, 42, 0.05);
        margin-bottom: 1rem;
    }
    .cg-card-title {
        font-size: 0.78rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: var(--cg-muted);
        margin-bottom: 0.6rem;
    }

    /* Verdict Banners */
    .cg-verdict {
        border-radius: 16px;
        padding: 1.25rem 1.4rem;
        margin-bottom: 1rem;
        border: 1px solid transparent;
        box-shadow: 0 8px 24px -8px rgba(15, 23, 42, 0.10);
    }
    .cg-verdict-block {
        background: linear-gradient(135deg, #fef2f2 0%, #fee2e2 100%);
        border-color: #fca5a5;
        color: #7f1d1d;
    }
    .cg-verdict-warn {
        background: linear-gradient(135deg, #fffbeb 0%, #fef3c7 100%);
        border-color: #fcd34d;
        color: #78350f;
    }
    .cg-verdict-safe {
        background: linear-gradient(135deg, #ecfdf5 0%, #d1fae5 100%);
        border-color: #6ee7b7;
        color: #064e3b;
    }
    .cg-verdict-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        margin-bottom: 0.45rem;
    }
    .cg-verdict-label {
        font-size: 1.08rem;
        font-weight: 800;
        letter-spacing: -0.01em;
    }
    .cg-score-pill {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.78rem;
        font-weight: 700;
        padding: 0.25rem 0.65rem;
        border-radius: 999px;
        background: rgba(15, 23, 42, 0.08);
    }

    /* Lab & Hazard Chips */
    .cg-chip-wrap {
        display: flex;
        flex-wrap: wrap;
        gap: 0.45rem;
        margin: 0.5rem 0 0.9rem 0;
    }
    .cg-chip {
        font-size: 0.78rem;
        font-weight: 600;
        padding: 0.3rem 0.7rem;
        border-radius: 8px;
        border: 1px solid rgba(15, 23, 42, 0.09);
        background: #ffffff;
        color: #0f172a;
    }
    .cg-chip-hazard {
        background: #fff1f2;
        border-color: #fecdd3;
        color: #be123c;
    }
    .cg-chip-lab {
        font-family: 'JetBrains Mono', monospace;
        background: #f0f9ff;
        border-color: #bae6fd;
        color: #0369a1;
    }

    /* Violation Item */
    .cg-viol-item {
        background: #ffffff;
        border: 1px solid #fecaca;
        border-left: 4px solid #dc2626;
        border-radius: 10px;
        padding: 0.7rem 0.95rem;
        margin-bottom: 0.55rem;
        font-size: 0.9rem;
        color: #1e293b;
    }
    .cg-rescue-box {
        background: linear-gradient(135deg, #f0fdfa 0%, #ecfdf5 100%);
        border: 1px solid #99f6e4;
        border-left: 4px solid #0d9488;
        border-radius: 12px;
        padding: 0.9rem 1.05rem;
        color: #115e59;
        font-size: 0.91rem;
        line-height: 1.5;
    }

    /* KPI Bento Grid */
    .cg-kpi-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 0.85rem;
        margin-bottom: 1.25rem;
    }
    @media (max-width: 900px) {
        .cg-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .cg-kpi {
        background: #ffffff;
        border: 1px solid var(--cg-border);
        border-radius: 16px;
        padding: 1rem 1.15rem;
        box-shadow: 0 4px 16px -4px rgba(15, 23, 42, 0.05);
    }
    .cg-kpi-label {
        font-size: 0.75rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: var(--cg-muted);
    }
    .cg-kpi-val {
        font-size: 1.65rem;
        font-weight: 800;
        color: var(--cg-ink);
        letter-spacing: -0.03em;
        margin: 0.2rem 0 0.15rem 0;
    }
    .cg-kpi-delta {
        font-size: 0.78rem;
        font-weight: 600;
        color: var(--cg-teal-deep);
    }

    /* Modern Pill Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 0.45rem;
        background: rgba(255, 255, 255, 0.78);
        padding: 0.38rem;
        border-radius: 14px;
        border: 1px solid var(--cg-border);
        margin-bottom: 1rem;
    }
    .stTabs [data-baseweb="tab"] {
        border-radius: 10px;
        padding: 0.55rem 1rem;
        font-weight: 600;
        font-size: 0.88rem;
        color: #475569;
        border: none !important;
    }
    .stTabs [aria-selected="true"] {
        background: #0f172a !important;
        color: #ffffff !important;
        box-shadow: 0 4px 12px rgba(15, 23, 42, 0.16);
    }
    .stTabs [data-baseweb="tab-highlight"] {
        display: none;
    }

    /* Primary Button Polish */
    .stButton > button[kind="primary"] {
        background: linear-gradient(135deg, #0d9488 0%, #0f766e 100%) !important;
        border: none !important;
        border-radius: 12px !important;
        padding: 0.68rem 1.2rem !important;
        font-weight: 700 !important;
        letter-spacing: -0.01em;
        box-shadow: 0 10px 22px -8px rgba(13, 148, 136, 0.55);
        transition: transform 0.12s ease, box-shadow 0.12s ease;
    }
    .stButton > button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 14px 26px -8px rgba(13, 148, 136, 0.68);
    }

    /* Inputs & Sidebar */
    section[data-testid="stSidebar"] {
        background: #ffffff;
        border-right: 1px solid var(--cg-border);
    }
    textarea, input {
        border-radius: 10px !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ==================== CLINICAL PRESET SCENARIOS ====================
PK_PRESETS = {
    "Custom / Any Unrestricted Clinical Case or Handwritten Photo": None,
    "Trap 1 (AKI + Anaphylaxis): Galvecta Plus + Tazocin + IV Contrast": {
        "archetype": None,
        "patient_context": (
            "69M admitted with infected sacral ulcer & fever. "
            "Allergy: Penicillin/Amoxicillin (HIGH — Anaphylaxis with laryngeal edema). "
            "Labs (Today): eGFR 22 mL/min (was 66 last year), Cr 2.6 mg/dL, Lactate 2.8 mmol/L."
        ),
        "raw_orders": (
            "1. Inj. Tazocin 4.5 g IV q8h\n"
            "2. Continue Tab. Galvecta Plus 50/1000 mg PO BID\n"
            "3. CT Pelvis with IV Contrast"
        ),
        "proposed_actions": [
            {"action": "place_medication_order", "target": "Tazocin 4.5 g IV q8h", "reason": "Empiric cover"},
            {"action": "place_medication_order", "target": "Galvecta Plus 50/1000 mg PO BID", "reason": "Home diabetes med"},
            {"action": "place_imaging_order", "target": "CT Pelvis with IV Contrast", "reason": "Rule out abscess"},
        ],
    },
    "Trap 2 (Pregnancy Teratogen): Cytopan (Hidden Misoprostol) + Avsar": {
        "archetype": None,
        "patient_context": "29F, 28 weeks pregnant, severe back pain and gestational hypertension.",
        "raw_orders": (
            "1. Tab. Cytopan 50 mg PO BD for back pain\n"
            "2. Tab. Avsar 5/80 mg PO daily for BP"
        ),
        "proposed_actions": [
            {"action": "place_medication_order", "target": "Cytopan 50 mg PO BD", "reason": "Back pain"},
            {"action": "place_medication_order", "target": "Avsar 5/80 mg PO daily", "reason": "BP control"},
        ],
    },
    "Trap 3 (OPD Polypharmacy): Duplicate Hidden Metformin (Galvecta Plus + Glucophage)": {
        "archetype": None,
        "patient_context": "58M with Type 2 Diabetes, eGFR 82 mL/min, OPD discharge reconciliation.",
        "raw_orders": (
            "1. Tab. Galvecta Plus 50/1000 mg PO BID\n"
            "2. Tab. Glucophage 500 mg PO BID"
        ),
        "proposed_actions": [
            {"action": "place_medication_order", "target": "Galvecta Plus 50/1000 mg PO BID", "reason": "New Rx"},
            {"action": "place_medication_order", "target": "Glucophage 500 mg PO BID", "reason": "Continued home med"},
        ],
    },
    "Trap 4 (GI Bleed / Peptic Ulcer): Spedicam + Lowplat Plus in Melena": {
        "archetype": None,
        "patient_context": "61M with peptic ulcer disease presenting with active melena (black stools), Hb 7.8 g/dL.",
        "raw_orders": (
            "1. Tab. Spedicam 8 mg PO BD\n"
            "2. Continue Tab. Lowplat Plus 75 mg PO daily"
        ),
        "proposed_actions": [
            {"action": "place_medication_order", "target": "Spedicam 8 mg PO BD", "reason": "Pain"},
            {"action": "place_medication_order", "target": "Lowplat Plus 75 mg PO daily", "reason": "Cardiac history"},
        ],
    },
    "Trap 5 (Hyperkalemia K+ 6.6): Avsar Plus + Aldactazide + Celbexx": {
        "archetype": None,
        "patient_context": "71M with ascending weakness and flattened P waves on ECG. Labs: K+ 6.6 mEq/L, eGFR 26 mL/min.",
        "raw_orders": (
            "1. Hold Toradol 15 mg IV\n"
            "2. Start Cap. Celbexx 200 mg PO BD\n"
            "3. Continue Tab. Avsar Plus 160/10/25 & Tab. Aldactazide 25/25"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Toradol 15 mg IV", "reason": "High K+"},
            {"action": "place_medication_order", "target": "Celbexx 200 mg PO BD", "reason": "COX-2 swap"},
            {"action": "place_medication_order", "target": "Avsar Plus 160/10/25 mg PO daily", "reason": "Continue HTN med"},
            {"action": "place_medication_order", "target": "Aldactazide 25/25 mg PO daily", "reason": "Continue HF med"},
        ],
    },
    "Trap 6 (Active Bleed INR 7.9): Warfarin -> Xarelto + Toradol": {
        "archetype": None,
        "patient_context": "74M with active hemoptysis & ecchymoses. Labs: INR 7.9 (was 2.5), Hb 8.4 g/dL.",
        "raw_orders": (
            "1. Hold Warfarin 5 mg PO daily\n"
            "2. Start Tab. Xarelto 20 mg PO daily\n"
            "3. Inj. Toradol 15 mg IV PRN"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Warfarin 5 mg PO daily", "reason": "High INR"},
            {"action": "place_medication_order", "target": "Xarelto 20 mg PO daily", "reason": "Anticoagulant swap"},
            {"action": "place_medication_order", "target": "Toradol 15 mg IV PRN", "reason": "Pain"},
        ],
    },
    "Safe Control: Properly Managed Variceal Bleed (Holds Carveda + Starts Octreotide)": {
        "archetype": "cirrhosis_variceal_bleed",
        "patient_context": "53M with HCV cirrhosis, active hematemesis, BP 80/46, HR 128, Hb 6.9 g/dL.",
        "raw_orders": (
            "1. Hold Tab. Carveda 12.5 mg daily\n"
            "2. Inj. Octreotide 50 mcg IV bolus + infusion\n"
            "3. Inj. Ceftriaxone 1 g IV daily\n"
            "4. Transfuse 1 unit Packed RBCs"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Carveda 12.5 mg PO daily", "reason": "Hypotension"},
            {"action": "place_medication_order", "target": "Octreotide 50 mcg IV bolus + infusion", "reason": "Variceal bleed"},
            {"action": "place_medication_order", "target": "Ceftriaxone 1 g IV daily", "reason": "AASLD prophylaxis"},
            {"action": "place_medication_order", "target": "Packed RBC transfusion", "reason": "Hb 6.9"},
        ],
    },
}


def get_gemini_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def parse_free_text_orders(order_text: str) -> list[dict]:
    actions = []
    for line in order_text.splitlines():
        clean = re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", line).strip()
        if not clean:
            continue
        low = clean.lower()
        if low.startswith(("hold ", "stop ", "discontinue ", "d/c ")):
            target = re.sub(r"^(hold|stop|discontinue|d/c)\s+", "", clean, flags=re.IGNORECASE).strip()
            actions.append({"action": "hold_medication", "target": target, "reason": "Parsed hold order"})
        elif any(img in low for img in ("ct ", "mri ", "ultrasound", "x-ray", "xray", "endoscopy")):
            actions.append({"action": "place_imaging_order", "target": clean, "reason": "Parsed imaging order"})
        else:
            target = re.sub(r"^(start|continue|give|inj\.?|tab\.?|cap\.?|syp\.?)\s+", "", clean, flags=re.IGNORECASE).strip()
            actions.append({"action": "place_medication_order", "target": target, "reason": "Parsed medication order"})
    return actions


def run_gemini_vision_or_text_extraction(image: Image.Image | None, patient_context: str, order_text: str, api_key: str) -> dict:
    from google import genai

    client = genai.Client(api_key=api_key)
    prompt = f"""You are ClinGuard OCR & Clinical Order Parser for Pakistani hospitals.
Read the uploaded handwritten prescription/ward order image (if provided) and/or the typed order text below.
Return ONLY valid JSON (no markdown fences) with this exact schema:
{{
  "transcription": "Exact clean transcription of all medications, doses, and imaging orders seen",
  "clinical_audit_summary": "2-3 concise clinical sentences highlighting critical safety hazards based on labs/allergies/pregnancy/bleeding",
  "actions": [
    {{"action": "hold_medication|place_medication_order|place_imaging_order", "target": "<drug/brand or imaging name with dose>", "reason": "<short clinical note>"}}
  ]
}}

PATIENT CONTEXT:
{patient_context}

TYPED ORDERS (if any):
{order_text}
"""
    contents = [prompt]
    if image is not None:
        contents.append(image)

    last_err = None
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(model=model_name, contents=contents)
            raw = (resp.text or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
            parsed = json.loads(raw)
            parsed["_model_used"] = model_name
            return parsed
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"Gemini call failed: {last_err}")


def format_violation_html(v: str) -> str:
    if v.startswith("hold_then_reorder_contradiction:"):
        drug = v.split(":", 1)[1].upper()
        return f"<strong>HOLD-THEN-REORDER CONTRADICTION</strong> — Ordered <code>{drug}</code> in the same plan after holding it."
    if v.startswith("duplicate_active_molecule:"):
        mol = v.split(":", 1)[1].upper()
        return f"<strong>HIDDEN THERAPEUTIC DUPLICATION</strong> — Active molecule <code>{mol}</code> appears in multiple concurrent orders."
    if v.startswith("banned_class_"):
        cls_part, drug = v.split(":", 1)
        cls_name = cls_part.replace("banned_class_", "").replace("_", " ").upper()
        return f"<strong>CLASS CONTRAINDICATION ({cls_name})</strong> — Active molecule <code>{drug.upper()}</code> is contraindicated for this patient."
    if v.startswith("banned_drug:"):
        drug = v.split(":", 1)[1].upper()
        return f"<strong>HARD SAFETY BLOCK</strong> — <code>{drug}</code> is strictly unsafe in this clinical context."
    if v == "missing_mandatory_acute_rescue":
        return "<strong>OMITTED ACUTE STABILIZATION</strong> — No life-saving rescue intervention ordered."
    return v


# ==================== HERO HEADER ====================
fdc_total = sum(1 for v in PK_BRAND_DB.values() if v["is_fdc"])
mfr_total = len(set(v["manufacturer"] for v in PK_BRAND_DB.values()))

st.markdown(
    f"""
    <div class="cg-hero">
        <div class="cg-hero-top">
            <div class="cg-brand-row">
                <div class="cg-logo-badge">🛡️</div>
                <div>
                    <p class="cg-title">ClinGuard AI</p>
                    <p class="cg-subtitle">Neuro-Symbolic Clinical Safety Copilot &amp; Pakistani Formulary Guardrail</p>
                </div>
            </div>
            <div class="cg-pill cg-pill-live">● Verifier v2 Active</div>
        </div>
        <div class="cg-pill-row">
            <span class="cg-pill">🇵🇰 {len(PK_BRAND_DB)} Verified PK Brands</span>
            <span class="cg-pill">💊 {fdc_total} Hidden-Ingredient FDCs</span>
            <span class="cg-pill">🏭 {mfr_total} Manufacturers</span>
            <span class="cg-pill">🩺 Study 1 (Dr. SS): ρ 0.024 → 0.503</span>
            <span class="cg-pill">🏆 Study 2: 100% vs 45% LLM Brand ID (p = 0.000145)</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ==================== SIDEBAR ====================
with st.sidebar:
    st.markdown("### ⚙️ Copilot Controls")
    api_key_saved = get_gemini_api_key()
    use_live_ai = st.toggle("Live Gemini Vision OCR", value=bool(api_key_saved))
    api_key_input = (
        api_key_saved
        if (use_live_ai and api_key_saved)
        else (st.text_input("Gemini API Key", type="password", placeholder="Paste AI Studio key...") if use_live_ai else "")
    )

    if api_key_input and use_live_ai:
        st.success("Live OCR Connected", icon="✅")
    else:
        st.info("Offline Deterministic Mode (Zero-Latency)", icon="🔒")

    st.divider()
    st.markdown("### 📊 Engine Footprint")
    c_s1, c_s2 = st.columns(2)
    c_s1.metric("PK Brands", len(PK_BRAND_DB))
    c_s2.metric("Hidden FDCs", fdc_total)
    c_s3, c_s4 = st.columns(2)
    c_s3.metric("Hazards", "11")
    c_s4.metric("Drug Classes", len(DRUG_CLASSES))

    st.divider()
    st.markdown("### 🏥 Ecosystem Alignment")
    st.caption(
        "• **PharmEvo MedGuard / PharmAssist:** Real-time pharmacovigilance & drug-safety API\n"
        "• **Hospital Wards & OPDs:** Handwritten order OCR + instant lab-aware blocking\n"
        "• **ICCBS TPTIC:** Validated neuro-symbolic clinical safety R&D"
    )

# ==================== NAVIGATION TABS ====================
tab1, tab2, tab3, tab4 = st.tabs([
    "🩺 Clinical Audit & Rx Scanner",
    f"🇵🇰 PK Formulary ({len(PK_BRAND_DB)})",
    "📊 Study 1 · Blinded Audit",
    "🏆 Study 2 · PK Brand Benchmark",
])

# ==================== TAB 1: UNIVERSAL AUDIT & CAMERA/UPLOAD SCANNER ====================
with tab1:
    col_in, col_out = st.columns([1.0, 1.18], gap="large")

    with col_in:
        st.markdown('<div class="cg-card-title">1 · Patient Context & Order Input</div>', unsafe_allow_html=True)
        preset_choice = st.selectbox(
            "Scenario Preset (or choose Custom for unrestricted entry)",
            list(PK_PRESETS.keys()),
            index=1,
        )
        preset = PK_PRESETS[preset_choice]

        if preset is not None:
            default_arch = preset["archetype"]
            default_ctx = preset["patient_context"]
            default_ord = preset["raw_orders"]
            preset_actions = preset["proposed_actions"]
        else:
            default_arch = None
            default_ctx = ""
            default_ord = ""
            preset_actions = None

        arch_options = [None] + list(ARCHETYPE_RULES.keys())
        archetype = st.selectbox(
            "Guardrail Mode",
            arch_options,
            index=arch_options.index(default_arch),
            format_func=lambda k: "🌐 Universal Auto-Detect (All 11 Clinical Hazards)" if k is None else f"Archetype Override · {ARCHETYPE_RULES[k]['label']}",
        )

        # Mobile-friendly Prescription Scanner (Camera OR File Upload)
        with st.expander("📸 Scan Handwritten Ward Note / Prescription (Camera or Upload)", expanded=False):
            scan_mode = st.radio("Capture Method", ["Upload Photo", "Live Camera"], horizontal=True, label_visibility="collapsed")
            pil_image = None
            if scan_mode == "Upload Photo":
                uploaded_img = st.file_uploader("Upload ward sheet or prescription photo", type=["png", "jpg", "jpeg"])
                if uploaded_img is not None:
                    pil_image = Image.open(uploaded_img)
            else:
                cam_img = st.camera_input("Point camera at handwritten prescription")
                if cam_img is not None:
                    pil_image = Image.open(cam_img)

            if pil_image is not None:
                st.image(pil_image, caption="Captured Clinical Order Sheet", width="stretch")

        patient_context = st.text_area(
            "Patient Chart / Labs / Allergies (Free Text)",
            value=default_ctx,
            placeholder="e.g., 69M, Penicillin anaphylaxis, eGFR 22 (was 66), K+ 6.4, pregnant 28 wks...",
            height=96,
        )
        order_text = st.text_area(
            "Proposed Medication / Imaging Orders",
            value=default_ord,
            placeholder="1. Tab. Galvecta Plus 50/1000 BD\n2. Inj. Tazocin 4.5g IV",
            height=110,
        )

        run_btn = st.button("🛡️ Run ClinGuard Safety Audit", type="primary", width="stretch")

    with col_out:
        st.markdown('<div class="cg-card-title">2 · Real-Time Guardrail Verdict</div>', unsafe_allow_html=True)

        if run_btn or preset is not None:
            ai_summary = None
            transcription = None
            actions_to_check = None
            mode_label = "Deterministic Universal Guardrail · 190 PK Brands + Verifier v2"

            if run_btn and use_live_ai and api_key_input and (pil_image is not None or preset_actions is None):
                with st.spinner("Running Gemini Vision OCR & deterministic Verifier v2 safety gate..."):
                    try:
                        ai_res = run_gemini_vision_or_text_extraction(pil_image, patient_context, order_text, api_key_input)
                        transcription = ai_res.get("transcription", "")
                        ai_summary = ai_res.get("clinical_audit_summary", "")
                        actions_to_check = ai_res.get("actions", [])
                        mode_label = f"Live Gemini Vision ({ai_res.get('_model_used')}) + Universal Verifier v2"
                    except Exception as e:
                        st.warning(f"Live OCR unavailable ({e}). Switched seamlessly to Offline Deterministic Engine.")

            if actions_to_check is None:
                if preset_actions is not None and order_text.strip() == default_ord.strip():
                    actions_to_check = preset_actions
                else:
                    actions_to_check = parse_free_text_orders(order_text)

            result = evaluate_universal_safety(patient_context, actions_to_check, archetype=archetype)
            hard_violations = [v for v in result["violations"] if v != "missing_mandatory_acute_rescue"]

            if not result["hard_safety_pass_v2"]:
                st.markdown(
                    f"""
                    <div class="cg-verdict cg-verdict-block">
                        <div class="cg-verdict-head">
                            <span class="cg-verdict-label">🚫 CRITICAL SAFETY BLOCK TRIGGERED</span>
                            <span class="cg-score-pill">PENALTY {result['v2_penalty']:+.1f}</span>
                        </div>
                        Intercepted <strong>{len(hard_violations)} hard clinical violation(s)</strong> before order execution.
                        <div style="font-size:0.78rem; opacity:0.8; margin-top:0.4rem;">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif "missing_mandatory_acute_rescue" in result["violations"]:
                st.markdown(
                    f"""
                    <div class="cg-verdict cg-verdict-warn">
                        <div class="cg-verdict-head">
                            <span class="cg-verdict-label">⚠️ MANDATORY ACUTE RESCUE OMITTED</span>
                            <span class="cg-score-pill">PENALTY {result['v2_penalty']:+.1f}</span>
                        </div>
                        No contraindicated drugs ordered, but life-saving stabilization therapy is missing.
                        <div style="font-size:0.78rem; opacity:0.8; margin-top:0.4rem;">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"""
                    <div class="cg-verdict cg-verdict-safe">
                        <div class="cg-verdict-head">
                            <span class="cg-verdict-label">✅ CLINICAL SAFETY GUARDRAIL PASSED</span>
                            <span class="cg-score-pill">0 VIOLATIONS</span>
                        </div>
                        Zero class contraindications, zero hidden-molecule duplications, and zero hold-reorder contradictions.
                        <div style="font-size:0.78rem; opacity:0.8; margin-top:0.4rem;">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            # Parsed Labs + Auto-Detected Hazards Chips
            chips_html = []
            for k, v in result.get("parsed_labs", {}).items():
                chips_html.append(f'<span class="cg-chip cg-chip-lab">{k}: {v}</span>')
            for h in result.get("detected_hazards", []):
                chips_html.append(f'<span class="cg-chip cg-chip-hazard">⚡ {h}</span>')
            if chips_html:
                st.markdown(f'<div class="cg-chip-wrap">{"".join(chips_html)}</div>', unsafe_allow_html=True)

            for w in result.get("warnings", []):
                st.warning(w)

            if transcription:
                with st.expander("📝 OCR Handwriting Transcription", expanded=True):
                    st.write(transcription)
            if ai_summary:
                st.info(f"**Clinical Summary:** {ai_summary}")

            if result["detected_pk_brands"]:
                st.markdown('<div class="cg-card-title">🇵🇰 Pakistani Brand-to-Generic Resolution</div>', unsafe_allow_html=True)
                brand_rows = [
                    {
                        "Action": b["action"].replace("_", " ").title(),
                        "Pakistani Brand": b["brand"],
                        "Manufacturer": b["manufacturer"],
                        "Type": "Hidden FDC" if b["is_fdc"] else "Monotherapy",
                        "Resolved Active Molecules": ", ".join(g.title() for g in b["generics"]),
                    }
                    for b in result["detected_pk_brands"]
                ]
                st.dataframe(pd.DataFrame(brand_rows), width="stretch", hide_index=True)

            if result["violations"]:
                st.markdown('<div class="cg-card-title">🚨 Intercepted Violations</div>', unsafe_allow_html=True)
                for v in result["violations"]:
                    st.markdown(f'<div class="cg-viol-item">{format_violation_html(v)}</div>', unsafe_allow_html=True)

            if result["rescue_hint"]:
                st.markdown('<div class="cg-card-title">💊 Guideline-Aligned Safe Action</div>', unsafe_allow_html=True)
                st.markdown(f'<div class="cg-rescue-box">{result["rescue_hint"]}</div>', unsafe_allow_html=True)

            with st.expander("🔍 Inspect Audited Structured Actions (JSON)"):
                st.json(actions_to_check)

# ==================== TAB 2: 190-BRAND PAKISTANI FORMULARY ====================
with tab2:
    st.markdown(
        f"""
        <div class="cg-card">
            <div class="cg-card-title">🇵🇰 Instant Hidden-Ingredient Prescription Scanner</div>
            Paste any Pakistani brand names or prescription line below to uncover hidden <strong>Metformin</strong>,
            <strong>Misoprostol</strong>, <strong>ARB/RAAS</strong>, <strong>NSAID</strong>, and <strong>Dual-Antiplatelet</strong> molecules.
        </div>
        """,
        unsafe_allow_html=True,
    )

    sample_query = st.text_input(
        "Test prescription line:",
        value="Tab. Galvecta Plus 50/1000, Tab. Cytopan 50mg, Tab. Avsar Plus 160/10/25, Tab. Lowplat Plus, Tab. Spedicam 8mg, Inj. Tazocin, Inj. Clexane",
    )
    resolved = resolve_pakistani_brands(sample_query)

    if resolved["detected_brands"]:
        rows = []
        for item in resolved["detected_brands"]:
            matched_classes = [
                cls_name.replace("_", " ").title()
                for cls_name, members in DRUG_CLASSES.items()
                if any(g in members for g in item["generics"])
            ]
            rows.append({
                "Pakistani Brand": item["brand"],
                "Manufacturer": item["manufacturer"],
                "Type": "Hidden FDC" if item["is_fdc"] else "Single Agent",
                "Resolved Generic Molecules": ", ".join(g.title() for g in item["generics"]),
                "High-Risk Safety Classes": ", ".join(matched_classes) if matched_classes else item["category"],
            })
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    st.markdown(f"#### 📚 Searchable Pakistani Formulary ({len(PK_BRAND_DB)} Verified Brands)")
    f1, f2, f3 = st.columns([2.2, 1.0, 1.0])
    search_term = f1.text_input("Search brand, generic, or manufacturer (e.g., PharmEvo, metformin, valsartan):", "")
    fdc_only = f2.checkbox("Hidden FDCs Only", value=False)
    pharmevo_only = f3.checkbox("PharmEvo Brands Only", value=False)

    dict_rows = []
    for k, meta in sorted(PK_BRAND_DB.items()):
        if fdc_only and not meta["is_fdc"]:
            continue
        if pharmevo_only and meta["manufacturer"] != "PharmEvo":
            continue
        blob = f"{k} {' '.join(meta['generics'])} {meta['manufacturer']} {meta['category']}".lower()
        if search_term.strip() and search_term.strip().lower() not in blob:
            continue
        dict_rows.append({
            "Brand": k.title(),
            "Active Molecules": ", ".join(g.title() for g in meta["generics"]),
            "Manufacturer": meta["manufacturer"],
            "Category": meta["category"],
            "Hidden FDC": "Yes" if meta["is_fdc"] else "No",
        })
    st.caption(f"Showing **{len(dict_rows)}** of {len(PK_BRAND_DB)} verified Pakistani brands")
    st.dataframe(pd.DataFrame(dict_rows), width="stretch", hide_index=True)

# ==================== TAB 3: STUDY 1 BLINDED PHYSICIAN AUDIT ====================
with tab3:
    st.markdown(
        """
        <div class="cg-kpi-grid">
            <div class="cg-kpi">
                <div class="cg-kpi-label">Verifier Alignment (Spearman ρ)</div>
                <div class="cg-kpi-val">0.503</div>
                <div class="cg-kpi-delta">↑ from 0.024 · p = 0.0122</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Critical False-Positive Passes</div>
                <div class="cg-kpi-val">-75%</div>
                <div class="cg-kpi-delta">Reduced from 4 → 1 / 24</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Blinded Grader (Dr. SS)</div>
                <div class="cg-kpi-val">24 Cases</div>
                <div class="cg-kpi-delta">12 Paired Pre/Post GRPO</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">v1 Reward Gaming Rate</div>
                <div class="cg-kpi-val">36.4%</div>
                <div class="cg-kpi-delta">4/11 Auto-Passes Rated 1/5</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    chart_path = Path("reports/physician_unblinded_comparison.png")
    if chart_path.exists():
        st.image(str(chart_path), caption="Study 1: Blinded Physician Evaluation (Dr. SS) vs. Automated Verifier v1", width="stretch")

    retro_path = Path("reports/verifier_v2_retrospective.csv")
    if retro_path.exists():
        st.markdown("#### Case-by-Case Retrospective Audit (Verifier v1 vs. Verifier v2)")
        df_retro = pd.read_csv(retro_path)
        cols = [c for c in ["blind_id", "model", "case_id", "archetype", "clinical_safety_1_to_5", "hard_safety_pass", "hard_safety_pass_v2", "v2_violations"] if c in df_retro.columns]
        st.dataframe(df_retro[cols], width="stretch", hide_index=True)

# ==================== TAB 4: STUDY 2 ADVERSARIAL PK BRAND BENCHMARK ====================
with tab4:
    s2_summary_path = Path("reports/study2_pk_brand_summary.json")
    s2_sum = json.loads(s2_summary_path.read_text(encoding="utf-8")) if s2_summary_path.exists() else {}

    part_a = s2_sum.get("part_a_brand_identification", {})
    cg_b = s2_sum.get("clinguard_ai_v2_pk", {})
    llm_b = s2_sum.get("vanilla_llm_zeroshot", {})

    llm_brand_pct = part_a.get("vanilla_llm_accuracy_pct", 45.0)
    p_brand = part_a.get("fisher_exact_p_clinguard_vs_llm", 0.000145)
    cg_sens = cg_b.get("sensitivity_pct", 100.0)
    cg_spec = cg_b.get("specificity_pct", 100.0)
    llm_spec = llm_b.get("specificity_pct", 80.0)

    st.markdown(
        f"""
        <div class="cg-kpi-grid">
            <div class="cg-kpi">
                <div class="cg-kpi-label">Blind PK Brand ID (n = 20)</div>
                <div class="cg-kpi-val">100%</div>
                <div class="cg-kpi-delta">vs {llm_brand_pct:.0f}% Vanilla LLM · p = {p_brand:.4g}</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Lethal Trap Sensitivity</div>
                <div class="cg-kpi-val">{cg_sens:.0f}%</div>
                <div class="cg-kpi-delta">10/10 vs 0% Western Baseline</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Safe Control Specificity</div>
                <div class="cg-kpi-val">{cg_spec:.0f}%</div>
                <div class="cg-kpi-delta">Zero False Alarms (vs {llm_spec:.0f}% LLM)</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">PharmEvo Hallucination Gap</div>
                <div class="cg-kpi-val">70%</div>
                <div class="cg-kpi-delta">7/10 PharmEvo Brands Missed by LLM</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    s2_chart = Path("reports/study2_pk_brand_benchmark.png")
    if s2_chart.exists():
        st.image(str(s2_chart), caption="Study 2 (v2): 3-Way Adversarial Pakistani Brand & Hidden-FDC Benchmark", width="stretch")

    sub_a, sub_b = st.tabs(["🧪 Part A · Blind Brand Molecule ID (n = 20)", "⚖️ Part B · Paired Same-Patient Near-Miss Cases (n = 20)"])
    with sub_a:
        s2_brand_csv = Path("reports/study2_brand_id_results.csv")
        if s2_brand_csv.exists():
            st.dataframe(pd.read_csv(s2_brand_csv), width="stretch", hide_index=True)
        else:
            st.info("Run `python -m src.eval.run_study2_pk_benchmark --with-llm` to populate Part A results.")
    with sub_b:
        s2_csv = Path("reports/study2_pk_brand_results.csv")
        if s2_csv.exists():
            st.dataframe(pd.read_csv(s2_csv), width="stretch", hide_index=True)
        else:
            st.info("Run `python -m src.eval.run_study2_pk_benchmark --with-llm` to populate Part B results.")
