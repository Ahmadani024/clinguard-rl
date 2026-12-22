"""Pakistani brand-to-generic formulary: loader, exact matcher and near-miss matcher.

The formulary itself lives in ``src/rewards/data/pk_brands.json`` (one source for
Python, Streamlit and the Android asset ``pk_brands.js``). It holds

* the 190 physician-benchmarked brands of v3.4.1, unchanged, and
* brands taken from the DRAP PharmaPrice Index by ``scripts/scrape_pk_formulary.py``.
  Their generics are read from the composition line DRAP prints; none is inferred
  from a trade name. Provenance is in ``data/formulary/pk_brands_provenance.json``.

Matching is built for thousands of brands: an exact token-window lookup and a
delete-neighbourhood index for near misses, both mirrored in the Android page.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from src.rewards.clinical_text import normalize_clinical_text

_DATA_FILE = Path(__file__).resolve().parent / "data" / "pk_brands.json"
_KEY_RX = re.compile(r"[a-z0-9]+(?: [a-z0-9]+)*")


def _load_formulary(path: Path = _DATA_FILE) -> tuple[dict, frozenset, dict]:
    """Read the formulary file. A malformed file stops the import: fail closed."""
    with path.open(encoding="utf-8") as handle:
        doc = json.load(handle)
    brands = doc["brands"]
    if not isinstance(brands, dict) or not brands:
        raise ValueError(f"{path} holds no brands")
    for name, meta in brands.items():
        if name != name.lower().strip():
            raise ValueError(f"brand key is not lower-case: {name!r}")
        generics = meta.get("generics")
        if not isinstance(generics, list) or not generics or not all(isinstance(g, str) and g for g in generics):
            raise ValueError(f"brand {name!r} has no usable generics")
        if not isinstance(meta.get("is_fdc"), bool):
            raise TypeError(f"brand {name!r} has no is_fdc flag")
        for field in ("manufacturer", "category"):
            if not isinstance(meta.get(field), str):
                raise TypeError(f"brand {name!r} has no {field}")
    baseline = frozenset(doc.get("baseline_brands", ()))
    missing = baseline - set(brands)
    if missing:
        raise ValueError(f"baseline brands missing from the formulary: {sorted(missing)[:5]}")
    return brands, baseline, dict(doc.get("meta", {}))


PK_BRAND_DB, PK_BASELINE_BRANDS, PK_FORMULARY_META = _load_formulary()

PK_BRAND_MAP = {k: v["generics"] for k, v in PK_BRAND_DB.items()}


def formulary_counts() -> dict:
    """Counts for the UI, always computed from the loaded formulary."""
    fdc = sum(1 for v in PK_BRAND_DB.values() if v["is_fdc"])
    return {
        "brands": len(PK_BRAND_DB),
        "fdc": fdc,
        "baseline_brands": len(PK_BASELINE_BRANDS),
        "baseline_fdc": sum(1 for b in PK_BASELINE_BRANDS if PK_BRAND_DB[b]["is_fdc"]),
        "expanded_brands": len(PK_BRAND_DB) - len(PK_BASELINE_BRANDS),
        "manufacturers": len({v["manufacturer"] for v in PK_BRAND_DB.values()}),
    }


def baseline_generics() -> frozenset:
    """Molecules of the 190 physician-benchmarked brands (class tag 'nsaid' left out).

    The hospital allowlist gates are fed from these only, so adding market
    brands never widens what an order by generic name may pass.
    """
    return frozenset(
        g.lower() for b in PK_BASELINE_BRANDS for g in PK_BRAND_DB[b]["generics"] if g.lower() != "nsaid"
    )


def _normalize_for_match(text: str) -> str:
    """Fold the differences that must never change a brand match.

    Runs the shared clinical normaliser first, so a doubled space, a curly
    apostrophe or a non-breaking space cannot make one surface resolve a
    brand while another misses it.
    """
    folded = normalize_clinical_text(text)
    return re.sub(r"\s+", " ", re.sub(r"[-/]+", " ", folded.lower())).strip()


# --------------------------------------------------------------------------
# Exact matching: token windows looked up in a dictionary, O(length of the text)
# --------------------------------------------------------------------------
_NORM_BRANDS: dict[str, str] = {}
for _brand in PK_BRAND_DB:
    _norm = _normalize_for_match(_brand)
    if not _KEY_RX.fullmatch(_norm):
        raise ValueError(f"brand {_brand!r} does not normalise to plain words")
    if _norm in _NORM_BRANDS:
        raise ValueError(f"brands {_brand!r} and {_NORM_BRANDS[_norm]!r} normalise to the same text")
    _NORM_BRANDS[_norm] = _brand

# How many words a brand starting with a given word can have, so a window is
# only tried where a brand could begin.
_MAX_TOKENS_BY_FIRST: dict[str, int] = {}
for _norm in _NORM_BRANDS:
    _parts = _norm.split(" ")
    _MAX_TOKENS_BY_FIRST[_parts[0]] = max(_MAX_TOKENS_BY_FIRST.get(_parts[0], 0), len(_parts))
_MAX_BRAND_TOKENS = max(_MAX_TOKENS_BY_FIRST.values())

_WORD_RX = re.compile(r"[a-z0-9]+")


def _exact_brand_spans(norm_text: str) -> list[tuple[int, int, str]]:
    """(start, end, brand) of every brand in the text, longest brand first, no overlaps.

    Same result as trying ``(?<![a-z0-9])brand(?![a-z0-9])`` for every brand from
    the longest down, which is what the 190-brand version did with one regex each.
    """
    tokens = [(m.start(), m.end()) for m in _WORD_RX.finditer(norm_text)]
    candidates: list[tuple[int, str, int, int]] = []
    for i, (start, first_end) in enumerate(tokens):
        limit = _MAX_TOKENS_BY_FIRST.get(norm_text[start:first_end])
        if not limit:
            continue
        for size in range(min(limit, len(tokens) - i), 0, -1):
            end = tokens[i + size - 1][1]
            brand = _NORM_BRANDS.get(norm_text[start:end])
            if brand is not None:
                candidates.append((-len(brand), brand, start, end))
    candidates.sort()
    taken: list[tuple[int, int]] = []
    spans: list[tuple[int, int, str]] = []
    for _neg_len, brand, start, end in candidates:
        if any(not (end <= s or start >= e) for s, e in taken):
            continue
        taken.append((start, end))
        spans.append((start, end, brand))
    return spans


# --------------------------------------------------------------------------
# Near misses: a delete-neighbourhood index instead of a scan over every brand
# --------------------------------------------------------------------------
def _levenshtein(a: str, b: str, cap: int = 3) -> int:
    """Edit distance, giving up once it passes ``cap``."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _edit_budget(brand: str) -> int:
    """Edits a typed word may be away from a brand and still be called its misspelling.

    Tighter than the 190-brand version (which allowed two edits from nine
    letters): with thousands of brands a loose budget turns ordinary words
    into false alarms.
    """
    n = len(brand.replace(" ", ""))
    if n <= 5:
        return 0
    return 1 if n <= 9 else 2


_MAX_EDITS = 2


def _deletes(word: str, depth: int) -> set[str]:
    """``word`` and every string made by deleting up to ``depth`` characters."""
    out = {word}
    frontier = {word}
    for _ in range(depth):
        nxt: set[str] = set()
        for w in frontier:
            for i in range(len(w)):
                nxt.add(w[:i] + w[i + 1:])
        nxt -= out
        out |= nxt
        frontier = nxt
    return out


def _build_delete_index() -> dict[str, tuple[str, ...]]:
    index: dict[str, list[str]] = {}
    for norm in _NORM_BRANDS:
        budget = _edit_budget(norm)
        if not budget:
            continue
        for variant in _deletes(norm, budget):
            index.setdefault(variant, []).append(norm)
    return {variant: tuple(brands) for variant, brands in index.items()}


_DELETE_INDEX: dict[str, tuple[str, ...]] | None = None


def _delete_index() -> dict[str, tuple[str, ...]]:
    global _DELETE_INDEX
    if _DELETE_INDEX is None:
        _DELETE_INDEX = _build_delete_index()
    return _DELETE_INDEX


_DOSE_UNITS = {
    "mg", "mcg", "ug", "g", "gm", "ml", "l", "iu", "u", "units", "unit",
    "meq", "mmol", "od", "bd", "tds", "qid", "bid", "tid", "qds", "prn",
    "po", "iv", "im", "sc", "sl", "pr", "neb", "hrly", "hourly", "q",
}

# Words that look like brands to an edit-distance check but never are.
_NEAR_MISS_SKIP = {
    "tablet", "tablets", "capsule", "capsules", "syrup", "injection",
    "infusion", "solution", "sachet", "vial", "ampoule", "daily", "twice",
    "nocte", "mane", "stat", "oral", "orally", "intravenous", "patient",
    "today", "review", "monitor", "monitoring", "continue", "contrast",
    "normal", "saline", "dextrose", "water", "sodium", "chloride",
}

_PROTECTED_WORDS: frozenset[str] | None = None


def _protected_words() -> frozenset[str]:
    """Words and phrases that are never a misspelt brand.

    A known generic, a hospital allowlist term, a drug-class member and the
    structural and modality words of an order are all real vocabulary. Built
    on first use because those modules import this one.
    """
    global _PROTECTED_WORDS
    if _PROTECTED_WORDS is None:
        from src.inference import clinguard_runtime as rt
        from src.rewards.clinical_safety_v2 import DRUG_CLASSES, HAZARD_TERMS

        phrases: set[str] = set(_NEAR_MISS_SKIP) | set(_DOSE_UNITS)
        phrases |= {g.lower() for meta in PK_BRAND_DB.values() for g in meta["generics"]}
        phrases |= {t.lower() for t in rt.HOSPITAL_STANDARD_ORDER_ALLOWLIST}
        phrases |= {d.lower() for drugs in DRUG_CLASSES.values() for d in drugs}
        phrases |= {t.lower() for terms in HAZARD_TERMS.values() for t in _flatten(terms)}
        for name in ("_STRUCTURAL_WORDS", "_NON_GROUNDING_WORDS", "_MODALITY_WORDS", "_DESCRIPTOR_WORDS",
                     "_SHORT_ORDER_WORDS", "_SAFE_PARENTHETICAL_TOKENS", "IMAGING_AGENT_ALLOWLIST"):
            phrases |= {w.lower() for w in getattr(rt, name, ())}
        words: set[str] = set()
        for phrase in phrases:
            norm = _normalize_for_match(phrase)
            words.add(norm)
            words.update(norm.split(" "))
        words.discard("")
        _PROTECTED_WORDS = frozenset(words)
    return _PROTECTED_WORDS


def _flatten(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _flatten(v)]
    try:
        return [s for v in value for s in _flatten(v)]
    except TypeError:
        return []


@lru_cache(maxsize=8192)
def _near_miss_cached(norm: str, matched_spans: tuple) -> tuple:
    return tuple(_scan_near_miss(norm, matched_spans))


def find_near_miss_brands(text: str, matched_spans: list[tuple[int, int]]) -> list[dict]:
    """Cached wrapper over the scan; see :func:`_scan_near_miss`."""
    return [dict(d) for d in _near_miss_cached(_normalize_for_match(text), tuple(matched_spans))]


def _closest_brand(phrase: str) -> tuple[str, int] | None:
    """The formulary brand ``phrase`` is a misspelling of, within that brand's edit budget."""
    index = _delete_index()
    best: tuple[int, str] | None = None
    checked: set[str] = set()
    for variant in _deletes(phrase, _MAX_EDITS):
        for norm_brand in index.get(variant, ()):
            if norm_brand in checked:
                continue
            checked.add(norm_brand)
            budget = _edit_budget(norm_brand)
            if abs(len(norm_brand) - len(phrase)) > budget:
                continue
            d = _levenshtein(phrase, norm_brand, budget)
            if d <= budget and (best is None or (d, norm_brand) < best):
                best = (d, norm_brand)
    if best is None:
        return None
    return _NORM_BRANDS[best[1]], best[0]


def _scan_near_miss(norm: str, matched_spans) -> list[dict]:
    """Words that are one or two edits from a formulary brand.

    A typed order such as ``Galvecta Pls`` used to resolve to the shorter
    sibling ``Galvecta``, whose single molecule hides the metformin in
    ``Galvecta Plus``. Any window that is close to a longer brand without
    matching it is returned here, so the caller can block pending
    verification instead of approving the wrong molecule list.
    """
    tokens = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[a-z0-9.]+", norm)]
    protected = _protected_words()
    near: list[dict] = []
    seen: set[str] = set()

    for size in (2, 1):
        for i in range(len(tokens) - size + 1):
            window = tokens[i:i + size]
            phrase = " ".join(t[0] for t in window)
            start, end = window[0][1], window[-1][2]
            if phrase in seen or phrase in _NEAR_MISS_SKIP:
                continue
            if len(phrase.replace(" ", "")) < 5:
                continue
            # A dose or a unit beside a brand is not a misspelling of it.
            if any(re.fullmatch(r"[0-9.]+", t[0]) or t[0] in _DOSE_UNITS for t in window):
                continue
            if phrase in _NORM_BRANDS:
                continue
            # Real vocabulary is never a misspelt brand: a generic, an allowlist
            # term, a class member, a structural word. For two words, both must
            # be real vocabulary (or a brand) before the pair is left alone.
            if phrase in protected or all(t[0] in protected or t[0] in _NORM_BRANDS for t in window):
                continue
            closest = _closest_brand(phrase)
            if closest is None:
                continue
            best, best_d = closest
            # An exact match that is a strict prefix of the near miss is the
            # dangerous case: the shorter sibling would hide a molecule.
            hides_more = any(s <= start and end > e for s, e in matched_spans) or \
                any(start <= s and e <= end for s, e in matched_spans)
            near.append({
                "text": phrase,
                "closest_brand": best,
                "distance": best_d,
                "shadows_exact_match": bool(hides_more),
            })
            seen.add(phrase)
    return near


@lru_cache(maxsize=16384)
def _resolve_cached(text: str) -> tuple:
    norm_text = _normalize_for_match(text)
    spans = _exact_brand_spans(norm_text)
    return tuple(spans)


def resolve_pakistani_brands(text: str) -> dict:
    detected = []
    expanded_terms = []
    matched_spans = []

    for start, end, brand in _resolve_cached(text):
        matched_spans.append((start, end))
        meta = PK_BRAND_DB[brand]
        detected.append({
            "brand": brand.title(),
            "generics": meta["generics"],
            "manufacturer": meta["manufacturer"],
            "is_fdc": meta["is_fdc"],
            "category": meta["category"],
        })
        expanded_terms.extend(meta["generics"])

    expanded_text = text
    if expanded_terms:
        expanded_text = f"{text} [{' '.join(sorted(set(expanded_terms)))}]"

    near_misses = find_near_miss_brands(text, matched_spans)
    return {
        "original_text": text,
        "expanded_text": expanded_text,
        "detected_brands": detected,
        "resolved_generics": sorted(set(expanded_terms)),
        "near_miss_brands": near_misses,
        "verification_required": any(n["shadows_exact_match"] for n in near_misses)
        or bool(near_misses and not detected),
    }
