"""Format parsers for cc0/pipelines/historic-books/ (ThML XML, Project Gutenberg, IA OCR, BookOfConcord, Wikisource).

Every parser emits a clean sequence of `ParsedBlock` items with:
  - NFC-normalized Unicode text, zero soft hyphens
  - Zero Gutenberg headers/footers/transcriber notes or CCEL/Logos/Google Books boilerplate
  - Section hierarchy (`div_path`, `div_titles`, `section_ref`)
  - Extracted canonical OSIS `scripture_refs`
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from scripture import extract_scripture_refs


@dataclass
class ParsedBlock:
    block_id: str
    block_type: str  # "heading" | "paragraph" | "verse" | "note"
    text: str
    div_path: List[str] = field(default_factory=list)
    div_titles: List[str] = field(default_factory=list)
    section_ref: str = ""
    level: Optional[int] = None
    scripture_refs: List[str] = field(default_factory=list)
    is_editorial: bool = False
    language: str = "en"
    note_n: Optional[int] = None
    note_anchor: Optional[str] = None


# Boilerplate paragraph/line patterns stripped proactively during parsing.
_DROP_PARA_PATTERNS = [
    re.compile(r"This\s+text\s+was\s+prepared\s+by\s+Logos\s+Research\s+Systems", re.I),
    re.compile(r"^\s*\[?\s*Transcriber'?s?\s+Note\b", re.I),
    re.compile(r"^\s*Produced\s+by\s+.{0,180}(?:Online\s+Distributed\s+Proofreading|pgdp\.net|Project\s+Gutenberg)", re.I),
    re.compile(r"Project\s+Gutenberg(?:\s+eBook|\s+License|-tm|Literary\s+Archive)", re.I),
    re.compile(r"This\s+is\s+['\"]Part\s+1['\"]\s+of\s+the\s+work", re.I),
    re.compile(r"Digitized\s+by\s+the\s+Internet\s+Archive", re.I),
    re.compile(r"This\s+is\s+a\s+digital\s+copy\s+of\s+a\s+book\s+that\s+was\s+preserved", re.I),
    re.compile(r"Scanned\s+by\s+Harry\s+Plantinga", re.I),
    re.compile(r"Banner\s+of\s+Truth\s+Trust", re.I),
    re.compile(r"AGES\s+Software", re.I),
    re.compile(r"^\s*[-—–_=*]{4,}\s*$"),
]


def clean_text(s: str) -> str:
    """NFC-normalize, drop soft hyphens and control chars, collapse whitespace."""
    if not s:
        return ""
    s = s.replace("\u00ad", "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"[ \t\f\v]+", " ", s)
    s = re.sub(r" *\n *", " ", s)
    s = re.sub(r" {2,}", " ", s)
    return s.strip()


def should_drop_boilerplate(text: str) -> bool:
    if not text or not text.strip():
        return True
    for rx in _DROP_PARA_PATTERNS:
        if rx.search(text):
            return True
    return False


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _collect_osis(el: ET.Element) -> List[str]:
    refs: List[str] = []
    for sub in el.iter():
        if _strip_ns(sub.tag) == "scripRef":
            for attr in ("osisRef", "parsed", "passage"):
                val = sub.attrib.get(attr)
                if val:
                    refs.append(val)
    return refs


def _element_text_without_notes(el: ET.Element) -> Tuple[str, List[ET.Element], List[str]]:
    """Extract plain text from an element while detaching nested <note> elements and collecting <scripRef>."""
    parts: List[str] = []
    notes: List[ET.Element] = []
    osis: List[str] = []

    def walk(node: ET.Element) -> None:
        t = _strip_ns(node.tag)
        if t == "note":
            notes.append(node)
            if node.tail:
                parts.append(node.tail)
            return
        if t == "pb":
            if node.tail:
                parts.append(" " + node.tail)
            return
        if t == "scripRef":
            for attr in ("osisRef", "parsed"):
                if node.attrib.get(attr):
                    osis.append(node.attrib[attr])
        if node.text:
            parts.append(node.text)
        for child in node:
            walk(child)
        if node.tail and node is not el:
            parts.append(node.tail)

    walk(el)
    return clean_text("".join(parts)), notes, osis


def _div_title_clean(el: ET.Element) -> str:
    return clean_text(el.attrib.get("title", ""))


def _is_skipped_thml_div(div_id: str, title: str, cfg: Dict[str, Any]) -> bool:
    skip_ids = set(cfg.get("skip_div_ids", []))
    if div_id in skip_ids:
        return True
    low = title.lower()
    if cfg.get("skip_front_matter", True):
        if low in (
            "title page", "titlepage", "contents", "table of contents",
            "indexes", "index", "index of scripture references",
            "index of pages of the print edition", "latin words and phrases",
            "german words and phrases", "fac-simile pages",
            "fac-simile of title-pages and first pages of prefaces.",
            "original table of contents",
        ):
            return True
        if low.startswith("index of ") or low.startswith("table i.") or low.startswith("table ii.") or low.startswith("table iii.") or low.startswith("general index"):
            return True
    for pat in cfg.get("skip_div_title_patterns", []):
        if re.search(pat, title, re.I):
            return True
    return False


def parse_thml(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a CCEL ThML XML file (optionally slicing specific div_ids or parallel table columns)."""
    raw = path.read_bytes()
    # Guard against bare XML entities sometimes found in older CCEL XML files
    root = ET.fromstring(raw)
    body = None
    for el in root.iter():
        if _strip_ns(el.tag) == "ThML.body":
            body = el
            break
    if body is None:
        raise ValueError(f"No <ThML.body> found in {path}")

    target_divs: Optional[List[str]] = cfg.get("div_ids")
    table_col: Optional[int] = cfg.get("table_col")  # e.g. 0 for original language, 1 for English in Schaff
    lang_mode: Optional[str] = cfg.get("lang_mode")  # "only_lang" or "exclude_lang"
    lang_filter_vals = {x.lower() for x in cfg.get("lang_filter", [])}
    min_para_chars = int(cfg.get("min_para_chars", 2))

    # Locate starting roots
    roots: List[Tuple[ET.Element, List[str], List[str]]] = []
    if target_divs:
        wanted = set(target_divs)

        def find_targets(el: ET.Element, dp: List[str], dt: List[str]) -> None:
            tag = _strip_ns(el.tag)
            if tag in ("div1", "div2", "div3", "div4", "div5"):
                did = el.attrib.get("id", "")
                dtitle = _div_title_clean(el)
                ndp = dp + ([did] if did else [])
                ndt = dt + ([dtitle] if dtitle else [])
                if did in wanted:
                    roots.append((el, ndp, ndt))
                    return
                for ch in el:
                    find_targets(ch, ndp, ndt)
            else:
                for ch in el:
                    find_targets(ch, dp, dt)

        find_targets(body, [], [])
    else:
        roots = [(body, [], [])]

    blocks: List[ParsedBlock] = []
    counter = 0
    note_counter = 0

    def next_id(prefix: str, raw_id: Optional[str] = None) -> str:
        nonlocal counter
        counter += 1
        if raw_id:
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_id).strip("_")
            if safe:
                return safe
        return f"{prefix}{counter:05d}"

    seen_ids: set[str] = set()

    def unique_id(base: str) -> str:
        cand = base
        idx = 2
        while cand in seen_ids:
            cand = f"{base}.{idx}"
            idx += 1
        seen_ids.add(cand)
        return cand

    def make_sec_ref(dt: List[str]) -> str:
        clean_titles = [t for t in dt if t]
        return " — ".join(clean_titles[-2:]) if clean_titles else ""

    def emit_table_col(tbl: ET.Element, dp: List[str], dt: List[str]) -> None:
        assert table_col is not None
        for row in tbl.findall(".//tr"):
            tds = [c for c in row if _strip_ns(c.tag) in ("td", "th")]
            if len(tds) <= table_col:
                continue
            cell = tds[table_col]
            txt, notes, osis = _element_text_without_notes(cell)
            if len(txt) < min_para_chars or should_drop_boilerplate(txt):
                continue
            # Heuristic heading check for short bold/centered/all-caps table headers
            is_head = (
                len(txt) <= 140
                and (
                    _strip_ns(cell.tag) == "th"
                    or bool(re.match(r"^(?:Article|Articulus|Frage|Question|Antwort|Answer|Sessio|Session|Canon|Caput|Chapter|PART|HEAD|I+|V|X)\b", txt))
                )
                and not txt.endswith((".", ";", ":", "?"))
            )
            bid = unique_id(next_id("t", cell.attrib.get("id")))
            blocks.append(
                ParsedBlock(
                    block_id=bid,
                    block_type="heading" if is_head else "paragraph",
                    level=3 if is_head else None,
                    text=txt,
                    div_path=list(dp),
                    div_titles=list(dt),
                    section_ref=make_sec_ref(dt),
                    scripture_refs=extract_scripture_refs(txt, osis),
                    is_editorial=False,
                    language=default_lang,
                )
            )
            for n_el in notes:
                emit_note(n_el, bid, dp, dt)

    def emit_note(n_el: ET.Element, anchor: str, dp: List[str], dt: List[str]) -> None:
        nonlocal note_counter
        ntxt = clean_text("".join(n_el.itertext()))
        if not ntxt or should_drop_boilerplate(ntxt):
            return
        note_counter += 1
        n_num_raw = n_el.attrib.get("n")
        n_num = int(n_num_raw) if (n_num_raw and n_num_raw.isdigit()) else note_counter
        nid = unique_id(next_id("n", n_el.attrib.get("id")))
        blocks.append(
            ParsedBlock(
                block_id=nid,
                block_type="note",
                text=ntxt,
                div_path=list(dp),
                div_titles=list(dt),
                section_ref=make_sec_ref(dt),
                scripture_refs=extract_scripture_refs(ntxt, _collect_osis(n_el)),
                is_editorial=True,
                language=default_lang,
                note_n=n_num,
                note_anchor=anchor,
            )
        )

    def lang_allowed(el: ET.Element, inherited_lang: Optional[str]) -> bool:
        if not lang_mode:
            return True
        el_lang = (el.attrib.get("lang") or inherited_lang or "").lower()
        if lang_mode == "only_lang":
            return el_lang in lang_filter_vals
        if lang_mode == "exclude_lang":
            return el_lang not in lang_filter_vals
        return True

    def walk(el: ET.Element, dp: List[str], dt: List[str], inherited_lang: Optional[str] = None) -> None:
        tag = _strip_ns(el.tag)
        cur_lang = el.attrib.get("lang") or inherited_lang

        if tag in ("div1", "div2", "div3", "div4", "div5"):
            did = el.attrib.get("id", "")
            dtitle = _div_title_clean(el)
            if _is_skipped_thml_div(did, dtitle, cfg):
                return
            ndp = dp + ([did] if did and (not dp or dp[-1] != did) else [])
            ndt = dt + ([dtitle] if dtitle and (not dt or dt[-1] != dtitle) else [])
            # Emit section heading from div title if meaningful and table_col isn't duplicating it
            if dtitle and not should_drop_boilerplate(dtitle) and table_col is None and lang_allowed(el, cur_lang):
                lvl = min(4, max(1, int(tag[3])))
                bid = unique_id(next_id("h", f"{did}-h" if did else None))
                blocks.append(
                    ParsedBlock(
                        block_id=bid,
                        block_type="heading",
                        level=lvl,
                        text=dtitle,
                        div_path=list(ndp),
                        div_titles=list(ndt),
                        section_ref=make_sec_ref(ndt),
                        scripture_refs=extract_scripture_refs(dtitle),
                        is_editorial=False,
                        language=default_lang,
                    )
                )
            for ch in el:
                walk(ch, ndp, ndt, cur_lang)
            return

        if tag == "table":
            if table_col is not None:
                emit_table_col(el, dp, dt)
                return
            # Non-parallel table: walk cells; emit bare <td>/<th> text when cells lack block children
            for row in el.findall(".//tr"):
                cells = [c for c in row if _strip_ns(c.tag) in ("td", "th")]
                for cell in cells:
                    if cell.findall(".//p") or cell.findall(".//h1") or cell.findall(".//h2") or cell.findall(".//h3"):
                        for ch in cell:
                            walk(ch, dp, dt, cur_lang)
                    else:
                        if not lang_allowed(cell, cur_lang):
                            continue
                        txt, notes, osis = _element_text_without_notes(cell)
                        if len(txt) < min_para_chars or should_drop_boilerplate(txt):
                            continue
                        bid = unique_id(next_id("t", cell.attrib.get("id")))
                        blocks.append(
                            ParsedBlock(
                                block_id=bid,
                                block_type="paragraph",
                                text=txt,
                                div_path=list(dp),
                                div_titles=list(dt),
                                section_ref=make_sec_ref(dt),
                                scripture_refs=extract_scripture_refs(txt, osis),
                                is_editorial=False,
                                language=default_lang,
                            )
                        )
                        for n_el in notes:
                            emit_note(n_el, bid, dp, dt)
            return

        if table_col is not None:
            # In parallel table-column mode, skip narrative editorial <p> outside tables
            # unless explicitly included via include_non_table_headings
            for ch in el:
                walk(ch, dp, dt, cur_lang)
            return

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            if not lang_allowed(el, cur_lang):
                return
            txt, notes, osis = _element_text_without_notes(el)
            if not txt or should_drop_boilerplate(txt):
                return
            # Avoid duplicate consecutive identical heading right after div title
            if blocks and blocks[-1].block_type == "heading" and blocks[-1].text.lower() == txt.lower():
                return
            bid = unique_id(next_id("h", el.attrib.get("id")))
            blocks.append(
                ParsedBlock(
                    block_id=bid,
                    block_type="heading",
                    level=min(4, int(tag[1])),
                    text=txt,
                    div_path=list(dp),
                    div_titles=list(dt),
                    section_ref=make_sec_ref(dt),
                    scripture_refs=extract_scripture_refs(txt, osis),
                    is_editorial=False,
                    language=default_lang,
                )
            )
            for n_el in notes:
                emit_note(n_el, bid, dp, dt)
            return

        if tag == "verse":
            if not lang_allowed(el, cur_lang):
                return
            lines = [clean_text("".join(l.itertext())) for l in el.findall(".//l")]
            txt = "\n".join(l for l in lines if l) or clean_text("".join(el.itertext()))
            if len(txt) < min_para_chars or should_drop_boilerplate(txt):
                return
            bid = unique_id(next_id("v", el.attrib.get("id")))
            blocks.append(
                ParsedBlock(
                    block_id=bid,
                    block_type="verse",
                    text=txt,
                    div_path=list(dp),
                    div_titles=list(dt),
                    section_ref=make_sec_ref(dt),
                    scripture_refs=extract_scripture_refs(txt, _collect_osis(el)),
                    is_editorial=False,
                    language=default_lang,
                )
            )
            return

        if tag in ("p", "li", "argument"):
            if not lang_allowed(el, cur_lang):
                return
            txt, notes, osis = _element_text_without_notes(el)
            if len(txt) < min_para_chars or should_drop_boilerplate(txt):
                return
            bid = unique_id(next_id("p", el.attrib.get("id")))
            blocks.append(
                ParsedBlock(
                    block_id=bid,
                    block_type="paragraph",
                    text=txt,
                    div_path=list(dp),
                    div_titles=list(dt),
                    section_ref=make_sec_ref(dt),
                    scripture_refs=extract_scripture_refs(txt, osis),
                    is_editorial=False,
                    language=default_lang,
                )
            )
            for n_el in notes:
                emit_note(n_el, bid, dp, dt)
            return

        for ch in el:
            walk(ch, dp, dt, cur_lang)

    for r_el, dp, dt in roots:
        if _strip_ns(r_el.tag) in ("div1", "div2", "div3", "div4", "div5"):
            for ch in r_el:
                walk(ch, dp, dt, r_el.attrib.get("lang"))
        else:
            walk(r_el, dp, dt, None)

    return blocks


# ---------------------------------------------------------------------------
# Project Gutenberg plain-text parser
# ---------------------------------------------------------------------------

_PG_START_RE = re.compile(r"\*\*\*\s*START\s+OF\s+(?:THE|THIS)\s+PROJECT\s+GUTENBERG[^\n]*\*\*\*", re.I)
_PG_END_RE = re.compile(r"\*\*\*\s*END\s+OF\s+(?:THE|THIS)\s+PROJECT\s+GUTENBERG[^\n]*\*\*\*", re.I)
_PG_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:PART|BOOK|SECTION|CHAPTER|STAGE|ARTICLE|CONVERSATION|LETTER|SERMON|DISCOURSE|MEDITATION|MANSION|DAY|WEEK|SESSION)\s+[IVXLCDM0-9]+[^\n]{0,120}"
    r"|(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH)\s+(?:PART|BOOK|STAGE|CONVERSATION|LETTER|CHAPTER|MANSION)[^\n]{0,100}"
    r"|(?:PREFACE|INTRODUCTION|CONCLUSION|APPENDIX|TO\s+THE\s+READER|PROLOGUE|EPILOGUE|SPIRITUAL\s+MAXIMS|THE\s+AUTHOR'?S\s+APOLOGY)[^\n]{0,80}"
    r"|[IVXLCDM]{1,7}\.\s+[A-Z][^\n]{2,110}"
    r")$"
)


def strip_gutenberg_envelope(raw_text: str) -> str:
    """Strictly strip Project Gutenberg header, footer, and transcriber notes."""
    text = raw_text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    m_start = _PG_START_RE.search(text)
    if m_start:
        text = text[m_start.end():]
    m_end = _PG_END_RE.search(text)
    if m_end:
        text = text[:m_end.start()]
    # Strip bracketed transcriber note blocks even across multiple paragraphs
    text = re.sub(r"\[Transcriber'?s?\s+Note\s*:.*?\]", "", text, flags=re.I | re.S)
    text = re.sub(
        r"(?:^|\n)\s*Transcriber'?s?\s+Note\s*:.*?(?=\n\s*\n)",
        "\n",
        text,
        flags=re.I | re.S,
    )
    return text.strip()


def parse_gutenberg(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a Project Gutenberg UTF-8 plain text file with strict boilerplate stripping."""
    raw = path.read_text("utf-8", "replace")
    body = strip_gutenberg_envelope(raw)

    # Optional explicit start/end slicing inside the Gutenberg body
    if cfg.get("start_regex"):
        m = re.search(cfg["start_regex"], body, re.I | re.M)
        if m:
            body = body[m.start():]
    if cfg.get("end_regex"):
        m = re.search(cfg["end_regex"], body, re.I | re.M)
        if m:
            body = body[:m.start()]

    raw_paras = re.split(r"\n\s*\n+", body)
    blocks: List[ParsedBlock] = []
    cur_section = cfg.get("initial_section", "")
    cur_div_idx = 0
    seq_n = 0

    for rp in raw_paras:
        cleaned = clean_text(rp)
        if len(cleaned) < 2 or should_drop_boilerplate(cleaned):
            continue
        # Drop Gutenberg-style standalone illustration captions / editorial lines
        if re.fullmatch(r"\[(?:Illustration|Footnote|Transcriber)[^\]]*\]", cleaned, re.I):
            continue
        if re.match(r"^(?:End\s+of\s+(?:the\s+)?Project\s+Gutenberg|Updated\s+editions\s+will\s+replace)", cleaned, re.I):
            break

        # Detect headings
        is_all_caps_heading = (
            3 <= len(cleaned) <= 100
            and cleaned.isupper()
            and bool(re.search(r"[A-Z]{3,}", cleaned))
            and not cleaned.endswith(",")
        )
        is_heading = (len(cleaned) <= 140 and bool(_PG_HEADING_RE.match(cleaned))) or is_all_caps_heading

        seq_n += 1
        if is_heading:
            cur_div_idx += 1
            cur_section = cleaned
            blocks.append(
                ParsedBlock(
                    block_id=f"s{cur_div_idx:04d}-h",
                    block_type="heading",
                    level=2,
                    text=cleaned,
                    div_path=[f"s{cur_div_idx:04d}"],
                    div_titles=[cur_section],
                    section_ref=cur_section,
                    scripture_refs=extract_scripture_refs(cleaned),
                    is_editorial=False,
                    language=default_lang,
                )
            )
        else:
            blocks.append(
                ParsedBlock(
                    block_id=f"p{seq_n:05d}",
                    block_type="paragraph",
                    text=cleaned,
                    div_path=[f"s{cur_div_idx:04d}"] if cur_div_idx else ["s0000"],
                    div_titles=[cur_section] if cur_section else [],
                    section_ref=cur_section,
                    scripture_refs=extract_scripture_refs(cleaned),
                    is_editorial=False,
                    language=default_lang,
                )
            )

    return blocks


# ---------------------------------------------------------------------------
# Internet Archive OCR (_djvu.txt) parser
# ---------------------------------------------------------------------------

def _clean_ia_ocr_slice(raw: str, running_header_pats: Sequence[str]) -> List[str]:
    """Normalize IA _djvu.txt: drop running headers/page numbers, join hyphenated line wraps, split paragraphs."""
    text = raw.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")
    compiled_headers = [re.compile(p, re.I) for p in running_header_pats]

    cleaned_lines: List[str] = []
    for line in text.split("\n"):
        s = re.sub(r"[ \t]+", " ", line).strip()
        if not s:
            cleaned_lines.append("")
            continue
        # Drop bare page numbers, Roman folio numbers, or printer signatures ("VOL. I. D")
        if re.fullmatch(r"(?:[0-9]{1,4}|[ivxlcIVXLC]{1,7}|VOL\.\s*[IVX0-9]+\.?\s*[A-Z]?|p\.\s*\d+\.?)", s):
            continue
        if any(rx.search(s) for rx in compiled_headers):
            continue
        cleaned_lines.append(s)

    joined = "\n".join(cleaned_lines)
    # Rejoin end-of-line hyphenations (word-\nnext -> wordnext)
    joined = re.sub(r"([A-Za-zÀ-ÿ])-\n([a-zà-ÿ])", r"\1\2", joined)

    # Split into candidate paragraphs on blank lines
    raw_paras = re.split(r"\n{2,}", joined)
    out: List[str] = []
    for rp in raw_paras:
        p = clean_text(rp)
        if not p or len(p) < 3:
            continue
        # Drop single-character OCR specks or pure punctuation noise
        alpha = sum(1 for ch in p if ch.isalpha())
        if alpha < 3 or (len(p) >= 12 and alpha / len(p) < 0.45):
            continue
        if should_drop_boilerplate(p):
            continue
        out.append(p)
    return out


def parse_ia_ocr(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a verified clean PD Internet Archive _djvu.txt file with exact treatise slicing."""
    raw = path.read_text("utf-8", "replace")
    # Collapse horizontal multi-spaces on matching lines for reliable start/end slicing
    norm_raw = re.sub(r"[ \t]+", " ", raw)

    start_pos = 0
    end_pos = len(norm_raw)
    if cfg.get("start_offset"):
        start_pos = int(cfg["start_offset"])
    if cfg.get("start_regex"):
        m = re.search(cfg["start_regex"], norm_raw[start_pos:], re.I | re.M)
        if not m:
            raise ValueError(f"start_regex {cfg['start_regex']!r} not found in {path}")
        start_pos += m.start()
    if cfg.get("end_regex"):
        search_from = start_pos + int(cfg.get("end_min_delta", 1))
        m = re.search(cfg["end_regex"], norm_raw[search_from:], re.I | re.M)
        if m:
            end_pos = search_from + m.start()

    sliced = norm_raw[start_pos:end_pos]
    running_headers = cfg.get("running_header_patterns", [])
    paras = _clean_ia_ocr_slice(sliced, running_headers)

    # Merge short broken OCR paragraphs into coherent reading blocks when lines are over-fragmented
    merge_min = int(cfg.get("merge_short_below", 0))
    if merge_min > 0:
        merged: List[str] = []
        for p in paras:
            is_head = bool(_PG_HEADING_RE.match(p)) or (3 <= len(p) <= 90 and p.isupper())
            if (
                merged
                and not is_head
                and len(merged[-1]) < merge_min
                and not _PG_HEADING_RE.match(merged[-1])
                and not merged[-1].isupper()
            ):
                merged[-1] = merged[-1] + " " + p
            else:
                merged.append(p)
        paras = merged

    blocks: List[ParsedBlock] = []
    cur_section = cfg.get("initial_section", "")
    cur_div_idx = 0
    seq_n = 0

    for p in paras:
        is_all_caps = 4 <= len(p) <= 100 and p.isupper() and bool(re.search(r"[A-Z]{3,}", p))
        is_heading = (len(p) <= 140 and bool(_PG_HEADING_RE.match(p))) or is_all_caps
        seq_n += 1
        if is_heading:
            cur_div_idx += 1
            cur_section = p
            blocks.append(
                ParsedBlock(
                    block_id=f"s{cur_div_idx:04d}-h",
                    block_type="heading",
                    level=2,
                    text=p,
                    div_path=[f"s{cur_div_idx:04d}"],
                    div_titles=[cur_section],
                    section_ref=cur_section,
                    scripture_refs=extract_scripture_refs(p),
                    is_editorial=False,
                    language=default_lang,
                )
            )
        else:
            blocks.append(
                ParsedBlock(
                    block_id=f"p{seq_n:05d}",
                    block_type="paragraph",
                    text=p,
                    div_path=[f"s{cur_div_idx:04d}"] if cur_div_idx else ["s0000"],
                    div_titles=[cur_section] if cur_section else [],
                    section_ref=cur_section,
                    scripture_refs=extract_scripture_refs(p),
                    is_editorial=False,
                    language=default_lang,
                )
            )

    return blocks


# ---------------------------------------------------------------------------
# BookOfConcord.org & Wikisource JSON bundle parsers
# ---------------------------------------------------------------------------

class _SimpleHTMLBlockExtractor(HTMLParser):
    """Extract clean headings and paragraphs from an HTML fragment (stdlib only)."""

    def __init__(self) -> None:
        super().__init__()
        self.blocks: List[Tuple[str, Optional[int], str]] = []
        self._skip_depth = 0
        self._cur_tag: Optional[str] = None
        self._buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = dict(attrs)
        cls = (attr_map.get("class") or "").lower()
        if t in ("script", "style", "nav", "header", "footer", "aside", "sup") or any(
            k in cls for k in ("mw-editsection", "navbox", "ws-noexport", "noprint", "prp-page-number", "pagenum", "breadcrumb", "pagination")
        ):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t in ("h1", "h2", "h3", "h4", "p", "li", "blockquote"):
            self._flush()
            self._cur_tag = t
        elif t == "br" and self._cur_tag:
            self._buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_depth > 0:
            if t in ("script", "style", "nav", "header", "footer", "aside", "sup", "span", "div", "table"):
                self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t == self._cur_tag:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and self._cur_tag:
            self._buf.append(data)

    def _flush(self) -> None:
        if not self._cur_tag:
            return
        txt = clean_text(html.unescape("".join(self._buf)))
        if txt and not should_drop_boilerplate(txt):
            if self._cur_tag.startswith("h"):
                self.blocks.append(("heading", min(4, int(self._cur_tag[1])), txt))
            else:
                self.blocks.append(("paragraph", None, txt))
        self._buf = []
        self._cur_tag = None


def extract_html_blocks(fragment: str) -> List[Tuple[str, Optional[int], str]]:
    parser = _SimpleHTMLBlockExtractor()
    parser.feed(fragment)
    parser._flush()
    return parser.blocks


def parse_html_bundle(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a JSON bundle of fetched HTML sections (used for BookOfConcord.org 1921 Triglot & Wikisource)."""
    data = json.loads(path.read_text("utf-8"))
    pages = data.get("pages", [])
    blocks: List[ParsedBlock] = []
    seq_n = 0

    for idx, page in enumerate(pages, start=1):
        sec_title = clean_text(page.get("title", f"Section {idx}"))
        div_id = f"s{idx:03d}"
        frag = page.get("html", "")
        # Narrow to <main> or <article> when full HTML page is stored
        m = re.search(r"<article\b[^>]*>(.*?)</article>", frag, re.S | re.I) or re.search(
            r"<main\b[^>]*>(.*?)</main>", frag, re.S | re.I
        )
        if m:
            frag = m.group(1)
        # Drop prev/next navigation strips common on BookOfConcord.org
        frag = re.sub(r"<div[^>]*class=\"[^\"]*(?:pager|pagination|nav|breadcrumb)[^\"]*\"[^>]*>.*?</div>", "", frag, flags=re.S | re.I)

        items = extract_html_blocks(frag)
        if not items:
            continue

        # Ensure section heading appears once at the top of the section
        first_is_same = items[0][0] == "heading" and items[0][2].lower() == sec_title.lower()
        if sec_title and not first_is_same:
            blocks.append(
                ParsedBlock(
                    block_id=f"{div_id}-h",
                    block_type="heading",
                    level=2,
                    text=sec_title,
                    div_path=[div_id],
                    div_titles=[sec_title],
                    section_ref=sec_title,
                    scripture_refs=extract_scripture_refs(sec_title),
                    is_editorial=False,
                    language=default_lang,
                )
            )

        for btype, lvl, txt in items:
            # Filter out bare BookOfConcord footer/nav text
            if re.match(r"^(?:<<|>>|Buy a Book of Concord|Back to top|Previous|Next)\b", txt, re.I):
                continue
            seq_n += 1
            blocks.append(
                ParsedBlock(
                    block_id=f"{div_id}-p{seq_n:05d}",
                    block_type=btype,
                    level=lvl,
                    text=txt,
                    div_path=[div_id],
                    div_titles=[sec_title],
                    section_ref=sec_title,
                    scripture_refs=extract_scripture_refs(txt),
                    is_editorial=False,
                    language=default_lang,
                )
            )

    return blocks


def parse_source(path: Path, entry: Dict[str, Any]) -> List[ParsedBlock]:
    """Dispatch parser by entry['format']."""
    fmt = entry["format"]
    cfg = entry.get("parser_config", {})
    lang = entry.get("language", "en")
    if fmt == "thml":
        return parse_thml(path, cfg, default_lang=lang)
    if fmt == "gutenberg":
        return parse_gutenberg(path, cfg, default_lang=lang)
    if fmt == "ia_ocr":
        return parse_ia_ocr(path, cfg, default_lang=lang)
    if fmt in ("boc_bundle", "wikisource_bundle"):
        return parse_html_bundle(path, cfg, default_lang=lang)
    raise ValueError(f"Unsupported format {fmt!r} for source {entry.get('id')}")
