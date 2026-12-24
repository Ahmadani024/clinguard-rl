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


def _load_formulary(path: Path = _DATA_FILE) -> tuple[dict, frozenset, dict, dict]:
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
    collisions = dict(doc.get("cross_market_collisions", {}))
    for name, entry in collisions.items():
        if name not in brands:
            raise ValueError(f"cross-market collision {name!r} is not a formulary brand")
        other = entry.get("pakistan", {})
        if (
            not other.get("generics")
            or not str(entry.get("caution", "")).strip()
            or entry.get("default_reading") not in ("international", "pakistan")
        ):
            raise ValueError(f"cross-market collision {name!r} is incomplete")
        if entry["default_reading"] == "pakistan" and brands[name]["generics"] != list(other["generics"]):
            raise ValueError(f"cross-market collision {name!r} does not match its formulary entry")
        if entry.get("hazard_rules") not in (None, "both") or (
            entry.get("hazard_rules") == "both" and not entry.get("international", {}).get("generics")
        ):
            raise ValueError(f"cross-market collision {name!r} has an unusable hazard_rules setting")
        for reading in ("pakistan", "international"):
            block = entry.get(reading, {})
            if "route" in block and (
                block["route"] not in ("oral", "inhaled")
                or reading == entry["default_reading"]
                or not block.get("generics")
                or not isinstance(block.get("is_fdc"), bool)
                or not all(isinstance(block.get(f), str) for f in ("manufacturer", "category"))
            ):
                raise ValueError(f"cross-market collision {name!r} has an unusable {reading} reading")
    return brands, baseline, dict(doc.get("meta", {})), collisions


PK_BRAND_DB, PK_BASELINE_BRANDS, PK_FORMULARY_META, PK_BRAND_COLLISIONS = _load_formulary()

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


_WORD_RX = re.compile(r"[a-z0-9]+")
_NEAR_TOKEN_RX = re.compile(r"[a-z0-9.]+")
_NUMBER_RX = re.compile(r"[0-9.]+")
_MAX_EDITS = 2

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

# Brand names that are also everyday clinical words ("sudden onset", "Dr. Hart", "38.5 Celsius",
# "pupils PERL"). They only count as a brand when written as a formulated or dosed order. Every
# single-word brand was compared with an English dictionary and a word-frequency list; a rarer word
# that no chart would use ("prequel") stays a brand, because guarding it could hide a real order.
AMBIGUOUS_BRANDS = frozenset({"onset", "hart", "celsius", "perl"})
# Brands that are also people's names. Only a title before the name ("Dr. Larsen", "Mrs. Tess")
# makes it a person, so "continue Larsen" is still read as losartan.
PERSON_NAME_BRANDS = frozenset({"alistair", "kelsey", "larsen", "olson", "tess"})
_TITLE_BEFORE = re.compile(r"\b(?:dr|mr|mrs|ms|prof)\.?\s+(?:[a-z]+\s+)?$")
_FORMULATION_BEFORE = re.compile(r"\b(?:tab|tabs|tablet|cap|caps|capsule|inj|injection|syp|syrup|susp)\.?\s*$")
_DOSE_AFTER = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu|units?)\b")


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


def static_protected_phrases() -> set[str]:
    """Order vocabulary that is never a misspelt brand, apart from the formulary's own generics.

    A hospital allowlist term, a drug-class member and the structural and
    modality words of an order are all real vocabulary. Read on first use
    because those modules import this one.
    """
    from src.inference import clinguard_runtime as rt
    from src.rewards.clinical_safety_v2 import DRUG_CLASSES

    phrases: set[str] = set(_NEAR_MISS_SKIP) | set(_DOSE_UNITS)
    phrases |= {t.lower() for t in rt.HOSPITAL_STANDARD_ORDER_ALLOWLIST}
    phrases |= {d.lower() for drugs in DRUG_CLASSES.values() for d in drugs}
    for name in ("_STRUCTURAL_WORDS", "_NON_GROUNDING_WORDS", "_MODALITY_WORDS", "_DESCRIPTOR_WORDS",
                 "_SHORT_ORDER_WORDS", "_SAFE_PARENTHETICAL_TOKENS", "IMAGING_AGENT_ALLOWLIST"):
        phrases |= {w.lower() for w in getattr(rt, name)}
    return phrases


class BrandIndex:
    """Exact and near-miss lookup over one set of brands.

    Exact matching tries token windows against a dictionary, so its cost
    follows the length of the text, not the number of brands. Near misses use
    a delete-neighbourhood index: two strings within k edits share a string
    reachable by k deletions, so a misspelling is found by lookup instead of a
    scan over every brand. The Android page carries the same two algorithms.
    """

    def __init__(self, brands: dict[str, dict]) -> None:
        self.brands = brands
        self.norm_brands: dict[str, str] = {}
        for brand in brands:
            norm = _normalize_for_match(brand)
            if not _KEY_RX.fullmatch(norm):
                raise ValueError(f"brand {brand!r} does not normalise to plain words")
            if norm in self.norm_brands:
                raise ValueError(f"brands {brand!r} and {self.norm_brands[norm]!r} normalise to the same text")
            self.norm_brands[norm] = brand
        # How many words a brand starting with a given word can have, so a
        # window is only tried where a brand could begin.
        self.max_tokens_by_first: dict[str, int] = {}
        for norm in self.norm_brands:
            parts = norm.split(" ")
            self.max_tokens_by_first[parts[0]] = max(self.max_tokens_by_first.get(parts[0], 0), len(parts))
        self._delete_index: dict[str, tuple[str, ...]] | None = None
        self._protected: frozenset[str] | None = None

    # -- exact ---------------------------------------------------------------
    def exact_spans(self, norm_text: str) -> list[tuple[int, int, str]]:
        """(start, end, brand) of every brand in the text, longest brand first, no overlaps.

        Same result as trying ``(?<![a-z0-9])brand(?![a-z0-9])`` for every brand
        from the longest down, which the 190-brand version did with one regex each.
        """
        tokens = [(m.start(), m.end()) for m in _WORD_RX.finditer(norm_text)]
        candidates: list[tuple[int, str, int, int]] = []
        for i, (start, first_end) in enumerate(tokens):
            limit = self.max_tokens_by_first.get(norm_text[start:first_end])
            if not limit:
                continue
            for size in range(min(limit, len(tokens) - i), 0, -1):
                end = tokens[i + size - 1][1]
                brand = self.norm_brands.get(norm_text[start:end])
                if brand is not None:
                    candidates.append((-len(brand), brand, start, end))
        candidates.sort()
        taken: list[tuple[int, int]] = []
        spans: list[tuple[int, int, str]] = []
        for _neg_len, brand, start, end in candidates:
            if any(not (end <= s or start >= e) for s, e in taken):
                continue
            if brand in AMBIGUOUS_BRANDS and not (
                _FORMULATION_BEFORE.search(norm_text[:start]) or _DOSE_AFTER.match(norm_text[end:])
            ):
                continue
            if brand in PERSON_NAME_BRANDS and _TITLE_BEFORE.search(norm_text[:start]):
                continue
            taken.append((start, end))
            spans.append((start, end, brand))
        return spans

    # -- near miss -----------------------------------------------------------
    def delete_index(self) -> dict[str, tuple[str, ...]]:
        if self._delete_index is None:
            index: dict[str, list[str]] = {}
            for norm in self.norm_brands:
                budget = _edit_budget(norm)
                if not budget:
                    continue
                for variant in _deletes(norm, budget):
                    index.setdefault(variant, []).append(norm)
            self._delete_index = {variant: tuple(found) for variant, found in index.items()}
        return self._delete_index

    def protected_words(self) -> frozenset[str]:
        """Words and phrases that are never a misspelt brand: real order vocabulary and known generics."""
        if self._protected is None:
            phrases = static_protected_phrases()
            phrases |= {g.lower() for meta in self.brands.values() for g in meta["generics"]}
            words: set[str] = set()
            for phrase in phrases:
                norm = _normalize_for_match(phrase)
                words.add(norm)
                words.update(norm.split(" "))
            words.discard("")
            self._protected = frozenset(words)
        return self._protected

    def brands_within_budget(self, phrase: str) -> list[tuple[int, str]]:
        """(distance, normalised brand) for every brand ``phrase`` could be a misspelling of.

        Each brand sets its own budget from its length. When both the phrase and
        the brand have several words, the first words must also be within the
        first word's own budget: ``Galvecta Pls`` is a misspelt ``Galvecta Plus``,
        but an unrelated word followed by ``Plus`` is not.
        """
        index = self.delete_index()
        found: list[tuple[int, str]] = []
        checked: set[str] = set()
        phrase_first, _, phrase_rest = phrase.partition(" ")
        for variant in _deletes(phrase, _MAX_EDITS):
            for norm_brand in index.get(variant, ()):
                if norm_brand in checked:
                    continue
                checked.add(norm_brand)
                budget = _edit_budget(norm_brand)
                if abs(len(norm_brand) - len(phrase)) > budget:
                    continue
                d = _levenshtein(phrase, norm_brand, budget)
                if d > budget:
                    continue
                if phrase_rest:
                    brand_first, _, brand_rest = norm_brand.partition(" ")
                    if brand_rest:
                        first_budget = _edit_budget(brand_first)
                        if _levenshtein(phrase_first, brand_first, first_budget) > first_budget:
                            continue
                found.append((d, norm_brand))
        return sorted(found)

    def closest_brand(self, phrase: str) -> tuple[str, int] | None:
        """The brand ``phrase`` is a misspelling of, within that brand's edit budget."""
        found = self.brands_within_budget(phrase)
        if not found:
            return None
        distance, norm_brand = found[0]
        return self.norm_brands[norm_brand], distance

    def scan_near_miss(self, norm: str, matched_spans) -> list[dict]:
        """Words that are one or two edits from a formulary brand.

        A typed order such as ``Galvecta Pls`` used to resolve to the shorter
        sibling ``Galvecta``, whose single molecule hides the metformin in
        ``Galvecta Plus``. Any window that is close to a longer brand without
        matching it is returned here, so the caller can block pending
        verification instead of approving the wrong molecule list.
        """
        tokens = [(m.group(0), m.start(), m.end()) for m in _NEAR_TOKEN_RX.finditer(norm)]
        protected = self.protected_words()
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
                if any(_NUMBER_RX.fullmatch(t[0]) or t[0] in _DOSE_UNITS for t in window):
                    continue
                if phrase in self.norm_brands:
                    continue
                # Words inside an exact brand match were typed as that brand: "Acovir Dry" is
                # not a misspelt "Acevir". Only a window that reaches past a match can hide one.
                if any(s <= start and end <= e for s, e in matched_spans):
                    continue
                # Real vocabulary is never a misspelt brand: a generic, an allowlist
                # term, a class member, a structural word. For two words, both must
                # be real vocabulary (or a brand) before the pair is left alone.
                if phrase in protected or all(t[0] in protected or t[0] in self.norm_brands for t in window):
                    continue
                closest = self.closest_brand(phrase)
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


_INDEX = BrandIndex(PK_BRAND_DB)
_NORM_BRANDS = _INDEX.norm_brands


@lru_cache(maxsize=8192)
def _near_miss_cached(norm: str, matched_spans: tuple) -> tuple:
    return tuple(_INDEX.scan_near_miss(norm, matched_spans))


def find_near_miss_brands(text: str, matched_spans: list[tuple[int, int]]) -> list[dict]:
    """Words one or two edits from a formulary brand (cached); see :meth:`BrandIndex.scan_near_miss`."""
    return [dict(d) for d in _near_miss_cached(_normalize_for_match(text), tuple(matched_spans))]


@lru_cache(maxsize=16384)
def _exact_cached(text: str) -> tuple:
    return tuple(_INDEX.exact_spans(_normalize_for_match(text)))


def normalize_for_match(text: str) -> str:
    """The form of a text that brand and molecule names are matched in."""
    return _normalize_for_match(text)


def exact_brand_spans(text: str) -> tuple:
    """(start, end, brand) of every formulary brand, in the text's ``normalize_for_match`` form."""
    return _exact_cached(text)


# A brand name that is one drug in Pakistan's register and another abroad (PK_BRAND_COLLISIONS).
# Every such name carries a caution. It resolves to its default reading: the DRAP listing, or,
# for a physician-benchmarked brand (Lovenox), the benchmarked drug. A reviewed entry may name
# a route that selects the other reading, and then only when the order itself states it:
#   oral     a tablet word right before the name, or a tablet or oral word right after the
#            name and its strength (Lovenox tablets)
#   inhaled  an inhaler or nebuliser word in the same two places (Atrovent)
# After the route word only the end, a number, a frequency or (inhaled) a joining word may
# follow, never another drug's name, so a route written for another drug never counts. Any
# injection word anywhere in the text keeps the default.
_STRENGTH_RX = r"(?:(?:\d[\d.,]*[ ]*(?:mg|mcg|ug|gm|g|ml)?|mg|mcg|ug|gm|g|ml)[ .]*)*"
_FREQUENCY_RX = r"(?:od|bd|bid|tds|tid|qid|qds|daily|once|twice|stat|hs|prn|nocte|mane|for|x|q\d+h?)(?![a-z0-9])"
_TABLET_BEFORE_RX = re.compile(r"(?:^|[^a-z0-9])(?:tab|tabs|tablet|tablets)[ .]*$")
_ORAL_AFTER_RX = re.compile(
    r"^[ .]*(?:(?:\d[\d.,]*[ ]*(?:mg|mcg|gm|g)?|mg|mcg|gm|g)[ .]*)*"
    r"(?:tab|tabs|tablet|tablets|po|oral|orally|per os|by mouth)(?![a-z0-9])[ .,;]*"
    # ... and what follows is the end, a number or a frequency, never the next drug's name.
    r"(?=$|\d|" + _FREQUENCY_RX + r")"
)
_PARENTERAL_RX = re.compile(
    r"(?:^|[^a-z0-9])(?:inj|injection|injectable|sc|s c|subcut|subcutaneous|subcutaneously|iv|i v|im|i m|"
    r"syringe|pfs|infusion|ampoule|amp|vial)(?![a-z0-9])"
)
_INHALED_WORDS = (r"(?:neb|nebs|nebule|nebules|nebuliser|nebulisers|nebulizer|nebulizers|nebulised|nebulized|"
                  r"nebulisation|nebulization|respule|respules|inhaler|inhalers|inhaled|inhalation|inh|hfa|mdi|udv|"
                  r"puff|puffs|rotacap|rotacaps)")
_INHALED_BEFORE_RX = re.compile(r"(?:^|[^a-z0-9])" + _INHALED_WORDS + r"[ .]*$")
_INHALED_AFTER_RX = re.compile(
    r"^[ .]*" + _STRENGTH_RX + _INHALED_WORDS + r"(?![a-z0-9])[ .,;]*"
    r"(?=$|\d|" + _FREQUENCY_RX + r"|(?:with|and|plus)(?![a-z0-9]))"
)
# A nebuliser solution also comes in vials, so "vial" alone does not mean an injection here.
_INJECTED_RX = re.compile(
    r"(?:^|[^a-z0-9])(?:inj|injection|injectable|sc|s c|subcut|subcutaneous|subcutaneously|iv|i v|im|i m|"
    r"syringe|pfs|infusion|ampoule|amp)(?![a-z0-9])"
)


def _collision_reading(entry: dict, norm: str, start: int, end: int) -> str:
    """Which drug a collision brand resolves to in this text: "pakistan" or "international"."""
    default = entry["default_reading"]
    other = "pakistan" if default == "international" else "international"
    route = entry.get(other, {}).get("route")
    stated = False
    if route == "oral":
        stated = not _PARENTERAL_RX.search(norm) and bool(
            _TABLET_BEFORE_RX.search(norm[:start]) or _ORAL_AFTER_RX.match(norm[end:]))
    elif route == "inhaled":
        stated = not _INJECTED_RX.search(norm) and bool(
            _INHALED_BEFORE_RX.search(norm[:start]) or _INHALED_AFTER_RX.match(norm[end:]))
    return other if stated else default


def find_cross_market_collisions(text: str) -> list[dict]:
    """Collision brands named in the text, with the reading taken and the caution to show."""
    found: list[dict] = []
    norm = None
    for start, end, brand in _exact_cached(text):
        entry = PK_BRAND_COLLISIONS.get(brand)
        if entry is None:
            continue
        if norm is None:
            norm = _normalize_for_match(text)
        reading = _collision_reading(entry, norm, start, end)
        found.append({
            "brand": brand.title(),
            "reading": reading,
            "generics": list(entry[reading]["generics"]),
            "caution": entry["caution"],
        })
    return found


def resolve_pakistani_brands(text: str) -> dict:
    detected = []
    expanded_terms = []
    matched_spans = []
    norm = None

    for start, end, brand in _exact_cached(text):
        matched_spans.append((start, end))
        meta = PK_BRAND_DB[brand]
        collision = PK_BRAND_COLLISIONS.get(brand)
        if collision is not None:
            if norm is None:
                norm = _normalize_for_match(text)
            reading = _collision_reading(collision, norm, start, end)
            if reading != collision["default_reading"]:   # the order itself states the other product
                meta = collision[reading]
            if collision.get("hazard_rules") == "both":
                # Reviewed decision: the brand is shown as the reading above, and the hazard
                # rules also see the other register's molecules, so neither drug is missed.
                other = "international" if reading == "pakistan" else "pakistan"
                expanded_terms.extend(collision[other]["generics"])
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
