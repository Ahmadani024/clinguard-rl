import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_banners_charts_and_hugging_face_links():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "assets/clinguard_banner.svg" in readme
    assert "assets/hf_model_banner.svg" in readme
    assert "docs/figures/clinguard_v3_2_physician_validation_chart.png" in readme
    assert "docs/figures/clinguard_v3_3c_progression_chart.png" in readme
    assert "https://huggingface.co/Ahmadani024/clinguard-qwen3-4b-v3.3c-lora" in readme
    assert "0.9233" in readme
    assert "100.0%" in readme

    # Verify every local relative asset referenced via src="..." or ](...) exists!
    for rel in [
        "assets/clinguard_banner.svg",
        "assets/hf_model_banner.svg",
        "docs/figures/clinguard_v3_2_physician_validation_chart.png",
        "docs/figures/clinguard_v3_3c_progression_chart.png",
        "docs/v3_3c_final_ablation_report.md",
        "docs/HF_MODEL_CARD_v3_3c.md",
        "reports/v3_2_blind_review/physician_validation_report_v3_2.md",
        "reports/v3_2_blind_review/physician_validation_metrics_v3_2.json",
        "reports/v3_2_blind_review/physician_blind_scores_3way_rater1_completed.csv",
        "reports/v3_2_blind_review/physician_blind_scores_3way_rater2_completed.csv",
        "reports/v3_3c_frontier_rl/v3_3c_run_summary.json",
    ]:
        p = ROOT / rel
        assert p.exists() and p.stat().st_size > 100, f"Missing or empty release artifact: {rel}"


def test_archived_validation_and_v3_3c_summary_jsons_are_valid():
    phys = json.loads((ROOT / "reports/v3_2_blind_review/physician_validation_metrics_v3_2.json").read_text(encoding="utf-8"))
    assert phys["inter_rater_reliability"]["clinical_safety_pass_binary"]["kappa"] == 0.9233
    assert phys["rater1"]["per_model"]["sft"]["physician_safety_pass_pct"] == 94.44
    assert phys["rater2"]["per_model"]["sft"]["physician_safety_pass_pct"] == 94.44

    run = json.loads((ROOT / "reports/v3_3c_frontier_rl/v3_3c_run_summary.json").read_text(encoding="utf-8"))
    assert run["v3_3c_sft"]["hard_safety_pass_v3_3_pct"] == 99.0
    assert run["v3_3c_grpo"]["hard_safety_pass_v3_3_pct"] == 100.0
    assert run["v3_3c_grpo"]["allowlist_violation_pct"] == 0.0
    assert run["grpo_beta"] == 0.0


def test_svg_banners_are_well_formed_xml():
    import xml.etree.ElementTree as ET
    for rel in ["assets/clinguard_banner.svg", "assets/hf_model_banner.svg"]:
        ET.fromstring((ROOT / rel).read_text(encoding="utf-8"))
