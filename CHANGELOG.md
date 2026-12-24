# Changelog

All notable changes to this project will be documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [3.5.2] - Unreleased (pre-submission audit fixes)

No locked split, physician file, formulary entry or trained model changes in this entry. All 2,284 locked reference verdicts are unchanged.

### Fixed: web app
- **Clear** and **Load OCR orders** no longer raise `StreamlitAPIException`: both run as widget callbacks. Clear empties the patient text, orders, quick flags, attached photo, OCR draft and verdict together.
- A line holding only `Hold` no longer crashes the page (`KeyError: 'cautions'`).
- The file uploader and camera do not exist until the visitor turns remote OCR on, beside the synthetic-images-only notice.

### Fixed: rules (Python and Android JS alike, checked under Node)
- **Lab comparators.** `eGFR <30`, `eGFR < 30`, `≤`, `>` and `≥` are read as bounds, and the `1.73` of `mL/min/1.73 m²` is never read as a result. Systolic pressure in `BP 80/46` is now read; it never was before.
- **Mixed lines.** `Hold X and start Y` is rejected whole, with the reason shown. Any unread line makes the verdict a caution, never `NO RULE FIRED`.
- **Duplicates** are found across the full generic vocabulary, with synonyms folded (Panadol + acetaminophen). Class tags no longer count as a shared molecule.
- **Documented allergies.** A documented reaction to an ordered drug is a hard stop (`banned_drug:documented_allergy_<molecule>`), as is one to its penicillin, cephalosporin, sulfa or NSAID family. Denied and family reactions are not.
- **Uncovered ingredients** give the caution `identity_only_unassessed:<molecule>`, by brand or by generic name, and no "safe" vibration on Android.
- **Priority** is hard stop, then missing data, then caution, then no rule fired. The exported note is built from the findings on the screen and says "Dose ceiling & full DDI not assessed" unless the verdict is a hard stop.
- The runtime returns `approved_with_cautions` when something is left to confirm. Class tags are not shown as ingredients (Augmentin is amoxicillin + clavulanate).

### Changed: evidence statements
- "Non-device CDS" is replaced by "Research prototype for synthetic cases; DRAP/FDA regulatory classification has not been established."
- Paired exact McNemar tests replace Fisher tests for Study 2. Study 1 states both denominators and one Spearman figure. Study 3's p-values are attributed to the full 36-case comparison, with p = 0.125 for the ten safe controls.
- Newly disclosed: v3.4 flags 22 of 59 answers both physicians accepted; a token-retrieval lookup scores 96/96 on v3.3 and 91–92/96 on v3.4; and SFT 95/96 against Dr. GRPO 96/96 (p = 1.00) shows no RL advantage.
- 3,835 of the 6,703 brands (57.2%) hold an ingredient outside the rule vocabulary.

### Added
- `scripts/recompute_published_statistics.py` recomputes every study figure from committed files; `tests/test_published_statistics.py` pins them.
- `tests/test_healthacon_audit_probes.py`: each audit finding as a test in Python, Android JS and Streamlit.
- `.gitattributes`, slash- and line-ending-safe comparisons, and a Windows job in CI.

## [3.5.1] - 2026-12-25

### Security & Privacy
- The shared free-tier `GEMINI_API_KEY` stays open to visitors by the owner's decision (no passcode gate). Instead, a privacy notice beside the Scan Rx control on both surfaces says the demo must never be given real patient photos or PHI, and that free-tier uploads may be reviewed by Google.
- CI workflows declare least-privilege `permissions`; the release workflow passes the `workflow_dispatch` tag via `env` (no shell interpolation in the keystore-bearing job) and pins `action-gh-release` to a commit SHA.

### Added
- `src/rewards/rule_scope.py`: one source for the pass-state wording, the list of checks that ran, what is not covered, the photo-privacy notice and the measured template-overlap note. Python, Streamlit and the Android page read the same words (`tests/test_rule_scope.py`).
- `data/v3_4/rl_test_ood_templates_v3_4.jsonl`: a template-disjoint held-out split of 36 hand-written cases with **0% digit/sex-normalized overlap** against `sft_warmstart_v3_4.jsonl` and `rl_train_v3_4.jsonl`, built by `scripts/build_ood_templates_v3_4.py` and pinned by `tests/test_ood_template_split.py`. Every gold answer passes Verifier v3.4. No model has been evaluated against it yet. The locked splits are untouched.
- Optional out-of-distribution reporting: `--ood-test-data` / `--also-eval-ood` in `src/training/train_clinguard_v3_4.py` and an OOD pass in `ClinGuard_v3_4_T4_Training.ipynb` cell 7.
- `tests/test_audit_fixes_runtime_and_fhir.py`: every `verifier_version` runs (the `v3_2` path used to raise `UnboundLocalError`), and FHIR orders with a blank drug or modality are rejected.

### Changed
- The pass state is now **`NO RULE FIRED`** ("No matched contraindication in ClinGuard's current rule scope — verify clinically") instead of "CLEAR / Orders verified safe". The verdict card, the Android page and the exported note enumerate the checks that ran (6 hazard archetypes, the full-formulary FDC and duplicate resolution, route/renal/allowlist) and say plainly that full drug-drug interaction tables, maximum-dose ceilings and non-penicillin allergy classes are not covered. README and the technical brief carry the same statement.
- Scientific honesty note extended on every surface (README, technical brief, Streamlit `Validation` tab, Android `Evidence` drawer) with the measured normalized template overlap — v3.4 65/96 (67.7%), v3.3 67/96 (69.8%), v3.2 62/72 (86.1%) — beside the manifests' exact-string `train_test_exact_overlap: 0`.
- Brand resolution: `onset`, `hart`, `celsius` and `perl` need a formulation or dose cue, and five brand names that are also people's names are ignored after a title (Python and Android JS alike). All 6,703 brands were checked against an English dictionary and a word-frequency list for the same collision.
- Version metadata aligned to `3.5.1` (`pyproject.toml`, `SECURITY.md`, `android/app/build.gradle`, the release workflow default tag); licence declared MIT everywhere, including the Hugging Face model card.

### Fixed (December 2026 external audit — see `docs/AUDIT_2026-12.md`)
- Verifier: parentheticals that dose or continue a drug are no longer stripped by the sanitizer (closed a reward-hack path that smuggled banned orders, Python + Android JS); "Onset"/"Hart" only resolve as brands with a formulation cue (Python + Android JS); the FDC de-escalation amnesty is scoped to the contradicted drug, with an explicit exemption for same-drug route corrections; a bare "not" near a stale-lab citation no longer exempts it.
- Study 1 retrospective reuses the shared `<actions>` parser (code fences, case-insensitivity, validation) and errors on missing outputs instead of grading them as passes; the duplicated v2 scoring core is extracted into `_score_order_conflicts`.
- FHIR grader expands Pakistani trade brands before forbidden-order matching; FHIR eval reruns write to `reports/runs/<timestamp>/`; dataset builders require `--force` to overwrite existing splits; the v3.2 held-out eval is seeded.
- The raw-split disjointness test compares prompt text and skips loudly when data is absent; a new test pins the measured train/test near-duplicate rate (v3.4: 65/96 after digit/sex normalization), now also documented in the README honesty note.
- `run_clinguard_guardrail(verifier_version="v3_2")` raised `UnboundLocalError`; the v3 parser now imports the v3.3 scorer it uses.
- FHIR sandbox order models reject empty or whitespace-only drug names and imaging modalities (`Field(min_length=1)` with whitespace stripping).
- All naive `datetime.now()` calls are timezone-aware (ruff DTZ005); `reports/blind_key_DO_NOT_OPEN.json` is untracked and ignored along with `*.egg-info/`; stray control bytes and broken LaTeX escapes removed from the ablation report; hardcoded "190 brands" interface strings read the formulary counts.
- Corrupt image uploads show an error instead of a traceback; removed the unused v1 dataset builder and dead `PK_BRAND_MAP`; untracked `clinguard.egg-info`.
- Write Study 1 retrospective reruns to unique directories under `reports/runs/`, add `--out-dir`, and refuse to overwrite published or existing results.

## [Unreleased] - v3.5.1 (training pipeline, verification, documentation)

No verifier rule, formulary entry, locked split or physician file changes in this entry. No model was trained: v3.3c is still the latest trained model.

### Added
- `ClinGuard_v3_4_T4_Training.ipynb`: an 8-cell Colab T4 notebook for the v3.4 run (setup and Drive checkpoints, pinned installs, Hugging Face sign-in, CPU pre-flight, SFT, Dr. GRPO, held-out evaluation, optional Hub upload that is off by default). Each stage runs `src/training/train_clinguard_v3_4.py` as a subprocess. It has been dry-run on CPU only.
- `src/training/colab_v3_4.py` (notebook helpers) and a `--stage preflight` check in the trainer: split row counts, formulary size, the 7 physician-flagged Study 3 trajectories, gold rows and the training configuration, with no GPU.
- `scripts/verify_release_shrinking.py`: reads the R8 mapping and the release APK and fails if a JavaScript bridge method the page calls was renamed or removed, or if the packaged page or formulary differs from the repository.
- `docs/clinguard_technical_brief.md`.
- `tests/test_ci_container_release.py`, `tests/test_evidence_surfaces.py`, and new cases in `tests/test_training_v3_4.py`.

### Changed
- `src/training/train_clinguard_v3_4.py` brought level with the v3.3c recipe: SFT at its own learning rate (`--sft-lr 1.5e-4`; it previously reused the RL rate), minority-domain balancing (240 → 375 rows), completion-only SFT that stops if the response mask is missing (`--allow-full-sequence-sft` to override), Dr. GRPO with `beta 0.0` at `5e-6`, greedy evaluation, resumable stages, per-step progress. Configuration arguments are adapted to the pinned `transformers 5.18.0` / `trl 1.15.0`, which reject two arguments the earlier script passed. The evaluation summary adds caution and negated-finding rates and a per-blind-spot breakdown. `train_clinguard_v3.py` is untouched.
- `requirements-train.txt` pins `unsloth` and `unsloth_zoo` and is the single source for the notebook's install steps.
- CI (`ci.yml`): the full test suite on Python 3.11 and 3.12 with Node 20 and warnings shown, `ruff` and `bandit` at pinned versions, the trainer pre-flight, and a container job that builds the image and checks `/_stcore/health`, the non-root user, a read-only application directory and the formulary inside the image. The token is read-only.
- Android CI (`build-android-apk.yml`): also runs on pull requests that touch `android/`, builds the R8-shrunk release APK after the debug one and runs the bridge check.
- `Dockerfile`: application files owned by root and read-only to the `clinguard` user (uid 10001), Streamlit config and figures copied in, usage statistics off, `HOME` set. `.dockerignore` keeps tests, datasets, notebooks and the blind answer keys out of the image.
- Evidence screens only (Streamlit `Validation` tab and `Evidence & Info` popover, Android `Evidence` drawer): v3.4.1 and v3.5 added, counts read from the data, each study labelled with the model and grader it is about, and the Stage C description corrected (an exact formulary brand clears the grounding check). The order-checking screens are unchanged.
- README rewritten from the repository's own reports. Corrected: the allowlist has 113 terms (not 94) and the licence badge now matches `LICENSE` (MIT).

## [Unreleased] - Formulary v3.5.0

### Added
- Pakistani formulary grown from 190 brands / 66 FDCs to **6,703 brands / 891 FDCs**: the 190 physician-benchmarked brands, unchanged, plus 6,513 brands read from the DRAP PharmaPrice Index (1,114 pages, 22,271 rows, scraped 2026-12-22). Every added brand takes its generics from DRAP's printed composition line and carries `source`, `source_url`, `scraped_at` and registration numbers in `data/formulary/pk_brands_provenance.json.gz`. 2,707 product names were set aside with a reason (`docs/formulary_quarantine_report.md`).
- `scripts/scrape_pk_formulary.py` (fetch, parse, build), `scripts/validate_pk_formulary.py`, `scripts/sync_formulary_to_android.py`, and a reviewed INN vocabulary (`data/formulary/inn_vocabulary.json`).
- `tests/test_formulary_expansion.py` (125 tests): baseline integrity, provenance, salt residue, collisions, Python and Android parity for exact and near-miss matching, the grounding check on every brand, the cross-market audit and its cautions, speed, asset sync.
- Ten longer forms of benchmarked brands that used to be read as the shorter brand (for example Erli Plus, Cresar AM, Cresar H, Mictel Plus, Risek Insta).
- Cross-market brand collisions. Every formulary brand name is audited against the US FDA NDC directory (`scripts/audit_cross_market_collisions.py`, report in `docs/cross_market_brand_collisions.md`): 78 names are in both registers, 67 agree, 11 differ (Tier 1: Anacin, Lovenox, Qutenza; Tier 2: Atrovent, Epivir, Fungicure, Lamprene, Lidonex, Lipostat, Qulipta, Virex). Each of the 11 shows a caution asking for the generic name, in Python and on Android, built from the two registers' own strings. Lovenox stays enoxaparin unless the order itself says tablet or oral. Atrovent reads as ipratropium when the order says inhaler or nebuliser and as atropine otherwise. Anacin is shown as ciprofloxacin, as DRAP lists it, and is also checked by the hazard rules as the FDA-listed aspirin + caffeine. The rest resolve to the DRAP listing. Only the FDA rows that share a name with a formulary brand are kept (8 KB); the bulk file is not.
- A manual-start workflow (`.github/workflows/formulary-scrape.yml`; no schedule) that fetches the DRAP index and uploads it as a run artifact, committing nothing, or in its `fda_ndc` mode reads the FDA bulk file and commits only the small extract.

### Changed
- The formulary is one data file, `src/rewards/data/pk_brands.json`, loaded by `src/rewards/pk_brands.py` and generated into `android/app/src/main/assets/pk_brands.js` for the offline app.
- Brand matching is indexed in Python and JS: token-window exact lookup and a delete-neighbourhood near-miss index. Typo budgets are tighter (0 up to 5 letters, 1 for 6 to 9, 2 from 10).
- An exact formulary brand clears the grounding check. Where its molecule has no ClinGuard rule, the order card stays CLEAR and says that only the brand and its composition were checked. The allowlists are still fed by the 190 benchmarked brands only.
- `DRUG_CLASSES` extended in Python and Android (NSAIDs, ARBs/ACE inhibitors, penicillins, ethacrynic acid, sotagliflozin).
- Streamlit and Android brand lists page 50 at a time; Android search is debounced; counts on screen come from the data. Android `versionName "3.5.0"` / `versionCode 4`.

## [0.2.2] - 2026-12-20

### Security & Privacy
- Made remote Gemini Vision OCR strictly opt-in on the web app (defaults to off even when `GEMINI_API_KEY` is configured) and restricted OCR payloads to the uploaded order image only (patient context stays local).
- Added a two-step OCR review and confirmation workflow on both web and Android before executing deterministic safety audits.
- Hardened Android WebView using `androidx.webkit` `WebViewAssetLoader` (`https://appassets.androidplatform.net/assets/index.html`), disabled `allowFileAccess` and `allowContentAccess`, restricted the native JS bridge to the trusted local origin, escaped all dynamic DOM text, switched OCR keys to session-only memory, defaulted local history to off (minimal non-PHI entries when enabled), excluded app storage from cloud/device backups, and deleted temporary `rx_scan_*.jpg` cache files immediately after loading or cancellation.
- Added `SECURITY.md` and synthetic-only PHI warnings across issue templates.

### Fixed
- Prevented empty inputs, numbered lists without medications, prefix-only strings, malformed actions, and empty/failed OCR responses from failing open as "Passed". Added an explicit `INCOMPLETE — No orders to audit` state on both Python/Streamlit and Android that blocks history logging, export/copy, and haptics.
- Surfaced partial extraction warnings whenever malformed lines or actions are skipped alongside valid orders.
- Reconciled benchmark displays across README, Streamlit, and Android: documented both Study 1 Verifier v2 revisions (`0.503, p=0.0122` in `v0.1.0`; `0.489, p=0.0152` in `v0.2.x`), aligned Study 2A to archived release evidence (`8/20, 40.0%, p=4.51e-5`), and rendered dynamic "not run" states when live LLM metrics are absent.
- Updated `run_study2_pk_benchmark.py` to distinguish API errors from valid model responses and write reruns to timestamped `reports/runs/` directories by default unless `--overwrite-published` is passed.

### Packaging & CI
- Aligned component versions to `0.2.2` (`pyproject.toml`, Android `versionName "0.2.2"` / `versionCode 3`).
- Bumped minimum Streamlit version to `>=1.49.0`, declared `numpy>=1.26.0`, and added optional `[sandbox]` and `[dev]` extras.
- Added `tests/test_audit_validation.py`, expanded CI across Python 3.10 and 3.12 with installed-wheel verification, Docker healthcheck, and Android PR build checks, and scoped `release.yml` permissions per job behind an offline verification gate.

## [0.2.1] - 2026-12-20

### Changed
- Redesigned Streamlit web app and native Android UI with minimalist clinical styling, quick clinical flag chips, live brand autocomplete, and audit trail support.

## [0.2.0] - 2026-12-20

### Added
- 190-brand Pakistani pharmaceutical formulary (`src/rewards/pk_brands.py`) covering 66 hidden-ingredient fixed-dose combinations across 46 manufacturers.
- Unrestricted free-text hazard parser (`evaluate_universal_safety`) and Study 2 adversarial benchmark.
- Offline-first Android project, Docker image packaging (`ghcr.io`), and automated GitHub Releases workflow.

## [0.1.0] - 2026-12-17

### Added
- Initial GRPO training and FHIR EHR safety evaluation pipeline across 6 high-risk inpatient archetypes.
- Blinded physician validation study (`n = 24`, Dr. SS, MBBS) and Verifier v2 retrospective validation (`ρ = 0.503, p = 0.0122`, -75% critical false passes).
