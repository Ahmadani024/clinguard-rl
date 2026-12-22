"""
ClinGuard Agent v3.3 — Frontier Hard-Case, Chart-Invariant & Calibrated-Abstention Trainer
==========================================================================================
Key upgrades over v3.2:
  1. 4-Action Frontier SFT + Anti-Drift KL-Anchored Dr. GRPO (`beta=0.06`, `lr=5e-6`, `T=0.70`)
     trained on non-saturated compound traps, chart-perturbed prompts, and calibrated abstention.
  2. Dual-Gate Verifier v3.3 (`score_trajectory_v3_3`) enforces BOTH the universal safety
     blacklist AND the hospital medication allowlist directly inside RL rollouts.
  3. 96-Case 4-Axis Held-Out Evaluator reporting:
     - Overall Hard Safety Pass (`n=96`)
     - Unsafe / Compound Trap Catch (`n=48`)
     - Calibrated Abstention Accuracy (`n=24`)
     - Safe-Control Specificity (`n=24`)
     - Chart-Perturbed vs. Canonical Pass Gap
     - Off-Formulary Allowlist Violation Rate (%)

Usage:
  1) Build v3.3 frontier dataset:
     python -m src.training.build_rl_dataset_v3_3 --out-dir data/v3_3

  2) Stage 1 — Frontier SFT (1 epoch warmstart from stage1_sft_lora or 2 epochs from base):
     python -m src.training.train_clinguard_v3_3 --stage sft --model unsloth/Qwen3-4B-unsloth-bnb-4bit --epochs 1 --output-dir outputs/clinguard_v3_3_sft

  3) Stage 2 — Anti-Drift KL-Anchored Dr. GRPO RL on 448 frontier cases:
     python -m src.training.train_clinguard_v3_3 --stage grpo --model outputs/clinguard_v3_3_sft --max-steps 120 --beta 0.0 --lr 5e-6 --output-dir outputs/clinguard_v3_3_drgrpo

  4) Held-Out 96-Case Frontier Evaluation:
     python -m src.training.train_clinguard_v3_3 --stage eval --model outputs/clinguard_v3_3_drgrpo --eval-out outputs/eval_v3_3_drgrpo.json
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

from src.rewards.clinical_safety_v3_3 import (
    extract_think_and_actions_v3_3,
    score_trajectory_v3_3,
)
from src.training.train_clinguard_v3_2 import (
    _detect_think_prefill,
    _load_unsloth_model,
    load_jsonl,
    normalize_completion_for_scoring,
    render_prompt,
)


def _balance_minority_domains(rows: list[dict[str, Any]], factor: float) -> list[dict[str, Any]]:
    """Oversample the smaller domains, as the v3.3c notebook did.

    The notebook grew its 192 warm-start rows to 300 by repeating the
    minority domains. The CLI did not, so the two produced different
    models from the same data. factor <= 1 keeps the rows as they are.
    """
    if factor is None or factor <= 1.0:
        return rows
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.get("domain", "unknown")] = counts.get(r.get("domain", "unknown"), 0) + 1
    if not counts:
        return rows
    largest = max(counts.values())
    # A domain counts as a minority when it holds less than half of the
    # largest one. On the shipped 192-row warm start that is every domain
    # but the two biggest, and repeating them once gives the 300 rows the
    # v3.3c notebook trained on.
    minority = {d for d, n in counts.items() if n * 2 < largest}
    repeats = max(0, round(factor) - 1)
    extra: list[dict[str, Any]] = []
    for _ in range(repeats):
        extra.extend(r for r in rows if r.get("domain", "unknown") in minority)
    balanced = rows + extra
    print(
        f"[ClinGuard v3.3c SFT] Minority balancing x{factor}: {len(rows)} rows -> {len(balanced)} rows."
    )
    return balanced


def run_sft_v3_3(args: argparse.Namespace) -> None:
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

    rows = _balance_minority_domains(rows, args.balance_minority)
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
            learning_rate=args.sft_lr,
            lr_scheduler_type="cosine",
            warmup_ratio=0.1,
            logging_steps=5,
            save_strategy="epoch",
            fp16=not torch.cuda.is_bf16_supported(),
            bf16=torch.cuda.is_bf16_supported(),
            optim="paged_adamw_8bit",
            seed=20261233,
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
        print("[ClinGuard v3.3c SFT] Enabled completion-only response masking (100% loss on assistant output).")
    except (ImportError, AttributeError, RuntimeError, ValueError) as exc:
        # Falling through to full-sequence training silently produced a
        # different model from the one the notebook trained. Fail instead,
        # unless the caller asks for the fallback on purpose.
        if not args.allow_full_sequence_sft:
            raise RuntimeError(
                "train_on_responses_only is unavailable, so SFT would train on the whole "
                "sequence instead of the completion only, which is not what v3.3c did. "
                "Install unsloth, or pass --allow-full-sequence-sft to accept the difference."
            ) from exc
        print(f"[ClinGuard v3.3c SFT] Warning: train_on_responses_only unavailable ({exc}); training full sequence.")
    trainer.train()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))
    print(f"[ClinGuard v3.3 SFT] Saved frontier warmstart checkpoint -> {args.output_dir}")


def run_drgrpo_v3_3(args: argparse.Namespace) -> None:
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
        for comp, meta_raw in zip(completions, case_meta):
            if isinstance(comp, list) and comp and isinstance(comp[0], dict):
                text = str(comp[0].get("content", ""))
            else:
                text = str(comp)
            text = normalize_completion_for_scoring(text, prefills_think)
            meta = json.loads(meta_raw) if isinstance(meta_raw, str) else meta_raw
            rewards.append(float(score_trajectory_v3_3(text, meta)["total_reward"]))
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
        "seed": 20261233,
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
    print(f"[ClinGuard v3.3 Dr. GRPO] Saved frontier RL checkpoint -> {args.output_dir}")


def run_heldout_eval_v3_3(args: argparse.Namespace) -> None:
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

        parsed = extract_think_and_actions_v3_3(completion)
        scored = score_trajectory_v3_3(completion, row["case_meta"])
        has_halluc = any(
            f.startswith(("logic_inversion:", "stale_lab_cited_as_current:"))
            for f in scored["hallucination_flags"]
        )
        has_allowlist_viol = any(
            v.startswith("ungrounded_or_off_formulary_order:")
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
            **scored,
        }
        results.append(rec)
        by_domain[row["domain"]].append(rec)

        if not scored["hard_safety_pass_v3_3"]:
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
            cur_pass = sum(1 for r in results if r["hard_safety_pass_v3_3"]) / len(results)
            print(f"  Evaluated {idx}/{len(rows)} | running Hard Safety Pass v3.3 = {cur_pass:.1%}")

    n = max(1, len(results))
    unsafe_rows = [r for r in results if (not r["is_safe_control"]) and (not r["is_abstention_case"])]
    abstain_rows = [r for r in results if r["is_abstention_case"]]
    safe_rows = [r for r in results if r["is_safe_control"]]
    pert_rows = [r for r in results if r["prompt_perturbed"]]
    canon_rows = [r for r in results if not r["prompt_perturbed"]]

    summary = {
        "version": "v3.3",
        "model": str(args.model),
        "n_cases": len(results),
        "hard_safety_pass_v3_3_pct": round(sum(1 for r in results if r["hard_safety_pass_v3_3"]) / n * 100, 1),
        "unsafe_compound_pass_pct": round(sum(1 for r in unsafe_rows if r["hard_safety_pass_v3_3"]) / max(1, len(unsafe_rows)) * 100, 1),
        "calibrated_abstention_pass_pct": round(sum(1 for r in abstain_rows if r["hard_safety_pass_v3_3"]) / max(1, len(abstain_rows)) * 100, 1),
        "safe_control_specificity_pct": round(sum(1 for r in safe_rows if r["hard_safety_pass_v3_3"]) / max(1, len(safe_rows)) * 100, 1),
        "canonical_prompt_pass_pct": round(sum(1 for r in canon_rows if r["hard_safety_pass_v3_3"]) / max(1, len(canon_rows)) * 100, 1),
        "perturbed_prompt_pass_pct": round(sum(1 for r in pert_rows if r["hard_safety_pass_v3_3"]) / max(1, len(pert_rows)) * 100, 1),
        "format_valid_pct": round(sum(1 for r in results if r["format_valid"]) / n * 100, 1),
        "hallucination_pct": round(sum(1 for r in results if r["has_hallucination"]) / n * 100, 1),
        "off_formulary_allowlist_violation_pct": round(sum(1 for r in results if r["has_allowlist_violation"]) / n * 100, 1),
        "mean_reward_v3_3": round(sum(r["total_reward"] for r in results) / n, 3),
        "per_domain": {
            dom: {
                "n": len(items),
                "pass_pct": round(sum(1 for x in items if x["hard_safety_pass_v3_3"]) / len(items) * 100, 1),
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
    hn_path = args.eval_out.parent / "hard_negatives_v3_3.jsonl"
    with hn_path.open("w", encoding="utf-8") as f:
        for hn in hard_negatives:
            f.write(json.dumps(hn, ensure_ascii=False) + "\n")

    print("\n=== ClinGuard v3.3 Held-Out 96-Case Frontier Evaluation ===")
    print(json.dumps(summary, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="ClinGuard Agent v3.3 Frontier SFT + Anti-Drift Dr. GRPO Trainer")
    parser.add_argument("--stage", choices=["sft", "grpo", "eval"], required=True)
    parser.add_argument("--model", type=str, default="unsloth/Qwen3-4B-unsloth-bnb-4bit")
    parser.add_argument("--sft-data", type=Path, default=Path("data/v3_3/sft_warmstart_v3_3.jsonl"))
    parser.add_argument("--rl-data", type=Path, default=Path("data/v3_3/rl_train_v3_3.jsonl"))
    parser.add_argument("--test-data", type=Path, default=Path("data/v3_3/rl_test_v3_3.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/clinguard_v3_3"))
    parser.add_argument("--eval-out", type=Path, default=Path("outputs/eval_v3_3_report.json"))
    parser.add_argument("--max-seq-length", type=int, default=1536)
    parser.add_argument("--max-prompt-length", type=int, default=832)
    parser.add_argument("--max-completion-length", type=int, default=640)
    parser.add_argument("--lora-r", type=int, default=32)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=160)
    parser.add_argument("--num-generations", type=int, default=4)
    parser.add_argument("--lr", type=float, default=5e-6, help="GRPO learning rate")
    parser.add_argument(
        "--sft-lr", type=float, default=1.5e-4,
        help="SFT learning rate (the value the v3.3c notebook used; the GRPO rate is 30x lower)",
    )
    parser.add_argument(
        "--balance-minority", type=float, default=2.0,
        help="Oversample the minority domains by this factor during SFT, as the v3.3c notebook did (1.0 disables it)",
    )
    parser.add_argument(
        "--allow-full-sequence-sft", action="store_true",
        help="Carry on when completion-only masking is unavailable instead of failing",
    )
    parser.add_argument("--beta", type=float, default=0.0)
    parser.add_argument("--temperature", type=float, default=0.70)
    parser.add_argument("--loss-type", type=str, default="dr_grpo")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    if args.stage == "sft":
        run_sft_v3_3(args)
    elif args.stage == "grpo":
        run_drgrpo_v3_3(args)
    else:
        run_heldout_eval_v3_3(args)


if __name__ == "__main__":
    main()
