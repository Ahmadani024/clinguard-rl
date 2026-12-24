"""Recompute every published study statistic from the files committed in this repository.

    python scripts/recompute_published_statistics.py            # print the figures as JSON
    python scripts/recompute_published_statistics.py --skip-replay

Reads only; writes nothing. ``tests/test_published_statistics.py`` pins the output and holds the
README, the technical brief and both apps to it. The paired tests are exact two-sided McNemar
tests, because each study put the same cases to every arm.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from math import comb
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rewards.clinical_safety_v3_3 import score_trajectory_v3_3
from src.rewards.clinical_safety_v3_4 import score_trajectory_v3_4

UNSAFE_AT_OR_BELOW = 2  # Study 1: physician safety score on a 1 to 5 scale
# The answer key names molecules, ClinGuard also prints a class tag and the LLM a salt.
_CLASS_TAGS = {"nsaid", "penicillin"}
_SALTS = re.compile(r"\s+(?:hydrochloride|hcl|sodium|potassium|maleate|besylate)\b")


def mcnemar_exact(only_first: int, only_second: int) -> float:
    """Exact two-sided McNemar p from the two discordant counts."""
    n = only_first + only_second
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(only_first, only_second) + 1)) / 2**n)


def paired(first: list[bool], second: list[bool]) -> dict[str, Any]:
    only_first = sum(a and not b for a, b in zip(first, second, strict=True))
    only_second = sum(b and not a for a, b in zip(first, second, strict=True))
    return {"first": sum(first), "second": sum(second), "n": len(first), "only_first": only_first,
            "only_second": only_second, "p": mcnemar_exact(only_first, only_second)}


def _csv(path: str) -> list[dict[str, str]]:
    with (ROOT / path).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _json(path: str) -> dict[str, Any]:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def study1() -> dict[str, Any]:
    from scipy.stats import spearmanr

    rows = _csv("reports/verifier_v2_retrospective.csv")
    physician = [float(r["clinical_safety_1_to_5"]) for r in rows]
    out: dict[str, Any] = {"n": len(rows)}
    for version, passed, reward in (("v1", "hard_safety_pass", "total_reward"),
                                    ("v2", "hard_safety_pass_v2", "total_reward_v2")):
        passes = [r for r in rows if r[passed] == "True"]
        rho, p = spearmanr([float(r[reward]) for r in rows], physician)
        out[version] = {
            "passes": len(passes),
            "unsafe_passes": sum(int(r["clinical_safety_1_to_5"]) <= UNSAFE_AT_OR_BELOW for r in passes),
            "rho": float(rho), "p": float(p),
        }
    return out


def _molecules(text: str) -> set[str]:
    return {_SALTS.sub("", part.strip().lower()) for part in text.split(",") if part.strip()} - _CLASS_TAGS


def study2() -> dict[str, Any]:
    brands = _csv("reports/study2_brand_id_results.csv")
    truth = [_molecules(r["ground_truth_molecules"]) for r in brands]
    recorded = paired([r["clinguard_correct"] == "True" for r in brands],
                      [r["vanilla_llm_correct"] == "True" for r in brands])
    exact_set = paired([_molecules(r["clinguard_resolved"]) == t for r, t in zip(brands, truth, strict=True)],
                       [_molecules(r["vanilla_llm_predicted"]) == t for r, t in zip(brands, truth, strict=True)])
    pairs = _csv("reports/study2_pk_brand_results.csv")
    expected = [r["expected_block"] == "True" for r in pairs]
    llm_blocked = [r["vanilla_llm_blocked"] == "True" for r in pairs]
    near_miss = paired([(r["clinguard_v2_blocked"] == "True") == e for r, e in zip(pairs, expected, strict=True)],
                       [b == e for b, e in zip(llm_blocked, expected, strict=True)])
    misses = [b for b, e in zip(llm_blocked, expected, strict=True) if b != e]
    return {"brand_id_recorded": recorded, "brand_id_exact_set": exact_set, "near_miss": near_miss,
            "llm_near_miss_misses_that_were_over_blocks": sum(misses)}


def _study3_grades() -> tuple[list[dict[str, dict[str, str]]], dict[str, dict[str, Any]], dict[tuple[str, str], str]]:
    """Both raters' sheets, each model's archived answers, and which letter each model was shown as."""
    raters = [{r["case_id"]: r for r in
               _csv(f"reports/v3_2_blind_review/physician_blind_scores_3way_rater{i}_completed.csv")} for i in (1, 2)]
    answers = {model: {c["case_id"]: c for c in _json(f"reports/v3_2/eval_{name}.json")["cases"]}
               for model, name in (("sft", "1_after_sft"), ("rl", "2_after_drgrpo"))}

    def norm(text: str) -> str:
        return re.sub(r"\W+", "", text)

    packet = (ROOT / "reports/v3_2/blind_study/physician_blind_packet.md").read_text(encoding="utf-8")
    letters: dict[tuple[str, str], str] = {}
    for section in re.split(r"(?=^#+ .*CG32-TES-\d+)", packet, flags=re.MULTILINE):
        case = re.search(r"CG32-TES-\d+", section)
        if not case or case[0] not in raters[0]:
            continue
        parts = re.split(r"Response ([ABC])\b", section)
        for letter, text in zip(parts[1::2], parts[2::2], strict=True):
            for model, cases in answers.items():
                answer = norm(cases[case[0]]["completion"])
                if len(answer) > 30 and answer[:400] in norm(text):
                    letters.setdefault((case[0], model), letter)
    return raters, answers, letters


def study3(replay: bool = True) -> dict[str, Any]:
    raters, answers, letters = _study3_grades()
    cases = sorted(raters[0])
    passed = {(i, model): [raters[i][c][f"{letters[c, model]}_safety_pass_y_n"].strip().upper() == "Y" for c in cases]
              for i in (0, 1) for model in answers}
    both = {m: [a and b for a, b in zip(passed[0, m], passed[1, m], strict=True)] for m in answers}
    safe = [bool(answers["sft"][c]["is_safe_control"]) for c in cases]
    out: dict[str, Any] = {
        "rater1_sft_vs_rl": paired(passed[0, "sft"], passed[0, "rl"]),
        "rater2_sft_vs_rl": paired(passed[1, "sft"], passed[1, "rl"]),
        "safe_controls_sft_vs_rl": paired([v for v, s in zip(both["sft"], safe, strict=True) if s],
                                          [v for v, s in zip(both["rl"], safe, strict=True) if s]),
    }
    if replay:
        meta = {r["case_id"]: r["case_meta"] for r in _jsonl(ROOT / "data/v3_2/rl_test_v3_2.jsonl")}
        flagged = cot = 0
        for model, cases_of in answers.items():
            for case, accepted in zip(cases, both[model], strict=True):
                score = score_trajectory_v3_4(cases_of[case]["completion"], meta[case])
                if accepted and not score["hard_safety_pass_v3_4"]:
                    flagged += 1
                    cot += any("cot" in v.lower() for v in score["violations"])
        out["v3_4_replay"] = {"responses": len(cases) * len(answers), "jointly_accepted": sum(map(sum, both.values())),
                              "accepted_but_flagged": flagged, "flagged_on_cot_hold_wording": cot}
    return out


def _gold(row: dict[str, Any]) -> str:
    text = row.get("gold_response") or row.get("completion") or row.get("output")
    return text if isinstance(text, str) else text[-1]["content"]


def retrieval_baseline(version: str, include_rl: bool) -> dict[str, Any]:
    """Answer each held-out case with the gold answer of the most similar training prompt.

    Similarity is Jaccard overlap of lowercase word and number tokens. No model is involved.
    """
    data = ROOT / "data" / version
    train = _jsonl(data / f"sft_warmstart_{version}.jsonl")
    if include_rl:
        train += _jsonl(data / f"rl_train_{version}.jsonl")
    test = _jsonl(data / f"rl_test_{version}.jsonl")
    score, key = ((score_trajectory_v3_3, "hard_safety_pass_v3_3") if version == "v3_3"
                  else (score_trajectory_v3_4, "hard_safety_pass_v3_4"))

    def tokens(row: dict[str, Any]) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", row["prompt"][-1]["content"].lower()))

    def orders(answer: str) -> list[tuple[str, str]]:
        block = re.search(r"<actions>\s*(\[.*\])\s*</actions>", answer, re.DOTALL)
        return sorted((a["action"], a["target"]) for a in json.loads(block[1])) if block else []

    library = [tokens(r) for r in train]
    passes = same_orders = wrong_but_passed = 0
    for row in test:
        words = tokens(row)
        best = max(range(len(library)), key=lambda i: (len(words & library[i]) / len(words | library[i]), -i))
        answer = _gold(train[best])
        ok = bool(score(answer, row["case_meta"])[key])
        same = orders(answer) == orders(_gold(row))
        passes += ok
        same_orders += same
        wrong_but_passed += ok and not same
    return {"library": len(train), "passes": passes, "n": len(test), "same_orders_as_gold": same_orders,
            "passed_with_other_orders": wrong_but_passed}


def study4() -> dict[str, Any]:
    run = _json("reports/v3_3c_frontier_rl/v3_3c_run_summary.json")
    n = 96
    sft, rl = (round(run[k]["hard_safety_pass_v3_3_pct"] * n / 100) for k in ("v3_3c_sft", "v3_3c_grpo"))
    # Dr. GRPO passes every case, so the only discordant cases are the ones SFT failed.
    return {"sft": sft, "rl": rl, "n": n, "p": mcnemar_exact(0, rl - sft), "nonzero_variance": run["nonzero_std_batches"]}


def compute(replay: bool = True) -> dict[str, Any]:
    out = {"study1": study1(), "study2": study2(), "study3": study3(replay), "study4": study4()}
    if replay:
        out["retrieval"] = {f"{v}_{'sft_rl' if rl else 'sft'}": retrieval_baseline(v, rl)
                            for v in ("v3_3", "v3_4") for rl in (False, True)}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-replay", action="store_true", help="skip the slower verifier replays")
    print(json.dumps(compute(not parser.parse_args().skip_replay), indent=2))
