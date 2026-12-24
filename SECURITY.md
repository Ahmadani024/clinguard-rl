# Security & Privacy Policy

## Supported Versions

Security and safety fixes are applied to the latest `3.5.x` release on `main` (currently `3.5.2`).

## Privacy & Data Minimization

- **Local-first execution:** Deterministic medication safety auditing (`clinical_safety_v2`) and the Pakistani formulary (`pk_brands`, 6,703 brands) execute entirely locally with no external network requests.
- **Opt-in remote OCR:** Handwriting OCR via the Google Gemini API is disabled by default, and the web app does not show a file uploader until the user turns it on beside the synthetic-images-only notice. When explicitly enabled by the user, only the uploaded order photo is transmitted for transcription—patient context, labs, and deterministic safety verdicts remain local.
- **No PHI in issues, PRs, or screenshots:** Never submit real patient names, MRNs, phone numbers, CNICs, or identifiable clinical records in GitHub issues, pull requests, logs, or uploaded OCR photos. Use synthetic vignettes only.
- **Mobile storage & backups:** On Android, OCR API keys are held in session memory only, local audit logging is off by default (storing only minimal non-PHI counters if enabled), temporary camera scan files are removed from cache after reading or cancellation, and cloud/device backups are disabled via `android:allowBackup="false"` and `data_extraction_rules.xml`.

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities, WebView/bridge bypasses, privacy leaks, or fail-open clinical safety bugs.

Report privately via **GitHub Security Advisories** (`Security` tab -> `Report a vulnerability` on this repository). Include:
1. Affected component (`app.py`, `src/rewards/`, `android/`, or workflow/packaging).
2. Minimal synthetic reproduction steps.
3. Expected vs. actual behavior and potential impact.

Maintainers will acknowledge reports within 72 hours and coordinate a fix before public disclosure.
