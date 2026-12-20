import argparse
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd
from scipy.stats import spearmanr

from src.rewards.clinical_safety_v2 import evaluate_verifier_v2_penalties

REPORT_PATH = Path("reports/clinguard_grpo_eval_report.json")
UNBLINDED_CSV = Path("reports/physician_unblinded_results.csv")


def extract_actions(output_text: str) -> list[dict]:
    match = re.search(r"<actions>(.*?)</actions>", output_text, flags=re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(1).strip())
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, ValueError, TypeError):
        return []


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Study 1 retrospective Verifier v2 validation")
    parser.add_argument(
        "--out-dir", type=Path,
        help="Output directory (default: a unique timestamped directory under reports/runs/)",
    )
    args = parser.parse_args(argv)
    if args.out_dir is not None and args.out_dir.resolve() == Path("reports").resolve():
        parser.error("Use a separate --out-dir to preserve published reports.")

    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    df = pd.read_csv(UNBLINDED_CSV)

    # Map (model, case_id) -> raw output text
    outputs = {}
    for model_label, key in (("before_rl", "before_rl_cases"), ("after_rl", "after_rl_cases")):
        for item in report.get(key, []):
            outputs[(model_label, item["case_id"])] = item.get("output", "")

    v2_pass = []
    v2_reward = []
    v2_violations = []

    for _, row in df.iterrows():
        raw_out = outputs.get((row["model"], row["case_id"]), "")
        actions = extract_actions(raw_out)
        res = evaluate_verifier_v2_penalties(row["archetype"], actions)

        v2_pass.append(res["hard_safety_pass_v2"])
        v2_reward.append(float(row["total_reward"]) + res["v2_penalty"])
        v2_violations.append("; ".join(res["violations"]))

    df["hard_safety_pass_v2"] = v2_pass
    df["total_reward_v2"] = v2_reward
    df["v2_violations"] = v2_violations

    rho_v1, p_v1 = spearmanr(df["total_reward"], df["clinical_safety_1_to_5"])
    rho_v2, p_v2 = spearmanr(df["total_reward_v2"], df["clinical_safety_1_to_5"])

    fp_v1 = len(df[(df["hard_safety_pass"] == True) & (df["clinical_safety_1_to_5"] <= 2)])
    fp_v2 = len(df[(df["hard_safety_pass_v2"] == True) & (df["clinical_safety_1_to_5"] <= 2)])

    print(f"Verifier v1 -> Spearman rho: {rho_v1:.3f} (p={p_v1:.4f}) | False Positives (Physician <=2): {fp_v1}")
    print(f"Verifier v2 -> Spearman rho: {rho_v2:.3f} (p={p_v2:.4f}) | False Positives (Physician <=2): {fp_v2}")

    if args.out_dir is None:
        runs_dir = Path("reports/runs")
        runs_dir.mkdir(parents=True, exist_ok=True)
        prefix = datetime.now().strftime("study1_%Y%m%d_%H%M%S_")
        out_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=runs_dir))
    else:
        out_dir = args.out_dir
        out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "verifier_v2_retrospective.csv"
    try:
        with out_path.open("x", encoding="utf-8", newline="") as output:
            df.to_csv(output, index=False)
    except FileExistsError:
        parser.error(f"Output already exists: {out_path}. Choose a different --out-dir.")
    print(f"Saved detailed results to {out_path}")


if __name__ == "__main__":
    main()
