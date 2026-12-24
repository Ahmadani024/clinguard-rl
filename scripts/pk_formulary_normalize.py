"""Deterministic normalisation of DRAP index rows: product name -> brand key,
composition line -> canonical INN generics.

Two rules run through everything here:

* nothing is inferred from a trade name. Generics come only from the
  composition text, and only through the reviewed vocabulary in
  ``data/formulary/inn_vocabulary.json``;
* a composition is accepted only when every word of it is accounted for (a
  known molecule, a salt attached to one, a strength, a dosage-form word).
  One unexplained word and the row is set aside, so an unknown third
  ingredient can never be dropped silently.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VOCABULARY_FILE = REPO_ROOT / "data" / "formulary" / "inn_vocabulary.json"
COLLISIONS_FILE = REPO_ROOT / "data" / "formulary" / "cross_market_collisions.json"

_SPLIT_RX = re.compile(r"[^a-z0-9µ%]+")
_CONNECTORS = frozenset({"as", "eq", "eqv", "eqt", "equivalent", "equiv", "to"})
_TRANSPARENT = frozenset({"the", "a", "an", "its", "of", "form", "base", "salt"})
_EQUIVALENCE = frozenset({"eq", "eqv", "eqt", "equivalent", "equiv", "equ"})
_NUMERIC_RX = re.compile(r".*\d.*")


def fold(text: str) -> str:
    """Lower-case words separated by single spaces; punctuation becomes a space."""
    text = unicodedata.normalize("NFKC", text or "")
    # "toDaclatasvir", "conatinsAmiodarone": a capital starting a real word opens a new word.
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z]{3,})", " ", text)
    # "TABLETSRifampicin": the same after a run of capitals.
    text = re.sub(r"(?<=[A-Z]{3})(?=[A-Z][a-z]{3,})", " ", text)
    text = text.lower().replace("µ", "u")
    # "25mgtelmisartan" -> "25mg telmisartan"; "daclatasvir30mg" -> "daclatasvir 30mg".
    text = re.sub(r"(\d\s*(?:mg|mcg|ug|gm|g|ml|iu|%))(?=[a-z]{4,})", r"\1 ", text)
    text = re.sub(r"(?<=[a-z]{4})(?=\d)", " ", text)
    # "160amlodipine" (no unit written): still two words, or the ingredient would pass as a number.
    text = re.sub(r"(?<=\d)(?=(?!mmol|unit|mill|gram|mcgs|tabs|caps)[a-z]{4,})", " ", text)
    return " ".join(t for t in _SPLIT_RX.split(text) if t)


@dataclass(frozen=True)
class Vocabulary:
    variants: dict[str, tuple[str, ...]]       # folded spelling -> canonical molecule(s)
    classes: dict[str, str]                    # canonical molecule -> therapeutic class
    salts: frozenset[str]
    fillers: frozenset[str]
    ignore_phrases: tuple[tuple[str, ...], ...]
    forms: dict[str, str]                      # dosage-form word -> form family
    brand_modifiers: frozenset[str]            # release/strength words that may be collapsed
    penicillins: frozenset[str]
    max_variant_tokens: int = field(default=1)

    @property
    def molecules(self) -> frozenset[str]:
        return frozenset(m for ms in self.variants.values() for m in ms)


def load_vocabulary(path: Path = VOCABULARY_FILE) -> Vocabulary:
    doc = json.loads(path.read_text(encoding="utf-8"))
    variants: dict[str, tuple[str, ...]] = {}
    classes: dict[str, str] = {}

    def add(spelling: str, molecules: tuple[str, ...]) -> None:
        key = fold(spelling)
        if not key:
            raise ValueError(f"empty spelling for {molecules}")
        if key in variants and variants[key] != molecules:
            raise ValueError(f"spelling {spelling!r} maps to both {variants[key]} and {molecules}")
        variants[key] = molecules

    for canonical, entry in doc["molecules"].items():
        if canonical != canonical.lower().strip():
            raise ValueError(f"canonical name must be lower-case: {canonical!r}")
        classes[canonical] = entry.get("class", "")
        add(canonical, (canonical,))
        for alias in entry.get("aliases", []):
            add(alias, (canonical,))
    for spelling, parts in doc.get("combinations", {}).items():
        unknown = [p for p in parts if p not in classes]
        if unknown:
            raise ValueError(f"combination {spelling!r} names unknown molecules {unknown}")
        add(spelling, tuple(parts))
    salts = frozenset(fold(s) for s in doc["salt_words"])
    clash = sorted(set(variants) & salts)
    if clash:
        raise ValueError(f"a bare salt word may not be a molecule spelling: {clash}")
    return Vocabulary(
        variants=variants,
        classes=classes,
        salts=salts,
        fillers=frozenset(fold(s) for s in doc["filler_words"]),
        ignore_phrases=tuple(sorted((tuple(fold(p).split()) for p in doc.get("ignore_phrases", [])), key=len, reverse=True)),
        forms={fold(word): family for family, words in doc["dosage_forms"].items() for word in words},
        brand_modifiers=frozenset(fold(s) for s in doc["collapsible_brand_modifiers"]),
        penicillins=frozenset(doc["class_markers"]["penicillin"]),
        max_variant_tokens=max(len(k.split()) for k in variants),
    )


@dataclass
class ParsedComposition:
    generics: list[str]            # canonical, sorted, class marker last
    molecules: list[str]           # without class markers
    unexplained: list[str]         # words nothing accounts for; non-empty means "do not use"
    ok: bool


_SEP = "zzsepzz"
_SEPARATOR_RX = re.compile(r"[+,;&/|]")
_NOTE_PAREN_RX = re.compile(r"\(([^()]*)\)")
_SPEC_WORDS = frozenset({"spec", "specs", "specification", "specifications", "secps", "spces", "specfication", "specifcation"})


def _drop_notes(text: str, vocab: Vocabulary) -> str:
    """Remove bracketed notes that are not ingredients.

    Two kinds, both common in the index: the pharmacopoeia or house standard
    ("(USP Specs.)", "(Venus Specs.)") and the regulator's own remark
    ("(post registration approval for change of brand name from A to B)").
    A specification note is removed only when no word in it is a molecule.
    """
    text = re.sub(r"\(\s*pvt\.?\s*\)", " ", text, flags=re.IGNORECASE)

    def replace(match: re.Match) -> str:
        words = fold(match.group(1)).split()
        if not words:
            return " "
        if words[:2] == ["post", "registration"]:
            return " "
        if words[-1] in _SPEC_WORDS and not any(w in vocab.variants for w in words):
            return " "
        return match.group(0)

    return _NOTE_PAREN_RX.sub(replace, text)


def _follows_as(tokens: list[str], kinds: list[str], i: int) -> bool:
    """True when the word before position i, strengths aside, is "as"."""
    j = i - 1
    while j >= 0 and (_NUMERIC_RX.fullmatch(tokens[j]) or tokens[j] == "%"):
        j -= 1
    return j >= 0 and tokens[j] == "as" and kinds[j] != "mol"


def parse_composition(text: str, vocab: Vocabulary, product_name: str = "") -> ParsedComposition:
    """Read a composition line. ``product_name`` is the row's own product name: when the
    line starts by repeating it ("Zeclar 250 mg Tablets Clarithromycin 250mg") that
    repetition is not an ingredient."""
    cleaned = _drop_notes(unicodedata.normalize("NFKC", text or ""), vocab)
    # Written separators are kept as a marker word: "omeprazole + sodium bicarbonate" names two
    # ingredients, "dexamethasone sodium phosphate" one, and only the separator tells them apart.
    tokens = fold(_SEPARATOR_RX.sub(f" {_SEP} ", cleaned)).split()
    kinds: list[str] = [""] * len(tokens)   # mol / salt / drop / "" (unexplained)
    found: list[str] = []
    span_molecules: dict[int, tuple[str, ...]] = {}
    i = 0
    if product_name:
        brand = parse_product_name(product_name, vocab).full_key.split()
        if brand and tokens[:len(brand)] == brand and not any(
            w in vocab.variants or w in vocab.salts for w in brand
        ):
            for j in range(len(brand)):
                kinds[j] = "drop"
            i = len(brand)
    attached = False        # the words since the last molecule are all its salts, nothing between
    last_span = -1
    ambiguous: list[str] = []
    while i < len(tokens):
        matched = False
        if tokens[i] == _SEP:
            kinds[i] = "sep"
            attached = False
            i += 1
            continue
        for phrase in vocab.ignore_phrases:
            if tuple(tokens[i:i + len(phrase)]) == phrase:
                for j in range(i, i + len(phrase)):
                    kinds[j] = "drop"
                i += len(phrase)
                matched = True
                break
        if matched:
            continue
        for size in range(min(vocab.max_variant_tokens, len(tokens) - i), 0, -1):
            molecules = vocab.variants.get(" ".join(tokens[i:i + size]))
            if molecules:
                after_as = bool(found) and _follows_as(tokens, kinds, i)
                if after_as and size > 1 and tokens[i] in vocab.salts:
                    # "betamethasone (as sodium phosphate)": the form the molecule comes in.
                    # Left to the salt rules below; nothing is added to the ingredients.
                    break
                if after_as and molecules != span_molecules.get(last_span):
                    # "misoprostol (as 1% hypromellose dispersion)": a carrier, or a second drug?
                    ambiguous.append("as-" + "-".join(tokens[i:i + size]))
                if attached and size > 1 and tokens[i] in vocab.salts:
                    # "<molecule> sodium phosphate" with nothing between: the salt of that molecule,
                    # or a second ingredient? Known salt forms are whole spellings in the vocabulary
                    # and were matched before this point; anything else is not decided here.
                    ambiguous.append("salt-or-ingredient-" + "-".join(tokens[i:i + size]))
                for j in range(i, i + size):
                    kinds[j] = "mol"
                span_molecules[i] = molecules
                last_span = i
                found.extend(molecules)
                i += size
                matched = True
                attached = True
                break
        if matched:
            continue
        attached = attached and tokens[i] in vocab.salts
        i += 1

    # Second pass: strengths, fillers, and salts that hang off a molecule.
    # A salt word is dropped only when it belongs to the molecule before it:
    # directly after it ("losartan potassium"), or after its strength when a
    # connector says so ("500 mg as trihydrate"). "Atorvastatin 10 mg, calcium
    # 500 mg" is two ingredients, so that calcium stays unexplained.
    anchored = False           # a molecule (with its salts) is the last solid thing seen
    strength_seen = False      # a number came after that molecule
    connector = False          # the last word was "as", "eq", "to" ...
    last_molecules: tuple[str, ...] = ()
    equivalence = False        # "... eq. to" has been said about the last molecule
    conversions: list[str] = []
    for idx, token in enumerate(tokens):
        kind = kinds[idx]
        if kind == "mol":
            if idx in span_molecules:
                # "fosphenytoin sodium 750 mg eq. to phenytoin 500 mg" states one ingredient in
                # terms of another molecule. That is not a two-drug combination, and which of
                # the two to call the generic is a clinical decision: leave the row unread.
                if equivalence and last_molecules and span_molecules[idx] != last_molecules:
                    conversions.append("eq-to-" + "+".join(span_molecules[idx]).replace(" ", "-"))
                last_molecules = span_molecules[idx]
            anchored, strength_seen, connector, equivalence = True, False, False, False
            continue
        if kind == "drop":
            continue
        if kind == "sep":
            anchored, strength_seen, connector, equivalence = False, False, False, False
            continue
        if token in _EQUIVALENCE and last_molecules:
            equivalence = True
        elif token.startswith("specif"):
            kinds[idx] = "drop"
            continue
        if _NUMERIC_RX.fullmatch(token) or token == "%":
            kinds[idx] = "drop"
            strength_seen = strength_seen or anchored
            connector = False
            continue
        if token in vocab.salts and anchored and (not strength_seen or connector):
            kinds[idx] = "salt"
            strength_seen = False          # a chain: "as hydrochloride monohydrate"
            equivalence = False            # "calcium carbonate eq. to calcium 500 mg": said and done
            continue
        if token in vocab.fillers or token in vocab.forms:
            kinds[idx] = "drop"
            if token in _CONNECTORS:
                connector = True
            elif token not in _TRANSPARENT:
                connector = False
            continue
        anchored = False
        equivalence = False

    unexplained = [t for t, k in zip(tokens, kinds) if not k] + conversions + ambiguous
    molecules = sorted(set(found))
    generics = list(molecules)
    if any(m in vocab.penicillins for m in molecules) and "penicillin" not in generics:
        generics.append("penicillin")
    return ParsedComposition(generics=generics, molecules=molecules, unexplained=unexplained,
                             ok=bool(molecules) and not unexplained)


def is_fdc(generics: list[str]) -> bool:
    return len([g for g in generics if g not in {"nsaid", "penicillin"}]) >= 2


@dataclass
class ParsedName:
    full_key: str          # brand words including modifiers such as "plus", "xr", "ds"
    base_key: str          # full_key without collapsible release/strength modifiers
    forms: list[str]       # form families seen in the name
    raw: str


_PAREN_RX = re.compile(r"\([^)]*\)?|\[[^\]]*\]?")


def parse_product_name(name: str, vocab: Vocabulary) -> ParsedName:
    """Brand words of a product name: everything before the first strength or form word."""
    text = unicodedata.normalize("NFKC", name or "")
    text = _PAREN_RX.sub(" ", text)
    # "DasavirTablet", "HexaximSuspension": a glued dosage-form word is split off.
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z]{2,})", " ", text)
    text = text.lower()
    # "Tablets250mg" -> "tablets 250 mg": a strength glued to a word is split off.
    text = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", text)
    raw_tokens = [t for t in re.split(r"[^a-z0-9]+", text) if t]
    forms: list[str] = []
    brand: list[str] = []
    started = False
    for token in raw_tokens:
        plain = token
        family = vocab.forms.get(plain) or vocab.forms.get(plain.rstrip("s"))
        if family:
            forms.append(family)
            if started:
                break
            continue                       # a leading "Tab." or "Inj." is skipped
        if re.search(r"\d", plain):
            if started:
                break
            continue
        brand.append(token)
        started = True
    # Later form words still tell us the form ("Xyz 500mg Tablet").
    for token in raw_tokens:
        family = vocab.forms.get(token) or vocab.forms.get(token.rstrip("s"))
        if family and family not in forms:
            forms.append(family)
    full = " ".join(brand)
    base_tokens = list(brand)
    while len(base_tokens) > 1 and base_tokens[-1] in vocab.brand_modifiers:
        base_tokens.pop()
    return ParsedName(full_key=full, base_key=" ".join(base_tokens), forms=forms, raw=name)


# --------------------------------------------------------------------------
# Collision firewall: which candidate brand names may enter the formulary
# --------------------------------------------------------------------------
STOPWORDS_FILE = REPO_ROOT / "data" / "formulary" / "collision_stopwords.txt"
COMMON_ZIPF = 3.6          # a word this frequent is ordinary even when no dictionary lists it
NEAR_ZIPF = 3.0            # dictionary words at least this frequent guard the near-miss matcher


def load_stopwords(path: Path = STOPWORDS_FILE) -> frozenset[str]:
    words = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        for word in line.split("#", 1)[0].lower().split():
            words.add(fold(word))
    return frozenset(words)


class EnglishWords:
    """Ordinary-word test for the build. Needs the dev packages ``english-words`` and ``wordfreq``.

    The word lists themselves are not committed; only the decisions they lead
    to are (the quarantine file), so the runtime never depends on them.
    """

    def __init__(self) -> None:
        from english_words import get_english_words_set
        from wordfreq import top_n_list, zipf_frequency

        self._zipf = zipf_frequency
        self.dictionary = frozenset(w for w in get_english_words_set(["web2"]) if w.islower() and w.isalpha())
        self._top = top_n_list("en", 60000)

    def is_ordinary(self, word: str) -> bool:
        return word in self.dictionary or self._zipf(word, "en") >= COMMON_ZIPF

    def near_guard_words(self) -> set[str]:
        """Common words a clinician could type: the near-miss matcher must not fire on them."""
        return {
            w for w in self._top
            if w.isalpha() and w.isascii() and len(w) >= 5
            and (self._zipf(w, "en") >= COMMON_ZIPF or (w in self.dictionary and self._zipf(w, "en") >= NEAR_ZIPF))
        }


def name_exclusion_reason(key: str, vocab: Vocabulary, protected: frozenset[str], stopwords: frozenset[str],
                          english: EnglishWords | None) -> str | None:
    """Why a candidate brand key may not enter the formulary, or None when it may."""
    tokens = key.split(" ")
    letters = re.sub(r"[^a-z]", "", key)
    if not re.fullmatch(r"[a-z0-9]+(?: [a-z0-9]+)*", key):
        return "name is not plain words"
    if len(letters) < 4:
        return "shorter than 4 letters"
    if all(re.search(r"\d", t) or t in vocab.fillers or t in vocab.forms for t in tokens):
        return "dose, unit or dosage-form word"
    molecule_words = {w for spelling in vocab.variants for w in spelling.split(" ") if len(w) >= 4}
    if key in vocab.variants or any(t in vocab.variants or t in molecule_words for t in tokens):
        return "generic-named product (the name contains a molecule name)"

    def ordinary(token: str) -> bool:
        return (
            token in stopwords or token in protected or token in vocab.fillers or token in vocab.forms
            or token in vocab.salts or token in vocab.brand_modifiers or len(token) <= 2
            or (english is not None and english.is_ordinary(token))
        )

    if key in stopwords or key in protected:
        return "clinical or order vocabulary"
    if all(ordinary(t) for t in tokens):
        return "ordinary English or clinical word"
    # "Blood Care", "Titan Plus": the first word is what the matcher keys on.
    if ordinary(tokens[0]) and len(tokens[0]) > 2 and tokens[0] not in vocab.brand_modifiers and tokens[0] != "co":
        return "first word is an ordinary English or clinical word"
    return None


# --------------------------------------------------------------------------
# Build: snapshot rows -> runtime formulary, provenance and quarantine
# --------------------------------------------------------------------------
_MARKERS = frozenset({"nsaid", "penicillin"})
TOPICAL_ONLY = frozenset({"topical"})


def molecules_of(generics) -> frozenset[str]:
    return frozenset(g for g in generics if g not in _MARKERS)


def category_for(generics: list[str], vocab: Vocabulary) -> str:
    molecules = [g for g in generics if g not in _MARKERS]
    classes = []
    for molecule in molecules:
        label = vocab.classes.get(molecule) or ""
        if label and label not in classes:
            classes.append(label)
    if len(molecules) == 1:
        return classes[0] if classes else "Other (DRAP-listed)"
    if not classes:
        return "Fixed-Dose Combination"
    if len(classes) == 1:
        return f"{classes[0]} FDC"
    return " + ".join(classes[:3]) + " FDC"


def tidy_manufacturer(name: str) -> str:
    name = re.sub(r"\s+", " ", name or "").strip(" .,;")
    name = re.sub(r"^m/s\.?\s*", "", name, flags=re.IGNORECASE)
    return name or "Not stated by DRAP"


def collect_corpus_lines(repo: Path = REPO_ROOT, include_src: bool = True) -> list[str]:
    """Every clinical text the repo ships: locked datasets, test strings, app presets, page presets.

    A new brand must never match, or nearly match, anything written here.
    """
    import ast

    lines: set[str] = set()

    def add(text: str) -> None:
        for line in str(text).splitlines():
            line = line.strip()
            if len(line) >= 3:
                lines.add(line)

    def walk(value) -> None:
        if isinstance(value, str):
            add(value)
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    for version in ("v3", "v3_2", "v3_3", "v3_4"):
        for path in sorted((repo / "data" / version).glob("*.jsonl")):
            with path.open(encoding="utf-8") as handle:
                for raw in handle:
                    if raw.strip():
                        walk(json.loads(raw))
    sources = [repo / "app.py", *sorted((repo / "tests").glob("*.py"))]
    if include_src:
        sources += sorted((repo / "src").rglob("*.py"))
    for path in sources:
        if path.name == "test_formulary_expansion.py":
            continue                      # its strings are written against the expanded formulary itself
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # Docstrings describe the code; they are not text a user reads or types, and a
        # reworded comment must not be able to add or remove a brand.
        docstrings = set()
        # The brand guards name the brands they suppress (AMBIGUOUS_BRANDS, PERSON_NAME_BRANDS).
        # Those names are the point of the guard, not clinical text a reader would type.
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                names = {t.id for t in node.targets if isinstance(t, ast.Name)}
                if names & {"AMBIGUOUS_BRANDS", "PERSON_NAME_BRANDS"}:
                    for inner in ast.walk(node.value):
                        if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                            docstrings.add(id(inner))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    docstrings.add(id(first.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                add(node.value)
    page = (repo / "android" / "app" / "src" / "main" / "assets" / "index.html").read_text(encoding="utf-8")
    start = page.find("const PRESETS")
    if start >= 0:
        add(page[start:page.find("\n    ];", start)])
    return sorted(lines)


def load_reviewed_collisions(path: Path = COLLISIONS_FILE) -> dict[str, dict]:
    """The hand-reviewed decisions on cross-market name collisions.

    The collisions themselves come from the audit of DRAP against the FDA's NDC directory
    (scripts/audit_cross_market_collisions.py). This file only records what a reviewer
    decided for a name: which reading is the default, a route that switches to the other
    reading, the caution wording, and the DRAP listing of a benchmarked brand.
    """
    if not path.exists():
        return {}
    table = json.loads(path.read_text(encoding="utf-8"))["collisions"]
    for brand, entry in table.items():
        if entry.get("default_reading") not in ("international", "pakistan"):
            raise ValueError(f"collision entry {brand!r} has no valid default_reading")
        if entry.get("switch_route") not in (None, "oral", "inhaled"):
            raise ValueError(f"collision entry {brand!r} has an unknown switch_route")
        if "caution" in entry and not str(entry["caution"]).strip():
            raise ValueError(f"collision entry {brand!r} has an empty caution text")
        if entry.get("hazard_rules") not in (None, "both"):
            raise ValueError(f"collision entry {brand!r} has an unknown hazard_rules value")
    return table


def pakistan_sides(brands: dict[str, dict], baseline: dict[str, dict], listed: dict[str, dict],
                   baseline_checks: dict[str, dict], reviewed: dict[str, dict]) -> dict[str, dict]:
    """For each brand, the Pakistani listing a foreign register is compared with.

    An added brand is its DRAP listing. A benchmarked brand is DRAP's listing of that name
    where DRAP has one, else the benchmarked entry itself.
    """
    sides: dict[str, dict] = {}
    for brand, meta in brands.items():
        if brand in baseline:
            check = baseline_checks.get(brand, {})
            stated = reviewed.get(brand, {}).get("pakistan", {})
            if check.get("drap_generics"):
                sides[brand] = {"generics": list(check["drap_generics"]), "listing": "DRAP",
                                "maker": stated.get("manufacturer", "maker not recorded"),
                                "reg_numbers": list(check.get("drap_reg_numbers", [])),
                                "product": stated.get("drap_product", "")}
            else:
                sides[brand] = {"generics": list(meta["generics"]), "listing": "benchmarked",
                                "maker": meta["manufacturer"], "reg_numbers": [], "product": ""}
        else:
            source = listed[brand]
            sides[brand] = {"generics": list(meta["generics"]), "listing": "DRAP",
                            "maker": " / ".join(source["manufacturers"]), "reg_numbers": list(source["reg_numbers"]),
                            "product": source["listed_under"], "composition_as_listed": source["composition_as_listed"]}
    return sides


def build_collisions(brands: dict[str, dict], baseline: dict[str, dict], listed: dict[str, dict],
                     baseline_checks: dict[str, dict], vocab: Vocabulary) -> tuple[dict[str, dict], dict]:
    """The runtime caution table and the audit behind it."""
    import audit_cross_market_collisions as audit

    reviewed = load_reviewed_collisions()
    extract = audit.read_json_gz(audit.EXTRACT_FILE) if audit.EXTRACT_FILE.exists() else {"meta": {}, "rows": []}
    result = audit.audit(brands, pakistan_sides(brands, baseline, listed, baseline_checks, reviewed), extract, vocab)
    return audit.collision_table(result["collisions"], reviewed, brands, vocab), result


@dataclass
class BuildResult:
    runtime: dict
    provenance: dict
    quarantine: list[dict]
    stats: dict
    collision_audit: dict = field(default_factory=dict)


def build_formulary(header: dict, records: list[dict], vocab: Vocabulary, baseline: dict[str, dict],
                    stopwords: frozenset[str], english: EnglishWords | None, corpus_lines: list[str],
                    formulary_version: str = "3.5.0", clinical_lines: list[str] | None = None) -> BuildResult:
    """``corpus_lines`` is every string the repo ships; ``clinical_lines`` the part of it that is
    clinical text (datasets, presets, tests) rather than code under ``src/``. They differ only for
    variants of a benchmarked brand, see ``is_baseline_variant`` below."""
    from src.rewards.pk_brands import (
        BrandIndex,
        _edit_budget,
        _normalize_for_match,
        static_protected_phrases,
    )

    quarantine: list[dict] = []

    def set_aside(name: str, reason: str, detail: str, rows: int) -> None:
        quarantine.append({"name": name, "reason": reason, "detail": detail, "records": rows})

    # 1. read every row -------------------------------------------------------
    seen_rows: set[tuple] = set()
    by_key: dict[str, list[dict]] = {}
    unnamed = 0
    for record in records:
        fingerprint = (record["reg_number"], record["product_name"], record["composition"], record["manufacturer"])
        if fingerprint in seen_rows:
            continue                      # the index lists one row per pack size
        seen_rows.add(fingerprint)
        name = parse_product_name(record["product_name"], vocab)
        composition = parse_composition(record["composition"], vocab, record["product_name"])
        if not name.full_key:
            unnamed += 1
            continue
        by_key.setdefault(name.full_key, []).append({"record": record, "name": name, "composition": composition})

    # 2. one verdict per product name ----------------------------------------
    info: dict[str, dict] = {}
    for key, rows in by_key.items():
        readable = [r for r in rows if r["composition"].ok]
        compositions = {tuple(r["composition"].generics) for r in readable}
        if len(readable) < len(rows):
            words = sorted({w for r in rows if not r["composition"].ok for w in r["composition"].unexplained})[:8]
            status, detail = "unreadable", "composition not fully read; unexplained: " + (", ".join(words) or "(no molecule found)")
        elif len(compositions) > 1:
            status = "conflict"
            detail = " | ".join(sorted("+".join(c) for c in compositions))
        else:
            status, detail = "ok", ""
        info[key] = {
            "status": status, "detail": detail, "rows": rows,
            "generics": list(next(iter(compositions))) if status == "ok" else None,
        }

    # 3. candidates: readable names, plus a base name when all its release forms agree
    candidates: dict[str, dict] = {k: v for k, v in info.items() if v["status"] == "ok"}
    by_base: dict[str, list[str]] = {}
    for key, rows in by_key.items():
        base = rows[0]["name"].base_key
        if base and base != key:
            by_base.setdefault(base, []).append(key)
    for base, variants in by_base.items():
        if base in info:
            continue
        if all(info[v]["status"] == "ok" for v in variants) and len({tuple(info[v]["generics"]) for v in variants}) == 1:
            candidates[base] = {
                "status": "ok", "detail": "", "generics": list(info[variants[0]]["generics"]),
                "rows": [r for v in variants for r in info[v]["rows"]], "derived_from": sorted(variants),
            }

    for key, entry in info.items():
        if entry["status"] == "conflict":
            set_aside(key, "conflicting compositions for one name", entry["detail"], len(entry["rows"]))
        elif entry["status"] == "unreadable":
            set_aside(key, "composition could not be read completely", entry["detail"], len(entry["rows"]))

    # 4. names that may not be brands ----------------------------------------
    baseline_norm = {_normalize_for_match(k): k for k in baseline}
    protected = BrandIndex(baseline).protected_words() | frozenset(
        w for phrase in static_protected_phrases() for w in _normalize_for_match(phrase).split(" ")
    )
    def is_baseline_variant(key: str, generics) -> bool:
        """"Cresar AM" next to the benchmarked "Cresar": a longer name with other molecules.

        Leaving such a name out is the worse error. The order would still match the shorter
        benchmarked brand and be read without its second ingredient, so these names are held
        only to the tests that concern clinical text. Their first word is a brand already.
        """
        words = key.split(" ")
        for size in range(len(words) - 1, 0, -1):
            prefix = " ".join(words[:size])
            if prefix in baseline_norm:
                return molecules_of(baseline[baseline_norm[prefix]]["generics"]) != molecules_of(generics)
        return False

    variant_keys: set[str] = set()
    clinical = set(corpus_lines if clinical_lines is None else clinical_lines)
    baseline_checks: dict[str, dict] = {}
    alive: dict[str, dict] = {}
    for key, entry in candidates.items():
        if key in baseline_norm:
            own = baseline[baseline_norm[key]]
            same = molecules_of(own["generics"]) == molecules_of(entry["generics"])
            baseline_checks[baseline_norm[key]] = {
                "drap_check": "confirmed" if same else "differs",
                "drap_generics": entry["generics"],
                "drap_reg_numbers": sorted({r["record"]["reg_number"] for r in entry["rows"]})[:12],
            }
            continue
        reason = name_exclusion_reason(key, vocab, protected, stopwords, english)
        if is_baseline_variant(key, entry["generics"]):
            variant_keys.add(key)
            if reason and "ordinary" in reason:
                reason = None
        if reason:
            set_aside(key, reason, "+".join(entry["generics"]), len(entry["rows"]))
            continue
        forms = {f for r in entry["rows"] for f in r["name"].forms}
        if forms and forms <= TOPICAL_ONLY:
            set_aside(key, "topical-only product (skin preparations are outside this formulary)",
                      "+".join(entry["generics"]), len(entry["rows"]))
            continue
        alive[key] = entry

    def as_brands(keys) -> dict[str, dict]:
        merged = {k: {"generics": alive[k]["generics"]} for k in keys}
        merged.update({k: {"generics": v["generics"]} for k, v in baseline.items()})
        return merged

    # 5. nothing the repo ships may match a new brand, exactly or nearly ------
    index = BrandIndex(as_brands(alive))
    hit_exact: dict[str, str] = {}
    for line in corpus_lines:
        for _start, _end, brand in index.exact_spans(_normalize_for_match(line)):
            if brand in alive and brand not in hit_exact and (brand not in variant_keys or line in clinical):
                hit_exact[brand] = line[:90]
    for brand, line in hit_exact.items():
        entry = alive.pop(brand)
        set_aside(brand, "matches text in the locked datasets, tests or presets", line, len(entry["rows"]))

    index = BrandIndex(as_brands(alive))
    guard_words: set[str] = set(stopwords) | set(protected)
    guard_words |= {spelling for spelling in vocab.variants}
    if english is not None:
        guard_words |= english.near_guard_words()
    near_hits: dict[str, str] = {}

    def check_phrase(phrase: str) -> None:
        if phrase in index.norm_brands:
            return
        for _distance, norm_brand in index.brands_within_budget(phrase):
            brand = index.norm_brands[norm_brand]
            if brand in alive and brand not in near_hits:
                near_hits[brand] = phrase

    for word in sorted(guard_words):
        if len(word.replace(" ", "")) >= 5:
            check_phrase(word)
    # First words of multi-word brands are held to the same test: "<word> plus"
    # must not be one typo away from an ordinary word followed by "plus".
    first_words: dict[str, list[str]] = {}
    for norm_brand, brand in index.norm_brands.items():
        head, _, rest = norm_brand.partition(" ")
        if rest and brand in alive and brand not in variant_keys and _edit_budget(head):
            first_words.setdefault(head, []).append(brand)
    stem_index = BrandIndex({head: {"generics": ["x"]} for head in first_words})
    for word in sorted(guard_words):
        if " " in word or len(word) < 5 or word in stem_index.norm_brands:
            continue
        for _distance, head in stem_index.brands_within_budget(word):
            for brand in first_words[head]:
                near_hits.setdefault(brand, f"{word} (first word)")
    scanned: set[str] = set()
    for line in corpus_lines:
        norm = _normalize_for_match(line)
        if norm in scanned:
            continue
        scanned.add(norm)
        for miss in index.scan_near_miss(norm, ()):
            for _distance, norm_brand in index.brands_within_budget(miss["text"]):
                brand = index.norm_brands[norm_brand]
                if brand in alive:
                    near_hits.setdefault(brand, miss["text"])
    for brand, phrase in near_hits.items():
        entry = alive.pop(brand)
        set_aside(brand, "one or two edits from an ordinary word or shipped text", phrase, len(entry["rows"]))

    # 6. no listed product may resolve to a wrong or unread composition -------
    baseline_shadows: list[dict] = []
    all_names = sorted(info)
    final_keys: set[str] = set()
    while True:
        # a name already covered by a shorter name with the same molecules adds nothing
        kept: set[str] = set()
        for key in sorted(alive, key=lambda k: (k.count(" "), k)):
            tokens = key.split(" ")
            covered = False
            for size in range(len(tokens) - 1, 0, -1):
                prefix = " ".join(tokens[:size])
                if prefix in kept:
                    covered = molecules_of(alive[prefix]["generics"]) == molecules_of(alive[key]["generics"])
                    break
                if prefix in baseline_norm:
                    covered = molecules_of(baseline[baseline_norm[prefix]]["generics"]) == molecules_of(alive[key]["generics"])
                    break
            if not covered:
                kept.add(key)
        index = BrandIndex(as_brands(kept))
        removed: dict[str, str] = {}
        baseline_shadows = []
        for name in all_names:
            spans = index.exact_spans(name)
            if not spans:
                continue
            got = frozenset(m for _s, _e, brand in spans for m in molecules_of(index.brands[brand]["generics"]))
            entry = info[name]
            if entry["status"] == "ok" and got == molecules_of(entry["generics"]):
                continue
            why = "+".join(entry["generics"]) if entry["status"] == "ok" else entry["status"]
            new_matches = [brand for _s, _e, brand in spans if brand in alive]
            if new_matches:
                for brand in new_matches:
                    removed.setdefault(brand, f"'{name}' ({why}) would resolve to this brand")
            else:
                baseline_shadows.append({"product": name, "drap_composition": why,
                                         "resolves_to": sorted(brand for _s, _e, brand in spans)})
        if not removed:
            final_keys = kept
            break
        for brand, why in removed.items():
            entry = alive.pop(brand)
            set_aside(brand, "a longer or related product name would resolve to it wrongly", why, len(entry["rows"]))
    redundant = sorted(set(alive) - final_keys)
    # A name covered by a shorter brand with the same molecules is that brand's product:
    # its registrations belong in the brand's provenance.
    for key in redundant:
        words = key.split(" ")
        for size in range(len(words) - 1, 0, -1):
            cover = " ".join(words[:size])
            if cover in final_keys and molecules_of(alive[cover]["generics"]) == molecules_of(alive[key]["generics"]):
                seen_ids = {id(r) for r in alive[cover]["rows"]}
                alive[cover]["rows"] = alive[cover]["rows"] + [r for r in alive[key]["rows"] if id(r) not in seen_ids]
                break

    # 7. write-out -------------------------------------------------------------
    brands: dict[str, dict] = {k: dict(v) for k, v in baseline.items()}
    provenance: dict[str, dict] = {}
    page_url = header.get("page_url_pattern", "")
    for key in sorted(final_keys):
        entry = alive[key]
        rows = entry["rows"]
        makers: dict[str, int] = {}
        for r in rows:
            maker = tidy_manufacturer(r["record"]["manufacturer"])
            makers[maker] = makers.get(maker, 0) + 1
        maker = min(makers.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        generics = list(entry["generics"])
        brands[key] = {
            "generics": generics, "manufacturer": maker,
            "is_fdc": is_fdc(generics), "category": category_for(generics, vocab),
        }
        first = rows[0]["record"]
        provenance[key] = {
            "source": header.get("source"),
            "source_url": page_url.format(page=first["page"]) if page_url else header.get("source_url"),
            "scraped_at": header.get("scraped_at"),
            "reg_numbers": sorted({r["record"]["reg_number"] for r in rows})[:20],
            "product_names": sorted({r["record"]["product_name"] for r in rows})[:6],
            "listed_under": first["product_name"],
            "composition_as_listed": first["composition"],
            "manufacturers": sorted(makers),
            "forms": sorted({f for r in rows for f in r["name"].forms}),
            "records": len(rows),
            **({"collapsed_from": entry["derived_from"]} if entry.get("derived_from") else {}),
        }

    # Cross-market name collisions: DRAP against the FDA's NDC directory, plus reviewed decisions.
    collisions, collision_audit = build_collisions(brands, baseline, provenance, baseline_checks, vocab)
    for brand in collisions:
        if brand in baseline_checks:
            baseline_checks[brand]["drap_check"] = "cross_market_collision"

    counts = {
        "brands": len(brands),
        "fdc": sum(1 for v in brands.values() if v["is_fdc"]),
        "baseline_brands": len(baseline),
        "baseline_fdc": sum(1 for v in baseline.values() if v["is_fdc"]),
        "expanded_brands": len(brands) - len(baseline),
        "manufacturers": len({v["manufacturer"] for v in brands.values()}),
    }
    runtime = {
        "meta": {
            "schema": 1,
            "formulary_version": formulary_version,
            "source": header.get("source"),
            "source_name": header.get("source_name"),
            "source_url": header.get("source_url"),
            "scraped_at": header.get("scraped_at"),
            **counts,
        },
        "baseline_brands": sorted(baseline),
        "cross_market_collisions": collisions,
        "brands": {k: brands[k] for k in sorted(brands)},
    }
    reasons: dict[str, int] = {}
    for item in quarantine:
        reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
    stats = {
        **counts,
        "snapshot_records": len(records),
        "distinct_rows": len(seen_rows),
        "rows_without_a_brand_name": unnamed,
        "product_names": len(info),
        "names_read_cleanly": sum(1 for v in info.values() if v["status"] == "ok"),
        "names_covered_by_a_shorter_name": len(redundant),
        "quarantined": len(quarantine),
        "quarantine_reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
        "baseline_confirmed_by_drap": sum(1 for v in baseline_checks.values() if v["drap_check"] == "confirmed"),
        "baseline_differs_from_drap": sorted(k for k, v in baseline_checks.items() if v["drap_check"] == "differs"),
        "baseline_not_in_snapshot": len(baseline) - len(baseline_checks),
        "baseline_shadow_warnings": len(baseline_shadows),
    }
    provenance_doc = {
        "meta": {
            "source": header.get("source"), "source_name": header.get("source_name"),
            "source_url": header.get("source_url"), "scraped_at": header.get("scraped_at"),
            "scrape_finished_at": header.get("scrape_finished_at"),
            "snapshot_records": len(records), "pages_in_snapshot": header.get("pages_in_snapshot"),
            "method": "composition line printed by DRAP, read through data/formulary/inn_vocabulary.json; nothing inferred from a trade name",
        },
        "baseline": {
            k: {"source": "ClinGuard v3.4.1 physician-benchmarked baseline (unchanged)",
                **baseline_checks.get(k, {"drap_check": "not_in_snapshot"})}
            for k in sorted(baseline)
        },
        "baseline_shadow_warnings": baseline_shadows,
        "covered_by_shorter_name": redundant,
        "brands": provenance,
    }
    return BuildResult(runtime=runtime, provenance=provenance_doc,
                       quarantine=sorted(quarantine, key=lambda q: (q["reason"], q["name"])), stats=stats,
                       collision_audit=collision_audit)
