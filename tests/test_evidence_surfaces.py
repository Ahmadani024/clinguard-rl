"""The secondary evidence screens (v3.5.1).

The Validation tab and the Evidence popover in ``app.py``, the Evidence drawer in the Android
page, the README and the technical brief all repeat numbers that live elsewhere in the repo.
These tests hold each repeated number to its source and hold the screens to the lineage rule:
v3.3c is the latest trained model, and no v3.4 model has been trained.

The collision brand names are never typed here or in the screens. They are read from the
formulary data, which is also what ``scripts/validate_pk_formulary.py`` expects.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from src.rewards.pk_brands import PK_BRAND_COLLISIONS, formulary_counts

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app.py"
PAGE = ROOT / "android" / "app" / "src" / "main" / "assets" / "index.html"
FORMULARY_ASSET = PAGE.parent / "pk_brands.js"
AUDIT_DOC = ROOT / "docs" / "cross_market_brand_collisions.md"
README = ROOT / "README.md"
BRIEF = ROOT / "docs" / "clinguard_technical_brief.md"


def _audit_counts() -> dict[str, int]:
    """The counts table and the FDA record total printed in the audit report."""
    text = AUDIT_DOC.read_text(encoding="utf-8")

    def row(label: str) -> int:
        match = re.search(rf"\|\s*\**{re.escape(label)}[^|]*\|\s*\**([\d,]+)\**\s*\|", text)
        assert match, f"audit report has no row starting {label!r}"
        return int(match.group(1).replace(",", ""))

    records = re.search(r"([\d,]+) product records", text)
    assert records
    return {
        "audited": row("Formulary brands audited"),
        "shared_names": row("Brand names that also appear in the FDA directory"),
        "same_molecules": row("Same molecules on both sides"),
        "tier1": row("Collisions, Tier 1"),
        "tier2": row("Collisions, Tier 2"),
        "fda_records": int(records.group(1).replace(",", "")),
    }


def _app_tree() -> ast.Module:
    return ast.parse(APP.read_text(encoding="utf-8"))


def _app_object(name: str, extra: dict[str, Any] | None = None) -> Any:
    """Evaluate one top-level assignment or function of app.py without starting Streamlit."""
    namespace: dict[str, Any] = {"PK_BRAND_COLLISIONS": PK_BRAND_COLLISIONS, "Any": Any, **(extra or {})}
    for node in _app_tree().body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            exec(compile(ast.Module([node], []), str(APP), "exec"), namespace)  # noqa: S102 - repo source, parsed above
            return namespace[name]
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"app.py has no top-level {name}")


def test_audit_report_counts_match_the_formulary_data():
    counts = _audit_counts()
    tiers = [entry["tier"] for entry in PK_BRAND_COLLISIONS.values()]
    assert counts["audited"] == formulary_counts()["brands"]
    assert counts["tier1"] == tiers.count(1)
    assert counts["tier2"] == tiers.count(2)
    assert counts["shared_names"] - counts["same_molecules"] == len(PK_BRAND_COLLISIONS)


def test_streamlit_audit_scope_matches_the_audit_report():
    counts = _audit_counts()
    scope = _app_object("FDA_AUDIT_SCOPE")
    assert scope == {key: counts[key] for key in ("fda_records", "shared_names", "same_molecules")}


def test_streamlit_collision_rows_come_from_the_formulary_data():
    rows = _app_object("collision_evidence_rows")()
    assert [row["Brand"].lower() for row in rows] == sorted(
        PK_BRAND_COLLISIONS, key=lambda name: (PK_BRAND_COLLISIONS[name]["tier"], name)
    )
    for row in rows:
        entry = PK_BRAND_COLLISIONS[row["Brand"].lower()]
        assert row["Tier"] == str(entry["tier"])
        default_side = entry["international" if entry["default_reading"] == "international" else "pakistan"]
        shown_default = row["ClinGuard reads it as"].split(";")[0]
        assert shown_default == (default_side.get("label") or " + ".join(g.title() for g in default_side["generics"]))
        # The two market readings are different drugs, otherwise it would not be a collision.
        assert row["Pakistan (DRAP)"] != row["US FDA directory"]
    both = [row for row in rows if "hazard rules of both applied" in row["ClinGuard reads it as"]]
    assert len(both) == sum(1 for entry in PK_BRAND_COLLISIONS.values() if entry.get("hazard_rules") == "both")


def test_android_drawer_states_the_audit_scope_from_the_report():
    counts = _audit_counts()
    page = PAGE.read_text(encoding="utf-8")
    drawer = page[page.index('id="evidenceModal"'):page.index('id="settingsModal"')]
    assert f"{counts['fda_records']:,} product records" in drawer
    assert f"{counts['shared_names']} names appear in both" in drawer
    assert f"{counts['same_molecules']} hold the same molecules" in drawer
    # Brand counts and collision counts are filled from the data at load, never typed.
    assert 'data-collision-count="all"' in drawer and 'data-collision-count="tier1"' in drawer
    assert 'data-formulary-count="brands"' in drawer
    assert str(formulary_counts()["brands"]) not in drawer.replace(",", "")
    for name in PK_BRAND_COLLISIONS:
        assert name not in drawer.lower(), "collision names are rendered from PK_BRAND_COLLISIONS, not typed"


_DOM_STUB = """
const made = [];
function el() { return { style: {}, children: [], dataset: {}, textContent: "",
  appendChild(c) { this.children.push(c); return c; } }; }
const list = el();
const counters = [Object.assign(el(), { dataset: { collisionCount: "all" } }),
                  Object.assign(el(), { dataset: { collisionCount: "tier1" } })];
const document = {
  querySelectorAll(sel) { return sel === "[data-collision-count]" ? counters : []; },
  getElementById(id) { return id === "evCollisionList" ? list : null; },
  createElement() { const e = el(); made.push(e); return e; },
  createTextNode(text) { return { textContent: text }; },
};
function titleCase(s) { return s.replace(/\\b\\w/g, c => c.toUpperCase()); }
"""


def test_android_drawer_renders_one_row_per_collision():
    page = PAGE.read_text(encoding="utf-8")
    start = page.index("(function renderCollisionEvidence() {")
    snippet = page[start:page.index("})();", start) + len("})();")]
    assert "innerHTML" not in snippet, "data is written as text nodes only"
    formulary = FORMULARY_ASSET.read_text(encoding="utf-8")
    formulary = formulary[:formulary.index('if (typeof module !== "undefined"')]
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "drawer.js"
        script.write_text(
            formulary + _DOM_STUB + snippet
            + "\nprocess.stdout.write(JSON.stringify({counts: counters.map(c => c.textContent),"
            " rows: list.children.map(r => r.children.map(c => c.textContent).join(''))}));\n",
            encoding="utf-8",
        )
        proc = subprocess.run(["node", str(script)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    out = json.loads(proc.stdout)
    tiers = [entry["tier"] for entry in PK_BRAND_COLLISIONS.values()]
    assert out["counts"] == [str(len(tiers)), str(tiers.count(1))]
    assert len(out["rows"]) == len(PK_BRAND_COLLISIONS)
    python_rows = _app_object("collision_evidence_rows")()
    for js_row, py_row in zip(out["rows"], python_rows, strict=True):
        # Same order, same two readings as the Streamlit table.
        assert js_row.startswith(f"{py_row['Brand']} (Tier {py_row['Tier']}): ")
        assert f"{py_row['Pakistan (DRAP)']} in Pakistan" in js_row
        assert f"{py_row['US FDA directory']} in the US directory" in js_row


LINEAGE_SURFACES = {
    "app.py": APP,
    "Android Evidence drawer": PAGE,
    "README.md": README,
    "technical brief": BRIEF,
}


@pytest.mark.parametrize("label", sorted(LINEAGE_SURFACES))
def test_every_evidence_surface_says_which_model_is_trained(label):
    text = LINEAGE_SURFACES[label].read_text(encoding="utf-8")
    flat = re.sub(r"[*`_]|</?strong>", "", re.sub(r"\s+", " ", text))
    assert re.search(r"[Ll]atest trained model:? (is )?v3\.3c", flat), f"{label} must name v3.3c as the latest trained model"
    assert re.search(r"v3\.4 (Qwen3-4B LoRA )?model has not been trained|No v3\.4 model has been trained", flat), (
        f"{label} must say that no v3.4 model has been trained"
    )


def test_historical_study_numbers_are_still_on_both_screens():
    app = APP.read_text(encoding="utf-8")
    page = PAGE.read_text(encoding="utf-8")
    for needle in ("Study 4 · v3.3c Frontier RL (n=96)", "Study 3 · Dual-Physician IRR (n=108)", "0.9233", "94.4%"):
        assert needle in app
    for needle in ("κ = 0.923", "94.4%", "96/96", "ρ = 0.024", "Studies 1–4", "6 / 6 Closed"):
        assert needle in page
    # Study 4 is machine-scored; both screens now say so next to the number.
    assert "not by physicians" in app and "not by physicians" in page


def test_stale_stage_c_sentence_is_gone_from_both_screens():
    for path in (APP, PAGE):
        text = path.read_text(encoding="utf-8")
        assert "still asks for verification" not in text
        assert "clears this check" in text


def test_check_orders_screen_has_no_evidence_text():
    """The primary screen stays as it was: the new evidence text sits only in the drawer."""
    page = PAGE.read_text(encoding="utf-8")
    drawer_start, drawer_end = page.index('id="evidenceModal"'), page.index('id="settingsModal"')
    markup_end = page.index("<script>", drawer_end)
    outside = page[:drawer_start] + page[drawer_end:markup_end]
    for phrase in ("Look-Alike Audit", "No Silent Clear", "Latest trained model", "evCollisionList"):
        assert phrase not in outside
        assert phrase in page[drawer_start:drawer_end]


def test_validation_tab_formulary_view_renders():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception
    control = next(w for w in at.get("button_group") if "v3.5 Formulary & Look-Alike Audit" in getattr(w, "options", []))
    control.set_value("v3.5 Formulary & Look-Alike Audit").run()
    assert not at.exception
    frames = [df.value for df in at.dataframe]
    table = next(df for df in frames if "US FDA directory" in df.columns)
    assert len(table) == len(PK_BRAND_COLLISIONS)
    captions = " ".join(c.value for c in at.caption)
    counts = _audit_counts()
    assert f"{counts['fda_records']:,} product records" in captions
    assert f"{formulary_counts()['brands']:,} brands" in captions


def test_every_file_the_brief_cites_exists():
    cited = set(re.findall(r"`([\w./-]+\.(?:py|md|json|csv|yml|html|ipynb))`", BRIEF.read_text(encoding="utf-8")))
    assert len(cited) >= 20, "the brief cites its sources file by file"
    missing = sorted(path for path in cited if not (ROOT / path).exists())
    assert not missing, f"the brief cites files that are not in the repo: {missing}"


def test_brief_numbers_match_their_sources():
    brief = BRIEF.read_text(encoding="utf-8")
    counts, formulary = _audit_counts(), formulary_counts()
    study2 = json.loads((ROOT / "reports" / "study2_pk_brand_summary.json").read_text(encoding="utf-8"))
    study4 = json.loads((ROOT / "reports" / "v3_3c_frontier_rl" / "v3_3c_run_summary.json").read_text(encoding="utf-8"))
    part_a, llm = study2["part_a_brand_identification"], study2["part_b_adversarial_pairs"]["vanilla_llm_zeroshot"]
    expected = [
        f"{formulary['brands']:,} brands, {formulary['fdc']} FDCs",
        f"{counts['fda_records']:,} product records",
        f"{counts['shared_names']} names appear in both",
        f"{counts['same_molecules']} hold the same",
        f"{len(PK_BRAND_COLLISIONS)} are a different drug",
        f"zero-shot LLM 8/20 ({part_a['vanilla_llm_accuracy_pct']}%)",
        f"specificity {llm['specificity_pct']:.0f}%, accuracy {llm['accuracy_pct']:.0f}%",
        f"SFT {study4['v3_3c_sft']['hard_safety_pass_v3_3_pct']}% → Dr. GRPO {study4['v3_3c_grpo']['hard_safety_pass_v3_3_pct']}%",
        f"+{study4['v3_3c_grpo']['mean_reward_v3_3']}",
        f"Only {study4['nonzero_std_batches'].split('/')[0]} of 160 RL batches",
    ]
    flat = re.sub(r"\s+", " ", brief.replace("**", ""))
    for needle in expected:
        assert needle in flat, f"brief no longer states: {needle}"
