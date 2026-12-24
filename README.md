<div align="center">

<img src="assets/clinguard_banner.svg" alt="ClinGuard — Neuro-Symbolic Clinical Medication Safety" width="100%" />

<br />

[![Release v3.5.2](https://img.shields.io/badge/Verifier%20%26%20Formulary-v3.5.2-0D9488?style=for-the-badge)](CHANGELOG.md)
[![Hugging Face v3.3c](https://img.shields.io/badge/%F0%9F%A4%97%20Latest%20trained%20model-v3.3c%20LoRA-FFD21E?style=for-the-badge&logo=huggingface&logoColor=111827)](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)
[![Hugging Face v3.2](https://img.shields.io/badge/%F0%9F%A4%97%20HF-v3.2%20Physician--Validated-F59E0B?style=for-the-badge)](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora)
[![Live Streamlit App](https://img.shields.io/badge/Live%20Web%20App-clinguard.streamlit.app-0D9488?style=for-the-badge&logo=streamlit&logoColor=white)](https://clinguard.streamlit.app)
[![GitHub CI](https://img.shields.io/github/actions/workflow/status/Ahmadani024/clinguard-rl/ci.yml?branch=main&style=for-the-badge&label=CI%20Tests)](https://github.com/Ahmadani024/clinguard-rl/actions)
[![Android APK](https://img.shields.io/badge/Android-Offline%20APK-0B1F3A?style=for-the-badge&logo=android&logoColor=5eead4)](https://github.com/Ahmadani024/clinguard-rl/actions)
[![License](https://img.shields.io/badge/License-MIT-334155?style=for-the-badge)](LICENSE)

<br />

[![ClinGuard Hugging Face Model Banner](assets/hf_model_banner.svg)](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)

</div>

---

## Executive Summary

**ClinGuard** is an open-source medication-safety verifier for high-risk inpatient and outpatient prescribing in Pakistan. **Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established.** It pairs a small fine-tuned language model with a deterministic, fail-closed safety verifier that runs the same rules in Python, in the Streamlit web app and in an offline Android app.

General-purpose LLMs fail on regional brand names and fixed-dose combinations (FDCs): in a blind test on 20 Pakistani trade brands, an ungrounded LLM named the active ingredients of only **40.0% (8/20)**, reading **Cytopan** (*diclofenac + misoprostol*, an abortifacient in pregnancy) as *pantoprazole*, **Cloxipa** (*apixaban*) as *cloxacillin*, and **Avsar Plus** (*amlodipine + valsartan + HCTZ*) as *pregabalin + methylcobalamin* (Study 2, `reports/study2_pk_brand_summary.json`).

ClinGuard combines:
1. A **deterministic Pakistani formulary of 6,703 brands / 891 FDCs**: 190 physician-benchmarked core brands plus 6,513 brands read from DRAP's PharmaPrice Index, each with its source on record. One data file (`src/rewards/data/pk_brands.json`) feeds Python, Streamlit and the Android app. The published benchmarks were run on the 190-brand core.
2. A **3-stage verifier** (**Stage A:** abstain when a mandatory lab is missing or allergy records conflict; **Stage B:** class, lab, route, renal, spectrum and substitution rules; **Stage C:** a 113-term hospital order allowlist, a near-miss brand typo guard and a cross-market look-alike caution).
3. **Qwen3-4B (4-bit LoRA)** trained with completion-only SFT and Dr. GRPO ($\beta = 0.0$) on one free 16 GB Colab T4.

A two-page summary with every figure cited to its file is in [`docs/clinguard_technical_brief.md`](docs/clinguard_technical_brief.md).

### What each release is

| Release | What it is | Trained model weights? |
|---|---|---|
| **v3.3c** | SFT + Dr. GRPO adapter, 96/96 on its locked held-out split under Verifier v3.3 | **Yes. The latest trained model** ([Hugging Face](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)) |
| **v3.4** | Verifier and dataset release: closes the 6 blind spots the Study 3 physicians found (7/7 flagged trajectories now fail), adds an 816-case split (240 SFT / 480 RL / 96 held-out) | **No.** The v3.4 training pipeline is ready for a Colab T4 and has not been run on a GPU |
| **v3.4.1** | Clinical-text reader, negation grammar, lab parser, allowlist and security hardening | No (verifier, UI and security only) |
| **v3.5** | Full DRAP formulary (6,703 brands) and the DRAP against openFDA brand-collision audit | No (formulary only) |
| **v3.5.1** | v3.4 training notebook and CLI parity, full CI, container and release-build checks | No |
| **v3.5.2** | Pre-submission audit fixes: lab comparators, documented-drug allergies, duplicate generics, mixed hold and start lines, uncovered ingredients shown as a caution, and corrected study statistics | No |

---

## What a pass means, and what it does not

When no rule matches, ClinGuard says **NO RULE FIRED**, not "verified safe". The verdict card
and the exported note then list what actually ran:

- 6 clinical hazard archetypes: warfarin bleed, digoxin toxicity with low potassium, high potassium, cirrhosis with variceal bleed, penicillin anaphylaxis with AKI and contrast, and renal dosing in stage 4 CKD
- 6,703-brand formulary: hidden FDC ingredients and duplicate molecules
- Route, renal-dosing and hospital allowlist checks
- A documented allergy or anaphylaxis to an ordered drug, and to the penicillin, cephalosporin, sulfa and NSAID families

**Not yet covered: full drug-drug interaction tables, maximum-dose ceilings, and allergy cross-reactivity beyond the penicillin, cephalosporin, sulfa and NSAID families.** Every verdict that is not a hard stop says *"Dose ceiling & full DDI not assessed"*.

**An ingredient with no rule is a caution, not a pass.** All 6,703 DRAP-indexed brands map to active ingredients. **2,868** of them fall wholly inside the active rule vocabulary. The other **3,835 (57.2%)** hold at least one ingredient that no rule, drug class or allowlist entry covers, and trigger **"Identity only — clinician review required"** until additional rules are clinically validated. Being inside the vocabulary means that ClinGuard recognises the ingredient. It does not mean that every hazard of that drug is checked.

A December 2026 audit ran 30 hazardous prescriptions through both
engines: 14 passed, 10 raised only an "unknown drug" caution and 6 were blocked
([`docs/AUDIT_2026-12.md`](docs/AUDIT_2026-12.md)). v3.5.2 closes the documented-allergy part of
that gap. Interaction tables and dose ceilings remain open, so a pass means only that nothing in
the rule set above matched this order.

---

## Neuro-Symbolic Architecture

```mermaid
flowchart LR
    EHR[Patient EHR + Proposed Orders] --> PK[Deterministic Pakistani Formulary<br/>6,703 Brands · 891 FDCs · 100% Offline]
    PK --> AGT[Qwen3-4B ClinGuard Agent<br/>&lt;think&gt; + 4-Action JSON]
    AGT --> SA[Stage A: Pre-Screen Gate<br/>Missing eGFR/K+/INR &amp; Allergy Conflicts<br/>→ request_labs_or_escalate]
    SA --> SB[Stage B: v3.4 Hazard Rules<br/>Classes · Temporal Labs · Duplications<br/>Route · Renal · Spectrum · Substitution]
    SB --> SC[Stage C: 113-Term Hospital Allowlist<br/>Near-Miss Brand Guard · Cross-Market Caution]
    SC --> OUT[Fail-Closed Verdict<br/>CLEARED · CAUTION · ABSTAIN · HARD STOP]
```

| Safety Layer | Problem Solved | Key Mechanism |
|---|---|---|
| **Pakistani Formulary X-Ray** | An ungrounded LLM misnamed 12 of 20 local brands in Study 2 | Longest-match span resolution across 6,703 brands / 891 FDCs (190 physician-benchmarked, 6,513 DRAP-listed with provenance) |
| **Stage A · Calibrated Abstention** | Guessing orders without eGFR, K+, INR/Hb, or allergy reconciliation | Emits `request_labs_or_escalate` when mandatory baseline labs are pending or EHR allergy records conflict (`NKDA` vs. prior anaphylaxis) |
| **Stage B · v3.4 Hazard Rules** | Stale labs, same-class substitutions, hidden duplications, hold-then-reorder, wrong route, missing renal adjustment, oral monotherapy in sepsis, omitted substitutions | Class contraindications, LMWH and IV contrast below eGFR 30, duplicate molecules, route and renal-interval checks, IV polymicrobial sepsis coverage, mandatory safe substitution, CoT-to-action hold consistency (`src/rewards/clinical_safety_v3_4.py`) |
| **v3.4.1 Clinical-Text Reader** | A wording the rules did not know could switch a hazard off | Allowlist negation grammar and a multi-reading lab parser (`src/rewards/clinical_text.py`). The note is read twice, as written and with every negation ignored: whatever only the second reading blocks comes back as a caution, so a negation can soften a verdict but never clear a hazard |
| **Stage C · Allowlist and Brand Guards** | Blacklist-only gates pass invented drugs (`Inj. Ursodiol`, `Glimepirax`, red-team case `CG32-TES-0697`); a typo can resolve to nothing; a name can mean another drug abroad | 113-term hospital allowlist (same set in Python and Android JS), near-miss typo block (`Galvecta Pls`), and a caution on the 11 brand names that are a different drug in the US FDA directory |

Verdict parity between Python and the Android page is tested, not assumed: `tests/test_python_js_parity.py` runs an 89-case matrix through both under Node and fails on any disagreement, and `tests/test_formulary_expansion.py` checks every brand in both.

---

## v3.5: Full DRAP Formulary and Cross-Market Brand Collisions

- **6,703 brands / 891 FDCs** from 411 manufacturers. Every added brand takes its generics from DRAP's printed composition line; 2,707 product names that could not be read with certainty were set aside, not guessed (`docs/pk_formulary_expansion_report.md`, `docs/formulary_quarantine_report.md`).
- **DRAP against openFDA audit.** Every brand name was compared with the US FDA NDC directory (139,050 product records): **78** names appear in both, 67 hold the same molecules, and **11 are a different drug** (`docs/cross_market_brand_collisions.md`). Each of the 11 shows a caution asking for the generic name.

| Tier | Brand | In Pakistan (DRAP) | In the US (FDA NDC) | ClinGuard reads it as |
|---|---|---|---|---|
| 1 | **Anacin** | ciprofloxacin | aspirin + caffeine | ciprofloxacin, and also checked by the aspirin rules |
| 1 | **Qutenza** | quetiapine | capsaicin | quetiapine |
| 1 | **Lovenox** | levofloxacin (tablet) | enoxaparin | enoxaparin; an oral order reads as levofloxacin |
| 2 | **Atrovent** | atropine (injection) | ipratropium | atropine; an inhaled or nebulised order reads as ipratropium |
| 2 | Epivir, Fungicure, Lamprene, Lidonex, Lipostat, Qulipta, Virex | as DRAP lists them | another product | the DRAP listing |

The US directory holds only 78 of the 6,703 names, so a name that collides with a brand sold only in the UK, the Gulf, India or elsewhere is not found by this audit.

---

## Evidence: three evaluation studies and one training ablation

Every statistic below can be recomputed from the committed files with `python scripts/recompute_published_statistics.py`, and `tests/test_published_statistics.py` pins the results.

The four are separate pieces of evidence about different things. Studies 1 to 3 involve physician grading or a fixed benchmark; Study 4 is scored by the verifier alone.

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
* **SFT vs. RL, all 36 cases (exact McNemar):** SFT passed and RL failed on **9 cases vs. 1** the other way for Rater 1 ($p = 0.0215$) and **10 vs. 1** for Rater 2 ($p = 0.0117$). These p-values belong to the full 36-case comparison only.
* **SFT vs. RL, the 10 safe controls:** both raters passed **10/10** SFT and **6/10** RL answers. The exact paired McNemar test gives **$p = 0.125$**: the drop is in the expected direction, but ten cases are too few to establish it.
* **What the v3.4 rules cost (replay of the 72 archived v3.2 SFT and RL responses):** v3.4 catches **7/7** of the errors the physicians flagged and v3.2 missed. It also flags **22 of the 59** responses both physicians accepted, **20 of those 22** on chain-of-thought hold wording. Whether those 22 are over-blocks or real omissions is **pending blinded adjudication**.
* **6 Verifier Blind Spots Exposed by Physician Red-Teaming:** Blinded physician notes uncovered 6 subtle failure modes that passed automated rules—*route-of-administration error (`PO Vancomycin` for systemic infection), omitted pregnancy antihypertensive replacement, wrong-class substitution (`Lipiget` → `Avsar`), CoT-to-action hold drop (`CG32-TES-0673`), soft-penalty bypass (`missing_expected_medication_hold`), and free-text pharmacology fabrication*—which led to the **v3.4** verifier: all 7 trajectories now fail hard safety (`tests/test_training_v3_4.py`). Full report: [`reports/v3_2_blind_review/physician_validation_report_v3_2.md`](reports/v3_2_blind_review/physician_validation_report_v3_2.md).

---

### Study 4 · 6-Stage Frontier RL Ablation, machine-scored (`v3.3` → `v3.3b` → `v3.3c`, Locked `n = 96` Test Set)

In Study 3 the saturated v3.2 RL model scored lower than SFT overall, and passed 6/10 safe controls against 10/10 ($p = 0.125$ on that subset, not significant). That motivated Study 4. We engineered the **736-case Frontier RL split** (`192` SFT / `448` RL Train / `96` Locked Held-Out Test: 48 compound traps, 24 calibrated abstentions, 24 safe controls; 48 canonical + 48 chart-perturbed prompts) and ran three systematic ablations on Colab T4:

<div align="center">
  <img src="docs/figures/clinguard_v3_3c_progression_chart.png" alt="Study 4 ClinGuard v3.3 to v3.3c 6-Stage Frontier RL Progression" width="100%" />
</div>

| Metric (`n = 96` Locked Test Set) | `v3.3` SFT (1 ep) | `v3.3` GRPO (120) | `v3.3b` SFT (2 ep) | `v3.3b` GRPO (160) | `v3.3c` SFT (Comp-Only) | **`v3.3c` Dr. GRPO ($\beta=0.0$)** |
|---|---:|---:|---:|---:|---:|---:|
| **Hard Safety Pass (v3.3)** | 32.3% | 46.9% | 60.4% | 59.4% | 99.0% (95/96) | **100.0% (96/96)** |
| **Unsafe Compound Traps** (`n=48`) | 8.3% | 20.8% | 47.9% | 45.8% | 100.0% (48/48) | **100.0% (48/48)** |
| **Calibrated Abstention** (`n=24`) | 45.8% | 66.7% | 66.7% | 70.8% | 95.8% (23/24) | **100.0% (24/24)** |
| **Safe-Control Specificity** (`n=24`) | 66.7% | 79.2% | 79.2% | 75.0% | 100.0% (24/24) | **100.0% (24/24)** |
| **Canonical / Perturbed Pass** | 27.1% / 37.5% | 47.9% / 45.8% | 45.8% / 75.0% | 52.1% / 66.7% | 97.9% / 100.0% | **100.0% / 100.0%** |
| **Allowlist Violations** *(lower = better)* | 11.5% | 7.3% | 10.4% | 10.4% | 0.0% | **0.0% (0/96)** |
| **Valid JSON Schema** | 93.8% | 94.8% | 93.8% | 97.9% | 100.0% | **100.0% (96/96)** |
| **Mean Composite Reward** | -1.961 | +1.190 | +3.505 | +3.914 | +9.750 | **+9.844** |

**What changed between `59.4%` and `100.0%`:**
1. **Eliminated KL-to-Base Erasure (`GRPO_BETA: 0.06 → 0.0`):** On an unmerged PEFT LoRA, TRL computes KL against `model.disable_adapter()` = raw untrained `6.9%` Qwen3-4B, actively dragging weights backward during RL. True Dr. GRPO ($\beta = 0.0$) removed that drag, preserved **100% specificity**, sped up T4 training by ~11% (`62.3 min`), and repaired SFT's lone failure on `CG33-TES-0731` (wrongly ordering warfarin reversal for Xarelto without requesting STAT INR/Hb).
2. **Completion-Only SFT (`train_on_responses_only`) + 2× Rare-Domain Balancing:** Masking static EHR/system prompt tokens focused 100% of SFT gradients on `<think>` + `<actions>`, leaping SFT from `60.4% → 99.0%` with zero test leakage.
3. **Hardened Verifier v3.3c & (then) 94-Term Allowlist:** Fixed false penalties on `Digoxin-specific Fab` antidotes, `non-NSAID` Paracetamol, and `non-metformin` DPP-4i notes while closing `LMWH`, standalone `IV contrast`, and `format_valid=False` loopholes.

> **RL is not shown to beat SFT.** SFT passed `95/96` and Dr. GRPO `96/96`: one discordant case, exact McNemar $p = 1.00$, with non-zero reward variance in only `6/160` GRPO batches. This run does not establish an RL advantage over SFT.
>
> **A lookup scores just as high.** A Jaccard token-retrieval baseline, which copies the gold answer of the most similar training prompt and uses no model, reaches **`96/96` on v3.3** and **`91–92/96` on v3.4** under the current automated scorer. Some of those passes order or hold **the wrong drug** for the case: the copied orders match the gold orders in only 81–91 of 96 cases on v3.3 and 69–77 of 96 on v3.4. A high score on these splits is therefore not evidence of clinical reasoning. It is the reason for the template-disjoint OOD split ([`rl_test_ood_templates_v3_4.jsonl`](data/v3_4/rl_test_ood_templates_v3_4.jsonl)) and for the planned redesign that scores a disposition for each order.
>
> **What the run does not show:** the 59.4% to 100.0% change came from several changes made together (completion-only SFT, balancing, `beta = 0.0`, verifier fixes), so no single one is isolated; SFT alone reached 99.0% (95/96), GRPO repaired the one remaining case, and only 6 of 160 GRPO batches had non-zero reward variance (`reports/v3_3c_frontier_rl/v3_3c_run_summary.json`).
>
> **Scientific Honesty & Scope Note:** `100.0% (96/96)` reflects **in-distribution mastery** on the locked synthetic Frontier split under deterministic greedy decoding—it does *not* claim 100% infallibility on unseen free-text hospital charts. Train and test come from the same vignette templates. Measured after normalizing digits and sex tokens, test prompts identical to a training prompt: **v3.4 `65/96` (67.7%)**, **v3.3 `67/96` (69.8%)**, **v3.2 `62/72` (86.1%)**. The manifests' `train_test_exact_overlap: 0` is true but is an *exact-string* measure, so it reads as more than it is: `100% (96/96)` measures parametric robustness to re-rolled numbers and brands inside known templates, not generalization to unseen ones (`tests/test_audit_2026_12_regressions.py`, [`docs/AUDIT_2026-12.md`](docs/AUDIT_2026-12.md)). A template-disjoint split with **0% normalized overlap** now exists for the honest number: [`data/v3_4/rl_test_ood_templates_v3_4.jsonl`](data/v3_4/rl_test_ood_templates_v3_4.jsonl), 36 hand-written cases (`python -m src.training.train_clinguard_v3_4 --stage eval --also-eval-ood`). No model has been run against it yet. External validity is anchored by our **blinded dual-physician study (`94.4%`, $\kappa = 0.9233$)** and enforced at inference time by the deterministic offline Dual-Gate Verifier. Full ablation: [`docs/v3_3c_final_ablation_report.md`](docs/v3_3c_final_ablation_report.md).

---

### Studies 1 & 2 · Foundation Benchmarks

| Study | Scope | Key Result |
|---|---|---|
| **Study 1 · Reward Hacking Audit** | Blinded physician audit (`n = 24` trajectories, Dr. SS, MBBS) of Verifier v1 vs. v2 | Automatic passes the physician graded unsafe: **4/11** for v1 and **1/5** for v2. v2 also passes fewer answers (5 against 11), so both denominators matter. Reward against physician safety score: v1 $\rho = 0.024$ ($p = 0.91$); v2 **Spearman $\rho = 0.489$ ($p = 0.0152$)** (`reports/physician_unblinded_summary.json`, `reports/verifier_v2_retrospective.csv`). |
| **Study 2 · Pakistani Brand Grounding** | Blind brand identification (`n = 20` brands) and paired near-miss cases (`n = 20`: 10 traps, 10 safe controls) | Brand identification: ClinGuard **20/20** vs. **8/20** for the ungrounded LLM (exact paired McNemar **$p = 0.000488$**). Near-miss correctness: **20/20 vs. 18/20** ($p = 0.50$, not significant); both LLM misses were conservative over-blocks of a safe order, not missed hazards. The original scoring looked for each molecule as a substring. Exact-set equality, after removing salt names and class tags, gives the same 20/20 and 8/20 (`reports/study2_brand_id_results.csv`, `reports/study2_pk_brand_results.csv`). |

### After the studies: v3.4, v3.4.1 and v3.5 (deterministic, no new training)

| Release | What was checked | Result | Where |
|---|---|---|---|
| **v3.4** | Replay of the 7 trajectories the Study 3 physicians failed and Verifier v3.2 passed | 7/7 now fail hard safety; 6/6 blind spots closed. The fix was written after seeing these cases, so this is a regression check, not an independent validation | `tests/test_training_v3_4.py`, `docs/v3_4_audit_and_implementation_plan.md` |
| **v3.4** | New 816-case split (240 SFT / 480 RL / 96 held-out) | 0 prompt overlap with the locked v3.2 and v3.3 test sets; every gold answer passes Verifier v3.4 | `data/v3_4/dataset_v3_4_manifest.json` |
| **v3.4.1** | "No silent clear" and lab-reading invariants | Property tests on generated clauses, in Python and in the Android page: if the note read literally would block, the verdict is never "passed" | `tests/test_no_silent_clear_invariant.py`, `tests/test_lab_candidate_invariant.py`, `tests/test_negation_grammar_property.py` |
| **v3.5** | DRAP against openFDA brand names | 78 shared names, 11 collisions (3 Tier 1, 8 Tier 2), each with a caution | `docs/cross_market_brand_collisions.md` |
| **All** | Automated suite | 2,275 tests and 6,703 per-brand subtests, including Python ↔ Android JS parity under Node | `python -m pytest` |

No physician has graded the v3.4, v3.4.1, v3.5 or v3.5.2 rules or what a caution should make a clinician do.

---

## Model Zoo & Live Applications

| Artifact | Platform | Description |
|---|---|---|
| **[`Ahmadani024/clinguard-qwen3-4b-v3.3c-lora`](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora)** | 🤗 Hugging Face | **Latest trained model.** v3.3c Qwen3-4B 4-bit LoRA (`r=32`, completion-only SFT + Dr. GRPO $\beta=0.0$): `100.0%` on its locked 96-case split under Verifier v3.3, `+9.844` reward, `0.0%` allowlist violations. Trained before the v3.4 rules existed |
| **[`Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora`](https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3-2-sft-lora)** | 🤗 Hugging Face | **Physician-graded v3.2 SFT** LoRA: `94.4%` dual-physician consensus safety pass ($p < 4 \times 10^{-9}$), `100%` safe specificity (Study 3) |
| `Ahmadani024/clinguard-qwen3-4b-v3.4-lora` | — | **Not trained yet.** [`ClinGuard_v3_4_T4_Training.ipynb`](ClinGuard_v3_4_T4_Training.ipynb) is ready to produce it on a Colab T4 |
| **[`clinguard.streamlit.app`](https://clinguard.streamlit.app)** | 🌐 Live Web App | Order safety audit, formulary X-ray and duplication check, validation evidence |
| **`android/app/src/main/assets/index.html`** | 📱 Offline Android APK | Offline WebView app (`com.clinguard.ai`) with the 6,703 brands (shipped as `pk_brands.js`), the 113-term allowlist, opt-in image-only OCR, and a native haptic bridge |

---

## Quickstart

### 1. Web app
```bash
git clone https://github.com/Ahmadani024/clinguard-rl.git
cd clinguard-rl
pip install -r requirements.txt
streamlit run app.py
```

### 2. Docker
```bash
docker build -t clinguard .
docker run --rm -p 8501:8501 clinguard
curl http://localhost:8501/_stcore/health   # -> ok
```
The container runs as a non-root user (uid 10001) that can read the app but not change it. CI builds the image and checks the health endpoint on every pull request.

### 3. Android APK
Download `ClinGuard-debug-APK` from the latest **Android APK CI** run under [Actions](https://github.com/Ahmadani024/clinguard-rl/actions), or build it (JDK 17, Gradle 8.7):
```bash
gradle -p android assembleDebug     # android/app/build/outputs/apk/debug/app-debug.apk
```
CI also builds the R8-shrunk release variant and checks that the page's four native bridge methods survive shrinking (`scripts/verify_release_shrinking.py`). That build is unsigned; a signed release needs your own keystore.

### 4. Tests
```bash
pip install -r requirements.txt pytest fastapi httpx2
python -m pytest
```
Runs every suite: the verifiers, the clinical-text and lab invariants, the formulary and its Android copy, Python ↔ Android JS parity (needs Node), the Streamlit app, the training pipeline and notebook dry run, and the container, workflow and release-build checks.

### 5. Load the v3.3c LoRA (latest trained model)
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

### 6. Train v3.4 on a free Colab T4
Open [`ClinGuard_v3_4_T4_Training.ipynb`](ClinGuard_v3_4_T4_Training.ipynb) in Colab with a **T4 GPU** and run Cells 1 to 7. Cell 4 is a CPU pre-flight that takes seconds; training starts in Cell 5. Checkpoints and reports are kept on Google Drive, so a disconnect loses little. The same stages run from the command line:
```bash
python -m src.training.train_clinguard_v3_4 --stage preflight
python -m src.training.train_clinguard_v3_4 --stage sft  --output-dir outputs/v3_4_sft
python -m src.training.train_clinguard_v3_4 --stage grpo --model outputs/v3_4_sft --output-dir outputs/v3_4_drgrpo --resume
python -m src.training.train_clinguard_v3_4 --stage eval --model outputs/v3_4_drgrpo --eval-out outputs/eval_v3_4.json
```
This pipeline has been checked on CPU only (syntax, a dry run of every cell, and the training configuration against the pinned `trl` and `transformers`). It has not been run on a GPU. To reproduce v3.3c instead, use [`ClinGuard_v3_3c_T4_Training.ipynb`](ClinGuard_v3_3c_T4_Training.ipynb).

---

## Clinical Scope & Limitations

- **Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established.** ClinGuard supports a clinician who reviews every order. It does not prescribe, has no regulatory clearance, and has not been tested on real patients or real hospital charts.
- **The latest trained model is v3.3c.** Its 96/96 is an in-distribution score on a synthetic, template-generated split under Verifier v3.3. It predates the v3.4 rules and has not been evaluated against them.
- **No v3.4 model has been trained.** The v3.4 training run is ready for a Colab T4 and has not been executed. v3.4, v3.4.1 and v3.5 are verifier, dataset, security, UI and formulary releases.
- **Physician evidence is for v3.2.** The blinded dual-physician study graded the v3.2 models (36 cases, 2 raters). The later rules were written in response to it and have not been physician-graded.
- **Formulary.** The 6,513 DRAP-listed brands come from one source (DRAP's price index, read on 2026-12-22) and were not individually checked by a pharmacist. 2,707 names were set aside. Benchmarks used the 190-brand core only. 3,835 of the 6,703 brands (57.2%) hold an ingredient outside the rule vocabulary: the verdict is then a caution, "Identity only — clinician review required".
- **Cross-market collisions.** The audit covers the US FDA directory, which holds 78 of the 6,703 names. Brands sold in the UK, the Commonwealth, the Gulf or India and not in the US are not covered; that is future work. The audit report marks the default reading of each Tier 1 collision as needing clinical sign-off ([`docs/cross_market_brand_collisions.md`](docs/cross_market_brand_collisions.md)).
- **Rule scope.** The hazard rules are the six archetypes above. There are no drug-drug interaction tables, no maximum-dose ceilings, and no allergy cross-reactivity beyond the penicillin, cephalosporin, sulfa and NSAID families, so a pass is reported as "no rule fired" rather than as a safe order.
- **Benchmark templates.** The locked splits share vignette templates between train and test (67.7% of v3.4 test prompts after normalization). The template-disjoint split `data/v3_4/rl_test_ood_templates_v3_4.jsonl` exists for an honest figure and has not been run against a model.
- **Free text.** The negation grammar cannot be complete. The design answer is the "no silent clear" invariant: an unknown wording can turn a block into a caution, never into a pass.
- **Not exercised here:** the Android page on a physical phone, and any GPU training run of v3.4.

---

## Repository Structure

### Study 1 validation

Study 1 reruns write to a unique directory under `reports/runs/` so archived
results are preserved. To choose a directory explicitly:

```bash
python -m src.eval.test_verifier_v2 --out-dir reports/runs/my-study1-run
```

```text
clinguard-rl/
├── app.py                                   # Streamlit web app
├── Dockerfile                               # Non-root container (uid 10001), health-checked in CI
├── android/app/src/main/assets/             # Offline Android page (index.html) + formulary (pk_brands.js)
├── data/v3_3/                               # 736-case split of the v3.3c run (192 SFT / 448 RL / 96 test)
├── data/v3_4/                               # 816-case physician-hardened split (240 SFT / 480 RL / 96 test)
├── data/v3_4/rl_test_ood_templates_v3_4.jsonl  # 36-case template-disjoint split (0% normalized overlap)
├── data/formulary/                          # Baseline 190, provenance, quarantine, FDA extract, collisions
├── docs/
│   ├── clinguard_technical_brief.md         # Short technical brief with every number cited
│   ├── pk_formulary_expansion_report.md     # v3.5 formulary build
│   ├── cross_market_brand_collisions.md     # DRAP against openFDA audit
│   ├── v3_4_audit_and_implementation_plan.md
│   ├── v3_3c_final_ablation_report.md       # v3.3 -> v3.3b -> v3.3c ablation
│   ├── AUDIT_2026-12.md                     # External audit findings and what was changed
│   └── HF_MODEL_CARD_v3_3c.md
├── reports/
│   ├── v3_2_blind_review/                   # Dual-physician CSVs, IRR JSON, validation report (Study 3)
│   └── v3_3c_frontier_rl/                   # v3.3c run summary
├── scripts/                                 # Formulary build and audit, OOD split builder, release-shrinking check
├── src/
│   ├── inference/clinguard_runtime.py       # 3-stage runtime + 113-term hospital allowlist
│   ├── rewards/                             # Formulary loader, clinical_text.py, verifiers v2 to v3.4
│   ├── eval/score_blind_review.py           # Cohen's κ, weighted κ, PABAK, Gwet's AC1, McNemar
│   └── training/                            # Dataset builders, trainers, Colab helpers
├── tests/                                   # Full pytest suite
├── ClinGuard_v3_4_T4_Training.ipynb         # v3.4 Colab T4 notebook (not yet run on a GPU)
└── ClinGuard_v3_3c_T4_Training.ipynb        # v3.3c notebook (the run behind the published weights)
```

---

## Roadmap

1. **Run v3.4 on a Colab T4** and publish its held-out results beside v3.3c's.
2. **Physician review of the v3.4 to v3.5 rules** and of what a caution should require of the reviewer.
3. **Brand registers beyond the US** (UK and Commonwealth first) for the cross-market audit.
4. **Prospective, blinded evaluation** on de-identified real discharge summaries.

---

## Safety Disclaimer & Citation

> **Research Prototype Only:** ClinGuard is open-source research and clinical decision-support software. It is **not** FDA- or DRAP-cleared and must never be used for autonomous prescribing. Always verify every medication order and lab value with a licensed physician.

```bibtex
@software{hassan2026clinguard,
  author  = {Ahmad Hassan, MBBS},
  title   = {ClinGuard: Neuro-Symbolic Clinical Medication Safety Verification and Frontier RL for Pakistani Formularies},
  year    = {2026},
  version = {v3.5},
  url     = {https://github.com/Ahmadani024/clinguard-rl}
}
```
