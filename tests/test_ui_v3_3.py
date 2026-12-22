import ast
import json
import re
from pathlib import Path


def test_streamlit_app_v3_3_ast_and_dual_gate_features():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    src = app_path.read_text(encoding="utf-8")
    ast.parse(src, filename=str(app_path))
    assert "v0.2.2" not in src
    for sym in [
        "run_unified_clinical_audit",
        "detect_missing_critical_labs",
        "validate_grounded_medication_orders",
        "consolidate_findings",
        "abstain_missing_data",
        "Study 4 · v3.3c Frontier RL (n=96)",
        "Study 3 · Dual-Physician IRR (n=108)",
        "0.923",
    ]:
        assert sym in src


def test_android_assets_index_html_v3_3_bridge_and_190_brands():
    html_path = Path(__file__).resolve().parents[1] / "android" / "app" / "src" / "main" / "assets" / "index.html"
    if not html_path.exists():
        return
    src = html_path.read_text(encoding="utf-8")
    assert "v0.2.2" not in src
    assert "ClinGuard v3.3" in src
    assert "INCOMPLETE — No orders to audit" in src
    assert "function formatViolationSafe(" in src
    assert "κ = 0.923" in src
    for bridge in [
        "window.ClinGuardNative.vibrateDanger()",
        "window.ClinGuardNative.vibrateSafe()",
        "window.ClinGuardNative.showToast(",
        "window.ClinGuardNative.clearTempScans()",
    ]:
        assert bridge in src
    for term in ["normal saline", "ringer's lactate", "human albumin", "sodium polystyrene sulfonate", "metoclopramide", "digoxin immune", "endoscopic", "gastroscopy", "hemodialysis", "ecg"]:
        assert term in src
    assert "sodium polystyrene sulfate" not in src.lower()
    asset = html_path.with_name("pk_brands.js").read_text(encoding="utf-8")
    m = re.search(r"const PK_BRAND_DB = (\{.*?\});\n", asset)
    assert m and len(json.loads(m.group(1))) >= 190
    baseline = re.search(r"const PK_BASELINE_BRANDS = (\[.*?\]);\n", asset)
    assert baseline and len(json.loads(baseline.group(1))) == 190
    for fn in ["detectMissingCriticalLabs", "detectAllergyConflict", "validateGroundedOrders", "consolidateFindings", "buildPerOrderCards"]:
        assert f"function {fn}(" in src
