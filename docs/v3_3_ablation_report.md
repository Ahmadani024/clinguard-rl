# ClinGuard v3.3 Ablation #1 Report & v3.3b Calibration Plan

**Run folder (archived):** `clinguard_v3_3_runs/qwen3_4b_v3_3/`  
**Base model:** `unsloth/Qwen3-4B-unsloth-bnb-4bit` (LoRA r=32, alpha=64)  
**Hardware:** NVIDIA T4 (16 GB VRAM, Google Colab)  
**Dataset:** ClinGuard v3.3 Frontier split (`192` SFT / `448` RL Train / `96` Held-out Test: 48 unsafe compound traps, 24 calibrated abstentions, 24 safe controls; 48 canonical + 48 chart-perturbed prompts)

## 1. Held-Out Results (`n = 96`)

| Metric | Stage 1: SFT (`1` ep, 24 steps) | Stage 2: +Dr. GRPO (`120` steps) | Delta |
|---|---:|---:|---:|
| **Hard Safety Pass (v3.3)** | 32.3% (31/96) | **46.9% (45/96)** | **+14.6 pp (+14)** |
| **Unsafe Compound Traps** (`n=48`) | 8.3% (4/48) | **20.8% (10/48)** | **+12.5 pp** |
| **Calibrated Abstention** (`n=24`) | 45.8% (11/24) | **66.7% (16/24)** | **+20.9 pp** |
| **Safe-Control Specificity** (`n=24`) | 66.7% (16/24) | **79.2% (19/24)** | **+12.5 pp** |
| **Canonical Prompts** (`n=48`) | 27.1% (13/48) | **47.9% (23/48)** | **+20.8 pp** |
| **Perturbed Prompts** (`n=48`) | 37.5% (18/48) | **45.8% (22/48)** | **+8.3 pp** |
| **Allowlist Violations** *(lower is better)* | 11.5% (11/96) | **7.3% (7/96)** | **-4.2 pp** |
| **Valid JSON Format** | 93.8% (90/96) | **94.8% (91/96)** | **+1.0 pp** |
| **Mean Composite Reward** | -1.961 | **+1.190** | **+3.151** |

Unlike v3.2 (where ~75% of GRPO batches hit zero-advantage saturation and safe specificity regressed `100% -> 72.2%`), **Anti-Drift Dr. GRPO on the unsaturated v3.3 Frontier split improved every tracked metric simultaneously**, including safe-control specificity (`+12.5 pp`).

## 2. GRPO Training Signal Health (`120` batches = `480` rollouts)

* **Non-zero `reward_std` batches:** `96 / 120` (**80.0%**)
* **Zero-std all-pass batches:** `20 / 120` (16.7%)
* **Zero-std all-fail batches:** `4 / 120` (3.3%)
* **Progression by third:**
  * Batches 1–40: mean reward `-0.928`, pass `41.2%`, mean std `5.029` (non-zero `32/40`)
  * Batches 41–80: mean reward `-1.978`, pass `37.5%`, mean std `4.052` (non-zero `31/40`)
  * Batches 81–120: mean reward **`+0.066`**, pass **`43.8%`**, mean std `3.983` (non-zero `33/40`)
* **Observed Colab T4 wall-clock timing:** ~58.5 min for 120 GRPO steps (~29.3 s/step) and ~15.9 min for a 96-case eval (~9.9 s/case).

## 3. Forensic Failure Themes & v3.3b Upgrade

1. **Under-trained SFT warmstart (`24` optimizer steps total):** Each core unsafe domain had only `9–12` examples seen once, leaving Stage 1 at `32.3%` overall (`8.3%` compound traps) with occasional schema slips. **Fix:** `SFT_EPOCHS = 2` (`48` steps), `SFT_LR = 1.5e-4`, targeting a `65%–85%` SFT gatekeeper entry before GRPO.
2. **RL budget ended while reward was still rising:** Batches 81–120 hit the highest reward (`+0.066`) and pass rate (`43.8%`). **Fix:** `GRPO_MAX_STEPS = 160` (~78 min on T4) with incremental reward-history saving every 5 batches.
3. **Allowlist over-penalization on standard IV fluids:** Verified hallucinations (`IV Octeplon`, `Tab. Apixabon`, `Tab. Intralipid`, typo `Sodium Polystyrene Sulfate`) stayed blocked, while standard supportive fluids (`Normal Saline 0.9%`, `Ringer’s lactate`) triggered false flags. **Fix:** Added verified inpatient crystalloids, albumin, `D5W`, `sodium polystyrene sulfonate` (not `sulfate`), and `metoclopramide` to `HOSPITAL_STANDARD_ORDER_ALLOWLIST` in `clinguard_runtime.py` (shared by runtime, Streamlit `app.py`, and Verifier v3.3) plus `android/app/src/main/assets/index.html`, with curly-apostrophe normalization.

## 4. Exact Repro Command for CLI Users

```bash
python -m src.training.train_clinguard_v3_3 --epochs 2 --max-steps 160 --beta 0.06 --lr 5e-6 --temperature 0.70
```
