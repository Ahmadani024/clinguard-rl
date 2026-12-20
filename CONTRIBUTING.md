# Contributing to ClinGuard

Thank you for helping improve ClinGuard. Keep pull requests small, focused, and accompanied by automated tests.

## Engineering vs. Clinical Changes

- **Engineering, testing, UI, privacy, and packaging changes:** Follow standard PR review and ensure all CI checks pass (`pytest -q`, wheel smoke test, Android build).
- **Clinical rules, thresholds, formulary mappings, and reward weights:** Any change affecting medical contraindications, renal/electrolyte thresholds, drug-class membership, brand-to-generic compositions, or clinical guidance must cite an authoritative reference (e.g., manufacturer monograph, DRAP, BNF, Martindale, PharmaPlus) and receive qualified clinical review before merge.

## Synthetic Data Only

All unit tests, issue reports, benchmark fixtures, and sample images must be **100% synthetic**. Do not commit or paste real patient identifiers (PHI).

## Local Development Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev,sandbox]"
pytest -q
```

## Pull Request Checklist

- [ ] Changes are scoped to a single concern.
- [ ] New or modified behavior has unit tests under `tests/`.
- [ ] Empty, malformed, hold-only, and imaging-only order inputs behave safely (never fail open).
- [ ] If `src/rewards/pk_brands.py` changed, `android/app/src/main/assets/index.html` is updated to maintain 100% formulary parity.
- [ ] No real patient data (PHI) or API keys are included in commits or screenshots.
- [ ] `CHANGELOG.md` is updated for user-facing changes.
