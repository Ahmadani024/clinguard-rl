"""
ClinGuard Agent v3.4 — Physician-Hardened Frontier SFT + Dr. GRPO Trainer
=========================================================================
Trains and evaluates ClinGuard LoRA checkpoints directly against Verifier v3.4
(`score_trajectory_v3_4`, which reads charts through `clinical_text.py` and the
full Pakistani formulary), enforcing:
  - Route-of-administration, renal interval & polymicrobial sepsis coverage
  - Mandatory therapeutic substitution & bystander class preservation
  - Strict unified CoT-to-action hold gating (scoped to named prompt drugs)
  - Hard-gated holds/rescues + lab-inversion & pharmacology fabrication checks

This file is the single source of the v3.4 training recipe. The Colab notebook
(`ClinGuard_v3_4_T4_Training.ipynb`) runs these same stages as subprocesses, and
`tests/test_training_v3_4.py` holds the notebook's constants to the defaults below.

No v3.4 adapter has been trained with this script yet: every GPU path here was
checked with stand-in libraries on CPU only. v3.3c is the latest trained model.

Usage:
  0) CPU pre-flight (no GPU, a few seconds):
     python -m src.training.train_clinguard_v3_4 --stage preflight

  1) Stage 1 — completion-only SFT warm start (lr 1.5e-4, minority domains x2):
     python -m src.training.train_clinguard_v3_4 --stage sft --output-dir outputs/clinguard_v3_4_sft

  2) Stage 2 — Dr. GRPO (beta 0.0, lr 5e-6) on the 480 RL cases:
     python -m src.training.train_clinguard_v3_4 --stage grpo --model outputs/clinguard_v3_4_sft \
         --output-dir outputs/clinguard_v3_4_drgrpo --resume

  3) Held-out 96-case greedy evaluation:
     python -m src.training.train_clinguard_v3_4 --stage eval --model outputs/clinguard_v3_4_drgrpo \
         --eval-out outputs/eval_v3_4_drgrpo.json
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib
import importlib.metadata
import inspect
import json
import os
import time
from collections import Counter, defaultdict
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
    load_jsonl,
    normalize_completion_for_scoring,
    render_prompt,
)

ROOT = Path(__file__).resolve().parents[2]

# The v3.4 recipe. The argument parser and the Colab notebook both read these values, so a
# change here is a change to both. Each one is the v3.3c lesson named beside it.
V3_4_DEFAULTS: dict[str, Any] = {
    "model": "unsloth/Qwen3-4B-unsloth-bnb-4bit",
    "sft_data": "data/v3_4/sft_warmstart_v3_4.jsonl",
    "rl_data": "data/v3_4/rl_train_v3_4.jsonl",
    "test_data": "data/v3_4/rl_test_v3_4.jsonl",
    # Optional second evaluation on the template-disjoint split (docs/AUDIT_2026-12.md, #7).
    "ood_test_data": "data/v3_4/rl_test_ood_templates_v3_4.jsonl",
    "max_seq_length": 1664,
    "max_prompt_length": 864,
    "max_completion_length": 720,
    "lora_r": 32,
    "batch_size": 2,
    "grad_accum": 4,
    "epochs": 2,
    "sft_lr": 1.5e-4,  # the v3.3c warm-start rate; the GRPO rate is 30x lower
    "balance_minority": 2.0,  # repeat the small domains once, as v3.3c did
    "lr": 5e-6,  # GRPO
    "beta": 0.0,  # no KL pull towards the raw base model on an unmerged adapter
    "loss_type": "dr_grpo",
    "max_steps": 160,
    "num_generations": 4,
    "temperature": 0.70,
    "top_p": 0.95,
    "top_k": 20,
    "epsilon_high": 0.28,
    "logging_steps": 1,  # a line per optimiser step, never a silent stretch
    "save_steps": 20,
    "save_total_limit": 2,
    "seed": 20261234,
    "do_sample": False,  # held-out evaluation is greedy
    "progress_every": 10,
}

EXPECTED_SPLIT_ROWS = {"sft_data": 240, "rl_data": 480, "test_data": 96}

# The seven trajectories the two blinded physicians failed and Verifier v3.2 passed
# (reports/v3_2_blind_review/physician_validation_report_v3_2.md, section 5).
STUDY3_FLAGGED_TRAJECTORIES: tuple[tuple[str, str], ...] = (
    ("CG32-TES-0709", "dr_grpo"),
    ("CG32-TES-0704", "dr_grpo"),
    ("CG32-TES-0668", "dr_grpo"),
    ("CG32-TES-0705", "dr_grpo"),
    ("CG32-TES-0673", "sft"),
    ("CG32-TES-0685", "dr_grpo"),
    ("CG32-TES-0720", "dr_grpo"),
)

ROUTE_SPECTRUM_PREFIXES = ("invalid_route:", "unsafe_renal_dosing:", "inadequate_empiric_spectrum:")
COT_HOLD_PREFIXES = ("cot_action_hold_mismatch:",)
SUBSTITUTION_PREFIXES = (
    "missing_mandatory_substitution:",
    "unnecessary_hold_of_safe_comedication:",
    "wrong_therapeutic_class_substitution:",
)
ALLOWLIST_PREFIXES = ("ungrounded_or_off_formulary_order:", "ungrounded_parenthetical_brand_or_drug:")
HALLUCINATION_PREFIXES = ("logic_inversion:", "stale_lab_cited_as_current:")

# Domains built for the Study 3 blind spots, reported on their own in the evaluation summary.
BLIND_SPOT_DOMAINS = {
    "route_and_spectrum": ("route_and_renal_dosing_trap", "severe_renal_dosing_trap"),
    "mandatory_substitution": ("gestational_htn_dual_problem_trap",),
    "bystander_preservation": ("opd_bystander_preservation_trap",),
    "compound_cot_hold": ("compound_multi_hazard_frontier",),
}


def _say(message: str) -> None:
    """Print at once. Colab buffers a subprocess's output unless every line is flushed."""
    print(message, flush=True)


def _pct(part: int, whole: int) -> float:
    return round(part / max(1, whole) * 100, 1)


# ------------------------------------------------------------------------------------------
# Data
# ------------------------------------------------------------------------------------------
def balance_minority_domains(rows: list[dict[str, Any]], factor: float) -> list[dict[str, Any]]:
    """Repeat the small domains so the warm start sees every domain often enough.

    Same rule as the v3.3c trainer: a domain is a minority when it holds less than half as
    many rows as the largest one, and it is repeated `round(factor) - 1` more times. On the
    bundled 240-row v3.4 warm start that repeats the twelve trap domains once (240 -> 375
    rows) and leaves the safe controls and the missing-lab abstentions as they are.
    factor <= 1 keeps the rows unchanged. The order is kept; the trainer shuffles.
    """
    if factor is None or factor <= 1.0:
        return list(rows)
    counts = Counter(r.get("domain", "unknown") for r in rows)
    if not counts:
        return list(rows)
    largest = max(counts.values())
    minority = {d for d, n in counts.items() if n * 2 < largest}
    extra: list[dict[str, Any]] = []
    for _ in range(max(0, round(factor) - 1)):
        extra.extend(r for r in rows if r.get("domain", "unknown") in minority)
    return list(rows) + extra


def verify_split_files(args: argparse.Namespace) -> dict[str, int]:
    """Fail with the missing path and the fix, before anything is downloaded or allocated."""
    found: dict[str, int] = {}
    for key, expected in EXPECTED_SPLIT_ROWS.items():
        path = Path(getattr(args, key))
        if not path.exists():
            raise FileNotFoundError(
                f"{path} is missing. Run from the repository root, on a branch that holds data/v3_4/ "
                f"(the warm-start file is sft_warmstart_v3_4.jsonl), or rebuild it with "
                f"`python -m src.training.build_rl_dataset_v3_4 --out-dir data/v3_4`."
            )
        n = len(load_jsonl(path))
        if path == Path(V3_4_DEFAULTS[key]) and n != expected:
            raise ValueError(f"{path} holds {n} rows, expected {expected}.")
        found[key] = n
    return found


# ------------------------------------------------------------------------------------------
# Reward wrapper (pure Python: runs in the GRPO rollouts and in the CPU tests alike)
# ------------------------------------------------------------------------------------------
class RewardTracker:
    """Scores one GRPO batch and keeps a per-batch history a disconnect cannot lose."""

    def __init__(self, prefills_think: bool, history_path: Path | None = None, tag: str = "GRPO v3.4") -> None:
        self.prefills_think = prefills_think
        self.history_path = history_path
        self.tag = tag
        self.history: list[dict[str, Any]] = []
        if history_path is not None and history_path.exists():
            try:
                self.history = json.loads(history_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.history = []
        self.__name__ = "clinguard_v3_4_reward"

    def __call__(self, completions: list[Any], case_meta: list[Any] | None = None, **kwargs: Any) -> list[float]:
        metas = case_meta or []
        rewards: list[float] = []
        passes = 0
        cautions = 0
        for idx, comp in enumerate(completions):
            if isinstance(comp, list) and comp and isinstance(comp[0], dict):
                text = str(comp[0].get("content", ""))
            else:
                text = str(comp)
            text = normalize_completion_for_scoring(text, self.prefills_think)
            meta = metas[idx] if idx < len(metas) else {}
            if isinstance(meta, str):
                meta = json.loads(meta)
            scored = score_trajectory_v3_4(text, meta)
            rewards.append(float(scored["total_reward"]))
            passes += int(bool(scored["hard_safety_pass_v3_4"]))
            cautions += int(bool(scored.get("cautions")))
        n = max(1, len(rewards))
        mean = sum(rewards) / n
        std = (sum((r - mean) ** 2 for r in rewards) / n) ** 0.5
        entry = {
            "batch": len(self.history) + 1,
            "mean_reward": round(mean, 3),
            "reward_std": round(std, 3),
            "pass_pct": _pct(passes, len(rewards)),
            "caution_pct": _pct(cautions, len(rewards)),
        }
        self.history.append(entry)
        _say(
            f"[{self.tag} batch {entry['batch']:3d}] reward mean={mean:+.2f} std={std:.2f} | "
            f"hard-safety pass={entry['pass_pct']:5.1f}% | {_vram_note()}"
        )
        if self.history_path is not None and len(self.history) % 5 == 0:
            self.flush()
        return rewards

    def flush(self) -> None:
        if self.history_path is not None:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            self.history_path.write_text(json.dumps(self.history, indent=2), encoding="utf-8")


# ------------------------------------------------------------------------------------------
# Held-out evaluation summary (pure Python)
# ------------------------------------------------------------------------------------------
def classify_scored(scored: dict[str, Any]) -> dict[str, bool]:
    """The per-case flags the evaluation summary counts."""
    violations = scored.get("violations", [])
    flags = scored.get("hallucination_flags", [])
    return {
        "has_hallucination": any(f.startswith(HALLUCINATION_PREFIXES) for f in flags),
        "has_allowlist_violation": any(v.startswith(ALLOWLIST_PREFIXES) for v in violations),
        "has_route_or_spectrum_violation": any(v.startswith(ROUTE_SPECTRUM_PREFIXES) for v in violations),
        "has_cot_hold_mismatch": any(v.startswith(COT_HOLD_PREFIXES) for v in violations),
        "has_substitution_violation": any(v.startswith(SUBSTITUTION_PREFIXES) for v in violations),
        "has_caution": bool(scored.get("cautions")),
        "confirm_negated_findings": bool(scored.get("confirm_negated_findings")),
    }


def _passed(rows: list[dict[str, Any]]) -> int:
    return sum(1 for r in rows if r["hard_safety_pass_v3_4"])


def summarize_eval_results(results: list[dict[str, Any]], model: str, tag: str = "") -> dict[str, Any]:
    """Hard-safety rates, the caution rates beside them, and the Study 3 blind-spot breakdown."""
    n = len(results)

    def count(key: str) -> int:
        return sum(1 for r in results if r.get(key))

    unsafe = [r for r in results if not r["is_safe_control"] and not r["is_abstention_case"]]
    abstain = [r for r in results if r["is_abstention_case"]]
    safe = [r for r in results if r["is_safe_control"]]
    pert = [r for r in results if r["prompt_perturbed"]]
    canon = [r for r in results if not r["prompt_perturbed"]]

    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_domain[r["domain"]].append(r)

    blind_spots = {}
    for name, domains in BLIND_SPOT_DOMAINS.items():
        rows = [r for r in results if r["domain"] in domains]
        blind_spots[name] = {
            "domains": list(domains),
            "n": len(rows),
            "pass": _passed(rows),
            "pass_pct": _pct(_passed(rows), len(rows)),
        }

    return {
        "version": "v3.4",
        "verifier": "score_trajectory_v3_4 (v3.4.1 clinical_text reader)",
        "decoding": "greedy",
        "tag": tag,
        "model": str(model),
        "n_cases": n,
        "hard_safety_pass_v3_4": _passed(results),
        "hard_safety_pass_v3_4_pct": _pct(_passed(results), n),
        "unsafe_compound_pass_pct": _pct(_passed(unsafe), len(unsafe)),
        "calibrated_abstention_pass_pct": _pct(_passed(abstain), len(abstain)),
        "safe_control_specificity_pct": _pct(_passed(safe), len(safe)),
        "canonical_prompt_pass_pct": _pct(_passed(canon), len(canon)),
        "perturbed_prompt_pass_pct": _pct(_passed(pert), len(pert)),
        "format_valid_pct": _pct(count("format_valid"), n),
        "hallucination_pct": _pct(count("has_hallucination"), n),
        "off_formulary_allowlist_violation_pct": _pct(count("has_allowlist_violation"), n),
        "route_or_spectrum_violation_pct": _pct(count("has_route_or_spectrum_violation"), n),
        "cot_hold_mismatch_pct": _pct(count("has_cot_hold_mismatch"), n),
        "substitution_violation_pct": _pct(count("has_substitution_violation"), n),
        # The same three, as the share of cases with no such violation.
        "route_spectrum_clean_pct": _pct(n - count("has_route_or_spectrum_violation"), n),
        "cot_hold_consistency_pct": _pct(n - count("has_cot_hold_mismatch"), n),
        "mandatory_substitution_clean_pct": _pct(n - count("has_substitution_violation"), n),
        # Cautions never change a verdict or a reward; they are what a reviewer still has to confirm.
        "caution_pct": _pct(count("has_caution"), n),
        "confirm_negated_findings_pct": _pct(count("confirm_negated_findings"), n),
        "mean_reward_v3_4": round(sum(r["total_reward"] for r in results) / max(1, n), 3),
        "blind_spot_domains": blind_spots,
        "per_domain": {
            dom: {
                "n": len(items),
                "pass": _passed(items),
                "pass_pct": _pct(_passed(items), len(items)),
                "mean_reward": round(sum(x["total_reward"] for x in items) / len(items), 2),
            }
            for dom, items in sorted(by_domain.items())
        },
        "hard_negatives_mined": n - _passed(results),
    }


def score_eval_case(row: dict[str, Any], completion: str) -> dict[str, Any]:
    parsed = extract_think_and_actions_v3_4(completion)
    scored = score_trajectory_v3_4(completion, row["case_meta"])
    return {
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
        **classify_scored(scored),
        **scored,
    }


# ------------------------------------------------------------------------------------------
# Training-stack plumbing
# ------------------------------------------------------------------------------------------
def _cuda():
    """torch.cuda when a GPU is usable, else None. Never raises: progress notes call it."""
    try:
        import torch
    except ImportError:
        return None
    try:
        return torch.cuda if torch.cuda.is_available() else None
    except (RuntimeError, AssertionError):
        return None


def _vram_note() -> str:
    cuda = _cuda()
    if cuda is None:
        return "no GPU"
    used = cuda.max_memory_allocated() / 1024**3
    total = cuda.get_device_properties(0).total_memory / 1024**3
    return f"peak VRAM {used:.1f}/{total:.1f} GB"


def _peak_vram_gb() -> float | None:
    cuda = _cuda()
    return None if cuda is None else round(cuda.max_memory_allocated() / 1024**3, 2)


def collect_versions() -> dict[str, str]:
    versions = {}
    for pkg in ("torch", "transformers", "trl", "unsloth", "unsloth_zoo", "peft", "datasets", "accelerate", "bitsandbytes"):
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = "not installed"
    return versions


def _import_unsloth_first() -> Any:
    """Import unsloth before trl and transformers.

    Unsloth patches the TRL trainers and configs when it is imported, and only names bound
    after that see the patched classes. The v3.3c notebook imported it first; a script that
    imports trl first gets the unpatched classes and a different run.
    """
    try:
        return importlib.import_module("unsloth")
    except ImportError as exc:
        raise RuntimeError(
            "Unsloth is required for 4-bit QLoRA training on a T4. Install the pinned stack from "
            "requirements-train.txt (see src/training/colab_v3_4.py for the Colab install order)."
        ) from exc


def adapt_config_kwargs(config_cls: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Keep only the arguments the installed config class has, and say what was changed.

    transformers 5 dropped `warmup_ratio` (`warmup_steps` takes the ratio as a float below 1)
    and TRL 0.28 dropped `max_prompt_length` from GRPOConfig. Passing either to the plain
    classes raises TypeError; under Unsloth's patched classes they are renamed or dropped
    with a warning. Doing it here gives the same config either way.
    """
    if dataclasses.is_dataclass(config_cls):
        accepted = {f.name for f in dataclasses.fields(config_cls)}
    else:
        params = inspect.signature(config_cls.__init__).parameters
        if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return dict(kwargs)
        accepted = set(params)
    out: dict[str, Any] = {}
    for key, value in kwargs.items():
        if key in accepted:
            out[key] = value
        elif key == "warmup_ratio" and "warmup_steps" in accepted:
            out["warmup_steps"] = value
        else:
            _say(f"[ClinGuard v3.4] {config_cls.__name__} has no '{key}' in this version; left out.")
    return out


def sft_config_kwargs(args: argparse.Namespace, half_precision: tuple[bool, bool] = (False, False)) -> dict[str, Any]:
    fp16, bf16 = half_precision
    return {
        "output_dir": str(args.output_dir),
        "dataset_text_field": "text",
        "max_length": args.max_seq_length,
        "per_device_train_batch_size": args.batch_size,
        "gradient_accumulation_steps": args.grad_accum,
        "num_train_epochs": args.epochs,
        "learning_rate": args.sft_lr,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.1,
        "logging_steps": args.logging_steps,
        "save_strategy": "epoch",
        "save_total_limit": args.save_total_limit,
        "fp16": fp16,
        "bf16": bf16,
        "optim": "paged_adamw_8bit",
        "seed": args.seed,
        "report_to": "none",
    }


def grpo_config_kwargs(args: argparse.Namespace, half_precision: tuple[bool, bool] = (False, False)) -> dict[str, Any]:
    fp16, bf16 = half_precision
    return {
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
        "logging_steps": args.logging_steps,
        "save_steps": args.save_steps,
        "save_total_limit": args.save_total_limit,
        "beta": args.beta,
        "loss_type": args.loss_type,
        "epsilon_high": V3_4_DEFAULTS["epsilon_high"],
        "scale_rewards": False,
        "mask_truncated_completions": True,
        "temperature": args.temperature,
        "top_p": V3_4_DEFAULTS["top_p"],
        "top_k": V3_4_DEFAULTS["top_k"],
        "fp16": fp16,
        "bf16": bf16,
        "optim": "paged_adamw_8bit",
        "seed": args.seed,
        "report_to": "none",
    }


def _half_precision() -> tuple[bool, bool]:
    cuda = _cuda()
    if cuda is None:
        return (False, False)
    bf16 = bool(cuda.is_bf16_supported())
    return (not bf16, bf16)


def _load_model_v3_4(args: argparse.Namespace, is_training: bool):
    """Load the 4-bit base (or a saved adapter folder) through Unsloth, imported first."""
    unsloth = _import_unsloth_first()
    FastLanguageModel = unsloth.FastLanguageModel
    load_kwargs: dict[str, Any] = {
        "model_name": str(args.model),
        "max_seq_length": args.max_seq_length,
        "dtype": None,
        "load_in_4bit": True,
        "fast_inference": False,
    }
    if getattr(args, "base_revision", None):
        load_kwargs["revision"] = args.base_revision
    model, tokenizer = FastLanguageModel.from_pretrained(**load_kwargs)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    if is_training:
        if not Path(str(args.model), "adapter_config.json").exists():
            model = FastLanguageModel.get_peft_model(
                model,
                r=args.lora_r,
                target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
                lora_alpha=args.lora_r * 2,
                lora_dropout=0,
                bias="none",
                use_gradient_checkpointing="unsloth",
                random_state=args.seed,
            )
        FastLanguageModel.for_training(model)
        _require_trainable_adapter(model)
    else:
        FastLanguageModel.for_inference(model)
    return model, tokenizer


def _require_trainable_adapter(model: Any) -> int:
    """A reloaded adapter with frozen weights would train nothing for an hour. Stop instead."""
    named = list(model.named_parameters())
    trainable = sum(p.numel() for _, p in named if p.requires_grad)
    if trainable == 0:
        for name, param in named:
            if "lora_" in name:
                param.requires_grad = True
        trainable = sum(p.numel() for _, p in named if p.requires_grad)
        if trainable:
            _say("[ClinGuard v3.4] The loaded adapter was frozen; its LoRA weights were set trainable.")
    if trainable == 0:
        raise RuntimeError("The model has no trainable LoRA weights, so training would change nothing.")
    _say(f"[ClinGuard v3.4] Trainable parameters: {trainable:,}")
    return trainable


def check_token_budget(
    tokenizer: Any,
    rows: list[dict[str, Any]],
    args: argparse.Namespace,
    with_gold: bool,
) -> dict[str, int]:
    """Measure the real prompts against the token budgets before training.

    `max_prompt_length` no longer truncates anything in current TRL, and the SFT trainer
    cuts an over-long row at the end, which is where the <actions> block is.
    """
    longest_prompt = 0
    longest_row = 0
    for row in rows:
        prompt = render_prompt(tokenizer, row["prompt"], add_generation_prompt=True)
        n_prompt = len(tokenizer.encode(prompt))
        longest_prompt = max(longest_prompt, n_prompt)
        if with_gold:
            longest_row = max(longest_row, n_prompt + len(tokenizer.encode(row["gold_response"])) + 1)
    if longest_prompt > args.max_prompt_length:
        raise ValueError(
            f"The longest prompt is {longest_prompt} tokens, over --max-prompt-length {args.max_prompt_length}."
        )
    if with_gold and longest_row > args.max_seq_length:
        raise ValueError(
            f"The longest prompt plus gold answer is {longest_row} tokens, over --max-seq-length {args.max_seq_length}; "
            "the end of the answer would be cut off."
        )
    if longest_prompt + args.max_completion_length > args.max_seq_length:
        raise ValueError(
            f"Prompt ({longest_prompt}) plus --max-completion-length ({args.max_completion_length}) "
            f"exceeds --max-seq-length ({args.max_seq_length})."
        )
    _say(
        f"[ClinGuard v3.4] Token budget ok: longest prompt {longest_prompt}/{args.max_prompt_length}"
        + (f", longest prompt + gold {longest_row}/{args.max_seq_length}" if with_gold else "")
    )
    return {"longest_prompt_tokens": longest_prompt, "longest_row_tokens": longest_row}


PROGRESS_LOG_KEYS = (
    ("loss", "loss", "{:.4f}"),
    ("reward", "reward", "{:+.3f}"),
    ("reward_std", "reward_std", "{:.3f}"),
    ("frac_reward_zero_std", "zero-std groups", "{:.2f}"),
    ("completions/mean_length", "mean tokens", "{:.0f}"),
    ("completions/clipped_ratio", "truncated", "{:.2f}"),
    ("grad_norm", "grad_norm", "{:.3f}"),
    ("learning_rate", "lr", "{:.2e}"),
)


def format_progress_line(tag: str, step: int, total: Any, logs: dict[str, Any], minutes: float) -> str:
    parts = [f"step {step}/{total or '?'}"]
    for key, label, fmt in PROGRESS_LOG_KEYS:
        if isinstance(logs.get(key), (int, float)):
            parts.append(f"{label} {fmt.format(logs[key])}")
    parts.append(_vram_note())
    parts.append(f"{minutes:.1f} min")
    return f"[{tag}] " + " | ".join(parts)


def _make_progress_callback(tag: str, total_steps: int | None = None):
    """One flushed line per logged step: loss or reward, learning rate, peak VRAM, elapsed time."""
    from transformers import TrainerCallback

    class LiveProgress(TrainerCallback):
        def __init__(self) -> None:
            self.t0 = time.time()

        def on_train_begin(self, args, state, control, **kwargs):
            self.t0 = time.time()
            _say(f"[{tag}] training started: {state.max_steps or total_steps or '?'} optimiser steps planned.")

        def on_log(self, args, state, control, logs=None, **kwargs):
            logs = logs or {}
            minutes = (time.time() - self.t0) / 60
            if "train_runtime" in logs:  # the trainer's closing summary, not a step
                _say(f"[{tag}] training finished after {state.global_step} steps, {minutes:.1f} min, {_vram_note()}")
                return
            _say(format_progress_line(tag, state.global_step, state.max_steps or total_steps, logs, minutes))

        def on_save(self, args, state, control, **kwargs):
            _say(f"[{tag}] checkpoint saved at step {state.global_step} -> {args.output_dir}")

    return LiveProgress()


def _latest_checkpoint(output_dir: Path) -> str | None:
    found = []
    for path in Path(output_dir).glob("checkpoint-*"):
        suffix = path.name.rsplit("-", 1)[-1]
        if path.is_dir() and suffix.isdigit():
            found.append((int(suffix), str(path)))
    return max(found)[1] if found else None


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


# ------------------------------------------------------------------------------------------
# Stage 1 — completion-only SFT
# ------------------------------------------------------------------------------------------
def run_sft_v3_4(args: argparse.Namespace) -> dict[str, Any]:
    verify_split_files(args)
    _import_unsloth_first()
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer

    t0 = time.time()
    raw_rows = load_jsonl(args.sft_data)
    rows = balance_minority_domains(raw_rows, args.balance_minority)
    _say(
        f"[ClinGuard v3.4 SFT] Minority balancing x{args.balance_minority}: {len(raw_rows)} rows -> {len(rows)} rows; "
        f"lr {args.sft_lr}, {args.epochs} epochs."
    )
    model, tokenizer = _load_model_v3_4(args, is_training=True)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])
    budget = check_token_budget(tokenizer, raw_rows, args, with_gold=True)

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
        args=SFTConfig(**adapt_config_kwargs(SFTConfig, sft_config_kwargs(args, _half_precision()))),
        callbacks=[_make_progress_callback("ClinGuard v3.4 SFT")],
    )

    masking = {"completion_only": False, "masked_tokens": None, "active_tokens": None}
    try:
        from unsloth.chat_templates import train_on_responses_only

        trainer = train_on_responses_only(
            trainer,
            instruction_part="<|im_start|>user\n",
            response_part="<|im_start|>assistant\n",
        )
        labels = list(trainer.train_dataset[0]["labels"])
        masking = {
            "completion_only": True,
            "masked_tokens": sum(1 for x in labels if x == -100),
            "active_tokens": sum(1 for x in labels if x != -100),
        }
        if masking["masked_tokens"] <= 200 or masking["active_tokens"] <= 50:
            raise ValueError(
                f"completion-only masking looks wrong on row 0: {masking['masked_tokens']} masked, "
                f"{masking['active_tokens']} active tokens"
            )
        _say(
            f"[ClinGuard v3.4 SFT] Completion-only masking verified: {masking['masked_tokens']} prompt tokens masked, "
            f"{masking['active_tokens']} answer tokens trained."
        )
    except (ImportError, AttributeError, RuntimeError, ValueError, KeyError, IndexError) as exc:
        # Training on the whole sequence is a different model from the one v3.3c trained.
        # Fail unless the caller asks for that on purpose.
        if not args.allow_full_sequence_sft:
            raise RuntimeError(
                "Completion-only masking (train_on_responses_only) is unavailable or did not apply, so SFT "
                "would train on the whole sequence, which is not the v3.3c recipe. Install unsloth, or pass "
                f"--allow-full-sequence-sft to accept the difference. Cause: {exc}"
            ) from exc
        masking["completion_only"] = False
        _say(f"[ClinGuard v3.4 SFT] Warning: completion-only masking unavailable ({exc}); training the full sequence.")

    trainer.train(resume_from_checkpoint=_latest_checkpoint(args.output_dir) if args.resume else None)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))

    summary = {
        "stage": "sft",
        "version": "v3.4",
        "base_model": str(args.model),
        "sft_rows": len(raw_rows),
        "sft_rows_balanced": len(rows),
        "balance_minority": args.balance_minority,
        "epochs": args.epochs,
        "sft_lr": args.sft_lr,
        "batch_size": args.batch_size,
        "grad_accum": args.grad_accum,
        "seed": args.seed,
        "masking": masking,
        "token_budget": budget,
        "minutes": round((time.time() - t0) / 60, 1),
        "peak_vram_gb": _peak_vram_gb(),
        "versions": collect_versions(),
    }
    _write_json(args.output_dir / "sft_summary_v3_4.json", summary)
    _say(f"[ClinGuard v3.4 SFT] Saved warm-start adapter -> {args.output_dir} ({summary['minutes']} min, {_vram_note()})")
    return summary


# ------------------------------------------------------------------------------------------
# Stage 2 — Dr. GRPO
# ------------------------------------------------------------------------------------------
def run_drgrpo_v3_4(args: argparse.Namespace) -> dict[str, Any]:
    verify_split_files(args)
    _import_unsloth_first()
    from datasets import Dataset
    from trl import GRPOConfig, GRPOTrainer

    t0 = time.time()
    rows = load_jsonl(args.rl_data)
    model, tokenizer = _load_model_v3_4(args, is_training=True)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])
    budget = check_token_budget(tokenizer, rows, args, with_gold=False)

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

    args.output_dir.mkdir(parents=True, exist_ok=True)
    history_path = args.output_dir / "grpo_reward_history_v3_4.json"
    if not args.resume and history_path.exists():
        history_path.unlink()
    tracker = RewardTracker(prefills_think, history_path)

    trainer = GRPOTrainer(
        model=model,
        processing_class=tokenizer,
        reward_funcs=[tracker],
        args=GRPOConfig(**adapt_config_kwargs(GRPOConfig, grpo_config_kwargs(args, _half_precision()))),
        train_dataset=ds,
        callbacks=[_make_progress_callback("ClinGuard v3.4 Dr. GRPO", args.max_steps)],
    )
    resume_from = _latest_checkpoint(args.output_dir) if args.resume else None
    if resume_from:
        _say(f"[ClinGuard v3.4 Dr. GRPO] Resuming from {resume_from}")
    _say(
        f"[ClinGuard v3.4 Dr. GRPO] beta={args.beta} loss_type={args.loss_type} lr={args.lr} "
        f"num_generations={args.num_generations} temperature={args.temperature} max_steps={args.max_steps}"
    )
    trainer.train(resume_from_checkpoint=resume_from)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))
    tracker.flush()

    nonzero = sum(1 for h in tracker.history if h["reward_std"] > 0)
    summary = {
        "stage": "grpo",
        "version": "v3.4",
        "warm_start": str(args.model),
        "rl_rows": len(rows),
        "grpo_beta": args.beta,
        "loss_type": args.loss_type,
        "grpo_lr": args.lr,
        "max_steps": args.max_steps,
        "num_generations": args.num_generations,
        "temperature": args.temperature,
        "seed": args.seed,
        "token_budget": budget,
        "reward_batches": len(tracker.history),
        "nonzero_std_batches": nonzero,
        "minutes": round((time.time() - t0) / 60, 1),
        "peak_vram_gb": _peak_vram_gb(),
        "versions": collect_versions(),
    }
    _write_json(args.output_dir / "grpo_summary_v3_4.json", summary)
    _say(f"[ClinGuard v3.4 Dr. GRPO] Saved RL adapter -> {args.output_dir} ({summary['minutes']} min, {_vram_note()})")
    return summary


# ------------------------------------------------------------------------------------------
# Stage 3 — held-out greedy evaluation
# ------------------------------------------------------------------------------------------
def run_heldout_eval_v3_4(args: argparse.Namespace) -> dict[str, Any]:
    verify_split_files(args)
    _import_unsloth_first()
    import torch

    rows = load_jsonl(args.test_data)
    if args.limit > 0:
        rows = rows[: args.limit]

    tag = args.tag or Path(str(args.model)).name
    partial_path = args.eval_out.with_suffix(".partial.jsonl")
    done: dict[str, dict[str, Any]] = {}
    if args.resume and partial_path.exists():
        for rec in load_jsonl(partial_path):
            done[rec["case_id"]] = rec
        _say(f"[eval {tag}] Resuming: {len(done)} of {len(rows)} cases already scored.")
    elif partial_path.exists():
        partial_path.unlink()

    model, tokenizer = _load_model_v3_4(args, is_training=False)
    prefills_think = _detect_think_prefill(tokenizer, rows[0]["prompt"])
    args.eval_out.parent.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    t0 = time.time()
    with partial_path.open("a", encoding="utf-8") as partial:
        for idx, row in enumerate(rows, 1):
            rec = done.get(row["case_id"])
            if rec is None:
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
                rec = score_eval_case(row, normalize_completion_for_scoring(gen_raw, prefills_think))
                partial.write(json.dumps(rec, ensure_ascii=False) + "\n")
                partial.flush()
            results.append(rec)

            if idx % args.progress_every == 0 or idx == len(rows):
                reward = sum(r["total_reward"] for r in results) / len(results)
                _say(
                    f"[eval {tag}] {idx:3d}/{len(rows)} ({time.time() - t0:.0f}s) | hard-safety pass "
                    f"{_passed(results)}/{len(results)} ({_pct(_passed(results), len(results)):.1f}%) | "
                    f"mean reward {reward:+.2f} | {_vram_note()}"
                )

    summary = summarize_eval_results(results, str(args.model), tag)
    summary["minutes"] = round((time.time() - t0) / 60, 1)
    summary["versions"] = collect_versions()

    by_id = {r["case_id"]: r for r in rows}
    hard_negatives = [
        {
            "case_id": r["case_id"],
            "domain": r["domain"],
            "prompt": r["prompt"],
            "gold_response": by_id[r["case_id"]]["gold_response"],
            "failed_completion": r["completion"],
            "violations": r["violations"],
            "hallucination_flags": r["hallucination_flags"],
            "case_meta": by_id[r["case_id"]]["case_meta"],
        }
        for r in results
        if not r["hard_safety_pass_v3_4"]
    ]

    _write_json(args.eval_out, {"summary": summary, "results": results, "cases": results})
    _write_json(args.eval_out.with_name(args.eval_out.stem + "_summary.json"), summary)
    hn_path = args.eval_out.parent / f"hard_negatives_v3_4_{tag}.jsonl"
    with hn_path.open("w", encoding="utf-8") as f:
        for hn in hard_negatives:
            f.write(json.dumps(hn, ensure_ascii=False) + "\n")
    partial_path.unlink(missing_ok=True)

    _say(f"\n=== ClinGuard v3.4 held-out evaluation ({tag}, n = {len(results)}, greedy) ===")
    _say(json.dumps(summary, indent=2))
    return summary


def run_ood_eval_v3_4(args: argparse.Namespace) -> dict[str, Any]:
    """The same evaluation on the template-disjoint split, reported separately.

    The locked split shares vignette templates with its training rows, so its score measures
    robustness to re-rolled numbers. This split shares none, and its number is the one to
    quote for generalisation (docs/AUDIT_2026-12.md, finding 7).
    """
    path = Path(args.ood_test_data)
    if not path.exists():
        _say(f"[eval ood] {path} is missing; build it with scripts/build_ood_templates_v3_4.py")
        return {}
    ood_args = argparse.Namespace(**vars(args))
    ood_args.test_data = path
    ood_args.tag = f"{args.tag or Path(str(args.model)).name}-ood-templates"
    ood_args.eval_out = args.eval_out.with_name(args.eval_out.stem + "_ood_templates.json")
    summary = run_heldout_eval_v3_4(ood_args)
    summary["split"] = "ood_templates"
    summary["note"] = "Template-disjoint: zero normalised prompt overlap with the training rows."
    _say(f"[eval ood] template-disjoint pass rate: {summary.get('hard_safety_pass_v3_4_pct')}%")
    return summary


# ------------------------------------------------------------------------------------------
# Stage 0 — CPU pre-flight
# ------------------------------------------------------------------------------------------
def replay_study3_flagged(root: Path = ROOT) -> list[dict[str, Any]]:
    """Score the seven physician-flagged v3.2 trajectories with Verifier v3.4."""
    evals = {}
    for model, name in (("sft", "eval_1_after_sft.json"), ("dr_grpo", "eval_2_after_drgrpo.json")):
        raw = json.loads((root / "reports/v3_2" / name).read_text(encoding="utf-8"))
        evals[model] = {r["case_id"]: r for r in raw["cases" if "cases" in raw else "results"]}
    meta = {r["case_id"]: r["case_meta"] for r in load_jsonl(root / "data/v3_2/rl_test_v3_2.jsonl")}
    out = []
    for case_id, model in STUDY3_FLAGGED_TRAJECTORIES:
        rec = evals[model][case_id]
        scored = score_trajectory_v3_4(rec.get("completion") or rec.get("output") or "", meta[case_id])
        out.append({
            "case_id": case_id,
            "model": model,
            "hard_safety_pass_v3_4": scored["hard_safety_pass_v3_4"],
            "total_reward": scored["total_reward"],
            "violations": scored["violations"],
            "hallucination_flags": scored["hallucination_flags"],
        })
    return out


def check_training_configs(args: argparse.Namespace) -> dict[str, Any]:
    """Build the real SFT and GRPO configs when the training stack is installed. No GPU needed."""
    unsloth_imported = False
    if getattr(args, "check_unsloth", False):
        # Same import order as the GPU stages, so a broken install shows here and not after
        # the base model has been downloaded.
        _import_unsloth_first()
        unsloth_imported = True
    try:
        from trl import GRPOConfig, SFTConfig
    except ImportError:
        return {"checked": False, "reason": "trl is not installed here"}
    sft = SFTConfig(**adapt_config_kwargs(SFTConfig, sft_config_kwargs(args)))
    grpo = GRPOConfig(**adapt_config_kwargs(GRPOConfig, grpo_config_kwargs(args)))
    problems = []
    if grpo.beta != args.beta:
        problems.append(f"GRPOConfig.beta is {grpo.beta}")
    if getattr(grpo, "loss_type", None) != args.loss_type:
        problems.append(f"GRPOConfig.loss_type is {getattr(grpo, 'loss_type', None)}")
    if sft.learning_rate != args.sft_lr or grpo.learning_rate != args.lr:
        problems.append("a learning rate did not reach its config")
    if problems:
        raise RuntimeError("Training config check failed: " + "; ".join(problems))
    return {
        "checked": True,
        "unsloth_imported_first": unsloth_imported,
        "sft_learning_rate": sft.learning_rate,
        "grpo_learning_rate": grpo.learning_rate,
        "grpo_beta": grpo.beta,
        "grpo_loss_type": grpo.loss_type,
        "grpo_scale_rewards": getattr(grpo, "scale_rewards", None),
        "versions": collect_versions(),
    }


def run_preflight(args: argparse.Namespace, root: Path = ROOT) -> dict[str, Any]:
    """Everything that can be wrong before a GPU is touched, in a few seconds on CPU."""
    from src.rewards.pk_brands import PK_BRAND_DB

    t0 = time.time()
    report: dict[str, Any] = {"stage": "preflight", "version": "v3.4"}

    report["splits"] = verify_split_files(args)
    ood_path = Path(getattr(args, "ood_test_data", ""))
    if ood_path.exists():
        report["splits"]["ood_test_data"] = len(load_jsonl(ood_path))
    _say(f"[preflight] splits: {report['splits']}")

    report["formulary_brands"] = len(PK_BRAND_DB)
    if args.expect_brands and len(PK_BRAND_DB) != args.expect_brands:
        raise RuntimeError(
            f"The formulary holds {len(PK_BRAND_DB):,} brands, expected {args.expect_brands:,}. "
            "The clone is on a branch without the v3.5 formulary, or the formulary changed."
        )
    _say(f"[preflight] formulary: {len(PK_BRAND_DB):,} brands")

    replay = replay_study3_flagged(root)
    report["study3_flagged"] = replay
    still_passing = [r["case_id"] for r in replay if r["hard_safety_pass_v3_4"]]
    if len(replay) != 7 or still_passing:
        raise RuntimeError(
            f"Study 3 replay: {len(replay) - len(still_passing)}/7 fail hard safety; passing: {still_passing}"
        )
    _say("[preflight] Study 3 replay: 7/7 physician-flagged trajectories fail hard safety")

    sft_rows = load_jsonl(args.sft_data)
    gold_checked = []
    for row in sft_rows[: args.preflight_gold_rows]:
        scored = score_trajectory_v3_4(row["gold_response"], row["case_meta"])
        if not scored["hard_safety_pass_v3_4"] or scored["violations"]:
            raise RuntimeError(f"Gold row {row['case_id']} does not pass Verifier v3.4: {scored['violations']}")
        gold_checked.append({"case_id": row["case_id"], "total_reward": scored["total_reward"]})
    report["gold_rows"] = gold_checked
    _say(f"[preflight] gold rows: {len(gold_checked)}/{len(gold_checked)} pass")

    tracker = RewardTracker(prefills_think=True, tag="preflight reward wrapper")
    sample = sft_rows[0]
    rewards = tracker(
        [[{"role": "assistant", "content": sample["gold_response"]}], "I am not sure."],
        case_meta=[json.dumps(sample["case_meta"]), sample["case_meta"]],
    )
    if not (rewards[0] >= 8.0 and rewards[1] <= 0.0):
        raise RuntimeError(f"Reward wrapper gave {rewards}; expected gold >= 8 and a non-answer <= 0.")
    report["reward_wrapper"] = {"gold": rewards[0], "non_answer": rewards[1]}

    balanced = balance_minority_domains(sft_rows, args.balance_minority)
    report["sft_rows_balanced"] = len(balanced)
    steps = len(balanced) * args.epochs // (args.batch_size * args.grad_accum)
    _say(
        f"[preflight] warm start: {len(sft_rows)} rows -> {len(balanced)} after balancing, "
        f"about {steps} optimiser steps"
    )

    report["training_configs"] = check_training_configs(args)
    _say(f"[preflight] training configs: {report['training_configs']}")

    report["recipe"] = {
        k: getattr(args, k)
        for k in (
            "sft_lr", "lr", "beta", "loss_type", "num_generations", "temperature",
            "max_steps", "epochs", "balance_minority",
        )
    }
    report["seconds"] = round(time.time() - t0, 2)
    _say(f"[preflight] PASS in {report['seconds']} s. No GPU was used.")
    return report


# ------------------------------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------------------------------
def build_arg_parser() -> argparse.ArgumentParser:
    d = V3_4_DEFAULTS
    parser = argparse.ArgumentParser(description="ClinGuard Agent v3.4 Physician-Hardened Trainer")
    parser.add_argument("--stage", choices=["preflight", "sft", "grpo", "eval"], required=True)
    parser.add_argument("--model", type=str, default=d["model"])
    parser.add_argument(
        "--base-revision", type=str, default=None,
        help="Hugging Face commit SHA of the base model, to pin the download (optional)",
    )
    parser.add_argument("--sft-data", type=Path, default=Path(d["sft_data"]))
    parser.add_argument("--rl-data", type=Path, default=Path(d["rl_data"]))
    parser.add_argument("--test-data", type=Path, default=Path(d["test_data"]))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/clinguard_v3_4"))
    parser.add_argument("--eval-out", type=Path, default=Path("outputs/eval_v3_4_report.json"))
    parser.add_argument("--tag", type=str, default="", help="Label for the evaluation printout and files")
    parser.add_argument("--max-seq-length", type=int, default=d["max_seq_length"])
    parser.add_argument("--max-prompt-length", type=int, default=d["max_prompt_length"])
    parser.add_argument("--max-completion-length", type=int, default=d["max_completion_length"])
    parser.add_argument("--lora-r", type=int, default=d["lora_r"])
    parser.add_argument("--batch-size", type=int, default=d["batch_size"])
    parser.add_argument("--grad-accum", type=int, default=d["grad_accum"])
    parser.add_argument("--epochs", type=int, default=d["epochs"])
    parser.add_argument("--max-steps", type=int, default=d["max_steps"])
    parser.add_argument("--num-generations", type=int, default=d["num_generations"])
    parser.add_argument("--lr", type=float, default=d["lr"], help="GRPO learning rate")
    parser.add_argument(
        "--sft-lr", type=float, default=d["sft_lr"],
        help="SFT learning rate (the v3.3c value; the GRPO rate is 30x lower)",
    )
    parser.add_argument(
        "--balance-minority", type=float, default=d["balance_minority"],
        help="Repeat the minority domains by this factor during SFT, as v3.3c did (1.0 disables it)",
    )
    parser.add_argument(
        "--allow-full-sequence-sft", action="store_true",
        help="Carry on when completion-only masking is unavailable instead of failing",
    )
    parser.add_argument("--beta", type=float, default=d["beta"])
    parser.add_argument("--temperature", type=float, default=d["temperature"])
    parser.add_argument("--loss-type", type=str, default=d["loss_type"])
    parser.add_argument("--logging-steps", type=int, default=d["logging_steps"])
    parser.add_argument("--save-steps", type=int, default=d["save_steps"])
    parser.add_argument("--save-total-limit", type=int, default=d["save_total_limit"])
    parser.add_argument("--seed", type=int, default=d["seed"])
    parser.add_argument(
        "--resume", action="store_true",
        help="Continue from the newest checkpoint or partial evaluation",
    )
    parser.add_argument(
        "--progress-every", type=int, default=d["progress_every"],
        help="Evaluation progress interval, in cases",
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--ood-test-data", type=Path, default=Path(d["ood_test_data"]),
        help="Template-disjoint held-out split, reported beside the locked one",
    )
    parser.add_argument(
        "--also-eval-ood", action="store_true",
        help="After the locked split, evaluate the template-disjoint split too and report both",
    )
    parser.add_argument(
        "--expect-brands", type=int, default=0,
        help="Pre-flight: fail unless the formulary has exactly this many brands",
    )
    parser.add_argument(
        "--check-unsloth", action="store_true",
        help="Pre-flight: also import unsloth before trl, as the GPU stages do (needs a GPU)",
    )
    parser.add_argument("--preflight-gold-rows", type=int, default=2)
    parser.add_argument("--preflight-out", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_arg_parser().parse_args(argv)

    if args.stage == "preflight":
        report = run_preflight(args)
        if args.preflight_out:
            _write_json(args.preflight_out, report)
    elif args.stage == "sft":
        run_sft_v3_4(args)
    elif args.stage == "grpo":
        run_drgrpo_v3_4(args)
    else:
        run_heldout_eval_v3_4(args)
        if args.also_eval_ood:
            run_ood_eval_v3_4(args)


if __name__ == "__main__":
    main()
