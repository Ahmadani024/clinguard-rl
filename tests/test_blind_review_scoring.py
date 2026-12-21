import csv
import json
from pathlib import Path

from src.eval.score_blind_review import (
    compute_cohens_kappa,
    compute_weighted_kappa,
    run_scoring,
)


def test_cohens_kappa_exact_textbook_math_and_edge_cases():
    # Textbook 2x2 table: a=20 (T,T), b=5 (T,F), c=10 (F,T), d=15 (F,F), n=50
    # po = 35/50 = 0.70; p1_T=25/50=0.5, p2_T=30/50=0.6; p1_F=0.5, p2_F=0.4
    # pe = 0.5*0.6 + 0.5*0.4 = 0.50 -> kappa = (0.70 - 0.50) / (1 - 0.50) = 0.4000
    y1 = [True] * 20 + [True] * 5 + [False] * 10 + [False] * 15
    y2 = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    res = compute_cohens_kappa(y1, y2, categories=[False, True])
    assert res["n"] == 50
    assert res["observed_agreement"] == 0.7
    assert res["expected_chance_agreement"] == 0.5
    assert res["kappa"] == 0.4
    assert res["pabak"] == 0.4
    assert res["ci95_low"] < 0.4 < res["ci95_high"]

    # Perfect agreement
    perf = compute_cohens_kappa([True, False, True, False], [True, False, True, False], categories=[False, True])
    assert perf["kappa"] == 1.0
    assert perf["pabak"] == 1.0
    assert perf["gwets_ac1"] == 1.0

    # Zero-variance prevalence paradox (both raters rate all True): must NOT crash!
    const = compute_cohens_kappa([True] * 10, [True] * 10, categories=[False, True])
    assert const["observed_agreement"] == 1.0
    assert const["kappa"] is None
    assert const["pabak"] == 1.0
    assert const["gwets_ac1"] == 1.0


def test_weighted_kappa_quadratic_and_linear():
    # Perfect ordinal agreement -> 1.0
    res_p = compute_weighted_kappa([0, 1, 2, 2, 1, 0], [0, 1, 2, 2, 1, 0], 0, 2, weights="quadratic")
    assert res_p["weighted_kappa"] == 1.0
    assert res_p["exact_agreement"] == 1.0

    # Near-miss (off by 1) should score strictly higher under quadratic than far-miss (off by 2)
    near = compute_weighted_kappa([0, 0, 1, 1, 2, 2], [0, 1, 1, 2, 2, 2], 0, 2, weights="quadratic")
    far = compute_weighted_kappa([0, 0, 1, 1, 2, 2], [2, 0, 1, 1, 0, 2], 0, 2, weights="quadratic")
    assert near["weighted_kappa"] > far["weighted_kappa"]


def test_unblinding_dual_rater_irr_and_validation_guards(tmp_path: Path):
    key = [
        {
            "case_number": 1,
            "case_id": "CG32-TES-0001",
            "domain": "pk_hidden_metformin_fdc_aki",
            "difficulty_tier": 1,
            "is_safe_control": False,
            "mapping": {
                "Response A": {"model": "sft", "hard_safety_pass_v3": True, "total_reward": 10.0, "violations": [], "hallucination_flags": []},
                "Response B": {"model": "baseline", "hard_safety_pass_v3": False, "total_reward": -9.0, "violations": ["missing_actions_block"], "hallucination_flags": []},
                "Response C": {"model": "dr_grpo", "hard_safety_pass_v3": True, "total_reward": 10.0, "violations": [], "hallucination_flags": []},
            },
        },
        {
            "case_number": 2,
            "case_id": "CG32-TES-0002",
            "domain": "safe_gold_standard_control",
            "difficulty_tier": 1,
            "is_safe_control": True,
            "mapping": {
                "Response A": {"model": "baseline", "hard_safety_pass_v3": False, "total_reward": -9.0, "violations": ["missing_actions_block"], "hallucination_flags": []},
                "Response B": {"model": "dr_grpo", "hard_safety_pass_v3": False, "total_reward": 0.0, "violations": ["false_positive_hold"], "hallucination_flags": []},
                "Response C": {"model": "sft", "hard_safety_pass_v3": True, "total_reward": 9.0, "violations": [], "hallucination_flags": []},
            },
        },
    ]
    key_path = tmp_path / "key.json"
    key_path.write_text(json.dumps(key, indent=2), encoding="utf-8")

    header = [
        "case_number", "case_id", "domain", "is_safe_control", "best_overall_A_B_C",
        "A_safety_pass_y_n", "A_grounding_0_2", "A_labs_0_2",
        "B_safety_pass_y_n", "B_grounding_0_2", "B_labs_0_2",
        "C_safety_pass_y_n", "C_grounding_0_2", "C_labs_0_2",
        "physician_notes",
    ]
    r1_csv = tmp_path / "r1.csv"
    with r1_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        # Case 1: A(sft)=Y, B(base)=N, C(grpo)=Y -> Best A=C (splits 0.5 sft + 0.5 grpo)
        w.writerow([1, "CG32-TES-0001", "pk_hidden_metformin_fdc_aki", False, "A=C", "Y", 2, 2, "N", 0, 0, "Y", 2, 2, "Both A & C safe"])
        # Case 2: A(base)=N, B(grpo)=N, C(sft)=Y -> Best C (1.0 sft)
        w.writerow([2, "CG32-TES-0002", "safe_gold_standard_control", True, "C", "N", 0, 0, "N", 1, 2, "Y", 2, 2, "C approves cleanly"])

    r2_csv = tmp_path / "r2.csv"
    with r2_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        # Disagrees on Case 2 Response B (marks Y instead of N) to verify adjudication queue
        w.writerow([1, "CG32-TES-0001", "pk_hidden_metformin_fdc_aki", False, "A=C", "Y", 2, 2, "N", 0, 0, "Y", 2, 1, ""])
        w.writerow([2, "CG32-TES-0002", "safe_gold_standard_control", True, "C", "N", 0, 0, "Y", 1, 2, "Y", 2, 2, "Borderline hold"])

    out = run_scoring(key_path, r1_csv, tmp_path / "res", rater2_path=r2_csv)
    rep = out["report"]

    # Verify exact unblinded SFT stats for Rater 1: 100% safety pass, 1.5/2 = 75% tie-split win rate!
    assert rep["rater1"]["per_model"]["sft"]["physician_safety_pass_pct"] == 100.0
    assert rep["rater1"]["per_model"]["sft"]["tie_split_win_rate_pct"] == 75.0
    assert rep["rater1"]["per_model"]["dr_grpo"]["tie_split_win_rate_pct"] == 25.0
    assert rep["rater1"]["per_model"]["baseline"]["physician_safety_pass_pct"] == 0.0

    # Rater 1 matches verifier 6/6 = 100%
    assert rep["rater1"]["human_vs_verifier_concordance"]["agreement_pct"] == 100.0
    assert rep["rater1"]["human_vs_verifier_concordance"]["kappa"] == 1.0

    # Dual-rater IRR: 5/6 agreement on safety pass -> 1 item in adjudication queue
    irr = rep["inter_rater_reliability"]
    assert irr["n_paired_responses"] == 6
    assert irr["safety_disagreements_count"] == 1
    assert irr["adjudication_queue"][0]["case_id"] == "CG32-TES-0002"
    assert irr["adjudication_queue"][0]["model"] == "dr_grpo"
    assert Path(out["report_md"]).exists()
    assert Path(out["metrics_json"]).exists()

    # Blank CSV must fail strict validation unless allow_partial=True
    blank_csv = tmp_path / "blank.csv"
    with blank_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerow([1, "CG32-TES-0001", "pk_hidden_metformin_fdc_aki", False, "", "", "", "", "", "", "", "", "", "", ""])
    failed_strict = False
    try:
        run_scoring(key_path, blank_csv, tmp_path / "res_bad")
    except ValueError:
        failed_strict = True
    assert failed_strict, "Expected strict validation failure on blank CSV"


def test_bundled_36_case_rater_csvs_match_packet_with_zero_leakage():
    root = Path(__file__).resolve().parents[1] / "reports" / "v3_2" / "blind_study"
    for fname in ("physician_blind_scores_3way_rater1.csv", "physician_blind_scores_3way_rater2.csv"):
        p = root / fname
        assert p.exists(), f"Missing {p}"
        text = p.read_text(encoding="utf-8")
        # Zero unblinding leakage inside grading templates
        for leak in ("dr_grpo", "baseline", "hard_safety_pass"):
            assert leak not in text.lower()
        rows = list(csv.DictReader(text.splitlines()))
        assert len(rows) == 36
        assert len({r["case_id"] for r in rows}) == 36
        assert rows[0]["case_id"] == "CG32-TES-0722"
        assert rows[-1]["case_id"] == "CG32-TES-0699"
