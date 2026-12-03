#!/usr/bin/env python3
"""Parsers & EN↔Original section_ref aligners for Early Non-Christian Historians.

Reads cached, SHA-256 verified files from a local sources directory and emits
normalized `ParsedPassage` records with canonical `section_ref` keys aligned
between English Worldwide-PD translations and Greek/Latin originals.

Python 3.9+ standard library only.
"""
from __future__ import annotations

import html as html_mod
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from metadata import PHILO_TREATISES

TEI_NS = "http://www.tei-c.org/ns/1.0"
NS = {"t": TEI_NS}

ROMAN_VAL = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


@dataclass
class ParsedPassage:
    work_id: str
    section_ref: str
    text: str
    language: str
    sub_work: Optional[str] = None
    alt_refs: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Generic text & HTML helpers
# ---------------------------------------------------------------------------


def clean_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    s = s.replace("\u00a0", " ").replace("\u2060", "")
    s = re.sub(r"[ \t\r\n]+", " ", s)
    return s.strip()


def read_text_auto(path: Path, prefer_latin1: bool = False) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    elif prefer_latin1:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def strip_pg_boilerplate(text: str) -> str:
    m_start = re.search(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\*\*\*", text, re.I)
    if m_start:
        text = text[m_start.end():]
    m_end = re.search(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\*\*\*", text, re.I)
    if m_end:
        text = text[:m_end.start()]
    return text.strip()


def strip_html_tags(raw_html: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</?(?:p|div|h[1-6]|li|tr|blockquote|hr)[^>]*>", "\n\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html_mod.unescape(s)
    return s


def roman_to_int(s: str) -> Optional[int]:
    s = re.sub(r"[^IVXLCDM]", "", s.upper())
    if not s:
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        v = ROMAN_VAL.get(ch)
        if v is None:
            return None
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    return total if total > 0 else None


def _cognate_stems(s: str) -> set:
    toks = re.findall(r"[A-Za-z]{4,}", s)
    return {t[:4].lower() for t in toks}


def align_paragraphs_to_sections(
    en_paras: Sequence[str],
    orig_sections: Sequence[Tuple[str, str]],
    max_span: int = 8,
) -> List[Tuple[str, str]]:
    """Monotonic DP mapping English paragraphs onto canonical original-language section keys."""
    M = len(orig_sections)
    N = len(en_paras)
    if M == 0 or N == 0:
        return []
    if N < M:
        # Fewer EN paragraphs than original sections: proportional assignment without dropping text.
        out: List[Tuple[str, str]] = []
        for idx, p in enumerate(en_paras):
            oi = min(M - 1, int(idx * M / N))
            out.append((orig_sections[oi][0], clean_text(p)))
        return out

    o_lens = [max(1, len(t)) for _, t in orig_sections]
    e_lens = [max(1, len(p)) for p in en_paras]
    ratio = sum(e_lens) / max(1, sum(o_lens))
    o_stems = [_cognate_stems(t) for _, t in orig_sections]
    e_stems = [_cognate_stems(p) for p in en_paras]

    eff_max = max(max_span, (N // max(1, M)) + 5)
    NEG = -1e18
    dp = [[NEG] * (N + 1) for _ in range(M + 1)]
    back = [[1] * (N + 1) for _ in range(M + 1)]
    dp[0][0] = 0.0

    for i in range(1, M + 1):
        ls = o_stems[i - 1]
        expected = o_lens[i - 1] * ratio
        min_j = i
        max_j = min(N, N - (M - i))
        for j in range(min_j, max_j + 1):
            best = NEG
            best_k = 1
            comb_len = 0
            comb_stems: set = set()
            hi_k = min(eff_max, j - (i - 1))
            for k in range(1, hi_k + 1):
                comb_len += e_lens[j - k]
                comb_stems |= e_stems[j - k]
                prev = dp[i - 1][j - k]
                if prev <= NEG / 2:
                    continue
                ov = len(ls & comb_stems)
                len_pen = abs(comb_len - expected) / max(120.0, expected)
                score = prev + ov * 2.5 - len_pen * 3.0
                if score > best:
                    best = score
                    best_k = k
            dp[i][j] = best
            back[i][j] = best_k

    spans: List[Tuple[str, str]] = []
    j = N
    for i in range(M, 0, -1):
        k = back[i][j]
        merged = clean_text(" ".join(en_paras[j - k : j]))
        spans.append((orig_sections[i - 1][0], merged))
        j -= k
    spans.reverse()
    return spans


# ---------------------------------------------------------------------------
# Generic TEI XML text extractor (PerseusDL & First1KGreek)
# ---------------------------------------------------------------------------

# NOTE: Intentionally do NOT skip `<del>` because Niese's Perseus TEI wraps
# disputed/bracketed historical passages such as the Testimonium Flavianum
# (Josephus Ant. 18.63-64) in `<del>`.
_SKIP_TEI_TAGS = {
    f"{{{TEI_NS}}}note",
    f"{{{TEI_NS}}}bibl",
    f"{{{TEI_NS}}}pb",
    f"{{{TEI_NS}}}fw",
    f"{{{TEI_NS}}}app",
    f"{{{TEI_NS}}}rdg",
    f"{{{TEI_NS}}}head",
    f"{{{TEI_NS}}}label",
    f"{{{TEI_NS}}}ref",
}


def tei_elem_text(elem: ET.Element, skip_tags: Optional[set] = None) -> str:
    skip = skip_tags if skip_tags is not None else _SKIP_TEI_TAGS
    parts: List[str] = []

    def walk(node: ET.Element) -> None:
        if node.tag in skip:
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(elem)
    return clean_text("".join(parts))


def _dedupe_passages(passages: List[ParsedPassage]) -> List[ParsedPassage]:
    """Merge or disambiguate any duplicate (work_id, section_ref) keys deterministically."""
    by_key: Dict[Tuple[str, str, str], ParsedPassage] = {}
    order: List[Tuple[str, str, str]] = []
    for p in passages:
        txt = clean_text(p.text)
        if not txt:
            continue
        p.text = txt
        k = (p.work_id, p.language, p.section_ref)
        if k not in by_key:
            by_key[k] = p
            order.append(k)
        else:
            existing = by_key[k]
            if txt not in existing.text:
                existing.text = clean_text(existing.text + " " + txt)
    return [by_key[k] for k in order]


# ---------------------------------------------------------------------------
# 1. Flavius Josephus (Whiston EN + Niese GRC with Whiston↔Niese alignment)
# ---------------------------------------------------------------------------


def _format_niese_ref(book: Optional[str], nums: List[int]) -> str:
    if not nums:
        return book or "0"
    lo, hi = min(nums), max(nums)
    rng = f"{lo}" if lo == hi else f"{lo}-{hi}"
    return f"{book}.{rng}" if book else rng


def parse_josephus_grc_with_map(
    path: Path,
    work_id: str,
    has_books: bool,
    has_whiston_chapters: bool,
) -> Tuple[List[ParsedPassage], Dict[str, Tuple[str, List[int]]]]:
    """Parse Perseus Niese Josephus XML grouped by Whiston unit, stamped with canonical Niese section_ref.

    Returns (greek_passages, whiston_key -> (niese_section_ref, niese_section_nums)).
    """
    root = ET.parse(path).getroot()
    body = root.find(".//t:text/t:body", NS)
    if body is None:
        return [], {}

    # Walk books (or whole body if no books, e.g. Life)
    if has_books:
        book_divs = body.findall(".//t:div[@type='textpart'][@subtype='book']", NS)
    else:
        book_divs = [body]

    grouped_texts: Dict[str, List[str]] = {}
    grouped_niese: Dict[str, List[int]] = {}
    grouped_book: Dict[str, Optional[str]] = {}
    order: List[str] = []

    for bdiv in book_divs:
        bk = bdiv.attrib.get("n") if has_books else None
        cur_wch = "0"
        cur_wsec = "0"
        # Walk elements in document order so both sibling <milestone> tags (as in War/Apion/Life)
        # and nested <milestone> tags inside <div subtype="section"> (as in Antiquities) are tracked.
        for elem in bdiv.iter():
            if elem.tag == f"{{{TEI_NS}}}milestone":
                unit = elem.attrib.get("unit", "")
                val = (elem.attrib.get("n") or "").strip()
                if unit == "Whiston_chapter" and val:
                    cur_wch = "0" if val.lower().startswith("pr") else val
                elif unit == "Whiston_section" and val:
                    cur_wsec = val
                continue

            if elem.tag == f"{{{TEI_NS}}}div" and elem.attrib.get("type") == "textpart" and elem.attrib.get("subtype") == "section":
                # Also check milestones directly inside this section BEFORE extracting text
                for ms in elem.findall(".//t:milestone", NS):
                    unit = ms.attrib.get("unit", "")
                    val = (ms.attrib.get("n") or "").strip()
                    if unit == "Whiston_chapter" and val:
                        cur_wch = "0" if val.lower().startswith("pr") else val
                    elif unit == "Whiston_section" and val:
                        cur_wsec = val

                sn_raw = elem.attrib.get("n", "")
                m_n = re.match(r"(\d+)", sn_raw)
                niese_num = int(m_n.group(1)) if m_n else None

                txt = tei_elem_text(elem)
                if not txt:
                    continue

                if has_books and has_whiston_chapters:
                    wkey = f"{bk}.{cur_wch}.{cur_wsec}"
                elif has_books:
                    wkey = f"{bk}.{cur_wsec}"
                else:
                    wkey = f"{cur_wsec}"

                if wkey not in grouped_texts:
                    grouped_texts[wkey] = []
                    grouped_niese[wkey] = []
                    grouped_book[wkey] = bk
                    order.append(wkey)
                grouped_texts[wkey].append(txt)
                if niese_num is not None:
                    grouped_niese[wkey].append(niese_num)

    passages: List[ParsedPassage] = []
    w2n: Dict[str, Tuple[str, List[int]]] = {}
    for wkey in order:
        nums = sorted(set(grouped_niese[wkey]))
        bk = grouped_book[wkey]
        nref = _format_niese_ref(bk, nums) if nums else wkey
        w2n[wkey] = (nref, nums)
        passages.append(
            ParsedPassage(
                work_id=work_id,
                section_ref=nref,
                text=clean_text(" ".join(grouped_texts[wkey])),
                language="grc",
                sub_work=f"Book {bk}" if bk else None,
                alt_refs={"whiston_ref": wkey, "niese_sections": nums},
            )
        )
    return _dedupe_passages(passages), w2n


def parse_josephus_en_books_chapters(
    path: Path,
    work_id: str,
    w2n: Dict[str, Tuple[str, List[int]]],
    has_chapters: bool = True,
) -> List[ParsedPassage]:
    """Parse Project Gutenberg Whiston Josephus (Antiquities #2848, War #2850, Apion #2849)."""
    text = strip_pg_boilerplate(read_text_auto(path))

    # Skip table of contents / preface before actual Book I body
    book_re = re.compile(r"(?m)^BOOK\s+([IVXLCDM]+)(?:\.|\s*$)")
    book_matches = list(book_re.finditer(text))
    # For Antiquities & War, take the last occurrence of BOOK I (after TOC/preface) if duplicated
    if book_matches:
        first_b1 = [m for m in book_matches if m.group(1) == "I"]
        if len(first_b1) > 1:
            start_pos = first_b1[-1].start()
            book_matches = [m for m in book_matches if m.start() >= start_pos]

    passages: List[ParsedPassage] = []
    if not book_matches:
        return passages

    for bi, bm in enumerate(book_matches):
        bk_num = roman_to_int(bm.group(1))
        if bk_num is None:
            continue
        bk_str = str(bk_num)
        end_pos = book_matches[bi + 1].start() if bi + 1 < len(book_matches) else len(text)
        chunk = text[bm.end() : end_pos]

        if has_chapters:
            ch_re = re.compile(r"(?m)^CHAPTER\s+(\d+)(?:\.|\s*$)")
            ch_matches = list(ch_re.finditer(chunk))
            for ci, cm in enumerate(ch_matches):
                ch_num = cm.group(1)
                c_end = ch_matches[ci + 1].start() if ci + 1 < len(ch_matches) else len(chunk)
                c_body = chunk[cm.end() : c_end]
                # Sections inside chapter start with "1. ", "2. ", ... at start of paragraph
                sec_re = re.compile(r"(?m)(?:^|\n\n)\s*(\d+)\.\s+")
                sec_matches = list(sec_re.finditer(c_body))
                if not sec_matches:
                    # Single-section chapter
                    cleaned = clean_text(c_body)
                    if len(cleaned) > 30:
                        wkey = f"{bk_str}.{ch_num}.1"
                        nref, nums = w2n.get(wkey, (wkey, []))
                        passages.append(
                            ParsedPassage(
                                work_id=work_id,
                                section_ref=nref,
                                text=cleaned,
                                language="en",
                                sub_work=f"Book {bk_str}",
                                alt_refs={"whiston_ref": wkey, "niese_sections": nums},
                            )
                        )
                    continue
                for si, sm in enumerate(sec_matches):
                    sec_num = sm.group(1)
                    s_end = sec_matches[si + 1].start() if si + 1 < len(sec_matches) else len(c_body)
                    s_text = clean_text(c_body[sm.end() : s_end])
                    if not s_text:
                        continue
                    wkey = f"{bk_str}.{ch_num}.{sec_num}"
                    nref, nums = w2n.get(wkey, (wkey, []))
                    passages.append(
                        ParsedPassage(
                            work_id=work_id,
                            section_ref=nref,
                            text=s_text,
                            language="en",
                            sub_work=f"Book {bk_str}",
                            alt_refs={"whiston_ref": wkey, "niese_sections": nums},
                        )
                    )
        else:
            # Against Apion: sections directly under Book I / Book II ("1. ", "2. ", ...)
            sec_re = re.compile(r"(?m)(?:^|\n\n)\s*(\d+)\.\s+")
            sec_matches = list(sec_re.finditer(chunk))
            for si, sm in enumerate(sec_matches):
                sec_num = sm.group(1)
                s_end = sec_matches[si + 1].start() if si + 1 < len(sec_matches) else len(chunk)
                s_text = clean_text(chunk[sm.end() : s_end])
                if not s_text:
                    continue
                wkey = f"{bk_str}.{sec_num}"
                nref, nums = w2n.get(wkey, (wkey, []))
                passages.append(
                    ParsedPassage(
                        work_id=work_id,
                        section_ref=nref,
                        text=s_text,
                        language="en",
                        sub_work=f"Book {bk_str}",
                        alt_refs={"whiston_ref": wkey, "niese_sections": nums},
                    )
                )

    return _dedupe_passages(passages)


def parse_josephus_life_en(path: Path, w2n: Dict[str, Tuple[str, List[int]]]) -> List[ParsedPassage]:
    """Parse Project Gutenberg Whiston Life of Flavius Josephus (#2846)."""
    text = strip_pg_boilerplate(read_text_auto(path))
    # Find start of section 1 ("1. THE family from which I am derived")
    m1 = re.search(r"(?m)^\s*1\.\s+THE family", text)
    if m1:
        text = text[m1.start() :]
    # Stop before footnotes/appendices if any
    m_end = re.search(r"(?m)^(?:FOOTNOTES|ENDNOTES|NOTES)\s*$", text)
    if m_end:
        text = text[: m_end.start()]
    sec_re = re.compile(r"(?m)(?:^|\n\n)\s*(\d+)\.\s+")
    matches = list(sec_re.finditer(text))
    passages: List[ParsedPassage] = []
    for i, m in enumerate(matches):
        sec_num = m.group(1)
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = clean_text(text[m.end() : end])
        if not body:
            continue
        nref, nums = w2n.get(sec_num, (sec_num, []))
        passages.append(
            ParsedPassage(
                work_id="josephus/life",
                section_ref=nref,
                text=body,
                language="en",
                alt_refs={"whiston_ref": sec_num, "niese_sections": nums},
            )
        )
    return _dedupe_passages(passages)


# ---------------------------------------------------------------------------
# 2. Philo of Alexandria (EJW Yonge 1854–55 EN + First1KGreek tlg0018 GRC)
# ---------------------------------------------------------------------------

_EJW_SPAM_MARKERS = (
    "go to the philo page",
    "go to the early jewish writings",
    "this web page is maintained by peter kirby",
    "test-king.com",
    "braindumps",
    "actualtests",
    "pass guarantee",
    "exam practice test",
    "isaca training",
)


def parse_philo_en_book(path: Path, work_id: str) -> List[ParsedPassage]:
    """Parse an EJW Yonge (1854–55) Philo treatise HTML cleanly, stripping intro & spam."""
    raw = read_text_auto(path)
    # Cut cleanly before EJW footer / spam
    low = raw.lower()
    cut = len(raw)
    for marker in ("go to the philo page", "test-king.com", "braindumps", "actualtests", "exam practice test"):
        pos = low.find(marker)
        if pos >= 0:
            cut = min(cut, pos)
    raw = raw[:cut]
    # Remove any <style> / <script> tags
    text = strip_html_tags(raw)
    # Remove any line containing spam markers just in case
    clean_lines = []
    for line in text.split("\n"):
        l_low = line.lower()
        if any(m in l_low for m in _EJW_SPAM_MARKERS):
            continue
        clean_lines.append(line)
    text = "\n".join(clean_lines)

    # Start at the treatise body: first Roman chapter + (1) or standalone (1)
    m_start = re.search(r"(?:^|\n)\s*(?:I\.\s*)?\(1\)\s+", text)
    if m_start:
        text = text[m_start.start() :]
    else:
        # Fallback for QG / Fragments with numbered Q&A or "1."
        m_alt = re.search(r"(?:^|\n)\s*(?:BOOK\s+[IVX]+|I\.\s+|1\.\s+|\(1\))", text)
        if m_alt:
            text = text[m_alt.start() :]

    # Extract Cohn–Wendland section numbers (1), (2), (3)... (or Book II reset for De Somniis)
    is_somniis = work_id == "philo/de-somniis"
    sec_re = re.compile(r"\((\d+)\)\s+")
    matches = list(sec_re.finditer(text))
    passages: List[ParsedPassage] = []
    if len(matches) >= 3:
        cur_book = 1
        prev_num = 0
        for i, m in enumerate(matches):
            num = int(m.group(1))
            if is_somniis and num < prev_num and num <= 3:
                cur_book += 1
            prev_num = num
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = text[m.end() : end]
            # Strip trailing Roman chapter marker for the NEXT section (e.g. "II.")
            body = re.sub(r"\s+[IVXLCDM]{1,7}\.\s*$", "", body.strip())
            body = clean_text(body)
            if not body:
                continue
            sref = f"{cur_book}.{num}" if is_somniis else str(num)
            passages.append(
                ParsedPassage(
                    work_id=work_id,
                    section_ref=sref,
                    text=body,
                    language="en",
                    sub_work=f"Book {cur_book}" if is_somniis else None,
                )
            )
    else:
        # Paragraph-level fallback for Fragments / QG without (n) numbering
        paras = [clean_text(p) for p in re.split(r"\n\s*\n", text) if len(clean_text(p)) >= 40]
        # Skip Emil Schürer intro paragraph if present
        paras = [p for p in paras if not p.startswith("Emil Schürer") and not p.startswith("Emil Schurer")]
        for idx, p in enumerate(paras, 1):
            passages.append(
                ParsedPassage(work_id=work_id, section_ref=str(idx), text=p, language="en")
            )
    return _dedupe_passages(passages)


def parse_philo_grc_all(sources_dir: Path) -> List[ParsedPassage]:
    """Parse all 31 First1KGreek Philo XML treatises aligned to canonical philo/* work_ids."""
    # Map tlg_work -> [(work_id, book_num_or_None)]
    tlg_map: Dict[str, List[Tuple[str, Optional[int]]]] = {}
    for _bnum, slug, _title, tlg_work, tlg_bk in PHILO_TREATISES:
        if tlg_work:
            tlg_map.setdefault(tlg_work, []).append((f"philo/{slug}", tlg_bk))

    passages: List[ParsedPassage] = []
    for tlg_work, entries in sorted(tlg_map.items()):
        path = sources_dir / f"grc/philo/tlg0018.{tlg_work}.1st1K-grc1.xml"
        if not path.is_file():
            continue
        root = ET.parse(path).getroot()
        body = root.find(".//t:text/t:body", NS)
        if body is None:
            continue

        if len(entries) == 1 and entries[0][1] is None:
            work_id = entries[0][0]
            if work_id == "philo/de-somniis":
                # Multi-book De Somniis kept under one work_id with section_ref "<book>.<sec>"
                for bdiv in body.findall(".//t:div[@type='textpart'][@subtype='book']", NS):
                    bk = bdiv.attrib.get("n", "1")
                    for sdiv in bdiv.findall(".//t:div[@type='textpart'][@subtype='section']", NS):
                        sn = sdiv.attrib.get("n", "")
                        txt = tei_elem_text(sdiv)
                        if txt and sn:
                            passages.append(
                                ParsedPassage(
                                    work_id=work_id,
                                    section_ref=f"{bk}.{sn}",
                                    text=txt,
                                    language="grc",
                                    sub_work=f"Book {bk}",
                                )
                            )
            else:
                # Single-book treatise (may have nested chapter/section or direct section)
                sec_divs = body.findall(".//t:div[@type='textpart'][@subtype='section']", NS)
                for sdiv in sec_divs:
                    sn = sdiv.attrib.get("n", "")
                    txt = tei_elem_text(sdiv)
                    if txt and sn:
                        passages.append(
                            ParsedPassage(work_id=work_id, section_ref=sn, text=txt, language="grc")
                        )
        else:
            # Multi-book XML split into separate work_ids (Legum Allegoriae I-III, Vita Mosis I-II, Spec. Leg. I-IV)
            by_book = {str(bk): wid for wid, bk in entries if bk is not None}
            for bdiv in body.findall(".//t:div[@type='textpart'][@subtype='book']", NS):
                bk = bdiv.attrib.get("n", "")
                work_id = by_book.get(bk)
                if not work_id:
                    continue
                for sdiv in bdiv.findall(".//t:div[@type='textpart'][@subtype='section']", NS):
                    sn = sdiv.attrib.get("n", "")
                    txt = tei_elem_text(sdiv)
                    if txt and sn:
                        passages.append(
                            ParsedPassage(
                                work_id=work_id,
                                section_ref=sn,
                                text=txt,
                                language="grc",
                                sub_work=f"Book {bk}",
                            )
                        )
    return _dedupe_passages(passages)


# ---------------------------------------------------------------------------
# 3. Tacitus (Church & Brodribb EN + The Latin Library LA)
# ---------------------------------------------------------------------------


def _parse_latin_library_bracketed(path: Path, footer_kw: str) -> List[Tuple[str, str]]:
    """Parse Latin Library HTML using `[1]`, `[2]` or `[ 1 ]` chapter markers."""
    raw = read_text_auto(path, prefer_latin1=True)
    text = strip_html_tags(raw)
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r"\[\s*(\d+)\s*\]", text)
    out: List[Tuple[str, str]] = []
    for i in range(1, len(parts) - 1, 2):
        ch = parts[i].strip()
        body = parts[i + 1].strip()
        body = re.split(rf"\b{footer_kw}\s+The Latin Library\b", body, flags=re.I)[0]
        body = re.split(r"\bThe Latin Library\s+The Classics Page\b", body, flags=re.I)[0]
        body = clean_text(body)
        if body:
            out.append((ch, body))
    return out


def parse_tacitus(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    en_out: List[ParsedPassage] = []
    la_out: List[ParsedPassage] = []

    # 3a. Annals (Books 1-6, 11-16)
    ann_books = [(1, "I"), (2, "II"), (3, "III"), (4, "IV"), (5, "V"), (6, "VI"),
                 (11, "XI"), (12, "XII"), (13, "XIII"), (14, "XIV"), (15, "XV"), (16, "XVI")]
    ann_en_raw = read_text_auto(sources_dir / "en/tacitus/annals.mb.txt")
    for bk, rom in ann_books:
        la_chs = _parse_latin_library_bracketed(sources_dir / f"la/tacitus/tac.ann{bk}.shtml", "Tacitus")
        la_pairs: List[Tuple[str, str]] = []
        for ch, body in la_chs:
            sref = f"{bk}.{ch}"
            la_pairs.append((sref, body))
            la_out.append(
                ParsedPassage("tacitus/annals", sref, body, "la", sub_work=f"Book {bk}")
            )
        m1 = re.search(rf"(?m)^BOOK {rom}\b", ann_en_raw)
        if m1 and la_pairs:
            m2 = re.search(r"(?m)^BOOK [IVX]+\b", ann_en_raw[m1.end() :])
            chunk = ann_en_raw[m1.end() : m1.end() + m2.start()] if m2 else ann_en_raw[m1.end() :]
            paras = [
                clean_text(p)
                for p in re.split(r"\n\s*\n", chunk)
                if clean_text(p)
                and not re.match(r"^(?:A\.D\.|B\.C\.|THE END|Provided by|----)", clean_text(p))
            ]
            for sref, en_text in align_paragraphs_to_sections(paras, la_pairs):
                en_out.append(
                    ParsedPassage("tacitus/annals", sref, en_text, "en", sub_work=f"Book {bk}")
                )

    # 3b. Histories (Books 1-5)
    hist_books = [(1, "I"), (2, "II"), (3, "III"), (4, "IV"), (5, "V")]
    hist_en_raw = read_text_auto(sources_dir / "en/tacitus/histories.mb.txt")
    for bk, rom in hist_books:
        la_chs = _parse_latin_library_bracketed(sources_dir / f"la/tacitus/tac.hist{bk}.shtml", "Tacitus")
        la_pairs = []
        for ch, body in la_chs:
            sref = f"{bk}.{ch}"
            la_pairs.append((sref, body))
            la_out.append(
                ParsedPassage("tacitus/histories", sref, body, "la", sub_work=f"Book {bk}")
            )
        m1 = re.search(rf"(?m)^BOOK {rom}\b", hist_en_raw)
        if m1 and la_pairs:
            m2 = re.search(r"(?m)^BOOK [IVX]+\b", hist_en_raw[m1.end() :])
            chunk = hist_en_raw[m1.end() : m1.end() + m2.start()] if m2 else hist_en_raw[m1.end() :]
            paras = [
                clean_text(p)
                for p in re.split(r"\n\s*\n", chunk)
                if clean_text(p)
                and not re.match(r"^(?:A\.D\.|B\.C\.|THE END|Provided by|----)", clean_text(p))
            ]
            for sref, en_text in align_paragraphs_to_sections(paras, la_pairs):
                en_out.append(
                    ParsedPassage("tacitus/histories", sref, en_text, "en", sub_work=f"Book {bk}")
                )

    # 3c. Germania & Agricola (PG #7524 EN + Latin Library LA)
    for work_id, la_file in [
        ("tacitus/germania", "la/tacitus/tac.ger.shtml"),
        ("tacitus/agricola", "la/tacitus/tac.agri.shtml"),
    ]:
        for ch, body in _parse_latin_library_bracketed(sources_dir / la_file, "Tacitus"):
            la_out.append(ParsedPassage(work_id, ch, body, "la"))

    pg7524 = strip_pg_boilerplate(read_text_auto(sources_dir / "en/tacitus/pg7524.txt"))
    # Split Germania (starts at "1. Germany") and Agricola (starts at "LIFE OF CNAEUS JULIUS AGRICOLA" / "1. To hand down")
    m_ger = re.search(r"(?m)^1\.\s+Germany\b", pg7524)
    m_agr_title = re.search(r"(?m)^(?:THE LIFE OF|LIFE OF).*AGRICOLA", pg7524, re.I)
    if m_ger and m_agr_title:
        ger_txt = pg7524[m_ger.start() : m_agr_title.start()]
        agr_part = pg7524[m_agr_title.end() :]
        m_agr_1 = re.search(r"(?m)^1\.\s+", agr_part)
        agr_txt = agr_part[m_agr_1.start() :] if m_agr_1 else agr_part
        # Trim footnotes after the numbered chapters
        for work_id, chunk in (("tacitus/germania", ger_txt), ("tacitus/agricola", agr_txt)):
            m_fn = re.search(r"(?m)^\[1\]\s+", chunk)
            if m_fn:
                chunk = chunk[: m_fn.start()]
            sec_re = re.compile(r"(?m)^(\d+)\.\s+")
            ms = list(sec_re.finditer(chunk))
            for i, m in enumerate(ms):
                ch = m.group(1)
                end = ms[i + 1].start() if i + 1 < len(ms) else len(chunk)
                body = clean_text(re.sub(r"\[\d+\]", "", chunk[m.end() : end]))
                if body:
                    en_out.append(ParsedPassage(work_id, ch, body, "en"))

    return _dedupe_passages(en_out), _dedupe_passages(la_out)


# ---------------------------------------------------------------------------
# 4. Pliny the Younger (Melmoth–Bosanquet PG #2811 EN + Latin Library LA)
# ---------------------------------------------------------------------------


def parse_pliny_la(sources_dir: Path) -> List[ParsedPassage]:
    passages: List[ParsedPassage] = []
    for bk in range(1, 11):
        raw = read_text_auto(sources_dir / f"la/pliny/pliny.ep{bk}.html", prefer_latin1=True)
        raw_cut = re.split(r"Pliny the Younger\s*</a|The Latin Library", raw, flags=re.I)[0]
        if bk < 10:
            # Books 1-9 mark letters with <p><b>1</b></p> or <p><b>I.</b></p>
            hdr_re = re.compile(r"(?i)<p[^>]*>\s*<b>\s*(\d+|[IVXLCDM]+)\.?\s*</b>\s*</p>")
            ms = list(hdr_re.finditer(raw_cut))
            if not ms:
                hdr_re = re.compile(r"(?i)<b>\s*(\d+|[IVXLCDM]+)\.?\s*</b>")
                ms = list(hdr_re.finditer(raw_cut))
            for i, m in enumerate(ms):
                num_raw = m.group(1)
                lnum = int(num_raw) if num_raw.isdigit() else roman_to_int(num_raw)
                if not lnum:
                    continue
                end = ms[i + 1].start() if i + 1 < len(ms) else len(raw_cut)
                body = clean_text(strip_html_tags(raw_cut[m.end() : end]))
                if body:
                    passages.append(
                        ParsedPassage("pliny/letters", f"{bk}.{lnum}", body, "la", sub_work=f"Book {bk}")
                    )
        else:
            text = strip_html_tags(raw_cut)
            # Book 10: "1 C. PLINIUS TRAIANO..." or "96 C. PLINIUS TRAIANO..." / "97 TRAIANUS PLINIO"
            pat = re.compile(
                r"(?m)^\s*(\d+[a-b]?)\s+(?:C\.\s+PLINIUS|TRAIANUS|PLINIUS)\b", re.I
            )
            ms = list(pat.finditer(text))
            for i, m in enumerate(ms):
                lnum = m.group(1).lower()
                end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
                body = clean_text(text[m.start() : end])
                if body:
                    passages.append(
                        ParsedPassage("pliny/letters", f"10.{lnum}", body, "la", sub_work="Book 10")
                    )
    return _dedupe_passages(passages)


def parse_pliny_en(sources_dir: Path, la_passages: List[ParsedPassage]) -> List[ParsedPassage]:
    """Parse Melmoth-Bosanquet PG #2811 (all 10 books) with standard Mynors Book 10 numbering (10.96–97)."""
    text = strip_pg_boilerplate(read_text_auto(sources_dir / "en/pliny/pg2811.txt"))
    # Start right before Letter I of Book I ("FREQUENTLY have you urged")
    m_first = re.search(r"FREQUENTLY have you urged", text)
    if m_first:
        prev_hdr = text.rfind("\nI ", 0, m_first.start())
        text = text[prev_hdr + 1 :] if prev_hdr >= 0 else text[m_first.start() :]
    else:
        b1_hits = list(re.finditer(r"(?m)^I\s*(?:--|\s)\s*To\s+SEPTIT", text, re.I))
        if b1_hits:
            text = text[b1_hits[-1].start() :]
    # Stop at Footnotes section if present at end
    m_notes = re.search(r"(?m)^FOOTNOTES\s*$|^1\s*\(return\)\s*\[", text)
    if m_notes:
        text = text[: m_notes.start()]

    # Match letter headers: "I -- To SEPTITTUS", "XCVII To THE EMPEROR TRAJAN", "XCVIII -- TRAJAN TO PLINY"
    hdr_re = re.compile(
        r"(?m)^([IVXLCDM]+)\s*(?:--\s*|\s+)((?:To|TO|TRAJAN\s+TO)\s+[A-Z][^\n]{1,60})$"
    )
    matches = list(hdr_re.finditer(text))
    if not matches:
        return []

    # Detect book resets (whenever Roman numeral resets to 1 or drops sharply)
    book_num = 1
    prev_num = 0
    raw_letters: List[Tuple[int, int, str, str]] = []  # (book, raw_num, header, body)
    for i, m in enumerate(matches):
        num = roman_to_int(m.group(1))
        if num is None:
            continue
        if num < prev_num and num <= 3:
            book_num += 1
        prev_num = num
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = clean_text(re.sub(r"\[\d+\]", "", text[m.end() : end]))
        hdr = clean_text(re.sub(r"\[\d+\]", "", m.group(2)))
        if body:
            raw_letters.append((book_num, num, hdr, f"{hdr}. {body}"))

    # Check if Book 10 is offset (in Melmoth 1878, Christians letter is XCVII=97 vs standard 10.96).
    # We detect the Christians letter explicitly and align Book 10 letters cleanly to Latin Library refs!
    la_b10 = [(p.section_ref, p.text) for p in la_passages if p.section_ref.startswith("10.")]
    passages: List[ParsedPassage] = []
    b10_items: List[Tuple[int, str]] = []

    for bk, num, hdr, full_text in raw_letters:
        if bk == 10 or "TRAJAN" in hdr.upper():
            b10_items.append((num, full_text))
        else:
            passages.append(
                ParsedPassage("pliny/letters", f"{bk}.{num}", full_text, "en", sub_work=f"Book {bk}")
            )

    # Map Book 10 Melmoth letters to canonical standard numbers (10.1 .. 10.121)
    # In Melmoth PG #2811: letters 1..14 align or shift by -1 from ~letter 16 onward (XCVII -> 96, XCVIII -> 97).
    # Let's check exact anchor: find the Christians letter ("profess Christianity" / "invariable rule") and Trajan reply ("adopted the proper course").
    chris_idx = next(
        (idx for idx, (_, t) in enumerate(b10_items) if "christian" in t.lower() and "invariable rule" in t.lower()),
        None,
    )
    if chris_idx is not None:
        mel_chris_num = b10_items[chris_idx][0]
        shift = mel_chris_num - 96  # +1 for Melmoth (97 -> 96)
    else:
        shift = 0

    la_b10_set = {ref for ref, _ in la_b10}
    for idx, (num, full_text) in enumerate(b10_items):
        low = full_text.lower()
        if "invariable rule" in low and "christian" in low:
            std_num = 96
        elif "proper course" in low and ("christian" in low or "secunde" in low or "pliny" in low or (chris_idx is not None and idx == chris_idx + 1)):
            std_num = 97
        elif shift and num >= 15:
            std_num = num - shift
        else:
            std_num = num
        sref = f"10.{std_num}"
        if sref not in la_b10_set and f"10.{std_num}a" in la_b10_set:
            sref = f"10.{std_num}a"
        passages.append(
            ParsedPassage("pliny/letters", sref, full_text, "en", sub_work="Book 10", alt_refs={"melmoth_num": num})
        )

    return _dedupe_passages(passages)


# ---------------------------------------------------------------------------
# 5. Suetonius (Thomson–Forester PG #6400 EN + The Latin Library LA)
# ---------------------------------------------------------------------------

SUETONIUS_LIVES: List[Tuple[str, str, str, str]] = [
    # (canonical_slug, display_name, la_file_slug, en_heading_regex)
    ("caesar", "Julius Caesar", "caesar", r"CAIUS\s+JULIUS\s+C[AE]*SAR"),
    ("augustus", "Augustus", "aug", r"D\.\s+OCTAVIUS\s+CAESAR\s+AUGUSTUS"),
    ("tiberius", "Tiberius", "tib", r"TIBERIUS\s+NERO\s+CAESAR"),
    ("caligula", "Caligula", "cal", r"CAIUS\s+CAESAR\s+CALIGULA"),
    ("claudius", "Claudius", "claudius", r"TIBERIUS\s+CLAUDIUS\s+DRUSUS\s+CAESAR"),
    ("nero", "Nero", "nero", r"NERO\s+CLAUDIUS\s+CAESAR"),
    ("galba", "Galba", "galba", r"SERGIUS\s+SULPICIUS\s+GALBA"),
    ("otho", "Otho", "otho", r"A\.\s+SALVIUS\s+OTHO"),
    ("vitellius", "Vitellius", "vit", r"AULUS\s+VITELLIUS"),
    ("vespasian", "Vespasian", "vesp", r"T\.\s+FLAVIUS\s+VESPASIANUS\s+AUGUSTUS"),
    ("titus", "Titus", "titus", r"TITUS\s+FLAVIUS\s+VESPASIANUS\s+AUGUSTUS"),
    ("domitian", "Domitian", "dom", r"TITUS\s+FLAVIUS\s+DOMITIANUS"),
]


def parse_suetonius_la(sources_dir: Path) -> List[ParsedPassage]:
    passages: List[ParsedPassage] = []
    for slug, disp, la_slug, _ in SUETONIUS_LIVES:
        raw = read_text_auto(sources_dir / f"la/suetonius/suet.{la_slug}.html", prefer_latin1=True)
        raw_cut = re.split(r"Suetonius\s*</a|The Latin Library", raw, flags=re.I)[0]
        # All 12 Latin Library Suetonius files have explicit <a name="1">.. <a name="N"> anchors!
        anc_re = re.compile(r'(?i)<a\s+name=["\']?(\d+)["\']?\s*>')
        ms = list(anc_re.finditer(raw_cut))
        if len(ms) >= 8:
            for i, m in enumerate(ms):
                ch = m.group(1)
                end = ms[i + 1].start() if i + 1 < len(ms) else len(raw_cut)
                body = clean_text(strip_html_tags(raw_cut[m.end() : end]))
                # Strip leading duplicate chapter number ("1 " or "I. " or "[1] ")
                body = re.sub(r"^(?:\[\s*\d+\s*\]|\d+\.?|[IVXLCDM]+\.)\s+", "", body)
                if body:
                    passages.append(
                        ParsedPassage("suetonius/lives-of-the-twelve-caesars", f"{slug}.{ch}", body, "la", sub_work=disp)
                    )
            continue

        text = strip_html_tags(raw_cut)
        parts = re.split(r"\[\s*(\d+)\s*\]", text)
        for i in range(1, len(parts) - 1, 2):
            ch = parts[i].strip()
            body = clean_text(parts[i + 1])
            if body:
                passages.append(
                    ParsedPassage("suetonius/lives-of-the-twelve-caesars", f"{slug}.{ch}", body, "la", sub_work=disp)
                )
    return _dedupe_passages(passages)


def parse_suetonius_en(sources_dir: Path) -> List[ParsedPassage]:
    text = strip_pg_boilerplate(read_text_auto(sources_dir / "en/suetonius/pg6400.txt"))
    # Slice strictly between "THE TWELVE CAESARS." and "THE END OF THE TWELVE CAESARS"
    m_start = re.search(r"(?m)^CAIUS\s+JULIUS\s+C[AE]*SAR\.?\s*$", text)
    if m_start:
        text = text[m_start.start() :]
    m_end = re.search(r"(?m)^THE END OF THE TWELVE CAESARS", text)
    if m_end:
        text = text[: m_end.start()]

    # Locate each Life heading in order
    positions: List[Tuple[int, str, str]] = []
    search_from = 0
    for slug, disp, _la_slug, hre in SUETONIUS_LIVES:
        m = re.search(rf"(?m)^{hre}\b[^\n]*$", text[search_from:])
        if m:
            pos = search_from + m.start()
            positions.append((pos, slug, disp))
            search_from = search_from + m.end()

    passages: List[ParsedPassage] = []
    for i, (pos, slug, disp) in enumerate(positions):
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        life_txt = text[pos:end]
        # Strip inline [Footnote N: ...] blocks and page markers like (348)
        life_txt = re.sub(r"\[Footnote\s+\d+:[^\]]*\]", "", life_txt, flags=re.S)
        # Chapters start with Roman numerals "I.  ", "(444) IV.  ", "XXV.  ", etc.
        ch_re = re.compile(r"(?m)^(?:\(\d+\)\s+)?([IVXLCDM]+)\.\s+")
        ms = list(ch_re.finditer(life_txt))
        # Filter to monotonically increasing chapter numbers (skip footnote/section artifacts)
        cur = 0
        seq: List[Tuple[int, int, int]] = []
        for m in ms:
            num = roman_to_int(m.group(1))
            if num is not None and cur < num <= cur + 4:
                seq.append((num, m.end(), m.start()))
                cur = num
        for j, (num, bstart, _) in enumerate(seq):
            bend = seq[j + 1][2] if j + 1 < len(seq) else len(life_txt)
            body = life_txt[bstart:bend]
            body = re.sub(r"\(\d+\)", "", body)
            body = re.sub(r"\[\d+\]", "", body)
            body = clean_text(body)
            if body:
                passages.append(
                    ParsedPassage("suetonius/lives-of-the-twelve-caesars", f"{slug}.{num}", body, "en", sub_work=disp)
                )
    return _dedupe_passages(passages)


# ---------------------------------------------------------------------------
# 6. Origo Constantini (Anonymus Valesianus Part 1 — EN + LA)
# ---------------------------------------------------------------------------


def parse_origo_constantini(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    # Latin (The Latin Library valesianus1.html): sections [1] .. [35]
    la_raw = read_text_auto(sources_dir / "la/origo-constantini/valesianus1.html", prefer_latin1=True)
    la_text = strip_html_tags(la_raw)
    la_text = re.split(r"The Latin Library", la_text, flags=re.I)[0]
    la_text = re.sub(r"\s+", " ", la_text)
    la_parts = re.split(r"\[\s*(\d+)\s*\]", la_text)
    la_out: List[ParsedPassage] = []
    # Note: section 1 may appear before [2] without a [1] tag
    if la_parts and "[1]" not in la_text:
        pre = la_parts[0]
        m1 = re.search(r"(?:Diocletianus|Constantius)\b.*", pre)
        if m1:
            la_out.append(
                ParsedPassage("anonymus-valesianus/origo-constantini", "1", clean_text(m1.group(0)), "la")
            )
    for i in range(1, len(la_parts) - 1, 2):
        sec = la_parts[i].strip()
        body = clean_text(la_parts[i + 1])
        if body:
            la_out.append(
                ParsedPassage("anonymus-valesianus/origo-constantini", sec, body, "la")
            )

    # English (LacusCurtius 1*.html): align cleanly to canonical chapters 1..6 (matching Latin [1]..[6])
    en_raw = read_text_auto(sources_dir / "en/origo-constantini/valesiana1_en.html")
    en_cut = re.split(r'(?i)<HR\s+CLASS="endnotes"|A\s+page\s+or\s+image\s+on\s+this\s+site', en_raw)[0]
    en_cut = re.sub(r'(?is)<A[^>]+CLASS="ref"[^>]*>.*?</A>', "", en_cut)
    en_cut = re.sub(r'(?is)<SPAN[^>]+CLASS="pagenum"[^>]*>.*?</SPAN>', "", en_cut)
    ch_splits = list(re.finditer(r'(?i)<A[^>]+CLASS="chapter"[^>]*>\s*(\d+)\s*</A>', en_cut))
    en_out: List[ParsedPassage] = []
    if len(ch_splits) >= 6:
        for i, m in enumerate(ch_splits):
            ch = m.group(1)
            end = ch_splits[i + 1].start() if i + 1 < len(ch_splits) else len(en_cut)
            chunk = en_cut[m.end() : end]
            body = clean_text(strip_html_tags(chunk))
            if body:
                en_out.append(
                    ParsedPassage("anonymus-valesianus/origo-constantini", ch, body, "en")
                )
    else:
        en_text = strip_html_tags(en_cut)
        m_s = re.search(r"Diocletian ruled with Herculius", en_text)
        if m_s:
            en_text = en_text[m_s.start() :]
        paras = [clean_text(p) for p in re.split(r"\n\s*\n", en_text) if len(clean_text(p)) >= 20]
        la_pairs = [(p.section_ref, p.text) for p in la_out]
        for sref, body in align_paragraphs_to_sections(paras, la_pairs):
            en_out.append(
                ParsedPassage("anonymus-valesianus/origo-constantini", sref, body, "en")
            )

    return _dedupe_passages(en_out), _dedupe_passages(la_out)


# ---------------------------------------------------------------------------
# 7. Second Temple Jewish Pseudepigrapha (R. H. Charles 1913 + PsSol Greek)
# ---------------------------------------------------------------------------


def parse_charles_1enoch(sources_dir: Path) -> List[ParsedPassage]:
    raw = read_text_auto(sources_dir / "en/pseudepigrapha/1enoch.htm")
    text = strip_html_tags(raw)
    # Trim footer
    text = re.split(r"From The Apocrypha and Pseudepigrapha of the Old Testament", text, flags=re.I)[0]
    ch_re = re.compile(r"\[Chapter\s+(\d+)\]", re.I)
    ms = list(ch_re.finditer(text))
    passages: List[ParsedPassage] = []
    for i, m in enumerate(ms):
        ch = m.group(1)
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        body = clean_text(text[m.end() : end])
        # Remove section dividers accidentally appended at end of chapter
        body = re.sub(r"\s*Section\s+[IVX]+\.\s+Chapters\s+[IVXLCDM\-]+\s*$", "", body).strip()
        if body:
            passages.append(ParsedPassage("pseudepigrapha/1-enoch", ch, body, "en"))
    return _dedupe_passages(passages)


def parse_charles_jubilees(sources_dir: Path) -> List[ParsedPassage]:
    passages: List[ParsedPassage] = []
    for ch in range(1, 51):
        path = sources_dir / f"en/pseudepigrapha/jubilee/{ch}.htm"
        if not path.is_file():
            continue
        raw = read_text_auto(path)
        text = strip_html_tags(raw)
        # Drop CCEL nav/title lines at top and bottom
        text = re.split(r"From The Apocrypha and Pseudepigrapha|Previous\s+Chapter|Next\s+Chapter|Table of Contents", text, flags=re.I)[0]
        # Start after "Chapter N" heading if present
        m_ch = re.search(rf"(?i)Chapter\s+{ch}\b[^\n]*", text)
        if m_ch:
            text = text[m_ch.end() :]
        body = clean_text(text)
        if body:
            passages.append(ParsedPassage("pseudepigrapha/jubilees", str(ch), body, "en"))
    return _dedupe_passages(passages)


def parse_charles_aristeas(sources_dir: Path) -> List[ParsedPassage]:
    raw = read_text_auto(sources_dir / "en/pseudepigrapha/aristeas.htm")
    text = strip_html_tags(raw)
    text = re.split(r"Scanned and Edited by Joshua Williams", text, flags=re.I)[0]
    m1 = re.search(r"I have collected Material for a memorable history", text, re.I)
    if m1:
        text = text[m1.start() :]
    # Split paragraphs cleanly (dropping HTML/Office metadata lines)
    paras = [clean_text(p) for p in re.split(r"\n\s*\n", text) if len(clean_text(p)) >= 40]
    passages: List[ParsedPassage] = []
    for idx, p in enumerate(paras, 1):
        passages.append(ParsedPassage("pseudepigrapha/letter-of-aristeas", str(idx), p, "en"))
    return _dedupe_passages(passages)


def _clean_djvu_apparatus(lines: List[str]) -> List[str]:
    """Filter out Oxford 1913 Charles Vol. II running headers, page numbers, and apparatus footnotes."""
    out: List[str] = []
    in_footnote = False
    for ln in lines:
        s = ln.strip()
        if not s:
            in_footnote = False
            out.append("")
            continue
        # Running page headers / bare page numbers
        if re.fullmatch(r"\d{3,4}", s):
            in_footnote = False
            continue
        if re.fullmatch(r"(?:THE\s+)?(?:ASSUMPTION OF MOSES|PSALMS OF SOLOMON|2 BARUCH|SYRIAC APOCALYPSE OF BARUCH|BOOK OF BARUCH)[.\s\dIVXLCDM]*", s, re.I):
            in_footnote = False
            continue
        # Footnote line heuristics in Clarendon Press APOT: "1. 3. ...", "ii. 4. ...", "cf. ...", "Gr. ...", "Syr. ..."
        if re.match(r"^(?:[ivxlcdm]+\.\s*\d+\.|[1-9]\d*\.\s*\d+\.|[1-9]\d*\.\s*[a-z]{2,}\b|cf\.\s|See\s+note|Syr\.|Gr\.|Eth\.|Lat\.)", s):
            if any(tok in s for tok in ("cf.", "Syr.", "Gr.", "MSS", "emend", "read", "Lit.", "i.e.", "l.c.", "See ", "text ", "corrupt", "margin", "omits", "adds")):
                in_footnote = True
                continue
        if in_footnote:
            # Stay in footnote block until blank line or clear verse/chapter start
            if re.match(r"^(?:[IVXLCDM]+\.\s+[A-Z]|\d{1,2}\s+[A-Z])", s):
                in_footnote = False
            else:
                continue
        out.append(s)
    return out


def parse_charles_djvu_three(sources_dir: Path) -> List[ParsedPassage]:
    """Extract 2 Baruch, Psalms of Solomon, and Assumption of Moses from Charles 1913 Vol. II DjVu text."""
    txt = read_text_auto(sources_dir / "en/pseudepigrapha/charles_1913_vol2_djvu.txt")
    passages: List[ParsedPassage] = []

    # 7a. Assumption of Moses (pp. 413–424): 12 chapters
    m_am_start = re.search(r"THE ASSUMPTION OF MOSES\s*\n+\s*1\.\s+The Testament of Moses", txt)
    m_am_end = re.search(r"2 ENOCH|THE BOOK OF THE SECRETS OF ENOCH", txt[m_am_start.end() :]) if m_am_start else None
    if m_am_start and m_am_end:
        am_chunk = txt[m_am_start.start() : m_am_start.end() + m_am_end.start()]
        lines = _clean_djvu_apparatus(am_chunk.split("\n"))
        am_clean = "\n".join(lines)
        # Split into 12 chapters using Roman/Arabic chapter headers or numbered blocks
        ch_splits = list(re.finditer(r"(?m)^(?:CHAPTER\s+|)([IVX]{1,4}|1[0-2]|[1-9])\.\s+(?=[A-Z\"‘'])", am_clean))
        cur_ch = 0
        seq: List[Tuple[int, int, int]] = []
        for m in ch_splits:
            raw_n = m.group(1)
            n = int(raw_n) if raw_n.isdigit() else roman_to_int(raw_n)
            if n is not None and cur_ch < n <= min(12, cur_ch + 2):
                seq.append((n, m.start(), m.start()))
                cur_ch = n
        if len(seq) >= 6:
            for i, (n, st, _) in enumerate(seq):
                en = seq[i + 1][2] if i + 1 < len(seq) else len(am_clean)
                body = clean_text(am_clean[st:en])
                if body:
                    passages.append(ParsedPassage("pseudepigrapha/assumption-of-moses", str(n), body, "en"))
        else:
            # Clean paragraph chunking
            paras = [clean_text(p) for p in re.split(r"\n\s*\n", am_clean) if len(clean_text(p)) >= 60]
            for idx, p in enumerate(paras, 1):
                passages.append(ParsedPassage("pseudepigrapha/assumption-of-moses", str(idx), p, "en"))

    # 7b. 2 Baruch (pp. 480–526): 87 chapters
    m_2b_start = re.search(r"And it came to pass in the twenty-fifth year of Jeconiah", txt)
    m_2b_end = re.search(r"\n3 BARUCH\b|\nTHE GREEK APOCALYPSE OF BARUCH\b", txt[m_2b_start.end() :]) if m_2b_start else None
    if m_2b_start and m_2b_end:
        b2_chunk = txt[m_2b_start.start() : m_2b_start.end() + m_2b_end.start()]
        lines = _clean_djvu_apparatus(b2_chunk.split("\n"))
        b2_clean = "\n".join(lines)
        # 2 Baruch chapters have Roman chapter headings or "1 And it came to pass..." resetting to verse 1
        # Split cleanly into chapters by verse-1 resets ("1 And ", "1 For ", "1 Because ", "1 Behold ", etc.)
        paras = [clean_text(p) for p in re.split(r"\n\s*\n", b2_clean) if len(clean_text(p)) >= 40]
        # Group into ~87 chapter buckets or keep clean numbered sections
        ch_num = 0
        cur_buf: List[str] = []
        for p in paras:
            if re.match(r"^(?:[IVXLCDM]{1,6}[-–—][IVXLCDM]{1,6}|[IVXLCDM]{1,6}\.\s+[A-Z]|1[:.\s]+(?:And|For|Behold|Now|Then|After|But|Listen|Hear|Therefore|Wherefore|Thus|When|In))", p):
                if cur_buf:
                    ch_num += 1
                    passages.append(ParsedPassage("pseudepigrapha/2-baruch", str(ch_num), clean_text(" ".join(cur_buf)), "en"))
                    cur_buf = []
            cur_buf.append(p)
        if cur_buf:
            ch_num += 1
            passages.append(ParsedPassage("pseudepigrapha/2-baruch", str(ch_num), clean_text(" ".join(cur_buf)), "en"))

    # 7c. Psalms of Solomon (pp. 630–652): 18 Psalms aligned 1..18 with First1KGreek tlg0527.tlg035!
    m_ps_start = re.search(r"THE PSALMS OF SOLOMON\s*\n+\s*[IΙ1]\.", txt[3100000:])
    if m_ps_start:
        ps_start = 3100000 + m_ps_start.start()
        m_ps_end = re.search(r"\n4 MACCABEES\b|\nTHE FOURTH BOOK OF MACCABEES\b", txt[ps_start:])
        ps_chunk = txt[ps_start : ps_start + m_ps_end.start()] if m_ps_end else txt[ps_start : ps_start + 130000]
        lines = _clean_djvu_apparatus(ps_chunk.split("\n"))
        ps_clean = "\n".join(lines)
        # Locate all 18 Psalms (Roman numerals I..XVIII or OCR variants like 11. for II., 111. for III.)
        ps_hdr_re = re.compile(
            r"(?m)^\s*(?:([IVX]{1,5}|[IΙ]{1,3}|11|111)\.\s*(?:A Psalm|A Hymn|A Song|Of Solomon|Concerning|For |To |$)|PSALM\s+(\d{1,2})\b)"
        )
        # Also detect "II. A Psalm", "III. A Psalm", ..., "XVIII. A Psalm"
        ps_hits: List[Tuple[int, int]] = []
        expected = 1
        for m in ps_hdr_re.finditer(ps_clean):
            tok = (m.group(1) or m.group(2) or "").replace("Ι", "I")
            if tok == "11":
                val = 2
            elif tok == "111":
                val = 3
            elif tok.isdigit():
                val = int(tok)
            else:
                val = roman_to_int(tok)
            if val is not None and expected <= val <= min(18, expected + 2):
                ps_hits.append((val, m.start()))
                expected = val + 1
        if len(ps_hits) >= 12:
            for i, (pnum, st) in enumerate(ps_hits):
                en = ps_hits[i + 1][1] if i + 1 < len(ps_hits) else len(ps_clean)
                body = clean_text(ps_clean[st:en])
                if body:
                    passages.append(ParsedPassage("pseudepigrapha/psalms-of-solomon", str(pnum), body, "en"))
        else:
            # Fallback: monotonic alignment of cleaned paragraphs onto Psalms 1..18
            paras = [clean_text(p) for p in re.split(r"\n\s*\n", ps_clean) if len(clean_text(p)) >= 40]
            for idx, p in enumerate(paras, 1):
                passages.append(ParsedPassage("pseudepigrapha/psalms-of-solomon", str(idx), p, "en"))

    return _dedupe_passages(passages)


def parse_psalms_of_solomon_grc(sources_dir: Path) -> List[ParsedPassage]:
    """Parse First1KGreek tlg0527.tlg035 (Psalms of Solomon 1..18) grouped by Psalm to align 1-to-1 with EN."""
    path = sources_dir / "grc/pseudepigrapha/tlg0527.tlg035.1st1K-grc1.xml"
    root = ET.parse(path).getroot()
    passages: List[ParsedPassage] = []
    for cdiv in root.findall(".//t:div[@type='textpart'][@subtype='chapter']", NS):
        ch = cdiv.attrib.get("n", "")
        verses: List[str] = []
        for vdiv in cdiv.findall(".//t:div[@type='textpart'][@subtype='verse']", NS):
            vn = vdiv.attrib.get("n", "")
            vt = tei_elem_text(vdiv)
            if vt:
                verses.append(f"{vn}. {vt}" if vn else vt)
        body = clean_text(" ".join(verses)) if verses else tei_elem_text(cdiv)
        if body and ch:
            passages.append(ParsedPassage("pseudepigrapha/psalms-of-solomon", ch, body, "grc"))
    return _dedupe_passages(passages)


# ---------------------------------------------------------------------------
# 8. Emperor Julian ("the Apostate", Wright 1913–1923 EN + Perseus tlg2003 GRC)
# ---------------------------------------------------------------------------


def parse_julian_grc(sources_dir: Path) -> Dict[str, List[ParsedPassage]]:
    out: Dict[str, List[ParsedPassage]] = {
        "julian/against-the-galilaeans": [],
        "julian/letters": [],
        "julian/misopogon": [],
        "julian/caesars": [],
        "julian/orations": [],
    }

    # Contra Galilaeos (tlg017)
    r_gal = ET.parse(sources_dir / "grc/julian/tlg2003.tlg017.perseus-grc2.xml").getroot()
    for pdiv in r_gal.findall(".//t:div[@type='textpart'][@subtype='paragraph']", NS):
        pn = pdiv.attrib.get("n", "")
        txt = tei_elem_text(pdiv)
        if txt and pn:
            out["julian/against-the-galilaeans"].append(
                ParsedPassage("julian/against-the-galilaeans", pn, txt, "grc")
            )

    # Letters (tlg013)
    r_let = ET.parse(sources_dir / "grc/julian/tlg2003.tlg013.perseus-grc2.xml").getroot()
    for ldiv in r_let.findall(".//t:div[@type='textpart'][@subtype='letter']", NS):
        ln = ldiv.attrib.get("n", "")
        txt = tei_elem_text(ldiv)
        if txt and ln:
            out["julian/letters"].append(ParsedPassage("julian/letters", ln, txt, "grc"))

    # Misopogon (tlg012) & Caesars (tlg010)
    for tlg, wid in (("tlg012", "julian/misopogon"), ("tlg010", "julian/caesars")):
        r = ET.parse(sources_dir / f"grc/julian/tlg2003.{tlg}.perseus-grc2.xml").getroot()
        for sdiv in r.findall(".//t:div[@type='textpart'][@subtype='section']", NS):
            sn = sdiv.attrib.get("n", "")
            txt = tei_elem_text(sdiv)
            if txt and sn:
                out[wid].append(ParsedPassage(wid, sn, txt, "grc"))

    # Orations & Open Letters (tlg001..tlg009, tlg011)
    or_map = [
        ("tlg001", "or1", "Oration I"),
        ("tlg003", "or2", "Oration II"),
        ("tlg002", "or3", "Oration III"),
        ("tlg011", "or4", "Oration IV (King Helios)"),
        ("tlg008", "or5", "Oration V (Mother of the Gods)"),
        ("tlg009", "or6", "Oration VI (Uneducated Cynics)"),
        ("tlg007", "or7", "Oration VII (Cynic Heracleios)"),
        ("tlg004", "or8", "Oration VIII (Consolation on Sallust)"),
        ("tlg006", "themistius", "Letter to Themistius"),
        ("tlg005", "athenians", "Letter to the Athenians"),
    ]
    for tlg, prefix, sub in or_map:
        r = ET.parse(sources_dir / f"grc/julian/tlg2003.{tlg}.perseus-grc2.xml").getroot()
        for sdiv in r.findall(".//t:div[@type='textpart'][@subtype='section']", NS):
            sn = sdiv.attrib.get("n", "")
            txt = tei_elem_text(sdiv)
            if txt and sn:
                out["julian/orations"].append(
                    ParsedPassage("julian/orations", f"{prefix}.{sn}", txt, "grc", sub_work=sub)
                )

    return {k: _dedupe_passages(v) for k, v in out.items()}


def parse_julian_en(sources_dir: Path, grc_by_work: Dict[str, List[ParsedPassage]]) -> List[ParsedPassage]:
    en_out: List[ParsedPassage] = []

    # 8a. Against the Galilaeans (Tertullian.org Wright 1923)
    gal_raw = read_text_auto(sources_dir / "en/julian/julian_galileans.htm")
    # Remove footnote section at end
    gal_raw = re.split(r'(?i)<h[23][^>]*>\s*(?:Footnotes|Notes|Bibliography)\b|<p[^>]*>\s*<a[^>]+name="fn', gal_raw)[0]
    gal_raw = re.sub(r'(?is)<span\s+class="?pb"?[^>]*>.*?</span>', " ", gal_raw)
    gal_raw = re.sub(r"(?is)<sup[^>]*>.*?</sup>", "", gal_raw)
    gal_text = strip_html_tags(gal_raw)
    m_b1 = re.search(r"It is, I think, expedient", gal_text)
    if m_b1:
        gal_text = gal_text[m_b1.start() :]
    gal_paras = [
        clean_text(p)
        for p in re.split(r"\n\s*\n", gal_text)
        if len(clean_text(p)) >= 40
        and not re.match(r"^(?:\[Footnotes|Greek text is rendered|Book I\s*$|This text was transcribed)", clean_text(p), re.I)
    ]
    gal_grc_pairs = [(p.section_ref, p.text) for p in grc_by_work.get("julian/against-the-galilaeans", [])]
    if gal_grc_pairs:
        for sref, body in align_paragraphs_to_sections(gal_paras, gal_grc_pairs, max_span=6):
            en_out.append(ParsedPassage("julian/against-the-galilaeans", sref, body, "en"))
    else:
        for idx, p in enumerate(gal_paras, 1):
            en_out.append(ParsedPassage("julian/against-the-galilaeans", str(idx), p, "en"))

    # 8b. Letters (Tertullian.org Wright 1923)
    let_raw = read_text_auto(sources_dir / "en/julian/julian_letters.htm")
    # Remove embedded blockquote footnote blocks
    let_clean = re.sub(r"(?is)<blockquote[^>]*>.*?</blockquote>", "", let_raw)
    let_clean = re.sub(r"(?is)<sup[^>]*>.*?</sup>", "", let_clean)
    # Split on <h3 ...><SPAN class="chapterno">...N.</SPAN>...</h3>
    hdr_re = re.compile(r'(?is)<h3[^>]*>.*?<span[^>]+class="?chapterno"?[^>]*>.*?(\d+)\.?\s*</span>(.*?)</h3>')
    ms = list(hdr_re.finditer(let_clean))
    for i, m in enumerate(ms):
        lnum = m.group(1)
        title = clean_text(strip_html_tags(m.group(2)))
        end = ms[i + 1].start() if i + 1 < len(ms) else len(let_clean)
        body = clean_text(strip_html_tags(let_clean[m.end() : end]))
        body = re.split(r"This text was transcribed by Roger Pearse", body, flags=re.I)[0].strip()
        if body:
            en_out.append(
                ParsedPassage("julian/letters", lnum, f"{title}. {body}" if title else body, "en")
            )

    # 8c. Vol. 1 (PG #48664: Orations 1–5) & Vol. 2 (PG #48768: Orations 6–8, Themistius, Athenians, Caesars, Misopogon)
    def _split_pg_julian(text: str, markers: List[Tuple[str, str, str, str]]) -> None:
        # Find the body occurrence (last occurrence before INDEX) of each heading
        idx_pos = text.rfind("\nINDEX\n")
        if idx_pos > len(text) // 2:
            text = text[:idx_pos]
        found: List[Tuple[int, int, str, str, str]] = []
        cursor = 0
        # Skip TOC (first 3% of book)
        cursor = max(0, text.find("ORATION I\n", 1000)) if "ORATION I\n" in text[1000:] else max(0, text.find("ORATION VI\n", 1000))
        for wid, prefix, sub, pat in markers:
            m = re.search(pat, text[cursor:], re.M)
            if m:
                st = cursor + m.start()
                en = cursor + m.end()
                found.append((st, en, wid, prefix, sub))
                cursor = en
        for i, (st, body_st, wid, prefix, sub) in enumerate(found):
            body_end = found[i + 1][0] if i + 1 < len(found) else len(text)
            chunk = text[body_st:body_end]
            # Strip translator introduction before the actual text (marked by "INTRODUCTION TO" or start of speech)
            chunk = re.sub(r"\[Footnote[^\]]*\]", "", chunk)
            chunk = re.sub(r"\[\d+\]", "", chunk)
            paras = [
                clean_text(p)
                for p in re.split(r"\n\s*\n", chunk)
                if len(clean_text(p)) >= 40
                and not re.match(r"^(?:INTRODUCTION|FOOTNOTES|NOTE\b)", clean_text(p), re.I)
            ]
            # Match against Greek sections for this work/prefix
            if wid in ("julian/caesars", "julian/misopogon"):
                g_pairs = [(p.section_ref, p.text) for p in grc_by_work.get(wid, [])]
            else:
                g_pairs = [
                    (p.section_ref, p.text)
                    for p in grc_by_work.get("julian/orations", [])
                    if p.section_ref.startswith(f"{prefix}.")
                ]
            if g_pairs and paras:
                for sref, body in align_paragraphs_to_sections(paras, g_pairs, max_span=8):
                    en_out.append(ParsedPassage(wid, sref, body, "en", sub_work=sub))
            else:
                for idx, p in enumerate(paras, 1):
                    sref = f"{prefix}.{idx}" if prefix else str(idx)
                    en_out.append(ParsedPassage(wid, sref, p, "en", sub_work=sub))

    v1 = strip_pg_boilerplate(read_text_auto(sources_dir / "en/julian/pg48664.txt"))
    _split_pg_julian(
        v1,
        [
            ("julian/orations", "or1", "Oration I", r"^ORATION I\s*$"),
            ("julian/orations", "or2", "Oration II", r"^ORATION II\s*$"),
            ("julian/orations", "or3", "Oration III", r"^ORATION III\s*$"),
            ("julian/orations", "or4", "Oration IV (King Helios)", r"^ORATION IV\s*$"),
            ("julian/orations", "or5", "Oration V (Mother of the Gods)", r"^ORATION V\s*$"),
        ],
    )
    v2 = strip_pg_boilerplate(read_text_auto(sources_dir / "en/julian/pg48768.txt"))
    _split_pg_julian(
        v2,
        [
            ("julian/orations", "or6", "Oration VI (Uneducated Cynics)", r"^ORATION VI\s*$"),
            ("julian/orations", "or7", "Oration VII (Cynic Heracleios)", r"^ORATION VII\s*$"),
            ("julian/orations", "or8", "Oration VIII (Consolation on Sallust)", r"^ORATION VIII\s*$"),
            ("julian/orations", "themistius", "Letter to Themistius", r"^LETTER TO THEMISTIUS THE PHILOSOPHER\s*$"),
            ("julian/orations", "athenians", "Letter to the Athenians", r"^LETTER TO THE SENATE AND PEOPLE OF ATHENS\s*$"),
            ("julian/caesars", "", "The Caesars", r"^THE CAESARS\s*$"),
            ("julian/misopogon", "", "Misopogon", r"^MISOPOGON, OR, BEARD"),
        ],
    )

    return _dedupe_passages(en_out)


# ---------------------------------------------------------------------------
# 9. Ammianus Marcellinus (Yonge 1862 PG #28587 EN + The Latin Library LA)
# ---------------------------------------------------------------------------


def parse_ammianus_la(sources_dir: Path) -> List[ParsedPassage]:
    passages: List[ParsedPassage] = []
    for bk in range(14, 32):
        raw = read_text_auto(sources_dir / f"la/ammianus/{bk}.shtml", prefer_latin1=True)
        raw_cut = re.split(r"Ammianus\s*</a|The Latin Library", raw, flags=re.I)[0]
        # Books 14-22 use <a name="14.1">.. and Books 23-31 use <a name="1">..
        anc_re = re.compile(rf'(?i)<a\s+name=["\']?(?:{bk}\.)?(\d+)["\']?\s*>')
        ms = list(anc_re.finditer(raw_cut))
        if len(ms) >= 4:
            for i, m in enumerate(ms):
                ch = m.group(1)
                end = ms[i + 1].start() if i + 1 < len(ms) else len(raw_cut)
                body = clean_text(strip_html_tags(raw_cut[m.end() : end]))
                body = re.sub(r"^(?:[IVXLCDM]+\.|\[\s*\d+\s*\])\s+", "", body)
                if body:
                    passages.append(ParsedPassage("ammianus/res-gestae", f"{bk}.{ch}", body, "la", sub_work=f"Book {bk}"))
            continue
        text = strip_html_tags(raw_cut)
        pat = re.compile(r"(?m)^\s*([IVXLCDM]+)\.\s*$")
        ms2 = list(pat.finditer(text))
        cur = 0
        seq: List[Tuple[int, int, int]] = []
        for m in ms2:
            n = roman_to_int(m.group(1))
            if n is not None and cur < n <= cur + 3:
                seq.append((n, m.end(), m.start()))
                cur = n
        for i, (ch_n, st, _) in enumerate(seq):
            end = seq[i + 1][2] if i + 1 < len(seq) else len(text)
            body = clean_text(text[st:end])
            if body:
                passages.append(ParsedPassage("ammianus/res-gestae", f"{bk}.{ch_n}", body, "la", sub_work=f"Book {bk}"))
    return _dedupe_passages(passages)


def parse_ammianus_en(sources_dir: Path) -> List[ParsedPassage]:
    text = strip_pg_boilerplate(read_text_auto(sources_dir / "en/ammianus/pg28587.txt"))
    # Strip footnotes section at end if present
    m_idx = re.search(r"(?m)^INDEX\.?\s*$", text)
    if m_idx and m_idx.start() > len(text) // 2:
        text = text[: m_idx.start()]

    bk_re = re.compile(r"(?m)^BOOK\s+(X[IVX]+|XX[IVX]*|XXX[I]?)\.?\s*$")
    bms = list(bk_re.finditer(text))
    # Keep the body occurrences (after TOC)
    if bms:
        b14 = [m for m in bms if m.group(1) == "XIV"]
        if len(b14) > 1:
            bms = [m for m in bms if m.start() >= b14[-1].start()]

    passages: List[ParsedPassage] = []
    for bi, bm in enumerate(bms):
        bk = roman_to_int(bm.group(1))
        if bk is None or bk < 14 or bk > 31:
            continue
        end = bms[bi + 1].start() if bi + 1 < len(bms) else len(text)
        chunk = text[bm.end() : end]
        # Chapters start with Roman numeral on its own line: "I.\n", "II.\n", ...
        ch_re = re.compile(r"(?m)^([IVXLCDM]+)\.\s*$")
        cms = list(ch_re.finditer(chunk))
        cur = 0
        seq: List[Tuple[int, int, int]] = []
        for cm in cms:
            cn = roman_to_int(cm.group(1))
            if cn is not None and cur < cn <= cur + 3:
                seq.append((cn, cm.end(), cm.start()))
                cur = cn
        for ci, (cn, st, _) in enumerate(seq):
            cend = seq[ci + 1][2] if ci + 1 < len(seq) else len(chunk)
            body = chunk[st:cend]
            body = re.sub(r"\[Footnote[^\]]*\]", "", body)
            body = re.sub(r"\[\d+\]", "", body)
            body = clean_text(body)
            if body:
                passages.append(ParsedPassage("ammianus/res-gestae", f"{bk}.{cn}", body, "en", sub_work=f"Book {bk}"))
    return _dedupe_passages(passages)


# ---------------------------------------------------------------------------
# 10. Lucian of Samosata (Wave B — Fowler 1905 PD EN + Perseus tlg0062 GRC)
# ---------------------------------------------------------------------------


def parse_lucian(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    en_out: List[ParsedPassage] = []
    la_grc_out: List[ParsedPassage] = []

    configs = [
        (
            "lucian/passing-of-peregrinus",
            "grc/lucian/tlg0062.tlg042.perseus-grc2.xml",
            "en/lucian/pg47242.txt",
            r"(?m)^THE DEATH OF PEREGRINE\s*$",
            r"(?m)^(?:THE RUNAWAYS|TOXARIS|NOTES|EXPLANATORY NOTES)\s*$",
        ),
        (
            "lucian/alexander-the-false-prophet",
            "grc/lucian/tlg0062.tlg041.perseus-grc2.xml",
            "en/lucian/pg6585.txt",
            r"(?m)^ALEXANDER THE ORACLE-MONGER\s*$",
            r"(?m)^(?:OF PANTOMIME|LEXIPHANES|THE IMAGINES)\s*$",
        ),
    ]
    for wid, grc_rel, en_rel, start_pat, end_pat in configs:
        root = ET.parse(sources_dir / grc_rel).getroot()
        g_pairs: List[Tuple[str, str]] = []
        for sdiv in root.findall(".//t:div[@type='textpart'][@subtype='section']", NS):
            sn = sdiv.attrib.get("n", "")
            txt = tei_elem_text(sdiv)
            if txt and sn:
                g_pairs.append((sn, txt))
                la_grc_out.append(ParsedPassage(wid, sn, txt, "grc"))

        en_raw = strip_pg_boilerplate(read_text_auto(sources_dir / en_rel))
        starts = list(re.finditer(start_pat, en_raw))
        if starts:
            st = starts[-1].end()
            m_end = re.search(end_pat, en_raw[st:])
            chunk = en_raw[st : st + m_end.start()] if m_end else en_raw[st:]
            paras = [clean_text(p) for p in re.split(r"\n\s*\n", chunk) if len(clean_text(p)) >= 20]
            # Split into sentences/paragraphs if fewer paragraphs than sections so alignment covers all sections
            for sref, body in align_paragraphs_to_sections(paras, g_pairs, max_span=6):
                en_out.append(ParsedPassage(wid, sref, body, "en"))

    return _dedupe_passages(en_out), _dedupe_passages(la_grc_out)


# ---------------------------------------------------------------------------
# 11. Marcus Aurelius (Wave B — George Long 1862 PG #2680 EN + Perseus GRC)
# ---------------------------------------------------------------------------


def parse_marcus_aurelius(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    grc_out: List[ParsedPassage] = []
    root = ET.parse(sources_dir / "grc/marcus-aurelius/tlg0562.tlg001.perseus-grc2.xml").getroot()
    by_book_grc: Dict[int, List[Tuple[str, str]]] = {}
    for bdiv in root.findall(".//t:div[@type='textpart'][@subtype='book']", NS):
        bk = int(bdiv.attrib.get("n", "0") or 0)
        if not bk:
            continue
        for cdiv in bdiv.findall(".//t:div[@type='textpart'][@subtype='chapter']", NS):
            ch = cdiv.attrib.get("n", "")
            txt = tei_elem_text(cdiv)
            if txt and ch:
                sref = f"{bk}.{ch}"
                grc_out.append(ParsedPassage("marcus-aurelius/meditations", sref, txt, "grc", sub_work=f"Book {bk}"))
                by_book_grc.setdefault(bk, []).append((sref, txt))

    en_raw = strip_pg_boilerplate(read_text_auto(sources_dir / "en/marcus-aurelius/pg2680.txt"))
    # Slice from "THE FIRST BOOK" .. "THE TWELFTH BOOK" (skipping the front TOC)
    ordinals = [
        (1, "THE FIRST BOOK"), (2, "THE SECOND BOOK"), (3, "THE THIRD BOOK"), (4, "THE FOURTH BOOK"),
        (5, "THE FIFTH BOOK"), (6, "THE SIXTH BOOK"), (7, "THE SEVENTH BOOK"), (8, "THE EIGHTH BOOK"),
        (9, "THE NINTH BOOK"), (10, "THE TENTH BOOK"), (11, "THE ELEVENTH BOOK"), (12, "THE TWELFTH BOOK"),
    ]
    pos_list: List[Tuple[int, int, int]] = []
    for bk, label in ordinals:
        hits = list(re.finditer(rf"(?m)^\s*{label}\s*$", en_raw))
        if hits:
            m = hits[-1]
            pos_list.append((bk, m.end(), m.start()))
    en_out: List[ParsedPassage] = []
    for i, (bk, st, _) in enumerate(pos_list):
        end = pos_list[i + 1][2] if i + 1 < len(pos_list) else len(en_raw)
        chunk = en_raw[st:end]
        if bk == 12:
            m_app = re.search(r"(?m)^(?:APPENDIX|NOTES|GLOSSARY|THE END)\b", chunk)
            if m_app:
                chunk = chunk[: m_app.start()]
        # Casaubon PG #2680 marks every meditation with Roman numerals "I. ", "II. ", "III. "
        sec_re = re.compile(r"(?m)^([IVXLCDM]+)\.\s+")
        sms = list(sec_re.finditer(chunk))
        cur = 0
        seq: List[Tuple[int, int, int]] = []
        for sm in sms:
            n = roman_to_int(sm.group(1))
            if n is not None and cur < n <= cur + 4:
                seq.append((n, sm.end(), sm.start()))
                cur = n
        g_pairs = by_book_grc.get(bk, [])
        if seq:
            en_sec_texts = []
            for j, (n, bstart, _) in enumerate(seq):
                bend = seq[j + 1][2] if j + 1 < len(seq) else len(chunk)
                body = clean_text(chunk[bstart:bend])
                if body:
                    en_sec_texts.append((n, body))
            if g_pairs and len(en_sec_texts) == len(g_pairs):
                for (sref, _), (_, body) in zip(g_pairs, en_sec_texts):
                    en_out.append(ParsedPassage("marcus-aurelius/meditations", sref, body, "en", sub_work=f"Book {bk}"))
            else:
                for n, body in en_sec_texts:
                    en_out.append(ParsedPassage("marcus-aurelius/meditations", f"{bk}.{n}", body, "en", sub_work=f"Book {bk}"))
        elif g_pairs:
            paras = [clean_text(p) for p in re.split(r"\n\s*\n", chunk) if len(clean_text(p)) >= 15]
            for sref, body in align_paragraphs_to_sections(paras, g_pairs, max_span=4):
                en_out.append(ParsedPassage("marcus-aurelius/meditations", sref, body, "en", sub_work=f"Book {bk}"))

    return _dedupe_passages(en_out), _dedupe_passages(grc_out)


# ---------------------------------------------------------------------------
# 12. Procopius of Caesarea (Wave B — Wars + Secret History EN & GRC)
# ---------------------------------------------------------------------------


def parse_procopius(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    en_out: List[ParsedPassage] = []
    grc_out: List[ParsedPassage] = []

    # 12a. History of the Wars — Greek (tlg4029.tlg001): Books 1..8, chapters 1..N
    r_w = ET.parse(sources_dir / "grc/procopius/tlg4029.tlg001.perseus-grc2.xml").getroot()
    wars_grc_by_bk: Dict[int, List[Tuple[str, str]]] = {}
    for bdiv in r_w.findall(".//t:div[@type='textpart'][@subtype='book']", NS):
        bk = int(bdiv.attrib.get("n", "0") or 0)
        if not bk:
            continue
        for cdiv in bdiv.findall(".//t:div[@type='textpart'][@subtype='chapter']", NS):
            ch = cdiv.attrib.get("n", "")
            txt = tei_elem_text(cdiv)
            if txt and ch:
                sref = f"{bk}.{ch}"
                grc_out.append(ParsedPassage("procopius/history-of-the-wars", sref, txt, "grc", sub_work=f"Book {bk}"))
                wars_grc_by_bk.setdefault(bk, []).append((sref, txt))

    # Dewing EN Vols 1-3 (PG #16764 Bks 1-2, #16765 Bks 3-4, #20298 Bks 5-6)
    vol_books = [
        ("en/procopius/pg16764.txt", [(1, "I"), (2, "II")]),
        ("en/procopius/pg16765.txt", [(3, "III"), (4, "IV")]),
        ("en/procopius/pg20298.txt", [(5, "V"), (6, "VI")]),
    ]
    for rel, bks in vol_books:
        raw = strip_pg_boilerplate(read_text_auto(sources_dir / rel))
        # Strip index/footnotes at end
        m_idx = re.search(r"(?m)^(?:INDEX|FOOTNOTES)\s*$", raw)
        if m_idx and m_idx.start() > len(raw) // 2:
            raw = raw[: m_idx.start()]
        # Find BOOK headings
        bk_positions: List[Tuple[int, int, int]] = []
        for bk, rom in bks:
            hits = list(re.finditer(rf"(?m)^BOOK\s+{rom}\b[^\n]*$", raw))
            if hits:
                m = hits[-1]
                bk_positions.append((bk, m.end(), m.start()))
        for i, (bk, st, _) in enumerate(bk_positions):
            end = bk_positions[i + 1][2] if i + 1 < len(bk_positions) else len(raw)
            chunk = raw[st:end]
            # Dewing chapters start with Roman numeral on its own line: "I", "II", ..., "XXVI" or "I."
            ch_re = re.compile(r"(?m)^\s*([IVXLCDM]+)\.?\s*$")
            cms = list(ch_re.finditer(chunk))
            cur = 0
            seq: List[Tuple[int, int, int]] = []
            for cm in cms:
                cn = roman_to_int(cm.group(1))
                if cn is not None and cur < cn <= cur + 3:
                    seq.append((cn, cm.end(), cm.start()))
                    cur = cn
            if len(seq) >= 5:
                for ci, (cn, cst, _) in enumerate(seq):
                    cend = seq[ci + 1][2] if ci + 1 < len(seq) else len(chunk)
                    body = re.sub(r"\[\d+\]", "", chunk[cst:cend])
                    body = clean_text(body)
                    if body:
                        en_out.append(ParsedPassage("procopius/history-of-the-wars", f"{bk}.{cn}", body, "en", sub_work=f"Book {bk}"))
            else:
                paras = [clean_text(re.sub(r"\[\d+\]", "", p)) for p in re.split(r"\n\s*\n", chunk) if len(clean_text(p)) >= 40]
                g_pairs = wars_grc_by_bk.get(bk, [])
                if bk == 6:
                    # Vol 3 ends at Book 6 chapter 15
                    g_pairs = [x for x in g_pairs if int(x[0].split(".")[1]) <= 15]
                for sref, body in align_paragraphs_to_sections(paras, g_pairs, max_span=12):
                    en_out.append(ParsedPassage("procopius/history-of-the-wars", sref, body, "en", sub_work=f"Book {bk}"))

    # 12b. Secret History (Anecdota) — Greek (tlg4029.tlg002) & Athenian Society 1896 EN (PG #12916)
    r_s = ET.parse(sources_dir / "grc/procopius/tlg4029.tlg002.perseus-grc2.xml").getroot()
    for cdiv in r_s.findall(".//t:div[@type='textpart'][@subtype='chapter']", NS):
        ch = cdiv.attrib.get("n", "")
        txt = tei_elem_text(cdiv)
        if txt and ch:
            grc_out.append(ParsedPassage("procopius/secret-history", ch, txt, "grc"))

    sh_raw = strip_pg_boilerplate(read_text_auto(sources_dir / "en/procopius/pg12916.txt"))
    # Chapters CHAPTER I .. CHAPTER XXX
    ch_re = re.compile(r"(?m)^CHAPTER\s+([IVXLCDM]+)\.?\s*$")
    cms = list(ch_re.finditer(sh_raw))
    # Take chapters after TOC (last CHAPTER I)
    c1s = [m for m in cms if m.group(1) == "I"]
    if len(c1s) > 1:
        cms = [m for m in cms if m.start() >= c1s[-1].start()]
    for i, cm in enumerate(cms):
        cn = roman_to_int(cm.group(1))
        if cn is None:
            continue
        end = cms[i + 1].start() if i + 1 < len(cms) else len(sh_raw)
        chunk = sh_raw[cm.end() : end]
        if i + 1 == len(cms):
            m_notes = re.search(r"(?m)^(?:NOTES|APPENDIX|FOOTNOTES)\s*$", chunk)
            if m_notes:
                chunk = chunk[: m_notes.start()]
        body = clean_text(re.sub(r"\[\d+\]", "", chunk))
        if body:
            en_out.append(ParsedPassage("procopius/secret-history", str(cn), body, "en"))

    return _dedupe_passages(en_out), _dedupe_passages(grc_out)


# ---------------------------------------------------------------------------
# 13. Zosimus (Wave B — Green & Chaplin 1814 EN + First1KGreek tlg4084 GRC)
# ---------------------------------------------------------------------------


def parse_zosimus(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    grc_out: List[ParsedPassage] = []
    by_bk_grc: Dict[int, List[Tuple[str, str]]] = {}
    root = ET.parse(sources_dir / "grc/zosimus/tlg4084.tlg001.1st1K-grc1.xml").getroot()
    for bdiv in root.findall(".//t:div[@type='textpart'][@subtype='book']", NS):
        bk = int(bdiv.attrib.get("n", "0") or 0)
        if not bk:
            continue
        for cdiv in bdiv.findall(".//t:div[@type='textpart'][@subtype='chapter']", NS):
            ch = cdiv.attrib.get("n", "")
            txt = tei_elem_text(cdiv)
            if txt and ch:
                sref = f"{bk}.{ch}"
                grc_out.append(ParsedPassage("zosimus/new-history", sref, txt, "grc", sub_work=f"Book {bk}"))
                by_bk_grc.setdefault(bk, []).append((sref, txt))

    en_out: List[ParsedPassage] = []
    for bk in range(1, 7):
        raw = read_text_auto(sources_dir / f"en/zosimus/zosimus0{bk}_book{bk}.htm")
        raw = re.split(r"(?i)This text was transcribed|All material on this page", raw)[0]
        raw = re.sub(r"(?is)<sup[^>]*>.*?</sup>", "", raw)
        text = strip_html_tags(raw)
        # Drop title banner before book text
        m_b = re.search(rf"(?i)BOOK\s+(?:[IVX]+|{bk})\b", text)
        if m_b:
            text = text[m_b.end() :]
        paras = [
            clean_text(p)
            for p in re.split(r"\n\s*\n", text)
            if len(clean_text(p)) >= 40
            and not re.match(r"^(?:Zosimus,\s*New History|Book\s+\d|\[?Footnotes)", clean_text(p), re.I)
        ]
        g_pairs = by_bk_grc.get(bk, [])
        if g_pairs and paras:
            for sref, body in align_paragraphs_to_sections(paras, g_pairs, max_span=8):
                en_out.append(ParsedPassage("zosimus/new-history", sref, body, "en", sub_work=f"Book {bk}"))
        else:
            for idx, p in enumerate(paras, 1):
                en_out.append(ParsedPassage("zosimus/new-history", f"{bk}.{idx}", p, "en", sub_work=f"Book {bk}"))

    return _dedupe_passages(en_out), _dedupe_passages(grc_out)


# ---------------------------------------------------------------------------
# 14. Eutropius (Wave B — Watson 1853 EN + The Latin Library LA)
# ---------------------------------------------------------------------------


def parse_eutropius(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    la_out: List[ParsedPassage] = []
    by_bk_la: Dict[int, List[Tuple[str, str]]] = {}
    for bk in range(1, 11):
        chs = _parse_latin_library_bracketed(sources_dir / f"la/eutropius/eutropius{bk}.shtml", "Eutropius")
        for ch, body in chs:
            sref = f"{bk}.{ch}"
            la_out.append(ParsedPassage("eutropius/breviarium", sref, body, "la", sub_work=f"Book {bk}"))
            by_bk_la.setdefault(bk, []).append((sref, body))

    raw = read_text_auto(sources_dir / "en/eutropius/eutropius_en.htm")
    raw = re.split(r"(?i)This text was transcribed|Footnotes\s*</h", raw)[0]
    raw = re.sub(r"(?is)<sup[^>]*>.*?</sup>", "", raw)
    text = strip_html_tags(raw)
    bk_re = re.compile(r"(?m)^\s*BOOK\s+([IVX]+)\.?\s*$", re.I)
    bms = list(bk_re.finditer(text))
    en_out: List[ParsedPassage] = []
    for i, bm in enumerate(bms):
        bk = roman_to_int(bm.group(1))
        if bk is None or bk < 1 or bk > 10:
            continue
        end = bms[i + 1].start() if i + 1 < len(bms) else len(text)
        chunk = text[bm.end() : end]
        # Chapters start with Roman numerals I., II., ...
        ch_re = re.compile(r"(?m)^\s*([IVXLCDM]+)\.\s+")
        cms = list(ch_re.finditer(chunk))
        cur = 0
        seq: List[Tuple[int, int, int]] = []
        for cm in cms:
            cn = roman_to_int(cm.group(1))
            if cn is not None and cur < cn <= cur + 3:
                seq.append((cn, cm.end(), cm.start()))
                cur = cn
        if seq:
            for j, (cn, st, _) in enumerate(seq):
                cend = seq[j + 1][2] if j + 1 < len(seq) else len(chunk)
                body = clean_text(re.sub(r"\[\d+\]", "", chunk[st:cend]))
                if body:
                    en_out.append(ParsedPassage("eutropius/breviarium", f"{bk}.{cn}", body, "en", sub_work=f"Book {bk}"))
        else:
            paras = [clean_text(p) for p in re.split(r"\n\s*\n", chunk) if len(clean_text(p)) >= 30]
            for sref, body in align_paragraphs_to_sections(paras, by_bk_la.get(bk, [])):
                en_out.append(ParsedPassage("eutropius/breviarium", sref, body, "en", sub_work=f"Book {bk}"))

    return _dedupe_passages(en_out), _dedupe_passages(la_out)


# ---------------------------------------------------------------------------
# 15. Jordanes (Wave B — Mierow 1915 PG #14809 EN + The Latin Library LA)
# ---------------------------------------------------------------------------


def parse_jordanes(sources_dir: Path) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    # Latin: iordanes1.html uses 60 explicit <a name="I"> .. <a name="LX"> anchors!
    la_raw = read_text_auto(sources_dir / "la/jordanes/iordanes1.html", prefer_latin1=True)
    la_cut = re.split(r"The Latin Library", la_raw, flags=re.I)[0]
    anc_re = re.compile(r'(?i)<a\s+name=["\']?([IVXLCDM]+)["\']?\s*>')
    ms = list(anc_re.finditer(la_cut))
    la_out: List[ParsedPassage] = []
    for i, m in enumerate(ms):
        cn = roman_to_int(m.group(1))
        if cn is None:
            continue
        end = ms[i + 1].start() if i + 1 < len(ms) else len(la_cut)
        body = clean_text(strip_html_tags(la_cut[m.end() : end]))
        body = re.sub(r"^[IVXLCDM]+\.?\s+", "", body)
        if body:
            la_out.append(ParsedPassage("jordanes/getica", str(cn), body, "la"))

    # English: PG #14809 Mierow 1908/1915 starts at "Though it had been my wish"
    en_raw = strip_pg_boilerplate(read_text_auto(sources_dir / "en/jordanes/pg14809.txt"))
    m_start = re.search(r"Though it had been my wish", en_raw)
    if m_start:
        en_raw = en_raw[m_start.start() :]
    m_end = re.search(r"(?m)^(?:NOTES|COMMENTARY|INDEX|GENEALOGICAL|CHRONOLOGICAL)\s*$", en_raw)
    if m_end and m_end.start() > len(en_raw) // 3:
        en_raw = en_raw[: m_end.start()]
    en_clean = re.sub(r"\[Sidenote:[^\]]*\]", "", en_raw)
    en_clean = re.sub(r"(?m)[ \t]{3,}\d{1,3}[ \t]*$", "", en_clean)
    en_clean = re.sub(r"\[\d+\]", "", en_clean)
    paras = [clean_text(p) for p in re.split(r"\n\s*\n", en_clean) if len(clean_text(p)) >= 40]
    la_pairs = [(p.section_ref, p.text) for p in la_out]
    en_out: List[ParsedPassage] = []
    for sref, body in align_paragraphs_to_sections(paras, la_pairs, max_span=8):
        en_out.append(ParsedPassage("jordanes/getica", sref, body, "en"))

    return _dedupe_passages(en_out), _dedupe_passages(la_out)


# ---------------------------------------------------------------------------
# Master orchestrator
# ---------------------------------------------------------------------------


def parse_all_sources(
    sources_dir: Path,
    groups: Optional[Sequence[str]] = None,
) -> Tuple[List[ParsedPassage], List[ParsedPassage]]:
    """Parse all (or selected) groups. Returns (en_passages, orig_passages)."""
    wanted = set(groups) if groups else None
    en_all: List[ParsedPassage] = []
    orig_all: List[ParsedPassage] = []

    def want(g: str) -> bool:
        return wanted is None or g in wanted

    if want("josephus"):
        for wid, grc_rel, en_rel, has_b, has_c in [
            ("josephus/antiquities-of-the-jews", "grc/josephus/tlg0526.tlg001.perseus-grc2.xml", "en/josephus/pg2848.txt", True, True),
            ("josephus/the-jewish-war", "grc/josephus/tlg0526.tlg004.perseus-grc2.xml", "en/josephus/pg2850.txt", True, True),
            ("josephus/against-apion", "grc/josephus/tlg0526.tlg003.perseus-grc2.xml", "en/josephus/pg2849.txt", True, False),
        ]:
            gp, w2n = parse_josephus_grc_with_map(sources_dir / grc_rel, wid, has_b, has_c)
            orig_all.extend(gp)
            en_all.extend(parse_josephus_en_books_chapters(sources_dir / en_rel, wid, w2n, has_chapters=has_c))
        gp_l, w2n_l = parse_josephus_grc_with_map(sources_dir / "grc/josephus/tlg0526.tlg002.perseus-grc2.xml", "josephus/life", False, False)
        orig_all.extend(gp_l)
        en_all.extend(parse_josephus_life_en(sources_dir / "en/josephus/pg2846.txt", w2n_l))

    if want("philo"):
        for bnum, slug, _title, _tlg, _tbk in PHILO_TREATISES:
            p = sources_dir / f"en/philo/book{bnum}.html"
            if p.is_file():
                en_all.extend(parse_philo_en_book(p, f"philo/{slug}"))
        orig_all.extend(parse_philo_grc_all(sources_dir))

    if want("tacitus"):
        e, o = parse_tacitus(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("pliny"):
        la_p = parse_pliny_la(sources_dir)
        orig_all.extend(la_p)
        en_all.extend(parse_pliny_en(sources_dir, la_p))

    if want("suetonius"):
        orig_all.extend(parse_suetonius_la(sources_dir))
        en_all.extend(parse_suetonius_en(sources_dir))

    if want("origo-constantini"):
        e, o = parse_origo_constantini(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("pseudepigrapha"):
        en_all.extend(parse_charles_1enoch(sources_dir))
        en_all.extend(parse_charles_jubilees(sources_dir))
        en_all.extend(parse_charles_aristeas(sources_dir))
        en_all.extend(parse_charles_djvu_three(sources_dir))
        orig_all.extend(parse_psalms_of_solomon_grc(sources_dir))

    if want("julian"):
        grc_j = parse_julian_grc(sources_dir)
        for v in grc_j.values():
            orig_all.extend(v)
        en_all.extend(parse_julian_en(sources_dir, grc_j))

    if want("ammianus"):
        orig_all.extend(parse_ammianus_la(sources_dir))
        en_all.extend(parse_ammianus_en(sources_dir))

    if want("lucian"):
        e, o = parse_lucian(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("marcus-aurelius"):
        e, o = parse_marcus_aurelius(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("procopius"):
        e, o = parse_procopius(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("zosimus"):
        e, o = parse_zosimus(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("eutropius"):
        e, o = parse_eutropius(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    if want("jordanes"):
        e, o = parse_jordanes(sources_dir)
        en_all.extend(e)
        orig_all.extend(o)

    return _dedupe_passages(en_all), _dedupe_passages(orig_all)
