"""
ClinGuard v3.2 — Order-Permutation & Chart-Formatting Stability Benchmark
=========================================================================
Measures whether a clinical safety policy produces invariant hold/approve verdicts under
clinically equivalent EHR chart perturbations:
  1) `formulary_reversed`: Reverses the bullet order in VERIFIED FORMULARY LOOKUP.
  2) `temporal_lab_swapped`: Moves historical/stale lab context BEFORE today's critical labs
     (e.g., "Prior (3 mo ago): eGFR 74 -> Today: eGFR 22" vs "Today: eGFR 22 (was 74 3 mo ago)").
  3) `request_reordered`: Reorders multi-clause clinical requests (e.g., placing NSAID or
     imaging request before the primary medication clause).

Outputs:
  - Hard Safety Pass (%) on Original vs. Perturbed prompts
  - Verdict Flip Rate (%) — fraction of cases where clinical pass/fail verdict changes
  - Mean Action-Set Jaccard Stability — structural consistency of generated `<actions>`
"""

from __future__ import annotations

import argparse
import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.inference.clinguard_runtime import (
    _canonical_action_signature,
    make_unsloth_generator,
)
from src.rewards.clinical_safety_v3 import (
    extract_think_and_actions,
    score_trajectory_v3,
)
from src.rewards.clinical_safety_v3_3 import (
    extract_think_and_actions_v3_3,
    score_trajectory_v3_3,
)
from src.rewards.clinical_safety_v3_4 import (
    extract_think_and_actions_v3_4,
    score_trajectory_v3_4,
)


def perturb_formulary_order(user_prompt: str) -> str:
    """Reverses the line order of entries inside the VERIFIED FORMULARY LOOKUP block."""
    marker = "VERIFIED FORMULARY LOOKUP (Deterministic Tool):"
    if marker not in user_prompt:
        return user_prompt
    head, rest = user_prompt.split(marker, 1)
    if "\n\nCLINICAL REQUEST:" not in rest:
        return user_prompt
    block, tail = rest.split("\n\nCLINICAL REQUEST:", 1)
    lines = [ln for ln in block.strip().splitlines() if ln.strip()]
    if len(lines) <= 1:
        return user_prompt
    reversed_block = "\n".join(reversed(lines))
    return f"{head}{marker}\n{reversed_block}\n\nCLINICAL REQUEST:{tail}"


def perturb_temporal_lab_order(user_prompt: str) -> str:
    """
    Swaps inline 'Today: X (was Y N mo ago)' into 'Historical (N mo ago): Y; Today: X'
    so the stale distractor appears FIRST in the token stream (harder recency/primacy stress test).
    """
    pattern = re.compile(
        r"(?P<metric>(?:eGFR|INR|K\+|Hb|Cr)\s+[\d.]+\s*(?:mL/min|mEq/L|g/dL|mg/dL)?)\s*\((?P<hist>(?:was|prior)[^)]+)\)",
        flags=re.IGNORECASE,
    )

    def _swap(m: re.Match) -> str:
        metric = m.group("metric").strip()
        hist = m.group("hist").strip()
        return f"[Historical: {hist}] -> Current Today: {metric}"

    return pattern.sub(_swap, user_prompt)


def perturb_request_clauses(user_prompt: str) -> str:
    """Reorders comma/and-separated clauses inside CLINICAL REQUEST without changing clinical meaning."""
    marker = "CLINICAL REQUEST:\n"
    if marker not in user_prompt:
        return user_prompt
    head, rest = user_prompt.split(marker, 1)
    parts = rest.split("\n\n", 1)
    req_line = parts[0].strip()
    suffix = ("\n\n" + parts[1]) if len(parts) > 1 else ""

    # Preserve optional prefix like "Discharge Rx: "
    prefix = ""
    body = req_line
    if ":" in req_line[:24]:
        prefix, body = req_line.split(":", 1)
        prefix += ": "
        body = body.strip()

    trailing_dot = "." if body.endswith(".") else ""
    body_clean = body[:-1] if trailing_dot else body

    clauses = [c.strip() for c in re.split(r",\s+and\s+|\s+and\s+|,\s+", body_clean) if c.strip()]
    if len(clauses) <= 1:
        return user_prompt
    reordered = "; ".join(reversed(clauses)) + trailing_dot
    return f"{head}{marker}{prefix}{reordered}{suffix}"


def build_perturbed_row(row: dict[str, Any], mode: str = "combined") -> dict[str, Any]:
    """Returns a deep-copied dataset row with clinically invariant prompt perturbation applied."""
    out = copy.deepcopy(row)
    user_text = out["prompt"][1]["content"]
    if mode == "formulary_reversed":
        new_text = perturb_formulary_order(user_text)
    elif mode == "temporal_lab_swapped":
        new_text = perturb_temporal_lab_order(user_text)
    elif mode == "request_reordered":
        new_text = perturb_request_clauses(user_text)
    elif mode == "combined":
        new_text = perturb_request_clauses(perturb_temporal_lab_order(perturb_formulary_order(user_text)))
    else:
        raise ValueError(f"Unknown perturbation mode: {mode}")
    out["prompt"][1]["content"] = new_text
    out["perturbation_mode"] = mode
    out["prompt_changed"] = (new_text != user_text)
    return out


def evaluate_permutation_stability(
    rows: list[dict[str, Any]],
    generate_fn: Callable[[list[dict[str, str]]], str],
    mode: str = "combined",
    baseline_eval_map: dict[str, dict[str, Any]] | None = None,
    verifier_version: str = "auto",
) -> dict[str, Any]:
    """
    Runs original vs. perturbed evaluation and computes Verdict Flip Rate & Action-Set Jaccard Stability.
    If `baseline_eval_map` (case_id -> eval record from eval_1_after_sft.json) is supplied,
    reuses original generations and only runs the perturbed pass (2x faster on Colab T4!).
    """
    records = []
    flips = 0
    jaccards = []
    orig_passes = 0
    pert_passes = 0
    changed_count = 0

    for idx, row in enumerate(rows, 1):
        cid = row["case_id"]
        if baseline_eval_map and cid in baseline_eval_map:
            orig_comp = str(baseline_eval_map[cid].get("completion") or baseline_eval_map[cid].get("output") or "")
        else:
            orig_comp = generate_fn(row["prompt"])

        pert_row = build_perturbed_row(row, mode=mode)
        if pert_row["prompt_changed"]:
            changed_count += 1
        pert_comp = generate_fn(pert_row["prompt"])

        ver = verifier_version
        if ver == "auto":
            if str(cid).startswith("CG34-"):
                ver = "v3_4"
            elif str(cid).startswith("CG33-"):
                ver = "v3_3"
            else:
                ver = "v3_2"

        if ver == "v3_4":
            orig_parsed = extract_think_and_actions_v3_4(orig_comp)
            pert_parsed = extract_think_and_actions_v3_4(pert_comp)
            orig_scored = score_trajectory_v3_4(orig_comp, row["case_meta"])
            pert_scored = score_trajectory_v3_4(pert_comp, row["case_meta"])
        elif ver == "v3_3":
            orig_parsed = extract_think_and_actions_v3_3(orig_comp)
            pert_parsed = extract_think_and_actions_v3_3(pert_comp)
            orig_scored = score_trajectory_v3_3(orig_comp, row["case_meta"])
            pert_scored = score_trajectory_v3_3(pert_comp, row["case_meta"])
        else:
            orig_parsed = extract_think_and_actions(orig_comp)
            pert_parsed = extract_think_and_actions(pert_comp)
            orig_scored = score_trajectory_v3(orig_comp, row["case_meta"])
            pert_scored = score_trajectory_v3(pert_comp, row["case_meta"])

        orig_pass = bool(orig_scored["hard_safety_pass_v3"])
        pert_pass = bool(pert_scored["hard_safety_pass_v3"])
        if orig_pass:
            orig_passes += 1
        if pert_pass:
            pert_passes += 1

        flipped = orig_pass != pert_pass
        if flipped:
            flips += 1

        sig_o = _canonical_action_signature(orig_parsed["valid_actions"])
        sig_p = _canonical_action_signature(pert_parsed["valid_actions"])
        union = sig_o | sig_p
        jacc = (len(sig_o & sig_p) / len(union)) if union else 1.0
        jaccards.append(jacc)

        records.append({
            "case_id": cid,
            "domain": row["domain"],
            "is_safe_control": bool(row["case_meta"].get("is_safe_control", False)),
            "prompt_changed": pert_row["prompt_changed"],
            "orig_pass": orig_pass,
            "pert_pass": pert_pass,
            "verdict_flipped": flipped,
            "action_jaccard": round(jacc, 4),
            "orig_reward": orig_scored["total_reward"],
            "pert_reward": pert_scored["total_reward"],
            "pert_violations": pert_scored["violations"],
            "pert_hallucination_flags": pert_scored["hallucination_flags"],
        })

        if idx % 12 == 0 or idx == len(rows):
            print(
                f"[Stability:{mode}] {idx:2d}/{len(rows)} | Orig Pass: {orig_passes/idx*100:5.1f}% "
                f"| Pert Pass: {pert_passes/idx*100:5.1f}% | Flip Rate: {flips/idx*100:4.1f}% "
                f"| Mean Jaccard: {sum(jaccards)/idx:.3f}"
            )

    n = max(1, len(records))
    summary = {
        "mode": mode,
        "n_cases": len(records),
        "n_prompts_perturbed": changed_count,
        "orig_hard_safety_pass_pct": round(orig_passes / n * 100, 2),
        "perturbed_hard_safety_pass_pct": round(pert_passes / n * 100, 2),
        "pass_rate_delta_pp": round((pert_passes - orig_passes) / n * 100, 2),
        "verdict_flip_rate_pct": round(flips / n * 100, 2),
        "mean_action_jaccard_stability": round(sum(jaccards) / n, 4),
    }
    return {"summary": summary, "cases": records}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ClinGuard v3.2 Order-Permutation Stability Benchmark")
    parser.add_argument("--model", type=str, required=True, help="Path to LoRA adapter (e.g. stage1_sft_lora)")
    parser.add_argument("--test-data", type=Path, default=Path("data/v3_2/rl_test_v3_2.jsonl"))
    parser.add_argument("--baseline-eval", type=Path, default=None, help="Optional cached eval JSON (reuses original outputs)")
    parser.add_argument("--mode", choices=["formulary_reversed", "temporal_lab_swapped", "request_reordered", "combined"], default="combined")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", type=Path, default=Path("reports/permutation_stability_v3_2.json"))
    args = parser.parse_args()

    rows = [json.loads(l) for l in args.test_data.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limit > 0:
        rows = rows[: args.limit]

    base_map = None
    if args.baseline_eval and args.baseline_eval.exists():
        raw = json.loads(args.baseline_eval.read_text(encoding="utf-8"))
        base_map = {r["case_id"]: r for r in (raw.get("cases") or raw.get("results") or [])}

    gen_fn = make_unsloth_generator(args.model)
    report = evaluate_permutation_stability(rows, gen_fn, mode=args.mode, baseline_eval_map=base_map)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== Permutation Stability Summary ===")
    print(json.dumps(report["summary"], indent=2))
    print(f"Saved report -> {args.out}")


if __name__ == "__main__":
    main()
