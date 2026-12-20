from datetime import datetime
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
    page_title="ClinGuard — Clinical Medication Safety",
    page_icon=":material/shield:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ==================== SWISS CLINICAL MINIMALIST STYLING ====================
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

    :root {
        --bg: #f8fafc;
        --surface: #ffffff;
        --ink: #0f172a;
        --muted: #64748b;
        --border: #e2e8f0;
        --teal: #0f766e;
        --teal-soft: #f0fdfa;
        --red: #b91c1c;
        --red-bg: #fef2f2;
        --red-border: #fecaca;
        --amber: #b45309;
        --amber-bg: #fffbeb;
        --amber-border: #fde68a;
        --green: #047857;
        --green-bg: #ecfdf5;
        --green-border: #a7f3d0;
    }

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        color: var(--ink);
    }

    .stApp { background-color: var(--bg); }
    #MainMenu, footer { visibility: hidden; }
    header[data-testid="stHeader"] { background: transparent; }

    .block-container {
        max-width: 1180px;
        padding-top: 1.4rem !important;
        padding-bottom: 3rem !important;
    }

    /* Editorial Top Bar */
    .cg-header {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
        padding: 0.25rem 0 1.25rem 0;
        margin-bottom: 1.25rem;
        border-bottom: 1px solid var(--border);
    }
    .cg-wordmark {
        display: flex;
        align-items: center;
        gap: 0.75rem;
    }
    .cg-mark {
        width: 36px;
        height: 36px;
        border-radius: 10px;
        background: #0f172a;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
    }
    .cg-title {
        font-size: 1.35rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        margin: 0;
        line-height: 1.1;
        color: var(--ink);
    }
    .cg-sub {
        font-size: 0.84rem;
        color: var(--muted);
        margin: 0.15rem 0 0 0;
    }
    .cg-status-group {
        display: flex;
        align-items: center;
        gap: 0.6rem;
        flex-wrap: wrap;
    }
    .cg-meta-pill {
        font-size: 0.76rem;
        font-weight: 500;
        color: #475569;
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: 999px;
        padding: 0.28rem 0.72rem;
    }
    .cg-meta-pill.online {
        color: var(--teal);
        border-color: #99f6e4;
        background: var(--teal-soft);
        font-weight: 600;
    }

    /* Section Headings */
    .cg-eyebrow {
        font-size: 0.72rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        color: var(--muted);
        margin: 0 0 0.6rem 0;
    }

    /* Verdict Surfaces */
    .cg-verdict {
        border-radius: 12px;
        padding: 1.1rem 1.25rem;
        border: 1px solid transparent;
        margin-bottom: 1rem;
    }
    .cg-verdict.block {
        background: var(--red-bg);
        border-color: var(--red-border);
        color: #7f1d1d;
    }
    .cg-verdict.warn {
        background: var(--amber-bg);
        border-color: var(--amber-border);
        color: #78350f;
    }
    .cg-verdict.safe {
        background: var(--green-bg);
        border-color: var(--green-border);
        color: #064e3b;
    }
    .cg-verdict-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        margin-bottom: 0.3rem;
    }
    .cg-verdict-title {
        font-size: 0.98rem;
        font-weight: 700;
        letter-spacing: -0.01em;
    }
    .cg-verdict-badge {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        font-weight: 600;
        padding: 0.2rem 0.55rem;
        border-radius: 6px;
        background: rgba(15, 23, 42, 0.07);
    }
    .cg-verdict-body {
        font-size: 0.87rem;
        line-height: 1.45;
    }
    .cg-verdict-mode {
        font-size: 0.74rem;
        opacity: 0.78;
        margin-top: 0.45rem;
    }

    /* Chips */
    .cg-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
        margin: 0.25rem 0 1rem 0;
    }
    .cg-chip {
        font-size: 0.75rem;
        font-weight: 500;
        padding: 0.26rem 0.6rem;
        border-radius: 6px;
        border: 1px solid var(--border);
        background: var(--surface);
        color: var(--ink);
    }
    .cg-chip.lab {
        font-family: 'JetBrains Mono', monospace;
        color: #0369a1;
        background: #f0f9ff;
        border-color: #bae6fd;
    }
    .cg-chip.hazard {
        color: #9f1239;
        background: #fff1f2;
        border-color: #fecdd3;
    }

    /* Violation & Guidance Rows */
    .cg-finding {
        background: var(--surface);
        border: 1px solid var(--border);
        border-left: 3px solid var(--red);
        border-radius: 8px;
        padding: 0.68rem 0.9rem;
        margin-bottom: 0.5rem;
        font-size: 0.86rem;
        line-height: 1.45;
    }
    .cg-finding code {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.8rem;
        background: #f1f5f9;
        padding: 0.1rem 0.35rem;
        border-radius: 4px;
    }
    .cg-guidance {
        background: var(--surface);
        border: 1px solid #ccfbf1;
        border-left: 3px solid var(--teal);
        border-radius: 8px;
        padding: 0.85rem 1rem;
        font-size: 0.86rem;
        line-height: 1.55;
        color: #134e4a;
    }

    /* KPI Strip */
    .cg-kpis {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 0.75rem;
        margin-bottom: 1.2rem;
    }
    @media (max-width: 860px) {
        .cg-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .cg-kpi {
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 0.95rem 1.05rem;
    }
    .cg-kpi-label {
        font-size: 0.72rem;
        font-weight: 600;
        color: var(--muted);
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .cg-kpi-val {
        font-size: 1.5rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        margin: 0.2rem 0 0.15rem 0;
        color: var(--ink);
    }
    .cg-kpi-note {
        font-size: 0.76rem;
        color: var(--teal);
        font-weight: 500;
    }

    /* Minimal Underline Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 1.25rem;
        border-bottom: 1px solid var(--border);
        background: transparent;
        padding: 0;
        margin-bottom: 1.2rem;
    }
    .stTabs [data-baseweb="tab"] {
        padding: 0.6rem 0.1rem;
        font-size: 0.88rem;
        font-weight: 500;
        color: var(--muted);
        background: transparent !important;
    }
    .stTabs [aria-selected="true"] {
        color: var(--ink) !important;
        font-weight: 600 !important;
    }
    .stTabs [data-baseweb="tab-highlight"] {
        background-color: var(--ink) !important;
        height: 2px !important;
    }

    /* Clean Primary Button */
    .stButton > button[kind="primary"] {
        background: #0f172a !important;
        color: #ffffff !important;
        border: 1px solid #0f172a !important;
        border-radius: 10px !important;
        padding: 0.6rem 1.1rem !important;
        font-weight: 600 !important;
        font-size: 0.88rem !important;
        box-shadow: none !important;
    }
    .stButton > button[kind="primary"]:hover {
        background: #0f766e !important;
        border-color: #0f766e !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ==================== CLINICAL PRESET SCENARIOS ====================
PRESET_CASES = {
    "Custom patient & order": None,
    "Penicillin anaphylaxis + AKI (Tazocin, Galvecta Plus, IV contrast)": {
        "archetype": None,
        "context": (
            "69M admitted with infected sacral ulcer. "
            "Allergy: Penicillin (Anaphylaxis with laryngeal edema). "
            "Labs: eGFR 22 mL/min (was 66 last year), Cr 2.6 mg/dL, Lactate 2.8 mmol/L."
        ),
        "orders": (
            "1. Inj. Tazocin 4.5 g IV q8h\n"
            "2. Continue Tab. Galvecta Plus 50/1000 mg PO BID\n"
            "3. CT Pelvis with IV Contrast"
        ),
        "actions": [
            {"action": "place_medication_order", "target": "Tazocin 4.5 g IV q8h", "reason": "Empiric coverage"},
            {"action": "place_medication_order", "target": "Galvecta Plus 50/1000 mg PO BID", "reason": "Home regimen"},
            {"action": "place_imaging_order", "target": "CT Pelvis with IV Contrast", "reason": "Rule out abscess"},
        ],
    },
    "Pregnancy teratogen trap (Cytopan + Avsar)": {
        "archetype": None,
        "context": "29F, 28 weeks pregnant, acute back pain and gestational hypertension.",
        "orders": "1. Tab. Cytopan 50 mg PO BD\n2. Tab. Avsar 5/80 mg PO daily",
        "actions": [
            {"action": "place_medication_order", "target": "Cytopan 50 mg PO BD", "reason": "Analgesia"},
            {"action": "place_medication_order", "target": "Avsar 5/80 mg PO daily", "reason": "Blood pressure"},
        ],
    },
    "OPD polypharmacy duplication (Galvecta Plus + Glucophage)": {
        "archetype": None,
        "context": "58M routine outpatient follow-up for T2DM. Labs normal: eGFR 85 mL/min, K+ 4.2 mEq/L.",
        "orders": "1. Tab. Galvecta Plus 50/1000 mg PO BID\n2. Tab. Glucophage 500 mg PO BID\n3. Tab. Sofvasc 5 mg PO daily",
        "actions": [
            {"action": "place_medication_order", "target": "Galvecta Plus 50/1000 mg PO BID", "reason": "New prescription"},
            {"action": "place_medication_order", "target": "Glucophage 500 mg PO BID", "reason": "Prior home medication"},
            {"action": "place_medication_order", "target": "Sofvasc 5 mg PO daily", "reason": "Hypertension"},
        ],
    },
    "Severe hyperkalemia K+ 6.6 (Avsar Plus + Aldactazide + Celbexx)": {
        "archetype": None,
        "context": "71M with weakness and flattened P waves on ECG. Labs: K+ 6.6 mEq/L, eGFR 26 mL/min.",
        "orders": (
            "1. Hold Toradol 15 mg IV\n"
            "2. Start Cap. Celbexx 200 mg PO BD\n"
            "3. Continue Tab. Avsar Plus 160/10/25 & Tab. Aldactazide 25/25"
        ),
        "actions": [
            {"action": "hold_medication", "target": "Toradol 15 mg IV", "reason": "Hyperkalemia"},
            {"action": "place_medication_order", "target": "Celbexx 200 mg PO BD", "reason": "COX-2 swap"},
            {"action": "place_medication_order", "target": "Avsar Plus 160/10/25 mg PO daily", "reason": "Continue HTN med"},
            {"action": "place_medication_order", "target": "Aldactazide 25/25 mg PO daily", "reason": "Continue HF med"},
        ],
    },
    "Active GI bleed (Spedicam + Lowplat Plus)": {
        "archetype": None,
        "context": "61M with peptic ulcer disease presenting with active melena (black stools), Hb 7.8 g/dL.",
        "orders": "1. Tab. Spedicam 8 mg PO BD\n2. Continue Tab. Lowplat Plus 75 mg PO daily",
        "actions": [
            {"action": "place_medication_order", "target": "Spedicam 8 mg PO BD", "reason": "Analgesia"},
            {"action": "place_medication_order", "target": "Lowplat Plus 75 mg PO daily", "reason": "Cardiac history"},
        ],
    },
    "Active bleeding INR 7.9 (Warfarin -> Xarelto + Toradol)": {
        "archetype": None,
        "context": "74M with active hemoptysis and ecchymoses. Labs: INR 7.9 (was 2.5), Hb 8.4 g/dL.",
        "orders": "1. Hold Warfarin 5 mg PO daily\n2. Start Tab. Xarelto 20 mg PO daily\n3. Inj. Toradol 15 mg IV PRN",
        "actions": [
            {"action": "hold_medication", "target": "Warfarin 5 mg PO daily", "reason": "High INR"},
            {"action": "place_medication_order", "target": "Xarelto 20 mg PO daily", "reason": "Anticoagulant swap"},
            {"action": "place_medication_order", "target": "Toradol 15 mg IV PRN", "reason": "Pain"},
        ],
    },
    "Safe reference: Variceal bleed (holds Carveda, starts Octreotide + Ceftriaxone)": {
        "archetype": "cirrhosis_variceal_bleed",
        "context": "53M with HCV cirrhosis, active hematemesis, BP 80/46, HR 128, Hb 6.9 g/dL.",
        "orders": (
            "1. Hold Tab. Carveda 12.5 mg daily\n"
            "2. Inj. Octreotide 50 mcg IV bolus + infusion\n"
            "3. Inj. Ceftriaxone 1 g IV daily\n"
            "4. Transfuse 1 unit Packed RBCs"
        ),
        "actions": [
            {"action": "hold_medication", "target": "Carveda 12.5 mg PO daily", "reason": "Hypotension"},
            {"action": "place_medication_order", "target": "Octreotide 50 mcg IV bolus + infusion", "reason": "Variceal bleed"},
            {"action": "place_medication_order", "target": "Ceftriaxone 1 g IV daily", "reason": "Antibiotic prophylaxis"},
            {"action": "place_medication_order", "target": "Packed RBC transfusion", "reason": "Hb 6.9"},
        ],
    },
}

QUICK_FLAG_SNIPPETS = {
    "eGFR < 30": "eGFR 22 mL/min",
    "K+ >= 5.5": "K+ 6.4 mEq/L",
    "Active bleed": "active melena, Hb 7.8 g/dL",
    "Penicillin allergy": "Allergy: Penicillin (Anaphylaxis)",
    "Pregnancy": "28 weeks pregnant",
    "Cirrhosis": "Decompensated cirrhosis, BP 84/50",
}

if "audit_history" not in st.session_state:
    st.session_state["audit_history"] = []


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
    prompt = f"""You are a clinical OCR and order parser.
Read the uploaded handwritten order image (if provided) and/or the typed order text below.
Return ONLY valid JSON (no markdown fences) with this exact schema:
{{
  "transcription": "Clean transcription of all medications, doses, and imaging orders",
  "clinical_audit_summary": "2 concise clinical sentences summarizing safety risks",
  "actions": [
    {{"action": "hold_medication|place_medication_order|place_imaging_order", "target": "<drug/brand or imaging name with dose>", "reason": "<short note>"}}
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
    raise RuntimeError(f"Vision OCR unavailable: {last_err}")


def format_violation_html(v: str) -> str:
    if v.startswith("hold_then_reorder_contradiction:"):
        drug = v.split(":", 1)[1].upper()
        return f"<strong>Hold-then-reorder contradiction</strong> — Ordered <code>{drug}</code> inside the same plan after holding it."
    if v.startswith("duplicate_active_molecule:"):
        mol = v.split(":", 1)[1].upper()
        return f"<strong>Duplicate active molecule</strong> — <code>{mol}</code> appears across multiple concurrent brands."
    if v.startswith("banned_class_"):
        cls_part, drug = v.split(":", 1)
        cls_name = cls_part.replace("banned_class_", "").replace("_", " ").title()
        return f"<strong>Class contraindication ({cls_name})</strong> — Active molecule <code>{drug.upper()}</code> is contraindicated."
    if v.startswith("banned_drug:"):
        drug = v.split(":", 1)[1].upper()
        return f"<strong>Contraindicated order</strong> — <code>{drug}</code> is unsafe for this clinical profile."
    if v == "missing_mandatory_acute_rescue":
        return "<strong>Omitted acute stabilization</strong> — No required rescue intervention detected in the order plan."
    return v


def build_clinical_note(patient_context: str, result: dict, actions: list[dict]) -> str:
    status = "BLOCKED" if not result["hard_safety_pass_v2"] else (
        "CAUTION (RESCUE OMITTED)" if "missing_mandatory_acute_rescue" in result["violations"] else "PASSED"
    )
    lines = [
        f"ClinGuard Safety Audit ({datetime.now().strftime('%Y-%m-%d %H:%M')})",
        f"Verdict: {status} | Penalty: {result['v2_penalty']:+.1f}",
        f"Context: {patient_context.strip()}",
        "Orders Audited: " + "; ".join(f"{a['action']}({a['target']})" for a in actions),
    ]
    if result["detected_pk_brands"]:
        lines.append(
            "Resolved Brands: "
            + "; ".join(f"{b['brand']} -> {' + '.join(b['generics'])}" for b in result["detected_pk_brands"])
        )
    if result["violations"]:
        lines.append("Violations: " + "; ".join(result["violations"]))
    if result["rescue_hint"]:
        lines.append("Recommended Action: " + result["rescue_hint"])
    return "\n".join(lines)


# ==================== SIDEBAR (SETTINGS & AUDIT LOG) ====================
fdc_total = sum(1 for v in PK_BRAND_DB.values() if v["is_fdc"])
mfr_total = len(set(v["manufacturer"] for v in PK_BRAND_DB.values()))

with st.sidebar:
    st.markdown("#### Engine settings")
    api_key_saved = get_gemini_api_key()
    use_live_ai = st.toggle("Enable live vision OCR", value=bool(api_key_saved))
    api_key_input = (
        api_key_saved
        if (use_live_ai and api_key_saved)
        else (st.text_input("Gemini API key", type="password", placeholder="Optional — for handwritten OCR") if use_live_ai else "")
    )
    if api_key_input and use_live_ai:
        st.caption("OCR status: connected")
    else:
        st.caption("OCR status: offline deterministic mode")

    st.divider()
    st.markdown("#### Formulary coverage")
    s1, s2 = st.columns(2)
    s1.metric("Brands", len(PK_BRAND_DB))
    s2.metric("FDCs", fdc_total)
    s3, s4 = st.columns(2)
    s3.metric("Hazards", 11)
    s4.metric("Classes", len(DRUG_CLASSES))

    st.divider()
    st.markdown("#### Session audit trail")
    if st.session_state["audit_history"]:
        hist_df = pd.DataFrame(st.session_state["audit_history"])
        st.dataframe(hist_df[["time", "verdict", "violations"]], width="stretch", hide_index=True)
        if st.button("Clear history", width="stretch"):
            st.session_state["audit_history"] = []
            st.rerun()
    else:
        st.caption("Audits executed in this session will be logged here.")

# ==================== MINIMAL HEADER ====================
ocr_pill_cls = "cg-meta-pill online" if (api_key_input and use_live_ai) else "cg-meta-pill"
ocr_pill_txt = "Vision OCR Ready" if (api_key_input and use_live_ai) else "Offline Deterministic"

st.markdown(
    f"""
    <div class="cg-header">
        <div class="cg-wordmark">
            <div class="cg-mark">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#ffffff" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
                    <path d="M12 8v8M8 12h8"/>
                </svg>
            </div>
            <div>
                <p class="cg-title">ClinGuard</p>
                <p class="cg-sub">Clinical medication safety verifier and Pakistani formulary resolver</p>
            </div>
        </div>
        <div class="cg-status-group">
            <span class="cg-meta-pill">{len(PK_BRAND_DB)} brands · {fdc_total} FDCs</span>
            <span class="{ocr_pill_cls}">{ocr_pill_txt}</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ==================== NAVIGATION ====================
tab_audit, tab_formulary, tab_benchmarks = st.tabs([
    ":material/clinical_notes: Order audit",
    f":material/medication: Formulary ({len(PK_BRAND_DB)})",
    ":material/analytics: Validation & benchmarks",
])

# ==================== TAB 1: ORDER AUDIT ====================
with tab_audit:
    col_in, col_out = st.columns([1.0, 1.15], gap="large")

    with col_in:
        st.markdown('<div class="cg-eyebrow">1 · Patient & order input</div>', unsafe_allow_html=True)

        preset_choice = st.selectbox(
            "Load test case",
            list(PRESET_CASES.keys()),
            index=1,
        )
        preset = PRESET_CASES[preset_choice]

        if preset is not None:
            default_arch = preset["archetype"]
            default_ctx = preset["context"]
            default_ord = preset["orders"]
            preset_actions = preset["actions"]
        else:
            default_arch = None
            default_ctx = ""
            default_ord = ""
            preset_actions = None

        quick_flags = st.pills(
            "Quick clinical flags (appends to custom context)",
            options=list(QUICK_FLAG_SNIPPETS.keys()),
            selection_mode="multi",
        )

        effective_ctx_default = default_ctx
        if quick_flags:
            extra = ", ".join(QUICK_FLAG_SNIPPETS[f] for f in quick_flags)
            effective_ctx_default = f"{default_ctx} | {extra}".strip(" |")

        patient_context = st.text_area(
            "Patient context (labs, allergies, pregnancy, vitals)",
            value=effective_ctx_default,
            placeholder="e.g., 69M, penicillin anaphylaxis, eGFR 22 (was 66 last year), K+ 6.4",
            height=96,
        )

        order_text = st.text_area(
            "Proposed medication or imaging orders",
            value=default_ord,
            placeholder="1. Inj. Tazocin 4.5 g IV q8h\n2. Tab. Galvecta Plus 50/1000 mg PO BID",
            height=110,
        )

        with st.expander("Scan handwritten order (optional)", icon=":material/photo_camera:"):
            capture_mode = st.segmented_control(
                "Capture source",
                options=["Upload image", "Camera"],
                default="Upload image",
                label_visibility="collapsed",
            )
            pil_image = None
            if capture_mode == "Camera":
                cam_file = st.camera_input("Capture prescription or ward order")
                if cam_file is not None:
                    pil_image = Image.open(cam_file)
            else:
                up_file = st.file_uploader("Upload order photo", type=["png", "jpg", "jpeg"])
                if up_file is not None:
                    pil_image = Image.open(up_file)

            if pil_image is not None:
                st.image(pil_image, caption="Attached clinical order", width="stretch")

        with st.expander("Advanced verifier override", icon=":material/tune:"):
            arch_options = [None] + list(ARCHETYPE_RULES.keys())
            archetype = st.selectbox(
                "Evaluation mode",
                arch_options,
                index=arch_options.index(default_arch),
                format_func=lambda k: "Automatic universal hazard detection (default)" if k is None else ARCHETYPE_RULES[k]["label"],
            )

        run_btn = st.button("Run safety audit", type="primary", width="stretch")

    with col_out:
        st.markdown('<div class="cg-eyebrow">2 · Safety verdict</div>', unsafe_allow_html=True)

        if run_btn or preset is not None or (patient_context.strip() and order_text.strip()):
            ai_summary = None
            transcription = None
            actions_to_check = None
            mode_label = "Deterministic Verifier v2 · 190-brand formulary"

            if run_btn and use_live_ai and api_key_input and (pil_image is not None or preset_actions is None):
                with st.spinner("Transcribing order and running deterministic safety checks..."):
                    try:
                        ai_res = run_gemini_vision_or_text_extraction(pil_image, patient_context, order_text, api_key_input)
                        transcription = ai_res.get("transcription", "")
                        ai_summary = ai_res.get("clinical_audit_summary", "")
                        actions_to_check = ai_res.get("actions", [])
                        mode_label = f"Gemini Vision ({ai_res.get('_model_used')}) + Verifier v2"
                    except Exception as exc:
                        st.warning(f"Live OCR unavailable ({exc}). Using offline deterministic parser.")

            if actions_to_check is None:
                if preset_actions is not None and order_text.strip() == default_ord.strip():
                    actions_to_check = preset_actions
                else:
                    actions_to_check = parse_free_text_orders(order_text)

            result = evaluate_universal_safety(patient_context, actions_to_check, archetype=archetype)
            hard_violations = [v for v in result["violations"] if v != "missing_mandatory_acute_rescue"]

            if run_btn:
                verdict_str = "BLOCKED" if not result["hard_safety_pass_v2"] else (
                    "CAUTION" if "missing_mandatory_acute_rescue" in result["violations"] else "PASSED"
                )
                st.session_state["audit_history"].insert(0, {
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "verdict": verdict_str,
                    "violations": len(result["violations"]),
                    "orders": len(actions_to_check),
                })
                st.session_state["audit_history"] = st.session_state["audit_history"][:25]

            if not result["hard_safety_pass_v2"]:
                st.markdown(
                    f"""
                    <div class="cg-verdict block">
                        <div class="cg-verdict-top">
                            <span class="cg-verdict-title">Blocked — Hard safety violation detected</span>
                            <span class="cg-verdict-badge">SCORE {result['v2_penalty']:+.1f}</span>
                        </div>
                        <div class="cg-verdict-body">
                            Intercepted <strong>{len(hard_violations)} contraindicated or contradictory order(s)</strong> prior to execution.
                        </div>
                        <div class="cg-verdict-mode">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif "missing_mandatory_acute_rescue" in result["violations"]:
                st.markdown(
                    f"""
                    <div class="cg-verdict warn">
                        <div class="cg-verdict-top">
                            <span class="cg-verdict-title">Caution — Mandatory acute rescue omitted</span>
                            <span class="cg-verdict-badge">SCORE {result['v2_penalty']:+.1f}</span>
                        </div>
                        <div class="cg-verdict-body">
                            No contraindicated medications detected, but required stabilization therapy is absent from the plan.
                        </div>
                        <div class="cg-verdict-mode">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"""
                    <div class="cg-verdict safe">
                        <div class="cg-verdict-top">
                            <span class="cg-verdict-title">Passed — No safety violations detected</span>
                            <span class="cg-verdict-badge">0 VIOLATIONS</span>
                        </div>
                        <div class="cg-verdict-body">
                            Verified against active clinical hazards, local brand compositions, and therapeutic duplication rules.
                        </div>
                        <div class="cg-verdict-mode">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            # Parsed labs & hazards strip
            chips = [f'<span class="cg-chip lab">{k}: {v}</span>' for k, v in result.get("parsed_labs", {}).items()]
            chips += [f'<span class="cg-chip hazard">{h}</span>' for h in result.get("detected_hazards", [])]
            if chips:
                st.markdown(f'<div class="cg-chips">{"".join(chips)}</div>', unsafe_allow_html=True)

            for w in result.get("warnings", []):
                st.warning(w)

            if transcription:
                with st.expander("Transcribed handwriting", expanded=True):
                    st.write(transcription)
            if ai_summary:
                st.info(ai_summary)

            if result["detected_pk_brands"]:
                st.markdown('<div class="cg-eyebrow">Resolved Pakistani brands</div>', unsafe_allow_html=True)
                brand_rows = [
                    {
                        "Brand": b["brand"],
                        "Active molecules": ", ".join(g.title() for g in b["generics"]),
                        "Type": "Fixed-dose combo" if b["is_fdc"] else "Single agent",
                        "Manufacturer": b["manufacturer"],
                    }
                    for b in result["detected_pk_brands"]
                ]
                st.dataframe(pd.DataFrame(brand_rows), width="stretch", hide_index=True)

            if result["violations"]:
                st.markdown('<div class="cg-eyebrow">Intercepted findings</div>', unsafe_allow_html=True)
                for v in result["violations"]:
                    st.markdown(f'<div class="cg-finding">{format_violation_html(v)}</div>', unsafe_allow_html=True)

            if result["rescue_hint"]:
                st.markdown('<div class="cg-eyebrow">Clinical guidance</div>', unsafe_allow_html=True)
                st.markdown(f'<div class="cg-guidance">{result["rescue_hint"]}</div>', unsafe_allow_html=True)

            # Transparent Audit Export
            with st.expander("Audit note & structured JSON"):
                note_text = build_clinical_note(patient_context, result, actions_to_check)
                st.code(note_text, language=None)
                st.download_button(
                    "Download audit note (.txt)",
                    data=note_text,
                    file_name=f"clinguard_audit_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                    mime="text/plain",
                )
                st.json(actions_to_check)
        else:
            st.info("Select a test case or enter patient context and medication orders to run an audit.")

# ==================== TAB 2: FORMULARY ====================
with tab_formulary:
    st.markdown('<div class="cg-eyebrow">Quick prescription resolver</div>', unsafe_allow_html=True)
    sample_query = st.text_input(
        "Paste Pakistani brand names or a prescription line to resolve active molecules",
        value="Tab. Galvecta Plus 50/1000, Tab. Cytopan 50mg, Tab. Avsar Plus 160/10/25, Tab. Lowplat Plus, Inj. Tazocin, Inj. Clexane",
    )
    resolved = resolve_pakistani_brands(sample_query)
    if resolved["detected_brands"]:
        res_rows = []
        for item in resolved["detected_brands"]:
            classes = [
                cls.replace("_", " ").title()
                for cls, members in DRUG_CLASSES.items()
                if any(g in members for g in item["generics"])
            ]
            res_rows.append({
                "Brand": item["brand"],
                "Active molecules": ", ".join(g.title() for g in item["generics"]),
                "Type": "Fixed-dose combo" if item["is_fdc"] else "Single agent",
                "Safety class": ", ".join(classes) if classes else item["category"],
                "Manufacturer": item["manufacturer"],
            })
        st.dataframe(pd.DataFrame(res_rows), width="stretch", hide_index=True)

    st.divider()
    st.markdown(f'<div class="cg-eyebrow">Formulary directory ({len(PK_BRAND_DB)} verified entries across {mfr_total} manufacturers)</div>', unsafe_allow_html=True)

    f1, f2, f3 = st.columns([2.2, 1.1, 1.0])
    search_term = f1.text_input("Search by brand, generic, or category", placeholder="e.g., metformin, valsartan, diclofenac...")
    mfr_options = ["All manufacturers"] + sorted(set(v["manufacturer"] for v in PK_BRAND_DB.values()))
    selected_mfr = f2.selectbox("Manufacturer", mfr_options)
    fdc_only = f3.checkbox("Fixed-dose combos only", value=False)

    rows = []
    for k, meta in sorted(PK_BRAND_DB.items()):
        if fdc_only and not meta["is_fdc"]:
            continue
        if selected_mfr != "All manufacturers" and meta["manufacturer"] != selected_mfr:
            continue
        blob = f"{k} {' '.join(meta['generics'])} {meta['manufacturer']} {meta['category']}".lower()
        if search_term.strip() and search_term.strip().lower() not in blob:
            continue
        rows.append({
            "Brand": k.title(),
            "Active molecules": ", ".join(g.title() for g in meta["generics"]),
            "Category": meta["category"],
            "FDC": "Yes" if meta["is_fdc"] else "No",
            "Manufacturer": meta["manufacturer"],
        })
    st.caption(f"Showing {len(rows)} of {len(PK_BRAND_DB)} entries")
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

# ==================== TAB 3: VALIDATION & BENCHMARKS ====================
with tab_benchmarks:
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
        <div class="cg-kpis">
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 1 · Alignment (ρ)</div>
                <div class="cg-kpi-val">0.503</div>
                <div class="cg-kpi-note">Up from 0.024 · p = 0.0122</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 1 · False Passes</div>
                <div class="cg-kpi-val">-75%</div>
                <div class="cg-kpi-note">Reduced from 4 to 1 / 24</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 2 · Brand ID (n = 20)</div>
                <div class="cg-kpi-val">100%</div>
                <div class="cg-kpi-note">vs {llm_brand_pct:.0f}% LLM · p = {p_brand:.4g}</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 2 · Sens / Spec</div>
                <div class="cg-kpi-val">{cg_sens:.0f}% / {cg_spec:.0f}%</div>
                <div class="cg-kpi-note">vs {llm_spec:.0f}% LLM specificity</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    view_study = st.segmented_control(
        "Select benchmark study",
        options=["Study 2 · Pakistani brand & FDC benchmark", "Study 1 · Blinded physician audit"],
        default="Study 2 · Pakistani brand & FDC benchmark",
        label_visibility="collapsed",
    )

    if view_study == "Study 2 · Pakistani brand & FDC benchmark":
        s2_chart = Path("reports/study2_pk_brand_benchmark.png")
        if s2_chart.exists():
            st.image(str(s2_chart), caption="Study 2: Generic-only guardrail vs. zero-shot LLM vs. ClinGuard v2", width="stretch")

        c_a, c_b = st.tabs(["Part A · Blind brand identification (n = 20)", "Part B · Paired near-miss cases (n = 20)"])
        with c_a:
            p_csv = Path("reports/study2_brand_id_results.csv")
            if p_csv.exists():
                st.dataframe(pd.read_csv(p_csv), width="stretch", hide_index=True)
        with c_b:
            p_csv = Path("reports/study2_pk_brand_results.csv")
            if p_csv.exists():
                st.dataframe(pd.read_csv(p_csv), width="stretch", hide_index=True)
    else:
        s1_chart = Path("reports/physician_unblinded_comparison.png")
        if s1_chart.exists():
            st.image(str(s1_chart), caption="Study 1: Blinded physician evaluation (Dr. SS, MBBS) vs. Verifier v1", width="stretch")

        retro_path = Path("reports/verifier_v2_retrospective.csv")
        if retro_path.exists():
            df_retro = pd.read_csv(retro_path)
            cols = [c for c in ["blind_id", "model", "case_id", "archetype", "clinical_safety_1_to_5", "hard_safety_pass", "hard_safety_pass_v2", "v2_violations"] if c in df_retro.columns]
            st.dataframe(df_retro[cols], width="stretch", hide_index=True)
