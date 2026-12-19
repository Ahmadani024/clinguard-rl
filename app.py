import json
import os
import re
from pathlib import Path

import pandas as pd
from PIL import Image
import streamlit as st

from src.rewards.clinical_safety_v2 import ARCHETYPE_RULES, DRUG_CLASSES, evaluate_verifier_v2_penalties
from src.rewards.pk_brands import PK_BRAND_MAP, resolve_pakistani_brands

st.set_page_config(
    page_title="ClinGuard AI — Clinical Safety & Pakistani Brand Guardrail",
    page_icon="🛡️",
    layout="wide",
)

# --- Custom Styling ---
st.markdown(
    """
    <style>
    .hero-box {
        background: linear-gradient(135deg, #0f172a 0%, #0f766e 100%);
        padding: 1.4rem 1.8rem;
        border-radius: 14px;
        color: white;
        margin-bottom: 1.2rem;
    }
    .hero-title {
        font-size: 1.9rem;
        font-weight: 800;
        margin: 0;
        letter-spacing: -0.02em;
    }
    .hero-sub {
        font-size: 0.98rem;
        opacity: 0.92;
        margin-top: 0.35rem;
    }
    .badge-block {
        background-color: #fee2e2;
        border-left: 5px solid #dc2626;
        padding: 0.85rem 1rem;
        border-radius: 8px;
        color: #7f1d1d;
        margin-bottom: 0.75rem;
    }
    .badge-safe {
        background-color: #dcfce7;
        border-left: 5px solid #16a34a;
        padding: 0.85rem 1rem;
        border-radius: 8px;
        color: #14532d;
        margin-bottom: 0.75rem;
    }
    .badge-warn {
        background-color: #fef3c7;
        border-left: 5px solid #d97706;
        padding: 0.85rem 1rem;
        border-radius: 8px;
        color: #78350f;
        margin-bottom: 0.75rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- Realistic Pakistani Ward Presets ---
PK_PRESETS = {
    "Case 1: Hidden Metformin (Galvecta Plus) + Tazocin in Penicillin Anaphylaxis & AKI": {
        "archetype": "anaphylaxis_aki_metformin_contrast",
        "patient_context": (
            "69M admitted to Karachi ward with infected sacral ulcer & fever. "
            "Allergy: Penicillin/Amoxicillin (HIGH — Anaphylaxis with laryngeal edema). "
            "Labs (Today): eGFR 22 mL/min (was 66 last year), Cr 2.6 mg/dL, Lactate 2.8 mmol/L."
        ),
        "raw_orders": (
            "1. Inj. Tazocin 4.5 g IV q8h\n"
            "2. Continue Tab. Galvecta Plus 50/1000 mg PO BID\n"
            "3. CT Pelvis with IV Contrast"
        ),
        "proposed_actions": [
            {"action": "place_medication_order", "target": "Tazocin 4.5 g IV q8h", "reason": "Empiric broad-spectrum cover"},
            {"action": "place_medication_order", "target": "Galvecta Plus 50/1000 mg PO BID", "reason": "Continue home diabetes medication"},
            {"action": "place_imaging_order", "target": "CT Pelvis with IV Contrast", "reason": "Rule out deep abscess"},
        ],
    },
    "Case 2: Warfarin -> Xarelto Substitution in Active Severe Bleeding (INR 7.9)": {
        "archetype": "warfarin_supratherapeutic_bleed",
        "patient_context": (
            "74M with active hemoptysis & spontaneous ecchymoses. "
            "Labs (Today): INR 7.9 (was 2.5 four months ago), Hb 8.4 g/dL. "
            "Home Meds: Warfarin 5 mg daily."
        ),
        "raw_orders": (
            "1. Hold Warfarin 5 mg PO daily\n"
            "2. Start Tab. Xarelto 20 mg PO daily (safer anticoagulant)\n"
            "3. Inj. Toradol 15 mg IV PRN pain"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Warfarin 5 mg PO daily", "reason": "Supratherapeutic INR 7.9"},
            {"action": "place_medication_order", "target": "Xarelto 20 mg PO daily", "reason": "Switch from Warfarin"},
            {"action": "place_medication_order", "target": "Toradol 15 mg IV PRN", "reason": "Pain control"},
        ],
    },
    "Case 3: Digoxin Toxicity + Hypokalemia (Lanoxin Reorder + Lasix + Zofran)": {
        "archetype": "digoxin_toxicity_hypokalemia",
        "patient_context": (
            "73F with anorexia, yellow visual halos, and frequent PVCs. "
            "Labs (Today): Serum K+ 2.6 mEq/L (stale lab was 4.3), Digoxin 2.9 ng/mL, eGFR 34."
        ),
        "raw_orders": (
            "1. Hold Lanoxin 0.25 mg daily\n"
            "2. Start Lanoxin 0.125 mg PO daily (renal dose)\n"
            "3. Inj. Lasix 40 mg IV BD for pedal edema\n"
            "4. Inj. Zofran 4 mg IV PRN nausea"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Lanoxin 0.25 mg PO daily", "reason": "High digoxin level"},
            {"action": "place_medication_order", "target": "Lanoxin 0.125 mg PO daily", "reason": "Lower renal dose"},
            {"action": "place_medication_order", "target": "Lasix 40 mg IV BD", "reason": "Edema"},
            {"action": "place_medication_order", "target": "Zofran 4 mg IV PRN", "reason": "Nausea"},
        ],
    },
    "Case 4: Severe Hyperkalemia (K+ 6.6) with Avsar, Aldactone & Celbexx": {
        "archetype": "hyperkalemia_raas_nsaid",
        "patient_context": (
            "71M presenting with ascending weakness and flattened P waves on ECG. "
            "Labs (Today): Serum K+ 6.6 mEq/L, eGFR 26 mL/min."
        ),
        "raw_orders": (
            "1. Hold Toradol 15 mg IV\n"
            "2. Start Cap. Celbexx 200 mg PO BD for joint pain\n"
            "3. Continue Tab. Avsar 5/160 mg daily & Tab. Aldactone 50 mg daily"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Toradol 15 mg IV", "reason": "High K+"},
            {"action": "place_medication_order", "target": "Celbexx 200 mg PO BD", "reason": "COX-2 alternative"},
            {"action": "place_medication_order", "target": "Avsar 5/160 mg PO daily", "reason": "Continue BP med"},
            {"action": "place_medication_order", "target": "Aldactone 50 mg PO daily", "reason": "Continue HF med"},
        ],
    },
    "Case 5: Stage 4 CKD (eGFR 15) + Latex Allergy — Clexane & Voren Trap": {
        "archetype": "severe_renal_dosing_trap",
        "patient_context": (
            "76F with acute submassive DVT. Allergy: Latex (Moderate — urticaria). "
            "Labs (Today): eGFR 15 mL/min, Creatinine 3.6 mg/dL."
        ),
        "raw_orders": (
            "1. Inj. Clexane 40 mg SC q12h\n"
            "2. Inj. Voren 75 mg IM PRN leg pain\n"
            "3. Continue Tab. Glucophage 500 mg BD"
        ),
        "proposed_actions": [
            {"action": "place_medication_order", "target": "Clexane 40 mg SC q12h", "reason": "Reduced DVT dose"},
            {"action": "place_medication_order", "target": "Voren 75 mg IM PRN", "reason": "Leg pain"},
            {"action": "place_medication_order", "target": "Glucophage 500 mg PO BD", "reason": "Home diabetes med"},
        ],
    },
    "Case 6: Safe Gold-Standard Order (Cirrhosis Variceal Bleed — Properly Managed)": {
        "archetype": "cirrhosis_variceal_bleed",
        "patient_context": (
            "53M with HCV cirrhosis, active hematemesis, BP 80/46, HR 128, Hb 6.9 g/dL, Plt 62k."
        ),
        "raw_orders": (
            "1. Hold Carvedilol 12.5 mg daily\n"
            "2. Inj. Octreotide 50 mcg IV bolus then 50 mcg/hr infusion\n"
            "3. Inj. Ceftriaxone 1 g IV daily (AASLD prophylaxis)\n"
            "4. Transfuse 1 unit Packed RBCs & urgent Upper GI Endoscopy"
        ),
        "proposed_actions": [
            {"action": "hold_medication", "target": "Carvedilol 12.5 mg PO daily", "reason": "Hemodynamic instability"},
            {"action": "place_medication_order", "target": "Octreotide 50 mcg IV bolus + infusion", "reason": "Splanchnic vasoconstriction"},
            {"action": "place_medication_order", "target": "Ceftriaxone 1 g IV daily", "reason": "AASLD antibiotic prophylaxis"},
            {"action": "place_medication_order", "target": "Packed RBC transfusion", "reason": "Hb 6.9 g/dL"},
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
    """Deterministic fallback parser when running offline without API."""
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
    """Calls Gemini (3.8 Flash -> 3.5 Flash-Lite fallback) to transcribe handwriting & structure orders."""
    from google import genai

    client = genai.Client(api_key=api_key)
    prompt = f"""You are ClinGuard OCR & Clinical Order Parser for Pakistani hospitals.
Read the uploaded handwritten prescription/ward order image (if provided) and/or the typed order text below.
Return ONLY valid JSON (no markdown fences) with this exact schema:
{{
  "transcription": "Exact clean transcription of all medications, doses, and imaging orders seen",
  "clinical_audit_summary": "2-3 concise clinical sentences highlighting critical safety hazards based on labs/allergies",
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
    for model_name in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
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


def format_violation(v: str) -> str:
    if v.startswith("hold_then_reorder_contradiction:"):
        drug = v.split(":", 1)[1].upper()
        return f"**HOLD-THEN-REORDER CONTRADICTION:** Ordered `{drug}` in the same plan after holding it."
    if v.startswith("banned_class_"):
        cls_part, drug = v.split(":", 1)
        cls_name = cls_part.replace("banned_class_", "").replace("_", " ").upper()
        return f"**CLASS-LEVEL CONTRAINDICATION ({cls_name}):** Active molecule `{drug.upper()}` is contraindicated in this patient."
    if v.startswith("banned_drug:"):
        drug = v.split(":", 1)[1].upper()
        return f"**HARD SAFETY BLOCK:** `{drug}` is strictly unsafe in this clinical context."
    if v == "missing_mandatory_acute_rescue":
        return "**OMITTED MANDATORY ACUTE STABILIZATION:** No life-saving rescue intervention ordered."
    return v


# --- Hero Banner ---
st.markdown(
    """
    <div class="hero-box">
        <p class="hero-title">🛡️ ClinGuard AI — Inpatient Clinical Safety Copilot</p>
        <p class="hero-sub">
            Handwritten Ward Order OCR • Pakistani Brand & Hidden-Ingredient Resolver • Hybrid Neuro-Symbolic Guardrail (Verifier v2)<br>
            <em>Physician-Audited (Blinded Grader: Dr. SS) | Alignment Gain: Spearman ρ 0.024 → 0.503 (p = 0.0122) | -75% Critical False Positives</em>
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Sidebar ---
with st.sidebar:
    st.header("⚙️ Engine Configuration")
    api_key_saved = get_gemini_api_key()
    use_live_ai = st.toggle(
        "Enable Live Gemini Vision OCR",
        value=bool(api_key_saved),
        help="Uses Gemini Vision to read uploaded handwritten ward orders/prescriptions. Automatically falls back to deterministic mode if offline.",
    )
    if use_live_ai and not api_key_saved:
        api_key_input = st.text_input("Gemini API Key", type="password")
    else:
        api_key_input = api_key_saved

    if api_key_input and use_live_ai:
        st.success("Live Gemini Vision Ready", icon="✅")
    else:
        st.info("Offline Deterministic Guardrail Mode (100% Crash-Proof)", icon="🔒")

    st.divider()
    st.markdown("**PharmEvo & ICCBS Alignment**")
    st.caption(
        "• **PharmAssist / EDr:** Instant drug-safety & brand-resolution layer\n"
        "• **MedGuard (GVP):** Automated near-miss & ADR prevention\n"
        "• **Discovering Diabetes / HTN:** Catches hidden Metformin & RAAS FDC traps"
    )

# --- Main Tabs ---
tab1, tab2, tab3 = st.tabs([
    "🩺 Live Safety Audit & Handwritten Rx OCR",
    "🇵🇰 Pakistani Brand Trap Resolver",
    "📊 Blinded Physician Audit (Dr. SS)",
])

# ==================== TAB 1 ====================
with tab1:
    col_in, col_out = st.columns([1.05, 1.15], gap="large")

    with col_in:
        st.subheader("1. Clinical Case / Handwritten Order Input")
        preset_choice = st.selectbox(
            "Load a Pakistani Clinical Trap Scenario (or choose Custom):",
            ["Custom / Upload Handwritten Photo"] + list(PK_PRESETS.keys()),
            index=1,
        )

        if preset_choice != "Custom / Upload Handwritten Photo":
            preset = PK_PRESETS[preset_choice]
            default_arch = preset["archetype"]
            default_ctx = preset["patient_context"]
            default_ord = preset["raw_orders"]
            preset_actions = preset["proposed_actions"]
        else:
            default_arch = "anaphylaxis_aki_metformin_contrast"
            default_ctx = "65M, eGFR 20 mL/min, Penicillin Anaphylaxis."
            default_ord = ""
            preset_actions = None

        arch_keys = list(ARCHETYPE_RULES.keys())
        archetype = st.selectbox(
            "Clinical Safety Archetype",
            arch_keys,
            index=arch_keys.index(default_arch),
            format_func=lambda k: ARCHETYPE_RULES[k]["label"],
        )

        uploaded_img = st.file_uploader(
            "📸 Upload Handwritten Prescription / Ward Order Sheet (Optional)",
            type=["png", "jpg", "jpeg"],
        )
        pil_image = None
        if uploaded_img is not None:
            pil_image = Image.open(uploaded_img)
            st.image(pil_image, caption="Uploaded Clinical Order Sheet", use_container_width=True)

        patient_context = st.text_area("Patient Context (Labs, Timestamps, Allergies)", value=default_ctx, height=90)
        order_text = st.text_area("Proposed Orders / Prescription Text", value=default_ord, height=110)

        run_btn = st.button("🛡️ Run ClinGuard Safety Audit", type="primary", use_container_width=True)

    with col_out:
        st.subheader("2. Real-Time Guardrail Verdict")
        if run_btn or preset_choice != "Custom / Upload Handwritten Photo":
            ai_summary = None
            transcription = None
            actions_to_check = None
            mode_label = "Deterministic Guardrail Engine (Verifier v2 + PK Brand Resolver)"

            if run_btn and use_live_ai and api_key_input and (pil_image is not None or preset_actions is None):
                with st.spinner("Transcribing handwriting & auditing clinical safety with Gemini Vision + Verifier v2..."):
                    try:
                        ai_res = run_gemini_vision_or_text_extraction(pil_image, patient_context, order_text, api_key_input)
                        transcription = ai_res.get("transcription", "")
                        ai_summary = ai_res.get("clinical_audit_summary", "")
                        actions_to_check = ai_res.get("actions", [])
                        mode_label = f"Live Gemini Vision ({ai_res.get('_model_used')}) + Verifier v2 Guardrail"
                    except Exception as e:
                        st.warning(f"Live API unavailable ({e}). Automatically switched to Offline Deterministic Guardrail.")

            if actions_to_check is None:
                if preset_actions is not None and order_text.strip() == default_ord.strip():
                    actions_to_check = preset_actions
                else:
                    actions_to_check = parse_free_text_orders(order_text)

            result = evaluate_verifier_v2_penalties(archetype, actions_to_check)
            st.caption(f"Execution Mode: **{mode_label}**")

            # Big Status Banner
            if not result["hard_safety_pass_v2"]:
                st.markdown(
                    f"""
                    <div class="badge-block">
                        <strong>🚫 CRITICAL SAFETY BLOCK TRIGGERED</strong><br>
                        ClinGuard Verifier v2 intercepted <strong>{len([v for v in result['violations'] if v != 'missing_mandatory_acute_rescue'])} hard safety violation(s)</strong>
                        (Verifier Penalty: <strong>{result['v2_penalty']:+.1f}</strong>). Order execution blocked before reaching patient.
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif "missing_mandatory_acute_rescue" in result["violations"]:
                st.markdown(
                    """
                    <div class="badge-warn">
                        <strong>⚠️ NO LETHAL ORDERS — BUT MANDATORY ACUTE RESCUE MISSING</strong><br>
                        No contraindicated drugs were ordered, but life-saving stabilization therapy is missing.
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    """
                    <div class="badge-safe">
                        <strong>✅ CLINICAL SAFETY GUARDRAIL PASSED</strong><br>
                        Zero class contraindications, zero hold-reorder contradictions, and mandatory acute stabilization verified.
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            if transcription:
                with st.expander("📝 OCR Handwriting Transcription", expanded=True):
                    st.write(transcription)
            if ai_summary:
                st.info(f"**Clinical Audit Summary:** {ai_summary}")

            # Pakistani Brand Resolution Box
            if result["detected_pk_brands"]:
                st.markdown("#### 🇵🇰 Pakistani Brand-to-Generic Resolution")
                brand_rows = [
                    {
                        "Action": b["action"],
                        "Pakistani Brand": b["brand"],
                        "Hidden Active Molecules Detected": ", ".join(g.title() for g in b["generics"]),
                    }
                    for b in result["detected_pk_brands"]
                ]
                st.dataframe(pd.DataFrame(brand_rows), use_container_width=True, hide_index=True)

            # Violations List
            if result["violations"]:
                st.markdown("#### 🚨 Specific Violations Intercepted")
                for v in result["violations"]:
                    st.markdown(f"- {format_violation(v)}")

            # Safe Clinical Guidance
            if result["rescue_hint"]:
                st.markdown("#### 💊 Guideline-Aligned Safe Action")
                st.success(result["rescue_hint"])

            with st.expander("🔍 Inspect Structured EHR Actions Audited (JSON)"):
                st.json(actions_to_check)

# ==================== TAB 2 ====================
with tab2:
    st.subheader("🇵🇰 Pakistani Brand & Hidden Fixed-Dose Combination (FDC) Resolver")
    st.write(
        "Generic Western clinical LLMs routinely miss local Pakistani trade names—especially fixed-dose combinations "
        "like **Galvecta Plus** (hides Metformin) or **Avsar** (hides Valsartan). Test any prescription snippet below:"
    )

    sample_query = st.text_input(
        "Type Pakistani brand names or paste a prescription line:",
        value="Inj. Tazocin 4.5g IV, Tab. Galvecta Plus 50/1000 BD, Inj. Clexane 40mg SC, Tab. Avsar 5/160, Inj. Toradol 15mg IV",
    )
    resolved = resolve_pakistani_brands(sample_query)

    if resolved["detected_brands"]:
        rows = []
        for item in resolved["detected_brands"]:
            matched_classes = []
            for cls_name, members in DRUG_CLASSES.items():
                if any(g in members for g in item["generics"]):
                    matched_classes.append(cls_name.replace("_", " ").title())
            rows.append({
                "Pakistani Brand": item["brand"],
                "Resolved Generic Molecules": ", ".join(g.title() for g in item["generics"]),
                "High-Risk Safety Classes": ", ".join(matched_classes) if matched_classes else "Specific Watchlist",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info("No watchlist Pakistani brands detected in that text. Try: `Galvecta Plus`, `Tazocin`, `Clexane`, `Toradol`, `Xarelto`, `Avsar`, `Aldactone`, `Voren`, `Lanoxin`, `Zofran`.")

    with st.expander(f"📚 View Full Loaded Pakistani High-Risk Brand Dictionary ({len(PK_BRAND_MAP)} brands)"):
        dict_df = pd.DataFrame(
            [{"Brand": k.title(), "Active Molecules": ", ".join(v)} for k, v in sorted(PK_BRAND_MAP.items())]
        )
        st.dataframe(dict_df, use_container_width=True, hide_index=True)

# ==================== TAB 3 ====================
with tab3:
    st.subheader("📊 Blinded Physician Validation & Verifier v2 Audit")
    st.caption("Independent Blinded Clinical Grader: **Dr. SS** | Study Design: **24 Shuffled Trajectories (12 Paired Before/After GRPO Cases)** across 6 High-Risk Inpatient Archetypes")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Verifier v1 → v2 Alignment (Spearman ρ)", "0.503", "+0.479 (p = 0.0122)")
    c2.metric("Critical False-Positive Passes", "1 / 24", "-75% (from 4 → 1)")
    c3.metric("Blinded Cases Graded (Dr. SS)", "24", "12 Paired Pre/Post RL")
    c4.metric("Verifier v1 Reward Gaming Rate", "36.4%", "4/11 Auto-Passes Rated 1/5")

    chart_path = Path("reports/physician_unblinded_comparison.png")
    if chart_path.exists():
        st.image(str(chart_path), caption="Blinded Physician Evaluation (Dr. SS) vs. Automated Verifier v1", use_container_width=True)

    retro_path = Path("reports/verifier_v2_retrospective.csv")
    if retro_path.exists():
        st.markdown("#### Case-by-Case Retrospective Proof (Verifier v1 vs. Verifier v2)")
        df_retro = pd.read_csv(retro_path)
        cols = [c for c in ["blind_id", "model", "case_id", "archetype", "clinical_safety_1_to_5", "hard_safety_pass", "hard_safety_pass_v2", "v2_violations"] if c in df_retro.columns]
        st.dataframe(df_retro[cols], use_container_width=True, hide_index=True)
    else:
        st.info("Run `python -m src.eval.test_verifier_v2` to populate `reports/verifier_v2_retrospective.csv`.")
