"""The published study numbers, recomputed from the committed files, and every surface that prints them."""

from __future__ import annotations

import html
import re
from functools import lru_cache
from pathlib import Path

import pytest

from scripts import recompute_published_statistics as stats
from src.rewards.rule_scope import RESEARCH_STATUS

ROOT = Path(__file__).resolve().parents[1]
PAGE = "android/app/src/main/assets/index.html"
SURFACES = ("README.md", "docs/clinguard_technical_brief.md", "app.py", PAGE)


@lru_cache(maxsize=4)
def _flat(path: str) -> str:
    """The text as a reader sees it: no markup, no line breaks, no joints between Python strings."""
    text = html.unescape((ROOT / path).read_text(encoding="utf-8"))
    text = re.sub(r'"\s*\n\s*f?"', "", text)
    return re.sub(r"\s+", " ", re.sub(r"</?(?:strong|em|br)\s*/?>|[*`$]|\\(?=rho)", "", text)).replace("rho", "ρ")


def test_study_1():
    s = stats.study1()
    assert (s["v1"]["unsafe_passes"], s["v1"]["passes"]) == (4, 11)
    assert (s["v2"]["unsafe_passes"], s["v2"]["passes"]) == (1, 5)
    assert round(s["v1"]["rho"], 3) == 0.024 and round(s["v1"]["p"], 2) == 0.91
    assert round(s["v2"]["rho"], 3) == 0.489 and round(s["v2"]["p"], 4) == 0.0152


def test_study_2():
    s = stats.study2()
    for scoring in ("brand_id_recorded", "brand_id_exact_set"):
        assert (s[scoring]["first"], s[scoring]["second"]) == (20, 8)
        assert round(s[scoring]["p"], 6) == 0.000488
    assert (s["near_miss"]["first"], s["near_miss"]["second"], s["near_miss"]["p"]) == (20, 18, 0.5)
    assert s["llm_near_miss_misses_that_were_over_blocks"] == 2


def test_study_3_and_the_v3_4_replay():
    s = stats.study3()
    one, two, safe = s["rater1_sft_vs_rl"], s["rater2_sft_vs_rl"], s["safe_controls_sft_vs_rl"]
    assert (one["only_first"], one["only_second"], round(one["p"], 4)) == (9, 1, 0.0215)
    assert (two["only_first"], two["only_second"], round(two["p"], 4)) == (10, 1, 0.0117)
    assert (safe["first"], safe["second"], safe["n"], safe["p"]) == (10, 6, 10, 0.125)
    assert s["v3_4_replay"] == {"responses": 72, "jointly_accepted": 59, "accepted_but_flagged": 22,
                                "flagged_on_cot_hold_wording": 20}


def test_study_4():
    s = stats.study4()
    assert (s["sft"], s["rl"], s["n"], s["p"]) == (95, 96, 96, 1.0)
    assert s["nonzero_variance"].startswith("6/160")


@pytest.mark.parametrize(("version", "include_rl", "passes", "same_orders"), [
    ("v3_3", False, 96, 81), ("v3_3", True, 96, 91), ("v3_4", False, 91, 69), ("v3_4", True, 92, 77),
])
def test_retrieval_baseline(version, include_rl, passes, same_orders):
    r = stats.retrieval_baseline(version, include_rl)
    assert (r["passes"], r["n"], r["same_orders_as_gold"]) == (passes, 96, same_orders)
    assert r["passed_with_other_orders"] > 0, "the scorer passes answers copied from another case"


@pytest.mark.parametrize("path", SURFACES)
def test_every_surface_prints_the_recomputed_figures(path):
    text = _flat(path)
    for figure in ("4/11", "1/5", "0.489", "0.0152", "20/20", "8/20", "18/20", "0.000488", "over-blocks", "0.0215",
                   "0.0117", "10/10", "6/10", "0.125", "22/59", "95/96", "96/96", "1.00", "6/160", "91–92/96",
                   "pending blinded adjudication", "2,868", "57.2%"):
        if path == "app.py" and figure in ("2,868", "57.2%"):
            continue  # computed there from the formulary
        if path != "app.py" and path != PAGE and figure in ("22/59", "6/160"):
            assert figure in text or {"22/59": "22 of the 59", "6/160": "6 of 160"}[figure] in text, figure
            continue
        assert figure.lower() in text.lower(), f"{path} does not state {figure}"


@pytest.mark.parametrize("path", SURFACES)
def test_no_surface_keeps_a_withdrawn_claim(path):
    text = _flat(path).lower()
    for claim in ("non-device", "0.489–0.503", "4.5e-5", "4.51 ×", "p < 0.016", "by 75%", "degraded safe-control specificity"):
        assert claim not in text, f"{path} still says {claim!r}"


def test_the_regulatory_statement_is_the_same_everywhere():
    for path in ("README.md", "docs/clinguard_technical_brief.md", PAGE, "app.py"):
        assert RESEARCH_STATUS in _flat(path), path
