#!/usr/bin/env python3
"""Deterministic parser, normalizer, corrections applier, and QA auditor for the
complete Mosul 1887–1888 Syriac Peshitta Old Testament + Deuterocanon Kraken OCR
checkpoints (`ocr-out/mosul-vol1-ot/pages/` and `ocr-out/mosul-vol2-ot/pages/`):

  - Vol. 1 (`bibliasacrajuxta01unse.pdf`, 710 pp., PDF pp. 19..728): 19 books
    (Gen..Neh, Tob, Jdt, Esth 1–16 incl. Additions to Esther 10:4–16:24)
  - Vol. 2 (`bibliasacrajuxta02unse.pdf`, 679 pp., PDF pp. 13..691): 27 books
    (Job, Ps 1–150, Prov, Eccl, Song, Wis, Sir, Isa, Jer, Lam 1–5, Bar 1–6
    [Bar 1–5 + Letter of Jeremiah as Bar 6], Ezek, Dan 1–14 [incl. Prayer of
    Azariah in ch. 3, Susanna ch. 13, Bel ch. 14], Hos..Mal, 1Macc, 2Macc)
    plus Mosul's traditional Peshitta First Epistle of Baruch (2 Baruch 78–87,
    pp. 425–429), audited in the QA report and optionally emitted via `--include-2bar`.

Emits clean NFC Unicode Syriac TSVs (`osis\\ttext\\tpdf_page`) split by volume
to stay well under the 5 MiB repository file cap:
  - `cc0/scripture/syriac-peshitta/peshitta-ot1-mosul1887.tsv` (Vol. 1)
  - `cc0/scripture/syriac-peshitta/peshitta-ot2-mosul1888.tsv` (Vol. 2)
  - Optional combined `peshitta-ot-mosul1887.tsv` and `peshitta-mosul-1887-1891.tsv`
    in `--combined-out-dir` (or `$SYRPESHITTA_OUT`) outside the repository.
  - Per-book completeness & anomaly QA report (`pipelines/syriac-peshitta/data/mosul-ot-qa-report.json`).

Applies reviewed OCR fixes and missing-leaf restorations from the canonical Classic Car
Restoration JSONL ledger (`cc0/scripture/syriac-peshitta/peshitta-ot-mosul.corrections.jsonl`, using
`op: "text"` and `op: "listed"`).

Pure Python 3.9+ stdlib (plus `pipelines/syriac-peshitta/syriac_norm.py` and `parse_mosul_nt.py`).

Usage:
    SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \\
      python3 -I pipelines/syriac-peshitta/parse_mosul_ot.py --volume both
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
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import parse_mosul_nt as pm  # noqa: E402
import syriac_norm as sn  # noqa: E402

# (book_osis, start_pdf_page, start_y_or_None, end_pdf_page, end_y_or_None)
BookSpan = Tuple[str, int, Optional[int], int, Optional[int]]

# (book_osis, start_pdf_page, start_y_or_None, end_pdf_page, end_y_or_None, initial_chapter, max_chapter)
SegmentedBookSpan = Tuple[str, int, Optional[int], int, Optional[int], int, int]

# Verified PDF page & y-split spans for all 19 books in Mosul 1887 Vol. 1 (`bibliasacrajuxta01unse.pdf`).
MOSUL_VOL1_SPANS: Tuple[BookSpan, ...] = (
    ("Gen",   19, None,  91, 1950),
    ("Exod",  91, 1950, 150, None),
    ("Lev",  151, None, 193, None),
    ("Num",  194, None, 254, None),
    ("Deut", 255, None, 305, 2278),
    ("Josh", 305, 2278, 341, None),
    ("Judg", 342, None, 375, None),
    ("Ruth", 376, None, 381, 2192),
    ("1Sam", 381, 2192, 426, 1976),
    ("2Sam", 426, 1976, 463, None),
    ("1Kgs", 464, None, 505, None),
    ("2Kgs", 506, None, 545, None),
    ("1Chr", 546, None, 589, None),
    ("2Chr", 590, None, 638, None),
    ("Ezra", 639, None, 653, None),
    ("Neh",  654, None, 674, None),
    ("Tob",  675, None, 689, None),
    ("Jdt",  690, None, 710, None),
    ("Esth", 711, None, 728, None),
)

# Verified PDF page & y-split spans for all 27 canonical + Deuterocanonical books in
# Mosul 1888 Vol. 2 (`bibliasacrajuxta02unse.pdf`, PDF pp. 13..691).
# Notes on segmented spans:
#   - `Lam` splits on p420 (y=1800) because Mosul sets Lam 4's closing verses in both upper columns
#     and Lam 5 ("Prayer of Jeremiah", `ܩܦܠܐܘܢ: ܗ`) in both lower columns.
#   - `Bar` combines Mosul's "Second Epistle of Baruch" (canonical Baruch 1–5, pp. 429–436) with
#     "Epistle of Jeremiah" (Bar 6:1–72, pp. 421–425) in canonical order matching Vulgate `Bar.1..6`.
MOSUL_VOL2_SPANS: Tuple[SegmentedBookSpan, ...] = (
    ("Job",   13, None,  51, 1200, 1,  42),
    ("Ps",    51, 2400, 145, None, 1, 150),
    ("Prov", 146, None, 178, 1200, 1,  31),
    ("Eccl", 178, 2300, 188, None, 1,  12),
    ("Song", 189, None, 194, 2000, 1,   8),
    ("Wis",  194, 3000, 215, None, 1,  19),
    ("Sir",  216, 2100, 267, None, 1,  51),
    ("Isa",  268, None, 334, None, 1,  66),
    ("Jer",  335, None, 412, 2400, 1,  52),
    ("Lam",  412, 2750, 420, 1800, 1,   4),
    ("Lam",  420, 1800, 421, 1200, 5,   5),
    ("Bar",  429, 1900, 436, None, 1,   5),
    ("Bar",  421, 1650, 425, 1300, 6,   6),
    ("Ezek", 437, None, 507, None, 1,  48),
    ("Dan",  508, None, 539, None, 1,  14),
    ("Hos",  540, None, 550, None, 1,  14),
    ("Joel", 551, None, 555, 1600, 1,   3),
    ("Amos", 555, 3000, 563, None, 1,   9),
    ("Obad", 564, None, 565, 2400, 1,   1),
    ("Jonah",565, 3200, 568, 2500, 1,   4),
    ("Mic",  568, 3500, 574, None, 1,   7),
    ("Nah",  575, None, 577, None, 1,   3),
    ("Hab",  578, None, 581, 1200, 1,   3),
    ("Zeph", 581, 2000, 584, 2300, 1,   3),
    ("Hag",  584, 3200, 586, None, 1,   2),
    ("Zech", 587, None, 599, 2000, 1,  14),
    ("Mal",  599, 2800, 602, None, 1,   4),
    ("1Macc",603, None, 652, 1000, 1,  16),
    ("2Macc",652, 2100, 691, None, 1,  15),
)

# Traditional Peshitta First Epistle of Baruch (2 Baruch 78–87), printed in Mosul Vol. 2
# pp. 425–429 between Epistle of Jeremiah (vv. 1–72) and Baruch 1–5 (numbered continuously 73–81).
MOSUL_VOL2_2BAR_SPAN: SegmentedBookSpan = ("2Bar", 425, 1900, 429, 1400, 1, 1)

DEUTEROCANON_BOOKS = {"Tob", "Jdt", "Wis", "Sir", "Bar", "1Macc", "2Macc", "2Bar"}
VOL1_BOOKS: Tuple[str, ...] = tuple(s[0] for s in MOSUL_VOL1_SPANS)
VOL2_BOOKS: Tuple[str, ...] = tuple(dict.fromkeys(s[0] for s in MOSUL_VOL2_SPANS))
ALL_OT_BOOKS: Tuple[str, ...] = VOL1_BOOKS + VOL2_BOOKS

EXPECTED_OT_CHAPTERS: Dict[str, int] = {
    # Vol. 1 (19 books)
    "Gen": 50, "Exod": 40, "Lev": 27, "Num": 36, "Deut": 34,
    "Josh": 24, "Judg": 21, "Ruth": 4, "1Sam": 31, "2Sam": 24,
    "1Kgs": 22, "2Kgs": 25, "1Chr": 29, "2Chr": 36, "Ezra": 10,
    "Neh": 13, "Tob": 14, "Jdt": 16, "Esth": 16,
    # Vol. 2 (27 books)
    "Job": 42, "Ps": 150, "Prov": 31, "Eccl": 12, "Song": 8,
    "Wis": 19, "Sir": 51, "Isa": 66, "Jer": 52, "Lam": 5,
    "Bar": 6, "Ezek": 48, "Dan": 14,
    "Hos": 14, "Joel": 3, "Amos": 9, "Obad": 1, "Jonah": 4,
    "Mic": 7, "Nah": 3, "Hab": 3, "Zeph": 3, "Hag": 2,
    "Zech": 14, "Mal": 4, "1Macc": 16, "2Macc": 15,
    # Optional Peshitta appendix
    "2Bar": 1,
}

# Known missing physical leaves in the Princeton Theological Seminary scans of Mosul Vols. 1–2:
#   - Vol. 1 printed pp. 488–489 (between PDF pp. 505 and 506): 1Kgs 22:23–53, 2Kgs 1:1–3
#   - Vol. 2 printed pp. 330–331 (between PDF pp. 341 and 342): Jer 5:10–31, Jer 6:1–19
# When parsing Jeremiah across p341 -> p342 without pre-patched checkpoints, p342 opens mid-Jer 6:19
# followed by `6:20..30` and then `ܩܦܠܐܘܢ: ܙ` (Jer 7:1).
MISSING_LEAF_CONTINUATIONS: Dict[Tuple[str, int], Tuple[int, int]] = {
    ("2Kgs", 506): (1, 3),  # p506 opens mid-2Kgs 1:3 before `ܕ:` (v.4)
    ("Jer", 342): (6, 19),  # p342 opens mid-Jer 6:19 before `ܟ:` (v.20)
}

# Confusable Syriac numeral glyph table extending `parse_mosul_nt._CONFUSABLE_CHARS`
# with OT-observed confusions:
_OT_CONFUSABLE_CHARS: Dict[str, str] = {k: v for k, v in pm._CONFUSABLE_CHARS.items()}
_OT_CONFUSABLE_CHARS["ܙ"] = _OT_CONFUSABLE_CHARS.get("ܙ", "") + "ܨܢܐܫܩ"
for _ch in ("ܨ", "ܢ", "ܐ", "ܫ", "ܩ"):
    _OT_CONFUSABLE_CHARS[_ch] = _OT_CONFUSABLE_CHARS.get(_ch, "") + "ܙ"
_OT_CONFUSABLE_CHARS["ܛ"] = _OT_CONFUSABLE_CHARS.get("ܛ", "") + "ܡܥ"
_OT_CONFUSABLE_CHARS["ܡ"] = _OT_CONFUSABLE_CHARS.get("ܡ", "") + "ܛ"
_OT_CONFUSABLE_CHARS["ܥ"] = _OT_CONFUSABLE_CHARS.get("ܥ", "") + "ܛ"

# OT verse colon regex allowing stray ASCII/Arabic OCR glyphs inside the numeral (e.g. `ܠe:` for `ܠܙ:`=37)
_OT_VERSE_COLON_RE = re.compile(
    r"^([\u0710-\u072c\u0730-\u074a\u0304\u0307\u0308\u0323\u0331A-Za-z0-9\u0600-\u06FF]{1,10})\s*[:܃܄]\s*(.*)$"
)
# Bare leading colon (`: <text>` or `:<text>` without space when edge numeral was dropped)
_OT_BARE_COLON_RE = re.compile(r"^[:܃܄]\s*([\u0710-\u072c].*)$")

# Psalm chapter heading (`ܡܙܡܘܪܐ : <N> .`) used in Mosul Vol. 2 Psalms (allowing ܪ/ܟ/ܕ OCR confusion).
_PSALM_STEM_RE = re.compile(r"^[:.\s]*(?:[ܡܣ]?ܙ[ܡܣ]ܘ?[ܪܟܕ](?:ܐ|ܘ)|ܡܙܡ[ܪܟܕ]ܐ|ܙܡܘ[ܪܟܕ]ܐ)")
_PSALM_NUM_RE = re.compile(
    r"^[:.\s]*(?:[ܡܣ]?ܙ[ܡܣ]ܘ?[ܪܟܕ](?:ܐ|ܘ)|ܡܙܡ[ܪܟܕ]ܐ|ܙܡܘ[ܪܟܕ]ܐ)\s*[:܃܄.\-]?\s*([\u0710-\u072c0-9]{1,5})"
)
# Running header for Psalms (`ܡܙܡܘܪܐ ܕܕܘܝܕ`, often clipped to `ܡܙܡܘܪܐ ܕܕܘ` at y ~= 340..380)
_PSALM_RUNNING_HDR_RE = re.compile(r"^ܡܙܡܘܪܐ\s+ܕܕܘ|^ܡܙܡܘܪܐ\s*$")

# Running header patterns for OT Vol. 1 & Vol. 2 (defense-in-depth on full_page checkpoints).
_OT_RUNNING_HDR_RE = re.compile(
    r"(?:ܣܦܪܐ?\s+ܕ|ܟܬܒܐ\s+ܕ|ܬܫܥܝܬ\s+ܕ|ܐܘܠܝܬܐ\s+ܕ|ܨܠܘܬܗ\s+ܕ|ܐܓܪܬܐ\s+ܕ|ܣܦܪ\s+ܡܠܟ|ܣܦܪ\s+ܕܝܢܐ).*?"
    r"(?:ܩܦܠܐܘܢ|ܦܠܐܘܢ|ܩܦܠܘܢ|ܡܙܡܘܪܐ)"
)

# Non-verse editorial / sub-heading notes inside Daniel 14 (`ܥܠ ܒܝܠ.`) or split chapter stems (`ܩܦܠܐ`).
_SHORT_SUBHEADING_RE = re.compile(r"^(?:ܥܠ\s+ܒܝܠ\.?|ܥ\s+ܒܝܠ\.?|ܩܦܠܐ?)$")


def is_confusable_ot_numeral(raw_token: str, expected_v: int) -> bool:
    """Return True if `raw_token` is a plausible 1-edit or doubled-glyph OCR confusion of
    `int_to_syriac_numeral(expected_v)` (e.g. `ܝܚܚ` -> `ܝܚ`=18, `ܝܨ` -> `ܝܙ`=17, `ܝ` -> `ܝܛ`=19,
    `ܟܟ` -> `ܟ`=20, `ܝ` -> `ܚ`=8)."""
    got_raw = sn.strip_diacritics(raw_token, keep_seyame=False).strip(" .:܀*()")
    got = pm._STRAY_NON_SYRIAC_RE.sub("", got_raw)
    exp = pm.int_to_syriac_numeral(expected_v)
    if not got or not exp:
        return False
    got_dedup = re.sub(r"(.)\1+", r"\1", got)
    for cand in (got, got_dedup):
        if cand == exp:
            return True
        if abs(len(cand) - len(exp)) == 1 and (cand in exp or exp in cand):
            return True
        if len(cand) == len(exp):
            diffs = [(a, b) for a, b in zip(cand, exp) if a != b]
            if len(diffs) == 1:
                a, b = diffs[0]
                if a in _OT_CONFUSABLE_CHARS.get(b, "") or b in _OT_CONFUSABLE_CHARS.get(a, ""):
                    return True
    return False


def dedup_syriac_numeral(raw_token: str) -> Optional[int]:
    """Parse a Syriac numeral after collapsing repeated consecutive identical glyphs
    (e.g. `ܟܟ` -> `ܟ` = 20, `ܝܚܚ` -> `ܝܚ` = 18)."""
    plain = sn.strip_diacritics(raw_token, keep_seyame=False).strip(" .:܀*()")
    plain = pm._STRAY_NON_SYRIAC_RE.sub("", plain)
    if not plain:
        return None
    dedup = re.sub(r"(.)\1+", r"\1", plain)
    if dedup == plain:
        return None
    return sn.parse_syriac_numeral(dedup)


def is_ot_noise_line(line_obj: Dict[str, Any], img_h: int) -> bool:
    """Return True if an OCR line is a running header, page number, or non-Syriac ornament."""
    if pm.is_noise_line(line_obj, img_h):
        return True
    text = sn.normalize_syriac(line_obj.get("text", ""))
    plain = sn.strip_diacritics(text, keep_seyame=False).strip()
    y = line_obj.get("y", 0)
    if _OT_RUNNING_HDR_RE.search(plain):
        return True
    if _SHORT_SUBHEADING_RE.match(plain):
        return True
    # Filter Psalms running header (`ܡܙܡܘܪܐ ܕܕܘܝܕ` / `ܡܙܡܘܪܐ ܕܕܘ`) sitting just below the 7.5% top band
    if img_h > 0 and y < int(0.092 * img_h):
        if _PSALM_RUNNING_HDR_RE.search(plain):
            return True
        if len(plain) <= 4 and ":" not in plain and "܃" not in plain and "܄" not in plain:
            if sn.parse_syriac_numeral(plain) is not None:
                return True
    return False


def detect_ot_chapter_heading(
    book: str,
    text: str,
    current_ch: int,
    max_ch: int,
    *,
    cur_v: Optional[int] = None,
    initial_chapter: int = 1,
) -> Optional[Tuple[int, bool]]:
    """Detect Mosul OT chapter headings (`ܩܦܠܐܘܢ : N .`, or `ܡܙܡܘܪܐ : N .` in Psalms)."""
    plain = sn.strip_diacritics(text, keep_seyame=False).strip()
    if book == "Ps":
        if _PSALM_RUNNING_HDR_RE.search(plain):
            return None
        if len(plain) <= 24 and len(plain.split()) <= 3 and _PSALM_STEM_RE.search(plain):
            m = _PSALM_NUM_RE.search(plain)
            if m:
                raw_n = pm._STRAY_NON_SYRIAC_RE.sub("", m.group(1))
                num = sn.parse_syriac_numeral(raw_n) if raw_n else None
                if num is not None and 1 <= num <= max_ch:
                    if num == current_ch and cur_v is None:
                        return current_ch, False
                    if num == current_ch + 1:
                        return num, False
                    if current_ch + 1 <= max_ch:
                        return current_ch + 1, True
                    return num, False
                if current_ch + 1 <= max_ch:
                    return current_ch + 1, True
            if current_ch == initial_chapter and cur_v is None:
                return initial_chapter, False
            if current_ch + 1 <= max_ch:
                return current_ch + 1, True
    if len(plain) <= 24 and len(plain.split()) <= 3 and pm._CHAPTER_STEM_RE.search(plain):
        m = pm._CHAPTER_NUM_RE.search(plain)
        if m:
            num = sn.parse_syriac_numeral(m.group(1))
            if num is not None and initial_chapter <= num <= max_ch:
                if num == current_ch and cur_v is None:
                    return current_ch, False
                if num == current_ch + 1:
                    return num, False
                if current_ch + 1 <= max_ch:
                    return current_ch + 1, True
                return num, False
            if current_ch + 1 <= max_ch:
                return current_ch + 1, True
        if current_ch == initial_chapter and cur_v is None:
            return initial_chapter, False
        if current_ch + 1 <= max_ch:
            return current_ch + 1, True
    return None


def _is_heading_line(book: str, plain: str) -> bool:
    if len(plain) > 34:
        return False
    if pm._CHAPTER_STEM_RE.search(plain):
        return True
    if book == "Ps" and _PSALM_STEM_RE.search(plain) and not _PSALM_RUNNING_HDR_RE.search(plain):
        return True
    return False


def _peek_ot_markers(
    book: str,
    items: Sequence[Tuple],
    start_idx: int,
    max_lookahead: int = 28,
) -> List[Tuple[Optional[int], bool]]:
    """Look ahead before the next chapter heading, returning `(parsed_v_or_None, is_colon_like)`
    for every candidate verse-start marker (including garbled short vowelless tokens before `:`
    and bare colons `:`)."""
    out: List[Tuple[Optional[int], bool]] = []
    for j in range(start_idx, min(len(items), start_idx + max_lookahead)):
        _, _, _, raw_ln = pm._unpack_line(items[j])
        ln = sn.normalize_syriac(raw_ln)
        plain = sn.strip_diacritics(ln, keep_seyame=False).strip()
        if _is_heading_line(book, plain):
            break
        m = _OT_VERSE_COLON_RE.match(ln)
        if m:
            tok = m.group(1)
            tok_plain = sn.strip_diacritics(tok, keep_seyame=False).strip(" .:܀*()")
            v = sn.parse_syriac_numeral(tok)
            if v is not None and 1 <= v <= 176 and (not pm._has_vowel(tok) or len(tok_plain) <= 2):
                out.append((v, True))
                continue
            dv = dedup_syriac_numeral(tok)
            if dv is not None and 1 <= dv <= 176 and not pm._has_vowel(tok):
                out.append((dv, True))
                continue
            if not pm._has_vowel(tok) and 1 <= len(tok_plain) <= 4:
                out.append((None, True))
                continue
        if _OT_BARE_COLON_RE.match(ln):
            out.append((None, True))
            continue
        m_dot = pm._VERSE_DOT_RE.match(ln)
        if m_dot:
            tok = m_dot.group(1)
            if not pm._has_vowel(tok):
                v = sn.parse_syriac_numeral(tok)
                if v is not None and 1 <= v <= 176:
                    out.append((v, False))
    return out


def _anchor_confirms(
    expected_v: int,
    markers: Sequence[Tuple[Optional[int], bool]],
    cur_v: Optional[int],
) -> bool:
    """Return True if lookahead `markers` confirms that the current line is `expected_v`."""
    clean = [v for v, _ in markers if v is not None]
    nxt = clean[0] if clean else None
    if any(x in (expected_v + 1, expected_v + 2) for x in clean[:2]):
        return True
    for k, (v, _) in enumerate(markers[:6]):
        if v is not None and v == expected_v + k + 1:
            return True
    if nxt in (None, 1) and cur_v is not None:
        return True
    return False


def parse_ot_book_lines(
    book: str,
    page_lines: Sequence[Tuple],
    *,
    report_events: List[Dict[str, Any]],
    initial_chapter: int = 1,
    max_chapter: Optional[int] = None,
    capture_psalm_titles: bool = False,
    initial_verse: Optional[int] = None,
) -> List[Tuple[str, str, int]]:
    """Parse all ordered OCR lines `(pdf_page, y, col, text)` for one OT/Deuterocanon book
    into `[(osis_ref, clean_text, start_pdf_page)]` using monotonic chapter/verse tracking
    with multi-marker anchor lookahead, missing-leaf continuation handling, and ancient
    Peshitta transposed-verse recovery."""
    max_ch = max_chapter if max_chapter is not None else EXPECTED_OT_CHAPTERS.get(book, 50)
    chapter = initial_chapter
    cur_v: Optional[int] = None
    cur_ch: int = initial_chapter
    cur_page: int = pm._unpack_line(page_lines[0])[0] if page_lines else 0
    cur_buf: List[str] = []
    title_buf: List[str] = []
    title_page: int = cur_page
    verses: List[Tuple[str, str, int]] = []
    seen_osis: set[str] = set()
    prev_page: int = -1
    prev_col: str = ""
    prev_y: int = -1
    applied_leaf_conts: set[Tuple[str, int]] = set()

    def flush_title() -> None:
        nonlocal title_buf
        if capture_psalm_titles and book == "Ps" and title_buf:
            cleaned, _ = pm.clean_verse_text(" ".join(title_buf))
            if cleaned:
                osis = f"Ps.{chapter}.0"
                if osis not in seen_osis:
                    seen_osis.add(osis)
                    verses.append((osis, cleaned, title_page))
        title_buf = []

    def flush() -> None:
        nonlocal cur_v, cur_buf
        if cur_v is not None and cur_buf:
            cleaned, stripped = pm.clean_verse_text(" ".join(cur_buf))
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
        pdf_page, y, col, raw_text = pm._unpack_line(item)

        # Handle known missing physical leaf boundary continuations (e.g. 2Kgs 1:3 on Vol. 1 p506;
        # Jer 6:19 on Vol. 2 p342) before processing the first line on that page.
        leaf_key = (book, pdf_page)
        if leaf_key in MISSING_LEAF_CONTINUATIONS and leaf_key not in applied_leaf_conts:
            applied_leaf_conts.add(leaf_key)
            cont_ch, cont_v = MISSING_LEAF_CONTINUATIONS[leaf_key]
            flush()
            chapter = cont_ch
            cur_ch = cont_ch
            cur_v = cont_v
            cur_page = pdf_page
            report_events.append(
                {
                    "kind": "missing_leaf_continuation",
                    "book": book,
                    "pdf_page": pdf_page,
                    "resumed_osis": f"{book}.{cont_ch}.{cont_v}",
                }
            )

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
        if pm._COLOPHON_RE.match(plain) and len(plain) <= 60 and i >= n - 4:
            report_events.append({"kind": "colophon_stripped", "book": book, "pdf_page": pdf_page, "text": ln})
            continue

        # 1. Chapter heading check
        ch_hit = detect_ot_chapter_heading(
            book, ln, chapter, max_ch, cur_v=cur_v, initial_chapter=initial_chapter
        )
        if ch_hit is not None:
            new_ch, repaired = ch_hit
            # Special case: Esther 10 prints a second `ܩܦܠܐܘܢ : ܝ .` header before 10:4 (AddEsth).
            if book == "Esth" and chapter == 10 and cur_v == 3:
                m_ch_num = pm._CHAPTER_NUM_RE.search(plain)
                if m_ch_num and sn.parse_syriac_numeral(m_ch_num.group(1)) == 10:
                    markers = _peek_ot_markers(book, page_lines, i + 1)
                    clean_ahead = [v for v, _ in markers if v is not None]
                    if clean_ahead and clean_ahead[0] == 4:
                        report_events.append(
                            {
                                "kind": "esther_10_4_subhead_kept",
                                "book": book,
                                "pdf_page": pdf_page,
                                "raw": ln,
                            }
                        )
                        continue
            flush()
            title_buf = []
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
            elif new_ch != chapter + 1 and not (
                chapter == initial_chapter and new_ch == initial_chapter and cur_v is None
            ):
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

        min_prev_v = 2 if book == "Ps" else 4

        # 1b. Vertical gap followed shortly by `1:`/`2:` (missed bold chapter heading)
        if is_large_gap and cur_v is not None and cur_v >= min_prev_v and chapter < max_ch:
            markers = _peek_ot_markers(book, page_lines, i, max_lookahead=14)
            ahead = [v for v, _ in markers if v is not None]
            if (1 in ahead[:2] and 2 in ahead[:4]) or (2 in ahead[:2] and 3 in ahead[:4]):
                flush()
                chapter += 1
                cur_ch = chapter
                cur_v = None
                title_buf = []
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
                if len(plain) <= 22 and ahead and ahead[0] == 1:
                    m_test0 = pm._VERSE_COLON_RE.match(ln) or pm._VERSE_DOT_RE.match(ln)
                    if not (m_test0 and sn.parse_syriac_numeral(m_test0.group(1)) == 1):
                        continue
                m_test = pm._VERSE_COLON_RE.match(ln) or pm._VERSE_DOT_RE.match(ln)
                v_test = sn.parse_syriac_numeral(m_test.group(1)) if m_test else None
                if v_test != 1 and not _OT_BARE_COLON_RE.match(ln) and ahead and ahead[0] == 2:
                    cur_v = 1
                    cur_page = pdf_page
                    cur_buf.append(ln)
                    continue

        if cur_v is None:
            expected_v = (
                initial_verse
                if (initial_verse is not None and chapter == initial_chapter and not verses)
                else 1
            )
        else:
            expected_v = cur_v + 1

        # 2. Primary `<Syriac numeral> : <rest>` verse start
        m_v = _OT_VERSE_COLON_RE.match(ln)
        if m_v:
            raw_num, rest = m_v.group(1), m_v.group(2).strip()
            # Reject garbled chapter-heading fragments like `ܐ0: 2.` that contain no Syriac body text
            if sn.syriac_char_count(rest) == 0:
                continue
            vnum = sn.parse_syriac_numeral(raw_num)
            vnum_dedup = dedup_syriac_numeral(raw_num) if vnum is None or vnum > expected_v + 15 else None
            markers = _peek_ot_markers(book, page_lines, i + 1)
            ahead = [v for v, _ in markers if v is not None]
            nxt = ahead[0] if ahead else None

            # Exact monotonic match
            if vnum == expected_v:
                flush_title()
                flush()
                cur_ch = chapter
                cur_v = vnum
                cur_page = pdf_page
                if rest:
                    cur_buf.append(rest)
                continue

            # Implicit chapter advance: missed chapter heading followed by `ܐ :` (v. 1)
            if vnum == 1 and cur_v is not None and cur_v >= min_prev_v and chapter < max_ch:
                if any(x in (2, 3) for x in ahead[:2]):
                    flush()
                    chapter += 1
                    cur_ch = chapter
                    cur_v = 1
                    cur_page = pdf_page
                    title_buf = []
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
                    title_buf = []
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

            # Check multi-marker anchor confusable repair BEFORE skip if the chain confirms `expected_v`
            vnum_is_confirmed_skip = (
                vnum is not None
                and expected_v < vnum <= expected_v + 15
                and any(x in (vnum + 1, vnum + 2) for x in ahead[:2])
            )
            if not vnum_is_confirmed_skip and is_confusable_ot_numeral(raw_num, expected_v) and _anchor_confirms(
                expected_v, markers, cur_v
            ):
                flush_title()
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

            # Doubled-glyph numeral forward skip (e.g. `ܟܟ:` = 20 after genuine Chronicles MS omission 18–19)
            if (
                vnum_dedup is not None
                and not pm._has_vowel(raw_num)
                and expected_v < vnum_dedup <= expected_v + 15
                and any(x in (vnum_dedup + 1, vnum_dedup + 2) for x in ahead[:2])
            ):
                flush_title()
                flush()
                cur_ch = chapter
                cur_v = vnum_dedup
                cur_page = pdf_page
                report_events.append(
                    {
                        "kind": "verse_num_repaired",
                        "osis": f"{book}.{cur_ch}.{vnum_dedup}",
                        "pdf_page": pdf_page,
                        "raw_num": raw_num,
                        "parsed": vnum,
                        "lookahead": nxt,
                    }
                )
                if rest:
                    cur_buf.append(rest)
                continue

            # Genuine small forward skip (e.g. Peshitta omits a verse or Chronicles MS lacuna)
            if vnum_is_confirmed_skip:
                flush_title()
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

            # Ancient Peshitta transposed verse block (e.g. 2Chr 28:23–25 printed before 28:16–21):
            # accept an unseen vowelless verse number `< expected_v` when lookahead confirms `vnum + 1`!
            if (
                vnum is not None
                and not pm._has_vowel(raw_num)
                and 1 < vnum < expected_v
                and f"{book}.{chapter}.{vnum}" not in seen_osis
                and (vnum + 1 in ahead[:2] or (vnum + 2 in ahead[:2] and vnum + 3 in ahead[:3]))
            ):
                flush_title()
                flush()
                cur_ch = chapter
                cur_v = vnum
                cur_page = pdf_page
                report_events.append(
                    {
                        "kind": "transposed_verse_recovered",
                        "osis": f"{book}.{chapter}.{vnum}",
                        "pdf_page": pdf_page,
                        "expected": expected_v,
                        "lookahead": nxt,
                    }
                )
                if rest:
                    cur_buf.append(rest)
                continue

            # End-of-chapter genuine forward skip when no lookahead remains
            if vnum is not None and expected_v < vnum <= expected_v + 4 and nxt is None:
                flush_title()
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
            elif capture_psalm_titles and book == "Ps":
                if not title_buf:
                    title_page = pdf_page
                title_buf.append(ln)
            continue

        # 3. Bare leading colon (`: <text>` or `:<text>`) when edge numeral was dropped
        m_bare = _OT_BARE_COLON_RE.match(ln)
        if m_bare:
            bare_rest = m_bare.group(1).strip()
            bare_plain = sn.strip_diacritics(bare_rest, keep_seyame=False).strip(" .:܀")
            markers = _peek_ot_markers(book, page_lines, i + 1)
            ahead = [v for v, _ in markers if v is not None]
            nxt = ahead[0] if ahead else None
            # Reject fragmented chapter numeral lines like `:ܒ` immediately before `1:` (e.g. Ezra 2)
            if len(bare_plain) <= 2 and nxt == 1:
                report_events.append(
                    {
                        "kind": "fragmented_heading_numeral_skipped",
                        "book": book,
                        "chapter": chapter,
                        "pdf_page": pdf_page,
                        "raw": ln,
                    }
                )
                continue
            if _anchor_confirms(expected_v, markers, cur_v):
                flush_title()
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
                cur_buf.append(bare_rest)
                continue

        # 4. Secondary `<Syriac numeral> . <rest>` when Kraken read `:` as `.`
        m_dot = pm._VERSE_DOT_RE.match(ln)
        if m_dot:
            raw_num, rest = m_dot.group(1), m_dot.group(2).strip()
            if not pm._has_vowel(raw_num):
                vnum = sn.parse_syriac_numeral(raw_num)
                if vnum == expected_v or is_confusable_ot_numeral(raw_num, expected_v):
                    markers = _peek_ot_markers(book, page_lines, i + 1)
                    if _anchor_confirms(expected_v, markers, cur_v):
                        flush_title()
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
        m_sp = pm._VERSE_SPACE_RE.match(ln)
        if m_sp and expected_v >= 10:
            raw_num, rest = m_sp.group(1), m_sp.group(2).strip()
            if sn.parse_syriac_numeral(raw_num) == expected_v:
                markers = _peek_ot_markers(book, page_lines, i + 1)
                if _anchor_confirms(expected_v, markers, cur_v):
                    flush_title()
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

        # 5. Continuation line inside current verse (or Psalm superscription before v.1)
        if cur_v is not None:
            cur_buf.append(ln)
        elif capture_psalm_titles and book == "Ps":
            if not title_buf:
                title_page = pdf_page
            title_buf.append(ln)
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


def extract_book_lines(
    by_page: Dict[int, Dict[str, Any]],
    sp: int,
    sy: Optional[int],
    ep: int,
    ey: Optional[int],
) -> List[Tuple[int, int, str, str]]:
    """Extract ordered `(pdf_page, y, col, text)` lines across `[sp..ep]`, cleanly slicing
    shared mid-page book-transition pages at `sy`/`ey` and ordering right-column before left-column."""
    book_lines: List[Tuple[int, int, str, str]] = []
    for pnum in range(sp, ep + 1):
        cp = by_page[pnum]
        img_h = cp.get("image_size", [0, 0])[1]
        y_top = (cp.get("column_rule") or {}).get("y_top", 0)
        filtered: List[Dict[str, Any]] = []
        for lo in cp.get("lines", []):
            ly = lo.get("y", 0)
            if pnum == sp and sy is not None and ly < sy:
                continue
            if pnum == ep and ey is not None and ly >= ey:
                continue
            if is_ot_noise_line(lo, img_h):
                continue
            # On full-page book-opening pages (`pnum == sp` and `sy is None`), skip left-column
            # fragments of the ornamental book title banner sitting above the two-column body.
            if pnum == sp and sy is None and lo.get("col") == "left" and img_h > 0:
                lh = lo.get("h", 0)
                if (y_top > int(0.30 * img_h) and ly < y_top - 180) or (
                    ly < int(0.36 * img_h) and lh >= 165
                ):
                    continue
            filtered.append(lo)
        # Guarantee RTL two-column order within the filtered slice (essential for shared pages!)
        filtered.sort(
            key=lambda lo: (
                0 if lo.get("col") == "right" else (1 if lo.get("col") == "left" else 2),
                lo.get("y", 0),
            )
        )
        for lo in filtered:
            book_lines.append((pnum, lo.get("y", -1), lo.get("col", ""), lo["text"]))
    return book_lines


def load_corrections_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Read a canonical Book Lead `*.corrections.jsonl` file (`op: 'text'` / `op: 'listed'`)."""
    if not path.is_file():
        return []
    ops: List[Dict[str, Any]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        obj = json.loads(line)
        op_kind = obj.get("op")
        if op_kind not in ("text", "listed"):
            raise ValueError(f"{path}:{lineno}: unsupported op {op_kind!r} (expected 'text' or 'listed')")
        ops.append(obj)
    return ops


def apply_corrections_jsonl(
    verses: List[Tuple[str, str, int]],
    ops: Sequence[Dict[str, Any]],
    *,
    volume: Optional[str] = None,
) -> Tuple[List[Tuple[str, str, int]], Dict[str, Any]]:
    """Apply canonical `*.corrections.jsonl` (`op: 'text'` / `op: 'listed'`) operations to
    a parsed verse list.

    Supported op semantics:
      - `op: "text"`:
        * If `before` is non-empty and occurs in `osis`, replaces `before` with `after`
          (exact substring match when `exact` is not False; or full-verse replacement when
          `before == "*"` or `full_verse: true`).
        * Optional `insert_after` / `split_into`: `{osis, text, pdf_page}` inserts or updates
          an accompanying verse (e.g. when splitting a cross-column merged line).
      - `op: "listed"`:
        * If `kind == "ms-omission"` or `kind == "editorial-note"` (documentary ledger entry),
          no verse text is fabricated; the entry is counted under `documented_omissions`.
        * If `osis` and `now` are non-empty (e.g. Urmia 1913 replacement for a physically missing
          Mosul leaf), inserts or updates `(osis, now, pdf_page)` at `after_osis` / `before_osis`
          (or replaces existing `osis` in place if `replace_existing` is True).
    """
    by_osis: Dict[str, Tuple[str, int]] = {o: (t, p) for o, t, p in verses}
    order: List[str] = [o for o, _, _ in verses]

    stats: Dict[str, Any] = {
        "text_ops_applied": 0,
        "listed_restorations_applied": 0,
        "documented_omissions": 0,
        "skipped_other_volume": 0,
        "unmatched_ops": [],
    }

    for op in ops:
        op_vol = op.get("volume")
        if volume is not None and op_vol is not None and op_vol != volume:
            stats["skipped_other_volume"] += 1
            continue

        kind = op["op"]
        if kind == "text":
            osis = op["osis"]
            before = op.get("before", "")
            after = op.get("after", "")
            if osis not in by_osis:
                if op.get("create_if_missing") and after:
                    cleaned, _ = pm.clean_verse_text(after)
                    pg = int(op.get("pdf_page", 0))
                    anchor = op.get("after_osis")
                    if anchor and anchor in order:
                        order.insert(order.index(anchor) + 1, osis)
                    else:
                        order.append(osis)
                    by_osis[osis] = (cleaned, pg)
                    stats["text_ops_applied"] += 1
                else:
                    stats["unmatched_ops"].append({"op": "text", "osis": osis, "reason": "osis_missing"})
                continue

            cur_text, cur_pg = by_osis[osis]
            new_pg = int(op.get("pdf_page", cur_pg))
            if op.get("full_verse") or before == "*":
                new_text = after
            elif before:
                if before not in cur_text:
                    stats["unmatched_ops"].append({"op": "text", "osis": osis, "reason": "before_not_found"})
                    continue
                new_text = cur_text.replace(before, after, 1)
            else:
                new_text = after
            cleaned, _ = pm.clean_verse_text(new_text)
            by_osis[osis] = (cleaned, new_pg)
            stats["text_ops_applied"] += 1

            # Optional split/companion verse insertion (e.g. cross-column merge split)
            extra = op.get("split_into")
            if isinstance(extra, dict) and extra.get("osis") and extra.get("text"):
                ex_osis = extra["osis"]
                ex_clean, _ = pm.clean_verse_text(extra["text"])
                ex_pg = int(extra.get("pdf_page", new_pg))
                if ex_osis in by_osis:
                    by_osis[ex_osis] = (ex_clean, ex_pg)
                else:
                    anchor = extra.get("after_osis", osis)
                    idx = order.index(anchor) + 1 if anchor in order else len(order)
                    order.insert(idx, ex_osis)
                    by_osis[ex_osis] = (ex_clean, ex_pg)

        elif kind == "listed":
            subkind = op.get("kind", "")
            if subkind in ("ms-omission", "editorial-note"):
                stats["documented_omissions"] += 1
                continue

            osis = op.get("osis")
            now_text = op.get("now", "")
            if not osis or not now_text:
                stats["documented_omissions"] += 1
                continue

            cleaned, _ = pm.clean_verse_text(now_text)
            pg = int(op.get("pdf_page", 0))
            if osis in by_osis:
                if op.get("prepend"):
                    old_txt, old_pg = by_osis[osis]
                    combined, _ = pm.clean_verse_text(f"{cleaned} {old_txt}")
                    by_osis[osis] = (combined, pg or old_pg)
                else:
                    by_osis[osis] = (cleaned, pg or by_osis[osis][1])
            else:
                after_osis = op.get("after_osis")
                before_osis = op.get("before_osis")
                if after_osis and after_osis in order:
                    order.insert(order.index(after_osis) + 1, osis)
                elif before_osis and before_osis in order:
                    order.insert(order.index(before_osis), osis)
                else:
                    order.append(osis)
                by_osis[osis] = (cleaned, pg)
            stats["listed_restorations_applied"] += 1

    out = [(o, by_osis[o][0], by_osis[o][1]) for o in order if o in by_osis]
    return out, stats


def write_ot_tsv(
    verses: Sequence[Tuple[str, str, int]],
    out_path: Path,
    *,
    volume_label: str,
    source_desc: str,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = [
        f"# Syriac Peshitta Old Testament + Deuterocanon ({volume_label}; Pure Public Domain)",
        f"# Source: {source_desc}",
        "# OCR: Kraken 7.2 + Apache-2.0 mosul_east_syriac.safetensors (Zenodo 10.5281/zenodo.24615674); zero SEDRA/ETCBC/CAL data.",
        "# Columns: osis<TAB>text<TAB>pdf_page",
    ]
    lines = header + [f"{osis}\t{text}\t{pg}" for osis, text, pg in verses]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _syriac_density(texts: Iterable[str]) -> Tuple[int, int, float]:
    """Return `(syriac_chars, non_syriac_letters_digits, syriac_density_ratio)`."""
    syr = 0
    other = 0
    for txt in texts:
        for ch in txt:
            cp = ord(ch)
            if 0x0700 <= cp <= 0x074F:
                syr += 1
            elif ch.isalnum():
                other += 1
    total = syr + other
    ratio = round(syr / total, 6) if total > 0 else 0.0
    return syr, other, ratio


def _load_kjv_counts() -> Dict[str, Dict[int, int]]:
    out: Dict[str, Dict[int, int]] = collections.defaultdict(dict)
    kjv_path = REPO / "data" / "scripture" / "kjv-versification.tsv"
    if not kjv_path.is_file():
        return out
    for ln in kjv_path.read_text(encoding="utf-8").splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        bk, rest = ln.split("\t", 1)
        for spec in rest.split():
            c_s, m_s = spec.split(":")
            out[bk][int(c_s)] = int(m_s)
    # Mirror AddEsth chapters 10..16 onto Esth for Vulgate/Mosul-style Esth 1..16 audit
    if "AddEsth" in out:
        for c, mv in out["AddEsth"].items():
            if c > 10:
                out["Esth"][c] = mv
    return out


def audit_ot_verses(
    verses: Sequence[Tuple[str, str, int]],
    books: Sequence[str],
    *,
    original_sqlite: Optional[Path] = None,
    volume_map: Optional[Dict[str, str]] = None,
    corrections_ops: Sequence[Dict[str, Any]] = (),
) -> Dict[str, Any]:
    """Produce a comprehensive per-book QA audit comparing Mosul OT + Deuterocanon verses
    against KJV versification and optional `original.sqlite` (`hb`, `lxx`, `vul`)."""
    kjv_ch = _load_kjv_counts()
    hb_by_b: Dict[str, int] = collections.Counter()
    lxx_by_b: Dict[str, int] = collections.Counter()
    vul_by_b: Dict[str, int] = collections.Counter()
    if original_sqlite and original_sqlite.is_file():
        con = sqlite3.connect(f"file:{original_sqlite}?mode=ro", uri=True)
        for layer, ctr in (("hb", hb_by_b), ("lxx", lxx_by_b), ("vul", vul_by_b)):
            for (r,) in con.execute("SELECT ref FROM verse WHERE layer = ?", (layer,)):
                ctr[r.split(".")[0]] += 1
        con.close()

    by_book_verses: Dict[str, List[Tuple[str, str, int]]] = collections.defaultdict(list)
    for item in verses:
        by_book_verses[item[0].split(".")[0]].append(item)

    by_book: List[Dict[str, Any]] = []
    canonical_verses = 0
    deut_verses = 0
    for b in books:
        bvs = by_book_verses[b]
        chs = sorted({int(o.split(".")[1]) for o, _, _ in bvs})
        exp_ch = EXPECTED_OT_CHAPTERS.get(b, 0)
        missing_chs = [c for c in range(1, exp_ch + 1) if c not in chs]
        kjv_total = sum(kjv_ch[b].values()) if b in kjv_ch else 0
        syr_c, other_c, density = _syriac_density(t for _, t, _ in bvs)

        # Count Deuterocanon additions inside Esth (10:4..16:24) and Dan (3:24..90, 13..14)
        is_deut = b in DEUTEROCANON_BOOKS
        if is_deut:
            deut_verses += len(bvs)
        else:
            canonical_verses += len(bvs)

        ref_n = (
            vul_by_b.get(b, 0)
            if (is_deut or b in ("Esth", "Dan"))
            else (hb_by_b.get(b, 0) or kjv_total)
        )
        by_book.append(
            {
                "book": b,
                "volume": (volume_map or {}).get(b, "vol1" if b in VOL1_BOOKS else "vol2"),
                "section": "deuterocanon" if is_deut else "ot",
                "expected_chapters": exp_ch,
                "syr_chapters": len(chs),
                "missing_chapters": missing_chs,
                "syr_verses": len(bvs),
                "kjv_verses": kjv_total,
                "hb_verses": hb_by_b.get(b, 0),
                "lxx_verses": lxx_by_b.get(b, 0),
                "vul_verses": vul_by_b.get(b, 0),
                "delta_vs_ref": len(bvs) - ref_n if ref_n else 0,
                "syriac_chars": syr_c,
                "non_syriac_alnum": other_c,
                "syriac_density": density,
            }
        )

    short_verses = [
        {"osis": osis, "pdf_page": pg, "syr_chars": sn.syriac_char_count(txt), "text": txt}
        for osis, txt, pg in verses
        if sn.syriac_char_count(txt) < 8
    ]
    long_verses = [
        {"osis": osis, "pdf_page": pg, "syr_chars": sn.syriac_char_count(txt), "text": txt[:120]}
        for osis, txt, pg in verses
        if sn.syriac_char_count(txt) > 650
    ]

    total_syr_c, total_other_c, total_density = _syriac_density(t for _, t, _ in verses)

    # Summarize Deuterocanon additions inside canonical Esther & Daniel
    add_esth_count = sum(
        1 for o, _, _ in verses
        if o.startswith("Esth.") and (int(o.split(".")[1]) >= 11 or (int(o.split(".")[1]) == 10 and int(o.split(".")[2]) >= 4))
    )
    dan_add_count = sum(
        1 for o, _, _ in verses
        if o.startswith("Dan.") and (
            int(o.split(".")[1]) in (13, 14)
            or (int(o.split(".")[1]) == 3 and 24 <= int(o.split(".")[2]) <= 90)
        )
    )
    bar6_count = sum(1 for o, _, _ in verses if o.startswith("Bar.6."))

    ms_omissions = [
        {
            "osis": op.get("osis", ""),
            "note": op.get("note", op.get("why", "")),
            "source": op.get("source", ""),
        }
        for op in corrections_ops
        if op.get("op") == "listed" and op.get("kind") in ("ms-omission", "editorial-note")
    ]

    return {
        "syr_total": len(verses),
        "books_count": len(books),
        "canonical_ot_books": sum(1 for b in books if b not in DEUTEROCANON_BOOKS),
        "deuterocanon_books": sum(1 for b in books if b in DEUTEROCANON_BOOKS),
        "canonical_ot_verses": canonical_verses,
        "deuterocanon_book_verses": deut_verses,
        "deuterocanon_additions": {
            "AddEsth_in_Esth_10_4_to_16": add_esth_count,
            "PrAzar_Sus_Bel_in_Dan": dan_add_count,
            "EpJer_in_Bar_6": bar6_count,
        },
        "total_syriac_chars": total_syr_c,
        "total_non_syriac_alnum": total_other_c,
        "overall_syriac_density": total_density,
        "short_verses": short_verses,
        "long_verses": long_verses,
        "documented_ms_omissions": ms_omissions,
        "by_book": by_book,
    }


def _load_pages(pages_dir: Path, start_p: int, end_p: int, label: str) -> Dict[int, Dict[str, Any]]:
    by_page: Dict[int, Dict[str, Any]] = {}
    missing: List[int] = []
    for pnum in range(start_p, end_p + 1):
        ckpt = pages_dir / f"p{pnum:04d}.json"
        if not ckpt.is_file():
            missing.append(pnum)
            continue
        by_page[pnum] = json.loads(ckpt.read_text(encoding="utf-8"))
    if missing:
        raise FileNotFoundError(f"{label} missing {len(missing)} checkpoints: {missing[:20]}")
    return by_page


def parse_vol1(
    pages_dir: Path,
    *,
    corrections_ops: Sequence[Dict[str, Any]] = (),
    original_sqlite: Optional[Path] = None,
) -> Tuple[List[Tuple[str, str, int]], Dict[str, Any]]:
    by_page = _load_pages(pages_dir, 19, 728, "Vol. 1")
    all_verses: List[Tuple[str, str, int]] = []
    events: List[Dict[str, Any]] = []
    for book, sp, sy, ep, ey in MOSUL_VOL1_SPANS:
        blines = extract_book_lines(by_page, sp, sy, ep, ey)
        bvs = parse_ot_book_lines(book, blines, report_events=events)
        all_verses.extend(bvs)

    corr_stats: Dict[str, Any] = {}
    if corrections_ops:
        all_verses, corr_stats = apply_corrections_jsonl(all_verses, corrections_ops, volume="vol1")

    books = list(VOL1_BOOKS)
    report = {
        "volume": "vol1",
        "pages_parsed": len(by_page),
        "books_parsed": len(books),
        "total_verses": len(all_verses),
        "corrections": corr_stats,
        "event_counts": dict(collections.Counter(e["kind"] for e in events)),
        "audit": audit_ot_verses(
            all_verses, books, original_sqlite=original_sqlite, corrections_ops=corrections_ops
        ),
        "events": events,
    }
    return all_verses, report


def parse_vol2(
    pages_dir: Path,
    *,
    corrections_ops: Sequence[Dict[str, Any]] = (),
    original_sqlite: Optional[Path] = None,
    include_2bar: bool = False,
) -> Tuple[List[Tuple[str, str, int]], Dict[str, Any]]:
    by_page = _load_pages(pages_dir, 13, 691, "Vol. 2")
    all_verses: List[Tuple[str, str, int]] = []
    events: List[Dict[str, Any]] = []
    spans = list(MOSUL_VOL2_SPANS)
    if include_2bar:
        spans.append(MOSUL_VOL2_2BAR_SPAN)

    for book, sp, sy, ep, ey, ich, mch in spans:
        blines = extract_book_lines(by_page, sp, sy, ep, ey)
        init_v = 73 if book == "2Bar" else None
        bvs = parse_ot_book_lines(
            book,
            blines,
            report_events=events,
            initial_chapter=ich,
            max_chapter=mch,
            initial_verse=init_v,
        )
        all_verses.extend(bvs)

    # Also audit Mosul's First Epistle of Baruch (2Bar 78–87) even when not included in primary TSV
    ep_bar_info: Dict[str, Any] = {}
    if not include_2bar:
        b2_events: List[Dict[str, Any]] = []
        bk, sp, sy, ep, ey, ich, mch = MOSUL_VOL2_2BAR_SPAN
        b2_lines = extract_book_lines(by_page, sp, sy, ep, ey)
        b2_verses = parse_ot_book_lines(
            bk, b2_lines, report_events=b2_events, initial_chapter=ich, max_chapter=mch, initial_verse=73
        )
        ep_bar_info = {
            "note": "Mosul Vol. 2 pp. 425–429 prints the Peshitta First Epistle of Baruch (2 Baruch 78–87, numbered 73–81 following EpJer 1–72); excluded from canonical 73-book TSV unless --include-2bar is passed.",
            "pdf_pages": [sp, ep],
            "sections_parsed": len(b2_verses),
            "refs": [o for o, _, _ in b2_verses],
        }

    corr_stats: Dict[str, Any] = {}
    if corrections_ops:
        all_verses, corr_stats = apply_corrections_jsonl(all_verses, corrections_ops, volume="vol2")

    books = list(VOL2_BOOKS) + (["2Bar"] if include_2bar else [])
    report = {
        "volume": "vol2",
        "pages_parsed": len(by_page),
        "books_parsed": len(books),
        "total_verses": len(all_verses),
        "corrections": corr_stats,
        "peshitta_2bar_appendix": ep_bar_info,
        "event_counts": dict(collections.Counter(e["kind"] for e in events)),
        "audit": audit_ot_verses(
            all_verses, books, original_sqlite=original_sqlite, corrections_ops=corrections_ops
        ),
        "events": events,
    }
    return all_verses, report


def main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser(
        description="Parse Mosul 1887–1888 OT + Deuterocanon OCR checkpoints into clean NFC TSVs & QA report."
    )
    ap.add_argument("--volume", choices=("vol1", "vol2", "both"), default="both")
    ap.add_argument("--data-dir", type=Path, default=None, help="Root of syriac-peshitta data ($SYRPESHITTA_DATA)")
    ap.add_argument("--vol1-pages-dir", type=Path, default=None)
    ap.add_argument("--vol2-pages-dir", type=Path, default=None)
    ap.add_argument(
        "--corrections",
        type=Path,
        default=REPO / "cc0" / "scripture" / "syriac-peshitta" / "peshitta-ot-mosul.corrections.jsonl",
        help="Canonical Classic Car Restoration *.corrections.jsonl ledger (op: text / listed)",
    )
    ap.add_argument("--original-sqlite", type=Path, default=None, help="Optional original.sqlite for HB/LXX/Vul QA")
    ap.add_argument(
        "--out-vol1",
        type=Path,
        default=REPO / "cc0" / "scripture" / "syriac-peshitta" / "peshitta-ot1-mosul1887.tsv",
    )
    ap.add_argument(
        "--out-vol2",
        type=Path,
        default=REPO / "cc0" / "scripture" / "syriac-peshitta" / "peshitta-ot2-mosul1888.tsv",
    )
    ap.add_argument(
        "--qa-report",
        type=Path,
        default=HERE / "data" / "mosul-ot-qa-report.json",
        help="Per-book completeness & anomaly QA report JSON",
    )
    ap.add_argument(
        "--combined-out-dir",
        type=Path,
        default=None,
        help="Optional out-of-repo directory ($SYRPESHITTA_OUT) to emit combined >5 MiB OT and OT+NT TSVs",
    )
    ap.add_argument(
        "--nt-tsv",
        type=Path,
        default=REPO / "data" / "scripture" / "peshitta-nt-mosul1891.tsv",
        help="Optional NT TSV to concatenate into combined peshitta-mosul-1887-1891.tsv",
    )
    ap.add_argument("--include-2bar", action="store_true", help="Include Peshitta 2 Baruch 78–87 appendix in Vol. 2 TSV")
    args = ap.parse_args(argv)

    data_dir = args.data_dir or Path(os.environ.get("SYRPESHITTA_DATA", HERE / ".data")).expanduser()
    combined_dir = args.combined_out_dir
    if combined_dir is None and os.environ.get("SYRPESHITTA_OUT"):
        combined_dir = Path(os.environ["SYRPESHITTA_OUT"]).expanduser()

    corr_ops = load_corrections_jsonl(args.corrections) if args.corrections and args.corrections.is_file() else []

    verses1: List[Tuple[str, str, int]] = []
    verses2: List[Tuple[str, str, int]] = []
    rep1: Optional[Dict[str, Any]] = None
    rep2: Optional[Dict[str, Any]] = None

    if args.volume in ("vol1", "both"):
        pdir1 = args.vol1_pages_dir or (data_dir / "ocr-out" / "mosul-vol1-ot" / "pages")
        verses1, rep1 = parse_vol1(pdir1, corrections_ops=corr_ops, original_sqlite=args.original_sqlite)
        write_ot_tsv(
            verses1,
            args.out_vol1,
            volume_label="Mosul 1887 Vol. 1, Dominican Press",
            source_desc=(
                "Internet Archive bibliasacrajuxta01unse.pdf (Princeton Theological Seminary Library, "
                "sha256 37efd5760f6fd082ad6910bea937a2b5f7c01a37ba7f2b7aee79634befdc3a3c); "
                "missing physical leaf pp. 488–489 (1Kgs 22:23–2Kgs 1:3) restored from Urmia 1913 "
                "oldtestamentins00lond.pdf pp. 237–238 per peshitta-ot-mosul.corrections.jsonl"
            ),
        )
        print(
            f"Vol 1: {rep1['pages_parsed']} pp -> {rep1['books_parsed']} books, "
            f"{rep1['total_verses']} verses ({args.out_vol1.stat().st_size / 1e6:.2f} MB) -> {args.out_vol1}",
            flush=True,
        )

    if args.volume in ("vol2", "both"):
        pdir2 = args.vol2_pages_dir or (data_dir / "ocr-out" / "mosul-vol2-ot" / "pages")
        verses2, rep2 = parse_vol2(
            pdir2,
            corrections_ops=corr_ops,
            original_sqlite=args.original_sqlite,
            include_2bar=args.include_2bar,
        )
        write_ot_tsv(
            verses2,
            args.out_vol2,
            volume_label="Mosul 1888 Vol. 2, Dominican Press",
            source_desc=(
                "Internet Archive bibliasacrajuxta02unse.pdf (Princeton Theological Seminary Library, "
                "sha256 d90169a8033de09ce3d95796db9746ae9876e13dc9c8897704f237489025b719); "
                "missing physical leaf pp. 330–331 (Jer 5:10–6:19) restored from Urmia 1913 "
                "oldtestamentins00lond.pdf pp. 434–435 per peshitta-ot-mosul.corrections.jsonl"
            ),
        )
        print(
            f"Vol 2: {rep2['pages_parsed']} pp -> {rep2['books_parsed']} books, "
            f"{rep2['total_verses']} verses ({args.out_vol2.stat().st_size / 1e6:.2f} MB) -> {args.out_vol2}",
            flush=True,
        )

    combined_verses = verses1 + verses2
    books_covered: List[str] = []
    if rep1 is not None:
        books_covered.extend(VOL1_BOOKS)
    if rep2 is not None:
        books_covered.extend(VOL2_BOOKS)
        if args.include_2bar:
            books_covered.append("2Bar")

    combined_audit = audit_ot_verses(
        combined_verses,
        books_covered,
        original_sqlite=args.original_sqlite,
        corrections_ops=corr_ops,
    )

    qa_report: Dict[str, Any] = {
        "edition": "Mosul Peshitta OT + Deuterocanon (Dominican Press, 1887–1888)",
        "pages_parsed": (rep1["pages_parsed"] if rep1 else 0) + (rep2["pages_parsed"] if rep2 else 0),
        "vol1_pages": rep1["pages_parsed"] if rep1 else 0,
        "vol2_pages": rep2["pages_parsed"] if rep2 else 0,
        "books_parsed": len(books_covered),
        "total_verses": len(combined_verses),
        "corrections_ledger": str(args.corrections.relative_to(REPO)) if args.corrections and args.corrections.is_relative_to(REPO) else str(args.corrections or ""),
        "vol1_corrections": rep1["corrections"] if rep1 else {},
        "vol2_corrections": rep2["corrections"] if rep2 else {},
        "vol1_event_counts": rep1["event_counts"] if rep1 else {},
        "vol2_event_counts": rep2["event_counts"] if rep2 else {},
        "peshitta_2bar_appendix": rep2["peshitta_2bar_appendix"] if rep2 else {},
        "audit": combined_audit,
    }
    if args.qa_report:
        args.qa_report.parent.mkdir(parents=True, exist_ok=True)
        args.qa_report.write_text(json.dumps(qa_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"QA report -> {args.qa_report}", flush=True)

    # Optionally emit >5 MiB combined OT and full-Bible (OT+NT) TSVs outside the repository
    if combined_dir is not None and verses1 and verses2:
        combined_dir.mkdir(parents=True, exist_ok=True)
        ot_all_path = combined_dir / "peshitta-ot-mosul1887.tsv"
        write_ot_tsv(
            combined_verses,
            ot_all_path,
            volume_label="Mosul 1887–1888 Vols. 1–2, Dominican Press",
            source_desc="Combined Mosul 1887 Vol. 1 + Mosul 1888 Vol. 2 (with Urmia 1913 leaf restorations)",
        )
        print(f"Combined OT -> {ot_all_path} ({ot_all_path.stat().st_size / 1e6:.2f} MB)", flush=True)

        if args.nt_tsv and args.nt_tsv.is_file():
            nt_rows: List[Tuple[str, str, int]] = []
            for raw in args.nt_tsv.read_text(encoding="utf-8").splitlines():
                if not raw.strip() or raw.startswith("#"):
                    continue
                parts = raw.split("\t")
                nt_rows.append((parts[0], parts[1], int(parts[2]) if len(parts) > 2 else 0))
            full_path = combined_dir / "peshitta-mosul-1887-1891.tsv"
            write_ot_tsv(
                combined_verses + nt_rows,
                full_path,
                volume_label="Mosul 1887–1891 Complete Bible (OT + Deuterocanon + NT)",
                source_desc="Combined Mosul 1887 Vol. 1 + 1888 Vol. 2 + 1891 Vol. 3 NT",
            )
            print(f"Combined OT+NT -> {full_path} ({full_path.stat().st_size / 1e6:.2f} MB)", flush=True)

    print(
        f"Summary: {qa_report['pages_parsed']} pages -> {qa_report['books_parsed']} books "
        f"({combined_audit['canonical_ot_books']} canonical OT + {combined_audit['deuterocanon_books']} Deuterocanon), "
        f"{qa_report['total_verses']} verses, Syriac density={combined_audit['overall_syriac_density']:.4%}, "
        f"short={len(combined_audit['short_verses'])}, long={len(combined_audit['long_verses'])}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
