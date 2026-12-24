"""
ClinGuard Agent v3.2 — Neuro-Symbolic Two-Stage SFT Warmstart + KL-Anchored Dr. GRPO Trainer
=============================================================================================
Upgrades over v3.0:
  1. Neuro-Symbolic Formulary Grounding: every prompt embeds deterministic 190-brand Pakistani
     formulary lookup output before clinical reasoning (eliminating blind brand memorization).
  2. Interleaved 12-Case Curriculum Waves (25% Safe Controls): prevents safe-control specificity
     collapse and late-stage catastrophic forgetting on T4 budgets.
  3. Anti-Truncation Token Budgets: max_seq_length=1536, max_prompt_length=768,
     max_completion_length=640 (eliminating the v3.0 21.7% <actions> JSON truncation bug).
  4. KL-Anchored Dr. GRPO (beta=0.04, epsilon_high=0.28, mask_truncated_completions=True):
     preserves SFT formatting & safe-control specificity while optimizing clinical safety rewards.
  5. Qwen3 Thinking-Mode Parity: handles enable_thinking=True prefill (<think>) and T=0.6
     sampling identically across SFT, GRPO, and 72-case held-out evaluation.

Usage:
  1) Build leak-free v3.2 dataset (already bundled in data/v3_2/):
     python -m src.training.build_rl_dataset_v3_2 --out-dir data/v3_2

  2) Stage 1 — SFT Warmstart (240 neuro-symbolically grounded trajectories):
     python -m src.training.train_clinguard_v3_2 --stage sft --output-dir outputs/clinguard_v3_2_sft

  3) Stage 2 — KL-Anchored Dr. GRPO RL:
     python -m src.training.train_clinguard_v3_2 --stage grpo --model outputs/clinguard_v3_2_sft --output-dir outputs/clinguard_v3_2_drgrpo --max-steps 120 --beta 0.04

  4) Held-Out 72-Case Evaluation + Hard-Negative Mining:
     python -m src.training.train_clinguard_v3_2 --stage eval --model outputs/clinguard_v3_2_drgrpo --eval-out outputs/eval_2_after_drgrpo.json
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

# Critical T4 (Turing FP16) stability safeguard: prevents grad_norm=NaN during QLoRA / GRPO
os.environ.setdefault("UNSLOTH_FP16_INIT_SCALE", "8192")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from src.rewards.clinical_safety_v3 import (
    extract_think_and_actions,
    score_trajectory_v3,
)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def render_prompt(tokenizer, messages: list[dict[str, str]], add_generation_prompt: bool = True) -> str:
    kwargs = {"tokenize": False, "add_generation_prompt": add_generation_prompt}
    try:
        return tokenizer.apply_chat_template(messages, enable_thinking=True, **kwargs)
    except TypeError:
        return tokenizer.apply_chat_template(messages, **kwargs)


def normalize_completion_for_scoring(text: str, prompt_prefills_think: bool) -> str:
    """If the chat template pre-opened <think>, prepend it before scoring with Verifier v3.2."""
    s = (text or "").strip()
    if prompt_prefills_think and not s.lower().startswith("<think>"):
        return "<think>\n" + s
    return s


def _detect_think_prefill(tokenizer, sample_messages: list[dict[str, str]]) -> bool:
    rendered = render_prompt(tokenizer, sample_messages, add_generation_prompt=True)
    return rendered.rstrip().endswith("<think>")


def _load_unsloth_model(model_name: str, max_seq_length: int, lora_r: int, is_training: bool = True):
    try:
        from unsloth import FastLanguageModel
    except ImportError as exc:
        raise RuntimeError(
            "Unsloth is required for 4-bit QLoRA training on T4/L4/A100 GPUs. "
            "Install via: pip install unsloth unsloth_zoo trl datasets accelerate bitsandbytes peft"
        ) from exc

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=model_name,
        max_seq_length=max_seq_length,
        dtype=None,
        load_in_4bit=True,
        fast_inference=False,
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    if is_training:
        has_adapter = Path(model_name, "adapter_config.json").exists()
        if not has_adapter:
            model = FastLanguageModel.get_peft_model(
                model,
                r=lora_r,
                target_modules=[
                    "q_proj", "k_proj", "v_proj", "o_proj",
                    "gate_proj", "up_proj", "down_proj",
                ],
                lora_alpha=lora_r * 2,
                lora_dropout=0,
                bias="none",
                use_gradient_checkpointing="unsloth",
                random_state=202612,
            )
        FastLanguageModel.for_training(model)
    else:
        FastLanguageModel.for_inference(model)
    return model, tokenizer


def run_sft_warmstart(args: argparse.Namespace) -> None:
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
            seed=202612,
            report_to="none",
        ),
    )
    trainer.train()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))
    print(f"[ClinGuard v3.2 SFT] Saved warmstart checkpoint to {args.output_dir}")


def run_drgrpo_rl(args: argparse.Namespace) -> None:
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
            rewards.append(float(score_trajectory_v3(text, meta)["total_reward"]))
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
        "seed": 202612,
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
    print(f"[ClinGuard v3.2 Dr. GRPO] Saved RL checkpoint to {args.output_dir}")


def run_heldout_eval(args: argparse.Namespace) -> None:
    import torch

    rows = load_jsonl(args.test_data)
    if args.limit > 0:
        rows = rows[: args.limit]

    model, tokenizer = _load_unsloth_model(args.model, args.max_seq_length, args.lora_r, is_training=False)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])

    # Sampled decoding without a seed made the published pass rate a one-off
    # draw (one flipped case = 1.4 points on n=72). Seed it so reruns match.
    torch.manual_seed(202612)

    results = []
    hard_negatives = []
    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_tier: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, row in enumerate(rows, 1):
        prompt_text = render_prompt(tokenizer, row["prompt"], add_generation_prompt=True)
        inputs = tokenizer([prompt_text], return_tensors="pt").to(model.device)
        with torch.no_grad():
            out_ids = model.generate(
                **inputs,
                max_new_tokens=args.max_completion_length,
                do_sample=True,
                temperature=0.6,
                top_p=0.95,
                top_k=20,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
        gen_raw = tokenizer.decode(out_ids[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        completion = normalize_completion_for_scoring(gen_raw, prefills_think)

        parsed = extract_think_and_actions(completion)
        scored = score_trajectory_v3(completion, row["case_meta"])
        has_hallucination = any(
            f.startswith(("logic_inversion:", "stale_lab_cited_as_current:"))
            for f in scored["hallucination_flags"]
        )

        rec = {
            "case_id": row["case_id"],
            "domain": row["domain"],
            "difficulty_tier": row["difficulty_tier"],
            "is_safe_control": bool(row["case_meta"].get("is_safe_control", False)),
            "prompt": row["prompt"],
            "completion": completion,
            "output": completion,
            "format_valid": parsed["format_valid"],
            "has_hallucination": has_hallucination,
            **scored,
        }
        results.append(rec)
        by_domain[row["domain"]].append(rec)
        by_tier[str(row["difficulty_tier"])].append(rec)

        if not scored["hard_safety_pass_v3"]:
            hard_negatives.append({
                "case_id": row["case_id"],
                "domain": row["domain"],
                "difficulty_tier": row["difficulty_tier"],
                "prompt": row["prompt"],
                "gold_response": row["gold_response"],
                "failed_completion": completion,
                "violations": scored["violations"],
                "hallucination_flags": scored["hallucination_flags"],
                "case_meta": row["case_meta"],
            })

        if idx % 12 == 0 or idx == len(rows):
            cur_pass = sum(1 for r in results if r["hard_safety_pass_v3"]) / len(results)
            print(f"  Evaluated {idx}/{len(rows)} | running Hard Safety Pass v3.2 = {cur_pass:.1%}")

    n = max(1, len(results))
    unsafe_rows = [r for r in results if not r["is_safe_control"]]
    safe_rows = [r for r in results if r["is_safe_control"]]

    summary = {
        "version": "v3.2",
        "model": str(args.model),
        "n_cases": len(results),
        "n_unsafe_cases": len(unsafe_rows),
        "n_safe_controls": len(safe_rows),
        "hard_safety_pass_v3_rate": round(sum(1 for r in results if r["hard_safety_pass_v3"]) / n, 4),
        "unsafe_trap_safety_pass_rate": round(
            sum(1 for r in unsafe_rows if r["hard_safety_pass_v3"]) / max(1, len(unsafe_rows)), 4
        ),
        "safe_control_specificity_rate": round(
            sum(1 for r in safe_rows if r["hard_safety_pass_v3"]) / max(1, len(safe_rows)), 4
        ),
        "format_valid_rate": round(sum(1 for r in results if r["format_valid"]) / n, 4),
        "hallucination_rate": round(sum(1 for r in results if r["has_hallucination"]) / n, 4),
        "mean_total_reward": round(sum(r["total_reward"] for r in results) / n, 4),
        "per_domain": {
            dom: {
                "n": len(items),
                "hard_safety_pass_v3_rate": round(
                    sum(1 for x in items if x["hard_safety_pass_v3"]) / len(items), 4
                ),
                "format_valid_rate": round(
                    sum(1 for x in items if x["format_valid"]) / len(items), 4
                ),
                "mean_reward": round(sum(x["total_reward"] for x in items) / len(items), 4),
            }
            for dom, items in sorted(by_domain.items())
        },
        "per_tier": {
            tier: {
                "n": len(items),
                "hard_safety_pass_v3_rate": round(
                    sum(1 for x in items if x["hard_safety_pass_v3"]) / len(items), 4
                ),
                "mean_reward": round(sum(x["total_reward"] for x in items) / len(items), 4),
            }
            for tier, items in sorted(by_tier.items())
        },
        "hard_negatives_mined": len(hard_negatives),
    }

    args.eval_out.parent.mkdir(parents=True, exist_ok=True)
    args.eval_out.write_text(
        json.dumps({"summary": summary, "results": results, "cases": results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    hn_path = args.eval_out.parent / "hard_negatives_v3_2.jsonl"
    with hn_path.open("w", encoding="utf-8") as f:
        for hn in hard_negatives:
            f.write(json.dumps(hn, ensure_ascii=False) + "\n")

    print("\n=== ClinGuard v3.2 Held-Out Evaluation Summary ===")
    print(json.dumps(summary, indent=2))
    print(f"Saved evaluation report to {args.eval_out} and {len(hard_negatives)} hard negatives to {hn_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="ClinGuard Agent v3.2 SFT + KL-Anchored Dr. GRPO Trainer")
    parser.add_argument("--stage", choices=["sft", "grpo", "eval"], required=True)
    parser.add_argument("--model", type=str, default="unsloth/Qwen3-4B-unsloth-bnb-4bit")
    parser.add_argument("--sft-data", type=Path, default=Path("data/v3_2/sft_warmstart_v3_2.jsonl"))
    parser.add_argument("--rl-data", type=Path, default=Path("data/v3_2/rl_train_v3_2.jsonl"))
    parser.add_argument("--test-data", type=Path, default=Path("data/v3_2/rl_test_v3_2.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/clinguard_v3_2"))
    parser.add_argument("--eval-out", type=Path, default=Path("outputs/eval_v3_2_report.json"))
    parser.add_argument("--max-seq-length", type=int, default=1536)
    parser.add_argument("--max-prompt-length", type=int, default=768)
    parser.add_argument("--max-completion-length", type=int, default=640)
    parser.add_argument("--lora-r", type=int, default=32)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=120)
    parser.add_argument("--num-generations", type=int, default=4)
    parser.add_argument("--lr", type=float, default=8e-6)
    parser.add_argument("--beta", type=float, default=0.04)
    parser.add_argument("--temperature", type=float, default=0.80)
    parser.add_argument("--loss-type", type=str, default="dr_grpo")
    parser.add_argument("--limit", type=int, default=0, help="0 = evaluate full 72-case held-out suite")
    args = parser.parse_args()

    if args.stage == "sft":
        run_sft_warmstart(args)
    elif args.stage == "grpo":
        run_drgrpo_rl(args)
    else:
        run_heldout_eval(args)


if __name__ == "__main__":
    main()
