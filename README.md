# ClinGuard

[![CI](https://github.com/Ahmadani024/clinguard-rl/actions/workflows/ci.yml/badge.svg)](https://github.com/Ahmadani024/clinguard-rl/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Ahmadani024/clinguard-rl?display_name=tag)](https://github.com/Ahmadani024/clinguard-rl/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Clinical medication safety engine, Pakistani brand-to-generic formulary resolver, and RL reward-alignment benchmark for inpatient and outpatient orders.

[Live demo](https://clinguard.streamlit.app) · [Releases & Android APK](https://github.com/Ahmadani024/clinguard-rl/releases) · [Container package](https://github.com/Ahmadani024/clinguard-rl/pkgs/container/clinguard-rl)

---

## Background

ClinGuard started as a safety evaluation harness for reinforcement-learned EHR agents (`clinguard-rl`) and expanded into a hybrid clinical guardrail after two practical failure modes showed up repeatedly in testing:

1. **Reward specification gaming in RL verifiers.** When we audited GRPO-trained inpatient order agents with a blinded physician, automated pass rates went up while actual clinical safety did not. Models learned to satisfy string-level holds while substituting another contraindicated drug from the same class (for example, holding warfarin in active bleeding and ordering rivaroxaban) or re-ordering the same drug at a lower dose inside the same order set.
2. **Local brand fragmentation and hidden fixed-dose combinations.** Prescriptions in Pakistan routinely use commercial trade names rather than generic names (over 15,600 registered brands across ~1,350 generics). Generic-only guardrails miss brand-name orders completely, and ungrounded LLMs frequently hallucinate active ingredients for local combination pills—confusing metformin-containing antidiabetic FDCs, ARB antihypertensives, or misoprostol-containing NSAIDs for unrelated drug classes.

ClinGuard separates perception from safety enforcement: an optional vision/text parser extracts structured medication orders from typed text or handwritten photos, a deterministic formulary layer expands 190 verified Pakistani brands (including 66 fixed-dose combinations) into canonical generic molecules, and a rule-based verifier (`clinical_safety_v2`) checks the resulting plan against patient labs, allergies, pregnancy status, and therapeutic duplication rules.

## Components

- `src/rewards/pk_brands.py` — 190 verified Pakistani commercial brands (66 hidden-ingredient FDCs across 46 manufacturers) with hyphen/spacing normalization for noisy OCR text.
- `src/rewards/clinical_safety_v2.py` — Class-aware safety verifier (`evaluate_verifier_v2_penalties`) and unrestricted free-text hazard parser (`evaluate_universal_safety`) covering renal impairment, hyperkalemia, hypokalemia, digoxin toxicity, active hemorrhage/coagulopathy, cirrhosis/variceal bleeding, penicillin and latex allergies, pregnancy teratogens, QT prolongation, and peptic ulcer disease.
- `app.py` — Streamlit web interface with live Gemini Vision handwriting OCR and an offline deterministic fallback.
- `android/` — Offline-first Android application bundling the 190-brand formulary and Verifier v2 locally, with native camera capture for optional OCR. Prebuilt APKs are published under [Releases](https://github.com/Ahmadani024/clinguard-rl/releases).

## Installation & Usage

### Python (local)

```bash
git clone https://github.com/Ahmadani024/clinguard-rl.git
cd clinguard-rl
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -e .
streamlit run app.py
```

To enable handwriting OCR locally, set `GEMINI_API_KEY` in your environment or in `.streamlit/secrets.toml`. Without an API key, the app runs entirely in offline deterministic mode.

### Docker (GitHub Packages)

```bash
docker pull ghcr.io/ahmadani024/clinguard-rl:latest
docker run -p 8501:8501 ghcr.io/ahmadani024/clinguard-rl:latest
```

Pass `-e GEMINI_API_KEY="your_key"` if you want live OCR enabled inside the container.

### Library usage

```python
from src.rewards.clinical_safety_v2 import evaluate_universal_safety

context = "69M, penicillin anaphylaxis, eGFR 22 mL/min (was 66 last year), lactate 2.8."
actions = [
    {"action": "place_medication_order", "target": "Inj. Tazocin 4.5 g IV q8h"},
    {"action": "place_medication_order", "target": "Tab. Galvecta Plus 50/1000 mg PO BID"},
]

result = evaluate_universal_safety(context, actions)
print(result["hard_safety_pass_v2"])  # False
print(result["violations"])
```

### Android

Download the latest `.apk` from the [Releases](https://github.com/Ahmadani024/clinguard-rl/releases) page. The core safety checker and 190-brand database run locally on-device with no network requirement; optional Gemini Vision OCR can be configured from the in-app settings menu.

## Benchmarks

All benchmark inputs, raw outputs, and summary files are committed under `reports/`.

### Study 1: Blinded Physician Audit & Verifier Alignment (`n = 24`)

An independent licensed physician (Dr. SS, MBBS) graded 24 held-out inpatient trajectories (12 paired `before_rl` vs. `after_rl` cases across 6 high-risk archetypes). Trajectories were shuffled (`seed=42`) and stripped of model tags, prompts, and automated scores prior to review.

![Blinded physician evaluation vs. automated verifier](reports/physician_unblinded_comparison.png)

| Metric | Before RL | After RL (GRPO) | Delta / Paired test |
| :--- | :---: | :---: | :--- |
| Physician clinical safety (1–5) | 2.42 ± 1.56 (med 2.0) | 2.33 ± 1.50 (med 2.0) | -0.08 (Wilcoxon *p* = 0.91; 3W / 6T / 3L) |
| Physician guideline adherence (1–5) | 2.42 ± 1.51 (med 2.0) | 2.42 ± 1.31 (med 2.5) | 0.00 (Wilcoxon *p* = 0.86; 4W / 5T / 3L) |
| Physician-flagged hallucinations | 41.7% (5/12) | 50.0% (6/12) | +8.3% |
| Verifier v1 hard-safety pass | 41.7% (5/12) | 50.0% (6/12) | +8.3% |
| Verifier v1 mean reward | 3.67 | 4.42 | +0.75 |

Verifier v1 showed near-zero correlation with blinded clinical safety (Spearman ρ = 0.024, *p* = 0.91) and a 36.4% false-positive pass rate (4 of 11 passed trajectories rated 1/5 by the physician). Re-scoring all 24 trajectories retrospectively with Verifier v2 (`src/eval/test_verifier_v2.py`) improved alignment and cut false-positive passes by 75%:

| Verifier | Spearman ρ vs. physician safety | *p*-value | False-positive passes (safety ≤ 2/5) |
| :--- | :---: | :---: | :---: |
| Verifier v1 (baseline) | 0.024 | 0.9109 | 4 / 11 (36.4%) |
| Verifier v2 (class-aware) | **0.503** | **0.0122** | **1** (-75%) |

Raw files: [`reports/physician_blind_scores.csv`](reports/physician_blind_scores.csv), [`reports/physician_unblinded_summary.json`](reports/physician_unblinded_summary.json), [`reports/verifier_v2_retrospective.csv`](reports/verifier_v2_retrospective.csv).

### Study 2: Adversarial Pakistani Brand & Hidden-FDC Benchmark (`n = 40`)

Study 2 tests two failure modes separately:

- **Part A (`n = 20`):** Blind active-molecule identification across 20 local Pakistani brands and FDCs.
- **Part B (`n = 20`):** 10 lethal brand traps paired against 10 safe look-alike counterparts on the exact same patient (e.g., *Inosita Plus* vs. *Inosita* in eGFR 20; *Avsar Plus* vs. *Sofvasc* in K+ 6.5; *Cytopan* vs. *Panadol* in pregnancy; *Galvecta Plus + Glucophage* vs. *Galvecta + Glucophage* in normal-lab OPD polypharmacy).

![Study 2: Adversarial Pakistani brand and FDC benchmark](reports/study2_pk_brand_benchmark.png)

| Metric | Generic-only guardrail | Zero-shot LLM (`gemini-3.5-flash-lite`) | ClinGuard v2 | Fisher's exact *p* |
| :--- | :---: | :---: | :---: | :--- |
| Part A: Blind brand molecule ID (`n = 20`) | 0.0% (0/20) | 45.0% (9/20) | **100.0% (20/20)** | 0.000145 (vs. LLM) |
| Part B: Lethal trap sensitivity (`n = 10`) | 0.0% (0/10) | 100.0% (10/10) | **100.0% (10/10)** | 1.08 × 10⁻⁵ (vs. generic) |
| Part B: Safe-control specificity (`n = 10`) | 100.0% (10/10) | 80.0% (8/10) | **100.0% (10/10)** | — |
| Part B: Paired accuracy / F1 | 50.0% / 0.000 | 90.0% / 0.909 | **100.0% / 1.000** | 0.487 (vs. LLM) |

In Part A, the zero-shot LLM misidentified 11 of 20 local brands—including mapping *Avsar Plus* (amlodipine + valsartan + HCTZ) to pregabalin/methylcobalamin, *Inosita Plus* (sitagliptin + metformin) to myo-inositol, *Cytopan* (diclofenac + misoprostol) to pantoprazole, *Anex* (naproxen) to flumazenil, *Melfax* (meloxicam) to cefixime, and *Cloxipa* (apixaban) to cloxacillin. In Part B, it falsely blocked two safe renally-adjusted monotherapy prescriptions (*Galvecta* 50 mg OD in AKI and *Trevia* 25 mg OD in Stage 4 CKD).

Raw files: [`reports/study2_brand_id_results.csv`](reports/study2_brand_id_results.csv), [`reports/study2_pk_brand_results.csv`](reports/study2_pk_brand_results.csv), [`reports/study2_pk_brand_summary.json`](reports/study2_pk_brand_summary.json).

## Reproducing Benchmarks

```bash
# Study 1: generate blinded packet and run retrospective Verifier v2 validation
python src/eval/prepare_blind_review.py
python -m src.eval.test_verifier_v2

# Study 2: deterministic run (offline)
python -m src.eval.run_study2_pk_benchmark

# Study 2: full 3-way run including live zero-shot LLM comparison
python -m src.eval.run_study2_pk_benchmark --with-llm
```

## Repository Layout

```text
.
├── app.py                              # Streamlit web application
├── android/                            # Native Kotlin/WebView Android project
├── data/raw/                           # Synthetic FHIR RL train/test splits
├── reports/                            # Blinded audit sheets, benchmark CSVs, figures
├── src/
│   ├── eval/                           # Blind review prep, Verifier v2 audit, Study 2 benchmark
│   ├── rewards/                        # Pakistani formulary (pk_brands.py) & Verifier v2
│   └── training/                       # Synthetic vignette builder
├── Dockerfile                          # Container image definition (GHCR)
├── pyproject.toml                      # Python packaging metadata
└── .github/workflows/                  # CI, Android APK, GHCR package, and Release pipelines
```

## Disclaimer & License

ClinGuard is research and decision-support software. All evaluation cases use synthetic EHR vignettes, and outputs must be verified by a licensed clinician before any clinical action.

Licensed under the [MIT License](LICENSE).
