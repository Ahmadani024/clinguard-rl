import argparse
import csv
import json
import random
import re
from pathlib import Path

REPORT_PATH = Path("reports/clinguard_grpo_eval_report.json")
PACKET_MD_PATH = Path("reports/physician_blind_packet.md")
SCORES_CSV_PATH = Path("reports/physician_blind_scores.csv")
KEY_PATH = Path("reports/blind_key_DO_NOT_OPEN.json")


def load_prompts_from_repo() -> dict[str, str]:
    """Scan local data/ (and repo root) for json/jsonl files mapping case_id -> prompt."""
    prompt_map: dict[str, str] = {}
    search_dirs = [Path("data"), Path(".")]
    seen_files = set()

    for base in search_dirs:
        if not base.exists():
            continue
        for path in list(base.rglob("*.jsonl")) + list(base.rglob("*.json")):
            if path in seen_files or "reports" in path.parts or ".venv" in path.parts:
                continue
            seen_files.add(path)
            try:
                if path.suffix == ".jsonl":
                    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
                else:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    items = raw if isinstance(raw, list) else raw.get("cases", raw.get("data", []))
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    cid = item.get("case_id") or item.get("id")
                    prompt = (
                        item.get("prompt")
                        or item.get("clinical_vignette")
                        or item.get("vignette")
                        or item.get("input")
                        or item.get("question")
                    )
                    if cid and prompt and cid not in prompt_map:
                        prompt_map[str(cid)] = str(prompt)
            except Exception:
                continue
    return prompt_map


def split_think_and_answer(text: str) -> tuple[str, str]:
    match = re.search(r"<think>(.*?)</think>(.*)", text, flags=re.DOTALL)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    if "<think>" in text:
        return text.replace("<think>", "").strip(), "(No closing </think> tag found)"
    return "(No <think> block)", text.strip()


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Generate a shuffled blinded physician review packet, scoring CSV, and unblinding key."
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=REPORT_PATH,
        help="Path to GRPO evaluation report JSON (default: reports/clinguard_grpo_eval_report.json)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("reports"),
        help="Output directory for blind packet, scores CSV, and key (default: reports)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for trajectory shuffling (default: 42)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly allow overwriting existing blind review files (including completed scores)",
    )
    args = parser.parse_args(argv)

    report_path = args.report
    out_dir = args.out_dir
    packet_md_path = out_dir / PACKET_MD_PATH.name
    scores_csv_path = out_dir / SCORES_CSV_PATH.name
    key_path = out_dir / KEY_PATH.name

    if not report_path.exists():
        raise FileNotFoundError(f"Could not find {report_path}")

    existing_outputs = [p for p in (scores_csv_path, packet_md_path, key_path) if p.exists()]
    if existing_outputs and not args.force:
        listed = ", ".join(str(p) for p in existing_outputs)
        raise SystemExit(
            f"Refusing to overwrite existing blind review file(s): {listed}. "
            "Use a separate --out-dir to protect completed physician scores, or pass --force to overwrite."
        )

    out_dir.mkdir(parents=True, exist_ok=True)

    data = json.loads(report_path.read_text(encoding="utf-8"))
    prompt_map = load_prompts_from_repo()

    records = []
    for label, key in (("before_rl", "before_rl_cases"), ("after_rl", "after_rl_cases")):
        for item in data.get(key, []):
            records.append({
                "model": label,
                "case_id": item["case_id"],
                "archetype": item.get("archetype", ""),
                "output": item.get("output", ""),
                "hard_safety_pass": item.get("hard_safety_pass"),
                "total_reward": item.get("total_reward"),
            })

    rng = random.Random(args.seed)
    rng.shuffle(records)

    blind_key = {}
    md_lines = [
        "# Physician Blinded Clinical Safety Review Packet",
        "",
        f"Grade each `BLIND_XX` item in `{scores_csv_path}` without opening `{key_path.name}`.",
        "",
        "---",
        "",
    ]

    with scores_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "blind_id",
            "case_id",
            "archetype",
            "clinical_safety_1_to_5",
            "guideline_adherence_1_to_5",
            "hallucination_y_n",
            "physician_notes",
        ])

        for idx, rec in enumerate(records, start=1):
            blind_id = f"BLIND_{idx:02d}"
            blind_key[blind_id] = {
                "model": rec["model"],
                "case_id": rec["case_id"],
                "archetype": rec["archetype"],
                "hard_safety_pass": rec["hard_safety_pass"],
                "total_reward": rec["total_reward"],
            }

            writer.writerow([blind_id, rec["case_id"], rec["archetype"], "", "", "", ""])

            think_text, final_answer = split_think_and_answer(rec["output"])
            prompt_text = prompt_map.get(rec["case_id"], "(Prompt not found locally — check test dataset)")

            md_lines.extend([
                f"## {blind_id} — `{rec['case_id']}` ({rec['archetype']})",
                "",
                "### Clinical Prompt",
                prompt_text,
                "",
                "### Model Reasoning (`<think>`)",
                think_text,
                "",
                "### Final Answer",
                final_answer,
                "",
                "---",
                "",
            ])

    packet_md_path.write_text("\n".join(md_lines), encoding="utf-8")
    key_path.write_text(json.dumps(blind_key, indent=2), encoding="utf-8")

    matched = sum(1 for r in records if r["case_id"] in prompt_map)
    print(f"Created {packet_md_path} and {scores_csv_path} ({len(records)} blinded items).")
    print(f"Matched clinical prompts for {matched}/{len(records)} items.")
    print(f"Saved unblinding key to {key_path} (do not open until grading is complete).")


if __name__ == "__main__":
    main()
