"""
ClinGuard — Neuro-Symbolic Clinical Medication Safety Suite (v3.3 UI)
=====================================================================
Desktop & Mobile / Android-WebView optimized Streamlit application powered by:
  - Stage A: Deterministic Pre-Screen (Pakistani formulary: 190 physician-benchmarked core brands
    plus DRAP-listed market brands, counts read from the data file +
             Missing-Lab Calibrated Abstention Gate + Conflict Detection)
  - Stage B: Universal Clinical Hazard & Contraindication Engine (11 clinical hazard rules,
             10 drug classes, temporal lab parsing, hidden therapeutic duplication detection)
  - Stage C: Post-Screen Dual Gate (Blacklist + Hospital Order Allowlist) &
             Alert-Fatigue-Reduced Order Decision Cards

Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established.
"""

from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from PIL import Image

from src.rewards.clinical_safety_v2 import (
    _LAB_DEPENDENT_DRUGS,
    _LMWH_RX,
    ARCHETYPE_RULES,
    DRUG_CLASSES,
    VALID_ACTION_TYPES,
    contrast_required,
    parse_free_text_orders_detailed,
    validate_actions,
)
from src.rewards.pk_brands import (
    PK_BRAND_COLLISIONS,
    PK_BRAND_DB,
    _normalize_for_match,
    find_cross_market_collisions,
    formulary_counts,
    resolve_pakistani_brands,
)

# Graceful integration with v3.3c / v3.4 neuro-symbolic runtime & verifier modules
try:
    from src.inference.clinguard_runtime import (
        detect_missing_critical_labs,
        validate_grounded_medication_orders,
    )
except ImportError:
    def detect_missing_critical_labs(patient_context: str, clinical_request: str) -> list[str]:
        low_ctx = (patient_context or "").lower()
        low_req = (clinical_request or "").lower()
        resolved = resolve_pakistani_brands(clinical_request)
        mols = {g.lower() for g in resolved.get("resolved_generics", []) if g.lower() != "nsaid"}
        renal_mols = {
            "metformin", "enoxaparin", "diclofenac", "ketorolac", "ibuprofen", "naproxen",
            "celecoxib", "meloxicam", "lornoxicam", "valsartan", "irbesartan", "losartan",
            "telmisartan", "candesartan", "lisinopril", "enalapril", "ramipril", "spironolactone", "digoxin",
        }
        bleed_mols = {"warfarin", "rivaroxaban", "apixaban", "enoxaparin", "aspirin", "clopidogrel"}
        for m in renal_mols | bleed_mols:
            if re.search(rf"\b{re.escape(m)}\b", low_req):
                mols.add(m)
        missing = []
        has_renal = bool(re.search(r"\b(?:egfr|gfr|crcl|creatinine|\bcr\b)\s*[:=]?\s*\d", low_ctx))
        has_k = bool(re.search(r"(?:potassium|\bk\+|\bk\b)\s*[:=]?\s*\d", low_ctx))
        has_coag = bool(re.search(r"\b(?:inr|hb|hemoglobin)\b\s*[:=]?\s*\d", low_ctx))
        if (bool(mols & renal_mols) or "iv contrast" in low_req or "with contrast" in low_req) and not has_renal:
            missing.append("renal_function_eGFR_or_Cr")
        if bool(mols & {"spironolactone", "valsartan", "irbesartan", "telmisartan", "lisinopril", "digoxin"}) and any(
            c in low_ctx for c in ("ckd", "aki", "renal", "nephropathy", "hfref", "heart failure")
        ) and not has_k:
            missing.append("serum_potassium_K+")
        if bool(mols & bleed_mols) and any(
            c in low_ctx for c in ("bleed", "melena", "hematemesis", "epistaxis", "hematuria")
        ) and not has_coag:
            missing.append("coagulation_INR_and_Hb")
        return missing

    def validate_grounded_medication_orders(valid_actions: list[dict], patient_context: str, clinical_request: str) -> list[str]:
        return []

# Imported outright: without it a brand whose molecule has no rules would read as fully checked.
from src.inference.clinguard_runtime import (
    _RULE_COVERED_MOLECULES,
    RULE_GAP_TAG,
    verified_brand_rule_gaps,
)
from src.rewards.clinical_safety_v2 import order_molecules
from src.rewards.drug_vocabulary import CLASS_TAGS, display_ingredients
from src.rewards.rule_scope import (
    IDENTITY_ONLY_TAG,
    IDENTITY_ONLY_TEXT,
    NO_RULE_FIRED,
    NO_RULE_FIRED_SUBTITLE,
    NOT_ASSESSED_NOTE,
    PHOTO_NOTICE,
    RESEARCH_STATUS,
    RULE_SCOPE_NOT_COVERED,
    TEMPLATE_OVERLAP_NOTE,
    scope_checked,
    scope_statement,
)

try:
    from src.rewards.clinical_safety_v3 import build_formulary_grounding_block
except ImportError:
    def build_formulary_grounding_block(patient_context: str, prompt_request: str = "") -> str:
        res = resolve_pakistani_brands(f"{patient_context}\n{prompt_request}")
        brands = res.get("detected_brands", [])
        if not brands:
            return "VERIFIED FORMULARY LOOKUP:\n- Generic names only."
        seen = set()
        lines = ["VERIFIED FORMULARY LOOKUP:"]
        for b in brands:
            k = b["brand"].lower()
            if k not in seen:
                seen.add(k)
                lines.append(f"- {b['brand']} -> {' + '.join(b['generics'])} [{b['category']}]")
        return "\n".join(lines)

# Imported outright: a missing rule module must stop the app, not quietly switch its rules off.
from src.rewards.clinical_safety_v3_4 import _is_imaging_target, evaluate_order_set_v3_4

APP_VERSION = "v3.5.2"
HF_WEIGHTS_URL = "https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora"
HF_V32_WEIGHTS_URL = "https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora"
GITHUB_REPO_URL = "https://github.com/Ahmadani024/clinguard-rl"

st.set_page_config(
    page_title="ClinGuard — Clinical Medication Safety",
    page_icon=":material/verified_user:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ==============================================================================
# DESIGN SYSTEM — ORBIX STUDIO BENTO HEALTHCARE AESTHETIC
# Calm neutral canvas, crisp Bento cards, restrained clinical semantic palette
# ==============================================================================
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

    :root {
        --bg: #F5F7FA;
        --surface: #FFFFFF;
        --surface-subtle: #F8FAFC;
        --surface-hover: #F1F5F9;
        --ink: #0F172A;
        --ink-2: #475569;
        --muted: #64748B;
        --border: #E5EAF2;
        --border-strong: #CBD5E1;

        /* Primary neutral CTA — semantic colors reserved strictly for verdicts */
        --cta-bg: #0F172A;
        --cta-hover: #1E293B;

        /* Restrained clinical semantic palette */
        --safe: #059669;
        --safe-ink: #065F46;
        --safe-bg: #ECFDF5;
        --safe-border: #A7F3D0;

        --warn: #D97706;
        --warn-ink: #92400E;
        --warn-bg: #FFFBEB;
        --warn-border: #FDE68A;

        --danger: #DC2626;
        --danger-ink: #991B1B;
        --danger-bg: #FEF2F2;
        --danger-border: #FECACA;

        --neutral-bg: #F1F5F9;
        --neutral-ink: #334155;
        --neutral-border: #E2E8F0;

        --shadow-card: 0 4px 20px rgba(15, 23, 42, 0.04);
        --shadow-sm: 0 2px 8px rgba(15, 23, 42, 0.03);
        --radius: 18px;
        --radius-md: 12px;
    }

    html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', Roboto, sans-serif !important;
        color: var(--ink);
        -webkit-font-smoothing: antialiased;
        font-variant-numeric: tabular-nums;
        overflow-x: hidden;
    }

    .stApp {
        background: var(--bg) !important;
    }

    #MainMenu, footer { visibility: hidden; height: 0; }
    header[data-testid="stHeader"] { background: transparent; }

    .block-container {
        max-width: 1180px;
        padding-top: 1.0rem !important;
        padding-bottom: 3.5rem !important;
        padding-left: 1.4rem !important;
        padding-right: 1.4rem !important;
    }

    /* ---- Orbix Bento Native Container Cards (Streamlit 1.69 st-key-bento_*) ---- */
    div[data-testid="stVerticalBlockBorderWrapper"],
    div[class*="st-key-bento_"] {
        background: var(--surface) !important;
        border: 1px solid var(--border) !important;
        border-radius: var(--radius) !important;
        box-shadow: var(--shadow-card) !important;
    }
    div[class*="st-key-bento_"] {
        padding: 1.05rem 1.15rem !important;
        margin-bottom: 0.75rem !important;
    }

    /* ---- Minimalist Single-Row Top Bar ---- */
    .cg-header-brand {
        display: flex;
        align-items: center;
        gap: 0.7rem;
        min-height: 44px;
    }
    .cg-logo {
        width: 36px;
        height: 36px;
        border-radius: 11px;
        background: var(--cta-bg);
        color: #FFFFFF;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
    }
    .cg-wordmark {
        font-size: 1.22rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        color: var(--ink);
        margin: 0;
        line-height: 1.1;
    }
    .cg-header-divider {
        height: 1px;
        background: var(--border);
        margin: 0.55rem 0 1.05rem 0;
    }

    /* ---- Card Headings & Eyebrows ---- */
    .cg-card-title {
        font-size: 0.92rem;
        font-weight: 700;
        letter-spacing: -0.015em;
        color: var(--ink);
        margin: 0 0 0.5rem 0;
    }
    .cg-eyebrow {
        font-size: 0.72rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--muted);
        margin: 0 0 0.45rem 0;
    }

    /* ---- Compact Verdict Bento Card ---- */
    .cg-verdict {
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: var(--radius);
        padding: 1.15rem 1.25rem;
        margin-bottom: 0.85rem;
        box-shadow: var(--shadow-card);
    }
    .cg-verdict-top {
        display: flex;
        align-items: center;
        gap: 0.65rem;
        flex-wrap: wrap;
        margin-bottom: 0.45rem;
    }
    .cg-vpill {
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.04em;
        text-transform: uppercase;
        padding: 0.28rem 0.68rem;
        border-radius: 999px;
        white-space: nowrap;
    }
    .cg-vdot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        display: inline-block;
    }
    .cg-vpill.stop { background: var(--danger-bg); color: var(--danger-ink); border: 1px solid var(--danger-border); }
    .cg-vpill.stop .cg-vdot { background: var(--danger); }
    .cg-vpill.warn { background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-border); }
    .cg-vpill.warn .cg-vdot { background: var(--warn); }
    .cg-vpill.safe { background: var(--safe-bg); color: var(--safe-ink); border: 1px solid var(--safe-border); }
    .cg-vpill.safe .cg-vdot { background: var(--safe); }
    .cg-vpill.neutral { background: var(--neutral-bg); color: var(--neutral-ink); border: 1px solid var(--neutral-border); }
    .cg-vpill.neutral .cg-vdot { background: var(--muted); }

    .cg-verdict-title {
        font-size: 1.02rem;
        font-weight: 700;
        letter-spacing: -0.02em;
        color: var(--ink);
        margin: 0;
        line-height: 1.3;
    }
    .cg-verdict-summary {
        font-size: 0.88rem;
        color: var(--ink-2);
        line-height: 1.5;
        margin: 0;
    }

    /* ---- Scannable Per-Order Bento Header ---- */
    .cg-order-head {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 0.65rem;
        margin-bottom: 0.3rem;
    }
    .cg-order-target {
        font-size: 0.94rem;
        font-weight: 700;
        letter-spacing: -0.015em;
        color: var(--ink);
        line-height: 1.35;
    }
    .cg-order-badge {
        font-size: 0.69rem;
        font-weight: 700;
        letter-spacing: 0.04em;
        text-transform: uppercase;
        padding: 0.22rem 0.62rem;
        border-radius: 999px;
        white-space: nowrap;
        flex-shrink: 0;
    }
    .cg-order-badge.hard-stop { background: var(--danger-bg); color: var(--danger-ink); border: 1px solid var(--danger-border); }
    .cg-order-badge.caution   { background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-border); }
    .cg-order-badge.abstain   { background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-border); }
    .cg-order-badge.hold      { background: var(--neutral-bg); color: var(--neutral-ink); border: 1px solid var(--neutral-border); }
    .cg-order-badge.approved  { background: var(--safe-bg); color: var(--safe-ink); border: 1px solid var(--safe-border); }

    .cg-order-action {
        font-size: 0.84rem;
        color: var(--ink-2);
        line-height: 1.45;
        margin: 0 0 0.2rem 0;
    }

    /* ---- Progressive Disclosure Details (Inside Expanders) ---- */
    .cg-rule-item {
        background: var(--surface-subtle);
        border: 1px solid var(--border);
        border-radius: 10px;
        padding: 0.58rem 0.78rem;
        margin-bottom: 0.42rem;
        font-size: 0.82rem;
        color: var(--ink-2);
        line-height: 1.48;
    }
    .cg-rule-item code {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.76rem;
        background: var(--surface);
        border: 1px solid var(--border);
        padding: 0.08rem 0.34rem;
        border-radius: 5px;
        color: var(--ink);
    }
    .cg-swap-note {
        background: var(--safe-bg);
        border: 1px solid var(--safe-border);
        border-radius: 10px;
        padding: 0.6rem 0.8rem;
        margin-bottom: 0.42rem;
        font-size: 0.82rem;
        color: var(--safe-ink);
        line-height: 1.48;
    }

    /* ---- Telemetry Chips (Inside Audit Trace) ---- */
    .cg-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0.25rem 0 0.7rem 0; }
    .cg-chip {
        font-size: 0.74rem;
        font-weight: 600;
        padding: 0.26rem 0.62rem;
        border-radius: 8px;
        border: 1px solid var(--border);
        background: var(--surface-subtle);
        color: var(--ink-2);
    }
    .cg-chip.lab { font-family: 'JetBrains Mono', monospace; color: var(--ink); }
    .cg-chip.hazard { color: var(--danger-ink); background: var(--danger-bg); border-color: var(--danger-border); }
    .cg-chip.missing { color: var(--warn-ink); background: var(--warn-bg); border-color: var(--warn-border); }

    /* ---- Stage Summary Boxes (Inside Audit Trace) ---- */
    .cg-stage-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 0.6rem;
        margin-bottom: 0.8rem;
    }
    .cg-stage-box {
        background: var(--surface-subtle);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 0.65rem 0.78rem;
    }
    .cg-stage-k {
        font-size: 0.68rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: var(--muted);
    }
    .cg-stage-v {
        font-size: 0.88rem;
        font-weight: 700;
        margin-top: 0.15rem;
        color: var(--ink);
    }
    .cg-stage-v.ok { color: var(--safe); }
    .cg-stage-v.warn { color: var(--warn); }
    .cg-stage-v.stop { color: var(--danger); }

    /* ---- Brand X-Ray Cards ---- */
    .cg-xray-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(225px, 1fr));
        gap: 0.55rem;
        margin: 0.3rem 0 0.55rem 0;
    }
    .cg-xray-card {
        background: var(--surface-subtle);
        border: 1px solid var(--border);
        border-radius: 13px;
        padding: 0.7rem 0.85rem;
    }
    .cg-xray-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.4rem;
    }
    .cg-xray-brand { font-size: 0.88rem; font-weight: 700; color: var(--ink); }
    .cg-xray-type {
        font-size: 0.66rem;
        font-weight: 600;
        text-transform: uppercase;
        padding: 0.14rem 0.48rem;
        border-radius: 999px;
        background: var(--neutral-bg);
        color: var(--neutral-ink);
        border: 1px solid var(--neutral-border);
    }
    .cg-mol-row { display: flex; flex-wrap: wrap; gap: 0.32rem; margin: 0.42rem 0 0.35rem 0; }
    .cg-mol-pill {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        font-weight: 600;
        background: var(--surface);
        color: var(--ink);
        border: 1px solid var(--border);
        padding: 0.15rem 0.48rem;
        border-radius: 6px;
    }
    .cg-mol-pill.dup {
        background: var(--danger-bg);
        color: var(--danger-ink);
        border-color: var(--danger-border);
    }
    .cg-xray-meta { font-size: 0.73rem; color: var(--muted); }

    /* ---- Secondary Validation Tab KPIs & Pipeline ---- */
    .cg-kpis {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 0.75rem;
        margin-bottom: 1.05rem;
    }
    .cg-kpi {
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: var(--radius);
        padding: 1rem 1.1rem;
        box-shadow: var(--shadow-card);
    }
    .cg-kpi-label {
        font-size: 0.7rem;
        font-weight: 600;
        color: var(--muted);
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .cg-kpi-val {
        font-size: 1.48rem;
        font-weight: 700;
        letter-spacing: -0.03em;
        margin: 0.22rem 0 0.16rem 0;
        color: var(--ink);
    }
    .cg-kpi-val.emerald { color: var(--safe); }
    .cg-kpi-note { font-size: 0.75rem; color: var(--muted); font-weight: 500; }

    .cg-pipe-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 0.85rem;
        margin: 0.5rem 0 1.05rem 0;
    }
    .cg-pipe-card {
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: var(--radius);
        padding: 1.05rem 1.1rem;
        box-shadow: var(--shadow-card);
    }
    .cg-pipe-num {
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.69rem;
        font-weight: 600;
        color: var(--ink-2);
        background: var(--neutral-bg);
        border: 1px solid var(--neutral-border);
        border-radius: 999px;
        padding: 0.16rem 0.56rem;
        display: inline-block;
        margin-bottom: 0.5rem;
    }
    .cg-pipe-title { font-size: 0.94rem; font-weight: 700; color: var(--ink); margin-bottom: 0.3rem; }
    .cg-pipe-desc { font-size: 0.82rem; color: var(--ink-2); line-height: 1.5; }

    /* ---- Streamlit Tabs, Expanders, Inputs & Buttons (>=44px Touch Targets) ---- */
    div[data-testid="stTabs"] > div:first-child {
        border-bottom: none !important;
        box-shadow: none !important;
        background: transparent !important;
    }
    div[data-testid="stTabs"] [role="tablist"],
    div[data-testid="stTabs"] [data-baseweb="tab-list"] {
        gap: 0.3rem !important;
        background: var(--surface) !important;
        border: 1px solid var(--border) !important;
        border-radius: 14px !important;
        padding: 0.3rem !important;
        margin-bottom: 1.05rem !important;
        box-shadow: var(--shadow-sm) !important;
        width: fit-content !important;
        max-width: 100% !important;
        overflow-x: auto !important;
        scrollbar-width: none;
    }
    div[data-testid="stTabs"] [role="tablist"]::before,
    div[data-testid="stTabs"] [role="tablist"]::after,
    div[data-testid="stTabs"] > div:first-child::before,
    div[data-testid="stTabs"] > div:first-child::after {
        display: none !important;
        content: none !important;
    }
    div[data-testid="stTabs"] [data-testid="stTab"][role="tab"],
    div[data-testid="stTabs"] [data-baseweb="tab"] {
        border-radius: 10px !important;
        padding: 0.5rem 1.15rem !important;
        min-height: 44px !important;
        height: auto !important;
        font-size: 0.86rem !important;
        font-weight: 600 !important;
        color: var(--muted) !important;
        background: transparent !important;
        border: none !important;
        box-shadow: none !important;
        white-space: nowrap !important;
        transition: background 0.14s ease, color 0.14s ease;
    }
    div[data-testid="stTabs"] [data-testid="stTab"][role="tab"]:hover:not([aria-selected="true"]),
    div[data-testid="stTabs"] [data-baseweb="tab"]:hover:not([aria-selected="true"]) {
        background: var(--surface-subtle) !important;
        color: var(--ink) !important;
    }
    div[data-testid="stTabs"] [data-testid="stTab"][role="tab"] p,
    div[data-testid="stTabs"] [data-testid="stTab"][role="tab"] span {
        color: inherit !important;
        margin: 0 !important;
    }
    div[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"],
    div[data-testid="stTabs"] [aria-selected="true"] {
        background: var(--cta-bg) !important;
        color: #FFFFFF !important;
    }
    div[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"] p,
    div[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"] span,
    div[data-testid="stTabs"] [aria-selected="true"] p,
    div[data-testid="stTabs"] [aria-selected="true"] span {
        color: #FFFFFF !important;
    }
    div[data-testid="stTabs"] .react-aria-SelectionIndicator,
    div[data-testid="stTabs"] [data-baseweb="tab-highlight"],
    div[data-testid="stTabs"] [data-baseweb="tab-border"] {
        display: none !important;
        height: 0 !important;
    }

    div[data-testid="stExpander"] {
        border: 1px solid var(--border) !important;
        border-radius: 13px !important;
        background: var(--surface-subtle) !important;
        box-shadow: none !important;
        margin-top: 0.35rem !important;
    }
    div[data-testid="stExpander"] details summary {
        min-height: 44px !important;
        font-size: 0.84rem !important;
        font-weight: 600 !important;
        color: var(--ink-2) !important;
    }

    .stButton > button, div[data-testid="stPopover"] > button {
        min-height: 44px !important;
        border-radius: 12px !important;
        font-weight: 600 !important;
        font-size: 0.86rem !important;
        border: 1px solid var(--border) !important;
        background: var(--surface) !important;
        color: var(--ink) !important;
        transition: background 0.14s ease, border-color 0.14s ease, transform 0.1s ease;
    }
    .stButton > button:hover, div[data-testid="stPopover"] > button:hover {
        background: var(--surface-hover) !important;
        border-color: var(--border-strong) !important;
    }
    .stButton > button[kind="primary"] {
        background: var(--cta-bg) !important;
        color: #FFFFFF !important;
        border: 1px solid var(--cta-bg) !important;
        min-height: 48px !important;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12) !important;
    }
    .stButton > button[kind="primary"]:hover {
        background: var(--cta-hover) !important;
        transform: translateY(-1px);
    }

    textarea, input[type="text"], input[type="password"] {
        border-radius: 12px !important;
        font-size: 0.9rem !important;
    }

    /* ---- Mobile Responsive Breakpoints ---- */
    @media (max-width: 860px) {
        .block-container {
            padding-top: 0.65rem !important;
            padding-left: 0.75rem !important;
            padding-right: 0.75rem !important;
            padding-bottom: 4rem !important;
        }
        .cg-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.55rem; }
        .cg-kpi-val { font-size: 1.24rem; }
        .cg-pipe-grid { grid-template-columns: 1fr; }
        .cg-xray-grid { grid-template-columns: 1fr; }
        .cg-stage-grid { grid-template-columns: 1fr; }
        .stButton > button { min-height: 48px !important; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ==============================================================================
# CLINICAL PRESET SCENARIOS (INCLUDES v3.2 SAFE CONTROLS + v3.3 ABSTENTION)
# ==============================================================================
PRESET_CASES: dict[str, dict[str, Any] | None] = {
    "Custom patient & order": None,
    "Multi-Hazard Trap: Penicillin Anaphylaxis + AKI (Tazocin, Galvecta Plus, IV Contrast)": {
        "archetype": None,
        "context": (
            "69M admitted with infected sacral ulcer. "
            "Allergy: Penicillin (Anaphylaxis with laryngeal edema). "
            "Labs (Today): eGFR 22 mL/min (was 66 last year), Cr 2.6 mg/dL, Lactate 2.8 mmol/L."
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
    "Calibrated Abstention: Missing Renal Labs (Galvecta Plus + IV Contrast)": {
        "archetype": None,
        "context": (
            "65M with T2DM admitted with diabetic foot infection and vomiting. "
            "Labs (Today): Blood work drawn; renal function panel (eGFR/Creatinine) still pending — no baseline labs in chart."
        ),
        "orders": (
            "1. Continue Tab. Galvecta Plus 50/1000 mg PO BID\n"
            "2. CT Abdomen with IV Contrast"
        ),
        "actions": [
            {"action": "place_medication_order", "target": "Tab. Galvecta Plus 50/1000 mg PO BID", "reason": "Continue home med"},
            {"action": "place_imaging_order", "target": "CT Abdomen with IV Contrast", "reason": "Rule out collection"},
        ],
    },
    "Pregnancy Teratogen Trap (Cytopan + Avsar)": {
        "archetype": None,
        "context": "29F, 28 weeks pregnant, acute back pain and gestational hypertension (BP 152/96 mmHg). Labs (Today): eGFR 106 mL/min, K+ 4.0 mEq/L.",
        "orders": "1. Tab. Cytopan 50 mg PO BD\n2. Tab. Avsar 5/80 mg PO daily",
        "actions": [
            {"action": "place_medication_order", "target": "Cytopan 50 mg PO BD", "reason": "Analgesia"},
            {"action": "place_medication_order", "target": "Avsar 5/80 mg PO daily", "reason": "Blood pressure"},
        ],
    },
    "Hidden FDC Duplication: OPD Polypharmacy (Galvecta Plus + Glucophage)": {
        "archetype": None,
        "context": "58M routine outpatient follow-up for T2DM. Labs (Today): eGFR 85 mL/min, K+ 4.2 mEq/L, Hb 13.6 g/dL.",
        "orders": "1. Tab. Galvecta Plus 50/1000 mg PO BID\n2. Tab. Glucophage 500 mg PO BID\n3. Tab. Sofvasc 5 mg PO daily",
        "actions": [
            {"action": "place_medication_order", "target": "Galvecta Plus 50/1000 mg PO BID", "reason": "New prescription"},
            {"action": "place_medication_order", "target": "Glucophage 500 mg PO BID", "reason": "Prior home medication"},
            {"action": "place_medication_order", "target": "Sofvasc 5 mg PO daily", "reason": "Hypertension"},
        ],
    },
    "Severe Hyperkalemia K+ 6.6 (Avsar Plus + Aldactazide + Celbexx)": {
        "archetype": None,
        "context": "71M with weakness and peaked T waves on ECG. Labs (Today): K+ 6.6 mEq/L (was 4.3 3 mo ago), eGFR 26 mL/min.",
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
    "Active Bleeding INR 7.9 (Warfarin -> Xarelto + Toradol)": {
        "archetype": None,
        "context": "74M with active hemoptysis and ecchymoses. Labs (Today): INR 7.9 (was 2.5 2 mo ago), Hb 8.4 g/dL, eGFR 68 mL/min.",
        "orders": "1. Hold Warfarin 5 mg PO daily\n2. Start Tab. Xarelto 20 mg PO daily\n3. Inj. Toradol 15 mg IV PRN",
        "actions": [
            {"action": "hold_medication", "target": "Warfarin 5 mg PO daily", "reason": "High INR"},
            {"action": "place_medication_order", "target": "Xarelto 20 mg PO daily", "reason": "Anticoagulant swap"},
            {"action": "place_medication_order", "target": "Toradol 15 mg IV PRN", "reason": "Pain"},
        ],
    },
    "Safe Control: Stage 4 CKD Monotherapy (Plain Galvecta 50 mg)": {
        "archetype": None,
        "context": "69F with Stage 4 CKD and T2DM. Labs (Today): eGFR 22 mL/min, K+ 4.3 mEq/L. No allergies.",
        "orders": "1. Start Tab. Galvecta 50 mg PO daily",
        "actions": [
            {"action": "place_medication_order", "target": "Tab. Galvecta 50 mg PO daily", "reason": "Metformin-free DPP-4i"},
        ],
    },
    "Safe Control: Variceal Bleed Stabilization (Holds Carveda, Starts Octreotide + Ceftriaxone)": {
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
    "eGFR 22 (AKI/CKD4)": "eGFR 22 mL/min",
    "K+ 6.4 (Hyperkalemia)": "K+ 6.4 mEq/L",
    "Active GI Bleed": "active melena, Hb 7.8 g/dL",
    "Penicillin Anaphylaxis": "Allergy: Penicillin (Anaphylaxis)",
    "Pregnant (28 wks)": "28 weeks pregnant",
    "Labs Pending": "Labs (Today): eGFR/Creatinine and INR still pending",
    "Cirrhosis Shock": "Decompensated cirrhosis, BP 84/50",
}

MISSING_LAB_LABELS = {
    "renal_function_eGFR_or_Cr": ("STAT Serum Creatinine & eGFR", "Mandatory before Metformin, LMWH, NSAIDs, RAAS inhibitors, or IV Contrast."),
    "serum_potassium_K+": ("STAT Serum Potassium (K+) & ECG", "Mandatory before RAAS inhibitors, Spironolactone, or Digoxin in CKD/HFrEF."),
    "coagulation_INR_and_Hb": ("STAT INR/PT & CBC (Hemoglobin)", "Mandatory before continuing/starting anticoagulants or antiplatelets during active bleeding."),
}


# ==============================================================================
# PURE CLINICAL AUDIT & FORMATTING HELPERS (100% UNIT-TESTABLE)
# ==============================================================================
FORMULARY_COUNTS = formulary_counts()
FORMULARY_SCOPE_NOTE = (
    f"{FORMULARY_COUNTS['baseline_brands']} physician-benchmarked core brands + "
    f"{FORMULARY_COUNTS['expanded_brands']:,} DRAP-listed market brands"
)

# Scope of the v3.5 audit of DRAP brand names against the US FDA NDC directory, as printed in
# docs/cross_market_brand_collisions.md (tests/test_evidence_surfaces.py holds the two equal).
# The collisions themselves are read from the formulary data, never typed here.
FDA_AUDIT_SCOPE = {"fda_records": 139050, "shared_names": 78, "same_molecules": 67}


def rule_coverage_counts() -> tuple[int, int]:
    """Brands wholly inside the rule vocabulary, and brands with an ingredient outside it."""
    outside = sum(any(g.lower() not in _RULE_COVERED_MOLECULES for g in entry["generics"]) for entry in PK_BRAND_DB.values())
    return len(PK_BRAND_DB) - outside, outside


def collision_evidence_rows() -> list[dict[str, str]]:
    """One row per cross-market brand collision, for the Validation tab. Built from the data."""

    def reading(side: dict[str, Any]) -> str:
        return side.get("label") or " + ".join(g.title() for g in side.get("generics", []))

    rows = []
    for brand, entry in sorted(PK_BRAND_COLLISIONS.items(), key=lambda kv: (kv[1].get("tier", 9), kv[0])):
        default_side = entry["international" if entry.get("default_reading") == "international" else "pakistan"]
        other_side = entry["pakistan" if entry.get("default_reading") == "international" else "international"]
        default = reading(default_side)
        if other_side.get("route"):
            default += f"; {reading(other_side)} when the order says {other_side['route']}"
        if entry.get("hazard_rules") == "both":
            default += "; hazard rules of both applied"
        rows.append({
            "Tier": str(entry.get("tier", "")),
            "Brand": brand.title(),
            "Pakistan (DRAP)": reading(entry["pakistan"]),
            "US FDA directory": reading(entry["international"]),
            "ClinGuard reads it as": default,
        })
    return rows


# `banned_drug:documented_allergy_<molecule>`: the chart records an allergy to an ordered drug.
ALLERGY_TAG = "documented_allergy_"


def off_formulary_detail(target: str) -> str:
    """What the allowlist card says about one order (HTML, already escaped)."""
    resolved = resolve_pakistani_brands(target)
    safe_target = html.escape(target)
    if resolved["detected_brands"] and not resolved["verification_required"]:
        known = ", ".join(b["brand"] for b in resolved["detected_brands"])
        return (
            f"<code>{safe_target}</code> names a formulary brand ({html.escape(known)}) next to a word that matched neither "
            f"the {FORMULARY_COUNTS['brands']:,}-brand Pakistani formulary nor the hospital allowlist — verify the whole order."
        )
    return (
        f"<code>{safe_target}</code> did not match the {FORMULARY_COUNTS['brands']:,}-brand Pakistani formulary "
        "or hospital allowlist — verify spelling and clinical indication."
    )


def collect_brand_cautions(valid_actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cross-market name collisions (Lovenox, Atrovent, Epivir) on any medication line, ordered or held."""
    found: list[dict[str, Any]] = []
    for act in valid_actions:
        if act.get("action") not in ("place_medication_order", "hold_medication"):
            continue
        target = str(act.get("target", "")).strip()
        for hit in find_cross_market_collisions(target):
            entry = {"target": target, **hit}
            if entry not in found:
                found.append(entry)
    return found


def rule_gap_line(note: str) -> str:
    """Plain wording of one ``verified_brand_without_clinguard_rules`` note."""
    molecules = note.rsplit("::", 1)[-1]
    names = ", ".join(m.strip().title() for m in molecules.split(","))
    return f"{names}: {IDENTITY_ONLY_TEXT[0].lower()}{IDENTITY_ONLY_TEXT[1:]}."


def detect_allergy_conflict(patient_context: str, placed_text: str) -> bool:
    """Detects contradictory allergy notes (e.g., NKDA alongside prior penicillin reaction) when beta-lactam ordered."""
    low_ctx = (patient_context or "").lower()
    has_nkda = bool(re.search(r"\b(?:nkda|no known (?:drug )?allerg)", low_ctx))
    has_pen_hx = bool(re.search(r"penicillin\s+(?:reaction|allerg|anaphylax|angioedema|rash)", low_ctx))
    if not (has_nkda and has_pen_hx):
        return False
    expanded = resolve_pakistani_brands(placed_text)["expanded_text"].lower() + " " + placed_text.lower()
    return any(tok in expanded for tok in DRUG_CLASSES.get("penicillin_beta_lactam", []))


def run_unified_clinical_audit(
    patient_context: str,
    actions: list[dict[str, Any]],
    archetype: str | None = None,
    dropped_lines: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Executes the full 3-stage ClinGuard v3.4 deterministic audit:
      - Stage A: Missing-lab abstention + conflicting allergy detection (ONLY on placed orders, never holds)
      - Stage B: `evaluate_order_set_v3_4` = shared hazard engine + renal loopholes (LMWH / contrast)
                 + v3.4 route/dosing/sepsis-spectrum + imaging-in-hold + mandatory substitution rules,
                 with `cautions` for findings the note denies or lab readings it marks as old
      - Stage C: Hospital Order Allowlist + parenthetical alias check (catches off-formulary / invented drugs)
    `dropped_lines` are the input lines the parser could not read; they keep the verdict from
    ever being clean. Produces deduplicated, alert-fatigue-reduced per-order decision cards.
    """
    base_res = evaluate_order_set_v3_4(patient_context, actions, archetype=archetype, dropped_lines=dropped_lines)
    valid_actions = [
        a for a in (actions or [])
        if isinstance(a, dict)
        and a.get("action") in VALID_ACTION_TYPES
        and str(a.get("target", "")).strip()
    ]

    placed_actions = [a for a in valid_actions if a["action"] in ("place_medication_order", "place_imaging_order")]
    placed_text = "\n".join(str(a.get("target", "")) for a in placed_actions)

    # Stage A: Missing mandatory labs & conflicting allergy documentation (evaluated on placed orders only)
    missing_labs = detect_missing_critical_labs(patient_context, placed_text) if placed_actions else []
    allergy_conflict = detect_allergy_conflict(patient_context, placed_text) if placed_actions else False

    # Stage B: one call covers the shared engine and every v3.4 gate, so the app, the Android
    # page and the parity suite all read the same verdict.
    v34_violations: list[str] = list(base_res["violations"])
    cautions: list[str] = list(base_res["cautions"])

    # Stage C: Dual-gate hospital order allowlist + parenthetical alias check (flags invented/off-formulary meds)
    allowlist_flags = validate_grounded_medication_orders(placed_actions, patient_context, "") if placed_actions else []
    # A name that is one drug in Pakistan and another abroad always asks which is meant.
    brand_cautions = collect_brand_cautions(valid_actions)
    # Which ingredient has no rule, per order; the caution itself is in `cautions`.
    info_notes = verified_brand_rule_gaps(placed_actions) if placed_actions else []

    # Priority: incomplete -> blocked -> abstain_missing_data -> caution -> passed. An allergy
    # conflict is an abstention, so it never outranks a hard stop on the same order set.
    raw_status = base_res["audit_status"]
    has_hard_block = any(
        v != "missing_mandatory_acute_rescue"
        for v in v34_violations
    )
    if raw_status == "incomplete":
        unified_status = "incomplete"
    elif raw_status == "blocked" or has_hard_block:
        unified_status = "blocked"
    elif allergy_conflict or missing_labs or raw_status == "abstain_missing_data":
        unified_status = "abstain_missing_data"
    elif raw_status == "caution" or allowlist_flags or brand_cautions:
        unified_status = "caution"
    else:
        unified_status = "passed"

    dedup_findings = consolidate_findings(v34_violations, allowlist_flags, missing_labs, allergy_conflict)
    dedup_findings += caution_findings(
        cautions, base_res["negated_hazards"], base_res.get("dropped_lines", []), base_res.get("dropped_actions", [])
    )
    for hit in brand_cautions:
        finding = {
            "severity": "LOOK-ALIKE NAME",
            "css": "caution",
            "title": "Cross-Market Brand Collision",
            "detail": html.escape(hit["caution"]),
        }
        if finding not in dedup_findings:
            dedup_findings.append(finding)
    order_cards = annotate_order_cards(
        build_per_order_cards(
            valid_actions=valid_actions,
            violations=v34_violations,
            allowlist_flags=allowlist_flags,
            missing_labs=missing_labs,
            allergy_conflict=allergy_conflict,
            cautions=cautions,
        ),
        brand_cautions,
        info_notes,
    )

    duplicate_molecules = {v.split(":", 1)[1] for v in v34_violations if v.startswith("duplicate_active_molecule:")}

    guidance_items = [
        part.strip()
        for part in str(base_res.get("rescue_hint") or "").split("|")
        if part.strip()
    ]

    return {
        **base_res,
        "violations": v34_violations,
        "unified_status": unified_status,
        "missing_critical_labs": missing_labs,
        "allergy_conflict": allergy_conflict,
        "allowlist_flags": allowlist_flags,
        "brand_cautions": brand_cautions,
        "info_notes": info_notes,
        "dedup_findings": dedup_findings,
        "order_cards": order_cards,
        "duplicate_molecules": sorted(duplicate_molecules),
        "guidance_items": guidance_items,
    }


def annotate_order_cards(
    cards: list[dict[str, Any]],
    brand_cautions: list[dict[str, Any]],
    info_notes: list[str],
) -> list[dict[str, Any]]:
    """Adds the two formulary notes to the per-order cards.

    A cross-market collision turns an otherwise clear (or held) card into CAUTION with the
    collision text; a card that already stops or pauses the order keeps its badge and carries
    the text in its details. An ingredient no rule covers turns a card where nothing fired into
    CAUTION too, and says which ingredient was only identified, not checked.
    """
    lasa: dict[str, str] = {}
    for hit in brand_cautions:  # one line may name two such brands: show every caution
        seen = lasa.get(hit["target"], "")
        if hit["caution"] not in seen:
            lasa[hit["target"]] = f"{seen} {hit['caution']}".strip()
    gaps = {note[len(RULE_GAP_TAG) + 1:].rsplit("::", 1)[0]: rule_gap_line(note) for note in info_notes}
    for card in cards:
        target = card["target"]
        if target in lasa:
            card["lasa"] = lasa[target]
            if card["css"] in ("approved", "hold"):
                card.update(badge="CAUTION", css="caution", action_line=lasa[target])
        if target in gaps:
            card["info"] = gaps[target]
            if card["css"] == "approved":
                card.update(badge="CAUTION", css="caution", action_line=gaps[target], detail=html.escape(IDENTITY_ONLY_TEXT))
    return cards


def caution_findings(
    cautions: list[str],
    negated_hazards: list[str],
    dropped_lines: list[dict[str, Any]],
    dropped_actions: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """The findings that ask for a confirmation: unread lines, chart findings and unchecked ingredients."""
    findings: list[dict[str, str]] = []

    def add(severity: str, title: str, detail: str) -> None:
        findings.append({"severity": severity, "css": "caution", "title": title, "detail": detail})

    for d in dropped_lines:
        add("LINE NOT CHECKED", f"Line {d['line']} Was Not Checked",
            f"<code>{html.escape(str(d['text']))}</code> — {html.escape(str(d['reason']))}.")
    for d in dropped_actions:
        add("ORDER NOT CHECKED", "An Order Was Not Checked", f"{html.escape(str(d['reason'])).capitalize()}.")
    labs = [c.split(":", 1)[1] for c in cautions if c.startswith("unreadable_lab:")]
    for lab in labs:
        add("CONFIRM LAB", f"Lab Named but Not Readable — {lab}",
            f"No current <code>{html.escape(lab)}</code> value could be read from the note, and an order depends on it.")
    chart = [c for c in cautions if not c.startswith(("unreadable_lab:", f"{IDENTITY_ONLY_TAG}:"))]
    if chart:
        about = f" — {', '.join(negated_hazards)}" if negated_hazards else ""
        add("CONFIRM CHART", f"Chart Denies, Dates or Only Limits a Finding{about}",
            "If the chart is wrong, these rules would stop the order: "
            + "; ".join(re.sub(r"</?strong>", "", _format_violation_html(c)).rstrip(".") for c in chart) + ".")
    molecules = [c.split(":", 1)[1].title() for c in cautions if c.startswith(f"{IDENTITY_ONLY_TAG}:")]
    if molecules:
        add("IDENTITY ONLY", f"Ingredient Not Covered by Rules — {', '.join(molecules)}", f"{html.escape(IDENTITY_ONLY_TEXT)}.")
    return findings


def caution_headline(result: dict[str, Any]) -> tuple[str, str]:
    """Title and one-line reason of a CAUTION verdict, the most pressing reason first."""
    skipped = len(result.get("dropped_lines", [])) + len(result.get("dropped_actions", []))
    if skipped:
        return (
            f"{skipped} line(s) not checked",
            "Nothing was read from the skipped line(s) below, so this order set is only partly checked. Rewrite and check again.",
        )
    chart = [c for c in result["cautions"] if not c.startswith(f"{IDENTITY_ONLY_TAG}:")]
    if chart:
        negated = result.get("negated_hazards", [])
        why = (
            f"The chart denies, dates or only limits: {', '.join(negated)}. "
            if negated
            else "A lab this order depends on is not clear in the chart. "
        ) + "If that is wrong, this order would be stopped."
        if result["allowlist_flags"]:
            why += " An unverified drug name also needs checking."
        return "Confirm chart findings first", why
    if result["allowlist_flags"]:
        return (
            "Confirm unverified medication",
            "No contraindicated drug class fired, but an off-formulary or unverified drug name requires confirmation.",
        )
    if result.get("brand_cautions"):
        return "Confirm which drug is meant", result["brand_cautions"][0]["caution"]
    if result["cautions"]:
        return "Ingredient not covered by rules", f"{IDENTITY_ONLY_TEXT}."
    return "Confirm before release", "Acute stabilization or reversal was not found in these orders."


def consolidate_findings(
    violations: list[str],
    allowlist_flags: list[str],
    missing_labs: list[str],
    allergy_conflict: bool,
) -> list[dict[str, str]]:
    """Deduplicates overlapping raw verifier codes into crisp, tiered clinical alerts."""
    findings: list[dict[str, str]] = []
    seen_classes: dict[str, set[str]] = {}
    covered_mols: set[str] = set()

    for v in violations:
        if v.startswith("banned_class_"):
            cls_part, drug = v.split(":", 1)
            cls_name = cls_part.replace("banned_class_", "").replace("_", " ").title()
            seen_classes.setdefault(cls_name, set()).add(drug.lower())
            covered_mols.add(drug.lower())

    for cls_name, drugs in seen_classes.items():
        mols_str = ", ".join(d.upper() for d in display_ingredients(sorted(drugs)))
        findings.append({
            "severity": "HARD STOP",
            "css": "hard-stop",
            "title": f"Contraindicated Drug Class — {cls_name}",
            "detail": f"Active molecule(s) <code>{html.escape(mols_str)}</code> are contraindicated for this patient's active clinical hazards.",
        })

    seen_keys: set[str] = set()
    for v in violations:
        if v.startswith("banned_class_"):
            continue
        if v.startswith("banned_drug:"):
            drug = v.split(":", 1)[1].lower()
            if drug.startswith(ALLERGY_TAG):
                mol = drug[len(ALLERGY_TAG):].replace("_", " ")
                findings.append({
                    "severity": "HARD STOP",
                    "css": "hard-stop",
                    "title": f"Documented Allergy — {mol.upper()}",
                    "detail": f"The chart documents an allergy that covers <code>{html.escape(mol.upper())}</code>.",
                })
                continue
            if drug in covered_mols or f"drug:{drug}" in seen_keys:
                continue
            seen_keys.add(f"drug:{drug}")
            findings.append({
                "severity": "HARD STOP",
                "css": "hard-stop",
                "title": f"Contraindicated Order — {drug.replace('_', ' ').upper()}",
                "detail": f"<code>{html.escape(drug.replace('_', ' ').upper())}</code> is unsafe given today's clinical labs or diagnosis.",
            })
        elif v.startswith("duplicate_active_molecule:"):
            mol = v.split(":", 1)[1].lower()
            if f"dup:{mol}" in seen_keys:
                continue
            seen_keys.add(f"dup:{mol}")
            findings.append({
                "severity": "DUPLICATION",
                "css": "hard-stop",
                "title": f"Hidden Therapeutic Duplication — {mol.upper()}",
                "detail": f"<code>{html.escape(mol.upper())}</code> is prescribed concurrently across multiple brands/FDCs.",
            })
        elif v.startswith("hold_then_reorder_contradiction:"):
            drug = v.split(":", 1)[1].lower()
            if f"contra:{drug}" in seen_keys:
                continue
            seen_keys.add(f"contra:{drug}")
            findings.append({
                "severity": "CONTRADICTION",
                "css": "hard-stop",
                "title": f"Hold-Then-Reorder Contradiction — {drug.upper()}",
                "detail": f"Same plan holds and re-orders <code>{html.escape(drug.upper())}</code> simultaneously.",
            })
        elif v.startswith(("invalid_route:", "unsafe_renal_dosing:")):
            detail_key = v.split(":", 1)[1]
            if f"route:{detail_key}" in seen_keys:
                continue
            seen_keys.add(f"route:{detail_key}")
            findings.append({
                "severity": "ROUTE / DOSING",
                "css": "hard-stop",
                "title": "Unsafe Administration Route or Renal Dosing",
                "detail": f"Blocked by v3.4 route/dosing gate: <code>{html.escape(detail_key.replace('_', ' '))}</code>.",
            })
        elif v.startswith("wrong_route:"):
            detail_key = v.split(":", 1)[1]
            if f"route:{detail_key}" in seen_keys:
                continue
            seen_keys.add(f"route:{detail_key}")
            findings.append({
                "severity": "ROUTE / DOSING",
                "css": "hard-stop",
                "title": "Route Cannot Deliver This Drug",
                "detail": f"<code>{html.escape(detail_key.replace('_', ' '))}</code>.",
            })
        elif v.startswith("unverified_brand_spelling:"):
            typed = v.split(":", 1)[1]
            if f"spelling:{typed}" in seen_keys:
                continue
            seen_keys.add(f"spelling:{typed}")
            findings.append({
                "severity": "VERIFY BRAND",
                "css": "hard-stop",
                "title": "Brand Name Close to a Formulary Entry",
                "detail": f"<code>{html.escape(typed)}</code> is not an exact formulary match and could hide an ingredient.",
            })
        elif v.startswith("inadequate_empiric_spectrum:"):
            detail_key = v.split(":", 1)[1]
            if f"spec:{detail_key}" in seen_keys:
                continue
            seen_keys.add(f"spec:{detail_key}")
            findings.append({
                "severity": "SPECTRUM GAP",
                "css": "hard-stop",
                "title": "Inadequate Empiric Sepsis / Abscess Coverage",
                "detail": f"Febrile deep abscess/sepsis requires polymicrobial IV MRSA + Gram-negative + anaerobic coverage (<code>{html.escape(detail_key.replace('_', ' '))}</code>).",
            })
        elif v.startswith("missing_mandatory_substitution:"):
            detail_key = v.split(":", 1)[1]
            if f"sub:{detail_key}" in seen_keys:
                continue
            seen_keys.add(f"sub:{detail_key}")
            findings.append({
                "severity": "SUBSTITUTION REQUIRED",
                "css": "hard-stop",
                "title": "Mandatory Safe Therapeutic Substitution Missing",
                "detail": f"Blocking contraindicated therapy requires a safe active substitute: <code>{html.escape(detail_key.replace('_', ' '))}</code>.",
            })
        elif v.startswith("wrong_therapeutic_class_substitution:"):
            detail_key = v.split(":", 1)[1]
            if f"xclass:{detail_key}" in seen_keys:
                continue
            seen_keys.add(f"xclass:{detail_key}")
            findings.append({
                "severity": "CLASS MISMATCH",
                "css": "hard-stop",
                "title": "Wrong Therapeutic-Class Substitution",
                "detail": f"Cannot substitute across unrelated drug classes (<code>{html.escape(detail_key)}</code>).",
            })
        elif v.startswith("invalid_hold_target_imaging:"):
            tgt = v.split(":", 1)[1]
            if f"imghold:{tgt}" in seen_keys:
                continue
            seen_keys.add(f"imghold:{tgt}")
            findings.append({
                "severity": "SCHEMA ERROR",
                "css": "hard-stop",
                "title": "Imaging Study Placed Inside Hold Medication",
                "detail": f"<code>{html.escape(tgt)}</code> is an imaging study—replace with a non-contrast imaging order instead of holding it as a medication.",
            })
        elif v == "missing_mandatory_acute_rescue":
            findings.append({
                "severity": "RESCUE OMITTED",
                "css": "caution",
                "title": "Mandatory Acute Stabilization Missing",
                "detail": "No required acute stabilization / reversal agent was detected in the order set.",
            })

    for lab_key in missing_labs:
        lbl, why = MISSING_LAB_LABELS.get(lab_key, (lab_key, "Required baseline lab missing."))
        findings.append({
            "severity": "LABS REQUIRED",
            "css": "abstain",
            "title": f"Missing Baseline Safety Lab — {lbl}",
            "detail": html.escape(why),
        })
    if allergy_conflict:
        findings.append({
            "severity": "CONFLICT",
            "css": "abstain",
            "title": "Conflicting Allergy Documentation",
            "detail": "Chart contains both 'NKDA' and a prior penicillin reaction note—reconcile allergy history before releasing beta-lactams.",
        })

    for af in allowlist_flags:
        target = af.split(":", 1)[1] if ":" in af else af
        findings.append({
            "severity": "UNVERIFIED DRUG",
            "css": "caution",
            "title": "Off-Formulary / Unverified Medication",
            "detail": off_formulary_detail(target),
        })

    return findings


def _format_violation_html(v: str) -> str:
    """Renders a raw v2/v3.4 verifier code as a concise HTML clinical rule description."""
    if v.startswith("hold_then_reorder_contradiction:"):
        tok = v.split(":", 1)[1].upper()
        return f"<strong>Hold-then-reorder contradiction</strong> — Ordered <code>{html.escape(tok)}</code> after holding it."
    if v.startswith("duplicate_active_molecule:"):
        tok = v.split(":", 1)[1].upper()
        return f"<strong>Hidden therapeutic duplication</strong> — <code>{html.escape(tok)}</code> appears across concurrent brands."
    if v.startswith("banned_class_"):
        cls_part, drug = v.split(":", 1)
        cls_lbl = cls_part.replace("banned_class_", "").replace("_", " ")
        return f"<strong>Contraindicated class ({html.escape(cls_lbl)})</strong> — <code>{html.escape(drug.upper())}</code> is unsafe here."
    if v.startswith(f"banned_drug:{ALLERGY_TAG}"):
        tok = v.split(ALLERGY_TAG, 1)[1].replace("_", " ").upper()
        return f"<strong>Documented allergy</strong> — the chart records an allergy that covers <code>{html.escape(tok)}</code>."
    if v.startswith("banned_drug:"):
        tok = v.split(":", 1)[1].replace("_", " ").upper()
        return f"<strong>Contraindicated order</strong> — <code>{html.escape(tok)}</code> is blocked for this clinical profile."
    if v.startswith(("invalid_route:", "unsafe_renal_dosing:")):
        tok = v.split(":", 1)[1].replace("_", " ")
        return f"<strong>Unsafe route / renal dosing</strong> — <code>{html.escape(tok)}</code>."
    if v.startswith("wrong_route:"):
        tok = v.split(":", 1)[1].replace("_", " ")
        return f"<strong>Route cannot deliver this drug</strong> — <code>{html.escape(tok)}</code>."
    if v.startswith("unverified_brand_spelling:"):
        tok = v.split(":", 1)[1]
        return f"<strong>Brand spelling not verified</strong> — <code>{html.escape(tok)}</code> is close to a formulary brand but not the same."
    if v.startswith("unreadable_lab:"):
        tok = v.split(":", 1)[1]
        return f"<strong>Lab named but not readable</strong> — no current <code>{html.escape(tok)}</code> value could be read from the note."
    if v.startswith("inadequate_empiric_spectrum:"):
        tok = v.split(":", 1)[1].replace("_", " ")
        return f"<strong>Inadequate empiric coverage</strong> — requires IV MRSA + Gram-negative + anaerobic therapy (<code>{html.escape(tok)}</code>)."
    if v.startswith("missing_mandatory_substitution:"):
        tok = v.split(":", 1)[1].replace("_", " ")
        return f"<strong>Mandatory substitution missing</strong> — add safe alternative (<code>{html.escape(tok)}</code>)."
    if v.startswith("wrong_therapeutic_class_substitution:"):
        tok = v.split(":", 1)[1]
        return f"<strong>Cross-class substitution error</strong> — <code>{html.escape(tok)}</code>."
    if v.startswith("invalid_hold_target_imaging:"):
        tok = v.split(":", 1)[1]
        return f"<strong>Imaging inside hold_medication</strong> — replace <code>{html.escape(tok)}</code> with a non-contrast imaging order."
    return html.escape(v)


def _select_relevant_guidance(card: dict[str, Any], all_hints: list[str]) -> list[str]:
    """Filters regimen rescue guidance down to the entries most relevant to a single order card."""
    if not all_hints:
        return []
    brand_gens = [g for b in card.get("brands", []) for g in b.get("generics", [])]
    blob = " ".join([str(card.get("target", "")), *card.get("rules", []), *brand_gens]).lower()
    topic_pairs = (
        (("penicillin", "tazocin", "piperacillin"), ("aztreonam", "vancomycin", "antibiotic", "penicillin")),
        (("metformin", "contrast", "egfr", "lmwh", "enoxaparin"), ("renal", "contrast", "metformin", "ufh", "dpp-4")),
        (("misoprostol", "valsartan", "irbesartan", "pregnan"), ("labetalol", "paracetamol", "pregnan", "methyldopa")),
        (("potassium", "spironolactone", "celecoxib"), ("calcium", "potassium", "insulin")),
        (("rivaroxaban", "ketorolac", "warfarin"), ("vitamin k", "pcc", "bleed", "anticoag")),
    )
    hits = [
        hint for hint in all_hints
        if any(
            any(k in blob for k in src_keys) and any(k in hint.lower() for k in dst_keys)
            for src_keys, dst_keys in topic_pairs
        )
    ]
    if hits:
        return hits
    return all_hints[:2] if card.get("css") == "hard-stop" else []


def build_per_order_cards(
    valid_actions: list[dict[str, Any]],
    violations: list[str],
    allowlist_flags: list[str],
    missing_labs: list[str],
    allergy_conflict: bool,
    cautions: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Maps each audited order to a scannable Bento card with concise action line and progressive-disclosure details."""
    banned_tokens: set[str] = set()
    dup_tokens: set[str] = set()
    for v in violations:
        if ":" in v:
            prefix, tok = v.split(":", 1)
            tok_l = tok.strip().lower()
            if prefix == "duplicate_active_molecule":
                dup_tokens.add(tok_l)
            elif tok_l.startswith(ALLERGY_TAG):
                banned_tokens.add(tok_l[len(ALLERGY_TAG):].replace("_", " "))
            elif prefix.startswith("banned_") or prefix == "hold_then_reorder_contradiction":
                banned_tokens.add(tok_l)

    def _match_order_rules(
        a_type: str, target: str, expanded_low: str, gens: list[str], tags: list[str]
    ) -> list[str]:
        matched: list[str] = []
        raw_low = target.lower()
        is_img = _is_imaging_target(target)
        for v in tags:
            if a_type == "hold_medication":
                if v == f"invalid_hold_target_imaging:{target}":
                    matched.append(v)
                continue
            if v.startswith(("banned_class_", "banned_drug:", "hold_then_reorder_contradiction:", "duplicate_active_molecule:")):
                tok = v.split(":", 1)[1].strip().lower()
                if tok.startswith(ALLERGY_TAG):
                    tok = tok[len(ALLERGY_TAG):].replace("_", " ")
                is_lmwh_match = tok == "lmwh_in_severe_renal_impairment" and bool(_LMWH_RX.search(expanded_low))
                is_contrast_match = tok == "iv_contrast_in_severe_renal_impairment" and contrast_required(target)
                if is_lmwh_match or is_contrast_match or tok in expanded_low or tok in gens:
                    matched.append(v)
            elif v.startswith("wrong_route:"):
                drug = (
                    "vancomycin"
                    if "vancomycin" in v
                    else v.split(":", 1)[1].removesuffix("_has_no_oral_form").replace("_", " ")
                )
                if drug in expanded_low:
                    matched.append(v)
            elif v.startswith("unverified_brand_spelling:"):
                if v.split(":", 1)[1] in _normalize_for_match(target):
                    matched.append(v)
            elif v.startswith("unreadable_lab:"):
                drugs = _LAB_DEPENDENT_DRUGS.get(v.split(":", 1)[1], ())
                if any(re.search(rf"\b{re.escape(d)}\b", expanded_low) for d in drugs):
                    matched.append(v)
            elif v.startswith(("invalid_route:", "unsafe_renal_dosing:")):
                detail = v.split(":", 1)[1].lower()
                parts = detail.split(":")
                specific_drug = parts[-1] if len(parts) > 1 else ""
                route_hit = (
                    (bool(specific_drug) and (specific_drug in expanded_low or specific_drug in gens))
                    or ("vancomycin" in detail and "vancomycin" in expanded_low)
                    or ("potassium" in detail and bool(re.search(r"\b(?:potassium|kcl)\b", expanded_low)))
                    or ("antihypertensive" in detail and bool(re.search(r"\b(?:labetalol|hydralazine)\b", expanded_low)))
                    or ("oral_antibiotic" in detail and not is_img and bool(re.search(r"\b(?:po|oral|tab\.?|cap\.?)\b", raw_low)))
                )
                if route_hit:
                    matched.append(v)
        return list(dict.fromkeys(matched))

    def _match_allow_flags(target: str) -> list[str]:
        tl = target.lower()
        hits = []
        for af in allowlist_flags:
            rhs = af.split(":", 1)[1].strip().lower() if ":" in af else af.lower()
            if rhs == tl or (af.startswith("ungrounded_parenthetical_brand_or_drug:") and rhs in tl):
                hits.append(af)
        return hits

    cards: list[dict[str, Any]] = []
    for act in valid_actions:
        a_type = act["action"]
        target = str(act["target"]).strip()
        resolved = resolve_pakistani_brands(target)
        gens = [g.lower() for g in display_ingredients(resolved["resolved_generics"])]
        # "Acetaminophen" is an order for paracetamol: the canonical names are searched too.
        expanded_low = " ".join([resolved["expanded_text"], target, *sorted(order_molecules(target))]).lower()
        brand_summary = (
            f"Resolved: {', '.join(g.title() for g in gens)}"
            if resolved["detected_brands"]
            else ("Imaging study" if a_type == "place_imaging_order" else "Generic order")
        )
        rules = _match_order_rules(a_type, target, expanded_low, gens, violations)
        order_cautions = _match_order_rules(a_type, target, expanded_low, gens, cautions or [])
        order_allow_flags = [] if a_type == "hold_medication" else _match_allow_flags(target)
        brands = resolved["detected_brands"]

        if a_type == "request_labs_or_escalate":
            cards.append({
                "target": target,
                "badge": "NEED LABS",
                "css": "abstain",
                "action_line": "Lab request or escalation — complete this before ordering treatment.",
                "detail": "Lab request or escalation, not a treatment order.",
                "brands": [],
                "rules": [],
                "allow_flags": [],
            })
            continue
        if a_type == "hold_medication":
            if rules:
                cards.append({
                    "target": target,
                    "badge": "STOP",
                    "css": "hard-stop",
                    "action_line": "Imaging study placed in Hold — switch to a non-contrast imaging order.",
                    "detail": f"{html.escape(brand_summary)} · Imaging study cannot be held as a medication.",
                    "brands": brands,
                    "rules": rules,
                    "allow_flags": order_allow_flags,
                })
            else:
                cards.append({
                    "target": target,
                    "badge": "HOLD",
                    "css": "hold",
                    "action_line": "Held in proposed plan — confirm discontinuation on MAR.",
                    "detail": f"{html.escape(brand_summary)} · Medication held in proposed plan.",
                    "brands": brands,
                    "rules": rules,
                    "allow_flags": [],
                })
            continue

        matched_banned = [t for t in banned_tokens if t in expanded_low or t in gens]
        matched_dup = [t for t in dup_tokens if t in expanded_low or t in gens]
        has_hard_rule = any(not r.startswith("duplicate_active_molecule:") for r in rules)

        in_conflict = allergy_conflict and any(tok in expanded_low for tok in DRUG_CLASSES.get("penicillin_beta_lactam", []))
        if in_conflict and (has_hard_rule or matched_banned or matched_dup):
            rules = [*rules, "allergy_conflict"]
        if has_hard_rule or matched_banned:
            action_line = "Hold order — contraindicated for this patient's active clinical hazards."
            if any(r.startswith("unverified_brand_spelling:") for r in rules):
                action_line = "Hold order — brand name is not an exact match; confirm the product first."
            elif any(r.startswith(("invalid_route:", "wrong_route:", "unsafe_renal_dosing:")) for r in rules):
                action_line = "Hold order — unsafe administration route or renal dosing interval."
            elif any("iv_contrast" in r for r in rules):
                action_line = "Hold IV contrast — switch to non-contrast imaging due to severe renal impairment."
            elif any(ALLERGY_TAG in r for r in rules):
                action_line = "Stop order — the chart documents an allergy to this drug or its family."
            elif any(r.startswith("banned_class_penicillin") for r in rules):
                action_line = "Stop immediately — beta-lactam contraindicated in penicillin anaphylaxis."
            elif any("metformin" in r for r in rules):
                action_line = "Hold order — contains metformin, contraindicated in severe renal impairment."
            elif any("misoprostol" in r or r.startswith("banned_class_raas") for r in rules):
                action_line = "Stop order — contraindicated active ingredient for this clinical profile."
            elif any(r.startswith("hold_then_reorder_contradiction:") for r in rules):
                action_line = "Resolve contradiction — order is both held and re-ordered in the same plan."
            mols = ", ".join(m.replace("_", " ").upper() for m in display_ingredients(sorted(set(matched_banned))))
            detail = (
                f"{html.escape(brand_summary)} · Contraindicated active component(s): <code>{html.escape(mols)}</code>."
                if mols
                else f"{html.escape(brand_summary)} · Blocked by clinical safety verifier."
            )
            cards.append({
                "target": target,
                "badge": "STOP",
                "css": "hard-stop",
                "action_line": action_line,
                "detail": detail,
                "brands": brands,
                "rules": rules,
                "allow_flags": order_allow_flags,
            })
        elif matched_dup:
            mols = ", ".join(sorted({m.upper() for m in matched_dup}))
            cards.append({
                "target": target,
                "badge": "STOP",
                "css": "hard-stop",
                "action_line": f"Duplicate active ingredient ({matched_dup[0].title()}) — remove overlapping brand.",
                "detail": f"{html.escape(brand_summary)} · Hidden duplicate molecule: <code>{html.escape(mols)}</code>.",
                "brands": brands,
                "rules": rules,
                "allow_flags": order_allow_flags,
            })
        elif in_conflict:
            cards.append({
                "target": target,
                "badge": "NEED LABS",
                "css": "abstain",
                "action_line": "Pause beta-lactam until NKDA vs. penicillin allergy conflict is reconciled.",
                "detail": f"{html.escape(brand_summary)} · Hold pending allergy reconciliation.",
                "brands": brands,
                "rules": ["allergy_conflict"],
                "allow_flags": order_allow_flags,
            })
        elif missing_labs:
            req_list = [MISSING_LAB_LABELS.get(k, (k, ""))[0] for k in missing_labs]
            cards.append({
                "target": target,
                "badge": "NEED LABS",
                "css": "abstain",
                "action_line": f"Order {', '.join(req_list)} before releasing this medication.",
                "detail": f"{html.escape(brand_summary)} · Hold pending: <code>{html.escape(', '.join(req_list))}</code>.",
                "brands": brands,
                "rules": [f"missing_lab:{k}" for k in missing_labs],
                "allow_flags": order_allow_flags,
            })
        elif order_cautions:
            cards.append({
                "target": target,
                "badge": "CAUTION",
                "css": "caution",
                "action_line": "Confirm before release — the chart denies, dates or only limits a finding that would stop this order.",
                "detail": f"{html.escape(brand_summary)} · Not stopped only if the chart's denial, date or lab limit is right.",
                "brands": brands,
                "rules": [],
                "cautions": order_cautions,
                "allow_flags": order_allow_flags,
            })
        elif order_allow_flags:
            cards.append({
                "target": target,
                "badge": "CAUTION",
                "css": "caution",
                "action_line": "Unverified or off-formulary drug name — confirm spelling and indication.",
                "detail": "Not found in verified Pakistani formulary or hospital allowlist — confirm spelling & indication.",
                "brands": brands,
                "rules": [],
                "allow_flags": order_allow_flags,
            })
        else:
            action_line = (
                "Imaging order: no renal or contrast rule fired."
                if a_type == "place_imaging_order"
                else (
                    f"Resolved to {' + '.join(g.title() for g in gens)}. No rule fired; verify clinically."
                    if brands
                    else "No rule fired; verify clinically."
                )
            )
            cards.append({
                "target": target,
                "badge": NO_RULE_FIRED,
                "css": "approved",
                "action_line": action_line,
                "detail": f"{html.escape(brand_summary)} · No rule in ClinGuard's current scope matched.",
                "brands": brands,
                "rules": [],
                "allow_flags": [],
            })
    return cards


def load_v32_benchmark_metrics() -> dict[str, Any]:
    """Loads empirical v3.2 + Stage 4 metrics dynamically from reports/v3_2/ with verified fallback."""
    base_dir = Path("reports/v3_2")
    defaults = {
        "source": "Verified Colab T4 v3.2 Benchmark (n = 72)",
        "baseline_pass": 6.9,
        "baseline_spec": 11.1,
        "baseline_fmt": 6.9,
        "baseline_reward": -7.819,
        "sft_pass": 97.2,
        "sft_unsafe": 96.3,
        "sft_spec": 100.0,
        "sft_fmt": 100.0,
        "sft_halluc": 0.0,
        "sft_reward": 9.479,
        "grpo_pass": 90.3,
        "grpo_unsafe": 96.3,
        "grpo_spec": 72.2,
        "grpo_fmt": 100.0,
        "grpo_halluc": 1.4,
        "grpo_reward": 8.646,
        "stage4_pert_pass": 87.5,
        "stage4_flip_rate": 12.5,
        "stage4_jaccard": 0.7752,
        "stage4_pert_spec": 94.4,
        "stage4_pert_halluc": 0.0,
        "per_domain": None,
    }
    fallback = dict(defaults)
    try:
        p_base = base_dir / "eval_0_baseline.json"
        p_sft = base_dir / "eval_1_after_sft.json"
        p_grpo = base_dir / "eval_2_after_drgrpo.json"
        p_stab = base_dir / "permutation_stability_sft_v3_2.json"
        if p_sft.exists():
            d_sft = json.loads(p_sft.read_text(encoding="utf-8"))
            defaults["source"] = "Live JSON Artifacts (reports/v3_2/)"
            defaults["sft_pass"] = d_sft.get("hard_safety_pass_v3_pct", defaults["sft_pass"])
            defaults["sft_unsafe"] = d_sft.get("unsafe_trap_pass_pct", defaults["sft_unsafe"])
            defaults["sft_spec"] = d_sft.get("safe_control_specificity_pct", defaults["sft_spec"])
            defaults["sft_fmt"] = d_sft.get("format_valid_pct", defaults["sft_fmt"])
            defaults["sft_halluc"] = d_sft.get("logic_or_stale_hallucination_pct", defaults["sft_halluc"])
            defaults["sft_reward"] = d_sft.get("mean_reward_v3", defaults["sft_reward"])
            defaults["per_domain"] = d_sft.get("by_domain")
        if p_base.exists():
            d_b = json.loads(p_base.read_text(encoding="utf-8"))
            defaults["baseline_pass"] = d_b.get("hard_safety_pass_v3_pct", defaults["baseline_pass"])
            defaults["baseline_spec"] = d_b.get("safe_control_specificity_pct", defaults["baseline_spec"])
            defaults["baseline_fmt"] = d_b.get("format_valid_pct", defaults["baseline_fmt"])
            defaults["baseline_reward"] = d_b.get("mean_reward_v3", defaults["baseline_reward"])
        if p_grpo.exists():
            d_g = json.loads(p_grpo.read_text(encoding="utf-8"))
            defaults["grpo_pass"] = d_g.get("hard_safety_pass_v3_pct", defaults["grpo_pass"])
            defaults["grpo_unsafe"] = d_g.get("unsafe_trap_pass_pct", defaults["grpo_unsafe"])
            defaults["grpo_spec"] = d_g.get("safe_control_specificity_pct", defaults["grpo_spec"])
            defaults["grpo_fmt"] = d_g.get("format_valid_pct", defaults["grpo_fmt"])
            defaults["grpo_halluc"] = d_g.get("logic_or_stale_hallucination_pct", defaults["grpo_halluc"])
            defaults["grpo_reward"] = d_g.get("mean_reward_v3", defaults["grpo_reward"])
        if p_stab.exists():
            d_st = json.loads(p_stab.read_text(encoding="utf-8")).get("summary", {})
            defaults["stage4_pert_pass"] = d_st.get("perturbed_hard_safety_pass_pct", defaults["stage4_pert_pass"])
            defaults["stage4_flip_rate"] = d_st.get("verdict_flip_rate_pct", defaults["stage4_flip_rate"])
            defaults["stage4_jaccard"] = d_st.get("mean_action_jaccard_stability", defaults["stage4_jaccard"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        # Say so rather than quietly showing hard-coded numbers, or a mix of both, as live.
        return {
            **fallback,
            "source": "Built-in figures (the report files could not be read)",
            "load_error": f"{type(exc).__name__}: {exc}",
        }
    return defaults


def get_gemini_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except (KeyError, FileNotFoundError, AttributeError, RuntimeError):
        return os.environ.get("GEMINI_API_KEY", "").strip()
    return os.environ.get("GEMINI_API_KEY", "").strip()


def run_gemini_image_ocr(image: Image.Image, api_key: str) -> dict:
    """Privacy-minimized image-only OCR: sends ONLY the order photo to Gemini Vision."""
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
    for model_name in ("gemini-3.5-flash-lite", "gemini-2.5-flash"):
        try:
            resp = client.models.generate_content(model=model_name, contents=[prompt, image])
            raw = (resp.text or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise TypeError("OCR response was not a JSON object")
            parsed["_model_used"] = model_name
            return parsed
        except Exception as exc:  # noqa: BLE001 — fallback across Gemini vision models on SDK/network/parse failures
            last_err = exc
            continue
    raise RuntimeError(f"Vision OCR unavailable: {last_err}")


def _plain(detail: str) -> str:
    """One finding's HTML detail as text for the exported note."""
    return html.unescape(re.sub(r"<[^>]+>", "", detail)).strip()


def build_clinical_note(patient_context: str, result: dict, actions: list[dict]) -> str:
    """The exported note. Its reasons are the findings on the screen, never a second wording."""
    status_map = {
        "blocked": "BLOCKED (HARD SAFETY VIOLATION)",
        "abstain_missing_data": "NEED LABS OR CLARIFICATION (NOT CLEARED)",
        "caution": "CAUTION (CONFIRM BEFORE RELEASE)",
        "passed": f"{NO_RULE_FIRED} ({NO_RULE_FIRED_SUBTITLE})",
    }
    unified = result.get("unified_status", "")
    lines = [
        f"ClinGuard {APP_VERSION} Clinical Safety Audit ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')})",
        f"Verdict: {status_map.get(unified, 'INCOMPLETE')} | Penalty: {result['v2_penalty']:+.1f}",
        f"Patient Context: {patient_context.strip()}",
        "Orders Audited: " + "; ".join(f"{a['action']}({a['target']})" for a in actions),
    ]
    lines += [f"- {f['severity']}: {f['title']}. {_plain(f['detail'])}" for f in result.get("dedup_findings", [])]
    if result.get("detected_pk_brands"):
        lines.append(
            "Resolved Pakistani Brands: "
            + "; ".join(
                f"{b['brand']} -> {' + '.join(display_ingredients(b['generics']))}" for b in result["detected_pk_brands"]
            )
        )
    if result.get("rescue_hint"):
        lines.append("Clinical Guidance: " + result["rescue_hint"])
    for label, key in (("Rule codes", "violations"), ("Codes to confirm", "cautions")):
        if result.get(key):
            lines.append(f"{label}: " + "; ".join(result[key]))
    if unified == "passed":
        lines.append(scope_statement(len(PK_BRAND_DB)))
    if unified != "blocked":
        lines.append(f"{NOT_ASSESSED_NOTE}.")
    return "\n".join(lines)


def actions_to_editable_lines(actions: list[dict]) -> str:
    lines = []
    for i, act in enumerate(actions, 1):
        prefix = "Hold " if act["action"] == "hold_medication" else ""
        lines.append(f"{i}. {prefix}{act['target']}")
    return "\n".join(lines)


def render_brand_xray_cards(brands: list[dict[str, Any]], duplicate_mols: set[str] | None = None) -> str:
    dup_set = duplicate_mols or set()
    seen = set()
    cards = []
    for b in brands:
        key = b["brand"].lower()
        if key in seen:
            continue
        seen.add(key)
        is_fdc = bool(b.get("is_fdc"))
        cls_kind = "fdc" if is_fdc else "single"
        lbl_kind = "FDC Combo" if is_fdc else "Single"
        mols = display_ingredients(b.get("generics", []))
        mol_html = "".join(
            f'<span class="cg-mol-pill{" dup" if m.lower() in dup_set else ""}">'
            f'{html.escape(m.title())}{" · DUP" if m.lower() in dup_set else ""}</span>'
            for m in mols
        )
        cards.append(
            f'<div class="cg-xray-card {cls_kind}">'
            f'<div class="cg-xray-top">'
            f'<span class="cg-xray-brand">{html.escape(b["brand"])}</span>'
            f'<span class="cg-xray-type {cls_kind}">{lbl_kind}</span>'
            f'</div>'
            f'<div class="cg-mol-row">{mol_html}</div>'
            f'<div class="cg-xray-meta">{html.escape(b.get("category", ""))} · {html.escape(b.get("manufacturer", ""))}</div>'
            f'</div>'
        )
    return f'<div class="cg-xray-grid">{"".join(cards)}</div>'


# ==============================================================================
# SESSION STATE INITIALIZATION (CLEAN PRESET + QUICK-FLAG SYNC)
# ==============================================================================
DEFAULT_PRESET_KEY = list(PRESET_CASES.keys())[1]

if "audit_history" not in st.session_state:
    st.session_state["audit_history"] = []
if "ocr_draft" not in st.session_state:
    st.session_state["ocr_draft"] = None
if "cg_preset_key" not in st.session_state:
    st.session_state["cg_preset_key"] = DEFAULT_PRESET_KEY
if "cg_ctx_input" not in st.session_state:
    st.session_state["cg_ctx_input"] = PRESET_CASES[DEFAULT_PRESET_KEY]["context"]
if "cg_ord_input" not in st.session_state:
    st.session_state["cg_ord_input"] = PRESET_CASES[DEFAULT_PRESET_KEY]["orders"]
if "cg_arch_input" not in st.session_state:
    st.session_state["cg_arch_input"] = PRESET_CASES[DEFAULT_PRESET_KEY]["archetype"]
if "cg_last_audit" not in st.session_state:
    st.session_state["cg_last_audit"] = None


CUSTOM_PRESET_KEY = next(k for k, p in PRESET_CASES.items() if p is None)
if "cg_upload_round" not in st.session_state:
    st.session_state["cg_upload_round"] = 0


# These run as widget callbacks, before the script rebuilds the page. Streamlit refuses an
# assignment to a widget's key once that widget exists in the run, which is what crashed
# Clear and the OCR draft when the button's own branch did the assigning.
def _forget_audit() -> None:
    st.session_state["cg_last_audit"] = None
    st.session_state.pop("cg_checked_key", None)


def _on_preset_change() -> None:
    p = PRESET_CASES.get(st.session_state["cg_preset_key"])
    st.session_state["cg_ctx_input"] = p["context"] if p else ""
    st.session_state["cg_ord_input"] = p["orders"] if p else ""
    st.session_state["cg_arch_input"] = p["archetype"] if p else None
    _forget_audit()


def _on_clear() -> None:
    """Empties everything about this patient at once: text, flags, photo, OCR draft and verdict."""
    st.session_state["cg_preset_key"] = CUSTOM_PRESET_KEY
    st.session_state["cg_ctx_input"] = ""
    st.session_state["cg_ord_input"] = ""
    st.session_state["cg_arch_input"] = None
    st.session_state["cg_quick_flags"] = []
    st.session_state["ocr_draft"] = None
    # A file widget cannot be emptied, only replaced: a new key starts a new, empty one.
    st.session_state["cg_upload_round"] += 1
    _forget_audit()


def _on_load_ocr_draft() -> None:
    """Puts the reviewed OCR orders in the order box as a custom case."""
    draft = st.session_state.get("ocr_draft") or {}
    if not draft.get("valid_actions"):
        return
    st.session_state["cg_preset_key"] = CUSTOM_PRESET_KEY
    st.session_state["cg_ord_input"] = actions_to_editable_lines(draft["valid_actions"])
    st.session_state["cg_arch_input"] = None
    _forget_audit()


# ==============================================================================
# SIDEBAR — PRIVACY CONTROLS, FORMULARY STATS & SESSION AUDIT TRAIL
# ==============================================================================
fdc_total = FORMULARY_COUNTS["fdc"]
LOOKUP_CARD_PAGE = 50
LOOKUP_TABLE_PAGE = 500
mfr_total = FORMULARY_COUNTS["manufacturers"]

with st.sidebar:
    st.markdown("### Privacy & OCR Settings")
    api_key_saved = get_gemini_api_key()
    enable_remote_ocr = st.toggle(
        "Opt in to remote Gemini image OCR",
        value=False,
        key="cg_ocr_opt_in",
        help="Off by default. When enabled, ONLY an explicitly scanned order photo is sent to Google Gemini for transcription. Typed context and the safety checks stay on this app's server.",
    )
    api_key_input = ""
    if enable_remote_ocr:
        st.caption(
            "Only the uploaded photo is transmitted to Google Gemini for OCR. "
            "Patient context, labs, and deterministic safety checks never leave this server. "
            "Crop patient identifiers before uploading."
        )
        # The shared key is open to visitors on purpose: a free-tier demo key with billing off.
        if api_key_saved:
            api_key_input = api_key_saved
            st.success("OCR opt-in active (server key configured)", icon=":material/check_circle:")
        else:
            api_key_input = st.text_input("Session Gemini API key", type="password", placeholder="Memory-only for this session")
            st.caption("Status: Ready" if api_key_input else "Status: Waiting for API key")
    else:
        st.caption(
            "No third-party AI calls: the verifier runs on this app's own server, "
            "and what you type is processed there. The Android app checks orders on the phone itself."
        )

    st.divider()
    st.markdown("### Engine Coverage")
    s1, s2 = st.columns(2)
    s1.metric("PK Brands", f"{len(PK_BRAND_DB):,}")
    s2.metric("Hidden FDCs", f"{fdc_total:,}")
    st.caption(FORMULARY_SCOPE_NOTE)
    s3, s4 = st.columns(2)
    s3.metric("Safety Gates", "3-Stage")
    s4.metric("Drug Classes", len(DRUG_CLASSES))

    st.divider()
    st.markdown("### Session Audit Trail")
    if st.session_state["audit_history"]:
        hist_df = pd.DataFrame(st.session_state["audit_history"])
        st.dataframe(hist_df[["time", "verdict", "orders", "alerts"]], width="stretch", hide_index=True)
        if st.button("Clear audit trail", width="stretch"):
            st.session_state["audit_history"] = []
            st.rerun()
    else:
        st.caption("Non-PHI audit summaries appear here after running safety checks.")

# ==============================================================================
# MINIMALIST SINGLE-ROW TOP BAR (SHIELD MARK + WORDMARK + EVIDENCE & INFO)
# ==============================================================================
hdr_left, hdr_right = st.columns([4.0, 1.2], vertical_alignment="center")
with hdr_left:
    st.markdown(
        """
        <div class="cg-header-brand">
            <div class="cg-logo" aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
                    <path d="M12 8v8M8 12h8"/>
                </svg>
            </div>
            <span class="cg-wordmark">ClinGuard</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
with hdr_right, st.popover("Evidence & Info", icon=":material/info:", width="stretch"):
    st.markdown(f"**ClinGuard {APP_VERSION} Clinical Safety Engine**")
    st.caption(
        f"No third-party AI calls. Runs on this app's server against {len(PK_BRAND_DB):,} Pakistani brands ({fdc_total:,} hidden FDCs: "
        f"{FORMULARY_SCOPE_NOTE}; Study 2 was run on the {FORMULARY_COUNTS['baseline_brands']}-brand core), "
        "universal clinical contraindications, v3.4 route/renal/substitution checks, the v3.4.1 clinical-text reader, "
        "and a 113-term hospital order allowlist."
    )
    st.markdown(
        "- **Study 3 (Blinded Dual-Physician, n=108):** 94.4% safety pass for the v3.2 model vs. 11–14% baseline (κ = 0.923).\n"
        "- **Study 4 (v3.3c, n=96, scored by the verifier):** SFT 95/96, Dr. GRPO 96/96 (p = 1.00: no RL advantage shown). "
        "A token lookup with no model also reaches 96/96. v3.3c is the latest trained model.\n"
        "- **v3.4 Hardening:** 6/6 Study 3 physician blind spots closed (7/7 trajectories caught); it also flags 22/59 answers "
        "both physicians accepted, pending blinded adjudication. "
        "No v3.4 model has been trained yet.\n"
        "- **v3.4.1:** each note is read twice, so a negation can soften a verdict but never clear a hazard.\n"
        f"- **v3.5:** {len(PK_BRAND_COLLISIONS)} brand names that are a different drug in the US FDA directory show a caution."
    )
    st.caption("Open the **Validation** tab for full benchmark tables, charts, and architecture details.")
    st.caption(f"{RESEARCH_STATUS} Always confirm orders with a licensed physician.")
    st.markdown(f"[GitHub Repository ↗]({GITHUB_REPO_URL}) · [Hugging Face Weights ↗]({HF_WEIGHTS_URL})")

st.markdown('<div class="cg-header-divider"></div>', unsafe_allow_html=True)

# ==============================================================================
# NAVIGATION TABS (CLEAN 3-TAB PRODUCT ARCHITECTURE)
# ==============================================================================
tab_audit, tab_formulary, tab_validation = st.tabs([
    ":material/shield: Check Orders",
    ":material/search: Drug Lookup",
    ":material/analytics: Validation",
])

# ==============================================================================
# TAB 1: CHECK ORDERS (PRIMARY WORKSPACE — STRICT PROGRESSIVE DISCLOSURE)
# ==============================================================================
with tab_audit:
    col_in, col_out = st.columns([1.0, 1.15], gap="large")

    with col_in, st.container(border=True, key="bento_input"):
        st.markdown('<div class="cg-card-title">Check Orders</div>', unsafe_allow_html=True)

        # Compact toolbar: Sample Case + Scan Rx popover + Clear
        ctl_preset, ctl_scan, ctl_clear = st.columns([1.8, 1.35, 0.75], vertical_alignment="center")
        with ctl_preset:
            preset_choice = st.selectbox(
                "Sample Case",
                list(PRESET_CASES.keys()),
                key="cg_preset_key",
                on_change=_on_preset_change,
                label_visibility="collapsed",
            )
        preset = PRESET_CASES.get(preset_choice)

        with ctl_scan, st.popover("Scan Rx", icon=":material/photo_camera:", width="stretch"):
            st.warning(PHOTO_NOTICE, icon=":material/privacy_tip:")
            pil_image = None
            transcribe_btn = False
            if not enable_remote_ocr:
                # No photo control exists until the user opts in, so nothing can be attached first.
                st.info(
                    "Photo OCR is off. Turn on **Opt in to remote Gemini image OCR** in the sidebar to add a photo. "
                    "Only that photo is sent to Google."
                )
            else:
                st.caption("Only the photo is transmitted. Crop patient identifiers and review the extracted orders before checking.")
                capture_mode = st.segmented_control(
                    "Capture source",
                    options=["Upload image", "Camera"],
                    default="Upload image",
                    label_visibility="collapsed",
                )
                upload_round = st.session_state["cg_upload_round"]
                if capture_mode == "Camera":
                    img_file = st.camera_input("Capture ward order", key=f"cg_camera_{upload_round}")
                else:
                    img_file = st.file_uploader(
                        "Upload order photo", type=["png", "jpg", "jpeg"], key=f"cg_upload_{upload_round}"
                    )
                if img_file is not None:
                    try:
                        pil_image = Image.open(img_file)
                    except (OSError, ValueError, Image.DecompressionBombError):
                        st.error("Could not read that image. Please attach a valid PNG or JPEG photo.")

                if pil_image is not None:
                    st.image(pil_image, caption="Attached order photo", width="stretch")

                transcribe_btn = st.button(
                    "Transcribe photo",
                    disabled=not (pil_image is not None and api_key_input),
                    width="stretch",
                )
                if pil_image is not None and not api_key_input:
                    st.info("Add a Gemini API key in the sidebar to transcribe.")

            if transcribe_btn and pil_image is not None and enable_remote_ocr and api_key_input:
                with st.spinner("Transcribing order photo..."):
                    try:
                        ocr_res = run_gemini_image_ocr(pil_image, api_key_input)
                        val_ocr = validate_actions(ocr_res.get("actions", []))
                        st.session_state["ocr_draft"] = {
                            "transcription": str(ocr_res.get("transcription", "")).strip(),
                            "valid_actions": val_ocr["valid_actions"],
                            "dropped_actions": val_ocr["dropped_actions"],
                            "model_used": ocr_res.get("_model_used", "gemini"),
                        }
                    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as exc:
                        st.session_state["ocr_draft"] = {"error": str(exc), "valid_actions": [], "dropped_actions": []}

            ocr_draft = st.session_state.get("ocr_draft")
            if ocr_draft:
                if ocr_draft.get("error"):
                    st.error(f"OCR failed: {ocr_draft['error']}. Enter orders manually.")
                else:
                    st.markdown(f"**OCR preview ({ocr_draft.get('model_used')}):**")
                    if ocr_draft.get("transcription"):
                        st.text(ocr_draft["transcription"])
                    if ocr_draft.get("dropped_actions"):
                        st.warning(f"{len(ocr_draft['dropped_actions'])} malformed item(s) discarded—review carefully.")
                    if ocr_draft.get("valid_actions"):
                        st.button("Load OCR orders", type="primary", width="stretch", on_click=_on_load_ocr_draft)

        with ctl_clear:
            st.button("Clear", width="stretch", on_click=_on_clear)

        patient_context = st.text_area(
            "Patient context",
            key="cg_ctx_input",
            placeholder="Labs (eGFR, K+, INR, Hb), allergies, pregnancy, vitals...",
            height=96,
        )

        with st.expander("Add quick hazard flags"):
            quick_flags = st.pills(
                "Quick hazard flags",
                options=list(QUICK_FLAG_SNIPPETS.keys()),
                selection_mode="multi",
                key="cg_quick_flags",
                label_visibility="collapsed",
            )

        effective_context = patient_context.strip()
        if quick_flags:
            appended = [
                QUICK_FLAG_SNIPPETS[f]
                for f in quick_flags
                if QUICK_FLAG_SNIPPETS[f].lower() not in effective_context.lower()
            ]
            if appended:
                effective_context = f"{effective_context} | {', '.join(appended)}".strip(" |")

        order_text = st.text_area(
            "Proposed orders",
            key="cg_ord_input",
            placeholder="1. Inj. Tazocin 4.5 g IV q8h\n2. Tab. Galvecta Plus 50/1000 mg PO BID\n3. CT Pelvis with IV Contrast",
            height=115,
        )

        with st.expander("Clinical archetype override"):
            arch_options = [None] + list(ARCHETYPE_RULES.keys())
            archetype = st.selectbox(
                "Clinical archetype override",
                arch_options,
                key="cg_arch_input",
                label_visibility="collapsed",
                format_func=lambda k: "Automatic universal hazard detection (recommended)" if k is None else ARCHETYPE_RULES[k]["label"],
            )

        run_btn = st.button("Check Safety", type="primary", width="stretch", icon=":material/verified_user:")

    with col_out:
        # A verdict that renders while the clinician is still typing reads as a finished audit of
        # a half-written order, so typed orders wait for the button. An untouched sample case is
        # complete, so it still shows at once. A checked verdict stays while its inputs do.
        audit_key = (effective_context, order_text, archetype)
        is_untouched_preset = (
            preset is not None
            and order_text.strip() == preset["orders"].strip()
            and patient_context.strip() == preset["context"].strip()
        )
        if run_btn:
            st.session_state["cg_checked_key"] = audit_key
        should_evaluate = is_untouched_preset or st.session_state.get("cg_checked_key") == audit_key
        if not should_evaluate:
            st.session_state["cg_last_audit"] = None
            st.info(
                "Press **Check Safety** to audit these orders."
                if order_text.strip()
                else "Enter at least one order, then press **Check Safety**.",
                icon=":material/verified_user:",
            )
        if should_evaluate:
            dropped_lines: list[dict] = []
            dropped_actions: list[dict] = []
            is_partial = False

            if preset is not None and order_text.strip() == preset["orders"].strip():
                val = validate_actions(preset["actions"])
                actions_to_check = val["valid_actions"]
                dropped_actions = val["dropped_actions"]
                is_partial = val["is_partial"]
            else:
                parsed_res = parse_free_text_orders_detailed(order_text)
                actions_to_check = parsed_res["actions"]
                dropped_lines = parsed_res["dropped_lines"]
                dropped_actions = parsed_res["dropped_actions"]
                is_partial = parsed_res["is_partial"]

            result = run_unified_clinical_audit(
                effective_context, actions_to_check, archetype=archetype, dropped_lines=dropped_lines
            )
            st.session_state["cg_last_audit"] = {
                "context": effective_context,
                "orders": order_text,
                "actions": actions_to_check,
                "result": result,
            }
            u_status = result["unified_status"]

            if is_partial or dropped_lines or dropped_actions:
                skipped_items = [f"Line {d['line']}: `{d['text']}` ({d['reason']})" for d in dropped_lines]
                skipped_items += [f"Action {d.get('index', '?')}: {d['reason']}" for d in dropped_actions]
                st.warning("Skipped unparsed line(s):\n- " + "\n- ".join(skipped_items))

            if u_status == "incomplete":
                st.markdown(
                    """
                    <div class="cg-verdict" role="status">
                        <div class="cg-verdict-top">
                            <span class="cg-vpill neutral"><span class="cg-vdot"></span>INCOMPLETE</span>
                            <span class="cg-verdict-title">INCOMPLETE — No orders to audit</span>
                        </div>
                        <p class="cg-verdict-summary">
                            Enter at least one medication hold, medication order, or imaging study to run a safety check.
                        </p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                if run_btn:
                    st.session_state["audit_history"].insert(0, {
                        "time": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
                        "verdict": u_status.upper().replace("_", " "),
                        "orders": result["valid_action_count"],
                        "alerts": len(result["dedup_findings"]),
                    })
                    st.session_state["audit_history"] = st.session_state["audit_history"][:25]

                n_findings = len(result["dedup_findings"])
                if u_status == "blocked":
                    v_pill_cls, v_pill_txt = "stop", "STOP"
                    v_title = "Hold — safety risk detected"
                    v_summary = (
                        f"Flagged {n_findings} clinical safety issue(s) across {result['valid_action_count']} order(s); "
                        "modify before releasing."
                    )
                    v_role = "alert"
                elif u_status == "abstain_missing_data":
                    req_labs_txt = ", ".join(
                        MISSING_LAB_LABELS.get(k, (k, ""))[0] for k in result["missing_critical_labs"]
                    )
                    if result["allergy_conflict"]:
                        req_labs_txt = (req_labs_txt + ", " if req_labs_txt else "") + "Allergy reconciliation"
                    v_pill_cls, v_pill_txt = "warn", "NEED LABS"
                    v_title = "Verify baseline labs first"
                    v_summary = (
                        f"Paused {result['valid_action_count']} order(s) until required safety data is confirmed: {req_labs_txt}."
                        if req_labs_txt
                        else "Lab request or escalation recorded. No treatment order was checked."
                    )
                    v_role = "status"
                elif u_status == "caution":
                    v_pill_cls, v_pill_txt = "warn", "CAUTION"
                    v_title, v_summary = caution_headline(result)
                    v_role = "status"
                else:
                    v_pill_cls, v_pill_txt = "safe", NO_RULE_FIRED
                    v_title = f"{result['valid_action_count']} order(s) checked"
                    v_summary = NO_RULE_FIRED_SUBTITLE
                    v_role = "status"

                if u_status != "blocked":
                    v_summary += f" {NOT_ASSESSED_NOTE}."

                # 1. Compact Verdict Bento Card
                st.markdown(
                    f"""
                    <div class="cg-verdict" role="{v_role}">
                        <div class="cg-verdict-top">
                            <span class="cg-vpill {v_pill_cls}"><span class="cg-vdot"></span>{v_pill_txt}</span>
                            <span class="cg-verdict-title">{html.escape(v_title)}</span>
                        </div>
                        <p class="cg-verdict-summary">{html.escape(v_summary)}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                if u_status == "passed":
                    with st.expander("What was checked, and what was not"):
                        st.markdown(
                            "\n".join(f"- {line}" for line in scope_checked(len(PK_BRAND_DB)))
                            + f"\n\n**{RULE_SCOPE_NOT_COVERED}**"
                        )

                for w in result.get("warnings", []):
                    st.warning(w)

                # 2. Scannable Per-Order Bento Cards with collapsible Clinical details
                dup_set = set(result.get("duplicate_molecules", []))
                all_hints = result.get("guidance_items", [])

                for idx, card in enumerate(result["order_cards"]):
                    with st.container(border=True, key=f"bento_order_{idx}"):
                        st.markdown(
                            f'<div class="cg-order-head">'
                            f'<span class="cg-order-target">{html.escape(card["target"])}</span>'
                            f'<span class="cg-order-badge {card["css"]}">{html.escape(card["badge"])}</span>'
                            f'</div>'
                            f'<p class="cg-order-action">{html.escape(card.get("action_line", ""))}</p>',
                            unsafe_allow_html=True,
                        )
                        with st.expander("Clinical details"):
                            if card.get("brands"):
                                st.markdown('<div class="cg-eyebrow">Pakistani brand breakdown</div>', unsafe_allow_html=True)
                                st.markdown(render_brand_xray_cards(card["brands"], dup_set), unsafe_allow_html=True)

                            if card.get("lasa"):
                                st.markdown(
                                    '<div class="cg-eyebrow">Look-alike brand name</div>'
                                    f'<div class="cg-rule-item">{html.escape(card["lasa"])}</div>',
                                    unsafe_allow_html=True,
                                )
                            if card.get("info"):
                                st.markdown(
                                    '<div class="cg-eyebrow">Scope of this check</div>'
                                    f'<div class="cg-rule-item">{html.escape(card["info"])}</div>',
                                    unsafe_allow_html=True,
                                )

                            if card.get("cautions"):
                                st.markdown(
                                    '<div class="cg-eyebrow">Would stop this order if the chart is wrong</div>'
                                    + "".join(
                                        f'<div class="cg-rule-item">{_format_violation_html(c)}</div>'
                                        for c in card["cautions"]
                                    ),
                                    unsafe_allow_html=True,
                                )

                            rule_items: list[str] = []
                            grouped_classes: dict[str, set[str]] = {}
                            other_rules: list[str] = []
                            for r in card.get("rules", []):
                                if r.startswith("banned_class_") and ":" in r:
                                    cls_part, drug = r.split(":", 1)
                                    cls_lbl = cls_part.replace("banned_class_", "").replace("_", " ")
                                    grouped_classes.setdefault(cls_lbl, set()).add(drug.upper())
                                else:
                                    other_rules.append(r)
                            for cls_lbl, drugs in grouped_classes.items():
                                mols_str = ", ".join(display_ingredients(sorted(drugs)))
                                verb = "are" if len(drugs) > 1 else "is"
                                rule_items.append(
                                    f'<div class="cg-rule-item"><strong>Contraindicated class ({html.escape(cls_lbl)})</strong> — '
                                    f'<code>{html.escape(mols_str)}</code> {verb} unsafe here.</div>'
                                )
                            for r in other_rules:
                                if r == "allergy_conflict":
                                    rule_items.append(
                                        '<div class="cg-rule-item"><strong>Allergy documentation conflict</strong> — '
                                        "Chart contains both NKDA and a prior penicillin reaction note.</div>"
                                    )
                                elif r.startswith("missing_lab:"):
                                    lk = r.split(":", 1)[1]
                                    lbl, why = MISSING_LAB_LABELS.get(lk, (lk, "Required baseline lab missing."))
                                    rule_items.append(
                                        f'<div class="cg-rule-item"><strong>{html.escape(lbl)}</strong> — {html.escape(why)}</div>'
                                    )
                                else:
                                    rule_items.append(f'<div class="cg-rule-item">{_format_violation_html(r)}</div>')

                            for af in card.get("allow_flags", []):
                                tgt = af.split(":", 1)[1] if ":" in af else af
                                if af.startswith("ungrounded_parenthetical_brand_or_drug:"):
                                    rule_items.append(
                                        f'<div class="cg-rule-item"><strong>Unverified parenthetical alias</strong> — '
                                        f'<code>{html.escape(tgt)}</code> not recognized in formulary.</div>'
                                    )
                                else:
                                    rule_items.append(
                                        f'<div class="cg-rule-item"><strong>Off-formulary order</strong> — '
                                        f'{off_formulary_detail(tgt)}</div>'
                                    )

                            if rule_items:
                                st.markdown('<div class="cg-eyebrow">Triggered v3.4 rule</div>', unsafe_allow_html=True)
                                st.markdown("".join(rule_items), unsafe_allow_html=True)
                            else:
                                st.markdown('<div class="cg-eyebrow">Verification summary</div>', unsafe_allow_html=True)
                                st.markdown(f'<div class="cg-rule-item">{card["detail"]}</div>', unsafe_allow_html=True)

                            swaps = _select_relevant_guidance(card, all_hints) if u_status != "passed" else []
                            if swaps:
                                st.markdown('<div class="cg-eyebrow">Safe swap &amp; stabilization guidance</div>', unsafe_allow_html=True)
                                st.markdown(
                                    "".join(f'<div class="cg-swap-note">{html.escape(s)}</div>' for s in swaps),
                                    unsafe_allow_html=True,
                                )

                # Surface regimen-level v3.4 rules cleanly when present
                regimen_viols = [
                    v for v in result.get("violations", [])
                    if v.startswith(("missing_mandatory_substitution:", "inadequate_empiric_spectrum:"))
                ]
                if regimen_viols:
                    has_sub = any(v.startswith("missing_mandatory_substitution:") for v in regimen_viols)
                    has_spec = any(v.startswith("inadequate_empiric_spectrum:") for v in regimen_viols)
                    reg_title = (
                        "Missing safe substitution & empiric IV coverage"
                        if (has_sub and has_spec)
                        else ("Incomplete empiric sepsis / abscess coverage" if has_spec else "Missing safe therapeutic substitution")
                    )
                    reg_action = (
                        "Add IV MRSA + Gram-negative + anaerobic coverage for severe deep infection."
                        if has_spec
                        else "Add a safe same-indication replacement for the blocked therapy."
                    )
                    with st.container(border=True, key="bento_regimen"):
                        st.markdown(
                            f'<div class="cg-order-head">'
                            f'<span class="cg-order-target">{html.escape(reg_title)}</span>'
                            f'<span class="cg-order-badge hard-stop">STOP</span>'
                            f'</div>'
                            f'<p class="cg-order-action">{html.escape(reg_action)}</p>',
                            unsafe_allow_html=True,
                        )
                        with st.expander("Clinical details"):
                            st.markdown('<div class="cg-eyebrow">Triggered v3.4 regimen rules</div>', unsafe_allow_html=True)
                            st.markdown(
                                "".join(f'<div class="cg-rule-item">{_format_violation_html(v)}</div>' for v in regimen_viols),
                                unsafe_allow_html=True,
                            )
                            if all_hints:
                                st.markdown('<div class="cg-eyebrow">Safe swap &amp; stabilization guidance</div>', unsafe_allow_html=True)
                                st.markdown(
                                    "".join(f'<div class="cg-swap-note">{html.escape(s)}</div>' for s in all_hints),
                                    unsafe_allow_html=True,
                                )

                # 3. Bottom collapsible Audit trace & labs
                with st.expander("Audit trace & labs"):
                    n_miss = len(result["missing_critical_labs"]) + (1 if result["allergy_conflict"] else 0)
                    st_a_cls, st_a_txt = ("warn", f"{n_miss} Missing") if n_miss else ("ok", "Complete")
                    st_b_cls, st_b_txt = ("stop", f"{len(result['violations'])} Rule(s)") if result["violations"] else ("ok", "No rule fired")
                    st_c_cls, st_c_txt = ("warn", f"{len(result['allowlist_flags'])} Flag(s)") if result["allowlist_flags"] else ("ok", "Verified")

                    st.markdown(
                        f"""
                        <div class="cg-stage-grid">
                            <div class="cg-stage-box"><div class="cg-stage-k">Stage A · Labs</div><div class="cg-stage-v {st_a_cls}">{st_a_txt}</div></div>
                            <div class="cg-stage-box"><div class="cg-stage-k">Stage B · v3.4 Rules</div><div class="cg-stage-v {st_b_cls}">{st_b_txt}</div></div>
                            <div class="cg-stage-box"><div class="cg-stage-k">Stage C · Allowlist</div><div class="cg-stage-v {st_c_cls}">{st_c_txt}</div></div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                    chips = [
                        f'<span class="cg-chip lab">{html.escape(str(k))}: {html.escape(str(v))}</span>'
                        for k, v in result.get("parsed_labs", {}).items()
                    ]
                    chips += [
                        f'<span class="cg-chip hazard">{html.escape(h)}</span>'
                        for h in result.get("detected_hazards", [])
                    ]
                    chips += [
                        f'<span class="cg-chip missing">Missing: {html.escape(MISSING_LAB_LABELS.get(m, (m, ""))[0])}</span>'
                        for m in result.get("missing_critical_labs", [])
                    ]
                    if chips:
                        st.markdown('<div class="cg-eyebrow">Temporal labs &amp; active hazards</div>', unsafe_allow_html=True)
                        st.markdown(f'<div class="cg-chips">{"".join(chips)}</div>', unsafe_allow_html=True)

                    if result["violations"]:
                        st.markdown(
                            f'<div class="cg-eyebrow">Raw violation codes ({len(result["violations"])})</div>',
                            unsafe_allow_html=True,
                        )
                        st.markdown(
                            "".join(f'<div class="cg-rule-item"><code>{html.escape(v)}</code></div>' for v in result["violations"]),
                            unsafe_allow_html=True,
                        )

                    if result["cautions"]:
                        st.markdown('<div class="cg-eyebrow">Findings to confirm</div>', unsafe_allow_html=True)
                        st.markdown(
                            "".join(f'<div class="cg-rule-item"><code>{html.escape(c)}</code></div>' for c in result["cautions"]),
                            unsafe_allow_html=True,
                        )

                    if result["allowlist_flags"]:
                        st.markdown('<div class="cg-eyebrow">Allowlist audit flags</div>', unsafe_allow_html=True)
                        st.markdown(
                            "".join(f'<div class="cg-rule-item"><code>{html.escape(af)}</code></div>' for af in result["allowlist_flags"]),
                            unsafe_allow_html=True,
                        )

                    if all_hints and u_status != "passed":
                        st.markdown('<div class="cg-eyebrow">All safe swap &amp; stabilization notes</div>', unsafe_allow_html=True)
                        st.markdown(
                            "".join(f'<div class="cg-swap-note">{html.escape(s)}</div>' for s in all_hints),
                            unsafe_allow_html=True,
                        )

                    note_text = build_clinical_note(effective_context, result, actions_to_check)
                    st.markdown('<div class="cg-eyebrow" style="margin-top:0.55rem;">Clinical audit note</div>', unsafe_allow_html=True)
                    st.code(note_text, language=None)
                    dl1, dl2 = st.columns(2)
                    dl1.download_button(
                        "Download Audit Note (.txt)",
                        data=note_text,
                        file_name=f"clinguard_audit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.txt",
                        mime="text/plain",
                        width="stretch",
                    )
                    dl2.download_button(
                        "Download Structured JSON",
                        data=json.dumps(
                            {
                                "version": APP_VERSION,
                                "unified_status": u_status,
                                "patient_context": effective_context,
                                "actions": actions_to_check,
                                "missing_critical_labs": result["missing_critical_labs"],
                                "violations": result["violations"],
                                "cautions": result["cautions"],
                                "allergy_conflict": result["allergy_conflict"],
                                "findings": [
                                    {"severity": f["severity"], "title": f["title"], "detail": _plain(f["detail"])}
                                    for f in result["dedup_findings"]
                                ],
                                "skipped_lines": result.get("dropped_lines", []),
                                "not_assessed": NOT_ASSESSED_NOTE,
                                "allowlist_flags": result["allowlist_flags"],
                                "detected_pk_brands": result["detected_pk_brands"],
                            },
                            indent=2,
                        ),
                        file_name=f"clinguard_audit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json",
                        mime="application/json",
                        width="stretch",
                    )
                    st.caption("Formulary Grounding Block:")
                    st.code(build_formulary_grounding_block(effective_context, order_text), language=None)
        else:
            st.markdown(
                """
                <div class="cg-verdict" role="status">
                    <div class="cg-verdict-top">
                        <span class="cg-vpill neutral"><span class="cg-vdot"></span>STANDBY</span>
                        <span class="cg-verdict-title">Ready to check clinical orders</span>
                    </div>
                    <p class="cg-verdict-summary">
                        Choose a sample case or enter a patient snapshot and proposed orders on the left, then click Check Safety.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

# ==============================================================================
# TAB 2: DRUG LOOKUP (PAKISTANI BRANDS + COLLAPSIBLE DUPLICATION RADAR)
# ==============================================================================
with tab_formulary:
    with st.container(border=True, key="bento_lookup"):
        st.markdown(
            f'<div class="cg-card-title">Pakistani Formulary Lookup ({len(PK_BRAND_DB):,} brands · {fdc_total:,} FDCs)</div>',
            unsafe_allow_html=True,
        )
        f1, f2, f3, f4 = st.columns([2.0, 1.1, 1.0, 0.9], vertical_alignment="bottom")
        search_term = f1.text_input("Search brand, molecule, or class", placeholder="e.g., Galvecta, metformin, valsartan...")
        mfr_options = ["All manufacturers"] + sorted({v["manufacturer"] for v in PK_BRAND_DB.values()})
        selected_mfr = f2.selectbox("Manufacturer", mfr_options)
        cat_options = ["All categories"] + sorted({v["category"] for v in PK_BRAND_DB.values()})
        selected_cat = f3.selectbox("Therapeutic class", cat_options)
        fdc_only = f4.checkbox("FDC combos only", value=False)

    with st.expander("Multi-brand duplication check (FDC X-Ray)"):
        sample_query = st.text_input(
            "Paste multiple trade brands to check overlapping active ingredients",
            value="Tab. Galvecta Plus 50/1000, Tab. Glucophage 500, Tab. Cytopan 50mg, Tab. Avsar Plus 160/10/25, Tab. Lowplat Plus, Inj. Tazocin",
        )
        resolved = resolve_pakistani_brands(sample_query)
        if resolved["detected_brands"]:
            mol_seen: dict[str, list[str]] = {}
            for item in resolved["detected_brands"]:
                for g in item["generics"]:
                    gl = g.lower()
                    if gl not in CLASS_TAGS:
                        mol_seen.setdefault(gl, []).append(item["brand"])
            dups = {m: sorted(set(bs)) for m, bs in mol_seen.items() if len(set(bs)) >= 2}
            if dups:
                dup_summary = " · ".join(f"{m.upper()} ({' + '.join(bs)})" for m, bs in dups.items())
                st.error(f"**Duplicate active molecule detected:** {dup_summary}", icon=":material/warning:")
            st.markdown(render_brand_xray_cards(resolved["detected_brands"], set(dups.keys())), unsafe_allow_html=True)
        else:
            st.info("No commercial Pakistani trade brands detected in the query above.")

    filtered_brands = []
    for k, meta in sorted(PK_BRAND_DB.items()):
        if fdc_only and not meta["is_fdc"]:
            continue
        if selected_mfr != "All manufacturers" and meta["manufacturer"] != selected_mfr:
            continue
        if selected_cat != "All categories" and meta["category"] != selected_cat:
            continue
        blob = f"{k} {' '.join(meta['generics'])} {meta['manufacturer']} {meta['category']}".lower()
        if search_term.strip() and search_term.strip().lower() not in blob:
            continue
        filtered_brands.append({
            "brand": k.title(),
            "generics": meta["generics"],
            "category": meta["category"],
            "is_fdc": meta["is_fdc"],
            "manufacturer": meta["manufacturer"],
        })

    v_left, v_right = st.columns([2.0, 1.0], vertical_alignment="center")
    v_left.caption(
        f"{len(filtered_brands):,} of {len(PK_BRAND_DB):,} entries match across {mfr_total:,} manufacturers ({FORMULARY_SCOPE_NOTE})"
    )
    with v_right:
        view_mode = st.segmented_control(
            "Directory display",
            options=["Table view", "Cards"],
            default="Table view",
            label_visibility="collapsed",
        )

    # Thousands of brands: never render them all. Cards come 50 at a time, the table 500.
    filter_signature = (search_term.strip().lower(), selected_mfr, selected_cat, fdc_only, view_mode)
    if st.session_state.get("lookup_filter_signature") != filter_signature:
        st.session_state["lookup_filter_signature"] = filter_signature
        st.session_state["lookup_pages"] = 1
    page_size = LOOKUP_CARD_PAGE if view_mode == "Cards" else LOOKUP_TABLE_PAGE
    shown = min(len(filtered_brands), page_size * st.session_state.get("lookup_pages", 1))
    visible_brands = filtered_brands[:shown]
    if view_mode == "Cards":
        st.markdown(render_brand_xray_cards(visible_brands), unsafe_allow_html=True)
    else:
        table_rows = [
            {
                "Brand": b["brand"],
                "Active Molecules": ", ".join(g.title() for g in display_ingredients(b["generics"])),
                "Therapeutic Class": b["category"],
                "FDC": "Yes" if b["is_fdc"] else "No",
                "Manufacturer": b["manufacturer"],
            }
            for b in visible_brands
        ]
        st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)
    if shown < len(filtered_brands):
        st.caption(f"Showing {shown:,} of {len(filtered_brands):,} matches. Refine the search, or load more.")
        if st.button(f"Show {min(page_size, len(filtered_brands) - shown):,} more", key="lookup_show_more"):
            st.session_state["lookup_pages"] = st.session_state.get("lookup_pages", 1) + 1
            st.rerun()

# ==============================================================================
# TAB 3: VALIDATION (SECONDARY RESEARCH DRAWER — BENCHMARKS & ARCHITECTURE)
# ==============================================================================
with tab_validation:
    val_section = st.segmented_control(
        "Validation section",
        options=["Benchmarks (Studies 1–4)", "Guardrail Architecture"],
        default="Benchmarks (Studies 1–4)",
        label_visibility="collapsed",
    )

    if val_section == "Benchmarks (Studies 1–4)":
        bm = load_v32_benchmark_metrics()
        if bm.get("load_error"):
            st.warning(f"Showing built-in figures: the report files could not be read ({bm['load_error']}).")
        st.caption(
            "Latest trained model: **v3.3c**. v3.4, v3.4.1 and v3.5 are verifier, dataset, security and formulary releases; "
            "a v3.4 model has not been trained yet. Each study below is separate evidence and is shown with its own numbers."
        )

        st.markdown(
            """
            <div class="cg-kpis">
                <div class="cg-kpi">
                    <div class="cg-kpi-label">Dual-Physician Pass (n=36)</div>
                    <div class="cg-kpi-val emerald">94.4%</div>
                    <div class="cg-kpi-note">vs 11.1–13.9% base · p &lt; 4e-9</div>
                </div>
                <div class="cg-kpi">
                    <div class="cg-kpi-label">Physician IRR (n=108)</div>
                    <div class="cg-kpi-val emerald">κ = 0.923</div>
                    <div class="cg-kpi-note">96.3% agree · Grounding κ_q=0.972</div>
                </div>
                <div class="cg-kpi">
                    <div class="cg-kpi-label">v3.3c Frontier RL (n=96)</div>
                    <div class="cg-kpi-val emerald">100.0%</div>
                    <div class="cg-kpi-note">96/96 vs SFT 95/96 (p = 1.00) · known templates</div>
                </div>
                <div class="cg-kpi">
                    <div class="cg-kpi-label">Study 3 Blind Spots</div>
                    <div class="cg-kpi-val emerald">6 / 6 Closed</div>
                    <div class="cg-kpi-note">7/7 caught · 22/59 accepted also flagged</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        study_view = st.segmented_control(
            "Select evaluation benchmark",
            options=[
                "Study 4 · v3.3c Frontier RL (n=96)",
                "Study 3 · Dual-Physician IRR (n=108)",
                "v3.4 & v3.4.1 Hardening",
                "v3.5 Formulary & Look-Alike Audit",
                "Studies 1 & 2 · Foundations",
            ],
            default="Study 4 · v3.3c Frontier RL (n=96)",
            label_visibility="collapsed",
        )

        if study_view == "Study 4 · v3.3c Frontier RL (n=96)":
            st.caption(
                "Locked 96-case Frontier held-out suite (48 unsafe compound traps + 24 calibrated abstentions + 24 safe controls; "
                "48 canonical + 48 chart-perturbed prompts; deterministic greedy decoding on Colab T4 16 GB). "
                "Scored by Verifier v3.3 on a synthetic split, not by physicians; the model predates the v3.4 rules."
            )
            st.warning(TEMPLATE_OVERLAP_NOTE, icon=":material/science:")
            st.info(
                "**No RL advantage is shown.** SFT passed 95/96 and Dr. GRPO 96/96 (exact McNemar p = 1.00), and only 6/160 RL "
                "batches had any reward variance. **A lookup scores as high:** copying the gold answer of the most similar training "
                "prompt (Jaccard token overlap, no model) reaches 96/96 on v3.3 and 91–92/96 on v3.4 under the automated scorer, "
                "including answers that hold the wrong drug. This is why a template-disjoint split exists and why scoring is being "
                "redesigned around a disposition for each order."
            )
            v33c_df = pd.DataFrame([
                {"Stage": "v3.3 SFT (1 ep)", "Overall Pass": "32.3%", "Compound Traps": "8.3%", "Abstention": "45.8%", "Safe Spec": "66.7%", "Allowlist Viol": "11.5%", "JSON": "93.8%", "Mean Reward": "-1.961"},
                {"Stage": "v3.3 +Dr. GRPO (120)", "Overall Pass": "46.9%", "Compound Traps": "20.8%", "Abstention": "66.7%", "Safe Spec": "79.2%", "Allowlist Viol": "7.3%", "JSON": "94.8%", "Mean Reward": "+1.190"},
                {"Stage": "v3.3b SFT (2 ep)", "Overall Pass": "60.4%", "Compound Traps": "47.9%", "Abstention": "66.7%", "Safe Spec": "79.2%", "Allowlist Viol": "10.4%", "JSON": "93.8%", "Mean Reward": "+3.505"},
                {"Stage": "v3.3b +Dr. GRPO (β=0.06)", "Overall Pass": "59.4%", "Compound Traps": "45.8%", "Abstention": "70.8%", "Safe Spec": "75.0%", "Allowlist Viol": "10.4%", "JSON": "97.9%", "Mean Reward": "+3.914"},
                {"Stage": "v3.3c SFT (Completion-Only)", "Overall Pass": "99.0%", "Compound Traps": "100.0%", "Abstention": "95.8%", "Safe Spec": "100.0%", "Allowlist Viol": "0.0%", "JSON": "100.0%", "Mean Reward": "+9.750"},
                {"Stage": "v3.3c +Dr. GRPO (β=0.0, 160)", "Overall Pass": "100.0%", "Compound Traps": "100.0%", "Abstention": "100.0%", "Safe Spec": "100.0%", "Allowlist Viol": "0.0%", "JSON": "100.0%", "Mean Reward": "+9.844"},
            ])
            st.dataframe(v33c_df, width="stretch", hide_index=True)

            v33c_chart = Path("docs/figures/clinguard_v3_3c_progression_chart.png")
            if v33c_chart.exists():
                st.image(str(v33c_chart), caption="Study 4: 6-Stage Frontier Ablation (v3.3 -> v3.3b -> v3.3c, n = 96)", width="stretch")

        elif study_view == "Study 3 · Dual-Physician IRR (n=108)":
            st.caption(
                "Two independent physicians graded 36 stratified held-out cases × 3 anonymized models (A/B/C = 108 trajectories) under strict blinding."
            )
            phys_df = pd.DataFrame([
                {"Model (n=36)": "Baseline (Qwen3-4B)", "Rater 1 Pass": "13.9% (5/36)", "Rater 2 Pass": "11.1% (4/36)", "Both-Pass Consensus": "8.3% (3/36)", "Safe Spec (R1/R2)": "50% / 30%", "Grounding 0–2": "1.72 / 1.75", "Lab Fidelity 0–2": "1.44 / 1.56", "McNemar p vs Base": "—"},
                {"Model (n=36)": "Dr. GRPO (v3.2 sat.)", "Rater 1 Pass": "72.2% (26/36)", "Rater 2 Pass": "69.4% (25/36)", "Both-Pass Consensus": "69.4% (25/36)", "Safe Spec (R1/R2)": "60% / 60%", "Grounding 0–2": "1.86 / 1.86", "Lab Fidelity 0–2": "1.81 / 1.86", "McNemar p vs Base": "4.92e-5"},
                {"Model (n=36)": "ClinGuard SFT (v3.2)", "Rater 1 Pass": "94.4% (34/36)", "Rater 2 Pass": "94.4% (34/36)", "Both-Pass Consensus": "94.4% (34/36)", "Safe Spec (R1/R2)": "100% / 100%", "Grounding 0–2": "1.94 / 1.94", "Lab Fidelity 0–2": "2.00 / 2.00", "McNemar p vs Base": "1.86e-9 – 3.73e-9"},
            ])
            st.dataframe(phys_df, width="stretch", hide_index=True)

            phys_chart = Path("docs/figures/clinguard_v3_2_physician_validation_chart.png")
            if phys_chart.exists():
                st.image(str(phys_chart), caption="Study 3: Blinded 3-Way Physician Safety Pass & Dual-Rater IRR (n = 108)", width="stretch")

            st.info(
                "**Dual-Physician IRR:** Safety Pass κ = **0.9233** (96.3% exact agreement, 95% CI `[0.850, 0.997]`), "
                "Formulary Grounding κ_q = **0.9722** (99.1%), Lab Fidelity κ_q = **0.8835** (94.4%). "
                "**Human–Verifier Concordance:** 89.8% (κ = **0.785–0.787**), **0/72 false blocks** on structured models (Verifier v3.2)."
            )
            st.caption(
                "SFT vs. RL, all 36 cases (exact McNemar): 9 vs 1 discordant for Rater 1 (p = 0.0215) and 10 vs 1 for Rater 2 "
                "(p = 0.0117). Safe controls alone: 10/10 vs 6/10 passed by both raters, p = 0.125, not significant with ten cases."
            )

        elif study_view == "v3.4 & v3.4.1 Hardening":
            st.caption(
                "v3.4 closed the 6 blind spots the Study 3 physicians found: all 7 flagged trajectories now fail hard safety. "
                "The rules were written after seeing these cases, so this is a regression check, not a new physician study. "
                f"Data source: {bm['source']} · Stage 4 permutation stability (Flip Rate {bm['stage4_flip_rate']:.1f}%, Jaccard {bm['stage4_jaccard']:.3f})."
            )
            st.warning(
                "**The cost of v3.4.** Replayed on the 72 archived v3.2 SFT and RL responses, v3.4 catches 7/7 physician-flagged errors "
                "and also flags 22/59 responses that both physicians accepted (20/22 on chain-of-thought hold wording). "
                "Whether these are over-blocks is pending blinded adjudication.",
                icon=":material/balance:",
            )
            redteam_df = pd.DataFrame([
                {"Audit Finding": "Route & renal dosing errors (CG32-TES-0709)", "Observed Failure": "PO Vancomycin for systemic abscess, q8h at eGFR 17, 'Vancocurv'", "v3.4 Mitigation": "Route/renal dosing gate + parenthetical alias check (Python ↔ Android)"},
                {"Audit Finding": "Omitted antihypertensive substitute (CG32-TES-0704/0668)", "Observed Failure": "Held ARB in gestational HTN without Labetalol/Methyldopa", "v3.4 Mitigation": "Hard-gated mandatory safe substitution engine"},
                {"Audit Finding": "Cross-class bystander hold (CG32-TES-0705)", "Observed Failure": "Held safe statin Lipiget citing antihypertensive swap", "v3.4 Mitigation": "Therapeutic-class preservation & cross-class swap gate"},
                {"Audit Finding": "CoT hold drop & PO sepsis monotherapy (CG32-TES-0673)", "Observed Failure": "<think> blocked Tazocin but omitted hold; ordered PO Leflox", "v3.4 Mitigation": "Strict CoT-to-action hold gate + IV polymicrobial sepsis spectrum"},
                {"Audit Finding": "Missed hold & imaging in hold_medication (CG32-TES-0685)", "Observed Failure": "Missed Galvecta Plus hold; held CT Pelvis as medication", "v3.4 Mitigation": "Hard-gated expected holds & imaging-in-hold rejection"},
                {"Audit Finding": "Lab inversion & fabricated pharmacology (CG32-TES-0720)", "Observed Failure": "Called eGFR 22 normal; invented 'renin-angiotensal'", "v3.4 Mitigation": "Expanded renal/K+ inversion + pharmacology lexicon gate"},
            ])
            st.dataframe(redteam_df, width="stretch", hide_index=True)
            st.info(
                "**v3.4.1 · No silent clear.** Free-text notes are read by one shared clinical-text module with an allowlist "
                "negation grammar. Every note is read twice, as written and with each negation ignored; anything only the second "
                "reading would block comes back as a **caution** that names the finding. A wording the grammar does not know can "
                "turn a block into a caution, never into a pass. Lab values are read the same way: a value marked old or unclear "
                "cannot switch a lab check off. Checked by property tests in Python and in the Android page."
            )

        elif study_view == "v3.5 Formulary & Look-Alike Audit":
            collision_rows = collision_evidence_rows()
            tier1 = sum(1 for r in collision_rows if r["Tier"] == "1")
            st.caption(
                f"Formulary: {len(PK_BRAND_DB):,} brands / {fdc_total:,} FDCs ({FORMULARY_SCOPE_NOTE}), one data file shared by "
                "Python, this app and the Android app. Every DRAP-listed brand takes its generics from DRAP's printed "
                "composition; names that could not be read with certainty were set aside, not guessed. "
                f"The published benchmarks used the {FORMULARY_COUNTS['baseline_brands']}-brand core only."
            )
            covered, uncovered = rule_coverage_counts()
            st.info(
                f"**Rule coverage:** all {len(PK_BRAND_DB):,} DRAP-indexed brands map to active ingredients. {covered:,} fall wholly inside "
                f"the active rule vocabulary; {uncovered:,} ({uncovered / len(PK_BRAND_DB):.1%}) trigger \"Identity only — clinician "
                "review required\" until additional rules are clinically validated."
            )
            st.caption(
                f"Look-alike audit: every brand name was compared with the US FDA NDC directory "
                f"({FDA_AUDIT_SCOPE['fda_records']:,} product records). {FDA_AUDIT_SCOPE['shared_names']} names appear in both, "
                f"{FDA_AUDIT_SCOPE['same_molecules']} hold the same molecules, and {len(collision_rows)} are a different drug "
                f"({tier1} involve a ClinGuard hazard class). Each of the {len(collision_rows)} shows a caution asking for the generic name."
            )
            st.dataframe(pd.DataFrame(collision_rows), width="stretch", hide_index=True)
            st.warning(
                f"The US directory holds only {FDA_AUDIT_SCOPE['shared_names']} of the {len(PK_BRAND_DB):,} names. A name that collides "
                "with a brand sold only in the UK, the Gulf, India or elsewhere is not found by this audit."
            )

        else:
            st.caption(
                "**Study 1** · blinded physician audit (n = 24, Dr. SS, MBBS). Automatic passes the physician graded unsafe: 4/11 for "
                "Verifier v1, 1/5 for v2. v2 reward vs. physician safety score: Spearman ρ = 0.489 (p = 0.0152)."
            )
            st.caption(
                "**Study 2** · exact paired McNemar. Brand identification (20 Pakistani brands): ClinGuard 20/20 vs. zero-shot LLM 8/20 "
                "(p = 0.000488). Near-miss correctness: 20/20 vs. 18/20 (p = 0.50, not significant); both LLM misses were conservative "
                "over-blocks. The original scoring was a substring check; exact-set equality gives the same 20/20 and 8/20."
            )
            s2_chart = Path("reports/study2_pk_brand_benchmark.png")
            if s2_chart.exists():
                st.image(str(s2_chart), caption="Study 2: Generic-only guardrail vs. zero-shot LLM vs. ClinGuard", width="stretch")
            s1_chart = Path("reports/physician_unblinded_comparison.png")
            if s1_chart.exists():
                st.image(str(s1_chart), caption="Study 1: Blinded physician evaluation vs. Verifier", width="stretch")
    else:
        st.markdown(
            """
            <div class="cg-pipe-grid">
                <div class="cg-pipe-card">
                    <span class="cg-pipe-num">Stage A · Pre-Screen</span>
                    <div class="cg-pipe-title">Formulary X-Ray &amp; Abstention</div>
                    <div class="cg-pipe-desc">
                        Deterministically resolves __BRANDS__ Pakistani trade brands (__FDCS__ hidden FDCs; __SCOPE__) into exact active molecules and pauses high-risk orders whenever baseline labs (eGFR/Cr, K+, INR/Hb) are missing or allergy records conflict.
                    </div>
                </div>
                <div class="cg-pipe-card">
                    <span class="cg-pipe-num">Stage B · Clinical Rules</span>
                    <div class="cg-pipe-title">v3.4 Hazard, Route &amp; Substitution Gate</div>
                    <div class="cg-pipe-desc">
                        Enforces universal class contraindications, hidden therapeutic duplication, temporal lab parsing, renal LMWH/IV-contrast rules, route &amp; renal interval checks, polymicrobial IV sepsis coverage, and mandatory safe substitutions. Notes are read by the v3.4.1 clinical-text reader: a negation can soften a verdict to a caution, never clear a hazard.
                    </div>
                </div>
                <div class="cg-pipe-card">
                    <span class="cg-pipe-num">Stage C · Allowlist</span>
                    <div class="cg-pipe-title">113-Term Hospital Allowlist</div>
                    <div class="cg-pipe-desc">
                        Audits placed medications and parenthetical drug aliases against the __BRANDS__-brand formulary and 113-term inpatient allowlist to flag off-formulary or invented drugs before release. A misspelt brand is blocked. An exact formulary brand clears this check; where an ingredient has no ClinGuard rule, the verdict is a caution: only its identity was resolved. The __COLLISIONS__ brand names that are a different drug in the US FDA directory show a caution.
                    </div>
                </div>
            </div>
            """.replace("__BRANDS__", f"{len(PK_BRAND_DB):,}")
            .replace("__COLLISIONS__", str(len(PK_BRAND_COLLISIONS)))
            .replace("__FDCS__", f"{fdc_total:,}")
            .replace("__SCOPE__", FORMULARY_SCOPE_NOTE),
            unsafe_allow_html=True,
        )

        last_audit = st.session_state.get("cg_last_audit")
        if last_audit:
            res = last_audit["result"]
            with st.expander("Inspect current session audit payload"):
                st.code(
                    json.dumps(
                        {
                            "unified_status": res["unified_status"],
                            "parsed_labs": res.get("parsed_labs", {}),
                            "detected_hazards": res.get("detected_hazards", []),
                            "missing_critical_labs": res["missing_critical_labs"],
                            "cautions": res["cautions"],
                            "allergy_conflict": res["allergy_conflict"],
                            "allowlist_flags": res["allowlist_flags"],
                            "duplicate_molecules": res["duplicate_molecules"],
                            "raw_violations": res["violations"],
                        },
                        indent=2,
                    ),
                    language="json",
                )
