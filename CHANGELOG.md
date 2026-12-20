# Changelog

All notable changes to this project will be documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [0.2.0] - 2026-12-20

### Added
- 190-brand Pakistani pharmaceutical formulary (`src/rewards/pk_brands.py`) covering 66 hidden-ingredient fixed-dose combinations across 46 manufacturers.
- Unrestricted free-text hazard parser (`evaluate_universal_safety`) detecting 11 inpatient/outpatient clinical hazards, therapeutic duplications, and dosage-prefix-stripped hold-then-reorder traps.
- Study 2 adversarial benchmark (`src/eval/run_study2_pk_benchmark.py`) evaluating blind local brand molecule identification (`n = 20`) and paired same-patient near-miss cases (`n = 20`) across generic-only guardrails, zero-shot LLMs, and ClinGuard v2.
- Offline-first Android application (`android/`) with local formulary engine, native camera capture, and haptic safety feedback.
- Docker image packaging for GitHub Container Registry (`ghcr.io`), Python package metadata (`pyproject.toml`), and automated GitHub Releases workflow.

### Fixed
- Stripped prescription dosage prefixes (`Tab.`, `Inj.`, `Cap.`) in `_extract_drug_stem` to eliminate false hold-reorder flags across unrelated orders.
- Fixed serum potassium (`K+`) numeric regex parsing when hyperkalemia is not explicitly named in free text.

## [0.1.0] - 2026-12-17

### Added
- Initial GRPO training and FHIR EHR safety evaluation pipeline across 6 high-risk inpatient archetypes.
- Blinded physician validation study (`n = 24` shuffled trajectories graded by Dr. SS, MBBS).
- Verifier v2 retrospective validation demonstrating Spearman ρ alignment gain from 0.024 to 0.503 (*p* = 0.0122) and a 75% reduction in critical false-positive passes.
