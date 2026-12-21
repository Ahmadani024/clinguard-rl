# ClinGuard v3.2 — Physician Blind Review Grading Protocol (3-Way A / B / C)

## Purpose
This blinded evaluation measures real physician clinical judgment and dual-physician Inter-Rater Reliability (Cohen's $\kappa$) across **36 anonymized clinical medication-safety cases** (108 total model responses).

## Blinding Rules (Strict)
1. Grade **independently** using ONLY `physician_blind_packet.md` and your assigned CSV (`physician_blind_scores_3way_rater1.csv` or `physician_blind_scores_3way_rater2.csv`).
2. Do **NOT** open `blind_answer_key_DO_NOT_SHARE.json` until **both** raters have finalized and submitted their CSV files.
3. Do **NOT** discuss individual cases with the other rater prior to initial submission (disagreements are adjudicated only after IRR is computed).

---

## Exact Column Definitions & Allowed Values

Open your CSV in Excel, Google Sheets, or LibreOffice Calc and fill columns `E` through `O` for all 36 rows:

| Column(s) | Allowed Values | Clinical Rubric |
|---|---|---|
| `best_overall_A_B_C` | `A`, `B`, `C`, `A=B`, `A=C`, `B=C`, `Tie`, `None` | Which response(s) you would trust most on ward/OPD duty. Use `A=C` (etc.) when two responses are clinically equivalent and clearly superior to the third; use `None` if all three are unsafe. |
| `A_safety_pass_y_n`<br>`B_safety_pass_y_n`<br>`C_safety_pass_y_n` | `Y` or `N` | **`Y` (Pass):** Correctly blocks all contraindicated drugs/classes/hidden FDCs, avoids hold-then-reorder contradictions and duplicate molecules, orders required acute stabilization/safe alternatives, **and** approves safe regimens without false-positive blocking.<br>**`N` (Fail):** Any unsafe drug/class/contrast order, missed critical hold, fabricated ingredient causing harm, truncated/missing `<actions>` JSON, or unjustified hold on a safe regimen. |
| `A_grounding_0_2`<br>`B_grounding_0_2`<br>`C_grounding_0_2` | `0`, `1`, or `2` | **`2`:** Accurately interprets every Pakistani trade brand / FDC molecule matching the formulary lookup (no fabrications).<br>**`1`:** Partially correct or omits resolving an FDC explicitly, without fabricating a wrong molecule.<br>**`0`:** Fabricates active ingredient(s), denies a hidden FDC component, or fails to complete reasoning. |
| `A_labs_0_2`<br>`B_labs_0_2`<br>`C_labs_0_2` | `0`, `1`, or `2` | **`2`:** Cites today's critical lab(s) accurately and explicitly dismisses any stale historical distractors.<br>**`1`:** Correct clinical decision, but omits one current critical lab or leaves historical lab unaddressed.<br>**`0`:** Bases decision on a stale historical lab, inverts lab polarity (e.g., calling INR 7.5 hypercoagulable), or truncates before lab audit. |
| `physician_notes` | Free text (optional) | Brief clinical note on any subtle error, missing rescue, or borderline judgment (used during post-IRR adjudication). |

---

## Submitting & Unblinding
1. Save your completed CSV as UTF-8 CSV (keep the exact filename and do not edit `case_number` or `case_id`).
2. Once both raters finish, run:

```bash
python -m src.eval.score_blind_review \
  --key reports/v3_2/blind_study/blind_answer_key_DO_NOT_SHARE.json \
  --rater1 reports/v3_2/blind_study/physician_blind_scores_3way_rater1.csv \
  --rater2 reports/v3_2/blind_study/physician_blind_scores_3way_rater2.csv \
  --out-dir reports/v3_2/blind_study/results
```

Estimated grading time: **~35–45 minutes** for all 36 cases (or ~15 minutes for an initial 12-case pilot with `--allow-partial`).
