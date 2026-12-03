#!/usr/bin/env python3
"""Deterministic Wave 3 pre-800s patristic parser & content emitter.

Reads SHA-256-verified raw sources defined in `cc0/pipelines/pre800-wave3/sources.json` from `--cache-dir`
(or `$ANDCROSS_WAVE3_SOURCES`) and emits:
  1. `early_christian.wave3.points.jsonl.gz` (English: `fathers:patristic-wave3-pd` + isolated
     `fathers:patristic-wave3-cc-by-sa`)
  2. `early_christian_orig.wave3.points.jsonl.gz` (Original languages text-only:
     `fathers:wave3-orig-latin-pd` + isolated `fathers:wave3-orig-greek-cc-by-sa`)
  3. Optional `--book-out` emitting `andcross-book/1` JSONL
  4. Detailed JSON build report (`--report`)

Python 3.9+, standard library only.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import html as html_mod
import io
import json
import os
import re
import sys
import uuid
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import fetch_wave3 as fw  # noqa: E402
import wave3_helpers as ep  # noqa: E402
import wave3_helpers as bcf  # noqa: E402

WAVE3_UUID_NS = uuid.UUID("7f3b5f4e-6f16-5a9d-9e30-2c4516f29e01")
DEFAULT_SOURCES = HERE / "sources.json"
DEFAULT_CHUNK_TARGET = 1400
DEFAULT_CHUNK_MAX = 2400

WAVE3_RESOURCE_META: Dict[str, Tuple[str, str, str, str]] = {
    # resource_id: (title, author, author_short, license_key)
    "fathers:patristic-wave3-pd": (
        "Pre-800s Early Christian Writings — Wave 3 (Worldwide Public Domain)",
        "Bede, John of Damascus, Benedict, Boethius, Pseudo-Dionysius, Cyril of Alexandria, Egeria, Evagrius, Cosmas, Gregory the Great, Salvian, Possidius, Odes of Solomon",
        "Early Fathers",
        "pd-patristic",
    ),
    "fathers:patristic-wave3-cc-by-sa": (
        "Pre-800s Early Christian Writings — Wave 3 (CC BY-SA 4.0 Isolated)",
        "Pseudo-Macarius (tr. A. J. Mason, 1921, via English Wikisource)",
        "Pseudo-Macarius",
        "patristic-cc-by-sa",
    ),
    "fathers:wave3-orig-latin-pd": (
        "Pre-800s Early Christian Latin Texts — Wave 3 (Worldwide Public Domain)",
        "Bede, Benedict of Nursia, Boethius, Isidore of Seville",
        "Latin Fathers",
        "pd-patristic",
    ),
    "fathers:wave3-orig-greek-cc-by-sa": (
        "Pre-800s Early Christian Greek Texts — Wave 3 (First1KGreek, CC BY-SA 4.0)",
        "Epistle to Diognetus, Clement of Alexandria (Eclogae Propheticae)",
        "Greek Fathers",
        "patristic-cc-by-sa",
    ),
}


class BuildError(Exception):
    pass


# ---------------------------------------------------------------------------
# Text decoding & cleanup utilities
# ---------------------------------------------------------------------------


def read_text_smart(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def clean_ws(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_inline(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()


def dehyphenate(text: str) -> str:
    return re.sub(r"([A-Za-z])-\s*\n\s*([a-z])", r"\1\2", text)


def chunk_paragraphs(
    blocks: Sequence[Tuple[str, str]],
    target: int = DEFAULT_CHUNK_TARGET,
    max_len: int = DEFAULT_CHUNK_MAX,
) -> List[Tuple[str, str]]:
    """Group `(section_label, paragraph_text)` tuples into readable chunks without crossing sections."""
    out: List[Tuple[str, str]] = []
    cur_sec = ""
    buf: List[str] = []
    buf_len = 0

    def _flush() -> None:
        nonlocal buf, buf_len
        if not buf:
            return
        joined = "\n\n".join(buf).strip()
        if joined:
            out.append((cur_sec, joined))
        buf = []
        buf_len = 0

    for sec, para in blocks:
        para = clean_inline(para)
        if not para:
            continue
        # Split oversized single paragraphs at sentence boundaries.
        if len(para) > max_len:
            _flush()
            cur_sec = sec
            sentences = re.split(r"(?<=[.!?;:])\s+", para)
            part: List[str] = []
            plen = 0
            for sent in sentences:
                if plen + len(sent) + 1 > max_len and part:
                    out.append((sec, " ".join(part).strip()))
                    part = []
                    plen = 0
                if len(sent) > max_len:
                    for i in range(0, len(sent), max_len):
                        out.append((sec, sent[i : i + max_len].strip()))
                else:
                    part.append(sent)
                    plen += len(sent) + 1
            if part:
                out.append((sec, " ".join(part).strip()))
            continue

        if sec != cur_sec and buf:
            _flush()
        cur_sec = sec
        if buf and (buf_len + len(para) + 2 > target) and (buf_len >= 400 or buf_len + len(para) + 2 > max_len):
            _flush()
        buf.append(para)
        buf_len += len(para) + 2

    _flush()
    return out


# ---------------------------------------------------------------------------
# Format-specific parsers: each yields list of (sub_work, section_ref, text)
# ---------------------------------------------------------------------------


def _strip_gutenberg_boilerplate(text: str) -> str:
    start_m = re.search(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\*\*\*", text, re.I)
    if start_m:
        text = text[start_m.end() :]
    end_m = re.search(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\*\*\*", text, re.I)
    if end_m:
        text = text[: end_m.start()]
    return text.strip()


_PG_HEADING_RE = re.compile(
    r"^(?:BOOK\s+[IVXLC0-9]+|CHAP(?:TER)?\.?\s+[IVXLC0-9]+|TREATISE\s+[IVXLC0-9]+|"
    r"SERMON\s+[IVXLC0-9]+|PART\s+[IVXLC0-9]+|PROLOGUE|PREFACE|INTRODUCTION|"
    r"FIRST|SECOND|THIRD|FOURTH|FIFTH)\b[^\n]{0,100}$",
    re.I,
)


def parse_gutenberg(text: str, default_sub: str = "") -> List[Tuple[str, str, str]]:
    body = _strip_gutenberg_boilerplate(text)
    raw_paras = re.split(r"\n\s*\n", body.replace("\r\n", "\n"))
    cur_sub = default_sub or "Main Text"
    blocks: List[Tuple[str, str]] = []
    skip_backmatter = False
    for rp in raw_paras:
        p = clean_inline(rp)
        if not p or len(p) < 3:
            continue
        if re.match(r"^\[Illustration", p, re.I) or re.match(r"^Produced by\b", p, re.I):
            continue
        if len(p) <= 110 and (_PG_HEADING_RE.match(p) or (p.isupper() and len(p) >= 5 and re.search(r"[A-Z]{3}", p))):
            heading = p.strip(" ._-")
            if re.match(r"^(?:GENERAL\s+)?INDEX(?:\s+OF\b.*)?$", heading, re.I):
                skip_backmatter = True
                continue
            if skip_backmatter and not re.match(r"^(?:BOOK|CHAPTER|SERMON|TREATISE|APPENDIX)\b", heading, re.I):
                continue
            skip_backmatter = False
            cur_sub = heading
            continue
        if skip_backmatter:
            continue
        # Skip short footnote-only lines like "[12] See above."
        if re.match(r"^\[\d+\]\s", p) and len(p) < 160:
            continue
        blocks.append((cur_sub, p))
    chunked = chunk_paragraphs(blocks)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


_LATIN_WORDS = {
    "et", "est", "non", "in", "quod", "qui", "quae", "cum", "sed", "autem", "enim",
    "vel", "atque", "sunt", "esse", "ergo", "igitur", "ut", "ad", "per", "de", "ex",
    "hoc", "haec", "vero", "si", "nec", "neque", "enim", "nam", "ita", "tam", "quam",
    "aut", "velut", "nisi", "quidem", "quoque", "tamen", "omnium", "deus", "dei", "deo",
    "rationis", "substantia", "natura", "persona", "christus", "spiritus", "pater", "filius",
}
_ENGLISH_WORDS = {
    "the", "and", "of", "to", "in", "that", "is", "it", "for", "with", "as", "by",
    "not", "but", "be", "this", "which", "from", "are", "have", "or", "his", "they",
    "we", "their", "was", "were", "will", "would", "all", "one", "if", "when", "so",
    "god", "christ", "father", "son", "spirit", "nature", "person", "substance", "philosophy",
}


def _classify_lang_la_en(text: str) -> str:
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return "other"
    en_score = sum(1 for w in words if w in _ENGLISH_WORDS)
    la_score = sum(1 for w in words if w in _LATIN_WORDS)
    if en_score > la_score:
        return "en"
    if la_score > en_score:
        return "la"
    return "other"


def parse_gutenberg_boethius(text: str, want_lang: str) -> List[Tuple[str, str, str]]:
    """Split Stewart & Rand (1918) PG #13316 cleanly into Latin (`la`) or English (`en`)."""
    body = _strip_gutenberg_boilerplate(text).replace("\r\n", "\n")
    # Start after the English prefatory intro at the first Tractate ("INCIPIT LIBER QVOMODO").
    idx = body.find("INCIPIT LIBER QVOMODO")
    if idx > 0:
        body = body[idx:]
    # Stop before the Index of Names / Index at the end.
    end_idx = body.find("\nINDEX")
    if end_idx > 0:
        body = body[:end_idx]

    cur_sub = "De Trinitate" if want_lang == "la" else "The Trinity Is One God"
    blocks: List[Tuple[str, str]] = []

    section_markers_la = [
        ("INCIPIT LIBER QVOMODO", "Tractate I: De Trinitate"),
        ("VTRVM PATER ET FILIVS", "Tractate II: Utrum Pater et Filius"),
        ("QVOMODO SVBSTANTIAE", "Tractate III: Quomodo Substantiae"),
        ("DE FIDE CATHOLICA", "Tractate IV: De Fide Catholica"),
        ("CONTRA EVTYCHEN", "Tractate V: Contra Eutychen et Nestorium"),
        ("PHILOSOPHIAE CONSOLATIONIS", "Consolatio Philosophiae"),
        ("INCIPIT LIBER I", "Consolatio Philosophiae, Liber I"),
        ("INCIPIT LIBER II", "Consolatio Philosophiae, Liber II"),
        ("INCIPIT LIBER III", "Consolatio Philosophiae, Liber III"),
        ("INCIPIT LIBER IV", "Consolatio Philosophiae, Liber IV"),
        ("INCIPIT LIBER V", "Consolatio Philosophiae, Liber V"),
    ]
    section_markers_en = [
        ("THE TRINITY IS ONE GOD", "Tractate I: The Trinity Is One God"),
        ("WHETHER FATHER, SON", "Tractate II: Whether Father, Son, and Holy Spirit"),
        ("HOW SUBSTANCES CAN BE GOOD", "Tractate III: How Substances Can Be Good"),
        ("ON THE CATHOLIC FAITH", "Tractate IV: On the Catholic Faith"),
        ("TREATISE AGAINST EUTYCHES", "Tractate V: Against Eutyches and Nestorius"),
        ("THE FIRST BOOK OF BOETHIUS", "Consolation of Philosophy, Book I"),
        ("THE SECOND BOOK OF BOETHIUS", "Consolation of Philosophy, Book II"),
        ("THE THIRD BOOK OF BOETHIUS", "Consolation of Philosophy, Book III"),
        ("THE FOURTH BOOK OF BOETHIUS", "Consolation of Philosophy, Book IV"),
        ("THE FIFTH BOOK OF BOETHIUS", "Consolation of Philosophy, Book V"),
    ]

    for rp in re.split(r"\n\s*\n", body):
        raw_lines = [ln for ln in rp.split("\n") if ln.strip()]
        if not raw_lines:
            continue
        p = clean_inline(rp)
        if not p or len(p) < 8:
            continue
        # Skip textual apparatus / footnote blocks
        if re.match(r"^\[\d+\]\s", p) or re.match(r"^\[[a-z]\]\s", p):
            continue
        if re.match(r"^(?:Transcriber|Footnote|Note|p\.\s*\d+|EXPLICIT)", p, re.I):
            continue

        up = p.upper()
        matched_header = False
        for needle, label in (section_markers_la if want_lang == "la" else section_markers_en):
            if needle in up and len(p) < 220:
                cur_sub = label
                matched_header = True
                break
        if matched_header:
            continue

        # In PG #13316, English prose paragraphs are indented >= 2 spaces while Latin starts at col 0.
        first_indent = len(raw_lines[0]) - len(raw_lines[0].lstrip(" "))
        lang = _classify_lang_la_en(p)
        if lang == "other":
            lang = "en" if first_indent >= 2 else "la"
        if lang != want_lang:
            continue
        blocks.append((cur_sub, p))

    chunked = chunk_paragraphs(blocks)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


class _SimpleHTMLBlockParser(HTMLParser):
    """Extract clean `(heading, paragraph)` blocks from HTML while ignoring nav/scripts/styles."""

    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    SKIP_TAGS = {"script", "style", "head", "nav", "noscript", "sup"}
    BLOCK_TAGS = {"p", "div", "li", "blockquote", "dd", "dt", "tr"}
    HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5"}

    def __init__(self, skip_classes: Sequence[str] = ()) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_classes = set(skip_classes)
        self._skip_stack: List[str] = []
        self._in_heading = False
        self._cur_heading = ""
        self._heading_buf: List[str] = []
        self._text_buf: List[str] = []
        self.blocks: List[Tuple[str, str]] = []

    def _flush_text(self) -> None:
        txt = clean_inline("".join(self._text_buf))
        self._text_buf = []
        if txt:
            self.blocks.append((self._cur_heading, txt))

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "br" and not self._skip_stack:
            if self._in_heading:
                self._heading_buf.append(" ")
            else:
                self._text_buf.append(" ")
            return
        if t in self.VOID_TAGS:
            return
        if self._skip_stack:
            # Only nest matching tags so unclosed inline tags never trap us in skip mode.
            if t == self._skip_stack[-1]:
                self._skip_stack.append(t)
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_tokens = set(attr_map.get("class", "").split())
        if t in self.SKIP_TAGS or (self.skip_classes and (cls_tokens & self.skip_classes)):
            self._skip_stack.append(t)
            return
        if t in self.HEADING_TAGS:
            self._flush_text()
            self._in_heading = True
            self._heading_buf = []
        elif t in self.BLOCK_TAGS:
            self._flush_text()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_stack:
            if t == self._skip_stack[-1]:
                self._skip_stack.pop()
            return
        if t in self.HEADING_TAGS and self._in_heading:
            h = clean_inline("".join(self._heading_buf))
            if h and len(h) <= 160:
                self._cur_heading = h
            self._in_heading = False
            self._heading_buf = []
        elif t in self.BLOCK_TAGS:
            self._flush_text()

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        if self._in_heading:
            self._heading_buf.append(data)
        else:
            self._text_buf.append(data)

    def finalize(self) -> List[Tuple[str, str]]:
        self._flush_text()
        return self.blocks


_TERTULLIAN_BOILERPLATE_RE = re.compile(
    r"(?:this text was transcribed by|roger pearse|all material on this page is in the public domain|"
    r"back to .*index|table of contents|previous\s*\|\s*next|early church fathers\s*-\s*additional texts|"
    r"greek text is rendered using|unicode font|copyright\s*©|page\s+\d+\s*$)",
    re.I,
)


def parse_tertullian_html(html_text: str, section_hint: str) -> List[Tuple[str, str, str]]:
    parser = _SimpleHTMLBlockParser()
    parser.feed(html_text)
    raw = parser.finalize()
    filtered: List[Tuple[str, str]] = []
    for h, para in raw:
        if len(para) < 25:
            continue
        if _TERTULLIAN_BOILERPLATE_RE.search(para):
            continue
        # Strip inline "[p. 123]" / "|123" page numbers gently
        para = re.sub(r"\|\d+\s*", "", para).strip()
        if not para or len(para) < 20:
            continue
        sec = section_hint
        if h and h.lower() not in section_hint.lower() and len(h) < 100 and not _TERTULLIAN_BOILERPLATE_RE.search(h):
            sec = f"{section_hint} — {h}" if section_hint else h
        filtered.append((sec, para))

    chunked = chunk_paragraphs(filtered)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


_LATIN_LIB_BOILERPLATE_RE = re.compile(
    r"^(?:the latin library|christian latin|the classics page|bede|isidore|benedict|medieval latin)\b",
    re.I,
)


def parse_latin_library(html_text: str, section_hint: str) -> List[Tuple[str, str, str]]:
    parser = _SimpleHTMLBlockParser(skip_classes=("pagehead", "border", "smallborder", "internal_navigation", "footer"))
    parser.feed(html_text)
    raw = parser.finalize()
    filtered: List[Tuple[str, str]] = []
    cur_sec = section_hint or "Main Text"
    for h, para in raw:
        if len(para) < 15:
            continue
        if _LATIN_LIB_BOILERPLATE_RE.search(para):
            continue
        if len(para) <= 90 and re.match(r"^(?:CAPUT|CAP\.|INCIPIT|PROLOGUS|LIBER|[IVXLC]+\.\s+[A-Z])", para):
            cur_sec = f"{section_hint}: {para}" if section_hint else para
            continue
        sec = cur_sec
        if h and len(h) < 80:
            sec = f"{section_hint}: {h}" if section_hint else h
        filtered.append((sec, para))

    chunked = chunk_paragraphs(filtered)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


_CCEL_SKIP_TITLES = {"title page", "indexes", "index of scripture references", "index of pages of the print edition", "cover", "contents"}


def _thml_extract_text(elem: ET.Element) -> str:
    parts: List[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        tag = child.tag.rsplit("}", 1)[-1].lower()
        if tag in ("note", "pb", "index"):
            if child.tail:
                parts.append(child.tail)
            continue
        parts.append(_thml_extract_text(child))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def parse_ccel_thml(xml_text: str, default_sub: str = "") -> List[Tuple[str, str, str]]:
    # Strip DTD / entity declarations and replace HTML named entities if present.
    cleaned = re.sub(r"<!DOCTYPE[^>]*>", "", xml_text, flags=re.S)
    cleaned = re.sub(r"<\?xml-stylesheet[^>]*\?>", "", cleaned)
    # Resolve common HTML entities not built into XML
    def _ent(m: re.Match) -> str:
        name = m.group(1)
        if name in ("amp", "lt", "gt", "quot", "apos"):
            return m.group(0)
        val = html_mod.unescape(f"&{name};")
        return val if val != f"&{name};" else " "

    cleaned = re.sub(r"&([A-Za-z][A-Za-z0-9]+);", _ent, cleaned)
    root = ET.fromstring(cleaned)
    body = None
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] == "ThML.body":
            body = el
            break
    if body is None:
        body = root

    blocks: List[Tuple[str, str]] = []

    def _walk(node: ET.Element, titles: List[str]) -> None:
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag in ("div1", "div2", "div3", "div4"):
            t = (node.attrib.get("title") or "").strip()
            if t.lower() in _CCEL_SKIP_TITLES:
                return
            next_titles = titles + ([t] if t else [])
            for ch in node:
                _walk(ch, next_titles)
            return
        if tag in ("p", "blockquote", "l"):
            txt = clean_inline(_thml_extract_text(node))
            if len(txt) >= 20:
                sec = " — ".join(titles[-2:]) if titles else (default_sub or "Main Text")
                blocks.append((sec, txt))
            return
        if tag in ("note", "table", "style"):
            return
        for ch in node:
            _walk(ch, titles)

    _walk(body, [])
    chunked = chunk_paragraphs(blocks)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


def parse_ccel_html(html_text: str, section_hint: str) -> List[Tuple[str, str, str]]:
    parser = _SimpleHTMLBlockParser(skip_classes=("nav", "footer", "header", "toc"))
    parser.feed(html_text)
    raw = parser.finalize()
    filtered: List[Tuple[str, str]] = []
    for h, para in raw:
        if len(para) < 30:
            continue
        if re.search(r"christian classics ethereal library|ccel\.org", para, re.I):
            continue
        sec = h if (h and len(h) < 100) else (section_hint or "Main Text")
        filtered.append((sec, para))
    chunked = chunk_paragraphs(filtered)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


def parse_first1k_tei(xml_text: str, default_sub: str = "") -> List[Tuple[str, str, str]]:
    root = ET.fromstring(xml_text)

    def _local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def _node_text(el: ET.Element) -> str:
        parts: List[str] = []
        if el.text:
            parts.append(el.text)
        for ch in el:
            lt = _local(ch.tag)
            if lt in ("note", "pb", "fw", "bibl", "head"):
                if ch.tail:
                    parts.append(ch.tail)
                continue
            parts.append(_node_text(ch))
            if ch.tail:
                parts.append(ch.tail)
        return "".join(parts)

    blocks: List[Tuple[str, str]] = []

    def _walk(el: ET.Element, path: List[str]) -> None:
        lt = _local(el.tag)
        if lt == "div" and el.attrib.get("type") == "textpart":
            n = (el.attrib.get("n") or "").strip()
            new_path = path + ([n] if n else [])
            child_divs = [c for c in el if _local(c.tag) == "div" and c.attrib.get("type") == "textpart"]
            if child_divs:
                for c in child_divs:
                    _walk(c, new_path)
            else:
                txt = clean_inline(_node_text(el))
                if txt:
                    ref = ".".join(new_path) if new_path else (default_sub or "1")
                    blocks.append((ref, txt))
            return
        for c in el:
            _walk(c, path)

    for el in root.iter():
        if _local(el.tag) == "body":
            _walk(el, [])
            break

    # Group short consecutive sections (e.g. 1.1..1.8) by chapter so passages are well-sized.
    by_chap: List[Tuple[str, str, List[str]]] = []
    for ref, txt in blocks:
        chap = ref.split(".", 1)[0]
        if by_chap and by_chap[-1][0] == chap and sum(len(x) for x in by_chap[-1][2]) + len(txt) < DEFAULT_CHUNK_TARGET:
            by_chap[-1] = (chap, f"{by_chap[-1][1].split('–')[0]}–{ref}", by_chap[-1][2] + [txt])
        else:
            by_chap.append((chap, ref, [txt]))

    out: List[Tuple[str, str, str]] = []
    for chap, ref_range, txts in by_chap:
        joined = " ".join(txts).strip()
        if joined:
            out.append((f"Chapter {chap}", ref_range, joined))
    return out


def parse_wikisource_json(json_text: str, section_hint: str) -> List[Tuple[str, str, str]]:
    data = json.loads(json_text)
    html_text = data["parse"]["text"]["*"]
    parser = _SimpleHTMLBlockParser(
        skip_classes=(
            "wst-header",
            "ws-noexport",
            "mw-editsection",
            "reference",
            "references",
            "licenseContainer",
            "footertemplate",
            "prp-page-number",
            "pagenum",
        )
    )
    parser.feed(html_text)
    raw = parser.finalize()
    filtered: List[Tuple[str, str]] = []
    for _, para in raw:
        if len(para) < 25:
            continue
        if re.search(r"public domain|wikisource|creative commons|fifty spiritual homilies", para, re.I) and len(para) < 180:
            continue
        filtered.append((section_hint, para))

    chunked = chunk_paragraphs(filtered)
    counts: collections.Counter = collections.Counter()
    out: List[Tuple[str, str, str]] = []
    for sec, txt in chunked:
        counts[sec] += 1
        out.append((sec, f"{sec} §{counts[sec]}", txt))
    return out


def parse_ia_early_psalter(text: str) -> List[Tuple[str, str, str]]:
    """Extract clean Odes (1, 3–18, 20–41) from J. Rendel Harris (1909), An Early Christian Psalter."""
    text = text.replace("\r\n", "\n")
    # Locate all `ODE <num>` headers after the short preface (offset > 6000).
    # In Harris 1909, each Ode appears first as a standalone header `ODE N` (the hymn text),
    # followed by `ODE N. This Psalm ...` (Harris's commentary).
    matches = list(re.finditer(r"(?m)^\s*ODE\s+(i{1,2}|1\s*[68]|[0-9]+)\b(.*)$", text))
    ode_starts: List[Tuple[int, int, str]] = []  # (pos, ode_num, kind: 'text'|'commentary')
    for m in matches:
        if m.start() < 6000:
            continue
        raw_num = re.sub(r"\s+", "", m.group(1))
        if raw_num == "i":
            num = 1
        elif raw_num == "ii":
            num = 11
        else:
            num = int(raw_num)
        rest = m.group(2).strip()
        is_beginning_lost = "(beginning" in rest.lower()
        kind = "commentary" if (rest.startswith(".") and len(rest) > 20 and not is_beginning_lost) else "text"
        ode_starts.append((m.start(), num, kind))

    out: List[Tuple[str, str, str]] = []
    seen_odes = set()
    for idx, (pos, num, kind) in enumerate(ode_starts):
        if kind != "text" or num in seen_odes:
            continue
        seen_odes.add(num)
        end_pos = ode_starts[idx + 1][0] if idx + 1 < len(ode_starts) else len(text)
        # Skip the header line itself
        nl = text.find("\n", pos)
        block = text[nl + 1 : end_pos] if nl != -1 else ""
        # Strip running page headers and printer colophon
        cleaned_lines: List[str] = []
        for ln in block.split("\n"):
            s = ln.strip()
            if not s:
                continue
            if re.match(r"^(?:\d+\s+)?AN\s+EARLY\s+CHRISTIAN\s+PSALTER(?:\s+\d+)?$", s, re.I):
                continue
            if re.match(r"^ODE\s+\d+\s*$", s):
                continue
            if re.match(r"^Printed\s+by\s+BALLANTYNE", s, re.I):
                break
            cleaned_lines.append(s)
        joined = dehyphenate("\n".join(cleaned_lines))
        joined = clean_inline(joined)
        # Normalise colon spacing from 1909 typography ("Him : and" -> "Him: and")
        joined = re.sub(r"\s+([:;?!,.])", r"\1", joined)
        if len(joined) >= 40:
            out.append((f"Ode {num}", f"Ode {num}", joined))
    return out


# ---------------------------------------------------------------------------
# Emission: early_christian / early_christian_orig + optional andcross-book/1
# ---------------------------------------------------------------------------


def parse_source_entry(src: Dict[str, Any], cache_dir: Path) -> List[Tuple[str, str, str, str]]:
    """Return list of `(sub_work, section_ref, text, source_url)` for one manifest source."""
    fmt = src["format"]
    rows: List[Tuple[str, str, str, str]] = []

    for fentry in src["files"]:
        fpath = cache_dir / fentry["filename"]
        if not fpath.is_file():
            raise BuildError(f"missing cached file {fpath} (run fetch_wave3.py first)")
        actual_sha = fw.sha256_file(fpath)
        if actual_sha != fentry["sha256"]:
            raise BuildError(f"SHA-256 mismatch on {fpath}: got {actual_sha}, expected {fentry['sha256']}")

        raw = read_text_smart(fpath)
        hint = fentry.get("section_hint") or ""
        url = fentry["url"]

        if fmt == "gutenberg":
            parsed = parse_gutenberg(raw, default_sub=hint)
        elif fmt == "gutenberg-boethius-en":
            parsed = parse_gutenberg_boethius(raw, want_lang="en")
        elif fmt == "gutenberg-boethius-la":
            parsed = parse_gutenberg_boethius(raw, want_lang="la")
        elif fmt == "ccel-thml":
            parsed = parse_ccel_thml(raw, default_sub=hint)
        elif fmt == "ccel-html":
            parsed = parse_ccel_html(raw, section_hint=hint)
        elif fmt == "tertullian-html":
            parsed = parse_tertullian_html(raw, section_hint=hint)
        elif fmt == "latin-library":
            parsed = parse_latin_library(raw, section_hint=hint)
        elif fmt == "first1k-tei":
            parsed = parse_first1k_tei(raw, default_sub=hint)
        elif fmt == "wikisource-json":
            parsed = parse_wikisource_json(raw, section_hint=hint)
        elif fmt == "ia-early-psalter":
            parsed = parse_ia_early_psalter(raw)
        else:
            raise BuildError(f"{src['id']}: unknown format {fmt!r}")

        for sub, sec, txt in parsed:
            if src["language"] == "grc":
                flagged = bcf.detect_latin_in_greek_script(txt)
                if flagged:
                    raise BuildError(
                        f"{src['id']} ({sec}): Greek beta-code Latin corruption detected: {flagged[:6]}"
                    )
            rows.append((sub, sec, txt, url))

    if not rows:
        raise BuildError(f"{src['id']}: parser produced 0 chunks")
    return rows


def _make_wave3_volume_meta(
    resource_id: str,
    records: List[Dict[str, Any]],
) -> Dict[str, Any]:
    title, primary_author, primary_author_short, lic_key = WAVE3_RESOURCE_META[resource_id]
    age_counts: collections.Counter = collections.Counter()
    works_acc: Dict[Tuple[str, str], Dict[str, Any]] = {}
    work_ages: Dict[Tuple[str, str], collections.Counter] = collections.defaultdict(collections.Counter)

    for rec in records:
        p = rec["payload"]
        age_counts[p["age_id"]] += 1
        wkey = (p["work_id"], p["work_title"])
        work_ages[wkey][p["age_id"]] += 1
        w = works_acc.get(wkey)
        if w is None:
            w = {
                "work_id": p["work_id"],
                "work_title": p["work_title"],
                "author": p["author"],
                "author_short": p["author_short"],
                "age_id": p["age_id"],
                "passages": 0,
                "notes": 0,
            }
            works_acc[wkey] = w
        w["passages"] += 1

    for wkey, w in works_acc.items():
        w["age_id"] = work_ages[wkey].most_common(1)[0][0]

    age_order = {"pre-nicaea": 0, "post-nicaea": 1, "dark-ages": 2}
    age_ids = sorted(age_counts.keys(), key=lambda a: age_order.get(a, 99))
    primary_age = age_counts.most_common(1)[0][0] if age_counts else "post-nicaea"
    works_list = sorted(works_acc.values(), key=lambda w: (w["work_id"], w["work_title"]))

    meta_payload = {
        "record": "volume",
        "resource": resource_id,
        "kind": "volume",
        "ref": resource_id,
        "label": title,
        "title": title,
        "author": primary_author,
        "author_short": primary_author_short,
        "age_id": primary_age,
        "age_ids": age_ids,
        "license": lic_key,
        "counts": {
            "total": len(records),
            "passages": len(records),
            "notes": 0,
            "vectors": 0,
        },
        "works": works_list,
    }
    return {"id": f"meta:{resource_id}", "payload": meta_payload, "vectors": {}}


def _to_book_record(rec: Dict[str, Any], volume: str, seq: int, order: int) -> Dict[str, Any]:
    """Convert a Wave 3 passage record into an `andcross-book/1` record (content-contract.schema.json)."""
    p = rec["payload"]
    text = p["text"]
    cid = f"{p['work_id'].replace('/', '.')}-p{seq}"
    h_val = hashlib.sha256(f"{volume}:{cid}:{text}".encode("utf-8")).hexdigest()
    return {
        "contract": "andcross-book/1",
        "id": f"{volume}:{cid}",
        "volume": volume,
        "ccel_id": cid,
        "seq": seq,
        "type": "paragraph",
        "role": None,
        "level": None,
        "plain": None,
        "cls": None,
        "ordered": None,
        "front": False,
        "rule": False,
        "recension": None,
        "work": {
            "id": p["work_id"],
            "key": f"{volume}:{p['work_id']}",
            "kind": "work",
            "div": p["work_id"],
            "title": p["work_title"],
            "running": p["work_title"][:60],
            "abbrev": None,
            "authenticity": None,
            "order": order,
            "group": None,
            "part": None,
            "introduces": None,
            "attached_to": None,
            "author": {
                "name": p["author"],
                "short": p["author_short"],
                "role": "",
                "chron": None,
                "years": None,
            },
            "years": None,
            "recension": None,
        },
        "div_path": [p["work_id"], p.get("sub_work") or "Main"],
        "div_titles": [p["work_title"], p.get("sub_work") or "Main"],
        "chapter": p.get("section_ref"),
        "division": None,
        "page1885": None,
        "text": text,
        "c": [text],
        "notes": [],
        "note": None,
        "build": {"commit": "wave3", "dirty": False, "revision": 0, "exact": True},
        "display": None,
        "original": {
            "from": [cid],
            "type": "paragraph",
            "level": None,
            "cls": None,
            "div_path": [p["work_id"], p.get("sub_work") or "Main"],
            "div_titles": [p["work_title"], p.get("sub_work") or "Main"],
            "page1885": None,
            "text": text,
            "c": [text],
        },
        "changes": [],
        "margin_notes": [],
        "ops_omitted": {},
        "dropped": None,
        "house_rules": [],
        "refs": [],
        "h_corrected": h_val,
        "h": h_val,
    }


def _write_jsonl_gz(path: Path, records: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if str(path).endswith(".gz"):
        with open(path, "wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0, compresslevel=6) as gz:
                with io.TextIOWrapper(gz, encoding="utf-8", newline="\n") as fh:
                    for rec in records:
                        fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    else:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")


def build_wave3(
    sources_path: Path,
    cache_dir: Path,
    out_dir: Path,
    report_path: Optional[Path] = None,
    book_out: Optional[Path] = None,
    only_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    manifest = json.loads(sources_path.read_text(encoding="utf-8"))
    errs = fw.validate_manifest(manifest)
    if errs:
        raise BuildError("invalid sources.json:\n  " + "\n  ".join(errs))

    wanted = set(only_ids) if only_ids else None
    resolver = ep.AuthorShortResolver()

    by_collection: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
        "early_christian": collections.defaultdict(list),
        "early_christian_orig": collections.defaultdict(list),
    }
    work_reports: List[Dict[str, Any]] = []
    book_records: List[Dict[str, Any]] = []
    book_seq = 0

    for work_order, src in enumerate(manifest["sources"], 1):
        if wanted is not None and src["id"] not in wanted:
            continue
        rid = src["resource_id"]
        coll = src["collection"]
        if coll not in by_collection:
            raise BuildError(f"{src['id']}: unsupported collection {coll!r}")

        rows = parse_source_entry(src, cache_dir)
        age_id = ep.compute_age_id(src)
        author_short = resolver.resolve(src["author"])
        chars = 0

        for idx, (sub_work, sec_ref, text, src_url) in enumerate(rows, 1):
            pid = str(uuid.uuid5(WAVE3_UUID_NS, f"{rid}:{src['work_id']}:{idx}"))
            payload: Dict[str, Any] = {
                "resource": rid,
                "kind": "passage",
                "author": src["author"],
                "author_short": author_short,
                "work_id": src["work_id"],
                "work_title": src["work_title"],
                "sub_work": sub_work,
                "section_ref": sec_ref,
                "seq": idx,
                "chunk_index": idx - 1,
                "date_start": src["date_start"],
                "date_end": src["date_end"],
                "century": src["century"],
                "age_id": age_id,
                "language": src["language"],
                "language_original": src["language_original"],
                "edition": src["edition"],
                "license": src["license_key"],
                "source": "pre800-wave3",
                "source_url": src_url,
                "is_editorial": False,
                "block_type": "paragraph",
                "text": text,
            }
            payload["ref"] = ep.build_ref(pid, rid, payload)
            payload["label"] = ep.build_label(payload, is_note=False)

            encoded_size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            if encoded_size > ep.MAX_PAYLOAD_BYTES:
                raise BuildError(f"{src['id']} chunk {idx}: payload size {encoded_size} exceeds {ep.MAX_PAYLOAD_BYTES}")

            rec = {"id": pid, "payload": payload, "vectors": {}}
            by_collection[coll][rid].append(rec)
            chars += len(text)

            if book_out is not None and coll == "early_christian":
                book_seq += 1
                book_records.append(_to_book_record(rec, volume="patristic-wave3", seq=book_seq, order=work_order))

        work_reports.append(
            {
                "id": src["id"],
                "resource_id": rid,
                "collection": coll,
                "work_id": src["work_id"],
                "author": src["author"],
                "work_title": src["work_title"],
                "language": src["language"],
                "license": src["license"],
                "license_key": src["license_key"],
                "publication_year": src["publication_year"],
                "translator_death_year": src["translator_death_year"],
                "age_id": age_id,
                "chunks": len(rows),
                "chars": chars,
            }
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    collection_outputs: Dict[str, Any] = {}
    for coll, res_map in by_collection.items():
        if not res_map:
            continue
        all_recs: List[Dict[str, Any]] = []
        res_counts: Dict[str, int] = {}
        for rid in sorted(res_map):
            recs = res_map[rid]
            meta = _make_wave3_volume_meta(rid, recs)
            all_recs.extend(recs)
            all_recs.append(meta)
            res_counts[rid] = len(recs)
        all_recs.sort(key=lambda r: r["id"])
        out_path = out_dir / f"{coll}.wave3.points.jsonl.gz"
        _write_jsonl_gz(out_path, all_recs)
        collection_outputs[coll] = {
            "path": str(out_path),
            "records_with_meta": len(all_recs),
            "passages": sum(res_counts.values()),
            "resources": res_counts,
        }

    if book_out is not None and book_records:
        _write_jsonl_gz(book_out, book_records)

    report = {
        "format": "andcross-pre800-wave3-build-report/1",
        "sources_processed": len(work_reports),
        "total_passages": sum(w["chunks"] for w in work_reports),
        "total_chars": sum(w["chars"] for w in work_reports),
        "collections": collection_outputs,
        "works": work_reports,
    }
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build deterministic Wave 3 pre-800s patristic JSONL(.gz) outputs.")
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES, help="Path to sources.json")
    ap.add_argument("--cache-dir", type=Path, default=None, help="Raw source cache dir (or $ANDCROSS_WAVE3_SOURCES)")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for JSONL.gz points files")
    ap.add_argument("--report", type=Path, default=None, help="Optional JSON build report path")
    ap.add_argument("--book-out", type=Path, default=None, help="Optional andcross-book/1 JSONL(.gz) output path")
    ap.add_argument("--id", action="append", dest="ids", help="Limit build to specific source id(s)")
    args = ap.parse_args(argv)

    try:
        cache_dir = args.cache_dir or (Path(os.environ["ANDCROSS_WAVE3_SOURCES"]) if os.environ.get("ANDCROSS_WAVE3_SOURCES") else None)
        if cache_dir is None:
            raise BuildError("specify --cache-dir or set ANDCROSS_WAVE3_SOURCES")
        report = build_wave3(
            sources_path=args.sources,
            cache_dir=cache_dir,
            out_dir=args.out_dir,
            report_path=args.report,
            book_out=args.book_out,
            only_ids=args.ids,
        )
    except (BuildError, fw.FetchError, ep.ExportError) as exc:
        print(f"build_wave3: {exc}", file=sys.stderr)
        return 2

    print(
        f"built {report['sources_processed']} Wave 3 works: "
        f"{report['total_passages']:,} passages ({report['total_chars']:,} chars)"
    )
    for w in report["works"]:
        print(f"  {w['id']:46s} {w['language']:4s} {w['license']:11s} {w['chunks']:5d} chunks ({w['chars']:9,d} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
