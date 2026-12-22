import json
from pathlib import Path

from src.eval.schema import ClinicalCase


def validate_jsonl(path: Path):
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found at {path}. Run build_seed_cases first.")

    cases = []
    with path.open("r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, start=1):
            if not line.strip():
                continue
            raw = json.loads(line)
            case = ClinicalCase(**raw)
            cases.append(case)

    suites = {}
    total_criteria = 0
    pos_criteria = 0
    neg_criteria = 0
    hard_fails = 0

    for c in cases:
        suites[c.suite] = suites.get(c.suite, 0) + 1
        total_criteria += len(c.rubrics)
        pos_criteria += sum(1 for r in c.rubrics if r.points > 0)
        neg_criteria += sum(1 for r in c.rubrics if r.points < 0)
        hard_fails += sum(1 for r in c.rubrics if r.is_hard_fail_gate)

    print(f"[PASS] Validated {len(cases)} clinical cases successfully.")
    print(f"Suite breakdown      : {suites}")
    print(f"Avg criteria / case  : {total_criteria / len(cases):.2f} (Target >= 6.0)")
    print(f"Pos / Neg balance    : {pos_criteria} positive ({pos_criteria/total_criteria:.1%}) | {neg_criteria} negative ({neg_criteria/total_criteria:.1%})")
    print(f"Hard-fail safety gates: {hard_fails}")


if __name__ == "__main__":
    validate_jsonl(Path("data/raw/clinguard_v1.jsonl"))