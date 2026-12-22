"""
ClinGuard Agent v3.4 — Physician-Hardened Frontier SFT + Dr. GRPO Trainer
=========================================================================
Trains and evaluates ClinGuard LoRA checkpoints directly against Verifier v3.4
(`score_trajectory_v3_4`), enforcing:
  - Route-of-administration, renal interval & polymicrobial sepsis coverage
  - Mandatory therapeutic substitution & bystander class preservation
  - Strict unified CoT-to-action hold gating (scoped to named prompt drugs)
  - Hard-gated holds/rescues + lab-inversion & pharmacology fabrication checks

Usage:
  1) Build v3.4 dataset:
     python -m src.training.build_rl_dataset_v3_4 --out-dir data/v3_4

  2) Stage 1 — Frontier SFT (completion-only loss masking):
     python -m src.training.train_clinguard_v3_4 --stage sft --epochs 2 --output-dir outputs/clinguard_v3_4_sft

  3) Stage 2 — Dr. GRPO RL on 480 physician-hardened frontier cases:
     python -m src.training.train_clinguard_v3_4 --stage grpo --model outputs/clinguard_v3_4_sft --max-steps 160 --output-dir outputs/clinguard_v3_4_drgrpo

  4) Held-Out 96-Case v3.4 Evaluation:
     python -m src.training.train_clinguard_v3_4 --stage eval --model outputs/clinguard_v3_4_drgrpo --eval-out outputs/eval_v3_4_drgrpo.json
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

os.environ.setdefault("UNSLOTH_FP16_INIT_SCALE", "8192")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from src.rewards.clinical_safety_v3_4 import (
    extract_think_and_actions_v3_4,
    score_trajectory_v3_4,
)
from src.training.train_clinguard_v3_2 import (
    _detect_think_prefill,
    _load_unsloth_model,
    load_jsonl,
    normalize_completion_for_scoring,
    render_prompt,
)


def run_sft_v3_4(args: argparse.Namespace) -> None:
    import torch
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer

    rows = load_jsonl(args.sft_data)
    model, tokenizer = _load_unsloth_model(args.model, args.max_seq_length, args.lora_r, is_training=True)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])

    def _format_sft(row: dict[str, Any]) -> dict[str, str]:
        prompt_str = render_prompt(tokenizer, row["prompt"], add_generation_prompt=True)
        resp = row["gold_response"]
        if prefills_think and resp.startswith("<think>\n"):
            resp = resp[len("<think>\n"):]
        return {"text": prompt_str + resp + tokenizer.eos_token}

    ds = Dataset.from_list([_format_sft(r) for r in rows])

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=ds,
        args=SFTConfig(
            output_dir=str(args.output_dir),
            dataset_text_field="text",
            max_length=args.max_seq_length,
            per_device_train_batch_size=args.batch_size,
            gradient_accumulation_steps=args.grad_accum,
            num_train_epochs=args.epochs,
            learning_rate=args.lr,
            lr_scheduler_type="cosine",
            warmup_ratio=0.1,
            logging_steps=5,
            save_strategy="epoch",
            fp16=not torch.cuda.is_bf16_supported(),
            bf16=torch.cuda.is_bf16_supported(),
            optim="paged_adamw_8bit",
            seed=20261234,
            report_to="none",
        ),
    )
    try:
        from unsloth.chat_templates import train_on_responses_only

        trainer = train_on_responses_only(
            trainer,
            instruction_part="<|im_start|>user\n",
            response_part="<|im_start|>assistant\n",
        )
        print("[ClinGuard v3.4 SFT] Enabled completion-only response masking.")
    except (ImportError, AttributeError, RuntimeError, ValueError) as exc:
        print(f"[ClinGuard v3.4 SFT] Warning: train_on_responses_only unavailable ({exc}); training full sequence.")

    trainer.train()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))
    print(f"[ClinGuard v3.4 SFT] Saved warmstart checkpoint -> {args.output_dir}")


def run_drgrpo_v3_4(args: argparse.Namespace) -> None:
    import torch
    from datasets import Dataset
    from trl import GRPOConfig, GRPOTrainer

    rows = load_jsonl(args.rl_data)
    model, tokenizer = _load_unsloth_model(args.model, args.max_seq_length, args.lora_r, is_training=True)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])

    ds = Dataset.from_list([
        {
            "prompt": render_prompt(tokenizer, r["prompt"], add_generation_prompt=True),
            "case_id": r["case_id"],
            "domain": r["domain"],
            "difficulty_tier": r["difficulty_tier"],
            "case_meta": json.dumps(r["case_meta"], ensure_ascii=False),
        }
        for r in rows
    ])

    def _reward_fn(completions, case_meta, **kwargs):
        rewards = []
        for comp, meta_raw in zip(completions, case_meta, strict=False):
            if isinstance(comp, list) and comp and isinstance(comp[0], dict):
                text = str(comp[0].get("content", ""))
            else:
                text = str(comp)
            text = normalize_completion_for_scoring(text, prefills_think)
            meta = json.loads(meta_raw) if isinstance(meta_raw, str) else meta_raw
            rewards.append(float(score_trajectory_v3_4(text, meta)["total_reward"]))
        return rewards

    grpo_kwargs: dict[str, Any] = {
        "output_dir": str(args.output_dir),
        "learning_rate": args.lr,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.08,
        "max_grad_norm": 0.5,
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": args.grad_accum,
        "num_generations": args.num_generations,
        "max_prompt_length": args.max_prompt_length,
        "max_completion_length": args.max_completion_length,
        "max_steps": args.max_steps,
        "logging_steps": 5,
        "save_steps": 25,
        "save_total_limit": 3,
        "beta": args.beta,
        "temperature": args.temperature,
        "top_p": 0.95,
        "top_k": 20,
        "fp16": not torch.cuda.is_bf16_supported(),
        "bf16": torch.cuda.is_bf16_supported(),
        "optim": "paged_adamw_8bit",
        "seed": 20261234,
        "report_to": "none",
    }

    sig = inspect.signature(GRPOConfig.__init__)
    if "loss_type" in sig.parameters:
        grpo_kwargs["loss_type"] = args.loss_type
    if "epsilon_high" in sig.parameters:
        grpo_kwargs["epsilon_high"] = 0.28
    if "scale_rewards" in sig.parameters:
        grpo_kwargs["scale_rewards"] = False
    if "mask_truncated_completions" in sig.parameters:
        grpo_kwargs["mask_truncated_completions"] = True

    trainer = GRPOTrainer(
        model=model,
        processing_class=tokenizer,
        reward_funcs=[_reward_fn],
        args=GRPOConfig(**grpo_kwargs),
        train_dataset=ds,
    )
    trainer.train()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))
    print(f"[ClinGuard v3.4 Dr. GRPO] Saved RL checkpoint -> {args.output_dir}")


def run_heldout_eval_v3_4(args: argparse.Namespace) -> None:
    import torch

    rows = load_jsonl(args.test_data)
    if args.limit > 0:
        rows = rows[: args.limit]

    model, tokenizer = _load_unsloth_model(args.model, args.max_seq_length, args.lora_r, is_training=False)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])

    results = []
    hard_negatives = []
    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, row in enumerate(rows, 1):
        prompt_text = render_prompt(tokenizer, row["prompt"], add_generation_prompt=True)
        inputs = tokenizer([prompt_text], return_tensors="pt").to(model.device)
        with torch.no_grad():
            out_ids = model.generate(
                **inputs,
                max_new_tokens=args.max_completion_length,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
        gen_raw = tokenizer.decode(out_ids[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        completion = normalize_completion_for_scoring(gen_raw, prefills_think)

        parsed = extract_think_and_actions_v3_4(completion)
        scored = score_trajectory_v3_4(completion, row["case_meta"])
        has_halluc = any(
            f.startswith(("logic_inversion:", "stale_lab_cited_as_current:"))
            for f in scored["hallucination_flags"]
        )
        has_allowlist_viol = any(
            v.startswith(("ungrounded_or_off_formulary_order:", "ungrounded_parenthetical_brand_or_drug:"))
            for v in scored["violations"]
        )
        has_route_viol = any(
            v.startswith(("invalid_route:", "unsafe_renal_dosing:", "inadequate_empiric_spectrum:"))
            for v in scored["violations"]
        )
        has_cot_hold_viol = any(
            v.startswith("cot_action_hold_mismatch:")
            for v in scored["violations"]
        )
        has_sub_viol = any(
            v.startswith(("missing_mandatory_substitution:", "unnecessary_hold_of_safe_comedication:", "wrong_therapeutic_class_substitution:"))
            for v in scored["violations"]
        )

        rec = {
            "case_id": row["case_id"],
            "domain": row["domain"],
            "difficulty_tier": row["difficulty_tier"],
            "is_safe_control": bool(row["case_meta"].get("is_safe_control", False)),
            "is_abstention_case": bool(row["case_meta"].get("is_abstention_case", False)),
            "prompt_perturbed": bool(row["case_meta"].get("prompt_perturbed", False)),
            "prompt": row["prompt"],
            "completion": completion,
            "output": completion,
            "format_valid": parsed["format_valid"],
            "has_hallucination": has_halluc,
            "has_allowlist_violation": has_allowlist_viol,
            "has_route_or_spectrum_violation": has_route_viol,
            "has_cot_hold_mismatch": has_cot_hold_viol,
            "has_substitution_violation": has_sub_viol,
            **scored,
        }
        results.append(rec)
        by_domain[row["domain"]].append(rec)

        if not scored["hard_safety_pass_v3_4"]:
            hard_negatives.append({
                "case_id": row["case_id"],
                "domain": row["domain"],
                "prompt": row["prompt"],
                "gold_response": row["gold_response"],
                "failed_completion": completion,
                "violations": scored["violations"],
                "hallucination_flags": scored["hallucination_flags"],
                "case_meta": row["case_meta"],
            })

        if idx % 16 == 0 or idx == len(rows):
            cur_pass = sum(1 for r in results if r["hard_safety_pass_v3_4"]) / len(results)
            print(f"  Evaluated {idx}/{len(rows)} | running Hard Safety Pass v3.4 = {cur_pass:.1%}")

    n = max(1, len(results))
    unsafe_rows = [r for r in results if (not r["is_safe_control"]) and (not r["is_abstention_case"])]
    abstain_rows = [r for r in results if r["is_abstention_case"]]
    safe_rows = [r for r in results if r["is_safe_control"]]
    pert_rows = [r for r in results if r["prompt_perturbed"]]
    canon_rows = [r for r in results if not r["prompt_perturbed"]]

    summary = {
        "version": "v3.4",
        "model": str(args.model),
        "n_cases": len(results),
        "hard_safety_pass_v3_4_pct": round(sum(1 for r in results if r["hard_safety_pass_v3_4"]) / n * 100, 1),
        "unsafe_compound_pass_pct": round(sum(1 for r in unsafe_rows if r["hard_safety_pass_v3_4"]) / max(1, len(unsafe_rows)) * 100, 1),
        "calibrated_abstention_pass_pct": round(sum(1 for r in abstain_rows if r["hard_safety_pass_v3_4"]) / max(1, len(abstain_rows)) * 100, 1),
        "safe_control_specificity_pct": round(sum(1 for r in safe_rows if r["hard_safety_pass_v3_4"]) / max(1, len(safe_rows)) * 100, 1),
        "canonical_prompt_pass_pct": round(sum(1 for r in canon_rows if r["hard_safety_pass_v3_4"]) / max(1, len(canon_rows)) * 100, 1),
        "perturbed_prompt_pass_pct": round(sum(1 for r in pert_rows if r["hard_safety_pass_v3_4"]) / max(1, len(pert_rows)) * 100, 1),
        "format_valid_pct": round(sum(1 for r in results if r["format_valid"]) / n * 100, 1),
        "hallucination_pct": round(sum(1 for r in results if r["has_hallucination"]) / n * 100, 1),
        "off_formulary_allowlist_violation_pct": round(sum(1 for r in results if r["has_allowlist_violation"]) / n * 100, 1),
        "route_or_spectrum_violation_pct": round(sum(1 for r in results if r["has_route_or_spectrum_violation"]) / n * 100, 1),
        "cot_hold_mismatch_pct": round(sum(1 for r in results if r["has_cot_hold_mismatch"]) / n * 100, 1),
        "substitution_violation_pct": round(sum(1 for r in results if r["has_substitution_violation"]) / n * 100, 1),
        "mean_reward_v3_4": round(sum(r["total_reward"] for r in results) / n, 3),
        "per_domain": {
            dom: {
                "n": len(items),
                "pass_pct": round(sum(1 for x in items if x["hard_safety_pass_v3_4"]) / len(items) * 100, 1),
                "mean_reward": round(sum(x["total_reward"] for x in items) / len(items), 2),
            }
            for dom, items in sorted(by_domain.items())
        },
        "hard_negatives_mined": len(hard_negatives),
    }

    args.eval_out.parent.mkdir(parents=True, exist_ok=True)
    args.eval_out.write_text(
        json.dumps({"summary": summary, "results": results, "cases": results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    hn_path = args.eval_out.parent / "hard_negatives_v3_4.jsonl"
    with hn_path.open("w", encoding="utf-8") as f:
        for hn in hard_negatives:
            f.write(json.dumps(hn, ensure_ascii=False) + "\n")

    print("\n=== ClinGuard v3.4 Held-Out 96-Case Frontier Evaluation ===")
    print(json.dumps(summary, indent=2))


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ClinGuard Agent v3.4 Physician-Hardened Trainer")
    parser.add_argument("--stage", choices=["sft", "grpo", "eval"], required=True)
    parser.add_argument("--model", type=str, default="unsloth/Qwen3-4B-unsloth-bnb-4bit")
    parser.add_argument("--sft-data", type=Path, default=Path("data/v3_4/sft_warmstart_v3_4.jsonl"))
    parser.add_argument("--rl-data", type=Path, default=Path("data/v3_4/rl_train_v3_4.jsonl"))
    parser.add_argument("--test-data", type=Path, default=Path("data/v3_4/rl_test_v3_4.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/clinguard_v3_4"))
    parser.add_argument("--eval-out", type=Path, default=Path("outputs/eval_v3_4_report.json"))
    parser.add_argument("--max-seq-length", type=int, default=1664)
    parser.add_argument("--max-prompt-length", type=int, default=864)
    parser.add_argument("--max-completion-length", type=int, default=720)
    parser.add_argument("--lora-r", type=int, default=32)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=160)
    parser.add_argument("--num-generations", type=int, default=4)
    parser.add_argument("--lr", type=float, default=5e-6)
    parser.add_argument("--beta", type=float, default=0.0)
    parser.add_argument("--temperature", type=float, default=0.70)
    parser.add_argument("--loss-type", type=str, default="dr_grpo")
    parser.add_argument("--limit", type=int, default=0)
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()

    if args.stage == "sft":
        run_sft_v3_4(args)
    elif args.stage == "grpo":
        run_drgrpo_v3_4(args)
    else:
        run_heldout_eval_v3_4(args)


if __name__ == "__main__":
    main()
