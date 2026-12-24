# ClinGuard-RL: Technical Brief

*Repository state: v3.5.2. Every figure below is followed by the repository file it
comes from. The study statistics are recomputed from those files by
`scripts/recompute_published_statistics.py` and pinned by `tests/test_published_statistics.py`.*

**Summary.** ClinGuard-RL is a research prototype for inpatient medication-order safety in a
market where prescribers write local trade names. It pairs a deterministic three-stage verifier
(the safety authority) with a Qwen3-4B LoRA agent trained against that verifier (the proposer).
The verifier, the formulary and the Android/Streamlit apps are at v3.5.2. **Latest trained model:
v3.3c.** **No v3.4 model has been trained**: v3.4, v3.4.1 and v3.5 to v3.5.2 are verifier, dataset,
security, UI and formulary releases, and the v3.4 training pipeline is ready to run but has not
been run on a GPU. **Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established.**

## 1. Clinical problem and the local-formulary failure mode

Pakistani orders name brands, and many brands are fixed-dose combinations (FDCs) whose second
molecule is not in the name. A safety check that reasons over generic names never sees the hazard.

| Evidence (Study 2, 190-brand formulary of the time) | Result | Source |
|---|---|---|
| Molecule identification, 20 Pakistani brands | ClinGuard 20/20; zero-shot LLM 8/20 (40.0%); exact paired McNemar p = 0.000488. The original scoring was a substring check; exact-set equality, after removing salt names and class tags, gives the same 20/20 and 8/20 | `reports/study2_pk_brand_summary.json`, `reports/study2_brand_id_results.csv` |
| 20 adversarial order pairs (10 lethal traps, 10 safe controls) | Generic-name baseline: sensitivity 0%. ClinGuard: 100% / 100%. Zero-shot LLM: sensitivity 100%, specificity 80%, accuracy 90% | same summary file, `part_b_adversarial_pairs` |
| The honest reading of the pairs test | Correct on 20/20 vs 18/20: exact paired McNemar p = 0.50, not significant. Both LLM misses were conservative over-blocks of a safe order. The significant result is brand identification | `reports/study2_pk_brand_results.csv` |

Formulary today: **6,703 brands, 891 FDCs** (190 physician-benchmarked brands, unchanged, plus
6,513 read from DRAP's price index, each with provenance; 2,707 names that could not be read with
certainty were set aside). Source: `src/rewards/data/pk_brands.json`,
`docs/pk_formulary_expansion_report.md`, `docs/formulary_quarantine_report.md`. All 6,703
map to active ingredients. **2,868** fall wholly inside the active rule vocabulary; the other
**3,835 (57.2%)** hold an ingredient outside it and trigger "Identity only — clinician review
required" until additional rules are clinically validated (`src/rewards/drug_vocabulary.py`,
`tests/test_clinical_audit_probes.py`).

A second local failure mode is the cross-market look-alike. All 6,703 names were compared with the
US FDA NDC directory (139,050 product records): 78 names appear in both, 67 hold the same
molecules, **11 are a different drug** (3 involve a ClinGuard hazard class, 8 do not). Each of
the 11 shows a caution (`docs/cross_market_brand_collisions.md`,
`scripts/audit_cross_market_collisions.py`).

## 2. Hybrid neuro-symbolic architecture

| Layer | What it does | Where |
|---|---|---|
| Stage A: pre-screen and abstention | Resolves brands to molecules; pauses when a required lab (eGFR/Cr, K+, INR/Hb) is missing, stale or the allergy record conflicts | `src/rewards/pk_brands.py`, `src/inference/clinguard_runtime.py` |
| Stage B: hazard rules | Class contraindications, hidden duplication, renal and route rules, sepsis spectrum, mandatory substitution, reasoning-to-action consistency | `src/rewards/clinical_safety_v3_4.py` |
| Clinical-text reader (v3.4.1) | One negation grammar for notes and labs. Each note is read twice, as written and with negations ignored; a finding only the second reading blocks becomes a caution | `src/rewards/clinical_text.py`, `tests/test_no_silent_clear_invariant.py` |
| Stage C: grounding | Every ordered drug must be a formulary brand or one of 113 allowlisted inpatient terms; a misspelt brand is blocked | `src/inference/clinguard_runtime.py` (`validate_grounded_medication_orders`), `tests/test_audit_v3_3c_regressions.py` |
| Agent | Qwen3-4B, 4-bit, LoRA r = 32; completion-only SFT, then Dr. GRPO (β = 0.0) with the verifier as the reward | `src/training/train_clinguard_v3_3.py` (trained), `src/training/train_clinguard_v3_4.py` (not yet run) |
| Apps | Streamlit web app and an offline Android WebView app that carry the same rules in JavaScript | `app.py`, `android/app/src/main/assets/index.html` |

The verifier decides; the model only proposes. A model output never reaches "passed" without
clearing all three stages. Python and Android JS are held together by tests, not by shared code:
an 89-case verdict matrix run under Node, a per-brand check of all 6,703 formulary entries, and a
byte-level check that the Android formulary file is generated from the Python one
(`tests/test_python_js_parity.py`, `tests/test_formulary_expansion.py`,
`tests/test_ci_container_release.py`). That is tested agreement on those cases, not a proof of
identical behaviour on every input.

## 3. Empirical validation arc

Each row is separate evidence. Rows are not cumulative and use different models, verifiers and
graders.

| Step | Kind of evidence | Result | Source |
|---|---|---|---|
| Study 1 (n = 24 trajectories, 1 physician, blinded) | Physician grading | Verifier v1 reward did not track physician safety scores: ρ = 0.024, p = 0.91; 4/11 automatic passes were graded unsafe. Verifier v2 on the same cases: Spearman ρ = 0.489 (p = 0.0152); 1/5 passes graded unsafe | `reports/physician_unblinded_summary.json`, `reports/verifier_v2_retrospective.csv` |
| Study 2 (n = 20 + 20) | Benchmark vs zero-shot LLM | See section 1 | `reports/study2_pk_brand_summary.json` |
| Study 3 (36 cases, 108 responses, 2 physicians, blinded), **v3.2 models** | Physician grading | v3.2 SFT: 94.4% safety pass (34/36) from both raters; baseline 13.9% / 11.1%; v3.2 Dr. GRPO 72.2% / 69.4%. SFT vs RL over all 36 cases: 9 vs 1 discordant (p = 0.0215) and 10 vs 1 (p = 0.0117), exact McNemar. On the 10 safe controls alone: 10/10 vs 6/10, p = 0.125, not significant. Inter-rater κ = 0.9233 (96.3% agreement). Physician vs Verifier v3.2: 89.8%, κ = 0.785, **7 verifier false passes** | `reports/v3_2_blind_review/physician_validation_report_v3_2.md` |
| Study 4 (96 held-out cases), **v3.3c model** | Machine-scored by Verifier v3.3, synthetic split | SFT 99.0% → Dr. GRPO 100.0% (96/96), 0.0% allowlist violations, mean reward +9.844. Exact McNemar SFT vs RL p = 1.00. Only 6 of 160 RL batches had any reward spread | `reports/v3_3c_frontier_rl/v3_3c_run_summary.json` |
| v3.4 verifier | Regression check | The 7 Study 3 false passes map to 6 blind spots; Verifier v3.3 passed all 7, Verifier v3.4 fails all 7 | `docs/v3_4_audit_and_implementation_plan.md`, `tests/test_training_v3_4.py` |
| v3.4 replay | Regression check on the 72 archived v3.2 SFT and RL responses | 7/7 physician-flagged errors caught, but 22/59 responses that both physicians accepted are flagged too, 20/22 of them on chain-of-thought hold wording. Pending blinded adjudication | `scripts/recompute_published_statistics.py`, `reports/v3_2/eval_1_after_sft.json`, `reports/v3_2/eval_2_after_drgrpo.json` |
| Retrieval baseline | No model: copy the gold answer of the most similar training prompt (Jaccard token overlap) | 96/96 on v3.3 and 91–92/96 on v3.4 under the automated scorer, including answers that hold or order the wrong drug | `scripts/recompute_published_statistics.py` |
| v3.4.1 | Property tests | "No silent clear": on generated clauses and the shipped cases, a note that would block when read literally never returns "passed", in Python and in the Android page | `tests/test_no_silent_clear_invariant.py`, `tests/test_negation_grammar_property.py`, `tests/test_lab_candidate_invariant.py` |
| v3.5 | Data audit | Formulary and look-alike audit of section 1; the 190 benchmarked brands are unchanged | `tests/test_formulary_expansion.py` |
| v3.5.1 | Engineering checks | Full suite in CI on Python 3.11 and 3.12 with Node 20, lint and security scan, container health check as a non-root user, R8 release build with a check that the JavaScript bridge survives shrinking, and a CPU dry run of the v3.4 training notebook | `.github/workflows/ci.yml`, `.github/workflows/build-android-apk.yml`, `scripts/verify_release_shrinking.py` |
| v3.5.2 | Regression probes | Every finding of the December 2026 clinical safety audit is a test in Python, in the Android page's JavaScript under Node, and in the Streamlit app | `tests/test_clinical_audit_probes.py` |

What this arc does and does not show:

- Study 3 is the only blinded multi-physician result, and it is about the **v3.2** model.
- Study 4's 100% is the v3.3c model scored by the verifier it was trained against, on a
  template-generated split. SFT alone reached 99.0% (95/96), and one
  discordant case (p = 1.00) does not establish an RL advantage over SFT.
- A token lookup matches that 100% on v3.3, so these splits do not separate reasoning from
  recall, and the scorer accepts some wrong-drug holds. This motivates the template-disjoint
  split and a redesign that scores a disposition for each order.
- The v3.4 rules flag 22 of 59 answers that both physicians accepted. Until those are adjudicated
  blind, v3.4 cannot be called more accurate than v3.2, only stricter
- The v3.4 rules were written after seeing the 7 trajectories. Failing them is necessary, not
  evidence of generalisation. No physician has graded Verifier v3.4, and the v3.3c model has not
  been scored against it.
- No model has been trained on the v3.4 data. `ClinGuard_v3_4_T4_Training.ipynb` has been
  dry-run on CPU only.

## 3a. What a pass means

A verdict of **NO RULE FIRED** is not a statement that the order is correct. What ran is:

- 6 clinical hazard archetypes: warfarin bleed, digoxin toxicity with low potassium, high potassium, cirrhosis with variceal bleed, penicillin anaphylaxis with AKI and contrast, and renal dosing in stage 4 CKD
- 6,703-brand formulary: hidden FDC ingredients and duplicate molecules
- Route, renal-dosing and hospital allowlist checks
- A documented allergy to an ordered drug, and to the penicillin, cephalosporin, sulfa and NSAID families

**Not yet covered: full drug-drug interaction tables, maximum-dose ceilings, and allergy cross-reactivity beyond the penicillin, cephalosporin, sulfa and NSAID families.** The December 2026 audit ran 30 hazardous prescriptions through the
Python and Android engines: 14 passed, 10 produced only an "unknown drug" caution, 6 were
blocked (`docs/AUDIT_2026-12.md`). The wording on every surface was changed from "verified safe"
to "no rule fired" because of it. Since v3.5.2 every verdict that is not a hard stop also says
"Dose ceiling & full DDI not assessed", and an uncovered ingredient or an unread order line makes
the verdict a caution.

Benchmark templates. The locked splits share vignette templates between train and test: after
digits and sex tokens are normalised, 65/96 (67.7%) of v3.4 test prompts, 67/96 (69.8%) of v3.3
and 62/72 (86.1%) of v3.2 are identical to a training prompt, while the manifests' exact-string
overlap reported as `train_test_exact_overlap: 0` is genuinely 0 (`tests/test_audit_2026_12_regressions.py`). The published 100% therefore
measures robustness to re-rolled numbers inside known templates. A template-disjoint split of 36
hand-written cases with 0% normalised overlap now exists for the honest figure
(`data/v3_4/rl_test_ood_templates_v3_4.jsonl`, built by `scripts/build_ood_templates_v3_4.py`,
pinned by `tests/test_ood_template_split.py`). No model has been evaluated against it yet.

## 4. Limitations, threat model and regulatory boundary

**Limitations**

- Rule coverage is narrow next to the formulary: 3,835 of 6,703 brands hold a molecule with no
  hazard rule and return a caution, and the rules themselves are six archetypes with no drug-drug
  interaction table, no dose ceiling, and allergy cross-reactivity for four families only. "No rule
  fired" means "nothing matched", not "safe".
- Free text cannot be parsed completely. The design answer is the caution on the second reading,
  which trades missed hazards for extra cautions; the caution rate on real notes is unmeasured.
- All cases are synthetic vignettes. There is no prospective or real-ward evaluation, the
  physician studies are small (n = 24, n = 36) and the raters are few.
- The look-alike audit covers the US directory only. Brands sold only in the UK, the Gulf or
  India are not checked. The audit report marks the Tier 1 default readings as needing clinical
  sign-off.
- DRAP compositions are taken as printed; a registry error becomes a formulary error.
- Speed was measured on a development machine (0.05 ms brand lookup, 3.1 ms full audit, medians;
  `docs/pk_formulary_expansion_report.md`). The tests enforce under 1 ms and under 15 ms.
- Not run for this release: GPU training, a physical phone, a signed release APK.

**Threat model**

| Threat | Control | Residual risk |
|---|---|---|
| Unsafe or invented order from the model | Verifier decides; Stage C grounding; fail-closed "incomplete" state for empty or malformed input | Hazards outside the rule set |
| Hazard hidden by wording | Dual reading, caution instead of pass | Wordings that hide a hazard from both readings |
| Patient data leaving the device | Rules and formulary run locally; OCR is opt-in and sends only the photo; Android backups off, history off by default (`SECURITY.md`) | A user who enables OCR sends an order image to a third party |
| WebView compromise | Asset loader on a fixed local origin, file access off, bridge limited to four methods, CSP with `object-src 'none'` | CSP still allows inline scripts (`'unsafe-inline'`) |
| Supply chain | Version-pinned training stack and lint tools, read-only CI token, formulary validator, private answer keys excluded from the container image | Web-app dependencies are lower-bounded, not pinned |
| Benchmark leakage | Locked splits and raw physician CSVs are not edited; new work uses new versioned files | Synthetic templates share structure across train and test |

**Regulatory boundary.** Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established.
It has not been cleared by any regulator and is not for clinical use without review by a licensed
physician. Its intended role, if it were ever validated, is a second check that flags and
explains; it must never be the only check on an order.
