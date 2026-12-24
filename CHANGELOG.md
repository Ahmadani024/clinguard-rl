# Changelog

All notable changes to this project will be documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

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
