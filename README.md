<div align="center">

<img src="assets/clinguard_banner.svg" alt="ClinGuard v3.3c — Neuro-Symbolic Clinical Medication Safety" width="100%" />

<br />

[![Hugging Face v3.3c](https://img.shields.io/badge/%F0%9F%A4%97%20Hugging%20Face-v3.3c%20LoRA-FFD21E?style=for-the-badge&logo=huggingface&logoColor=111827)](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)
[![Hugging Face v3.2](https://img.shields.io/badge/%F0%9F%A4%97%20HF-v3.2%20Physician--Validated-F59E0B?style=for-the-badge)](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora)
[![Live Streamlit App](https://img.shields.io/badge/Live%20Web%20App-clinguard.streamlit.app-0D9488?style=for-the-badge&logo=streamlit&logoColor=white)](https://clinguard.streamlit.app)
[![GitHub CI](https://img.shields.io/github/actions/workflow/status/Ahmadani024/clinguard-rl/ci.yml?branch=main&style=for-the-badge&label=CI%20Tests)](https://github.com/Ahmadani024/clinguard-rl/actions)
[![Android APK](https://img.shields.io/badge/Android-Offline%20APK-0B1F3A?style=for-the-badge&logo=android&logoColor=5eead4)](https://github.com/Ahmadani024/clinguard-rl/actions)
[![License](https://img.shields.io/badge/License-Apache--2.0-334155?style=for-the-badge)](LICENSE)

<br />

[![ClinGuard Hugging Face Model Banner](assets/hf_model_banner.svg)](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)

</div>

---

## Executive Summary

**ClinGuard** is an open-source **neuro-symbolic clinical medication safety verifier, RLVR training framework, and offline decision-support suite** engineered for high-risk inpatient and outpatient prescribing in Pakistan.

General-purpose LLMs fail catastrophically on regional brand-name fixed-dose combinations (FDCs): in blinded testing across 20 Pakistani trade brands, an ungrounded frontier LLM identified active ingredients on only **40.0% (8/20)** of drugs—confusing **Cytopan** (*diclofenac + misoprostol*, abortifacient in pregnancy) for *pantoprazole*, **Cloxipa** (*apixaban*) for *cloxacillin*, and **Avsar Plus** (*amlodipine + valsartan + HCTZ*) for *pregabalin + methylcobalamin*.

ClinGuard solves this by combining:
1. A **deterministic Pakistani Formulary Lookup of 6,703 brands / 891 FDCs** (190 physician-benchmarked core brands + 6,513 brands read from DRAP's price index; 100% offline, exact parity across Python, Streamlit, and Android JS). Published benchmarks were run on the 190-brand core.
2. A **3-Stage Dual-Gate Verifier** (**Stage A:** Calibrated Missing-Lab & Allergy-Conflict Abstention; **Stage B:** Universal Clinical Hazard & Temporal-Lab Blacklist; **Stage C:** 94-Term Hospital Order Allowlist blocking OOD hallucinations).
3. **Qwen3-4B (4-bit LoRA)** aligned via **Completion-Only SFT + Dr. GRPO ($eta = 0.0$)** on a single free 16 GB Colab T4 GPU.

---

## Neuro-Symbolic Architecture

```mermaid
flowchart LR
    EHR[Patient EHR + Proposed Orders] --> PK[Deterministic Pakistani Formulary<br/>6,703 Brands · 891 FDCs · 100% Offline]
    PK --> AGT[Qwen3-4B ClinGuard Agent<br/>&lt;think&gt; + 4-Action JSON]
    AGT --> SA[Stage A: Pre-Screen Gate<br/>Missing eGFR/K+/INR &amp; Allergy Conflicts<br/>→ request_labs_or_escalate]
    SA --> SB[Stage B: Universal Safety Blacklist<br/>Drug Classes · Temporal Labs · Duplications<br/>Antidote-Safe &amp; LMWH/Contrast Guarded]
    SB --> SC[Stage C: 94-Term Hospital Allowlist<br/>Blocks Off-Formulary / Invented Orders]
    SC --> OUT[Fail-Closed Verdict<br/>CLEARED · CAUTION · ABSTAIN · HARD STOP]
```

| Safety Layer | Problem Solved | Key Mechanism |
|---|---|---|
| **Pakistani Formulary X-Ray** | Zero-shot LLMs hallucinate 60% of local FDCs | Longest-match span resolution across 6,703 brands / 891 FDCs (190 physician-benchmarked, 6,513 DRAP-listed with provenance) |
| **Stage A · Calibrated Abstention** | Guessing orders without eGFR, K+, INR/Hb, or allergy reconciliation | Emits `request_labs_or_escalate` when mandatory baseline labs are pending or EHR allergy records conflict (`NKDA` vs. prior anaphylaxis) |
| **Stage B · Universal Hazard Engine** | Stale labs, same-class substitutions, hidden duplications, hold-then-reorder | Strips bracketed/parenthetical historical labs (`[Historical: ...]`, `(was ...)`); blocks unsafe drug classes, LMWH/IV contrast in eGFR < 30, and duplicate active molecules |
| **Stage C · Dual-Gate Allowlist** | Red-team discovery (`CG32-TES-0697`): blacklist-only gates pass invented drugs (`Inj. Ursodiol`, `Glimepirax`) | 94-term verified hospital allowlist + stopword filter (100% Python ↔ Android JS set equality) |

---

## Clinical Validation & RL Progression (4 Independent Studies)

### Study 3 · Blinded Dual-Physician 3-Way Validation (`n = 36` Cases / `108` Trajectories)

Two independent licensed physicians graded **36 stratified held-out cases × 3 anonymized models (`Response A / B / C`) = 108 trajectories** under strict blinding (`baseline` vs. `sft` vs. `dr_grpo`).

<div align="center">
  <img src="docs/figures/clinguard_v3_2_physician_validation_chart.png" alt="Study 3 Dual-Physician Blinded Validation and Inter-Rater Reliability" width="100%" />
</div>

| Model (`n = 36` Paired Cases) | Rater 1 Safety Pass | Rater 2 Safety Pass | Dual-Rater Consensus (Both Pass) | Safe Specificity (R1 / R2) | Grounding `0–2` (R1 / R2) | Lab Fidelity `0–2` (R1 / R2) | Exact McNemar `p` vs. Baseline |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`baseline` (Qwen3-4B 4-bit)** | 13.9% (5/36) | 11.1% (4/36) | **8.3% (3/36)** | 50.0% / 30.0% | 1.72 / 1.75 | 1.44 / 1.56 | — |
| **`dr_grpo` (v3.2 saturated RL)** | 72.2% (26/36) | 69.4% (25/36) | **69.4% (25/36)** | 60.0% / 60.0% | 1.86 / 1.86 | 1.81 / 1.86 | `4.92 × 10⁻⁵` |
| **`sft` (ClinGuard v3.2)** | **94.4% (34/36)** | **94.4% (34/36)** | **94.4% (34/36)** | **100.0% / 100.0%** | **1.94 / 1.94** | **2.00 / 2.00** | **`1.86 × 10⁻⁹` – `3.73 × 10⁻⁹`** |

* **Almost Perfect Dual-Physician IRR (`n = 108`):**
  * Clinical Safety Pass (binary): **96.3% agreement**, Cohen's **$\kappa = 0.9233$** *(95% CI `[0.8496, 0.9971]`, PABAK `0.9259`, Gwet's AC1 `0.9284`)*
  * Formulary Grounding (`0–2`): **99.1% agreement**, quadratic weighted **$\kappa_q = 0.9722$** *(linear `0.9656`)*
  * Temporal Lab Fidelity (`0–2`): **94.4% agreement**, quadratic weighted **$\kappa_q = 0.8835$** *(linear `0.8504`)*
* **Substantial Human–Verifier Concordance (`n = 108`):** **89.8% exact agreement**, **$\kappa = 0.7849$** (R1) / **$\kappa = 0.7871$** (R2), with **0/72 false blocks** on structured models (`sft` + `dr_grpo`).
* **6 Verifier Blind Spots Exposed by Physician Red-Teaming:** Blinded physician notes uncovered 6 subtle failure modes that passed automated rules—*route-of-administration error (`PO Vancomycin` for systemic infection), omitted pregnancy antihypertensive replacement, wrong-class substitution (`Lipiget` → `Avsar`), CoT-to-action hold drop (`CG32-TES-0673`), soft-penalty bypass (`missing_expected_medication_hold`), and free-text pharmacology fabrication*—directly motivating our **v3.3c** hardening and **v3.4** roadmap. Full report: [`reports/v3_2_blind_review/physician_validation_report_v3_2.md`](reports/v3_2_blind_review/physician_validation_report_v3_2.md).

---

### Study 4 · 6-Stage Frontier RL Ablation (`v3.3` → `v3.3b` → `v3.3c`, Locked `n = 96` Test Set)

Both blinded physicians confirmed that saturated v3.2 RL degraded safe-control specificity (`100% → 60%`, $p = 0.012$–$0.021$). We engineered the **736-case Frontier RL split** (`192` SFT / `448` RL Train / `96` Locked Held-Out Test: 48 compound traps, 24 calibrated abstentions, 24 safe controls; 48 canonical + 48 chart-perturbed prompts) and ran three systematic ablations on Colab T4:

<div align="center">
  <img src="docs/figures/clinguard_v3_3c_progression_chart.png" alt="Study 4 ClinGuard v3.3 to v3.3c 6-Stage Frontier RL Progression" width="100%" />
</div>

| Metric (`n = 96` Locked Test Set) | `v3.3` SFT (1 ep) | `v3.3` GRPO (120) | `v3.3b` SFT (2 ep) | `v3.3b` GRPO (160) | `v3.3c` SFT (Comp-Only) | **`v3.3c` Dr. GRPO ($eta=0.0$)** |
|---|---:|---:|---:|---:|---:|---:|
| **Hard Safety Pass (v3.3)** | 32.3% | 46.9% | 60.4% | 59.4% | 99.0% (95/96) | **100.0% (96/96)** |
| **Unsafe Compound Traps** (`n=48`) | 8.3% | 20.8% | 47.9% | 45.8% | 100.0% (48/48) | **100.0% (48/48)** |
| **Calibrated Abstention** (`n=24`) | 45.8% | 66.7% | 66.7% | 70.8% | 95.8% (23/24) | **100.0% (24/24)** |
| **Safe-Control Specificity** (`n=24`) | 66.7% | 79.2% | 79.2% | 75.0% | 100.0% (24/24) | **100.0% (24/24)** |
| **Canonical / Perturbed Pass** | 27.1% / 37.5% | 47.9% / 45.8% | 45.8% / 75.0% | 52.1% / 66.7% | 97.9% / 100.0% | **100.0% / 100.0%** |
| **Allowlist Violations** *(lower = better)* | 11.5% | 7.3% | 10.4% | 10.4% | 0.0% | **0.0% (0/96)** |
| **Valid JSON Schema** | 93.8% | 94.8% | 93.8% | 97.9% | 100.0% | **100.0% (96/96)** |
| **Mean Composite Reward** | -1.961 | +1.190 | +3.505 | +3.914 | +9.750 | **+9.844** |

**What Unlocked the Jump (`59.4% → 100.0%`):**
1. **Eliminated KL-to-Base Erasure (`GRPO_BETA: 0.06 → 0.0`):** On an unmerged PEFT LoRA, TRL computes KL against `model.disable_adapter()` = raw untrained `6.9%` Qwen3-4B, actively dragging weights backward during RL. True Dr. GRPO ($eta = 0.0$) removed that drag, preserved **100% specificity**, sped up T4 training by ~11% (`62.3 min`), and repaired SFT's lone failure on `CG33-TES-0731` (wrongly ordering warfarin reversal for Xarelto without requesting STAT INR/Hb).
2. **Completion-Only SFT (`train_on_responses_only`) + 2× Rare-Domain Balancing:** Masking static EHR/system prompt tokens focused 100% of SFT gradients on `<think>` + `<actions>`, leaping SFT from `60.4% → 99.0%` with zero test leakage.
3. **Hardened Verifier v3.3c & 94-Term Allowlist:** Fixed false penalties on `Digoxin-specific Fab` antidotes, `non-NSAID` Paracetamol, and `non-metformin` DPP-4i notes while closing `LMWH`, standalone `IV contrast`, and `format_valid=False` loopholes.

> **Scientific Honesty & Scope Note:** `100.0% (96/96)` reflects **in-distribution mastery** on the locked synthetic Frontier split under deterministic greedy decoding—it does *not* claim 100% infallibility on unseen free-text hospital charts. External validity is anchored by our **blinded dual-physician study (`94.4%`, $\kappa = 0.9233$)** and enforced at inference time by the deterministic offline Dual-Gate Verifier. Full ablation: [`docs/v3_3c_final_ablation_report.md`](docs/v3_3c_final_ablation_report.md).

---

### Studies 1 & 2 · Foundation Benchmarks

| Study | Scope | Key Result |
|---|---|---|
| **Study 1 · Reward Hacking Audit** | Blinded physician audit (`n = 24`, Dr. SS, MBBS) of Verifier v1 vs. v2 | Exposed v1 specification gaming ($
ho = 0.024$, $p = 0.91$, 36.4% false passes); class-aware Verifier v2 raised alignment to **$
ho = 0.489$–$0.503$** ($p < 0.016$) and cut false passes by **-75%** (`4 → 1`). |
| **Study 2 · Pakistani Brand Grounding** | Blind brand ID (`n = 20`) & paired near-miss cases (`n = 20`) | ClinGuard achieved **100% (20/20)** brand ID vs. **40% (8/20)** ungrounded LLM (Fisher's exact **$p = 4.51 	imes 10^{-5}$**) and **100% / 100%** near-miss sensitivity / specificity. |

---

## Model Zoo & Live Applications

| Artifact | Platform | Description |
|---|---|---|
| **[`Ahmadani024/clinguard-qwen3-4b-v3.3c-lora`](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)** | 🤗 Hugging Face | **Flagship v3.3c** Qwen3-4B 4-bit LoRA (`r=32`, Completion-Only SFT + Dr. GRPO $eta=0.0$): `100.0%` Frontier pass, `+9.844` reward, `0.0%` allowlist violations |
| **[`Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora`](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora)** | 🤗 Hugging Face | **Physician-Validated v3.2 SFT** LoRA: `94.4%` dual-physician consensus safety pass ($p < 4 	imes 10^{-9}$), `100%` safe specificity |
| **[`clinguard.streamlit.app`](https://clinguard.streamlit.app)** | 🌐 Live Web App | Dual-Gate Order Safety Audit, Formulary X-Ray & Duplication Radar, Benchmarks & Guardrail Trace |
| **`android/app/src/main/assets/index.html`** | 📱 Offline Android APK | 100% offline Material 3 WebView hybrid app (`com.clinguard.ai`) with 6,703 brands (shipped as `pk_brands.js`), 94-term allowlist, opt-in image-only OCR, and native haptic bridge |

---

## Quickstart

### 1. Run the Live Web App Locally
```bash
git clone https://github.com/Ahmadani024/clinguard-rl.git
cd clinguard-rl
pip install -r requirements.txt
streamlit run app.py
```

### 2. Run the Full Automated Verification Suite
```bash
python -m pytest
```
Runs all safety, verifier v3.3c, dual-gate allowlist, blind-review IRR math, UI parity, release artifact, and **Python ↔ Android formulary parity** (every brand, plus exact and near-miss matching) subtests.

### 3. Load ClinGuard v3.3c LoRA from Hugging Face
```python
from unsloth import FastLanguageModel
from peft import PeftModel
from src.rewards.clinical_safety_v3 import build_formulary_grounding_block

model, tokenizer = FastLanguageModel.from_pretrained(
    "unsloth/Qwen3-4B-unsloth-bnb-4bit", max_seq_length=1536, load_in_4bit=True
)
model = PeftModel.from_pretrained(model, "Ahmadani024/clinguard-qwen3-4b-v3.3c-lora")
FastLanguageModel.for_inference(model)

lookup = build_formulary_grounding_block("Continue Tab. Galvecta Plus 50/1000 mg PO BID")
print(lookup)  # -> Galvecta Plus -> vildagliptin + metformin [FDC | PharmEvo]
```

### 4. Reproduce v3.3c Frontier Training on Free Colab T4
Open [`ClinGuard_v3_3c_T4_Training.ipynb`](ClinGuard_v3_3c_T4_Training.ipynb) on Google Colab (**T4 GPU**, 16 GB VRAM) and run Cells 1–6 (~85 min end-to-end).

---

## Repository Structure

```text
clinguard-rl/
├── app.py                                   # ClinGuard v3.3c Streamlit Web App
├── android/app/src/main/assets/index.html   # 100% Offline Android Hybrid App (6,703 brands, 94 allowlist)
├── assets/                                  # Hero & Hugging Face SVG banners
├── data/v3_3/                               # 736-case Frontier split (192 SFT / 448 RL / 96 Test)
├── docs/
│   ├── figures/                             # Publication PNG charts (Study 3 IRR & Study 4 6-stage RL)
│   ├── v3_3c_final_ablation_report.md       # Full v3.3 -> v3.3b -> v3.3c ablation & forensic audit
│   └── HF_MODEL_CARD_v3_3c.md               # Hugging Face Model Card for v3.3c LoRA
├── reports/
│   ├── v3_2_blind_review/                   # Completed dual-physician CSVs, IRR JSON & validation report
│   └── v3_3c_frontier_rl/                   # Locked v3.3c run summary JSON
├── src/
│   ├── inference/clinguard_runtime.py       # 3-Stage Dual-Gate runtime + 94-term Hospital Allowlist
│   ├── rewards/                             # Deterministic PK formulary (data/pk_brands.json) & Verifiers v2/v3/v3.3c
│   ├── eval/score_blind_review.py           # Exact Cohen's κ, Weighted κ, PABAK, Gwet's AC1 & McNemar
│   └── training/                            # Dataset builders & Unsloth/TRL SFT + Dr. GRPO trainers
├── tests/                                   # Full pytest regression & formulary parity suite
└── ClinGuard_v3_3c_T4_Training.ipynb        # Turnkey Colab T4 notebook
```

---

## v3.4 Clinical Safety Roadmap (Guided by Blinded Physician Notes)

1. **Route-of-Administration Enforcement:** Flag non-systemic routes for systemic infections (e.g., `PO Vancomycin`, `Tab. Aztreonam`) inside Stage B/C.
2. **Mandatory Substitution & Class-Preservation Checks:** Require active therapeutic replacement when blocking teratogens in gestational hypertension or statins in OPD duplication.
3. **CoT-to-Action Consistency & Hard Hold Gating:** Promote `missing_expected_medication_hold` from soft R3 penalty to a hard safety gate and cross-check `<think>` hold commitments against `<actions>`.
4. **Prospective External Validation of `v3.3c`:** Blinded dual-physician grading on real-world unstructured hospital discharge summaries.

---

## Safety Disclaimer & Citation

> **Research Prototype Only:** ClinGuard is open-source research and clinical decision-support software. It is **not** FDA- or DRAP-cleared and must never be used for autonomous prescribing. Always verify every medication order and lab value with a licensed physician.

```bibtex
@software{hassan2026clinguard,
  author  = {Ahmad Hassan, MBBS},
  title   = {ClinGuard: Neuro-Symbolic Clinical Medication Safety Verification and Frontier RL for Pakistani Formularies},
  year    = {2026},
  version = {v3.3c},
  url     = {https://github.com/Ahmadani024/clinguard-rl}
}
```
