import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from src.eval import test_verifier_v2 as study1


@pytest.fixture
def research_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reports = tmp_path / "reports"
    reports.mkdir()
    report = {"before_rl_cases": [], "after_rl_cases": []}
    rows = []
    for i in range(4):
        case_id = f"SYNTHETIC-{i}"
        report["before_rl_cases"].append({
            "case_id": case_id,
            "output": '<actions>[{"action": "hold_medication", "target": "example"}]</actions>',
        })
        rows.append({
            "model": "before_rl", "case_id": case_id, "archetype": "synthetic",
            "total_reward": i + 1, "clinical_safety_1_to_5": i + 1,
            "hard_safety_pass": True,
        })
    (reports / study1.REPORT_PATH.name).write_text(json.dumps(report), encoding="utf-8")
    pd.DataFrame(rows).to_csv(reports / study1.UNBLINDED_CSV.name, index=False)
    (reports / "verifier_v2_retrospective.csv").write_bytes(b"Archived results\n")
    monkeypatch.setattr(study1, "evaluate_verifier_v2_penalties", lambda *_: {
        "hard_safety_pass_v2": True, "v2_penalty": -0.5, "violations": ["example"],
    })
    archived = {p: p.read_bytes() for p in reports.iterdir()}
    yield reports
    assert {p: p.read_bytes() for p in archived} == archived


def assert_result(path):
    result = pd.read_csv(path)
    assert result["case_id"].tolist() == [f"SYNTHETIC-{i}" for i in range(4)]
    assert result["total_reward_v2"].tolist() == [0.5, 1.5, 2.5, 3.5]
    assert result["hard_safety_pass_v2"].tolist() == [True] * 4
    assert result["v2_violations"].tolist() == ["example"] * 4


def test_default_runs_are_unique_and_preserve_archives(research_files, monkeypatch):
    class FixedDatetime:
        @staticmethod
        def now():
            return datetime(2026, 1, 1)

    monkeypatch.setattr(study1, "datetime", FixedDatetime)
    study1.main([])
    study1.main([])
    outputs = list(research_files.glob("runs/study1_*/verifier_v2_retrospective.csv"))
    assert len(outputs) == 2
    for output in outputs:
        assert_result(output)


def test_custom_nested_output_and_existing_file_protection(research_files, capsys):
    out_dir = research_files / "runs" / "chosen" / "nested"
    study1.main(["--out-dir", str(out_dir)])
    output = out_dir / "verifier_v2_retrospective.csv"
    assert_result(output)
    assert str(output) in capsys.readouterr().out
    saved = output.read_bytes()
    with pytest.raises(SystemExit) as exc:
        study1.main(["--out-dir", str(out_dir)])
    assert exc.value.code == 2
    assert "Output already exists" in capsys.readouterr().err
    assert output.read_bytes() == saved


@pytest.mark.parametrize("destination", ["reports", "./reports", "reports/runs/..", "absolute"])
def test_rejects_published_output_directory(research_files, destination, capsys):
    if destination == "absolute":
        destination = str(research_files)
    with pytest.raises(SystemExit) as exc:
        study1.main(["--out-dir", destination])
    assert exc.value.code == 2
    assert "preserve published reports" in capsys.readouterr().err
    assert not (research_files / "runs").exists()
