# ClinGuard Agent v3.2 — Neuro-Symbolic Clinical Safety RL Pack

## What Changed from v3.0 to v3.2

| Failure Mode Observed in v3.0 | Root Cause | Fix Shipped in v3.2 |
|---|---|---|
| **Safe-control specificity collapsed** (33.3% → 16.7% post-Dr. GRPO) | Unsafe-heavy split + weak KL anchor + non-interleaved domain blocks | **Exact 25% safe-control balance** across interleaved 12-case mini-waves (9 unsafe + 3 safe) + **KL-anchored Dr. GRPO (`beta=0.04`)** |
| **Pakistani brand / FDC fabrications** (e.g., *Sofvasc → irbesartan*, *Avsar → nifedipine*, *Galvecta Plus → sitagliptin*) | 4B model forced to memorize 190 local brands purely in weights | **Deterministic Neuro-Symbolic Formulary Lookup** injected into every prompt + expanded **Tool-Fidelity Verifier (Rule 4b)** with 55-molecule watchlist |
| **21.7% `<actions>` JSON truncation** | `max_completion_length=480` clipped verbose `<think>` traces | Raised budgets to **`max_prompt_length=768`**, **`max_completion_length=640`**, **`max_seq_length=1536`** + gentle anti-ramble reward guard |
| **Verifier false negatives / false positives** | Negated safety qualifiers (`metformin-free`, `for penicillin anaphylaxis`) triggered false bans; stale-lab dosage regex skipped `mEq/L` & `mg/dL`; Rule 4b bled across multi-brand sentences | Qualifier sanitization (`_sanitize_target_for_safety`), concentration-aware dosage lookahead, brand-scoped Rule 4b + prefix-brand overlap guard |
| **Dataset prompt leakage, tautologies & blind-review dict dumps** | No global prompt dedup across splits; generic fallback tautologies; chat-list prompts printed raw dicts | **Global cross-split deduplication** (**732/732 unique prompts, 0 train/test overlap**), clean generic extraction in `_exact_mols`, + Markdown chat renderer in `src/eval/prepare_blind_review.py` |

## Pack Structure

```text
clinguard_agent_training_v3_2_pack.zip
├── README_v3_2.md
├── ClinGuard_v3_2_T4_Training.ipynb
├── data/v3_2/
│   ├── dataset_v3_2_manifest.json
│   ├── sft_warmstart_v3_2.jsonl     (240 unique cases: 180 unsafe + 60 safe)
│   ├── rl_train_v3_2.jsonl          (420 unique cases: 315 unsafe + 105 safe)
│   └── rl_test_v3_2.jsonl           ( 72 unique cases:  54 unsafe + 18 safe)
├── src/
│   ├── rewards/
│   │   ├── pk_brands.py             (190 verified Pakistani brands, 66 FDCs)
│   │   ├── clinical_safety_v2.py    (Universal safety & hazard parser)
│   │   └── clinical_safety_v3.py    (Verifier v3.2: 5-component reward + tool fidelity)
│   ├── training/
│   │   ├── build_rl_dataset_v3.py   (v3 dataset builder for regression test parity)
│   │   ├── build_rl_dataset_v3_2.py (Deterministic leak-free v3.2 dataset builder)
│   │   └── train_clinguard_v3_2.py  (CLI SFT + KL-anchored Dr. GRPO + 72-case eval)
│   └── eval/
│       └── prepare_blind_review.py  (Anonymized 3-way A/B/C & legacy 2-way blind review)
└── tests/
    ├── test_training_v3.py          (Core v3 adversarial & reward-hacking suite)
    └── test_training_v3_2.py        (v3.2 verifier, formulary, dedup & pipeline suite)
```

## Quick Start (Google Colab T4 16GB)

1. Open `ClinGuard_v3_2_T4_Training.ipynb` in Google Colab (**Runtime → Change runtime type → T4 GPU**).
2. Upload `clinguard_agent_training_v3_2_pack.zip` in Cell 2 (or place it in your Google Drive root).
3. Run Cell 2 to verify **100% unit test pass** (`test_training_v3.py` + `test_training_v3_2.py`) before spending GPU time.
4. Execute Cells 3–10 for Base Eval → SFT Warmstart → SFT Eval → KL-Anchored Dr. GRPO → Final 72-Case Eval → Physician Blind Review Packet (auto-saved to Google Drive).
