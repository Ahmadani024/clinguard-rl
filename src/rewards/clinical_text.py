"""Shared clinical free-text handling for every ClinGuard surface.

This module is the single place where order text and chart text are
normalised, where laboratory values are extracted, and where hazard terms
are matched. Every Python surface (the v2 hazard engine, the v3 and v3.3c
verifiers, the Streamlit app and the inference runtime) imports from here so
that the same note produces the same verdict everywhere, and the Android
page mirrors these rules in JavaScript.

Design rule: fail safe. When a value's recency or unit is ambiguous, or when
a hazard term may or may not be negated, the caller is told to abstain or to
ask for verification. It is never silently treated as safe.
"""

from __future__ import annotations

import re
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from itertools import pairwise

# ---------------------------------------------------------------- normalise

_CURLY = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u2032": "'", "\u2033": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
    "\u2014": "-", "\u2212": "-",
    "\u00a0": " ", "\u2009": " ", "\u202f": " ",
}


_LINE_BREAK = re.compile(r"[\r\n]+")


@lru_cache(maxsize=4096)
def normalize_clinical_text(text: str) -> str:
    """Fold the variations that should never change a verdict.

    Collapses runs of whitespace, folds curly quotes and dashes to ASCII and
    normalises unicode. Case is left alone; callers lower-case when they
    match. Every surface must call this before matching, so that
    ``Galvecta  Plus`` and ``Galvecta Plus`` cannot disagree.
    """
    if not text:
        return ""
    out = unicodedata.normalize("NFKC", str(text))
    for bad, good in _CURLY.items():
        out = out.replace(bad, good)
    # A line break ends a statement. Collapsing it to a space let "No" on one
    # line and "Melena" on the next read as one denial.
    out = _LINE_BREAK.sub(" . ", out)
    return re.sub(r"\s+", " ", out).strip()


@lru_cache(maxsize=8192)
def term_regex(term: str):
    """The compiled form of :func:`term_pattern`, cached."""
    return re.compile(term_pattern(term))


@lru_cache(maxsize=4096)
def term_pattern(term: str) -> str:
    """A whole-token regex for a clinical term.

    ``pud`` must not match ``pudendal``; ``k+`` and ``5-ht3`` must still
    match. Internal whitespace is allowed to vary.
    """
    parts = [re.escape(p) for p in str(term).split()]
    body = r"\s+".join(parts)
    lead = r"(?<![a-z0-9])" if re.match(r"[a-z0-9]", term, re.IGNORECASE) else ""
    # An optional plural still has to end the token, so "pud" does not reach
    # into "pudendal" but "penicillins" and "ulcers" are matched.
    trail = r"s?(?![a-z0-9])" if re.search(r"[a-z]$", term) else (
        r"(?![a-z0-9])" if re.search(r"[0-9]$", term) else "")
    return lead + body + trail


# ----------------------------------------------------------------- negation
#
# A negation clears a hazard only when the WHOLE clause parses as a negation.
# This is an allowlist, not a list of exceptions: every word in the clause has
# to be a trigger, a connector, a separator or a known clinical term, and the
# clause has to fit one of three shapes. Anything else — an unknown word, a
# time word, a second statement — leaves the hazard standing.
#
# The earlier design was the other way round: a trigger cleared the term
# unless one of a list of pseudo-negations matched. Every wording nobody had
# thought of ("no cause found for GI bleed", "never had melena until today")
# cleared a real hazard, and the list could never be finished. Here an
# unforeseen wording fails to parse, so it keeps the hazard. The cost is that
# harmless notes block too, which is the safe side and the behaviour the
# verifier already had.

# Words allowed before the trigger.
# "currently" and "otherwise" are left out on purpose: "currently no melena"
# and "otherwise no melena" both allow that there was some.
_LEAD_WORDS = (
    "patient", "pt", "the patient", "he", "she", "they", "the",
    "on exam", "on examination", "o/e", "review of systems", "ros",
)
# A negation opens with exactly one of these.
_TRIGGERS = (
    "no evidence of", "no evidence for", "no evidence", "no history of",
    "no hx of", "no h/o", "no known", "no signs of", "no sign of",
    "no symptoms of", "no symptom of", "no complaints of", "no complaint of",
    "no features of", "no feature of", "no longer", "not currently",
    "never had", "negative for", "rules out", "ruled out", "free of",
    "absence of", "denies", "denied", "denying", "without", "w/o",
    "absent", "nil", "none", "no", "not", "non", "never",
)
# Someone else's history.
_FAMILY_TRIGGERS = (
    "family history of", "family history", "family hx of", "family hx",
    "fhx", "fh", "father", "mother", "brother", "sister", "sibling",
    "parents", "maternal", "paternal", "uncle", "aunt", "grandfather",
    "grandmother",
)
# Words that may stand between a trigger and a term, or between two terms.
# None of them can change who the finding belongs to or when it happened.
# Words of degree and of time are left out for that reason: "no active
# melena", "no further melena" and "no significant melena" all allow that
# there was melena, so they keep the hazard rather than clear it.
# Verbs are not connectors: "denies had and hyperkalemia" and "without has
# gi bleed" parsed as denials once they were. Neither are "with", "to",
# "for" and "in", which bridge a denial to a fresh assertion.
# Only a determiner may stand between the trigger and the first term:
# "negative for with penicillin allergy" and "no evidence of for pregnancy"
# parsed as denials while anything could. Between two terms a preposition is
# allowed, so that "no allergy to penicillin" still reads as one.
_DETERMINERS = ("of", "any", "known", "the", "a", "an", "his", "her", "their")
_CONNECTORS = _DETERMINERS + ("to", "with", "for", "in")
# A family-history clause may carry the verb that attaches the finding to the
# relative. A negation may not: "without has gi bleed" is not a denial.
_FAMILY_CONNECTORS = _CONNECTORS + ("had", "has", "have", "with", "of")
_SEPARATORS = (",", "or", "and", "nor", "/")
# "pregnancy test negative", "melena now resolved".
_POST_LEADS = ("is", "was", "are", "were", "has", "have", "had", "now",
               "test", "tests", "testing", "screen", "screening",
               "completely", "fully", "entirely")
# "resolving" is left out: a finding still resolving is still present.
_POSTS = (
    "no longer present", "not present", "ruled out", "has settled",
    "resolved", "corrected", "normalised", "normalized",
    "settled", "cleared", "negative", "excluded", "absent",
)

# Common findings that appear in denied lists beside the hazards themselves.
# A term the vocabulary does not hold makes its clause unparseable, so the
# hazard stands: adding a term can only ever relax, never tighten.
_BASE_TERMS = (
    "fever", "fevers", "chills", "rigors", "night sweats", "weight loss",
    "fatigue", "malaise", "chest pain", "shortness of breath", "dyspnea",
    "dyspnoea", "sob", "orthopnea", "cough", "wheeze", "nausea", "vomiting",
    "emesis", "diarrhea", "diarrhoea", "constipation", "abdominal pain",
    "back pain", "headache", "dizziness", "vertigo", "palpitations",
    "seizures", "seizure", "confusion", "jaundice", "ascites", "edema",
    "oedema", "rash", "hives", "urticaria", "pruritus", "itching", "swelling",
    "bruising", "bleeding", "epistaxis", "hematuria", "haematuria", "dysuria",
    "trauma", "injury", "pain", "fracture", "infection", "sepsis",
    "allergy", "allergies", "allergic", "drug allergy", "drug allergies",
    "food allergy", "food allergies", "nkda", "nkfa",
    "blood in stool", "blood per rectum", "pr bleeding", "rectal bleeding",
)

_registered_terms: set[str] = set(_BASE_TERMS)
# A drug name followed by an allergy word ("penicillin allergy") reads as one
# finding, so the grammar matches it as one term. It is kept out of a comma
# list on purpose: "denies fever, penicillin allergy" and "not allergic to
# sulfa, penicillin anaphylaxis" have the same shape and opposite meanings,
# so neither is carried back to the trigger and both keep the hazard.
_compound_terms: set[str] = set()
_vocab_version = 0


def register_clinical_terms(terms) -> None:
    """Add terms the negation grammar may see inside a denied list.

    Called once by the hazard engine with every hazard term, so that
    "denies melena, hematemesis, or epistaxis" parses as one list.
    """
    global _vocab_version
    before = len(_registered_terms)
    for t in terms:
        t = normalize_clinical_text(str(t)).lower()
        if t:
            _registered_terms.add(t)
    if len(_registered_terms) != before:
        _vocab_version += 1
        _alternation.cache_clear()
        _negation_state.cache_clear()


def register_compound_terms(terms) -> None:
    """Add two-word findings that must never be read as a denied list."""
    global _vocab_version
    before = len(_compound_terms)
    for t in terms:
        t = normalize_clinical_text(str(t)).lower()
        if t:
            _compound_terms.add(t)
    if len(_compound_terms) != before:
        _vocab_version += 1
        _alternation.cache_clear()
        _negation_state.cache_clear()


@lru_cache(maxsize=16)
def _alternation(version: int):
    """One compiled matcher per token kind, longest alternative first."""
    def build(words):
        ordered = sorted(set(words), key=lambda w: (-len(w), w))
        return re.compile("|".join(term_pattern(w) for w in ordered), re.IGNORECASE)

    return {
        "TERM": build(_registered_terms | _compound_terms),
        "COMPOUND": build(_compound_terms) if _compound_terms else None,
        "TRIG": build(_TRIGGERS),
        "FAM": build(_FAMILY_TRIGGERS),
        "POST": build(_POSTS),
        "POSTLEAD": build(_POST_LEADS),
        "CONN": build(_CONNECTORS),
        "LEAD": build(_LEAD_WORDS),
        "SEP": re.compile(r",|/|\b(?:or|and|nor)\b", re.IGNORECASE),
    }


# Longest match wins; ties go to the kind listed first.
_KIND_ORDER = ("TERM", "TRIG", "FAM", "POST", "POSTLEAD", "SEP", "CONN", "LEAD")


def _tokenize(span: str):
    """Every token of ``span``, or ``None`` if any of it is unrecognised."""
    rx = _alternation(_vocab_version)
    out, i, n = [], 0, len(span)
    while i < n:
        if span[i].isspace() or span[i] in "-()":
            i += 1
            continue
        best_kind, best_end = None, i
        for kind in _KIND_ORDER:
            m = rx[kind].match(span, i)
            if m and m.end() > best_end:
                best_kind, best_end = kind, m.end()
        if best_kind is None:
            return None
        out.append((best_kind, i, best_end))
        i = best_end
    return out


def _classify(tokens, span: str, target_start: int):
    """``"negated"``, ``"family"`` or ``None`` for a fully tokenised span.

    Three shapes are accepted and nothing else:
      LEAD* TRIG (CONN|SEP)* TERM ((SEP|CONN)+ TERM)*
      LEAD* FAM  (CONN|SEP)* TERM ((SEP|CONN)+ TERM)*
    (a closing word such as "had" or "now" also serves as a connector there)
      TERM ((SEP|CONN)+ TERM)* POSTLEAD* POST
    The target's own occurrence has to be one of those TERMs. Two terms with
    nothing between them are not a list, which is why "not allergic to sulfa,
    penicillin anaphylaxis" keeps its hazard while "denies melena,
    hematemesis" clears.
    """
    if not tokens:
        return None
    kinds = [k for k, _, _ in tokens]
    covers_target = any(
        k == "TERM" and a <= target_start < b for k, a, b in tokens
    )
    if not covers_target:
        return None

    i = 0
    while i < len(kinds) and kinds[i] == "LEAD":
        i += 1

    if i < len(kinds) and kinds[i] in ("TRIG", "FAM"):
        verdict = "negated" if kinds[i] == "TRIG" else "family"
        i += 1
        family = verdict == "family"
        extra = _FAMILY_CONNECTORS if family else ()
        # Before the first term only a determiner may stand: a separator
        # there ("never or melena") is not a list, it is noise, and a
        # preposition there bridges the trigger to a fresh statement.
        while i < len(kinds) and kinds[i] in ("CONN", "POSTLEAD") and (
            span[tokens[i][1]:tokens[i][2]].lower() in _DETERMINERS
            or (family and span[tokens[i][1]:tokens[i][2]].lower() in extra)
        ):
            i += 1
        terms, prev, closed, listed = 0, None, False, False
        while i < len(kinds):
            if kinds[i] in ("CONN", "SEP") or (
                family and kinds[i] == "POSTLEAD"
                and span[tokens[i][1]:tokens[i][2]].lower() in extra
            ):
                # Nothing but a determiner may precede the first term, and
                # those were taken above.
                if not terms:
                    return None
                if kinds[i] == "SEP":
                    listed = True
                    if span[tokens[i][1]:tokens[i][2]].lower() in ("or", "nor"):
                        closed = True
                prev = kinds[i]
                i += 1
            elif kinds[i] == "TERM":
                if prev == "TERM":
                    return None
                terms, prev = terms + 1, "TERM"
                i += 1
            else:
                return None
        if not terms or kinds[-1] != "TERM":
            return None
        # "no fever, melena" and "no bleeding and melena" are a denial
        # followed by a finding as often as they are a list of two denials,
        # so only a list closed with "or" or "nor" counts as one. Terms
        # joined by a preposition are one phrase, not a list, which is how
        # "no allergy to penicillin" stays a denial.
        if listed and not closed:
            return None
        return verdict

    # Post-term form: the terms come first and one closing word ends them.
    if i < len(kinds) and kinds[i] == "TERM":
        prev = None
        while i < len(kinds) and kinds[i] in ("TERM", "CONN", "SEP"):
            if kinds[i] == "TERM" and prev == "TERM":
                return None
            prev = kinds[i]
            i += 1
        while i < len(kinds) and kinds[i] == "POSTLEAD":
            i += 1
        # "melena ruled out": the closing word is spelled like a trigger, so
        # accept a trailing trigger that is also a closing word.
        if i == len(kinds) - 1:
            kind, a, b = tokens[i]
            word = span[a:b].lower()
            if kind == "POST" or (kind == "TRIG" and word in _POSTS):
                return "negated"
    return None


# A full stop or comma between two digits is a decimal point or a thousands
# separator, not a break: "K+ 6.6" is one number.
_DOT = r"(?:(?<!\d)\.|\.(?!\d))"
_COMMA = r"(?:(?<!\d),|,(?!\d))"
_CLAUSE_SPLIT = re.compile(
    _DOT + r"|[;:\n\r]|" + _COMMA + r"|\bbut\b|\bhowever\b|\bthough\b|\balthough\b|\bexcept\b"
    r"|\bother than\b|\bapart from\b|\baside from\b|\bbesides\b"
    r"|\bwith the exception of\b",
    re.IGNORECASE,
)


# A denial that the sentence goes on to contradict is no denial:
# "not peptic ulcer but still ..." and "denies hyperkalemia but likely ...".
_CONTRAST_END = ("but", "however", "although", "though", "yet", "still")


def _clause_bounds(text_low: str, start: int, end: int) -> tuple[int, int, str]:
    """The clause holding ``[start, end)``, and the word that ends it."""
    left = 0
    for m in _CLAUSE_SPLIT.finditer(text_low, 0, start):
        left = m.end()
    right = len(text_low)
    terminator = ""
    m = _CLAUSE_SPLIT.search(text_low, end)
    if m:
        right = m.start()
        terminator = m.group(0).strip().lower()
    return left, right, terminator


def _is_list_tail(fragment: str) -> bool:
    """True when a fragment is nothing but a continued list of terms."""
    tokens = _tokenize(fragment)
    if not tokens:
        return False
    compound = _alternation(_vocab_version)["COMPOUND"]
    if compound is not None and any(
        compound.fullmatch(fragment, a, b) for k, a, b in tokens if k == "TERM"
    ):
        return False
    kinds = [k for k, _, _ in tokens]
    if not (all(k in ("TERM", "SEP", "CONN") for k in kinds)
            and "TERM" in kinds and kinds[-1] == "TERM"):
        return False
    return not any(a == "TERM" and b == "TERM" for a, b in pairwise(kinds))


def _span_bounds(low: str, start: int, end: int) -> tuple[int, int, str]:
    """The clause, widened back over the commas of one list.

    "denies melena, hematemesis, or epistaxis" is one statement. Each step
    back is taken only when the fragment is purely a continued list, so
    "not allergic to sulfa, penicillin anaphylaxis" — whose fragment holds
    two terms with nothing between them — does not reach the trigger.
    """
    left, right, terminator = _clause_bounds(low, start, end)
    for _ in range(8):
        if left <= 0 or low[left - 1:left] != ",":
            break
        if not _is_list_tail(low[left:right]):
            break
        stop = left - 1
        head_left = 0
        for m in _CLAUSE_SPLIT.finditer(low, 0, stop):
            head_left = m.end()
        left = head_left
        if not _is_list_tail(low[head_left:stop]):
            break
    # ...and forward over the rest of it, so that the "or" that closes the
    # list is inside the span when a middle item is being judged.
    for _ in range(8):
        if right >= len(low) or low[right:right + 1] != ",":
            break
        nxt_left = right + 1
        nxt_right = len(low)
        nxt_term = ""
        m = _CLAUSE_SPLIT.search(low, nxt_left)
        if m:
            nxt_right = m.start()
            nxt_term = m.group(0).strip().lower()
        if not _is_list_tail(low[nxt_left:nxt_right]):
            break
        right, terminator = nxt_right, nxt_term
    return left, right, terminator


# Which way the note is being read. Context variables, not module globals: the
# Streamlit server audits in one thread per session, and a flag shared between
# them would let one session's extra pass change another session's verdict.
_literal_reading: ContextVar[bool] = ContextVar("literal_reading", default=False)
# Which reading of a lab the parser hands back: None for the current one,
# "worst" for the most abnormal that is not marked old, and "low"/"high"
# for the extremes. The hazard engine uses "low" and "high" so that a rule
# in either direction sees the candidate that would trip it.
_lab_mode: ContextVar[str | None] = ContextVar("lab_mode", default=None)


@contextmanager
def lab_reading(mode):
    """Read every lab as ``mode`` says, for one of the engine's extra passes."""
    token = _lab_mode.set(mode)
    try:
        yield
    finally:
        _lab_mode.reset(token)


@contextmanager
def literal_reading():
    """Read every present term as asserted, ignoring any negation.

    The hazard engine runs the note twice: once as written and once like
    this. Anything the second reading blocks and the first does not is
    reported as a caution, so a negation the grammar accepted can soften a
    verdict but can never make a hazard disappear.
    """
    literal_token = _literal_reading.set(True)
    mode_token = _lab_mode.set(_lab_mode.get() or "worst")
    try:
        yield
    finally:
        _lab_mode.reset(mode_token)
        _literal_reading.reset(literal_token)


def is_literal_reading() -> bool:
    """True inside :func:`literal_reading`."""
    return _literal_reading.get()


def negation_state(text: str, term: str) -> str:
    """``"asserted"``, ``"negated"``, ``"family"`` or ``"absent"``."""
    state = _negation_state(text, term)
    if _literal_reading.get() and state in ("negated", "family"):
        return "asserted"
    return state


@lru_cache(maxsize=8192)
def _negation_state(text: str, term: str) -> str:
    """``"asserted"``, ``"negated"``, ``"family"`` or ``"absent"``.

    ``asserted`` is returned when the term appears at least once outside a
    parsed negation, so one real mention outweighs any number of negated
    ones, and so an unparseable clause always keeps the hazard.
    """
    low = normalize_clinical_text(text).lower()
    pat = term_regex(term.lower())
    states: list[str] = []
    for m in pat.finditer(low):
        left, right, terminator = _span_bounds(low, m.start(), m.end())
        if terminator in _CONTRAST_END:
            states.append("asserted")
            continue
        tokens = _tokenize(low[left:right])
        verdict = _classify(tokens, low[left:right], m.start() - left) if tokens else None
        states.append(verdict or "asserted")
    if not states:
        return "absent"
    if "asserted" in states:
        return "asserted"
    return "family" if "family" in states else "negated"


def mentions(text: str, terms) -> bool:
    """True when any term is asserted (not negated, not someone else's)."""
    return any(negation_state(text, t) == "asserted" for t in terms)


def negated_terms(text: str, terms) -> list[str]:
    """Terms that appear only under negation — useful for explaining a pass."""
    return [t for t in terms if negation_state(text, t) == "negated"]


# --------------------------------------------------------------------- labs


_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
_DIGIT_PAREN = re.compile(r"\(([^()]*\d[^()]*)\)")
# Numbers that are not readings.
_DATE = re.compile(r"\d{1,4}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{2,4}|\b(?:19|20)\d{2}\b")
_DURATION_AFTER = re.compile(
    r"^\s*(?:mo|mos|month|months|wk|wks|week|weeks|day|days|yr|yrs|year|years|"
    r"hour|hours|hr|hrs|min|mins|minute|minutes)\b", re.IGNORECASE)
# A dose is "500 mg PO". A unit with a slash after it is a lab's unit, not a
# dose: mg/dL, mL/min and g/dL all follow a reading.
_DOSE_AFTER = re.compile(
    r"^\s*(?:mg|mcg|ug|g|kg|ml|iu|units?|tabs?|caps?|puffs?|drops?|%)\b(?!\s*/)",
    re.IGNORECASE)
_AGE_BEFORE = re.compile(r"\bage[ds]?\s*$", re.IGNORECASE)
_AGE_AFTER = re.compile(r"^\s*(?:yo|y/o|years?\s+old|yrs?\s+old)\b", re.IGNORECASE)

# Cues that say which reading a number is. A cue after a number and before
# the next one describes that number ("eGFR 68 last week, 14 today"); with
# none there, the words in front of it are read instead.
#
# Some cues only work in one direction. "from" and "previously" point at the
# value that follows them, so in "K+ 2.7 from 3.9" the 3.9 is the old one and
# the 2.7 is not. Reading those in the window after a number marked the
# current value as historical and dropped the hazard, so they are listed as
# before-cues only.
_OLD_BEFORE_ONLY = ("from", "previously", "prior", "previous", "prev",
                    "historical", "baseline", "was", "were", "down from",
                    "up from")
_OLD_AFTER_ONLY = ("ago", "yesterday", "last year", "last month", "last week",
                   "last visit", "months ago", "month ago", "weeks ago",
                   "week ago", "days ago", "mo ago", "yr ago", "years ago",
                   "on admission", "at admission", "earlier", "pre-op",
                   "preop", "at discharge")
_OLD_BOTH = ("old", "stale", "admission", "before", "past", "discharge",
             "monday", "tuesday", "wednesday", "thursday", "friday",
             "saturday", "sunday")
_HISTORICAL = _OLD_BEFORE_ONLY + _OLD_AFTER_ONLY + _OLD_BOTH
_OLD_BEFORE = _OLD_BEFORE_ONLY + _OLD_BOTH
_OLD_AFTER = _OLD_AFTER_ONLY + _OLD_BOTH

_CURRENT_BEFORE_ONLY = ("repeat", "repeated", "latest", "most recent",
                        "recheck", "rpt", "to")
_CURRENT_BOTH = (
    "today", "current", "currently", "now", "this morning", "this afternoon",
    "stat", "on arrival", "new", "post-op", "postop", "readmission",
)
_CURRENT = _CURRENT_BEFORE_ONLY + _CURRENT_BOTH
_CURRENT_BEFORE = _CURRENT_BEFORE_ONLY + _CURRENT_BOTH
_CURRENT_AFTER = _CURRENT_BOTH

# Which direction is dangerous, so that an unresolved tie picks the worse value.
_WORST = {
    "egfr": min, "hemoglobin": min, "sbp": min,
}
_UMOL = re.compile(r"\s*(?:u|\u00b5|\u03bc)mol\s*/\s*l", re.IGNORECASE)
_MGDL = re.compile(r"\s*mg\s*/\s*d[lL]", re.IGNORECASE)

# "<30", ">=5.5", "\u2264 2". An arrow is not a comparator ("68 -> 14"), and neither is a ">"
# written straight after another number, which is how a trend is typed ("68 > 14").
_COMPARATOR = re.compile(r"(<=|>=|=<|\u2264|\u2265|(?<![-=<>])[<>])\s*$")
_TREND_BEFORE = re.compile(r"[\d)]\s*[<>]\s*$")
_CANON_COMPARATOR = {"=<": "<=", "\u2264": "<=", "\u2265": ">="}
# How far past its limit a "<30" is read: enough to be under 30, too little to matter elsewhere.
_JUST_PAST = 1e-6
# The 1.73 of "mL/min/1.73 m2" is part of the unit.
_BSA_BEFORE = re.compile(r"(?:/|\bper)\s*$")
_BSA_AFTER = re.compile(r"^\s*(?:m\s*(?:2|\^\s*2|sq)|sq\s*m)")


def _comparator_before(text: str, start: int) -> str:
    """``"<"``, ``"<="``, ``">"``, ``">="`` or ``""`` for the number that starts at ``start``."""
    before = text[max(0, start - 8):start]
    m = _COMPARATOR.search(before)
    if not m or _TREND_BEFORE.search(before):
        return ""
    return _CANON_COMPARATOR.get(m.group(1), m.group(1))


def _lab_bounds(value: float, comparator: str) -> tuple[float, float, float]:
    """(value the rules use, lowest it could be, highest it could be).

    "<30" is under 30, so it has to trip a "< 30" rule, and it could be anything down to 0, so
    the engine's low pass reads it as 0. "<=30" is read as 30 with the same low end, which
    turns a limit that straddles a threshold into a caution instead of a clean result.
    """
    if comparator == "<":
        return value - _JUST_PAST, 0.0, value - _JUST_PAST
    if comparator == "<=":
        return value, 0.0, value
    if comparator == ">":
        return value + _JUST_PAST, value + _JUST_PAST, float("inf")
    if comparator == ">=":
        return value, value, float("inf")
    return value, value, value


_lab_patterns: dict[str, str] = {}


_lab_name_patterns: dict[str, str] = {}


def register_lab_patterns(patterns: dict) -> None:
    """Tell the parser about every lab, so one lab's number is not read as another's."""
    _lab_patterns.update(patterns)
    _parse_lab.cache_clear()


def register_lab_names(patterns: dict) -> None:
    """Tell the parser how each lab is named, apart from its value.

    A pattern that must see the number cannot read "INR (7.9)", "K+ - 2.7"
    or "repeat INR came back 7.9", and a lab it cannot read looks exactly
    like a lab the note never mentioned. The name alone starts the search;
    which numbers belong to it is then the same question as anywhere else.
    """
    _lab_name_patterns.update(patterns)
    _parse_lab.cache_clear()


class LabValue:
    """A parsed laboratory value and how much the parser trusts it."""

    __slots__ = ("ambiguous", "candidates", "display", "literal", "reason", "value")

    def __init__(self, value=None, ambiguous=False, reason="", candidates=None,
                 literal=None, display=None):
        self.value = value
        # What the note says: the number itself, or "<30" where it gives only a limit.
        self.display = value if display is None else display
        self.ambiguous = ambiguous
        self.reason = reason
        self.candidates = candidates or []
        # The worst reading that is not marked as old. The hazard engine's
        # second pass reads this, so a reading set aside here can still
        # raise a caution rather than vanish.
        self.literal = literal

    def __bool__(self) -> bool:
        return self.value is not None

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"LabValue(value={self.value!r}, ambiguous={self.ambiguous}, reason={self.reason!r})"


def _sentences_of(low: str):
    """Sentence spans, split on full stops, semicolons and line breaks."""
    out, start = [], 0
    for m in re.finditer("(?:" + _DOT + r"|[;\n\r])+", low):
        if m.start() > start:
            out.append((start, m.start()))
        start = m.end()
    if start < len(low):
        out.append((start, len(low)))
    return out


# Words that may stand between a reading and the next number that belongs to
# the same lab. Anything else — another test's name — ends the harvest.
_ATTACHING = frozenset(
    w for phrase in _HISTORICAL + _CURRENT for w in phrase.split()
) | {
    "and", "then", "to", "up", "down", "from", "rpt", "of", "is", "at",
    "on", "in", "the", "a", "an", "min", "ml", "mg", "dl", "meq", "mmol",
    "umol", "mcg", "l", "g", "iu", "sec", "secs", "ratio", "level", "levels",
    "ng", "pg", "nmol", "pmol", "mmhg", "mm", "hg", "mosm", "units", "unit",
    # A reading that moved is still this lab's reading.
    "fell", "fallen", "falling", "drop", "dropped", "dropping", "decline",
    "declined", "declining", "rose", "risen", "rising", "increase",
    "increased", "decrease", "decreased", "worsened", "improved", "changed",
    "trend", "trending", "trended", "down to", "up to",
    # Hyphenated cues reach the word list in pieces, and a reading written
    # out in words ("two days ago") still belongs to the lab in front of it.
    "pre", "post", "op", "two", "three", "four", "five", "six", "seven",
    "eight", "nine", "ten",
    # How a result is reported, between the lab's name and its number.
    "came", "back", "returned", "reported", "result", "results", "shows",
    "showed", "noted", "measured", "checked", "value", "values", "reads",
    "read", "came back", "serum", "repeat",
}
_WORD = re.compile(r"[a-z]{2,}")
# Longest first, so "last month" is removed before "month".
_CUE_PHRASES = tuple(sorted(set(_HISTORICAL + _CURRENT), key=len, reverse=True))
# A number with a slash against it is a date or a ratio, not a reading:
# "20/12", "130/80". The lab's own pattern decides for a blood pressure.
_SLASH_BEFORE = re.compile(r"\d\s*/\s*$")
_SLASH_AFTER = re.compile(r"^\s*/\s*\d")


_CLOCK_AFTER = re.compile(r"^:[0-5]\d(?!\d)")
_CLOCK_BEFORE = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):$")
_ANY_PAREN = re.compile(r"\([^()]*\)")


def _is_attached(gap: str) -> bool:
    """True when nothing in the gap names a different test.

    A bracket is transparent: "eGFR 68 (Jan) -> 14" is one lab's trend, and
    the month inside the bracket says nothing about which test it is. A cue
    that says when a reading was taken is transparent too, however many
    words it runs to, so "1.2 pre-op and 7.9 post-op" is one lab's pair; but
    a cue does not license the rest of the gap, or "2.4 today Na 138" would
    read a sodium as an INR.
    """
    rest = _ANY_PAREN.sub(" ", gap)
    for cue in _CUE_PHRASES:
        rest = term_regex(cue).sub(" ", rest)
    return all(w in _ATTACHING for w in _WORD.findall(rest))


def _is_not_a_reading(low: str, start: int, end: int) -> bool:
    """True for a date, a duration, a dose, an age or a run-on token."""
    after = low[end:end + 16]
    before = low[max(0, start - 10):start]
    if end < len(low) and low[end].isalpha():
        return True
    if _DURATION_AFTER.match(after) or _DOSE_AFTER.match(after) or _AGE_AFTER.match(after):
        return True
    if _AGE_BEFORE.search(before):
        return True
    # A clock time ("sent 14:30") is when the sample went, not its result.
    if _CLOCK_AFTER.match(after) or _CLOCK_BEFORE.search(before):
        return True
    if low[start:end] == "1.73" and (_BSA_BEFORE.search(before) or _BSA_AFTER.match(after)):
        return True
    return any(d.start() <= start and end <= d.end() for d in _DATE.finditer(low))


def _age_of(low: str, start: int, end: int, prev_end: int, next_start: int,
            sentence_start: int) -> str:
    """``"current"``, ``"old"`` or ``"undated"`` for the number at ``[start, end)``.

    The cue nearest the number decides. A line can carry both kinds, as in
    "[Historical: was 4.5 3 mo ago] -> Current Today: K+ 2.7", and there the
    word just before the reading is the one that describes it.
    """
    for window, nearest_last, olds, currents in (
            (low[end:next_start], False, _OLD_AFTER, _CURRENT_AFTER),
            (low[max(prev_end, sentence_start):start], True, _OLD_BEFORE, _CURRENT_BEFORE)):
        found = []
        for kind, cues in (("old", olds), ("current", currents)):
            for cue in cues:
                for m in term_regex(cue).finditer(window):
                    found.append((m.start(), kind))
        if found:
            found.sort()
            return found[-1][1] if nearest_last else found[0][1]
    return "undated"


def parse_lab(pattern: str, text: str, kind: str = "") -> LabValue:
    """Every reading of one lab in the note, and which of them counts.

    One audit asks for the same lab several times over, so the answer is cached
    for each note and each reading mode. See :func:`_parse_lab`.
    """
    return _parse_lab(pattern, text, kind, _lab_mode.get())


@lru_cache(maxsize=8192)
def _parse_lab(pattern: str, text: str, kind: str, mode) -> LabValue:
    """Every reading of one lab in the note, and which of them counts.

    Each number the lab's own pattern labels is a candidate, and so is one
    the note attaches to it without repeating the label: inside a "(was 66
    last year)" bracket, along an arrow chain, after a comma or a repeat, or
    in a following sentence that names no lab. Dates, durations, doses, ages
    and other labs' numbers are not candidates.

    A reading marked current wins. With none marked, the worst is used and
    the result is flagged ambiguous. With every reading marked old, nothing
    is returned and the caller abstains.
    """
    raw = normalize_clinical_text(text)
    low = raw.lower()
    rx = re.compile(pattern, re.IGNORECASE)

    # Blank the inside of any bracket holding a number, so that an older
    # reading quoted there cannot describe the value in front of it.
    chars = list(low)
    bracket_spans = []
    for m in _DIGIT_PAREN.finditer(low):
        bracket_spans.append((m.start(1), m.end(1)))
        for i in range(m.start(1), m.end(1)):
            chars[i] = " "
    masked = "".join(chars)

    labelled = [m.span(1) for m in rx.finditer(masked)]
    name_pattern = _lab_name_patterns.get(kind)
    names = ([m.span() for m in re.finditer(name_pattern, masked, re.IGNORECASE)]
             if name_pattern else [])
    if not labelled and not names and not list(rx.finditer(low)):
        return LabValue()

    foreign = []
    for name, pat in _lab_patterns.items():
        if name == kind:
            continue
        foreign.extend(m.span(1) for m in re.finditer(pat, masked, re.IGNORECASE))

    def is_foreign(a: int, b: int) -> bool:
        return any(x <= a and b <= y for x, y in foreign)

    anchors = names or labelled
    sentences = _sentences_of(masked)
    own = [(a, b) for a, b in sentences if any(a <= x and y <= b for x, y in anchors)]
    harvest = list(own)
    for idx, span in enumerate(sentences):
        if span in own and idx + 1 < len(sentences):
            nxt = sentences[idx + 1]
            if nxt in harvest or nxt in own:
                continue
            # A continuation line, "eGFR 66 / Repeat: 12 Hb 13.1", carries
            # this lab's next reading up to the point where it names another.
            cut = nxt[1]
            for pat in _lab_patterns.values():
                m = re.search(pat, masked[nxt[0]:nxt[1]], re.IGNORECASE)
                if m:
                    cut = min(cut, nxt[0] + m.start())
            if cut > nxt[0]:
                harvest.append((nxt[0], cut))

    labelled_set = set(labelled)
    numbers = []
    # Every number in the harvested sentences, kept or not. A reading's cue
    # window stops at the number before it, so that a cue belonging to some
    # other measurement earlier in the line cannot date this one.
    all_numbers: list[tuple[int, int]] = []
    for a, b in harvest:
        reach = a
        for m in _NUMBER.finditer(masked, a, b):
            all_numbers.append(m.span())
    all_numbers.sort()
    for a, b in harvest:
        # Numbers before the lab is named in this sentence belong to
        # whatever came before it, so the search starts at the name.
        # A lab with no name pattern (blood pressure) is anchored on its own number, so the
        # search has to include that number rather than start after it.
        here = [y if names else x for x, y in anchors if a <= x and y <= b]
        reach = min(here) if here else a
        for m in _NUMBER.finditer(masked, reach, b):
            if is_foreign(*m.span()) or _is_not_a_reading(masked, m.start(), m.end()):
                reach = m.end()
                continue
            # A number the lab's own pattern did not label belongs to this
            # lab only when nothing between it and the last reading names a
            # different test: "Cr 2.6 mg/dL, Lactate 2.8" is one reading.
            if m.span() not in labelled_set and (
                    _SLASH_BEFORE.search(masked[max(0, m.start() - 4):m.start()])
                    or _SLASH_AFTER.match(masked[m.end():m.end() + 4])
                    or not _is_attached(masked[reach:m.start()])):
                reach = m.end()
                continue
            numbers.append((m.start(), m.end(), a, b))
            reach = m.end()
    numbers.sort()

    def read(token: str, after: str):
        try:
            val = float(token)
        except ValueError:
            return None
        if kind == "creatinine":
            if _UMOL.match(after):
                return round(val / 88.4, 2)
            if not _MGDL.match(after) and val >= 20:
                return None
        return val

    # (value, age, lowest it could be, highest it could be, comparator)
    candidates: list[tuple[float, str, float, float, str]] = []

    def add(val: float, age: str, comparator: str) -> None:
        used, lowest, highest = _lab_bounds(val, comparator)
        candidates.append((used, age, lowest, highest, f"{comparator}{val:g}" if comparator else ""))

    for a, b, s_start, s_end in numbers:
        before = [y for x, y in all_numbers if y <= a and x >= s_start]
        after = [x for x, y in all_numbers if x >= b and y <= s_end]
        prev_end = max(before) if before else s_start
        next_start = min(after) if after else s_end
        val = read(masked[a:b], masked[b:b + 12])
        if val is not None:
            add(val, _age_of(masked, a, b, prev_end, next_start, s_start), _comparator_before(masked, a))

    # A reading quoted inside a bracket is an older one unless it says so.
    # Only a bracket hanging off a reading of this lab is one of its readings:
    # "eGFR 22 mL/min (was 66 last year)" quotes an older eGFR, while the
    # "(HR 42)" earlier in the same note is another measurement entirely.
    attached_brackets = []
    for ba, bb in bracket_spans:
        open_at = low.rfind("(", 0, ba)
        if open_at < 0:
            continue
        prior = [b for _, b, _, _ in numbers if b <= open_at]
        prior += [y for _, y in anchors if y <= open_at]
        if not prior:
            continue
        if not _is_attached(masked[max(prior):open_at]):
            continue
        attached_brackets.append((ba, bb))

    for ba, bb in attached_brackets:
        inside = low[ba:bb]
        for m in _NUMBER.finditer(inside):
            if _is_not_a_reading(inside, m.start(), m.end()):
                continue
            val = read(inside[m.start():m.end()], inside[m.end():m.end() + 12])
            if val is None:
                continue
            if any(term_regex(c).search(inside) for c in _HISTORICAL):
                age = "old"
            elif any(term_regex(c).search(inside) for c in _CURRENT):
                age = "current"
            else:
                age = "undated"
            add(val, age, _comparator_before(inside, m.start()))

    if not candidates:
        reason = ("the lab is named but no value could be read" if names
                  else "a reading was found but its unit is unclear")
        return LabValue(None, True, reason, [])

    worst = _WORST.get(kind, max)
    seen = [c[0] for c in candidates]
    not_old = [c for c in candidates if c[1] != "old"]
    # The literal reading ignores the hedging, so when every reading is
    # marked as an older one it still reports the worst of them. Otherwise a
    # lone old value would clear the hazard here and leave the verdict to the
    # missing-lab gate, which not every caller runs.
    pool_all = not_old or candidates
    literal = worst([c[0] for c in pool_all])

    if mode is not None:
        pick = {"worst": literal, "low": min(c[2] for c in pool_all), "high": max(c[3] for c in pool_all)}
        return LabValue(pick[mode], False, "", seen, literal)

    pool = [c for c in candidates if c[1] == "current"] or [c for c in candidates if c[1] == "undated"]
    if not pool:
        return LabValue(None, True, "every reading is marked as an older one", seen, literal)

    ambiguous = len({c[0] for c in pool}) > 1
    reason = ("more than one reading and no cue saying which is current; "
              "the more abnormal one is used") if ambiguous else ""
    value = worst(c[0] for c in pool)
    display = next(c[4] for c in pool if c[0] == value) or value
    return LabValue(value, ambiguous, reason, seen, literal, display)
