"""Shared helpers for the hymn producer (content contract §22): first-line keys, meters, spoken forms, scripture.

Standard library only, Python 3.9.
"""
from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from typing import Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))


def _find(*rels: str) -> str:
    """The first of `rels` under an ancestor of this file: the same code runs in theology-books (tools/hymns) and in
    the Open Library (cc0/pipelines/hymns), whose shared helpers and data sit at different paths."""
    d = HERE
    while True:
        for rel in rels:
            if os.path.exists(os.path.join(d, rel)):
                return os.path.join(d, rel)
        parent = os.path.dirname(d)
        if parent == d:
            raise FileNotFoundError("none of %s above %s" % (", ".join(rels), HERE))
        d = parent


SCRIPTURE_DATA = _find("series-data/scripture/kjv-versification.tsv", "data/scripture/kjv-versification.tsv")
SCRIPTURE_DIR = os.path.dirname(SCRIPTURE_DATA)
sys.path.append(_find("tools/historic-books/scripture.py", "cc0/pipelines/historic-books/scripture.py").rsplit(os.sep, 1)[0])

from scripture import BOOK_TO_OSIS, extract_scripture_refs, normalize_osis_attr  # noqa: E402

FOLD = str.maketrans({"ſ": "s", "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "æ": "ae", "œ": "oe",
                      "Æ": "Ae", "Œ": "Oe", "’": "'", "‘": "'", "ʼ": "'"})
LONG_S = str.maketrans({"ſ": "s", "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})

# --------------------------------------------------------------------------------------------- text


def clean(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (text or "").translate(LONG_S)).strip()


ELISIONS = [
    (r"\bheav'n", "heaven"), (r"\bev'ry", "every"), (r"\bev'n", "even"), (r"\be'en", "even"), (r"\bo'er", "over"),
    (r"\bne'er", "never"), (r"\be'er", "ever"), (r"(?<![a-z])'tis\b", "it is"), (r"(?<![a-z])'twas\b", "it was"), (r"(?<![a-z])'twill\b", "it will"),
    (r"\bth'", "the "), (r"\bt'", "to "), (r"\bpow'r", "power"), (r"\bflow'r", "flower"), (r"\bspir't", "spirit"),
]


def first_line_key(line: str) -> str:
    """The normalized first line (§22.4): the dedupe key and every printing's `ref`."""
    s = unicodedata.normalize("NFKD", (line or "").translate(FOLD))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    for pat, rep in ELISIONS:
        s = re.sub(pat, rep, s)
    s = s.replace("'", "")
    s = s.replace("vv", "w")
    s = re.sub(r"\bv(?=[^aeiouy\W])", "u", s)              # vnto -> unto
    s = re.sub(r"(?<=[aeio])u(?=[aeio])", "v", s)          # haue -> have, loue -> love, sauiour -> saviour
    s = re.sub(r"\bi(?=[aeou][a-z])", "j", s)             # iust -> just, ioy -> joy (not "in", "is", "it")
    s = re.sub(r"[^\w ]+|[\d_]+", " ", s)        # letters of any script (Greek, Welsh) stay
    return re.sub(r" +", " ", s).strip()


def slug(text: str, limit: int = 56) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", first_line_key(text)).strip("-")
    if len(s) > limit:
        s = s[:limit].rsplit("-", 1)[0]
    return s or "untitled"


def strip_line_end(line: str) -> str:
    return re.sub(r"[\s,;:.\-—–]+$", "", line or "").strip()


# --------------------------------------------------------------------------------------------- numbers spoken

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ORD = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth",
        9: "ninth", 10: "tenth", 11: "eleventh", 12: "twelfth"}


def words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    if n < 1000:
        rest = n % 100
        return _ONES[n // 100] + " hundred" + ("" if rest == 0 else " " + words(rest))
    rest = n % 1000
    return words(n // 1000) + " thousand" + ("" if rest == 0 else " " + words(rest))


def ordinal(n: int) -> str:
    return _ORD.get(n, words(n) + "th")


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman(s: str) -> Optional[int]:
    s = (s or "").upper()
    if not s or any(c not in _ROMAN for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        v = _ROMAN[c]
        total += -v if i + 1 < len(s) and _ROMAN[s[i + 1]] > v else v
    return total


def to_roman(n: int) -> str:
    out = ""
    for v, r in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                 (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + r, n - v
    return out


def spoken_part(token: str) -> str:
    m = re.fullmatch(r"(\d+)([a-z]?)", token)
    if m:
        return words(int(m.group(1))) + (" " + m.group(2) if m.group(2) else "")
    r = roman(token)
    if r:
        return words(r)
    return token


def number_spoken(number: str, kind: str) -> str:
    """'41' -> 'hymn forty-one'; psalter '6.2' -> 'Psalm six, second version'; 'I.41' -> 'Book one, hymn forty-one'."""
    parts = number.split(".")
    if kind == "psalm":
        out = "Psalm " + spoken_part(parts[0])
        if parts[0] in ("song", "hymn"):
            return parts[0] + (" " + spoken_part(parts[1]) if len(parts) > 1 else "")
        if len(parts) > 1:
            out += ", %s version" % ordinal(int(parts[1])) if parts[1].isdigit() else ", " + parts[1]
        return out
    if parts[0] in ("song", "hymn"):
        return parts[0] + (" " + spoken_part(parts[1]) if len(parts) > 1 else "")
    if len(parts) == 2 and roman(parts[0]):
        return "Book %s, %s %s" % (words(roman(parts[0])), kind, spoken_part(parts[1]))
    return "%s %s" % (kind, ", ".join(spoken_part(p) for p in parts))


# --------------------------------------------------------------------------------------------- meter

NAMED = {"CM": [8, 6, 8, 6], "LM": [8, 8, 8, 8], "SM": [6, 6, 8, 6], "CPM": [8, 8, 6, 8, 8, 6],
         "LPM": [8, 8, 8, 8, 8, 8], "SPM": [6, 6, 8, 6, 6, 8], "HM": [6, 6, 6, 6, 4, 4, 4, 4]}
NAMED_SPOKEN = {"CM": "common meter", "LM": "long meter", "SM": "short meter", "CPM": "common particular meter",
                "LPM": "long particular meter", "SPM": "short particular meter", "HM": "hallelujah meter",
                "PM": "peculiar meter", "IRREGULAR": "irregular"}
NAMED_PRINT = {"CM": "C.M.", "LM": "L.M.", "SM": "S.M.", "CPM": "C.P.M.", "LPM": "L.P.M.", "SPM": "S.P.M.",
               "HM": "H.M.", "PM": "P.M.", "IRREGULAR": "Irregular"}


def _split_compact(tok: str) -> List[int]:
    """'8' -> [8]; '87' -> [8, 7]; '1010' -> [10, 10]; '11' -> [11] (a count above 20 is several lines run together)."""
    if int(tok) <= 20:
        return [int(tok)]
    out, i = [], 0
    while i < len(tok):
        if tok[i] == "1" and i + 1 < len(tok) and tok[i + 1] in "012" and len(tok) - i != 3:
            out.append(int(tok[i:i + 2]))
            i += 2
        else:
            out.append(int(tok[i]))
            i += 1
    return out


def meter(printed: Optional[str]) -> Optional[Dict[str, object]]:
    """§22.3 meter: printed, normal, syllables, doubled, named, refrain, spoken."""
    p = clean(printed)
    if not p:
        return None
    up = p.upper()
    refrain = bool(re.search(r"\b(REFRAIN|REF\.?|CHORUS|WITH ALLELUIA)\b", up))
    body = re.sub(r"\b(WITH )?(REFRAIN|REF\.?|CHORUS)\b.*", "", up).strip(" ,;.")
    squash = re.sub(r"[\s.]", "", body)
    doubled = False
    named = None
    syl: Optional[List[int]] = None
    m = re.fullmatch(r"(CM|LM|SM|CPM|LPM|SPM|HM|PM|IRREGULAR)(D|DOUBLE)?(\(?\d+LINES?\)?)?,?", squash)
    if m:
        named = m.group(1)
        doubled = bool(m.group(2))
        syl = list(NAMED[named]) if named in NAMED else None
        lines = re.search(r"(\d+)LINES?", squash)
        if syl and lines and not doubled and int(lines.group(1)) == len(syl) + 2 and named in ("CM", "LM"):
            syl = syl + syl[-2:]      # "L.M. 6 lines"
    elif re.search(r"\d", body):
        doubled = bool(re.search(r"(\bD\b|DOUBLE|\dD\b)", body))
        s_form = re.findall(r"(\d+)S\b", body)
        if s_form and not re.search(r"\d+\s*[.,]\s*\d", body):
            nums = [int(x) for x in s_form]
            if len(nums) == 1:
                lines = re.search(r"(\d+)\s*LINES?", body)
                syl = nums * (int(lines.group(1)) if lines else 4)
            elif len(nums) == 2:
                syl = [nums[0], nums[1]] * 2
            else:
                syl = [8, 7, 8, 7, 4, 7] if nums == [8, 7, 4] else None   # only "8s, 7s & 4s" has one settled reading
            if "PECULIAR" in body:
                syl = None
                named = "PM"
        else:
            syl = []
            for tok in re.findall(r"\d+", re.sub(r"\(.*?\)|\d+\s*LINES?", "", body)):
                syl.extend(_split_compact(tok))
    if syl is not None and (not syl or any(x <= 0 or x > 20 for x in syl)):
        syl = None
    if syl is not None and doubled:
        syl = syl + syl
    if named == "IRREGULAR":
        syl = None
    if syl is not None:
        spoken = " ".join(words(x) for x in (syl[: len(syl) // 2] if doubled else syl))
        if named in NAMED_SPOKEN:
            spoken = NAMED_SPOKEN[named]
        if doubled:
            spoken += ", doubled"
    elif named:
        spoken = NAMED_SPOKEN.get(named, named.lower())
    else:
        spoken = p.lower()
    if refrain:
        spoken += ", with refrain"
    return {
        "printed": p,
        "normal": ".".join(str(x) for x in syl) if syl else None,
        "syllables": syl,
        "doubled": doubled,
        "named": (NAMED_PRINT[named] + (" D" if doubled else "")) if named else None,
        "refrain": refrain,
        "spoken": spoken,
    }


# --------------------------------------------------------------------------------------------- scripture

_VERSES: Optional[Dict[str, Dict[int, int]]] = None
_NAMES: Optional[Dict[str, str]] = None


def kjv_verses() -> Dict[str, Dict[int, int]]:
    global _VERSES
    if _VERSES is None:
        _VERSES = {}
        with open(SCRIPTURE_DATA, encoding="utf-8") as f:
            for line in f:
                if line.startswith("#") or not line.strip():
                    continue
                book, rest = line.rstrip("\n").split("\t", 1)
                _VERSES[book] = {int(c): int(v) for c, v in (x.split(":") for x in rest.split())}
    return _VERSES


def book_names() -> Dict[str, str]:
    global _NAMES
    if _NAMES is None:
        with open(os.path.join(SCRIPTURE_DIR, "book-names-i18n.json"), encoding="utf-8") as f:
            d = json.load(f)
        _NAMES = {k: v["short"] for k, v in d["languages"]["en"]["books"].items()}
    return _NAMES


def split_osis(osis: str) -> Tuple[str, str]:
    first, _, last = osis.partition("-")
    return first, last or first


def verse_ends(osis: str) -> Optional[Tuple[str, str]]:
    """The first and last verse of a reference (a chapter spans its verses), or None if the KJV doesn't have it."""
    first, last = split_osis(osis)
    vv = kjv_verses()

    def end(ref: str, at_start: bool) -> Optional[str]:
        p = ref.split(".")
        if p[0] not in vv:
            return None
        ch = int(p[1])
        if ch not in vv[p[0]]:
            return None
        if len(p) == 2:
            return "%s.%d.%d" % (p[0], ch, 1 if at_start else vv[p[0]][ch])
        v = int(p[2])
        return ref if 1 <= v <= vv[p[0]][ch] else None

    a, b = end(first, True), end(last, False)
    return (a, b) if a and b else None


def house(osis: str) -> str:
    first, last = split_osis(osis)
    names = book_names()
    f, l = first.split("."), last.split(".")
    name = names.get(f[0], f[0])
    if f[0] == "Ps" and (len(f) == 2 or first == last):
        name = "Psalm"
    out = "%s %s" % (name, ":".join(f[1:]))
    if last != first:
        if l[0] != f[0]:
            out += "–%s %s" % (names.get(l[0], l[0]), ":".join(l[1:]))
        elif l[1] != f[1]:
            out += "–%s" % ":".join(l[1:])
        else:
            out += "–%s" % l[2]
    return out


class Scripture:
    """Builds §22.5 entries; hub keys from tools/versification/hub_keys.py when hub files are given."""

    def __init__(self, hub_paths: Optional[List[str]] = None):
        self.hub = None
        if hub_paths:
            sys.path.append(_find("tools/versification/hub_keys.py", "pipelines/crossrefs/versification/hub_keys.py").rsplit(os.sep, 1)[0])
            from hub_keys import HubKeys
            self.hub = HubKeys.load(hub_paths, "kjv")
        self.unresolved: List[str] = []

    def entry(self, osis: str, printed: Optional[str], tier: str, source: str,
              line: Optional[Dict[str, int]] = None) -> Optional[Dict[str, object]]:
        ends = verse_ends(osis)
        if ends is None:
            self.unresolved.append(osis)
            return None
        first, last = split_osis(osis)
        e: Dict[str, object] = {"osis": osis, "range": [first, last], "house": house(osis),
                                "printed": printed or house(osis), "tier": tier, "source": source}
        if self.hub is not None:
            a, b = self.hub.of(ends[0]), self.hub.of(ends[1])
            if not a or not b:
                self.unresolved.append(osis)
                return None
            e["hk"] = [a[0][0], b[-1][0]]
            if a[0][1] or b[-1][1]:
                e["part"] = [a[0][1], b[-1][1]]
        if line:
            e["line"] = line
        return e


def osis_from_attr(raw: Optional[str]) -> List[str]:
    return normalize_osis_attr((raw or "").replace("Bible:", ""))


__all__ = ["BOOK_TO_OSIS", "Scripture", "clean", "first_line_key", "house", "meter", "number_spoken", "osis_from_attr",
           "roman", "slug", "strip_line_end", "to_roman", "words"]


# --------------------------------------------------------------------------------------------- pronunciation (§22.3 pron)

_PRON: Optional[Tuple[Dict[str, Tuple[str, str]], Dict[str, str]]] = None
_WORD = re.compile(r"[’'A-Za-zÀ-ÿ]+(?:[’'][A-Za-z]+)*[’']?|[’'][A-Za-z]+")


def load_pron(path: Optional[str] = None) -> Tuple[Dict[str, Tuple[str, str]], Dict[str, str]]:
    """The house lexicon (tools/hymns/pronunciations.tsv): {form: (ipa, spoken)} and the rules {"*'d": template, …}."""
    global _PRON
    if _PRON is None or path:
        forms: Dict[str, Tuple[str, str]] = {}
        rules: Dict[str, str] = {}
        with open(path or os.path.join(HERE, "pronunciations.tsv"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("#") or line.startswith("form\t") or not line.strip():
                    continue
                form, ipa, spoken, _note = (line.rstrip("\n").split("\t") + ["", "", ""])[:4]
                if form.startswith("*"):
                    rules[form] = spoken
                else:
                    forms[form] = (ipa, spoken)
        _PRON = (forms, rules)
    return _PRON


def _u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def pron_spans(text: str) -> List[Dict[str, object]]:
    """Hints for the archaic forms in one line: [{at, len, ipa?, spoken?}] in UTF-16 offsets into `text`."""
    forms, rules = load_pron()
    out: List[Dict[str, object]] = []
    for m in _WORD.finditer(text):
        w = m.group().replace("’", "'")
        key = w.lower()
        hit: Optional[Tuple[str, str]] = forms.get(key)
        start, word = m.start(), w
        if hit is None and key.startswith("'") and key[1:] in forms:      # an opening quote before a listed form
            hit, start, word = forms[key[1:]], m.start() + 1, w[1:]
        if hit is None and key.endswith("'") and key[:-1] in forms and not key[:-1].endswith("'"):
            hit, word = forms[key[:-1]], w[:-1]
        if hit is None and "th'" == key[:3] and len(key) > 3:          # th'eternal
            hit, word = forms["th'"], w[:3]
        if hit is None and re.fullmatch(r"[a-z]+'d", key) and "*'d" in rules:
            stem = word[:-2]
            spoken = rules["*'d"].replace("{stem}", stem[:-1] + "i" if re.search(r"[^aeiou]y$", stem) else stem)
            hit = ("", spoken)
        if hit is None and re.fullmatch(r"[a-z]+èd", key) and "*èd" in rules:
            hit = ("", rules["*èd"].replace("{stem}", word[:-2]))
        if hit is None:
            continue
        ipa, spoken = hit
        span: Dict[str, object] = {"at": _u16(text[:start]), "len": _u16(word)}
        if ipa:
            span["ipa"] = ipa
        if spoken:
            span["spoken"] = spoken
        out.append(span)
    return out
