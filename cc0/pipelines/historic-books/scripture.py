"""Scripture citation extraction and OSIS normalization for 16th-17th century Christian texts.

Handles:
  - ThML <scripRef osisRef="Rom.8.28"> / <scripRef passage="Rom 8:28"> attributes
  - Plain-text citations in both Arabic ("Rom. 8:28", "1 Cor. 13:4-7") and
    historic Roman-numeral chapter format ("Rom. viii. 28", "Ps. xxiii. 1-3", "Matt. xii. 20")
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

# Map normalized book names/abbreviations -> canonical OSIS book codes.
BOOK_TO_OSIS = {
    "gen": "Gen", "genesis": "Gen", "gn": "Gen",
    "exod": "Exod", "ex": "Exod", "exodus": "Exod", "exo": "Exod",
    "lev": "Lev", "leviticus": "Lev", "lv": "Lev",
    "num": "Num", "numbers": "Num", "nm": "Num", "numb": "Num",
    "deut": "Deut", "deuteronomy": "Deut", "dt": "Deut",
    "josh": "Josh", "joshua": "Josh", "jos": "Josh",
    "judg": "Judg", "judges": "Judg", "jdg": "Judg",
    "ruth": "Ruth", "ru": "Ruth",
    "1 sam": "1Sam", "1sam": "1Sam", "i sam": "1Sam", "1 samuel": "1Sam", "i samuel": "1Sam",
    "2 sam": "2Sam", "2sam": "2Sam", "ii sam": "2Sam", "2 samuel": "2Sam", "ii samuel": "2Sam",
    "1 kgs": "1Kgs", "1kgs": "1Kgs", "1 ki": "1Kgs", "1 kings": "1Kgs", "i kings": "1Kgs", "i kgs": "1Kgs",
    "2 kgs": "2Kgs", "2kgs": "2Kgs", "2 ki": "2Kgs", "2 kings": "2Kgs", "ii kings": "2Kgs", "ii kgs": "2Kgs",
    "1 chr": "1Chr", "1chr": "1Chr", "1 chron": "1Chr", "1 chronicles": "1Chr", "i chron": "1Chr", "i chr": "1Chr",
    "2 chr": "2Chr", "2chr": "2Chr", "2 chron": "2Chr", "2 chronicles": "2Chr", "ii chron": "2Chr", "ii chr": "2Chr",
    "ezra": "Ezra", "ezr": "Ezra",
    "neh": "Neh", "nehemiah": "Neh",
    "esth": "Esth", "esther": "Esth", "est": "Esth",
    "job": "Job",
    "ps": "Ps", "psa": "Ps", "psalm": "Ps", "psalms": "Ps", "pss": "Ps",
    "prov": "Prov", "proverbs": "Prov", "pr": "Prov", "pro": "Prov",
    "eccl": "Eccl", "eccles": "Eccl", "ecclesiastes": "Eccl", "ecc": "Eccl",
    "song": "Song", "cant": "Song", "canticles": "Song", "song of solomon": "Song", "song of songs": "Song",
    "isa": "Isa", "isaiah": "Isa", "is": "Isa",
    "jer": "Jer", "jeremiah": "Jer",
    "lam": "Lam", "lamentations": "Lam",
    "ezek": "Ezek", "ezekiel": "Ezek", "ezk": "Ezek",
    "dan": "Dan", "daniel": "Dan",
    "hos": "Hos", "hosea": "Hos",
    "joel": "Joel",
    "amos": "Amos", "am": "Amos",
    "obad": "Obad", "obadiah": "Obad",
    "jonah": "Jonah", "jon": "Jonah",
    "mic": "Mic", "micah": "Mic",
    "nah": "Nah", "nahum": "Nah",
    "hab": "Hab", "habakkuk": "Hab",
    "zeph": "Zeph", "zephaniah": "Zeph",
    "hag": "Hag", "haggai": "Hag",
    "zech": "Zech", "zechariah": "Zech", "zec": "Zech",
    "mal": "Mal", "malachi": "Mal",
    "matt": "Matt", "mat": "Matt", "matthew": "Matt", "mt": "Matt",
    "mark": "Mark", "mk": "Mark", "mrk": "Mark",
    "luke": "Luke", "lk": "Luke", "luk": "Luke",
    "john": "John", "jn": "John", "jhn": "John",
    "acts": "Acts", "act": "Acts",
    "rom": "Rom", "romans": "Rom",
    "1 cor": "1Cor", "1cor": "1Cor", "i cor": "1Cor", "1 corinthians": "1Cor", "i corinthians": "1Cor",
    "2 cor": "2Cor", "2cor": "2Cor", "ii cor": "2Cor", "2 corinthians": "2Cor", "ii corinthians": "2Cor",
    "gal": "Gal", "galatians": "Gal",
    "eph": "Eph", "ephesians": "Eph",
    "phil": "Phil", "philippians": "Phil", "php": "Phil",
    "col": "Col", "colossians": "Col",
    "1 thess": "1Thess", "1thess": "1Thess", "1 thes": "1Thess", "i thess": "1Thess", "1 thessalonians": "1Thess",
    "2 thess": "2Thess", "2thess": "2Thess", "2 thes": "2Thess", "ii thess": "2Thess", "2 thessalonians": "2Thess",
    "1 tim": "1Tim", "1tim": "1Tim", "i tim": "1Tim", "1 timothy": "1Tim", "i timothy": "1Tim",
    "2 tim": "2Tim", "2tim": "2Tim", "ii tim": "2Tim", "2 timothy": "2Tim", "ii timothy": "2Tim",
    "titus": "Titus", "tit": "Titus",
    "phlm": "Phlm", "philem": "Phlm", "philemon": "Phlm",
    "heb": "Heb", "hebrews": "Heb",
    "jas": "Jas", "james": "Jas", "jam": "Jas",
    "1 pet": "1Pet", "1pet": "1Pet", "i pet": "1Pet", "1 peter": "1Pet", "i peter": "1Pet",
    "2 pet": "2Pet", "2pet": "2Pet", "ii pet": "2Pet", "2 peter": "2Pet", "ii peter": "2Pet",
    "1 john": "1John", "1john": "1John", "1 jn": "1John", "i john": "1John", "i jn": "1John",
    "2 john": "2John", "2john": "2John", "2 jn": "2John", "ii john": "2John", "ii jn": "2John",
    "3 john": "3John", "3john": "3John", "3 jn": "3John", "iii john": "3John", "iii jn": "3John",
    "jude": "Jude",
    "rev": "Rev", "revelation": "Rev", "apoc": "Rev",
    # Deuterocanon / Apocrypha
    "tob": "Tob", "tobit": "Tob", "jdt": "Jdt", "judith": "Jdt",
    "wis": "Wis", "wisd": "Wis", "wisdom": "Wis",
    "sir": "Sir", "ecclus": "Sir", "sirach": "Sir",
    "bar": "Bar", "baruch": "Bar",
    "1 macc": "1Macc", "1macc": "1Macc", "2 macc": "2Macc", "2macc": "2Macc",
}

_ROMAN_VALS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def roman_to_int(s: str) -> Optional[int]:
    s = s.strip().lower()
    if not s or not re.fullmatch(r"[ivxlc]+", s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        v = _ROMAN_VALS[ch]
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    if 1 <= total <= 150:
        return total
    return None


def _book_pattern() -> str:
    # Sort longest first so "1 Corinthians" matches before "1 Cor"
    keys = sorted(BOOK_TO_OSIS.keys(), key=lambda k: (-len(k), k))
    escaped = [re.escape(k).replace(r"\ ", r"\s+") for k in keys]
    return "(?:" + "|".join(escaped) + ")"


# Matches e.g.:
#   Rom. 8:28, Rom 8:28-30, 1 Cor. xiii. 4-7, Ps. xxiii. 1, Gen. 1:1
_CITE_RE = re.compile(
    r"(?<![A-Za-z])"
    r"(?P<book>" + _book_pattern() + r")\.?\s+"
    r"(?P<ch>(?:\d{1,3}|[ivxlcIVXLC]{1,7}))"
    r"(?:"
    r"\s*[:.,]\s*(?P<v1>\d{1,3})"
    r"(?:\s*[-–—]\s*(?P<v2>\d{1,3}))?"
    r")?"
    r"(?![A-Za-z0-9])",
    re.I,
)

_OSIS_REF_RE = re.compile(
    r"(?:Bible:)?(?P<book>[1-3]?[A-Za-z]+)\.(?P<ch>\d+)(?:\.(?P<v1>\d+))?"
    r"(?:-(?:Bible:)?(?:[1-3]?[A-Za-z]+\.)?(?P<ch2>\d+)\.(?P<v2>\d+)|-(?P<v2only>\d+))?"
)

_CANONICAL_OSIS_BOOKS = frozenset(BOOK_TO_OSIS.values())


def normalize_osis_attr(raw: str) -> List[str]:
    """Normalize a ThML osisRef attribute (possibly space-separated) to canonical OSIS refs."""
    out: List[str] = []
    if not raw:
        return out
    for tok in raw.strip().split():
        m = _OSIS_REF_RE.fullmatch(tok.strip())
        if not m:
            continue
        raw_book = m.group("book")
        book = raw_book if raw_book in _CANONICAL_OSIS_BOOKS else BOOK_TO_OSIS.get(raw_book.lower())
        if not book:
            continue
        ch = int(m.group("ch"))
        v1 = m.group("v1")
        ch2 = m.group("ch2")
        v2 = m.group("v2")
        v2only = m.group("v2only")
        if not (1 <= ch <= 150):
            continue
        if v1 is None:
            ref = f"{book}.{ch}"
        else:
            start = f"{book}.{ch}.{int(v1)}"
            if ch2 and v2:
                ref = f"{start}-{book}.{int(ch2)}.{int(v2)}"
            elif v2only:
                ref = f"{start}-{book}.{ch}.{int(v2only)}"
            else:
                ref = start
        if ref not in out:
            out.append(ref)
    return out


def extract_scripture_refs(text: str, extra_osis: Optional[List[str]] = None) -> List[str]:
    """Extract deduplicated canonical OSIS Scripture references from plain text + optional XML refs."""
    seen: List[str] = []
    seen_set = set()

    def add(ref: str) -> None:
        if ref not in seen_set:
            seen_set.add(ref)
            seen.append(ref)

    if extra_osis:
        for raw in extra_osis:
            for r in normalize_osis_attr(raw):
                add(r)

    if not text:
        return seen

    for m in _CITE_RE.finditer(text):
        matched_book = m.group("book")
        # Require uppercase or leading numeral to avoid matching common lowercase words ("is 1", "job 2", "mark 3")
        if not (matched_book[0].isupper() or matched_book[0].isdigit()):
            continue
        raw_book = re.sub(r"\s+", " ", matched_book.lower()).strip()
        # Avoid false positives on bare words like "Is 1" or "Am 2" or "Pr 1" without verse
        if raw_book in ("is", "am", "pr", "gn", "lv", "nm", "dt", "ru", "mt", "mk", "lk", "jn") and m.group("v1") is None:
            continue
        book = BOOK_TO_OSIS.get(raw_book)
        if not book:
            continue
        ch_raw = m.group("ch")
        if ch_raw.isdigit():
            ch = int(ch_raw)
        else:
            # Require verse for Roman numeral chapter so e.g. "John I" (pope) doesn't false-match
            if m.group("v1") is None:
                continue
            ch = roman_to_int(ch_raw) or 0
        if not (1 <= ch <= 150):
            continue
        v1 = m.group("v1")
        v2 = m.group("v2")
        if v1 is None:
            # Only accept bare book+chapter for unambiguous capitalized abbreviations/names
            if raw_book in ("job", "acts", "song", "wisdom", "mark", "john", "luke", "james", "jude", "ruth", "kings", "chronicles"):
                continue
            add(f"{book}.{ch}")
        else:
            iv1 = int(v1)
            if not (1 <= iv1 <= 176):
                continue
            if v2 is not None:
                iv2 = int(v2)
                if iv1 <= iv2 <= 176:
                    add(f"{book}.{ch}.{iv1}-{book}.{ch}.{iv2}")
                else:
                    add(f"{book}.{ch}.{iv1}")
            else:
                add(f"{book}.{ch}.{iv1}")

    return seen
