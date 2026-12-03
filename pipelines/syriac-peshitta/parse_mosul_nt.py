#!/usr/bin/env python3
"""Deterministic parser, normalizer, and GNT cross-check auditor for Mosul 1891 Vol. 3 NT
Kraken OCR checkpoints (`ocr-out/mosul-vol3-nt/pages/pNNNN.json`).

Segments the 426 Scripture pages of Mosul 1891 Vol. 3 NT (`bibliasacrajuxta03unse.pdf`,
PDF pages 13..438) into clean NFC Unicode Syriac verses (`Matt.1.1` .. `Rev.22.21`) and emits:
  - `data/scripture/peshitta-nt-mosul1891.tsv` (`osis\\ttext\\tpdf_page`)
  - `<out_dir>/parse_report.json` (book/chapter/verse counts, repaired numerals, anomalies, GNT diff)

Pure Python 3.9+ stdlib (plus `pipelines/syriac-peshitta/syriac_norm.py`).

Usage:
    SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \\
      python3 -I pipelines/syriac-peshitta/parse_mosul_nt.py \\
      --out data/scripture/peshitta-nt-mosul1891.tsv
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402

# All 27 NT books in exact Mosul 1891 Vol. 3 printed order (verified against TOC pp. 439-440).
MOSUL_NT_BOOKS: Tuple[str, ...] = (
    "Matt",
    "Mark",
    "Luke",
    "John",
    "Acts",
    "Rom",
    "1Cor",
    "2Cor",
    "Gal",
    "Eph",
    "Phil",
    "Col",
    "1Thess",
    "2Thess",
    "1Tim",
    "2Tim",
    "Titus",
    "Phlm",
    "Heb",
    "Jas",
    "1Pet",
    "2Pet",
    "1John",
    "2John",
    "3John",
    "Jude",
    "Rev",
)

# Verified PDF page ranges (1-based, inclusive) for all 27 NT books in Mosul 1891 Vol. 3
# (`bibliasacrajuxta03unse.pdf`, skipping section half-title leaves p64, p98, p155, p199, p256, p386).
MOSUL_VOL3_BOOK_RANGES: Tuple[Tuple[str, int, int], ...] = (
    ("Matt", 13, 63),
    ("Mark", 65, 97),
    ("Luke", 99, 154),
    ("John", 156, 198),
    ("Acts", 200, 255),
    ("Rom", 257, 278),
    ("1Cor", 279, 300),
    ("2Cor", 301, 315),
    ("Gal", 316, 323),
    ("Eph", 324, 331),
    ("Phil", 332, 337),
    ("Col", 338, 343),
    ("1Thess", 344, 348),
    ("2Thess", 349, 351),
    ("1Tim", 352, 358),
    ("2Tim", 359, 363),
    ("Titus", 364, 366),
    ("Phlm", 367, 368),
    ("Heb", 369, 385),
    ("Jas", 387, 392),
    ("1Pet", 393, 399),
    ("2Pet", 400, 403),
    ("1John", 404, 409),
    ("2John", 410, 410),
    ("3John", 411, 411),
    ("Jude", 412, 413),
    ("Rev", 414, 438),
)

SINGLE_CHAPTER_BOOKS = {"Phlm", "2John", "3John", "Jude"}

# Expected chapter counts per NT book (used for sanity verification and chapter-heading repair).
EXPECTED_CHAPTERS: Dict[str, int] = {
    "Matt": 28, "Mark": 16, "Luke": 24, "John": 21, "Acts": 28,
    "Rom": 16, "1Cor": 16, "2Cor": 13, "Gal": 6, "Eph": 6, "Phil": 4, "Col": 4,
    "1Thess": 5, "2Thess": 3, "1Tim": 6, "2Tim": 4, "Titus": 3, "Phlm": 1,
    "Heb": 13, "Jas": 5, "1Pet": 5, "2Pet": 3, "1John": 5, "2John": 1,
    "3John": 1, "Jude": 1, "Rev": 22,
}

# Bold Estrangela chapter heading stems anchored at start of a short standalone line (`<= 24` plain chars).
# Anchoring at `^` prevents matching ordinary verse words like `ܢܦܠܘܢ` ("they shall fall").
_CHAPTER_STEM_RE = re.compile(r"^[:.\s]*(?:[ܩܒܢ]?[ܦܟ][ܠܓX]?(?:ܐܘ|ܝܘ|ܐ)ܢ|ܩܦܠܘܢ|[ܩܒܢ]?ܦܠܐܘ|ܠܐܘܢ)")
_CHAPTER_NUM_RE = re.compile(
    r"^[:.\s]*(?:[ܩܒܢ]?[ܦܟ][ܠܓX]?(?:ܐܘ|ܝܘ|ܐ)ܢ|ܩܦܠܘܢ|[ܩܒܢ]?ܦܠܐܘ|ܠܐܘܢ)\s*[:܃܄.\-]?\s*([\u0710-\u072c]{1,4})"
)

# Line beginning with `<Syriac token> : <rest>` (allowing up to 1 stray OCR digit/Arabic glyph inside numeral).
_VERSE_COLON_RE = re.compile(
    r"^([\u0710-\u072c\u0730-\u074a\u0304\u0307\u0308\u0323\u03310-9\u0600-\u06FF]{1,10})\s*[:܃܄]\s*(.*)$"
)
# Secondary: `<Syriac token> . <rest>` (when Kraken reads `:` as `.`).
_VERSE_DOT_RE = re.compile(
    r"^([\u0710-\u072c\u0730-\u074a\u0304\u0307\u0308\u0323\u0331]{1,10})\s*[.]\s+(.*)$"
)
# Tertiary: `<Syriac token> <rest>` (when Kraken dropped `:` after a vowelless numeral).
_VERSE_SPACE_RE = re.compile(
    r"^([\u0710-\u072c]{1,4})\s+([\u0710-\u072c].*)$"
)
# Missing numeral before colon (`: <Syriac text>` when an edge numeral was clipped/dropped).
_BARE_COLON_RE = re.compile(r"^[:܃܄]\s+([\u0710-\u072c].*)$")

# Colophon / book-ending boxes (e.g. `ܫܠܡ`, `ܫܠܡܬ`, `ܫܠܡ ܐܘܢܓܠܝܘܢ ...`).
_COLOPHON_RE = re.compile(r"^ܫܠܡ(?:ܬ)?(?:\s|$|[.:܀])")

# Running header patterns (defense-in-depth if any full_page checkpoint included the top strip).
_RUNNING_HDR_RE = re.compile(r"(?:ܟܪܘܙܘܬܐ\s+ܕ|ܦܪܟܣܝܣ|ܐܓܪܬܐ\s+ܕ|ܓܠܝܢܐ).*?(?:ܩܦܠܐܘܢ|ܦܠܐܘܢ)")

# Single-character OCR confusions common in East Syriac numerals (e.g. 1-dot ܕ/ܪ, ܛ/ܠ, ܝ/ܚ).
_CONFUSABLE_CHARS: Dict[str, str] = {
    "ܕ": "ܪܟܒܙ",
    "ܪ": "ܕܙܘ",
    "ܛ": "ܠܟ",
    "ܠ": "ܛܢ",
    "ܝ": "ܚܢܘܙ",
    "ܚ": "ܝܗܬ",
    "ܒ": "ܟܕ",
    "ܟ": "ܒܕܛ",
    "ܗ": "ܚܬ",
    "ܘ": "ܙܝܪܣ",
    "ܙ": "ܘܪܝܕܦ",
    "ܢ": "ܝܠ",
    "ܥ": "ܟܦܣ",
    "ܦ": "ܟܥܙ",
    "ܨ": "ܥ",
    "ܩ": "ܣܡ",
    "ܣ": "ܡܩܤܥܘ",
    "ܤ": "ܣ",
    "ܡ": "ܣܩ",
    "ܐ": "ܠ",
    "ܓ": "ܥ",
    "ܬ": "ܚܗ",
}

# Allowed characters inside cleaned Syriac verse text.
_ALLOWED_PUNCT = set(" .,:;?!-()[]\"'܀܁܂܃܄܅܆܇܈܉܊܋܌܍")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,:;?!܀܁܂܃܄])")
_STRAY_NON_SYRIAC_RE = re.compile(r"[A-Za-z0-9\u0400-\u04FF\u0600-\u06FF]+")


def int_to_syriac_numeral(n: int) -> str:
    """Convert 1..499 to its standard Syriac alphabetic numeral string."""
    if n <= 0 or n >= 1000:
        return ""
    hundreds = [(400, "ܬ"), (300, "ܫ"), (200, "ܪ"), (100, "ܩ")]
    tens = [(90, "ܨ"), (80, "ܦ"), (70, "ܥ"), (60, "ܣ"), (50, "ܢ"), (40, "ܡ"), (30, "ܠ"), (20, "ܟ"), (10, "ܝ")]
    ones = [(9, "ܛ"), (8, "ܚ"), (7, "ܙ"), (6, "ܘ"), (5, "ܗ"), (4, "ܕ"), (3, "ܓ"), (2, "ܒ"), (1, "ܐ")]
    out: List[str] = []
    rem = n
    for table in (hundreds, tens, ones):
        for val, ch in table:
            while rem >= val:
                out.append(ch)
                rem -= val
                if val < 400:
                    break
    return "".join(out)


def is_confusable_numeral(raw_token: str, expected_v: int) -> bool:
    """Return True if `raw_token` (stripped of diacritics) is a plausible 1-edit OCR
    confusion of `int_to_syriac_numeral(expected_v)` (including doubled single glyphs like `ܟܟ` for `ܟ`,
    or 1 stray non-Syriac OCR glyph like `ܝ9` for `ܝܙ` or `ܡܕو` for `ܡܙ`)."""
    got_raw = sn.strip_diacritics(raw_token, keep_seyame=False).strip(" .:܀*()")
    got = _STRAY_NON_SYRIAC_RE.sub("", got_raw)
    exp = int_to_syriac_numeral(expected_v)
    if not got or not exp:
        return False
    if got == exp:
        return True
    # Doubled single glyph (e.g. `ܟܟ` for `ܟ` = 20)
    if len(exp) == 1 and got == exp * 2:
        return True
    # Missing or extra 1 glyph when expected has 2+ glyphs (e.g. `ܝ` from `ܝ9` for `ܝܙ` = 17)
    if abs(len(got) - len(exp)) == 1 and (got in exp or exp in got):
        return True
    if len(got) == len(exp):
        diffs = [(a, b) for a, b in zip(got, exp) if a != b]
        if len(diffs) == 1:
            a, b = diffs[0]
            if a in _CONFUSABLE_CHARS.get(b, "") or b in _CONFUSABLE_CHARS.get(a, ""):
                return True
    return False


def clean_verse_text(text: str) -> Tuple[str, List[str]]:
    """Normalize Syriac verse text (NFC, canonical mark order, clean punctuation spacing)
    and strip any stray non-Syriac OCR tokens (returning stripped tokens for audit logging)."""
    s = sn.normalize_syriac(text, canonical_mark_order=True)
    stripped: List[str] = []

    def _strip_match(m: re.Match) -> str:
        stripped.append(m.group(0))
        return " "

    s = _STRAY_NON_SYRIAC_RE.sub(_strip_match, s)
    s = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", s)
    s = re.sub(r"[ \t]+", " ", s).strip()
    # Remove leading orphan punctuation
    s = re.sub(r"^[:܃܄.,;]+\s*", "", s).strip()
    return s, stripped


def is_noise_line(line_obj: Dict[str, Any], img_h: int) -> bool:
    """Return True if an OCR line is a running header, page number, or non-Syriac ornament."""
    text = sn.normalize_syriac(line_obj.get("text", ""))
    if not text:
        return True
    y = line_obj.get("y", 0)
    if img_h > 0 and y < int(0.075 * img_h):
        return True
    plain = sn.strip_diacritics(text, keep_seyame=False).strip()
    if sn.syriac_char_count(text) == 0:
        return True
    if _RUNNING_HDR_RE.search(plain):
        return True
    # Bare page number or tiny stray 1-char glyph without colon (e.g. `e`, `ܗ` at page corner)
    if len(plain) <= 3 and ":" not in plain and "܃" not in plain and "܄" not in plain and "." not in plain:
        if sn.parse_syriac_numeral(plain) is not None and (img_h > 0 and (y < int(0.10 * img_h) or y > int(0.89 * img_h))):
            return True
    return False


def detect_chapter_heading(text: str, current_ch: int, max_ch: int, *, cur_v: Optional[int] = None) -> Optional[Tuple[int, bool]]:
    """If `text` is a Mosul chapter heading (`ܩܦܠܐܘܢ : N .`), return `(chapter_num, repaired)`.
    Returns None for normal verse text."""
    plain = sn.strip_diacritics(text, keep_seyame=False).strip()
    if len(plain) > 24 or len(plain.split()) > 3:
        return None
    if not _CHAPTER_STEM_RE.search(plain):
        return None
    m = _CHAPTER_NUM_RE.search(plain)
    if m:
        num = sn.parse_syriac_numeral(m.group(1))
        if num is not None and 1 <= num <= max_ch:
            if num == current_ch and cur_v is None:
                return current_ch, False
            if num == current_ch + 1:
                return num, False
            # Chapters in a printed NT book advance strictly monotonically (+1): never jump backwards
            # (e.g. Matt 27 `ܟܙ` -> `ܟܕ` 24) or skip chapters forward (e.g. Rev 12 `ܝܒ` -> `ܝܙ` 17).
            if current_ch + 1 <= max_ch:
                return current_ch + 1, True
            return num, False
        if current_ch + 1 <= max_ch:
            return current_ch + 1, True
    # Heading stem matched (e.g. `ܩܦܠܐܘܢ:` with dropped numeral): keep 1 at book start, else advance
    if current_ch == 1 and cur_v is None:
        return 1, False
    if current_ch + 1 <= max_ch:
        return current_ch + 1, True
    return None


def _has_vowel(token: str) -> bool:
    return any(ch in sn.ALL_SYRIAC_VOWELS for ch in token)


def _unpack_line(item: Tuple) -> Tuple[int, int, str, str]:
    """Accept either `(pdf_page, text)` or `(pdf_page, y, col, text)`."""
    if len(item) == 2:
        return int(item[0]), -1, "", str(item[1])
    return int(item[0]), int(item[1]), str(item[2]), str(item[3])


def _peek_next_verse_nums(
    items: Sequence[Tuple],
    start_idx: int,
    max_lookahead: int = 16,
) -> List[int]:
    """Look ahead up to `max_lookahead` lines before the next chapter heading, returning
    candidate verse numbers from `<numeral>:` and vowelless `<numeral>.` markers."""
    found: List[int] = []
    for j in range(start_idx, min(len(items), start_idx + max_lookahead)):
        _, _, _, raw_ln = _unpack_line(items[j])
        ln = sn.normalize_syriac(raw_ln)
        plain = sn.strip_diacritics(ln, keep_seyame=False).strip()
        if len(plain) <= 34 and _CHAPTER_STEM_RE.search(plain):
            break  # hit next chapter heading
        m = _VERSE_COLON_RE.match(ln)
        if m:
            tok = m.group(1)
            v = sn.parse_syriac_numeral(tok)
            if v is not None and 1 <= v <= 176 and (not _has_vowel(tok) or len(sn.strip_diacritics(tok)) <= 2):
                found.append(v)
                continue
        m_dot = _VERSE_DOT_RE.match(ln)
        if m_dot:
            tok = m_dot.group(1)
            if not _has_vowel(tok):
                v = sn.parse_syriac_numeral(tok)
                if v is not None and 1 <= v <= 176:
                    found.append(v)
    return found


def _peek_next_verse_num(
    items: Sequence[Tuple],
    start_idx: int,
    max_lookahead: int = 16,
) -> Optional[int]:
    nums = _peek_next_verse_nums(items, start_idx, max_lookahead=max_lookahead)
    return nums[0] if nums else None


def parse_book_lines(
    book: str,
    page_lines: Sequence[Tuple],
    *,
    report_events: List[Dict[str, Any]],
) -> List[Tuple[str, str, int]]:
    """Parse all ordered OCR lines `(pdf_page, text)` or `(pdf_page, y, col, text)` for one NT book
    into `[(osis_ref, clean_text, start_pdf_page)]` using monotonic chapter/verse tracking."""
    max_ch = EXPECTED_CHAPTERS.get(book, 30)
    chapter = 1
    cur_v: Optional[int] = None
    cur_ch: int = 1
    cur_page: int = _unpack_line(page_lines[0])[0] if page_lines else 0
    cur_buf: List[str] = []
    verses: List[Tuple[str, str, int]] = []
    seen_osis: set[str] = set()
    prev_page: int = -1
    prev_col: str = ""
    prev_y: int = -1
    pending_gap_buf: Optional[Tuple[int, List[str]]] = None

    def flush() -> None:
        nonlocal cur_v, cur_buf
        if cur_v is not None and cur_buf:
            cleaned, stripped = clean_verse_text(" ".join(cur_buf))
            if stripped:
                report_events.append(
                    {
                        "kind": "non_syriac_stripped",
                        "osis": f"{book}.{cur_ch}.{cur_v}",
                        "pdf_page": cur_page,
                        "tokens": stripped,
                    }
                )
            if cleaned:
                osis = f"{book}.{cur_ch}.{cur_v}"
                if osis in seen_osis:
                    report_events.append(
                        {
                            "kind": "duplicate_osis_merged",
                            "osis": osis,
                            "pdf_page": cur_page,
                            "extra_text": cleaned[:80],
                        }
                    )
                    for idx in range(len(verses) - 1, -1, -1):
                        if verses[idx][0] == osis:
                            verses[idx] = (osis, f"{verses[idx][1]} {cleaned}", verses[idx][2])
                            break
                else:
                    seen_osis.add(osis)
                    verses.append((osis, cleaned, cur_page))
        cur_v = None
        cur_buf = []

    n = len(page_lines)
    for i, item in enumerate(page_lines):
        pdf_page, y, col, raw_text = _unpack_line(item)
        # Detect large intra-column vertical gap (>= 250px) typical of a missed/garbled chapter heading
        is_large_gap = (
            y >= 0
            and prev_y >= 0
            and pdf_page == prev_page
            and col == prev_col
            and (y - prev_y) >= 250
        )
        prev_page, prev_col, prev_y = pdf_page, col, y

        ln = sn.normalize_syriac(raw_text)
        if not ln:
            continue
        plain = sn.strip_diacritics(ln, keep_seyame=False).strip()

        # Skip book-end colophon (`ܫܠܡ` / `ܫܠܡܬ ...`)
        if _COLOPHON_RE.match(plain) and len(plain) <= 60 and i >= n - 4:
            report_events.append({"kind": "colophon_stripped", "book": book, "pdf_page": pdf_page, "text": ln})
            continue

        # 1. Chapter heading check
        ch_hit = detect_chapter_heading(ln, chapter, max_ch, cur_v=cur_v)
        if ch_hit is not None:
            new_ch, repaired = ch_hit
            pending_gap_buf = None
            flush()
            if repaired:
                report_events.append(
                    {
                        "kind": "chapter_heading_repaired",
                        "book": book,
                        "pdf_page": pdf_page,
                        "raw": ln,
                        "assigned_chapter": new_ch,
                    }
                )
            elif new_ch != chapter + 1 and not (chapter == 1 and new_ch == 1 and cur_v is None):
                report_events.append(
                    {
                        "kind": "chapter_jump",
                        "book": book,
                        "pdf_page": pdf_page,
                        "from_ch": chapter,
                        "to_ch": new_ch,
                        "raw": ln,
                    }
                )
            chapter = new_ch
            cur_ch = chapter
            cur_v = None
            continue

        # 1b. Vertical gap followed shortly by `1:`/`2:` (e.g. missed bold chapter heading)
        if is_large_gap and cur_v is not None and cur_v >= 4 and chapter < max_ch:
            ahead = _peek_next_verse_nums(page_lines, i, max_lookahead=12)
            if (1 in ahead[:2] and 2 in ahead[:4]) or (2 in ahead[:2] and 3 in ahead[:4]):
                flush()
                chapter += 1
                cur_ch = chapter
                cur_v = None
                report_events.append(
                    {
                        "kind": "gap_chapter_advance",
                        "book": book,
                        "pdf_page": pdf_page,
                        "new_chapter": chapter,
                        "ahead": ahead[:4],
                        "first_line": ln[:60],
                    }
                )
                # If the line right after the gap is itself a garbled short heading before `1:`, skip it
                if len(plain) <= 22 and ahead and ahead[0] == 1:
                    m_test0 = _VERSE_COLON_RE.match(ln) or _VERSE_DOT_RE.match(ln)
                    if not (m_test0 and sn.parse_syriac_numeral(m_test0.group(1)) == 1):
                        continue
                # If v.1 lost its `1:` marker (so `2:` is next), start v.1 directly on this line!
                m_test = _VERSE_COLON_RE.match(ln) or _VERSE_DOT_RE.match(ln)
                v_test = sn.parse_syriac_numeral(m_test.group(1)) if m_test else None
                if v_test != 1 and not _BARE_COLON_RE.match(ln) and ahead and ahead[0] == 2:
                    cur_v = 1
                    cur_page = pdf_page
                    cur_buf.append(ln)
                    continue

        expected_v = 1 if cur_v is None else cur_v + 1

        # 2. Primary `<Syriac numeral> : <rest>` verse start
        m_v = _VERSE_COLON_RE.match(ln)
        if m_v:
            raw_num, rest = m_v.group(1), m_v.group(2).strip()
            vnum = sn.parse_syriac_numeral(raw_num)
            ahead = _peek_next_verse_nums(page_lines, i + 1)
            nxt = ahead[0] if ahead else None

            # Exact monotonic match
            if vnum == expected_v:
                flush()
                cur_ch = chapter
                cur_v = vnum
                cur_page = pdf_page
                if rest:
                    cur_buf.append(rest)
                continue

            # Implicit chapter advance: missed chapter heading followed by `ܐ :` (v. 1)
            if vnum == 1 and cur_v is not None and cur_v >= 4 and chapter < max_ch:
                if any(x in (2, 3) for x in ahead[:2]):
                    flush()
                    chapter += 1
                    cur_ch = chapter
                    cur_v = 1
                    cur_page = pdf_page
                    report_events.append(
                        {
                            "kind": "implicit_chapter_advance",
                            "book": book,
                            "pdf_page": pdf_page,
                            "new_chapter": chapter,
                            "raw": ln[:60],
                        }
                    )
                    if rest:
                        cur_buf.append(rest)
                    continue

            # Implicit chapter advance when v.1 lost its marker and `ܒ:` (v.2) + `ܓ:` (v.3) appear
            if vnum == 2 and cur_v is not None and cur_v >= 5 and chapter < max_ch:
                if 3 in ahead[:2] and (4 in ahead[:3] or len(ahead) == 1):
                    flush()
                    chapter += 1
                    cur_ch = chapter
                    cur_v = 2
                    cur_page = pdf_page
                    report_events.append(
                        {
                            "kind": "implicit_chapter_advance_v2",
                            "book": book,
                            "pdf_page": pdf_page,
                            "new_chapter": chapter,
                            "raw": ln[:60],
                        }
                    )
                    if rest:
                        cur_buf.append(rest)
                    continue

            # Genuine small forward skip (e.g. Peshitta omits a verse or prior verse lost its marker)
            # Check BEFORE confusable repair so `11:` followed by `12:` is never misrepaired down to `10`!
            if vnum is not None and expected_v < vnum <= expected_v + 15 and any(
                x in (vnum + 1, vnum + 2) for x in ahead[:2]
            ):
                flush()
                cur_ch = chapter
                cur_v = vnum
                cur_page = pdf_page
                report_events.append(
                    {
                        "kind": "verse_skip",
                        "book": book,
                        "chapter": chapter,
                        "pdf_page": pdf_page,
                        "expected": expected_v,
                        "got": vnum,
                        "lookahead": nxt,
                    }
                )
                if rest:
                    cur_buf.append(rest)
                continue

            # Check if numeral is a 1-edit OCR confusion of `expected_v` confirmed by lookahead
            # (or end of chapter where next verse resets to 1 or None)
            if is_confusable_numeral(raw_num, expected_v) and (
                any(x in (expected_v + 1, expected_v + 2) for x in ahead[:2])
                or (nxt in (None, 1) and cur_v is not None)
            ):
                flush()
                cur_ch = chapter
                cur_v = expected_v
                cur_page = pdf_page
                report_events.append(
                    {
                        "kind": "verse_num_repaired",
                        "osis": f"{book}.{cur_ch}.{expected_v}",
                        "pdf_page": pdf_page,
                        "raw_num": raw_num,
                        "parsed": vnum,
                        "lookahead": nxt,
                    }
                )
                if rest:
                    cur_buf.append(rest)
                continue

            # End-of-chapter genuine forward skip when no lookahead remains
            if vnum is not None and expected_v < vnum <= expected_v + 4 and nxt is None:
                flush()
                cur_ch = chapter
                cur_v = vnum
                cur_page = pdf_page
                report_events.append(
                    {
                        "kind": "verse_skip",
                        "book": book,
                        "chapter": chapter,
                        "pdf_page": pdf_page,
                        "expected": expected_v,
                        "got": vnum,
                        "lookahead": None,
                    }
                )
                if rest:
                    cur_buf.append(rest)
                continue

            # Otherwise, real word ending in `:` (like `ܠܗ:` = "to him:") -> keep inside body!
            if cur_v is not None:
                cur_buf.append(ln)
            continue

        # 3. Bare leading colon (`: <text>`) when edge numeral was dropped (e.g. clipped single letter)
        m_bare = _BARE_COLON_RE.match(ln)
        if m_bare:
            ahead = _peek_next_verse_nums(page_lines, i + 1)
            nxt = ahead[0] if ahead else None
            if nxt in (None, 1) or any(x in (expected_v + 1, expected_v + 2) for x in ahead[:2]):
                flush()
                cur_ch = chapter
                cur_v = expected_v
                cur_page = pdf_page
                report_events.append(
                    {
                        "kind": "bare_colon_verse_repaired",
                        "osis": f"{book}.{cur_ch}.{expected_v}",
                        "pdf_page": pdf_page,
                        "lookahead": nxt,
                    }
                )
                cur_buf.append(m_bare.group(1).strip())
                continue

        # 4. Secondary `<Syriac numeral> . <rest>` when Kraken read `:` as `.`
        m_dot = _VERSE_DOT_RE.match(ln)
        if m_dot:
            raw_num, rest = m_dot.group(1), m_dot.group(2).strip()
            if not _has_vowel(raw_num):
                vnum = sn.parse_syriac_numeral(raw_num)
                if vnum == expected_v or is_confusable_numeral(raw_num, expected_v):
                    ahead = _peek_next_verse_nums(page_lines, i + 1)
                    nxt = ahead[0] if ahead else None
                    if nxt in (None, 1) or any(x in (expected_v + 1, expected_v + 2) for x in ahead[:2]):
                        flush()
                        cur_ch = chapter
                        cur_v = expected_v
                        cur_page = pdf_page
                        report_events.append(
                            {
                                "kind": "dot_separator_verse_repaired",
                                "osis": f"{book}.{cur_ch}.{expected_v}",
                                "pdf_page": pdf_page,
                                "raw_num": raw_num,
                            }
                        )
                        if rest:
                            cur_buf.append(rest)
                        continue

        # 4b. Tertiary `<exact vowelless Syriac numeral> <rest>` when Kraken dropped `:` completely
        m_sp = _VERSE_SPACE_RE.match(ln)
        if m_sp and expected_v >= 10:
            raw_num, rest = m_sp.group(1), m_sp.group(2).strip()
            if sn.parse_syriac_numeral(raw_num) == expected_v:
                ahead = _peek_next_verse_nums(page_lines, i + 1)
                if any(x in (expected_v + 1, expected_v + 2) for x in ahead[:2]):
                    flush()
                    cur_ch = chapter
                    cur_v = expected_v
                    cur_page = pdf_page
                    report_events.append(
                        {
                            "kind": "space_separator_verse_repaired",
                            "osis": f"{book}.{cur_ch}.{expected_v}",
                            "pdf_page": pdf_page,
                            "raw_num": raw_num,
                        }
                    )
                    cur_buf.append(rest)
                    continue

        # 5. Continuation line inside current verse
        if cur_v is not None:
            cur_buf.append(ln)
        else:
            report_events.append(
                {
                    "kind": "orphan_line_before_v1",
                    "book": book,
                    "chapter": chapter,
                    "pdf_page": pdf_page,
                    "text": ln[:80],
                }
            )

    flush()
    return verses


def detect_book_ranges(
    checkpoints: Sequence[Dict[str, Any]],
    explicit_starts: Optional[Dict[str, int]] = None,
) -> List[Tuple[str, int, int]]:
    """Map the 27 NT books to `(book, start_pdf_page, end_pdf_page)` ranges using either
    `explicit_starts` or the `column_rule.is_book_opener` flag recorded in each page JSON."""
    if not checkpoints:
        return []
    last_page = checkpoints[-1]["pdf_page"]

    if explicit_starts:
        ordered = [(b, explicit_starts[b]) for b in MOSUL_NT_BOOKS if b in explicit_starts]
        ordered.sort(key=lambda x: x[1])
    else:
        openers = []
        for cp in checkpoints:
            rule = cp.get("column_rule") or {}
            img_h = (cp.get("image_size") or [0, 4800])[1] or 4800
            lines = cp.get("lines") or []
            min_y = min((lo.get("y", 0) for lo in lines), default=0)
            if rule.get("is_book_opener") or (
                lines and len(lines) <= 46 and min_y > int(0.30 * img_h) and rule.get("y_top", 0) > int(0.30 * img_h)
            ):
                openers.append(cp["pdf_page"])
        if len(openers) != len(MOSUL_NT_BOOKS):
            raise ValueError(
                f"Expected {len(MOSUL_NT_BOOKS)} book openers, detected {len(openers)}: {openers}"
            )
        ordered = list(zip(MOSUL_NT_BOOKS, openers))

    ranges: List[Tuple[str, int, int]] = []
    for idx, (book, start_p) in enumerate(ordered):
        end_p = ordered[idx + 1][1] - 1 if idx + 1 < len(ordered) else last_page
        ranges.append((book, start_p, end_p))
    return ranges


def audit_against_gnt(
    verses: Sequence[Tuple[str, str, int]],
    gnt_sqlite: Path,
) -> Dict[str, Any]:
    """Compare parsed Mosul NT verses book-by-book and verse-by-verse against `layer='gnt'`."""
    con = sqlite3.connect(f"file:{gnt_sqlite}?mode=ro", uri=True)
    gnt_refs = [r[0] for r in con.execute("SELECT ref FROM verse WHERE layer = 'gnt' ORDER BY canon, id")]
    con.close()

    gnt_set = set(gnt_refs)
    syr_map = {osis: (txt, pg) for osis, txt, pg in verses}
    syr_set = set(syr_map.keys())

    missing_in_syr = [r for r in gnt_refs if r not in syr_set]
    extra_in_syr = [osis for osis, _, _ in verses if osis not in gnt_set]

    by_book: List[Dict[str, Any]] = []
    gnt_by_b: Dict[str, int] = collections.Counter(r.split(".")[0] for r in gnt_refs)
    syr_by_b: Dict[str, int] = collections.Counter(osis.split(".")[0] for osis, _, _ in verses)
    syr_chs_by_b: Dict[str, set] = collections.defaultdict(set)
    for osis, _, _ in verses:
        b, c, _ = osis.split(".")
        syr_chs_by_b[b].add(int(c))

    for b in MOSUL_NT_BOOKS:
        by_book.append(
            {
                "book": b,
                "expected_chapters": EXPECTED_CHAPTERS[b],
                "syr_chapters": len(syr_chs_by_b[b]),
                "gnt_verses": gnt_by_b[b],
                "syr_verses": syr_by_b[b],
                "delta": syr_by_b[b] - gnt_by_b[b],
            }
        )

    short_verses = [
        {"osis": osis, "pdf_page": pg, "syr_chars": sn.syriac_char_count(txt), "text": txt}
        for osis, txt, pg in verses
        if sn.syriac_char_count(txt) < 10
    ]
    long_verses = [
        {"osis": osis, "pdf_page": pg, "syr_chars": sn.syriac_char_count(txt), "text": txt[:120]}
        for osis, txt, pg in verses
        if sn.syriac_char_count(txt) > 450
    ]

    return {
        "gnt_total": len(gnt_refs),
        "syr_total": len(verses),
        "missing_count": len(missing_in_syr),
        "extra_count": len(extra_in_syr),
        "missing_in_syr": missing_in_syr,
        "extra_in_syr": extra_in_syr,
        "short_verses": short_verses,
        "long_verses": long_verses,
        "by_book": by_book,
    }


def apply_fixes(
    verses: List[Tuple[str, str, int]],
    fixes_path: Path,
) -> Tuple[List[Tuple[str, str, int]], int]:
    """Apply optional reviewed fixes JSON (`ops`: replace/insert/delete/rename) with page evidence."""
    if not fixes_path.is_file():
        return verses, 0
    doc = json.loads(fixes_path.read_text(encoding="utf-8"))
    ops = doc.get("ops", [])
    by_osis: Dict[str, Tuple[str, int]] = {o: (t, p) for o, t, p in verses}
    order: List[str] = [o for o, _, _ in verses]
    applied = 0
    for op in ops:
        kind = op["op"]
        if kind == "replace":
            osis = op["osis"]
            cleaned, _ = clean_verse_text(op["text"])
            pg = op.get("pdf_page", by_osis[osis][1] if osis in by_osis else 0)
            if osis not in by_osis:
                order.append(osis)
            by_osis[osis] = (cleaned, pg)
            applied += 1
        elif kind == "insert_after":
            after = op["after"]
            osis = op["osis"]
            cleaned, _ = clean_verse_text(op["text"])
            pg = op["pdf_page"]
            if osis in by_osis:
                by_osis[osis] = (cleaned, pg)
            else:
                idx = order.index(after) + 1
                order.insert(idx, osis)
                by_osis[osis] = (cleaned, pg)
            applied += 1
        elif kind == "delete":
            osis = op["osis"]
            if osis in by_osis:
                del by_osis[osis]
                order.remove(osis)
                applied += 1
        elif kind == "rename":
            old, new = op["from"], op["to"]
            if old in by_osis:
                val = by_osis.pop(old)
                idx = order.index(old)
                order[idx] = new
                by_osis[new] = val
                applied += 1
    out = [(o, by_osis[o][0], by_osis[o][1]) for o in order if o in by_osis]
    return out, applied


def write_tsv(verses: Sequence[Tuple[str, str, int]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = [
        "# Syriac Peshitta New Testament (Mosul 1891, Dominican Press; Pure Public Domain)",
        "# Source: Internet Archive bibliasacrajuxta03unse.pdf (Princeton Theological Seminary Library, sha256 74a1cd620497df771d410fbb7da1484339b5d084f2c1e1861de0cd01708f58c6)",
        "# OCR: Kraken 7.2 + Apache-2.0 mosul_east_syriac.safetensors (Zenodo 10.5281/zenodo.24615674); zero SEDRA/ETCBC/CAL data.",
        "# Columns: osis<TAB>text<TAB>pdf_page",
    ]
    lines = header + [f"{osis}\t{text}\t{pg}" for osis, text, pg in verses]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser(description="Parse Mosul 1891 Vol. 3 NT OCR checkpoints into clean TSV.")
    ap.add_argument("--pages-dir", type=Path, default=None, help="Directory of pNNNN.json checkpoints")
    ap.add_argument("--start-page", type=int, default=13, help="Start PDF page (default: 13)")
    ap.add_argument("--end-page", type=int, default=438, help="End PDF page (default: 438)")
    ap.add_argument(
        "--out",
        type=Path,
        default=REPO / "data" / "scripture" / "peshitta-nt-mosul1891.tsv",
        help="Output TSV path",
    )
    ap.add_argument("--report", type=Path, default=None, help="JSON report output path")
    ap.add_argument("--gnt-sqlite", type=Path, default=None, help="Optional original.sqlite for GNT cross-check")
    ap.add_argument(
        "--fixes",
        type=Path,
        default=HERE / "data" / "mosul-nt-fixes.json",
        help="Optional reviewed OCR fixes JSON",
    )
    ap.add_argument(
        "--book-starts",
        type=Path,
        default=None,
        help="Optional JSON mapping book OSIS -> start PDF page (overrides auto-opener detection)",
    )
    args = ap.parse_args(argv)

    data_dir = Path(os.environ.get("SYRPESHITTA_DATA", HERE / ".data")).expanduser()
    pages_dir = args.pages_dir or (data_dir / "ocr-out" / "mosul-vol3-nt" / "pages")
    report_path = args.report or (pages_dir.parent / "parse_report.json")

    checkpoints: List[Dict[str, Any]] = []
    missing_pages: List[int] = []
    for pnum in range(args.start_page, args.end_page + 1):
        ckpt = pages_dir / f"p{pnum:04d}.json"
        if not ckpt.is_file():
            missing_pages.append(pnum)
            continue
        checkpoints.append(json.loads(ckpt.read_text(encoding="utf-8")))

    if missing_pages:
        print(f"ERROR: {len(missing_pages)} missing checkpoint pages: {missing_pages[:20]}", file=sys.stderr)
        return 1

    if args.book_starts and args.book_starts.is_file():
        explicit_starts = json.loads(args.book_starts.read_text(encoding="utf-8"))
        ranges = detect_book_ranges(checkpoints, explicit_starts=explicit_starts)
    elif args.start_page == 13 and args.end_page == 438:
        ranges = list(MOSUL_VOL3_BOOK_RANGES)
    else:
        ranges = detect_book_ranges(checkpoints)
    by_page = {cp["pdf_page"]: cp for cp in checkpoints}

    all_verses: List[Tuple[str, str, int]] = []
    events: List[Dict[str, Any]] = []
    for book, sp, ep in ranges:
        book_lines: List[Tuple[int, int, str, str]] = []
        for pnum in range(sp, ep + 1):
            cp = by_page[pnum]
            img_h = cp.get("image_size", [0, 0])[1]
            y_top = (cp.get("column_rule") or {}).get("y_top", 0)
            for line_obj in cp.get("lines", []):
                if is_noise_line(line_obj, img_h):
                    continue
                # On book-opening pages (`pnum == sp`), skip left-column fragments of the
                # ornamental book title banner / superscription sitting above the two-column body.
                if pnum == sp and line_obj.get("col") == "left" and img_h > 0:
                    ly = line_obj.get("y", 0)
                    lh = line_obj.get("h", 0)
                    if (y_top > int(0.30 * img_h) and ly < y_top - 180) or (
                        ly < int(0.36 * img_h) and lh >= 165
                    ):
                        continue
                book_lines.append((pnum, line_obj.get("y", -1), line_obj.get("col", ""), line_obj["text"]))
        book_verses = parse_book_lines(book, book_lines, report_events=events)
        all_verses.extend(book_verses)

    fixes_applied = 0
    if args.fixes and args.fixes.is_file():
        all_verses, fixes_applied = apply_fixes(all_verses, args.fixes)

    write_tsv(all_verses, args.out)

    event_counts = dict(collections.Counter(e["kind"] for e in events))
    report: Dict[str, Any] = {
        "pages_parsed": len(checkpoints),
        "books_parsed": len(ranges),
        "book_ranges": [{"book": b, "start_page": s, "end_page": e} for b, s, e in ranges],
        "total_verses": len(all_verses),
        "fixes_applied": fixes_applied,
        "event_counts": event_counts,
        "events": events,
    }
    if args.gnt_sqlite and args.gnt_sqlite.is_file():
        report["gnt_audit"] = audit_against_gnt(all_verses, args.gnt_sqlite)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"Parsed {len(checkpoints)} pages -> {len(ranges)} books, {len(all_verses)} verses -> {args.out}",
        flush=True,
    )
    print(f"Event summary: {event_counts}", flush=True)
    if "gnt_audit" in report:
        ga = report["gnt_audit"]
        print(
            f"GNT audit: syr={ga['syr_total']} vs gnt={ga['gnt_total']} "
            f"(missing={ga['missing_count']}, extra={ga['extra_count']}, "
            f"short={len(ga['short_verses'])}, long={len(ga['long_verses'])})",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
