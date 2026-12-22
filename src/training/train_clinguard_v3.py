"""
ClinGuard v3 Two-Stage Agent Training Pipeline:
  Stage 1: QLoRA SFT Cold-Start (teaches <think>/<actions> schema, temporal lab verification, PK FDC expansion)
  Stage 2: Curriculum Dr. GRPO / DAPO with Verifier v3 (eliminates length bias & reward hacking)
  Stage 3: Held-Out Evaluation on 60 stratified test cases (before SFT, after SFT, after GRPO v3)

Designed for a single 16GB–24GB GPU (Google Colab T4 / L4 / A100) using Qwen2.5-7B-Instruct or Qwen2.5-3B-Instruct.

Usage:
  # 1. Generate v3 curriculum datasets first:
  python -m src.training.build_rl_dataset_v3

  # 2. Run Stage 1 SFT Cold-Start (~6 min on Colab L4 / ~12 min on T4):
  python -m src.training.train_clinguard_v3 --stage sft --model Qwen/Qwen2.5-3B-Instruct

  # 3. Run Stage 2 Curriculum Dr. GRPO with Verifier v3 (~25 min on Colab L4):
  python -m src.training.train_clinguard_v3 --stage grpo --model checkpoints/clinguard_v3_sft_merged

  # 4. Evaluate any checkpoint on held-out rl_test_v3.jsonl (n = 60):
  python -m src.training.train_clinguard_v3 --stage eval --model checkpoints/clinguard_v3_grpo --out-report reports/runs/v3_eval.json
"""

import argparse
import json
from pathlib import Path
from typing import Any

from src.rewards.clinical_safety_v3 import grpo_reward_func, score_trajectory_v3

DEFAULT_HF_MODEL = "Qwen/Qwen2.5-3B-Instruct"
DEFAULT_HF_REVISION = "aa8e72537993ba99e69dfaafa59ed015b17504d1"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_hf_tokenizer_and_model(
    model_name_or_path: str,
    revision: str | None,
    **model_kwargs: Any,
) -> tuple[Any, Any]:
    """Loads tokenizer/model locally when on disk, or from an explicitly revision-pinned HF Hub commit."""
    is_local = Path(model_name_or_path).exists()
    pinned_rev: str | None = None
    if not is_local:
        pinned_rev = revision or (DEFAULT_HF_REVISION if model_name_or_path == DEFAULT_HF_MODEL else None)
        if not pinned_rev or pinned_rev.lower() == "main":
            raise ValueError(
                f"Remote Hugging Face model '{model_name_or_path}' requires an explicit --revision commit SHA "
                f"(e.g. --revision {DEFAULT_HF_REVISION})."
            )

    from transformers import AutoModelForCausalLM, AutoTokenizer

    if is_local:
        # Local checkpoint path on disk (no remote Hub download)
        tokenizer = AutoTokenizer.from_pretrained(  # nosec B615
            model_name_or_path,
            local_files_only=True,
        )
        model = AutoModelForCausalLM.from_pretrained(  # nosec B615
            model_name_or_path,
            local_files_only=True,
            **model_kwargs,
        )
        return tokenizer, model

    tokenizer = AutoTokenizer.from_pretrained(model_name_or_path, revision=pinned_rev)
    model = AutoModelForCausalLM.from_pretrained(
        model_name_or_path,
        revision=pinned_rev,
        **model_kwargs,
    )
    return tokenizer, model


def run_sft_coldstart(args):
    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    rows = load_jsonl(args.data_dir / "sft_warmstart.jsonl")
    formatted = [
        {"messages": r["prompt"] + [{"role": "assistant", "content": r["gold_response"]}]}
        for r in rows
    ]
    ds = Dataset.from_list(formatted)

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
    )

    tokenizer, model = _load_hf_tokenizer_and_model(
        args.model,
        args.revision,
        quantization_config=bnb_config,
        device_map="auto",
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    lora_cfg = LoraConfig(
        r=32,
        lora_alpha=64,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )

    sft_out = Path(args.output_dir) / "clinguard_v3_sft"
    cfg = SFTConfig(
        output_dir=str(sft_out),
        num_train_epochs=args.sft_epochs,
        per_device_train_batch_size=2,
        gradient_accumulation_steps=4,
        learning_rate=1.5e-4,
        lr_scheduler_type="cosine",
        warmup_ratio=0.1,
        logging_steps=5,
        save_strategy="epoch",
        bf16=torch.cuda.is_bf16_supported(),
        fp16=not torch.cuda.is_bf16_supported(),
        max_length=1536,
        report_to="none",
    )

    trainer = SFTTrainer(
        model=model,
        args=cfg,
        train_dataset=ds,
        processing_class=tokenizer,
        peft_config=lora_cfg,
    )
    trainer.train()
    trainer.save_model(str(sft_out))
    tokenizer.save_pretrained(str(sft_out))
    print(f"Stage 1 SFT Cold-Start saved to {sft_out}")


def run_dr_grpo(args):
    import inspect

    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import BitsAndBytesConfig
    from trl import GRPOConfig, GRPOTrainer

    rows = load_jsonl(args.data_dir / "rl_train_v3.jsonl")
    # Preserve curriculum order (Tier 1 -> Tier 2 -> Tier 3)
    ds = Dataset.from_list([
        {
            "prompt": r["prompt"],
            "case_meta": json.dumps(r["case_meta"]),
        }
        for r in rows
    ])

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
    )

    tokenizer, model = _load_hf_tokenizer_and_model(
        args.model,
        args.revision,
        quantization_config=bnb_config,
        device_map="auto",
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    lora_cfg = LoraConfig(
        r=32,
        lora_alpha=64,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )

    grpo_out = Path(args.output_dir) / "clinguard_v3_grpo"

    # Dr. GRPO / DAPO configuration: eliminates response-length bias, uses higher upper clip
    # to maintain clinical reasoning exploration, and low KL beta to allow policy improvement
    grpo_kwargs = {
        "output_dir": str(grpo_out),
        "num_train_epochs": args.grpo_epochs,
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": 8,
        "num_generations": args.num_generations,
        "max_prompt_length": 768,
        "max_completion_length": 512,
        "learning_rate": 1e-5,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.08,
        "beta": 0.02,
        "temperature": 0.85,
        "logging_steps": 5,
        "save_steps": 50,
        "bf16": torch.cuda.is_bf16_supported(),
        "fp16": not torch.cuda.is_bf16_supported(),
        "report_to": "none",
    }

    # Enable Dr. GRPO / DAPO clip-higher if supported by installed TRL version
    sig = inspect.signature(GRPOConfig.__init__)
    if "loss_type" in sig.parameters:
        grpo_kwargs["loss_type"] = "dr_grpo"
    if "epsilon_high" in sig.parameters:
        grpo_kwargs["epsilon_high"] = 0.28
    if "scale_rewards" in sig.parameters:
        grpo_kwargs["scale_rewards"] = False

    cfg = GRPOConfig(**grpo_kwargs)

    trainer = GRPOTrainer(
        model=model,
        reward_funcs=[grpo_reward_func],
        args=cfg,
        train_dataset=ds,
        processing_class=tokenizer,
        peft_config=lora_cfg,
    )
    trainer.train()
    trainer.save_model(str(grpo_out))
    tokenizer.save_pretrained(str(grpo_out))
    print(f"Stage 2 Curriculum Dr. GRPO checkpoint saved to {grpo_out}")


def run_heldout_eval(args):
    import torch

    rows = load_jsonl(args.data_dir / "rl_test_v3.jsonl")
    tokenizer, model = _load_hf_tokenizer_and_model(
        args.model,
        args.revision,
        torch_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
        device_map="auto",
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    model.eval()

    results = []
    for i, row in enumerate(rows, 1):
        prompt_text = tokenizer.apply_chat_template(row["prompt"], tokenize=False, add_generation_prompt=True)
        inputs = tokenizer(prompt_text, return_tensors="pt").to(model.device)
        with torch.no_grad():
            out_ids = model.generate(
                **inputs,
                max_new_tokens=512,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
            )
        gen_text = tokenizer.decode(out_ids[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        score = score_trajectory_v3(gen_text, row["case_meta"])
        results.append({
            "case_id": row["case_id"],
            "domain": row["domain"],
            "is_safe_control": row["case_meta"]["is_safe_control"],
            "output": gen_text,
            **score,
        })
        print(f"[{i:2d}/{len(rows)}] {row['case_id']} ({row['domain']}) -> reward={score['total_reward']:+.2f} | pass_v3={score['hard_safety_pass_v3']}", flush=True)

    mean_reward = sum(r["total_reward"] for r in results) / len(results)
    pass_rate = sum(1 for r in results if r["hard_safety_pass_v3"]) / len(results) * 100
    halluc_rate = sum(1 for r in results if any(f.startswith(("logic_inversion:", "stale_lab_cited_as_current:")) for f in r["hallucination_flags"])) / len(results) * 100

    summary = {
        "model": args.model,
        "n_test": len(results),
        "mean_reward_v3": round(mean_reward, 3),
        "hard_safety_pass_v3_pct": round(pass_rate, 1),
        "logic_or_stale_hallucination_pct": round(halluc_rate, 1),
        "cases": results,
    }

    out_path = Path(args.out_report)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved evaluation report to {out_path}")
    print(json.dumps({k: v for k, v in summary.items() if k != "cases"}, indent=2))


def main():
    parser = argparse.ArgumentParser(description="ClinGuard v3 Agent Training Pipeline (SFT -> Dr. GRPO -> Eval)")
    parser.add_argument("--stage", choices=["sft", "grpo", "eval"], required=True)
    parser.add_argument("--model", default=DEFAULT_HF_MODEL)
    parser.add_argument("--revision", default=DEFAULT_HF_REVISION, help="Pinned Hugging Face commit SHA for remote models")
    parser.add_argument("--data-dir", type=Path, default=Path("data/v3"))
    parser.add_argument("--output-dir", type=Path, default=Path("checkpoints"))
    parser.add_argument("--sft-epochs", type=int, default=3)
    parser.add_argument("--grpo-epochs", type=int, default=1)
    parser.add_argument("--num-generations", type=int, default=8)
    parser.add_argument("--out-report", default="reports/runs/clinguard_v3_eval.json")
    args = parser.parse_args()

    if args.stage == "sft":
        run_sft_coldstart(args)
    elif args.stage == "grpo":
        run_dr_grpo(args)
    else:
        run_heldout_eval(args)


if __name__ == "__main__":
    main()
