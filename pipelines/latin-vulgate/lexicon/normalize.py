"""Headword normalization: the keys every matching stage compares.

`norm` is the exact key: quantity marks gone (macrons, breves, and the `^` and `_` that Perseus
writes after a letter where Unicode has no single character), ligatures opened (æ → ae, œ → oe),
u/v and i/j folded to u and i, lower case, letters only. "Ăărōn" and "aaron" are the same key;
"abăcŭlus" is "abaculus"; "ab-aliēnō" is "abalieno"; "Jūpĭter" is "iupiter".

`skeleton` is the looser key the fuzzy stage starts from: on top of `norm`, prefixes assimilated
(adf- → aff-, inm- → imm-, conl- → coll-, …), Greek spellings Latinized (ph → f, th → t, ch → c,
rh → r, y → i, k → c), ae and oe → e (unless the e is marked as a separate vowel), h dropped,
doubled letters single. (-ci-/-ti- before a vowel is a separate fuzzy rule, not part of the
skeleton: with ch → c it would make Tityos and tichius one key.) Two spellings with the same skeleton are orthographic variants far more often than not,
but never the same word for certain, so a skeleton hit is a candidate, never a match by itself.

`split_homograph` takes a dictionary key apart: Lewis & Short writes homographs "abactus1",
"abactus2" (and `n="1"`); the number is not part of the word.
"""

from __future__ import annotations

import re
import unicodedata

# Spacing marks Perseus writes after a letter for a quantity it could not combine.
_SPACING_MARKS = str.maketrans("", "", "^_¯˘ˉ`´ʹ")
# Letters whose decomposition is not Latin: Perseus writes y-breve as Cyrillic ў (у + breve).
_LETTERS = str.maketrans({"у": "y", "У": "y", "ſ": "s", "ı": "i", "ɩ": "i"})
_LIGATURES = (("æ", "ae"), ("œ", "oe"), ("ĳ", "ii"), ("ꝑ", "per"))
_NOT_LETTER = re.compile(r"[^a-z]+")
_TRAILING_NUMBER = re.compile(r"^(.*?)(\d+)$")


def strip_marks(s: str) -> str:
    """Remove quantity and accent marks, keeping case and every other character."""
    s = s.translate(_SPACING_MARKS)
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", s).translate(_LETTERS)


def norm(s: str) -> str:
    """The exact matching key: marks stripped, ligatures opened, u/v and i/j folded, a–z only."""
    return _fold(s)


# A mark on the e of ae or oe (a diaeresis, or a quantity: aër, coëmo, ăēr) says the two vowels are
# not a diphthong: `skeleton` must not turn that ae or oe into e, so `_fold` carries such an e
# through as this placeholder.
_SEPARATE_E = "\x00"
_HIATUS_E = re.compile("([aoAO][\u0300-\u036f]*)[eE][\u0300-\u036f]+")


def _fold(s: str, keep_diaeresis: bool = False) -> str:
    if keep_diaeresis:
        s = _HIATUS_E.sub("\\1" + _SEPARATE_E, unicodedata.normalize("NFD", s))
    s = strip_marks(s).casefold()
    for lig, rep in _LIGATURES:
        s = s.replace(lig, rep)
    s = s.replace("j", "i").replace("v", "u")
    return re.sub("[^a-z\x00]+", "", s) if keep_diaeresis else _NOT_LETTER.sub("", s)


def split_homograph(key: str) -> tuple[str, int | None]:
    """'abactus2' → ('abactus', 2); 'abactus' → ('abactus', None)."""
    m = _TRAILING_NUMBER.match(key.strip())
    if m and m.group(1):
        return m.group(1), int(m.group(2))
    return key.strip(), None


# Prefix assimilation, written as the unassimilated spelling → the assimilated one. Applied only at
# the start of the word, longest first, after `norm` (so already u for v, i for j).
_ASSIMILATION = [
    ("adc", "acc"), ("adf", "aff"), ("adg", "agg"), ("adl", "all"), ("adn", "ann"), ("adp", "app"),
    ("adq", "acq"), ("adr", "arr"), ("ads", "ass"), ("adt", "att"),
    ("inb", "imb"), ("inl", "ill"), ("inm", "imm"), ("inp", "imp"), ("inr", "irr"),
    ("conb", "comb"), ("conl", "coll"), ("conm", "comm"), ("conp", "comp"), ("conr", "corr"),
    ("obc", "occ"), ("obf", "off"), ("obp", "opp"),
    ("subc", "succ"), ("subf", "suff"), ("subg", "sugg"), ("subm", "summ"), ("subp", "supp"), ("subr", "surr"),
    ("exf", "eff"),
]
_ASSIMILATION.sort(key=lambda p: -len(p[0]))
_GREEK = (("ph", "f"), ("th", "t"), ("ch", "c"), ("rh", "r"), ("y", "i"), ("k", "c"), ("ae", "e"), ("oe", "e"))
_DOUBLE = re.compile(r"(.)\1+")


def skeleton(s: str) -> str:
    """The looser key for fuzzy candidates (see the module docstring)."""
    s = _fold(s, keep_diaeresis=True)
    for raw, assim in _ASSIMILATION:
        if s.startswith(raw):
            s = assim + s[len(raw):]
            break
    for a, b in _GREEK:
        s = s.replace(a, b)
    s = s.replace("h", "").replace(_SEPARATE_E, "e")
    return _DOUBLE.sub(r"\1", s)


def expand_alt(head: str, alt: str) -> str | None:
    """A Lewis & Short alternative spelling written as a part of the headword, made whole.

    "-tĭus" after "quaestōrīcĭus" → "quaestoritius" (the alternative ending replaces the
    headword's, aligned on its last letters); "inr-" before "irrĭgātĭo" → "inrigatio" (the
    alternative beginning replaces as many letters). A whole word comes back normalized; a part
    that cannot be placed comes back None.
    """
    h, a = norm(head), alt.strip()
    if not h:
        return None
    if a.startswith("-") and not a.endswith("-"):
        tail = norm(a)
        if not tail or len(tail) >= len(h) + 2:
            return None
        # Keep the alternative's last letters aligned with the headword's: find where the
        # alternative's first letter can start so that what follows matches as far as it can.
        best, best_score = None, -1
        for cut in range(max(1, len(h) - len(tail) - 2), len(h)):
            score = _common_suffix(h[cut:], tail)
            if score > best_score or (score == best_score and best is not None and abs(len(h) - cut - len(tail)) < abs(len(h) - best - len(tail))):
                best, best_score = cut, score
        if best is None or best_score < min(2, len(tail)):
            return None
        return h[:best] + tail
    if a.endswith("-") and not a.startswith("-"):
        lead = norm(a)
        if not lead or len(lead) >= len(h):
            return None
        # The alternative beginning ends where its last letter meets the headword: "inr-" before
        # "irrigatio" ends at the second r ("inrigatio"); "Api-" before "Appiolae" at the i
        # ("apiolae"). Of the places that letter occurs, the one nearest the alternative's length.
        target = len(lead) - 1
        spots = [i for i, c in enumerate(h) if c == lead[-1] and i < len(h) - 1]
        if not spots:
            return lead + h[len(lead):]
        cut = min(spots, key=lambda i: (abs(i - target), -i))
        return lead + h[cut + 1:]
    whole = norm(a)
    return whole or None


def _common_suffix(a: str, b: str) -> int:
    n = 0
    while n < len(a) and n < len(b) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n
