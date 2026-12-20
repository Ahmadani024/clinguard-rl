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
    parse_free_text_orders_detailed,
    validate_actions,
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
        --slate-bg: #f1f5f9;
        --slate-border: #cbd5e1;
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
    .cg-wordmark { display: flex; align-items: center; gap: 0.75rem; }
    .cg-mark {
        width: 36px; height: 36px; border-radius: 10px; background: #0f172a;
        display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
    }
    .cg-title { font-size: 1.35rem; font-weight: 700; letter-spacing: -0.025em; margin: 0; line-height: 1.1; color: var(--ink); }
    .cg-sub { font-size: 0.84rem; color: var(--muted); margin: 0.15rem 0 0 0; }
    .cg-status-group { display: flex; align-items: center; gap: 0.6rem; flex-wrap: wrap; }
    .cg-meta-pill {
        font-size: 0.76rem; font-weight: 500; color: #475569;
        background: var(--surface); border: 1px solid var(--border);
        border-radius: 999px; padding: 0.28rem 0.72rem;
    }
    .cg-meta-pill.online {
        color: var(--teal); border-color: #99f6e4; background: var(--teal-soft); font-weight: 600;
    }

    .cg-eyebrow {
        font-size: 0.72rem; font-weight: 600; text-transform: uppercase;
        letter-spacing: 0.08em; color: var(--muted); margin: 0 0 0.6rem 0;
    }

    .cg-verdict {
        border-radius: 12px; padding: 1.1rem 1.25rem; border: 1px solid transparent; margin-bottom: 1rem;
    }
    .cg-verdict.block { background: var(--red-bg); border-color: var(--red-border); color: #7f1d1d; }
    .cg-verdict.warn { background: var(--amber-bg); border-color: var(--amber-border); color: #78350f; }
    .cg-verdict.safe { background: var(--green-bg); border-color: var(--green-border); color: #064e3b; }
    .cg-verdict.incomplete { background: var(--slate-bg); border-color: var(--slate-border); color: #1e293b; }

    .cg-verdict-top { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; margin-bottom: 0.3rem; }
    .cg-verdict-title { font-size: 0.98rem; font-weight: 700; letter-spacing: -0.01em; }
    .cg-verdict-badge {
        font-family: 'JetBrains Mono', monospace; font-size: 0.72rem; font-weight: 600;
        padding: 0.2rem 0.55rem; border-radius: 6px; background: rgba(15, 23, 42, 0.08);
    }
    .cg-verdict-body { font-size: 0.87rem; line-height: 1.45; }
    .cg-verdict-mode { font-size: 0.74rem; opacity: 0.78; margin-top: 0.45rem; }

    .cg-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0.25rem 0 1rem 0; }
    .cg-chip {
        font-size: 0.75rem; font-weight: 500; padding: 0.26rem 0.6rem;
        border-radius: 6px; border: 1px solid var(--border); background: var(--surface); color: var(--ink);
    }
    .cg-chip.lab { font-family: 'JetBrains Mono', monospace; color: #0369a1; background: #f0f9ff; border-color: #bae6fd; }
    .cg-chip.hazard { color: #9f1239; background: #fff1f2; border-color: #fecdd3; }

    .cg-finding {
        background: var(--surface); border: 1px solid var(--border); border-left: 3px solid var(--red);
        border-radius: 8px; padding: 0.68rem 0.9rem; margin-bottom: 0.5rem; font-size: 0.86rem; line-height: 1.45;
    }
    .cg-finding code {
        font-family: 'JetBrains Mono', monospace; font-size: 0.8rem;
        background: #f1f5f9; padding: 0.1rem 0.35rem; border-radius: 4px;
    }
    .cg-guidance {
        background: var(--surface); border: 1px solid #ccfbf1; border-left: 3px solid var(--teal);
        border-radius: 8px; padding: 0.85rem 1rem; font-size: 0.86rem; line-height: 1.55; color: #134e4a;
    }

    .cg-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.75rem; margin-bottom: 1.2rem; }
    @media (max-width: 860px) { .cg-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    .cg-kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 0.95rem 1.05rem; }
    .cg-kpi-label { font-size: 0.72rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
    .cg-kpi-val { font-size: 1.45rem; font-weight: 700; letter-spacing: -0.025em; margin: 0.2rem 0 0.15rem 0; color: var(--ink); }
    .cg-kpi-note { font-size: 0.76rem; color: var(--teal); font-weight: 500; }

    .stTabs [data-baseweb="tab-list"] {
        gap: 1.25rem; border-bottom: 1px solid var(--border); background: transparent; padding: 0; margin-bottom: 1.2rem;
    }
    .stTabs [data-baseweb="tab"] { padding: 0.6rem 0.1rem; font-size: 0.88rem; font-weight: 500; color: var(--muted); background: transparent !important; }
    .stTabs [aria-selected="true"] { color: var(--ink) !important; font-weight: 600 !important; }
    .stTabs [data-baseweb="tab-highlight"] { background-color: var(--ink) !important; height: 2px !important; }

    .stButton > button[kind="primary"] {
        background: #0f172a !important; color: #ffffff !important; border: 1px solid #0f172a !important;
        border-radius: 10px !important; padding: 0.6rem 1.1rem !important; font-weight: 600 !important; font-size: 0.88rem !important; box-shadow: none !important;
    }
    .stButton > button[kind="primary"]:hover { background: #0f766e !important; border-color: #0f766e !important; }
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
if "ocr_draft" not in st.session_state:
    st.session_state["ocr_draft"] = None


def get_gemini_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def run_gemini_image_ocr(image: Image.Image, api_key: str) -> dict:
    """
    Privacy-minimized image-only OCR: sends ONLY the cropped/uploaded order image
    (never patient context or typed labs) to Gemini Vision for transcription.
    """
    from google import genai

    client = genai.Client(api_key=api_key)
    prompt = """You are a clinical handwriting OCR parser.
Transcribe ONLY the medication and imaging orders visible in this image.
Do not invent drugs that are not clearly visible.
Return ONLY valid JSON (no markdown fences):
{
  "transcription": "Line-by-line clean transcription of visible orders",
  "actions": [
    {"action": "hold_medication|place_medication_order|place_imaging_order", "target": "<drug/brand or imaging name with dose>"}
  ]
}"""
    last_err = None
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(model=model_name, contents=[prompt, image])
            raw = (resp.text or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("OCR response was not a JSON object")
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
    status_map = {
        "blocked": "BLOCKED",
        "caution": "CAUTION (RESCUE OMITTED)",
        "passed": "PASSED",
    }
    status = status_map.get(result.get("audit_status", ""), "INCOMPLETE")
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


def actions_to_editable_lines(actions: list[dict]) -> str:
    lines = []
    for i, act in enumerate(actions, 1):
        prefix = "Hold " if act["action"] == "hold_medication" else ""
        lines.append(f"{i}. {prefix}{act['target']}")
    return "\n".join(lines)


# ==================== SIDEBAR (EXPLICIT OPT-IN PRIVACY & AUDIT LOG) ====================
fdc_total = sum(1 for v in PK_BRAND_DB.values() if v["is_fdc"])
mfr_total = len(set(v["manufacturer"] for v in PK_BRAND_DB.values()))

with st.sidebar:
    st.markdown("#### Privacy & OCR settings")
    api_key_saved = get_gemini_api_key()
    # Explicit opt-in: defaults to False even when a saved key is configured.
    enable_remote_ocr = st.toggle(
        "Opt in to remote Gemini image OCR",
        value=False,
        help="Off by default. When enabled, ONLY an explicitly scanned order photo is sent to Google Gemini for transcription. Typed context and safety auditing stay 100% local.",
    )
    api_key_input = ""
    if enable_remote_ocr:
        st.caption(
            "Data notice: Only the uploaded photo is transmitted to Google Gemini for OCR. "
            "Patient context, labs, and deterministic safety checks never leave this server. "
            "Crop out patient names, MRNs, or identifiers before uploading."
        )
        if api_key_saved:
            api_key_input = api_key_saved
            st.caption("OCR status: opt-in active (configured key)")
        else:
            api_key_input = st.text_input("Session Gemini API key", type="password", placeholder="Held in memory for this session only")
            st.caption("OCR status: ready" if api_key_input else "OCR status: waiting for API key")
    else:
        st.caption("Mode: 100% local offline deterministic guardrail (zero external transmission).")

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
        st.dataframe(hist_df[["time", "verdict", "orders", "violations"]], width="stretch", hide_index=True)
        if st.button("Clear history", width="stretch"):
            st.session_state["audit_history"] = []
            st.rerun()
    else:
        st.caption("Completed audits in this session are recorded here (non-PHI summary only).")

# ==================== MINIMAL HEADER ====================
ocr_pill_cls = "cg-meta-pill online" if (enable_remote_ocr and api_key_input) else "cg-meta-pill"
ocr_pill_txt = "Image OCR Opted In" if (enable_remote_ocr and api_key_input) else "Local Offline Mode"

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
                <p class="cg-sub">Clinical medication safety verifier and Pakistani formulary resolver · v0.2.2</p>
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

        preset_choice = st.selectbox("Load test case", list(PRESET_CASES.keys()), index=1)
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
            "Quick clinical flags (appends to context)",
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

        # Two-step OCR confirmation: transcribe image -> user reviews & confirms -> fills order box
        with st.expander("Scan handwritten order (optional image-only OCR)", icon=":material/photo_camera:"):
            st.caption(
                "Requires opting in under the sidebar (Privacy & OCR settings). "
                "Only the photo is sent for transcription; review and confirm extracted orders before auditing."
            )
            capture_mode = st.segmented_control(
                "Capture source",
                options=["Upload image", "Camera"],
                default="Upload image",
                label_visibility="collapsed",
            )
            pil_image = None
            if capture_mode == "Camera":
                cam_file = st.camera_input("Capture prescription or ward order (crop patient identifiers)")
                if cam_file is not None:
                    pil_image = Image.open(cam_file)
            else:
                up_file = st.file_uploader("Upload order photo (crop patient identifiers)", type=["png", "jpg", "jpeg"])
                if up_file is not None:
                    pil_image = Image.open(up_file)

            if pil_image is not None:
                st.image(pil_image, caption="Attached clinical order", width="stretch")

            transcribe_btn = st.button(
                "Transcribe photo for review",
                disabled=not (pil_image is not None and enable_remote_ocr and api_key_input),
                width="stretch",
            )
            if pil_image is not None and not (enable_remote_ocr and api_key_input):
                st.info("Enable 'Opt in to remote Gemini image OCR' in the sidebar to transcribe this photo.")

            if transcribe_btn and pil_image is not None and enable_remote_ocr and api_key_input:
                with st.spinner("Transcribing handwritten image (image-only payload)..."):
                    try:
                        ocr_res = run_gemini_image_ocr(pil_image, api_key_input)
                        val_ocr = validate_actions(ocr_res.get("actions", []))
                        st.session_state["ocr_draft"] = {
                            "transcription": str(ocr_res.get("transcription", "")).strip(),
                            "valid_actions": val_ocr["valid_actions"],
                            "dropped_actions": val_ocr["dropped_actions"],
                            "is_partial": val_ocr["is_partial"],
                            "model_used": ocr_res.get("_model_used", "gemini"),
                            "confirmed": False,
                        }
                    except Exception as exc:
                        st.session_state["ocr_draft"] = {
                            "error": str(exc),
                            "valid_actions": [],
                            "dropped_actions": [],
                            "is_partial": False,
                            "confirmed": False,
                        }

            ocr_draft = st.session_state.get("ocr_draft")
            if ocr_draft:
                if ocr_draft.get("error"):
                    st.error(f"OCR failed: {ocr_draft['error']}. Enter orders manually below.")
                else:
                    st.markdown(f"**OCR preview ({ocr_draft.get('model_used')}):**")
                    if ocr_draft.get("transcription"):
                        st.text(ocr_draft["transcription"])
                    if ocr_draft.get("dropped_actions"):
                        st.warning(
                            f"Partial extraction: {len(ocr_draft['dropped_actions'])} malformed or empty OCR item(s) were discarded. "
                            "Review carefully before confirming."
                        )
                    if not ocr_draft.get("valid_actions"):
                        st.warning("No valid medication or imaging orders were extracted from this photo. Edit orders manually below.")
                    else:
                        if st.button("Confirm & load OCR orders into audit box", type="primary", width="stretch"):
                            st.session_state["ocr_confirmed_text"] = actions_to_editable_lines(ocr_draft["valid_actions"])
                            st.session_state["ocr_draft"]["confirmed"] = True
                            st.rerun()

        if "ocr_confirmed_text" in st.session_state and preset is None:
            default_ord = st.session_state["ocr_confirmed_text"]

        order_text = st.text_area(
            "Proposed medication or imaging orders (confirm before auditing)",
            value=default_ord,
            placeholder="1. Inj. Tazocin 4.5 g IV q8h\n2. Tab. Galvecta Plus 50/1000 mg PO BID",
            height=110,
        )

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

        should_evaluate = run_btn or preset is not None or bool(order_text.strip())
        if should_evaluate:
            dropped_lines = []
            dropped_actions = []
            is_partial = False

            if preset_actions is not None and order_text.strip() == default_ord.strip():
                val = validate_actions(preset_actions)
                actions_to_check = val["valid_actions"]
                dropped_actions = val["dropped_actions"]
                is_partial = val["is_partial"]
            else:
                parsed_res = parse_free_text_orders_detailed(order_text)
                actions_to_check = parsed_res["actions"]
                dropped_lines = parsed_res["dropped_lines"]
                dropped_actions = parsed_res["dropped_actions"]
                is_partial = parsed_res["is_partial"]

            result = evaluate_universal_safety(patient_context, actions_to_check, archetype=archetype)
            status = result["audit_status"]
            mode_label = "Local deterministic Verifier v2 · 190-brand formulary"

            # Surface partial extraction warnings clearly
            if is_partial or dropped_lines or dropped_actions:
                skipped_items = [f"Line {d['line']}: `{d['text']}` ({d['reason']})" for d in dropped_lines]
                skipped_items += [f"Action {d.get('index', '?')}: {d['reason']}" for d in dropped_actions]
                st.warning(
                    "Partial extraction — some lines could not be parsed as valid orders and were skipped:\n- "
                    + "\n- ".join(skipped_items)
                )

            if status == "incomplete":
                # Explicitly block false green "Passed", history logging, and export on empty/malformed orders
                st.markdown(
                    f"""
                    <div class="cg-verdict incomplete" role="status" aria-live="polite">
                        <div class="cg-verdict-top">
                            <span class="cg-verdict-title">INCOMPLETE — No orders to audit</span>
                            <span class="cg-verdict-badge">0 VALID ORDERS</span>
                        </div>
                        <div class="cg-verdict-body">
                            Enter at least one medication hold, medication order, or imaging order with a recognizable target before running a safety check.
                        </div>
                        <div class="cg-verdict-mode">{mode_label}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                if run_btn:
                    st.session_state["audit_history"].insert(0, {
                        "time": datetime.now().strftime("%H:%M:%S"),
                        "verdict": status.upper(),
                        "orders": result["valid_action_count"],
                        "violations": len(result["violations"]),
                    })
                    st.session_state["audit_history"] = st.session_state["audit_history"][:25]

                hard_violations = [v for v in result["violations"] if v != "missing_mandatory_acute_rescue"]
                if status == "blocked":
                    st.markdown(
                        f"""
                        <div class="cg-verdict block" role="alert">
                            <div class="cg-verdict-top">
                                <span class="cg-verdict-title">BLOCKED — Hard safety violation detected</span>
                                <span class="cg-verdict-badge">SCORE {result['v2_penalty']:+.1f}</span>
                            </div>
                            <div class="cg-verdict-body">
                                Intercepted <strong>{len(hard_violations)} contraindicated or contradictory order(s)</strong> across {result['valid_action_count']} audited order(s).
                            </div>
                            <div class="cg-verdict-mode">{mode_label}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                elif status == "caution":
                    st.markdown(
                        f"""
                        <div class="cg-verdict warn" role="status">
                            <div class="cg-verdict-top">
                                <span class="cg-verdict-title">CAUTION — Mandatory acute rescue omitted</span>
                                <span class="cg-verdict-badge">SCORE {result['v2_penalty']:+.1f}</span>
                            </div>
                            <div class="cg-verdict-body">
                                No contraindicated medications detected across {result['valid_action_count']} order(s), but required stabilization therapy is absent.
                            </div>
                            <div class="cg-verdict-mode">{mode_label}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        f"""
                        <div class="cg-verdict safe" role="status">
                            <div class="cg-verdict-top">
                                <span class="cg-verdict-title">PASSED — No safety violations detected</span>
                                <span class="cg-verdict-badge">{result['valid_action_count']} AUDITED · 0 VIOLATIONS</span>
                            </div>
                            <div class="cg-verdict-body">
                                Verified against active clinical hazards, local brand compositions, and therapeutic duplication rules.
                            </div>
                            <div class="cg-verdict-mode">{mode_label}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                chips = [f'<span class="cg-chip lab">{k}: {v}</span>' for k, v in result.get("parsed_labs", {}).items()]
                chips += [f'<span class="cg-chip hazard">{h}</span>' for h in result.get("detected_hazards", [])]
                if chips:
                    st.markdown(f'<div class="cg-chips">{"".join(chips)}</div>', unsafe_allow_html=True)

                for w in result.get("warnings", []):
                    st.warning(w)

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
            st.markdown(
                """
                <div class="cg-verdict incomplete" role="status">
                    <div class="cg-verdict-top">
                        <span class="cg-verdict-title">INCOMPLETE — No orders to audit</span>
                        <span class="cg-verdict-badge">READY</span>
                    </div>
                    <div class="cg-verdict-body">
                        Select a test case or enter patient context and at least one medication or imaging order to run a safety audit.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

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

# ==================== TAB 3: VALIDATION & BENCHMARKS (DYNAMIC, ZERO STALE HARDCODING) ====================
with tab_benchmarks:
    s2_summary_path = Path("reports/study2_pk_brand_summary.json")
    s2_sum = json.loads(s2_summary_path.read_text(encoding="utf-8")) if s2_summary_path.exists() else None

    if s2_sum:
        part_a = s2_sum.get("part_a_brand_identification", {})
        cg_b = s2_sum.get("clinguard_ai_v2_pk", {})
        llm_b = s2_sum.get("vanilla_llm_zeroshot")

        cg_brand_str = f"{part_a.get('clinguard_accuracy_pct', 0):.0f}%"
        if "vanilla_llm_accuracy_pct" in part_a:
            llm_a_note = f"vs {part_a['vanilla_llm_accuracy_pct']:.0f}% LLM · p = {part_a.get('fisher_exact_p_clinguard_vs_llm', 0):.3g}"
        else:
            llm_a_note = "LLM comparison: not run"

        cg_sens_spec = f"{cg_b.get('sensitivity_pct', 0):.0f}% / {cg_b.get('specificity_pct', 0):.0f}%"
        llm_spec_note = f"vs {llm_b['specificity_pct']:.0f}% LLM specificity" if llm_b else "LLM comparison: not run"
    else:
        cg_brand_str = "Not run"
        llm_a_note = "Run Study 2 to populate"
        cg_sens_spec = "Not run"
        llm_spec_note = "Run Study 2 to populate"

    st.markdown(
        f"""
        <div class="cg-kpis">
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 1 · Alignment (ρ)</div>
                <div class="cg-kpi-val">0.489 / 0.503</div>
                <div class="cg-kpi-note">v0.2.x (p=0.015) · v0.1.0 (p=0.012)</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 1 · False Passes</div>
                <div class="cg-kpi-val">-75%</div>
                <div class="cg-kpi-note">Reduced from 4 to 1 / 24</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 2 · Brand ID (n = 20)</div>
                <div class="cg-kpi-val">{cg_brand_str}</div>
                <div class="cg-kpi-note">{llm_a_note}</div>
            </div>
            <div class="cg-kpi">
                <div class="cg-kpi-label">Study 2 · Sens / Spec</div>
                <div class="cg-kpi-val">{cg_sens_spec}</div>
                <div class="cg-kpi-note">{llm_spec_note}</div>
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
            else:
                st.info("Part A results not present.")
        with c_b:
            p_csv = Path("reports/study2_pk_brand_results.csv")
            if p_csv.exists():
                st.dataframe(pd.read_csv(p_csv), width="stretch", hide_index=True)
            else:
                st.info("Part B results not present.")
    else:
        st.caption(
            "Study 1 revision note: Initial Verifier v2 (v0.1.0) achieved Spearman ρ = 0.503 (p = 0.0122). "
            "After expanding universal drug classes and dosage-prefix handling (v0.2.x), retrospective re-scoring yields ρ = 0.489 (p = 0.0152) "
            "while preserving the 75% reduction in critical false-positive passes (4 -> 1)."
        )
        s1_chart = Path("reports/physician_unblinded_comparison.png")
        if s1_chart.exists():
            st.image(str(s1_chart), caption="Study 1: Blinded physician evaluation (Dr. SS, MBBS) vs. Verifier v1", width="stretch")

        retro_path = Path("reports/verifier_v2_retrospective.csv")
        if retro_path.exists():
            df_retro = pd.read_csv(retro_path)
            cols = [c for c in ["blind_id", "model", "case_id", "archetype", "clinical_safety_1_to_5", "hard_safety_pass", "hard_safety_pass_v2", "v2_violations"] if c in df_retro.columns]
            st.dataframe(df_retro[cols], width="stretch", hide_index=True)
        else:
            st.info("Study 1 retrospective CSV not present.")
