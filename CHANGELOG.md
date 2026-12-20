# Changelog

All notable changes to this project will be documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- Write Study 1 retrospective reruns to unique directories under `reports/runs/`, add `--out-dir`, and refuse to overwrite published or existing results.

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
