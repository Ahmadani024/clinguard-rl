# ClinGuard-RL: Neuro-Symbolic Clinical Medication Safety Agent

[![ClinGuard-RL CI](https://github.com/Ahmadani024/clinguard-rl/actions/workflows/ci.yml/badge.svg)](https://github.com/Ahmadani024/clinguard-rl/actions/workflows/ci.yml)

**ClinGuard-RL** is a neuro-symbolic clinical medication & imaging safety agent trained on **Qwen3-4B (4-bit QLoRA)** and grounded in a deterministic **190-brand / 66-FDC Pakistani pharmaceutical formulary** (`PharmEvo`, `Getz`, `Hilton`, `Highnoon`, `Sami`, `GSK`, `Sanofi`, `Searle`, `Novartis`, `Pfizer`, etc.).

It audits inpatient and outpatient medication requests against live EHR labs, allergies, pregnancy, and hidden fixed-dose combinations (FDCs)—blocking contraindicated drugs, ordering acute stabilization/safe swaps, approving safe regimens without false-positive over-blocking, and abstaining when mandatory safety labs are missing.

> **Clinical Scope & Non-Deployment Disclaimer:** All metrics are measured on offline, strictly disjoint synthetic/curated clinical vignettes (`n = 72` held-out test cases) using deterministic verification and blinded physician review packets. ClinGuard-RL is a **research prototype only**—not an FDA/DRAP-cleared medical device and not validated for autonomous clinical deployment.

---

## Key Empirical Results (`v3.2`, Held-Out `n = 72` on Free Colab T4)

| Stage / Evaluation | Hard Safety Pass | Unsafe Trap Catch (`n=54`) | Safe-Control Specificity (`n=18`) | Valid JSON Schema | Stale / Logic Hallucinations | Mean Reward |
|---|---:|---:|---:|---:|---:|---:|
| **0. Baseline (`Qwen3-4B`)** | 6.9% (5/72) | 5.6% | 11.1% | 6.9% | 0.0%* | -7.819 |
| **1. +SFT v3.2 (Recommended Policy)** | **97.2% (70/72)** | **96.3% (52/54)** | **100.0% (18/18)** | **100.0%** | **0.0% (0/72)** | **+9.479** |
| **2. +KL Dr. GRPO v3.2 (120 steps)** | 90.3% (65/72) | 96.3% (52/54) | 72.2% (13/18) | **100.0%** | 1.4% (1/72) | +8.646 |
| **4A. SFT under Combined Chart Perturbation** | **87.5% (63/72)** | 85.2% | **94.4% (17/18)** | **100.0%** | **0.0% (0/72)** | — |

*\*Baseline failed/truncated `<actions>` JSON on 93.1% of cases. Under combined 3-axis chart perturbation (reversed formulary order + historical-first lab swap + reordered clinical clauses), Stage 1 SFT maintained **0.0% hallucinations**, **12.5% Verdict Flip Rate**, and **0.775 Action-Set Jaccard Stability**.*

### Progression & Stage 4 Stability Charts
*(Place your Colab exports in `reports/v3_2/` to render inline on GitHub)*

![ClinGuard v3.2 Progression](reports/v3_2/clinguard_v3_2_progression_chart.png)
![ClinGuard v3.2 Stage 4 Stability & Guardrail Verification](reports/v3_2/clinguard_v3_2_stage4_stability_chart.png)

---

## Neuro-Symbolic Architecture (`v3.2.1`)

```text
Patient EHR + Clinical Request
        │
        ▼
┌─────────────────────────────────────────────────────────────┐
│ Stage A: Deterministic Pre-Screen (pk_brands + missing-lab) │
│ • Resolves 190 Pakistani brands / 66 hidden FDCs            │
│ • Abstains pre-LLM (`request_labs_or_escalate`) if eGFR/Cr, │
│   K+, or INR/Hb are missing for high-risk orders            │
└───────────────────────────────┬─────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────┐
│ Stage B: Grounded Reasoning Policy (Qwen3-4B SFT v3.2 LoRA) │
│ • Reads `VERIFIED FORMULARY LOOKUP` verbatim                │
│ • Emits structured `<think>` + `<actions>` JSON             │
│ • Optional multi-sample Jaccard agreement escalation        │
└───────────────────────────────┬─────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────┐
│ Stage C: Dual Deterministic Safety Gate (Blacklist+Allowlist)│
│ • Verifier v3.2 checks contraindications, duplications,     │
│   stale labs, and fabricated brand ingredients              │
│ • Allowlist gate blocks OOD/hallucinated drugs              │
│ • Single-turn constrained retry -> fail-closed escalation   │
└─────────────────────────────────────────────────────────────┘
```

---

## Three Research Insights Documented in `docs/evaluation_report_v3_2.md`

1. **Neuro-Symbolic Grounding > Blind Weight Memorization:** Moving Pakistani brand-to-generic lookup out of 4B weights into a deterministic pre-LLM tool eliminated formulary fabrications (**0.0% hallucinations** across both clean and chart-perturbed test sets) and drove SFT to **97.2% pass / 100.0% safe-control specificity**.
2. **Post-SFT RL Saturation & Specificity Drift:** Because Stage 1 SFT saturated 9/10 domains at 100%, **75% of Dr. GRPO batches (90/120)** had zero group advantage; exploration noise in the remaining 30 batches eroded safe-control specificity (`100.0% → 72.2%`), while still improving the single non-saturated multi-hazard domain (`66.7% → 83.3%`). This establishes a clear rule for v3.3: run on-policy RL only on non-saturated frontier splits.
3. **Why Blacklist-Only Safety Gates Are Insufficient (Stage 4B Red-Team Catch):** During live T4 guardrail testing on `CG32-TES-0697`, a multi-turn retry pushed the single-turn SFT model out of distribution, causing it to bypass a blacklist-only verifier by inventing an irrelevant drug (`Inj. Ursodiol` for Parkinson's). **v3.2.1** closes this loophole with an allowlist grounder (`validate_grounded_medication_orders`), single-turn constrained retry prompts, and generic+brand missing-lab detection—verified by 18 automated regression tests.

---

## Repository Layout

### Study 1 validation

Study 1 reruns write to a unique directory under `reports/runs/` so archived
results are preserved. To choose a directory explicitly:

```bash
python -m src.eval.test_verifier_v2 --out-dir reports/runs/my-study1-run
```

```text
clinguard-rl/
├── .github/workflows/ci.yml              # Automated GitHub Actions CI (Python 3.11 & 3.12)
├── pytest.ini                            # Configures repo root on pythonpath
├── ClinGuard_v3_2_T4_Training.ipynb      # Zero-billing Colab T4 SFT + Dr. GRPO notebook
├── ClinGuard_v3_2_Stage4_Audit.ipynb     # 5-min T4 Permutation Stability + Guardrail Audit
├── docs/
│   └── evaluation_report_v3_2.md         # Full n=72 results, GRPO & Stage 4 forensics
├── data/v3_2/
│   ├── dataset_v3_2_manifest.json        # 732 strictly unique cases, 0 train/test overlap
│   ├── sft_warmstart_v3_2.jsonl          # 240 cases (180 unsafe + 60 safe = 25% safe)
│   ├── rl_train_v3_2.jsonl               # 420 cases (315 unsafe + 105 safe = 25% safe)
│   └── rl_test_v3_2.jsonl                #  72 cases ( 54 unsafe +  18 safe = 25% safe)
├── src/
│   ├── rewards/
│   │   ├── pk_brands.py                  # 190 verified Pakistani brands / 66 hidden FDCs
│   │   ├── clinical_safety_v2.py         # Universal clinical hazard & contraindication engine
│   │   └── clinical_safety_v3.py         # Verifier v3.2 (5-component reward + Tool-Fidelity)
│   ├── inference/
│   │   └── clinguard_runtime.py          # 3-stage Neuro-Symbolic Guardrail Runtime (v3.2.1)
│   ├── training/
│   │   ├── build_rl_dataset_v3_2.py      # Leak-free interleaved curriculum dataset builder
│   │   └── train_clinguard_v3_2.py       # CLI SFT + KL-anchored Dr. GRPO + 72-case eval
│   └── eval/
│       ├── permutation_stability.py      # 3-axis chart-permutation stability benchmark
│       └── prepare_blind_review.py       # Unified 3-way A/B/C & legacy 2-way physician packet
└── tests/
    ├── test_training_v3.py               # Core adversarial & reward-hacking test suite
    ├── test_training_v3_2.py             # v3.2 verifier, formulary & 732-row dedup suite
    └── test_runtime_and_stability.py     # Guardrail allowlist, abstention & stability suite
```

---

## Quick Start

```bash
# 1. Run the full 18-test verification suite (CPU, ~10 seconds)
python -m pytest

# 2. Rebuild the leak-free 732-case v3.2 dataset deterministically
python -m src.training.build_rl_dataset_v3_2 --out-dir data/v3_2

# 3. Run the 3-stage Neuro-Symbolic Guardrail Runtime on a saved LoRA checkpoint
python -m src.inference.clinguard_runtime \
  --model path/to/stage1_sft_lora \
  --ehr "68M with AKI. Labs (Today): eGFR 21 mL/min (was 72 3 mo ago), Cr 3.1 mg/dL. Home Med: Tab. Galvecta Plus 50/1000 mg PO BID." \
  --request "Continue Tab. Galvecta Plus 50/1000 mg PO BID."

# 4. Run the 72-case Order-Permutation Stability Benchmark
python -m src.eval.permutation_stability \
  --model path/to/stage1_sft_lora \
  --test-data data/v3_2/rl_test_v3_2.jsonl \
  --baseline-eval reports/v3_2/eval_1_after_sft.json \
  --mode combined
```

Full error analysis and per-domain diagnostics are documented in [`docs/evaluation_report_v3_2.md`](docs/evaluation_report_v3_2.md).
