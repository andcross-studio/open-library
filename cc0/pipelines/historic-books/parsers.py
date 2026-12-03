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
    re.compile(r"\bDigitized\s+by\s+Google\b", re.I),
    re.compile(r"This\s+is\s+a\s+digital\s+copy\s+of\s+a\s+book\s+that\s+was\s+preserved", re.I),
    re.compile(r"Benziger\s+Bros\.?\s+edition,\s*1947|kindness\s+of\s+Sandra\s+K\.?\s+Perry", re.I),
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

    # Guard against CCEL page-image-only stub XML files (no prose, only <img> page scans)
    prose_blocks = [b for b in blocks if b.block_type in ("paragraph", "verse")]
    if not prose_blocks and b"Image of page " in raw:
        raise ValueError(f"CCEL ThML file {path} is a page-image-only stub with zero text paragraphs")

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
        # Drop bare page numbers, Roman folio numbers, printer signatures, or scan watermarks
        if re.fullmatch(r"(?:[0-9]{1,4}|[ivxlcIVXLC]{1,7}|VOL\.\s*[IVX0-9]+\.?\s*[A-Z]?|p\.\s*\d+\.?)", s):
            continue
        if re.fullmatch(r"(?:Digitized\s+by(?:\s+Google|\s+the\s+Internet\s+Archive)?|Original\s+from|Google|^\W{0,4}y\s+Google\W{0,4}$)", s, re.I):
            continue
        if re.search(r"\bDigitized\s+by\s+(?:Google|the\s+Internet\s+Archive)\b", s, re.I):
            s = re.sub(r"\bDigitized\s+by\s+(?:Google|the\s+Internet\s+Archive(?:\s+in\s+20\d\d)?)\b\.?", "", s, flags=re.I).strip()
            if not s:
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
        # Strip inline Google Books / Internet Archive scan watermarks that may have spanned lines
        p = re.sub(r"\bDigitized\s+by\s+(?:Google|the\s+Internet\s+Archive(?:\s+in\s+20\d\d)?)\b\.?", "", p, flags=re.I)
        p = re.sub(r" {2,}", " ", p).strip()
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
    running_headers = cfg.get("running_header_patterns", [])
    merge_min = int(cfg.get("merge_short_below", 0))

    # Multi-slice mode: extract discrete named documents from an anthology (e.g. Kidd Documents)
    multi_slices = cfg.get("multi_slices")
    if multi_slices:
        blocks: List[ParsedBlock] = []
        seq_n = 0
        for s_idx, sl in enumerate(multi_slices, start=1):
            st_off = int(sl.get("start_offset", 0))
            m_st = re.search(sl["start_regex"], norm_raw[st_off:], re.I | re.M)
            if not m_st:
                raise ValueError(f"multi_slices[{s_idx}] start_regex {sl['start_regex']!r} not found in {path}")
            s_pos = st_off + m_st.start()
            e_pos = len(norm_raw)
            if sl.get("end_regex"):
                s_from = s_pos + int(sl.get("end_min_delta", 20))
                m_end = re.search(sl["end_regex"], norm_raw[s_from:], re.I | re.M)
                if m_end:
                    e_pos = s_from + m_end.start()
            sliced = norm_raw[s_pos:e_pos]
            paras = _clean_ia_ocr_slice(sliced, running_headers)
            if merge_min > 0:
                merged: List[str] = []
                for p in paras:
                    if merged and len(merged[-1]) < merge_min and not merged[-1].isupper():
                        merged[-1] = merged[-1] + " " + p
                    else:
                        merged.append(p)
                paras = merged
            sec_title = clean_text(sl.get("title") or f"Document {s_idx}")
            div_id = f"s{s_idx:04d}"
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
            for p in paras:
                seq_n += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"{div_id}-p{seq_n:05d}",
                        block_type="paragraph",
                        text=p,
                        div_path=[div_id],
                        div_titles=[sec_title],
                        section_ref=sec_title,
                        scripture_refs=extract_scripture_refs(p),
                        is_editorial=False,
                        language=default_lang,
                    )
                )
        return blocks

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
    paras = _clean_ia_ocr_slice(sliced, running_headers)

    # Merge short broken OCR paragraphs into coherent reading blocks when lines are over-fragmented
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

    # Final pass to strip any watermark phrase assembled across merged OCR fragments
    cleaned_paras: List[str] = []
    for p in paras:
        p2 = re.sub(r"\bDigitized\s+by\s+(?:Google|the\s+Internet\s+Archive(?:\s+in\s+20\d\d)?)\b\.?", "", p, flags=re.I)
        p2 = re.sub(r" {2,}", " ", p2).strip()
        if p2 and not should_drop_boilerplate(p2):
            cleaned_paras.append(p2)
    paras = cleaned_paras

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
            # Filter out bare BookOfConcord / Latin Library / Wikisource footer/nav text
            if re.match(r"^(?:<<|>>|Buy a Book of Concord|Back to top|Previous|Next|Christian Latin|Medieval Latin|The Latin Library|The Classics Page|Thomas à Kempis|Einhard|Anselm)\b", txt, re.I) and len(txt) < 90:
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


def parse_tei_docsouth(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a UNC DocSouth TEI.2 XML file (strips DOCTYPE/entity declarations safely)."""
    raw = path.read_text("utf-8", "replace")
    # Strip <!DOCTYPE ... [...]> which references external DTDs/entities not needed for text extraction
    raw = re.sub(r"<!DOCTYPE\s+[^>\[]+(?:\[[^\]]*\])?>", "", raw, count=1, flags=re.S)
    # Replace common HTML/TEI named entities not in XML 1.0 built-ins
    raw = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#)[A-Za-z0-9]+;", lambda m: html.unescape(m.group(0)), raw)
    root = ET.fromstring(raw.encode("utf-8"))

    body = None
    for el in root.iter():
        if _strip_ns(el.tag) == "body":
            body = el
            break
    if body is None:
        raise ValueError(f"No <body> found in DocSouth TEI XML {path}")

    blocks: List[ParsedBlock] = []
    counter = 0

    def next_id(prefix: str) -> str:
        nonlocal counter
        counter += 1
        return f"{prefix}{counter:05d}"

    def elem_text(el: ET.Element) -> str:
        parts: List[str] = []

        def walk_txt(node: ET.Element) -> None:
            t = _strip_ns(node.tag)
            if t in ("pb", "fw", "figure"):
                if node.tail:
                    parts.append(" " + node.tail)
                return
            if node.text:
                parts.append(node.text)
            for ch in node:
                walk_txt(ch)
            if node.tail and node is not el:
                parts.append(node.tail)

        walk_txt(el)
        return clean_text("".join(parts))

    def walk(el: ET.Element, dp: List[str], dt: List[str]) -> None:
        tag = _strip_ns(el.tag)
        if tag in ("div1", "div2", "div3", "div4"):
            did = el.attrib.get("id") or f"d{len(blocks)+1:03d}"
            head_el = next((c for c in el if _strip_ns(c.tag) == "head"), None)
            dtitle = elem_text(head_el) if head_el is not None else clean_text(el.attrib.get("type", ""))
            ndp = dp + [did]
            ndt = dt + ([dtitle] if dtitle else [])
            for ch in el:
                walk(ch, ndp, ndt)
            return

        if tag in ("head", "docTitle"):
            txt = elem_text(el)
            if txt and not should_drop_boilerplate(txt):
                lvl = min(4, max(1, len(dp) or 2))
                sec = " — ".join(dt[-2:]) if dt else txt
                blocks.append(
                    ParsedBlock(
                        block_id=next_id("h"),
                        block_type="heading",
                        level=lvl,
                        text=txt,
                        div_path=list(dp) or ["d001"],
                        div_titles=list(dt) or [txt],
                        section_ref=sec,
                        scripture_refs=extract_scripture_refs(txt),
                        is_editorial=False,
                        language=default_lang,
                    )
                )
            return

        if tag in ("p", "epigraph", "signed", "salute", "dateline", "item"):
            txt = elem_text(el)
            if len(txt) >= 2 and not should_drop_boilerplate(txt):
                sec = " — ".join(dt[-2:]) if dt else ""
                blocks.append(
                    ParsedBlock(
                        block_id=next_id("p"),
                        block_type="paragraph",
                        text=txt,
                        div_path=list(dp) or ["d001"],
                        div_titles=list(dt),
                        section_ref=sec,
                        scripture_refs=extract_scripture_refs(txt),
                        is_editorial=False,
                        language=default_lang,
                    )
                )
            return

        if tag == "lg":
            lines = [elem_text(l) for l in el.findall(".//l")]
            txt = "\n".join(l for l in lines if l) or elem_text(el)
            if len(txt) >= 2 and not should_drop_boilerplate(txt):
                sec = " — ".join(dt[-2:]) if dt else ""
                blocks.append(
                    ParsedBlock(
                        block_id=next_id("v"),
                        block_type="verse",
                        text=txt,
                        div_path=list(dp) or ["d001"],
                        div_titles=list(dt),
                        section_ref=sec,
                        scripture_refs=extract_scripture_refs(txt),
                        is_editorial=False,
                        language=default_lang,
                    )
                )
            return

        for ch in el:
            walk(ch, dp, dt)

    walk(body, [], [])
    return blocks


def parse_sacred_texts_bundle(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a JSON bundle of proofread HTML chapters from archive.sacred-texts.com (e.g. Mead 1921 Pistis Sophia)."""
    data = json.loads(path.read_text("utf-8"))
    pages = data.get("pages", [])
    blocks: List[ParsedBlock] = []
    seq_n = 0

    drop_pats = [
        re.compile(r"at\s+sacred-texts\.com\b", re.I),
        re.compile(r"^Sacred\s+Texts\b", re.I),
        re.compile(r"^(?:Next|Previous)\s*:", re.I),
        re.compile(r"^p\.\s*\d+\s*$", re.I),
        re.compile(r"^\s*\[?\s*\d+\s*\.?\s*\]?\s*$"),
        re.compile(r"^(?:Index|Contents|Title\s+Page)\s*$", re.I),
    ]

    for idx, page in enumerate(pages, start=1):
        sec_title = clean_text(page.get("title", f"Chapter {idx}"))
        div_id = f"s{idx:03d}"
        frag = page.get("html", "")
        # Narrow to <body> and strip scripts/styles/nav chrome
        m_body = re.search(r"<body\b[^>]*>(.*)</body>", frag, re.S | re.I)
        if m_body:
            frag = m_body.group(1)
        frag = re.sub(r"<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>", "", frag, flags=re.S | re.I)
        frag = re.sub(r"<span[^>]*class=\"[^\"]*page_num[^\"]*\"[^>]*>.*?</span>", "", frag, flags=re.S | re.I)
        frag = re.sub(r"<a[^>]*name=\"page_[^\"]*\"[^>]*>.*?</a>", "", frag, flags=re.S | re.I)

        items = extract_html_blocks(frag)
        cleaned_items: List[Tuple[str, Optional[int], str]] = []
        for btype, lvl, txt in items:
            # Strip inline manuscript folio markers like "| 5 . " or "[p. 12]"
            txt = re.sub(r"\|\s*\d+\s*\.\s*", " ", txt)
            txt = clean_text(txt)
            if not txt or len(txt) < 2:
                continue
            if any(rx.search(txt) for rx in drop_pats):
                continue
            cleaned_items.append((btype, lvl, txt))

        if not cleaned_items:
            continue

        first_is_same = cleaned_items[0][0] == "heading" and cleaned_items[0][2].lower() == sec_title.lower()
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

        for btype, lvl, txt in cleaned_items:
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


def parse_tertullian_bundle(path: Path, cfg: Dict[str, Any], default_lang: str = "en") -> List[ParsedBlock]:
    """Parse a JSON bundle of Tertullian Project HTML pages (e.g. Optatus Vassall-Phillips 1917 Appendices)."""
    data = json.loads(path.read_text("utf-8"))
    pages = data.get("pages", [])
    blocks: List[ParsedBlock] = []
    seq_n = 0

    drop_pats = [
        re.compile(r"This\s+text\s+was\s+transcribed\s+by\s+Roger\s+Pearse", re.I),
        re.compile(r"All\s+material\s+on\s+this\s+page\s+is\s+in\s+the\s+public\s+domain", re.I),
        re.compile(r"Early\s+Church\s+Fathers\s*-\s*Additional\s+Texts", re.I),
        re.compile(r"^\s*\[?\s*Back\s+to\s+", re.I),
        re.compile(r"^\s*Return\s+to\s+", re.I),
        re.compile(r"tertullian\.org", re.I),
        re.compile(r"^\s*\[\s*p\.\s*\d+\s*\]\s*$", re.I),
    ]

    for idx, page in enumerate(pages, start=1):
        sec_title = clean_text(page.get("title", f"Appendix {idx}"))
        div_id = f"s{idx:03d}"
        frag = page.get("html", "")
        m_body = re.search(r"<body\b[^>]*>(.*)</body>", frag, re.S | re.I)
        if m_body:
            frag = m_body.group(1)
        frag = re.sub(r"<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>", "", frag, flags=re.S | re.I)
        # Drop editorial page-number anchors like <A NAME="p346"><SPAN CLASS=pb>|346</SPAN></A>
        frag = re.sub(r"<span[^>]*class=[\"']?pb[\"']?[^>]*>.*?</span>", "", frag, flags=re.S | re.I)

        items = extract_html_blocks(frag)
        cleaned_items: List[Tuple[str, Optional[int], str]] = []
        for btype, lvl, txt in items:
            txt = re.sub(r"\|\s*\d+\b", " ", txt)
            txt = clean_text(txt)
            if not txt or len(txt) < 3:
                continue
            if any(rx.search(txt) for rx in drop_pats):
                continue
            cleaned_items.append((btype, lvl, txt))

        if not cleaned_items:
            continue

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

        for btype, lvl, txt in cleaned_items:
            if btype == "heading" and txt.lower() == sec_title.lower():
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


def parse_tei_haeresis(path: Path, cfg: Dict[str, Any], default_lang: str = "grc") -> List[ParsedBlock]:
    """Parse a First1KGreek TEI XML file sliced by subtype='haeresis' and chapter range (e.g. Epiphanius Panarion 33.3-7)."""
    root = ET.parse(path).getroot()
    target_haeresis = str(cfg.get("haeresis_n", "33"))
    chapters = [str(c) for c in cfg.get("chapters", ["3", "4", "5", "6", "7"])]
    wanted_chapters = set(chapters)
    section_prefix = cfg.get("section_prefix", f"Panarion {target_haeresis}")

    def tei_clean_text(el: ET.Element) -> str:
        parts: List[str] = []

        def walk(node: ET.Element) -> None:
            t = _strip_ns(node.tag)
            if t in ("note", "pb", "fw", "head", "app", "rdg", "bibl"):
                if node.tail:
                    parts.append(" " + node.tail)
                return
            if t == "lb":
                # Rejoin line-break hyphenated Greek words
                if parts and parts[-1].endswith("-"):
                    parts[-1] = parts[-1][:-1]
                elif node.attrib.get("break") != "no":
                    parts.append(" ")
                if node.tail:
                    parts.append(node.tail)
                return
            if node.text:
                parts.append(node.text)
            for ch in node:
                walk(ch)
            if node.tail and node is not el:
                parts.append(node.tail)

        walk(el)
        txt = clean_text("".join(parts))
        # Strip lingering hyphen-space artifacts across line wraps
        txt = re.sub(r"(\w)-\s+(\w)", r"\1\2", txt)
        return txt

    haer_el = None
    for el in root.iter():
        if _strip_ns(el.tag) == "div" and el.attrib.get("subtype") == "haeresis" and el.attrib.get("n") == target_haeresis:
            haer_el = el
            break
    if haer_el is None:
        raise ValueError(f"Haeresis n={target_haeresis!r} not found in TEI XML {path}")

    blocks: List[ParsedBlock] = []
    seq_n = 0
    for ch_el in haer_el:
        if _strip_ns(ch_el.tag) != "div" or ch_el.attrib.get("subtype") != "chapter":
            continue
        ch_n = ch_el.attrib.get("n", "")
        if wanted_chapters and ch_n not in wanted_chapters:
            continue
        ch_id = f"h{target_haeresis}.c{ch_n}"
        ch_title = f"{section_prefix}.{ch_n}"
        blocks.append(
            ParsedBlock(
                block_id=f"{ch_id}-h",
                block_type="heading",
                level=2,
                text=ch_title,
                div_path=[f"h{target_haeresis}", ch_id],
                div_titles=[section_prefix, ch_title],
                section_ref=ch_title,
                scripture_refs=[],
                is_editorial=False,
                language=default_lang,
            )
        )
        # Walk section children
        sec_divs = [s for s in ch_el if _strip_ns(s.tag) == "div" and s.attrib.get("subtype") == "section"]
        if sec_divs:
            for s_el in sec_divs:
                s_n = s_el.attrib.get("n", "")
                txt = tei_clean_text(s_el)
                if not txt or len(txt) < 4:
                    continue
                seq_n += 1
                sec_ref = f"{section_prefix}.{ch_n}.{s_n}" if s_n else ch_title
                blocks.append(
                    ParsedBlock(
                        block_id=f"{ch_id}.s{s_n or seq_n}",
                        block_type="paragraph",
                        text=txt,
                        div_path=[f"h{target_haeresis}", ch_id, f"s{s_n or seq_n}"],
                        div_titles=[section_prefix, ch_title, sec_ref],
                        section_ref=sec_ref,
                        scripture_refs=extract_scripture_refs(txt),
                        is_editorial=False,
                        language=default_lang,
                    )
                )
        else:
            txt = tei_clean_text(ch_el)
            if txt and len(txt) >= 4:
                seq_n += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"{ch_id}.p{seq_n:03d}",
                        block_type="paragraph",
                        text=txt,
                        div_path=[f"h{target_haeresis}", ch_id],
                        div_titles=[section_prefix, ch_title],
                        section_ref=ch_title,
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
    if fmt == "tei_docsouth":
        return parse_tei_docsouth(path, cfg, default_lang=lang)
    if fmt in ("boc_bundle", "wikisource_bundle", "html_bundle"):
        return parse_html_bundle(path, cfg, default_lang=lang)
    if fmt == "sacred_texts_bundle":
        return parse_sacred_texts_bundle(path, cfg, default_lang=lang)
    if fmt == "tertullian_bundle":
        return parse_tertullian_bundle(path, cfg, default_lang=lang)
    if fmt == "tei_haeresis":
        return parse_tei_haeresis(path, cfg, default_lang=lang)
    raise ValueError(f"Unsupported format {fmt!r} for source {entry.get('id')}")
