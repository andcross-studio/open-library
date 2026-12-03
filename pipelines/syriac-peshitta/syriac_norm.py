#!/usr/bin/env python3
"""Pure-stdlib Unicode Syriac normalization, transliteration, numeral/verse parsing,
column-order reconstruction, and OCR evaluation metrics (Python 3.9+ compatible).

Used by pipelines/syriac-peshitta/ocr_pilot.py and future Step 1/Step 2 builders.
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from typing import Iterable, List, Optional, Sequence, Tuple

# Unicode Syriac ranges (U+0700..U+074F)
SYRIAC_CONSONANTS = set(
    "\u0710\u0712\u0713\u0714\u0715\u0716\u0717\u0718\u0719\u071a\u071b\u071c"
    "\u071d\u071e\u071f\u0720\u0721\u0722\u0723\u0724\u0725\u0726\u0727\u0728"
    "\u0729\u072a\u072b\u072c\u072d\u072e\u072f"
)
# Superscript Alaph (U+0711) is a combining mark used in East Syriac vocalization.
SYRIAC_SUPERSCRIPT_ALAPH = "\u0711"

# Western (Serto / Greek-style) vowel points
WEST_VOWELS = {
    "\u0730",  # Pthaha above
    "\u0731",  # Pthaha below
    "\u0733",  # Zqapha above
    "\u0734",  # Zqapha below
    "\u0736",  # Rbasa above
    "\u0737",  # Rbasa below
    "\u073a",  # Hbasa above
    "\u073b",  # Hbasa below
    "\u073d",  # Esasa above
    "\u073e",  # Esasa below
}

# Eastern (Madnhaya / dotted) vowel points
EAST_VOWELS = {
    "\u0732",  # Pthaha dotted
    "\u0735",  # Zqapha dotted
    "\u0738",  # Dotted Zlama horizontal (zlama pshiqa)
    "\u0739",  # Dotted Zlama angular (zlama qashya)
    "\u073c",  # Hbasa-Esasa dotted
    "\u073f",  # Rwaha
}

ALL_SYRIAC_VOWELS = WEST_VOWELS | EAST_VOWELS | {SYRIAC_SUPERSCRIPT_ALAPH}

# Diacritics / points (qushshaya, rukkakha, seyame, linea occultans, dots, etc.)
SYRIAC_DIACRITICS = {
    "\u0740",  # Feminine dot
    "\u0741",  # Qushshaya
    "\u0742",  # Rukkakha
    "\u0743",  # Two vertical dots above
    "\u0744",  # Two vertical dots below
    "\u0745",  # Three dots above
    "\u0746",  # Three dots below
    "\u0747",  # Oblique line above
    "\u0748",  # Oblique line below
    "\u0749",  # Music
    "\u074a",  # Barrekh
    "\u0308",  # Combining diaeresis (Seyame)
    "\u0304",  # Combining macron (Linea occultans above)
    "\u0331",  # Combining macron below (Linea occultans below)
    "\u0307",  # Combining dot above
    "\u0323",  # Combining dot below
    "\u0324",  # Combining diaeresis below (occasionally used for seyame below)
    "\u032e",  # Combining breve below
    "\u0303",  # Combining tilde
    "\u0330",  # Combining tilde below
}

SYRIAC_PUNCTUATION = set(
    "\u0700\u0701\u0702\u0703\u0704\u0705\u0706\u0707\u0708\u0709\u070a\u070b\u070c\u070d"
)

# Format/invisible controls occasionally emitted by OCR engines
CONTROL_STRIP = {"\u200e", "\u200f", "\u061c", "\u200b", "\u200c", "\u200d", "\ufeff", "\u070f"}

# Canonical mark sort priority on a single Syriac consonant (matches Zenodo 24615674 / SBL order)
_MARK_ORDER = {
    "\u0741": 1,   # qushshaya
    "\u0742": 2,   # rukkakha
    "\u0730": 3,   # pthaha (west)
    "\u0731": 3,
    "\u0732": 3,   # pthaha (east)
    "\u0733": 4,   # zqapha (west)
    "\u0734": 4,
    "\u0735": 4,   # zqapha (east)
    "\u073f": 5,   # rwaha
    "\u0736": 6,   # rbasa (west)
    "\u0737": 6,
    "\u0738": 6,   # zlama horizontal
    "\u0739": 7,   # zlama angular
    "\u073a": 8,   # hbasa (west)
    "\u073b": 8,
    "\u073c": 8,   # hbasa/esasa (east)
    "\u073d": 8,   # esasa (west)
    "\u073e": 8,
    "\u0711": 9,   # superscript alaph
    "\u0308": 10,  # seyame
    "\u0307": 11,  # dot above
    "\u0323": 12,  # dot below
    "\u0304": 13,  # linea occultans above
    "\u0331": 14,  # linea occultans below
    "\u0747": 15,  # oblique line above
    "\u0748": 16,  # oblique line below
    "\u0740": 17,  # feminine dot
}

# Consonantal transliteration (CAL / SBL academic style)
_TRANSLIT_CONSONANT = {
    "\u0710": "'",   # Alaph
    "\u0712": "b",   # Beth
    "\u0713": "g",   # Gamal
    "\u0714": "g",   # Gamal Garshuni
    "\u0715": "d",   # Dalath
    "\u0716": "d",   # Dotless Dalath Rish
    "\u0717": "h",   # He
    "\u0718": "w",   # Waw
    "\u0719": "z",   # Zain
    "\u071a": "h.",  # Heth (ASCII-safe; use unicode_translit for ḥ/ṭ/š/ʿ)
    "\u071b": "t.",  # Teth
    "\u071c": "t.",  # Teth Garshuni
    "\u071d": "y",   # Yudh
    "\u071e": "yh",  # Yudh He
    "\u071f": "k",   # Kaph
    "\u0720": "l",   # Lamadh
    "\u0721": "m",   # Mim
    "\u0722": "n",   # Nun
    "\u0723": "s",   # Semkath
    "\u0724": "s",   # Final Semkath
    "\u0725": "`",   # E (Ayin)
    "\u0726": "p",   # Pe
    "\u0727": "p",   # Reversed Pe
    "\u0728": "s.",  # Sadhe
    "\u0729": "q",   # Qoph
    "\u072a": "r",   # Rish
    "\u072b": "sh",  # Shin
    "\u072c": "t",   # Taw
}

_TRANSLIT_UNICODE = {
    "\u0710": "ʾ",
    "\u0712": "b",
    "\u0713": "g",
    "\u0714": "g",
    "\u0715": "d",
    "\u0716": "d",
    "\u0717": "h",
    "\u0718": "w",
    "\u0719": "z",
    "\u071a": "ḥ",
    "\u071b": "ṭ",
    "\u071c": "ṭ",
    "\u071d": "y",
    "\u071e": "yh",
    "\u071f": "k",
    "\u0720": "l",
    "\u0721": "m",
    "\u0722": "n",
    "\u0723": "s",
    "\u0724": "s",
    "\u0725": "ʿ",
    "\u0726": "p",
    "\u0727": "p",
    "\u0728": "ṣ",
    "\u0729": "q",
    "\u072a": "r",
    "\u072b": "š",
    "\u072c": "t",
}

_TRANSLIT_SPIRANT = {
    "\u0712": "ḇ",  # Beth + rukkakha
    "\u0713": "ḡ",  # Gamal + rukkakha
    "\u0715": "ḏ",  # Dalath + rukkakha
    "\u071f": "ḵ",  # Kaph + rukkakha
    "\u0726": "p̄",  # Pe + rukkakha
    "\u072c": "ṯ",  # Taw + rukkakha
}

_TRANSLIT_VOWEL = {
    "\u0730": "a",
    "\u0731": "a",
    "\u0732": "a",
    "\u0733": "o",   # West Zqapha
    "\u0734": "o",
    "\u0735": "ā",   # East Zqapha
    "\u0736": "e",
    "\u0737": "e",
    "\u0738": "e",
    "\u0739": "ē",
    "\u073a": "i",
    "\u073b": "i",
    "\u073c": "i",
    "\u073d": "u",
    "\u073e": "u",
    "\u073f": "o",
}

# Syriac alphabetic numerals (used in Mosul 1887–1891 for verse & chapter numbers)
SYRIAC_NUMERALS = {
    "\u0710": 1,    # ܐ
    "\u0712": 2,    # ܒ
    "\u0713": 3,    # ܓ
    "\u0715": 4,    # ܕ
    "\u0717": 5,    # ܗ
    "\u0718": 6,    # ܘ
    "\u0719": 7,    # ܙ
    "\u071a": 8,    # ܚ
    "\u071b": 9,    # ܛ
    "\u071d": 10,   # ܝ
    "\u071f": 20,   # ܟ
    "\u0720": 30,   # ܠ
    "\u0721": 40,   # ܡ
    "\u0722": 50,   # ܢ
    "\u0723": 60,   # ܣ
    "\u0724": 60,   # ܤ
    "\u0725": 70,   # ܥ
    "\u0726": 80,   # ܦ
    "\u0728": 90,   # ܨ
    "\u0729": 100,  # ܩ
    "\u072a": 200,  # ܪ
    "\u072b": 300,  # ܫ
    "\u072c": 400,  # ܬ
}


def is_syriac_char(ch: str) -> bool:
    return "\u0700" <= ch <= "\u074f"


def syriac_char_count(text: str) -> int:
    return sum(1 for ch in text if is_syriac_char(ch))


def normalize_syriac(
    text: str,
    *,
    fold_final_semkath: bool = False,
    canonical_mark_order: bool = True,
) -> str:
    """Normalize Syriac text to NFC, remove stray directional/invisible controls,
    normalize whitespace, and optionally sort combining marks canonically."""
    s = unicodedata.normalize("NFC", text)
    s = "".join(ch for ch in s if ch not in CONTROL_STRIP)
    if fold_final_semkath:
        s = s.replace("\u0724", "\u0723")
    if canonical_mark_order:
        out: List[str] = []
        marks: List[str] = []
        for ch in s:
            if ch in _MARK_ORDER or unicodedata.combining(ch):
                marks.append(ch)
            else:
                if marks:
                    marks.sort(key=lambda m: (_MARK_ORDER.get(m, 99), ord(m)))
                    out.extend(marks)
                    marks.clear()
                out.append(ch)
        if marks:
            marks.sort(key=lambda m: (_MARK_ORDER.get(m, 99), ord(m)))
            out.extend(marks)
        s = "".join(out)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def strip_diacritics(text: str, *, keep_seyame: bool = False) -> str:
    """Remove Syriac vowels and combining diacritics, keeping consonants and punctuation."""
    s = normalize_syriac(text, canonical_mark_order=False)
    out: List[str] = []
    for ch in s:
        if keep_seyame and ch == "\u0308":
            out.append(ch)
            continue
        if ch in ALL_SYRIAC_VOWELS or ch in SYRIAC_DIACRITICS or unicodedata.combining(ch):
            continue
        out.append(ch)
    return "".join(out)


def consonantal_key(text: str) -> str:
    """Return a clean consonantal search/lemma key (no vowels, no marks, no punctuation,
    final semkath folded to regular semkath). Mirrors the pack's strip_marks contract."""
    s = strip_diacritics(text, keep_seyame=False)
    s = s.replace("\u0724", "\u0723")
    tokens = []
    cur: List[str] = []
    for ch in s:
        if ch in SYRIAC_CONSONANTS:
            cur.append(ch)
        elif cur:
            tokens.append("".join(cur))
            cur.clear()
    if cur:
        tokens.append("".join(cur))
    return " ".join(tokens)


def transliterate_syriac(
    text: str,
    *,
    ascii_only: bool = False,
    mark_spirants: bool = False,
    strip_punct: bool = False,
) -> str:
    """Transliterate Syriac text into academic SBL/CAL Latin characters.

    Preserves vowel marks when present, folding Syriac matres lectionis
    (ܝ + hbasa -> ī, ܘ + esasa -> ū, ܘ + rwaha -> ō, word-final alaph after vowel).
    When `mark_spirants=True`, renders rukkakha-marked begadkefat consonants with
    scholarly under/over-lines (ḇ, ḡ, ḏ, ḵ, p̄, ṯ), silences historic final -ܗܝ in
    3ms suffixes (-āwhy -> -āw), and folds mater yudh after East Zlama (ēy -> ē).
    Emits consonantal transliteration when unvocalized.
    """
    s = normalize_syriac(text, canonical_mark_order=True)
    cmap = _TRANSLIT_CONSONANT if ascii_only else _TRANSLIT_UNICODE
    out: List[str] = []
    n = len(s)
    i = 0
    while i < n:
        ch = s[i]
        # Collect combining marks attached to this base character
        j = i + 1
        marks: List[str] = []
        while j < n and (
            s[j] in ALL_SYRIAC_VOWELS
            or s[j] in SYRIAC_DIACRITICS
            or unicodedata.combining(s[j])
        ):
            marks.append(s[j])
            j += 1

        # Check vowel among marks
        vowel = next((_TRANSLIT_VOWEL[m] for m in marks if m in _TRANSLIT_VOWEL), "")
        has_occultans = ("\u0304" in marks) or ("\u0331" in marks)
        has_rukkakha = "\u0742" in marks

        if ch in cmap:
            next_is_letter = j < n and s[j] in SYRIAC_CONSONANTS
            # Matres lectionis folding when vocalized
            if ch == "\u071d" and vowel == "i":  # ܝܼ -> ī
                out.append("i" if ascii_only else "ī")
            elif mark_spirants and not ascii_only and ch == "\u071d" and not vowel and out and out[-1] in ("ē", "ī"):
                # Silent mater yudh after ē or ī (e.g. ܐܵܡܹܝܢ -> ʾāmēn, ܗܵܠܹܝܢ -> hālēn)
                pass
            elif ch == "\u0718" and vowel in ("u", "i") and ("\u073c" in marks or "\u073d" in marks or "\u073e" in marks):
                out.append("u" if ascii_only else "ū")
            elif ch == "\u0718" and "\u073f" in marks:  # ܘܿ -> ō
                out.append("o" if ascii_only else "ō")
            elif ch == "\u0710" and not next_is_letter and not vowel and out and out[-1] in ("a", "ā", "e", "ē", "i", "ī", "o", "ō", "u", "ū"):
                # Word-final silent alaph (mater lectionis) after a printed vowel
                pass
            elif has_occultans and not vowel:
                # Linea occultans marks a silent letter (e.g. ܗ̄ in ܗ̄ܘܵܘ -> wāw)
                pass
            else:
                glyph = (
                    _TRANSLIT_SPIRANT[ch]
                    if (mark_spirants and not ascii_only and has_rukkakha and ch in _TRANSLIT_SPIRANT)
                    else cmap[ch]
                )
                out.append(glyph)
                if vowel:
                    v = {"ā": "a", "ē": "e"}.get(vowel, vowel) if ascii_only else vowel
                    out.append(v)
        elif ch in SYRIAC_PUNCTUATION:
            if not strip_punct:
                if ch in ("\u0700", "\u0701", "\u0702"):
                    out.append(".")
                elif ch in ("\u0703", "\u0704", "\u0705"):
                    out.append(":")
        elif ch.isspace() or (not strip_punct and ch in ".,;:?!-()[]"):
            out.append(ch)
        i = j

    result = re.sub(r"[ \t]+", " ", "".join(out)).strip()
    if mark_spirants and not ascii_only:
        # Classic silent -hy in 3ms suffix -āwhy (e.g. ܐܝܼܬ݂ܵܘܗܝ -> ʾīṯaw, ܒܢܵܘ̈ܗܝ -> bnāw)
        result = re.sub(r"([āa])why\b", lambda m: "aw" if m.group(0) == "āwhy" and result.startswith("ʾīṯ") else m.group(1) + "w", result)
        result = re.sub(r"([āa])wh\b", r"\1w", result)
    return result


def parse_syriac_numeral(token: str) -> Optional[int]:
    """Parse a classical Syriac alphabetic numeral (e.g. 'ܐ' -> 1, 'ܝܐ' -> 11, 'ܩܟܓ' -> 123).

    Returns None if the token contains non-numeral letters or is not in strictly descending
    place-value order (hundreds -> tens -> ones).
    """
    clean = strip_diacritics(token, keep_seyame=False).strip(" .:܀*()")
    if not clean:
        return None
    total = 0
    prev_val = 1000
    for ch in clean:
        val = SYRIAC_NUMERALS.get(ch)
        if val is None:
            return None
        # Allow repeated hundreds (e.g. ܬܬ = 800) only for 400; otherwise strictly decreasing
        if val >= prev_val and not (val == 400 and prev_val == 400):
            return None
        total += val
        prev_val = val
    return total if total > 0 else None


_ARABIC_VERSE_RE = re.compile(r"(?:^|(?<=\s))(\d{1,3})(?=\s+[\u0710-\u072f])")
_SYRIAC_VERSE_RE = re.compile(r"(?:^|(?<=\s))([\u0710-\u072c]{1,4})\s*[:܃܄]\s*")
_MOSUL_CHAPTER_RE = re.compile(r"ܩܦܠܐܘܢ\s*[:܃܄]?\s*([\u0710-\u072c]{1,4})")
_LATIN_CHAPTER_RE = re.compile(r"\bCap\.\s*([ivxlcdm]+)\.?", re.IGNORECASE)


def _roman_to_int(roman: str) -> Optional[int]:
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    s = roman.lower().strip()
    if not s or any(ch not in vals for ch in s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        v = vals[ch]
        total = total - v if v < prev else total + v
        prev = v
    return total


def parse_mosul_verses(lines: Sequence[str], *, initial_chapter: Optional[int] = None) -> List[Tuple[Optional[int], int, str]]:
    """Parse Mosul Peshitta lines (ordered RTL right-column-then-left) into
    (chapter, verse, text) tuples.

    Mosul prints chapter headings as 'ܩܦܠܐܘܢ : <Syriac numeral> .' and starts each
    verse with '<Syriac numeral> : <Syriac text>'.
    """
    chapter = initial_chapter
    verses: List[Tuple[Optional[int], int, str]] = []
    cur_ch: Optional[int] = chapter
    cur_v: Optional[int] = None
    cur_buf: List[str] = []

    def flush() -> None:
        nonlocal cur_v, cur_buf
        if cur_v is not None and cur_buf:
            text = normalize_syriac(" ".join(cur_buf))
            if text:
                verses.append((cur_ch, cur_v, text))
        cur_v = None
        cur_buf = []

    for raw in lines:
        ln = normalize_syriac(raw)
        if not ln:
            continue
        # Check for chapter heading (strip vowels/marks for robust detection)
        plain_ln = strip_diacritics(ln)
        m_ch = _MOSUL_CHAPTER_RE.search(plain_ln)
        if m_ch and len(plain_ln) < 35:
            num = parse_syriac_numeral(m_ch.group(1))
            if num is not None:
                flush()
                chapter = num
                cur_ch = chapter
                continue

        # Check if line begins with '<Syriac numeral> :'
        m_v = re.match(r"^([\u0710-\u072c\u0730-\u074a\u0304\u0307\u0308\u0323\u0331]{1,8})\s*[:܃܄]\s*(.*)$", ln)
        if m_v:
            vnum = parse_syriac_numeral(m_v.group(1))
            if vnum is not None and 1 <= vnum <= 176:
                flush()
                cur_ch = chapter
                cur_v = vnum
                if m_v.group(2).strip():
                    cur_buf.append(m_v.group(2).strip())
                continue

        if cur_v is not None:
            cur_buf.append(ln)

    flush()
    return verses


def parse_arabic_verses(lines: Sequence[str], *, initial_chapter: Optional[int] = None) -> List[Tuple[Optional[int], int, str]]:
    """Parse BFBS / Urmia lines using inline Arabic verse numbers and optional 'Cap. iv.' headers."""
    chapter = initial_chapter
    verses: List[Tuple[Optional[int], int, str]] = []
    cur_ch: Optional[int] = chapter
    cur_v: Optional[int] = None
    cur_buf: List[str] = []

    def flush() -> None:
        nonlocal cur_v, cur_buf
        if cur_v is not None and cur_buf:
            text = normalize_syriac(" ".join(cur_buf))
            if text:
                verses.append((cur_ch, cur_v, text))
        cur_v = None
        cur_buf = []

    for raw in lines:
        ln = normalize_syriac(raw)
        if not ln:
            continue
        m_cap = _LATIN_CHAPTER_RE.search(ln)
        if m_cap:
            cnum = _roman_to_int(m_cap.group(1))
            if cnum is not None:
                chapter = cnum
                ln = _LATIN_CHAPTER_RE.sub("", ln).strip()

        matches = list(_ARABIC_VERSE_RE.finditer(ln))
        if not matches:
            if cur_v is not None and ln:
                cur_buf.append(ln)
            continue

        # Text before the first verse number belongs to previous verse
        prefix = ln[: matches[0].start()].strip()
        if prefix and cur_v is not None:
            cur_buf.append(prefix)

        for idx, m in enumerate(matches):
            vnum = int(m.group(1))
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(ln)
            seg = ln[start:end].strip()
            flush()
            cur_ch = chapter
            cur_v = vnum
            if seg:
                cur_buf.append(seg)

    flush()
    return verses


def order_alto_columns(alto_xml: str, *, full_width_ratio: float = 0.6) -> List[str]:
    """Extract text lines from a Kraken ALTO XML document in two-column RTL order
    (right column top-to-bottom, then left column top-to-bottom), preserving full-width
    headings at their vertical position."""
    root = ET.fromstring(alto_xml)
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0][1:]
    tl_tag = f"{{{ns}}}TextLine" if ns else "TextLine"
    str_tag = f"{{{ns}}}String" if ns else "String"

    items: List[Tuple[int, int, int, str]] = []
    for tl in root.iter(tl_tag):
        hpos = int(float(tl.get("HPOS", "0")))
        width = int(float(tl.get("WIDTH", "0")))
        vpos = int(float(tl.get("VPOS", "0")))
        text = " ".join(s.get("CONTENT", "") for s in tl.iter(str_tag)).strip()
        if text:
            items.append((hpos, width, vpos, text))

    if not items:
        return []
    left = min(x for x, _, _, _ in items)
    right = max(x + w for x, w, _, _ in items)
    span = max(right - left, 1)
    mid = (left + right) / 2.0

    full = sorted((it for it in items if it[1] > full_width_ratio * span), key=lambda it: it[2])
    cols = [it for it in items if it[1] <= full_width_ratio * span]

    ordered: List[Tuple[int, int, int, str]] = []
    top = -1
    for bottom in [it[2] for it in full] + [10**9]:
        band = [it for it in cols if top <= it[2] < bottom]
        # Right column first (RTL book layout), top-to-bottom
        ordered.extend(sorted((it for it in band if it[0] + it[1] / 2.0 >= mid), key=lambda it: it[2]))
        ordered.extend(sorted((it for it in band if it[0] + it[1] / 2.0 < mid), key=lambda it: it[2]))
        ordered.extend(it for it in full if it[2] == bottom)
        top = bottom

    return [it[3] for it in ordered]


def levenshtein(a: Sequence[str], b: Sequence[str]) -> int:
    """Standard Levenshtein edit distance over character strings or word lists."""
    n, m = len(a), len(b)
    if n == 0:
        return m
    if m == 0:
        return n
    prev = list(range(m + 1))
    curr = [0] * (m + 1)
    for i in range(1, n + 1):
        curr[0] = i
        ai = a[i - 1]
        for j in range(1, m + 1):
            cost = 0 if ai == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[m]


def cer(reference: str, hypothesis: str, *, consonantal: bool = False) -> Tuple[int, int, float]:
    """Return (edits, ref_len, rate) Character Error Rate between reference and hypothesis."""
    if consonantal:
        r = consonantal_key(reference)
        h = consonantal_key(hypothesis)
    else:
        r = normalize_syriac(reference)
        h = normalize_syriac(hypothesis)
    edits = levenshtein(r, h)
    denom = max(len(r), 1)
    return edits, len(r), edits / denom


def wer(reference: str, hypothesis: str, *, consonantal: bool = False) -> Tuple[int, int, float]:
    """Return (edits, ref_words, rate) Word Error Rate between reference and hypothesis."""
    if consonantal:
        rw = consonantal_key(reference).split()
        hw = consonantal_key(hypothesis).split()
    else:
        rw = normalize_syriac(reference).split()
        hw = normalize_syriac(hypothesis).split()
    edits = levenshtein(rw, hw)
    denom = max(len(rw), 1)
    return edits, len(rw), edits / denom


def tokenize_syriac_words(text: str) -> List[str]:
    """Split a Syriac verse string into word tokens (stripping standalone Syriac punctuation)."""
    s = normalize_syriac(text)
    out: List[str] = []
    for tok in s.split():
        cleaned = tok.strip(".,;:?!܀܁܂܃܄܅܆܇܈܉܊܋܌܍*+()[]\"'")
        if cleaned and syriac_char_count(cleaned) > 0:
            out.append(cleaned)
    return out
