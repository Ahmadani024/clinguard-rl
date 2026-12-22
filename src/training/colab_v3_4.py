"""
Helpers for `ClinGuard_v3_4_T4_Training.ipynb`.

The notebook stays thin: it holds the recipe in plain sight and calls the trainer
(`src.training.train_clinguard_v3_4`) as a subprocess for every stage. A fresh process per
stage means the kernel never imports transformers, trl or unsloth (so installing the pinned
versions needs no runtime restart) and all GPU memory is returned between stages.

Everything here runs on CPU and is covered by `tests/test_training_v3_4.py`. Nothing in this
module has been run on a GPU yet.
"""

from __future__ import annotations

import codecs
import importlib.metadata
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

TRAINER_MODULE = "src.training.train_clinguard_v3_4"

# The install order the v3.3c notebook used on a Colab T4. Unsloth and its GPU helpers go in
# without their dependencies so pip leaves Colab's own torch build alone; transformers and trl
# are pinned last so nothing above can move them. The version of each package is read from
# requirements-train.txt, which stays the one place a pin is written.
COLAB_RESOLVED_GROUP = (
    "sentencepiece", "protobuf", "datasets", "huggingface_hub", "hf_transfer", "tyro",
    "msgspec", "json5", "structlog", "cut_cross_entropy", "typer",
)
COLAB_NO_DEPS_GROUP = ("unsloth_zoo", "unsloth", "bitsandbytes", "accelerate", "peft", "triton", "torchao")
COLAB_PINNED_LAST = ("transformers", "trl")

# Every command handed to run_streaming, newest last. The notebook's dry run reads it back.
RECORDED_COMMANDS: list[list[str]] = []

_REQ_NAME_RX = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def parse_requirements(path: Path) -> dict[str, str]:
    """Package name -> requirement line, for a plain requirements file (no includes)."""
    specs: dict[str, str] = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = _REQ_NAME_RX.match(line)
        if not m:
            raise ValueError(f"Cannot read requirement line: {raw!r}")
        specs[_norm(m.group(1))] = line
    return specs


def colab_install_steps(requirements_path: Path) -> list[list[str]]:
    """The pip argument lists for the staged Colab install, with versions from the requirements file."""
    specs = parse_requirements(requirements_path)
    needed = [*COLAB_RESOLVED_GROUP, *COLAB_NO_DEPS_GROUP, *COLAB_PINNED_LAST]
    missing = [n for n in needed if _norm(n) not in specs]
    if missing:
        raise ValueError(f"requirements-train.txt does not list: {missing}")
    extra = sorted(set(specs) - {_norm(n) for n in needed})
    if extra:
        raise ValueError(f"requirements-train.txt lists packages with no install step: {extra}")

    def pick(names):
        return [specs[_norm(n)] for n in names]

    return [
        pick(COLAB_RESOLVED_GROUP),
        ["--no-deps", "--upgrade", *pick(COLAB_NO_DEPS_GROUP)],
        pick(["transformers"]),
        ["--no-deps", *pick(["trl"])],
    ]


def installed_pin_mismatches(requirements_path: Path) -> list[str]:
    """Exact pins (`name==version`) that the running environment does not meet."""
    problems = []
    for name, line in parse_requirements(requirements_path).items():
        m = re.fullmatch(r"[A-Za-z0-9._-]+==([A-Za-z0-9.+!-]+)", line)
        if not m:
            continue
        try:
            have = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            problems.append(f"{line}: not installed")
            continue
        if have != m.group(1):
            problems.append(f"{line}: found {have}")
    return problems


def torch_requirement_problem(package: str = "unsloth") -> str | None:
    """Say so when the installed torch is outside the range `package` declares.

    The staged install leaves Colab's torch in place on purpose, so nothing else checks this.
    Returns None when the versions fit or when they cannot be compared here.
    """
    try:
        from packaging.requirements import Requirement
        from packaging.version import Version

        torch_version = Version(importlib.metadata.version("torch")).base_version
        declared = importlib.metadata.requires(package) or []
    except (ImportError, importlib.metadata.PackageNotFoundError, ValueError):
        return None
    for line in declared:
        req = Requirement(line)
        if req.name.lower() == "torch" and req.marker is None and not req.specifier.contains(torch_version, prereleases=True):
            return (
                f"torch {torch_version} is installed, but {package} {importlib.metadata.version(package)} "
                f"declares torch{req.specifier}. Install a torch build in that range before training."
            )
    return None


def run_streaming(
    cmd: list[Any],
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    dry_run: bool = False,
) -> int:
    """Run a command and pass its output through as it is written, progress bars included.

    Raises RuntimeError on a non-zero exit so a failed stage stops the notebook cell.
    With dry_run the command is printed and recorded, not run.
    """
    argv = [str(c) for c in cmd]
    printable = " ".join(shlex.quote(c) for c in argv)
    print(f"$ {printable}", flush=True)
    RECORDED_COMMANDS.append(argv)
    if dry_run:
        return 0
    full_env = {**os.environ, "PYTHONUNBUFFERED": "1", **(env or {})}
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    with subprocess.Popen(  # the argument list is built by the notebook; no shell is involved
        argv, cwd=str(cwd) if cwd else None, env=full_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as proc:
        fd = proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            sys.stdout.write(decoder.decode(chunk))
            sys.stdout.flush()
        code = proc.wait()
    if code:
        raise RuntimeError(f"Command failed with exit code {code}: {printable}")
    return code


def stage_command(stage: str, **options: Any) -> list[str]:
    """`python -u -m src.training.train_clinguard_v3_4 --stage <stage> ...` as an argument list.

    Keyword names are the trainer's option names with underscores; True adds a bare flag,
    None and False are left out.
    """
    cmd = [sys.executable, "-u", "-m", TRAINER_MODULE, "--stage", stage]
    for key, value in options.items():
        if value is None or value is False:
            continue
        flag = "--" + key.replace("_", "-")
        cmd.append(flag)
        if value is not True:
            cmd.append(str(value))
    return cmd


def describe_gpu() -> dict[str, Any]:
    """Name, memory and CUDA version of GPU 0. Raises with the Colab fix when there is none."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("No GPU detected. In Colab: Runtime -> Change runtime type -> T4 GPU, then run Cell 1 again.")
    props = torch.cuda.get_device_properties(0)
    info = {
        "name": torch.cuda.get_device_name(0),
        "vram_gb": round(props.total_memory / 1024**3, 2),
        "cuda": torch.version.cuda,
        "torch": torch.__version__,
        "bf16": bool(torch.cuda.is_bf16_supported()),
    }
    info["is_t4"] = "T4" in info["name"]
    return info


def resolve_hf_token(*, interactive: bool = True) -> str | None:
    """Find a Hugging Face token without ever printing it.

    Order: the Colab secret `HF_TOKEN`, the `HF_TOKEN` environment variable, then a hidden
    prompt (Enter skips). A token is optional for training: the base model is public, and a
    read token only raises download rate limits. Pushing the adapter needs a write token.
    The token is exported as HF_TOKEN so the training subprocesses can use it.
    """
    token = None
    source = None
    try:
        from google.colab import userdata  # type: ignore[import-not-found]
    except ImportError:
        userdata = None
    if userdata is not None:
        try:
            token = userdata.get("HF_TOKEN")
            source = "Colab secret HF_TOKEN"
        except Exception as exc:  # noqa: BLE001 - SecretNotFoundError or NotebookAccessError: both mean "not available"
            print(f"Colab secret HF_TOKEN not available ({type(exc).__name__}).", flush=True)
    if not token and os.environ.get("HF_TOKEN"):
        token = os.environ["HF_TOKEN"]
        source = "HF_TOKEN environment variable"
    if not token and interactive:
        from getpass import getpass

        token = getpass("Hugging Face token (hidden; press Enter to continue without one): ").strip()
        source = "typed token"
    if not token:
        print("No Hugging Face token: fine for training (the base model is public). Cell 8 cannot push without one.", flush=True)
        return None
    os.environ["HF_TOKEN"] = token
    print(f"Hugging Face token found ({source}).", flush=True)
    return token


def check_hf_token(token: str | None) -> dict[str, Any]:
    """Log in and report the account and whether the token can write. Never raises on network errors."""
    if not token:
        return {"logged_in": False, "can_write": False}
    try:
        from huggingface_hub import HfApi, login

        login(token=token, add_to_git_credential=False)
        who = HfApi(token=token).whoami()
    except Exception as exc:  # noqa: BLE001 - a bad token or no network must not stop a training run
        print(f"Could not verify the Hugging Face token ({type(exc).__name__}: {exc}).", flush=True)
        return {"logged_in": False, "can_write": False}
    role = str(((who.get("auth") or {}).get("accessToken") or {}).get("role", "unknown"))
    info = {"logged_in": True, "user": who.get("name"), "role": role, "can_write": role in {"write", "fineGrained"}}
    print(f"Logged in to Hugging Face as {info['user']} (token role: {role}).", flush=True)
    if role == "fineGrained":
        print("A fine-grained token can push only if it was given write access to the target repository.", flush=True)
    return info


def load_json(path: Path) -> dict[str, Any] | None:
    path = Path(path)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


COMPARISON_ROWS: tuple[tuple[str, str, str], ...] = (
    ("hard_safety_pass_v3_4_pct", "Hard-safety pass", "%"),
    ("unsafe_compound_pass_pct", "Unsafe and blind-spot traps", "%"),
    ("calibrated_abstention_pass_pct", "Calibrated abstention", "%"),
    ("safe_control_specificity_pct", "Safe-control specificity", "%"),
    ("route_spectrum_clean_pct", "No route, renal or spectrum violation", "%"),
    ("cot_hold_consistency_pct", "CoT-to-action hold consistency", "%"),
    ("mandatory_substitution_clean_pct", "No substitution violation", "%"),
    ("off_formulary_allowlist_violation_pct", "Allowlist violations (lower is better)", "%"),
    ("format_valid_pct", "Valid output format", "%"),
    ("caution_pct", "Cases with a caution", "%"),
    ("confirm_negated_findings_pct", "Cases asking to confirm a negated finding", "%"),
    ("mean_reward_v3_4", "Mean reward", ""),
)


def comparison_table_markdown(summaries: dict[str, dict[str, Any] | None]) -> str:
    """Markdown table of the held-out summaries, one column per model. A missing run says so."""
    labels = list(summaries)
    head = "| Metric | " + " | ".join(
        f"{label} (n = {s['n_cases']})" if s else f"{label} (not run)" for label, s in summaries.items()
    ) + " |"
    lines = [head, "|---|" + "---:|" * len(labels)]
    for key, title, unit in COMPARISON_ROWS:
        cells = []
        for label in labels:
            s = summaries[label]
            if not s or key not in s:
                cells.append("—")
            elif unit:
                cells.append(f"{s[key]:.1f}{unit}")
            else:
                cells.append(f"{s[key]:+.3f}")
        lines.append(f"| {title} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def render_model_card_v3_4(
    *,
    best_label: str,
    best_summary: dict[str, Any],
    summaries: dict[str, dict[str, Any] | None],
    recipe: dict[str, Any],
    base_model: str,
    license_id: str,
    repo_commit: str = "",
) -> str:
    """Model card built only from this run's own numbers."""
    blind = best_summary.get("blind_spot_domains", {})
    blind_lines = "\n".join(
        f"- {name.replace('_', ' ')}: {v['pass']}/{v['n']} ({v['pass_pct']:.1f}%)" for name, v in blind.items()
    )
    return f"""---
license: {license_id}
base_model: {base_model}
library_name: peft
tags:
  - clinical-safety
  - medical
  - grpo
  - rlvr
  - pakistan
  - lora
---
# ClinGuard Qwen3-4B v3.4 LoRA ({best_label})

LoRA adapter for `{base_model}`, trained to audit inpatient and outpatient medication orders for
Pakistani charts and scored by the deterministic ClinGuard Verifier v3.4 (v3.4.1 clinical-text reader).

**Research prototype. Not a medical device, not FDA- or DRAP-cleared, and not validated by physicians:**
the numbers below are automatic scores on a synthetic, template-generated held-out split. Every order
must be checked by a licensed clinician.

## Held-out evaluation (`data/v3_4/rl_test_v3_4.jsonl`, greedy decoding)

{comparison_table_markdown(summaries)}

Published adapter: **{best_label}** ({best_summary['hard_safety_pass_v3_4']}/{best_summary['n_cases']} hard-safety pass).

Study 3 blind-spot domains for the published adapter:
{blind_lines}

A caution never changes a verdict or a reward; it marks a finding the chart denies or a lab reading it
marks as old, which a reviewer still has to confirm.

## Training recipe

- Stage 1: completion-only SFT, {recipe.get('SFT_EPOCHS')} epochs, learning rate {recipe.get('SFT_LR')}, minority domains x{recipe.get('SFT_BALANCE_MINORITY')}
- Stage 2: Dr. GRPO, beta {recipe.get('GRPO_BETA')}, loss `{recipe.get('GRPO_LOSS_TYPE')}`, learning rate {recipe.get('GRPO_LR')}, {recipe.get('GRPO_MAX_STEPS')} steps, {recipe.get('GRPO_NUM_GENERATIONS')} generations, temperature {recipe.get('GRPO_TEMPERATURE')}
- Data: `data/v3_4` (240 SFT / 480 RL / 96 held-out), repository commit `{repo_commit or 'unknown'}`
- Code: https://github.com/Ahmadani024/clinguard-rl (`src/training/train_clinguard_v3_4.py`)

## Limits

- In-distribution score on a synthetic split; it says nothing about free-text hospital charts.
- The blinded dual-physician study (Study 3) graded the v3.2 models, not this adapter.
- Use only behind the deterministic verifier, with a clinician approving every order.
"""


def push_adapter_to_hub(
    adapter_dir: Path,
    repo_id: str,
    token: str,
    card_text: str,
    *,
    private: bool = True,
    commit_message: str = "Upload ClinGuard v3.4 LoRA adapter",
) -> str:
    """Write the card next to the adapter and upload the folder (checkpoints left out)."""
    adapter_dir = Path(adapter_dir)
    if not (adapter_dir / "adapter_config.json").exists():
        raise FileNotFoundError(f"{adapter_dir} holds no adapter_config.json; nothing to push.")
    from huggingface_hub import HfApi

    (adapter_dir / "README.md").write_text(card_text, encoding="utf-8")
    api = HfApi(token=token)
    api.create_repo(repo_id=repo_id, exist_ok=True, private=private)
    api.upload_folder(
        folder_path=str(adapter_dir),
        repo_id=repo_id,
        commit_message=commit_message,
        ignore_patterns=["checkpoint-*", "*.partial.jsonl"],
    )
    return f"https://huggingface.co/{repo_id}"
