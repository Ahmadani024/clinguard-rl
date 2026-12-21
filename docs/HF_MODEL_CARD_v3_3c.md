---
license: apache-2.0
base_model: unsloth/Qwen3-4B-unsloth-bnb-4bit
library_name: peft
tags:
  - clinical-safety
  - medical
  - healthcare
  - pharmacology
  - grpo
  - rlvr
  - pakistan
  - lora
  - qwen3
language:
  - en
---

# ClinGuard Qwen3-4B v3.3c (Completion-Only SFT + Dr. GRPO, β = 0.0)

**ClinGuard v3.3c** is a 4-bit LoRA adapter (`r = 32`, `alpha = 64`) for `Qwen3-4B` trained as a neuro-symbolic clinical medication safety agent for inpatient and outpatient prescribing in Pakistan.

It pairs deterministic **190-brand / 66-FDC Pakistani formulary grounding** with a **3-Stage Dual-Gate Clinical Safety Verifier** (Missing-Lab & Allergy-Conflict Abstention + Universal Clinical Hazard Blacklist + 94-Term Hospital Order Allowlist) and outputs structured `<think>` clinical reasoning plus machine-executable `<actions>` JSON.

- **GitHub Repository:** [Ahmadani024/clinguard-rl](https://github.com/Ahmadani024/clinguard-rl)
- **Live Demo (Streamlit):** [clinguard.streamlit.app](https://clinguard.streamlit.app)
- **Physician-Validated v3.2 Adapter:** [Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora)

## Evaluation Summary

### 1. Locked Frontier RL Suite (`n = 96`, Deterministic Greedy Decoding)

| Metric | v3.3 SFT (1 ep) | v3.3b GRPO (β=0.06) | v3.3c SFT (Comp-Only) | **v3.3c Dr. GRPO (β=0.0)** |
|---|---:|---:|---:|---:|
| **Hard Safety Pass (v3.3c)** | 32.3% | 59.4% | 99.0% (95/96) | **100.0% (96/96)** |
| **Unsafe Compound Traps** (`n=48`) | 8.3% | 45.8% | 100.0% | **100.0% (48/48)** |
| **Calibrated Abstention** (`n=24`) | 45.8% | 70.8% | 95.8% | **100.0% (24/24)** |
| **Safe-Control Specificity** (`n=24`) | 66.7% | 75.0% | 100.0% | **100.0% (24/24)** |
| **Allowlist Violations** | 11.5% | 10.4% | 0.0% | **0.0% (0/96)** |
| **Valid JSON Schema** | 93.8% | 97.9% | 100.0% | **100.0% (96/96)** |
| **Mean Composite Reward** | -1.961 | +3.914 | +9.750 | **+9.844** |

### 2. Blinded Dual-Physician 3-Way Validation (v3.2 Cohort, `n = 36` Cases / `108` Trajectories)

- **ClinGuard SFT Safety Pass:** **94.4%** (34/36, dual-physician consensus) vs. **11.1%–13.9%** Qwen3-4B baseline (exact McNemar **$p = 1.86 	imes 10^{-9}$** to **$3.73 	imes 10^{-9}$**)
- **Dual-Physician Inter-Rater Reliability:** Safety Pass **$\kappa = 0.9233$** *(95% CI `[0.8496, 0.9971]`)*, Formulary Grounding **$\kappa_q = 0.9722$**, Temporal Lab Fidelity **$\kappa_q = 0.8835$**
- **Human–Verifier Concordance:** **89.8%**, **$\kappa = 0.7849$–$0.7871$** (`0/72` false blocks on structured models)

## Training Configuration

- **Base Model:** `unsloth/Qwen3-4B-unsloth-bnb-4bit`
- **Hardware:** Single 16 GB NVIDIA T4 GPU (Google Colab)
- **Stage 1 (SFT):** 2 epochs, `lr = 1.5e-4`, completion-only response masking (`train_on_responses_only`), 2× minority-domain balancing (`300` rows from `sft_warmstart_v3_3.jsonl`)
- **Stage 2 (Dr. GRPO):** 160 steps (`62.3 min`), `beta = 0.0` (eliminates KL-to-raw-base erasure on unmerged PEFT), `lr = 5e-6`, `num_generations = 4`, `temperature = 0.70`, `epsilon_high = 0.28`, `scale_rewards = False`

## Usage

```python
from unsloth import FastLanguageModel
from peft import PeftModel

model, tokenizer = FastLanguageModel.from_pretrained(
    model_name="unsloth/Qwen3-4B-unsloth-bnb-4bit",
    max_seq_length=1536,
    load_in_4bit=True,
)
model = PeftModel.from_pretrained(model, "Ahmadani024/clinguard-qwen3-4b-v3.3c-lora")
FastLanguageModel.for_inference(model)
```

## Intended Use & Limitations

**Research prototype only — not FDA- or DRAP-cleared.** The `100.0%` score reflects in-distribution mastery on a locked synthetic Frontier benchmark and must always be paired with deterministic runtime verification and licensed clinician review before any clinical action.
