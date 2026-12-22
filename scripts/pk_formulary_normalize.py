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

_SPLIT_RX = re.compile(r"[^a-z0-9µ%]+")
_NUMERIC_RX = re.compile(r".*\d.*")


def fold(text: str) -> str:
    """Lower-case words separated by single spaces; punctuation becomes a space."""
    text = unicodedata.normalize("NFKC", text or "")
    # "toDaclatasvir", "conatinsAmiodarone": a capital starting a real word opens a new word.
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z]{3,})", " ", text)
    text = text.lower().replace("µ", "u")
    # "25mgtelmisartan" -> "25mg telmisartan"; "daclatasvir30mg" -> "daclatasvir 30mg".
    text = re.sub(r"(\d\s*(?:mg|mcg|ug|gm|g|ml|iu|%))(?=[a-z]{4,})", r"\1 ", text)
    text = re.sub(r"(?<=[a-z]{4})(?=\d)", " ", text)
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
    return Vocabulary(
        variants=variants,
        classes=classes,
        salts=frozenset(fold(s) for s in doc["salt_words"]),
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


def parse_composition(text: str, vocab: Vocabulary) -> ParsedComposition:
    tokens = fold(text).split()
    kinds: list[str] = [""] * len(tokens)   # mol / salt / drop / "" (unexplained)
    found: list[str] = []
    i = 0
    while i < len(tokens):
        matched = False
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
                for j in range(i, i + size):
                    kinds[j] = "mol"
                found.extend(molecules)
                i += size
                matched = True
                break
        if matched:
            continue
        i += 1

    # Second pass: strengths, fillers, and salts that hang off a molecule.
    last_solid = ""            # kind of the last token that was not dropped
    for idx, token in enumerate(tokens):
        if kinds[idx] == "mol":
            last_solid = "mol"
            continue
        if kinds[idx] == "drop":
            continue
        if _NUMERIC_RX.fullmatch(token) or token in vocab.fillers or token in vocab.forms or token == "%":
            kinds[idx] = "drop"
            continue
        if token in vocab.salts and last_solid in ("mol", "salt"):
            kinds[idx] = "salt"
            last_solid = "salt"
            continue
        last_solid = ""

    unexplained = [t for t, k in zip(tokens, kinds) if not k]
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
