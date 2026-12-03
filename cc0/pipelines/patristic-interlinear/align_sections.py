#!/usr/bin/env python3
"""Canonical section-reference parser and English <-> Original patristic passage aligner.

Aligns English translation passages (ANF, NPNF, Project Gutenberg / corpus books)
with their corresponding original-language witnesses (`grc`, `la`, `syr`) from live
Andcross release artifacts (`*.points.tsv.gz`) using canonical section references
(e.g., `1 Clem 1.1`, `Didache 1.1`, `Ignatius Eph 1.1`, `Eusebius VC 1.1`,
`Augustine Conf. 1.1`, `Augustine Civ. Dei 1.1`, `Pliny Ep. 10.96`).

Handles real patristic edition cardinalities cleanly:
  - 1:1 exact chapter or book.chapter.section matches (`relation = 'exact'`)
  - 1:N merged original chunks inside a single English paragraph (`relation = 'merged'`)
  - N:1 multi-chapter or multi-paragraph original chunks split cleanly at sentence
    boundaries via proportional cumulative length (`relation = 'subspan'`)
  - Book-level sequential alignment when an English edition carries Book divisions
    without explicit chapter numbers, e.g. Pusey's Confessions (`relation = 'sequential'`)

Pure Python 3.9+ stdlib, deterministic, offline.
"""
from __future__ import annotations

import collections
import dataclasses
import gzip
import json
import pathlib
import re
from typing import Callable, Iterable, Sequence

# --------------------------------------------------------------------------- Roman numerals & canonical ref parsing

_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
_RE_ROMAN = re.compile(r"^[ivxlcdm]+$", re.I)


def parse_roman(token: str) -> int | None:
    """Parse a Roman numeral (case-insensitive, optional CCEL `_1` disambiguator). Returns None if invalid."""
    if not token:
        return None
    s = token.strip().split("_", 1)[0].lower()
    if not s or not _RE_ROMAN.match(s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        val = _ROMAN_VALUES[ch]
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    return total if total > 0 else None


def parse_int_or_roman(token: str) -> int | None:
    s = token.strip().split("_", 1)[0]
    if not s:
        return None
    if s.isdigit():
        return int(s)
    return parse_roman(s)


@dataclasses.dataclass(frozen=True)
class CanonicalRef:
    """Parsed canonical patristic reference (single point or inclusive chapter/section range)."""

    book: int | None          # Book number (1-based) or None for single-book works (1 Clem, Didache, etc.)
    chapter: int              # Start chapter (0 = preface / salutation / inscription)
    section: int | None = None
    chapter_end: int | None = None
    section_end: int | None = None
    is_preface: bool = False

    @property
    def chapter_range(self) -> tuple[int, int]:
        end = self.chapter_end if self.chapter_end is not None else self.chapter
        return (self.chapter, max(self.chapter, end))

    def format_ref(self, work_label: str) -> str:
        parts: list[str] = []
        if self.book is not None:
            parts.append(str(self.book))
        if self.is_preface and self.chapter == 0:
            parts.append("praef")
        else:
            parts.append(str(self.chapter))
        if self.section is not None:
            parts.append(str(self.section))
        base = ".".join(parts)
        if self.chapter_end is not None and self.chapter_end != self.chapter:
            end_s = f"{self.chapter_end}.{self.section_end}" if self.section_end is not None else str(self.chapter_end)
            return f"{work_label} {base}–{end_s}"
        if self.section_end is not None and self.section is not None and self.section_end != self.section:
            return f"{work_label} {base}–{self.section_end}"
        return f"{work_label} {base}"


_RE_NUM_RANGE = re.compile(
    r"(?:^|[\s:])"
    r"(?P<s1>(?:preface|praef|sal|inscr)[a-z]*|\d+)"
    r"(?:\.(?P<s2>(?:preface|praef|sal|inscr)[a-z]*|\d+))?"
    r"(?:\.(?P<s3>\d+))?"
    r"(?:\s*[–—-]\s*"
    r"(?P<e1>(?:preface|praef|sal|inscr)[a-z]*|\d+)"
    r"(?:\.(?P<e2>(?:preface|praef|sal|inscr)[a-z]*|\d+))?"
    r"(?:\.(?P<e3>\d+))?"
    r")?",
    re.I,
)


def _is_preface_tok(tok: str | None) -> bool:
    if not tok:
        return False
    low = tok.lower()
    return low.startswith(("praef", "preface", "sal", "inscr", "prol"))


def parse_canonical_ref(
    raw_ref: str,
    *,
    has_books: bool = False,
    epistle_prefix: int | None = None,
) -> CanonicalRef | None:
    """Parse an original-language or canonical section_ref string into `CanonicalRef`.

    Examples:
      - `'preface.1–1.3'` (has_books=False) -> book=None, ch=0..1, is_preface=True
      - `'3.1–4.12'` (has_books=False) -> book=None, ch=3..4, sec=1..12
      - `'Did. 9'` (has_books=False) -> book=None, ch=9
      - `'1.2.1–1.3.2'` (epistle_prefix=1) -> book=None, ch=2..3, sec=1..2
      - `'2.14.1–3.praef.1'` (epistle_prefix=2) -> book=None, ch=14..14, sec=1 (clipped at epistle 2!)
      - `'Life of Constantine 2.9.1'` (has_books=True) -> book=2, ch=9, sec=1
      - `'Confessions 1.5.5–6'` (has_books=True) -> book=1, ch=5, sec=5..6
      - `'City of God 1.praef.1'` (has_books=True) -> book=1, ch=0, sec=1, is_preface=True
      - `'10.96.1–10.96.8'` (has_books=True) -> book=10, ch=96, sec=1..8
      - `'Pliny Ep. 10.96'` (has_books=True) -> book=10, ch=96
    """
    if not raw_ref:
        return None
    s = raw_ref.strip()
    if "TOC" in s.upper():
        return None

    m = _RE_NUM_RANGE.search(s)
    if not m:
        return None

    s1, s2, s3 = m.group("s1"), m.group("s2"), m.group("s3")
    e1, e2, e3 = m.group("e1"), m.group("e2"), m.group("e3")

    if epistle_prefix is not None:
        # Lake's Ignatius numbering: `<epistle>.<chapter>.<section>–<epistle>.<chapter>.<section>`
        if not s1.isdigit() or int(s1) != epistle_prefix:
            # Handle refs like "Ignatius, To the Ephesians 3.2–4.1" without epistle prefix
            return parse_canonical_ref(s, has_books=False, epistle_prefix=None)
        if _is_preface_tok(s2):
            ch_start, sec_start, is_pref = 0, int(s3) if (s3 and s3.isdigit()) else None, True
        elif s2 and s2.isdigit():
            ch_start, sec_start, is_pref = int(s2), int(s3) if (s3 and s3.isdigit()) else None, False
        else:
            return None
        ch_end, sec_end = ch_start, sec_start
        if e1 is not None:
            if e1.isdigit() and e2 is not None:
                if int(e1) == epistle_prefix:
                    if _is_preface_tok(e2):
                        ch_end = 0
                    elif e2.isdigit():
                        ch_end = int(e2)
                    sec_end = int(e3) if (e3 and e3.isdigit()) else None
                # Else range spills into next epistle (e.g. 2.14.1–3.praef.1): keep ch_end = ch_start
            elif e1.isdigit() and e2 is None:
                sec_end = int(e1)
        return CanonicalRef(None, ch_start, sec_start, ch_end, sec_end, is_pref)

    if has_books:
        if not s1.isdigit():
            return None
        book = int(s1)
        if s2 is None:
            return CanonicalRef(book, 0, None, 0, None, True)
        if _is_preface_tok(s2):
            ch_start = 0
            is_pref = True
        elif s2.isdigit():
            ch_start = int(s2)
            is_pref = False
        else:
            return None
        sec_start = int(s3) if (s3 and s3.isdigit()) else None
        ch_end, sec_end = ch_start, sec_start
        if e1 is not None:
            if e3 is not None and e1.isdigit() and e2 is not None:
                if int(e1) == book and e2.isdigit():
                    ch_end = int(e2)
                    sec_end = int(e3) if e3.isdigit() else None
            elif e2 is not None and e1.isdigit() and e2.isdigit():
                # Could be `1.1–1.3` (book.ch) or `1.1.2–2.3` (ch.sec)
                if sec_start is None and int(e1) == book:
                    ch_end = int(e2)
                else:
                    ch_end = int(e1)
                    sec_end = int(e2)
            elif e1.isdigit():
                if sec_start is not None:
                    sec_end = int(e1)
                else:
                    ch_end = int(e1)
        return CanonicalRef(book, ch_start, sec_start, ch_end, sec_end, is_pref)

    # Single-book work: `<chapter>[.<section>][–<chapter_end>[.<section_end>]]`
    if _is_preface_tok(s1):
        ch_start, is_pref = 0, True
        sec_start = int(s2) if (s2 and s2.isdigit()) else None
    elif s1.isdigit():
        ch_start, is_pref = int(s1), False
        sec_start = int(s2) if (s2 and s2.isdigit()) else None
    else:
        return None

    ch_end, sec_end = ch_start, sec_start
    if e1 is not None:
        if e2 is not None and e1.isdigit():
            ch_end = int(e1)
            sec_end = int(e2) if e2.isdigit() else None
        elif e1.isdigit():
            if sec_start is not None:
                sec_end = int(e1)
            else:
                ch_end = int(e1)
    return CanonicalRef(None, ch_start, sec_start, ch_end, sec_end, is_pref)


# --------------------------------------------------------------------------- Data structures

@dataclasses.dataclass
class TextPassage:
    """One paragraph/chunk from either an English or Original-language release."""

    passage_id: int           # Deterministic 1-based reading-order ID within the extracted work
    passage_key: str          # Stable release key / id / ref
    work_id: str              # Canonical work slug
    lang: str                 # 'en' | 'grc' | 'la' | 'syr'
    resource: str             # Release resource ID (e.g. 'fathers:anf01')
    text: str                 # Clean text content
    ref: CanonicalRef | None  # Parsed canonical ref (None if book-only/unnumbered)
    raw_ref: str              # Raw ref / section_ref string from release
    seq: int = 0


@dataclasses.dataclass
class AlignedPassagePair:
    """One English passage paired with its exact original-language text span."""

    en: TextPassage
    orig_lang: str
    orig_resource: str
    orig_ref: str
    orig_text: str
    canonical_ref: str
    relation: str             # 'exact' | 'subspan' | 'merged' | 'sequential'
    confidence: int           # 1..1000


# --------------------------------------------------------------------------- Release loaders

def resolve_release_artifact(
    releases_dir: pathlib.Path,
    ledger_path: pathlib.Path,
    resource_id: str,
) -> pathlib.Path:
    """Resolve `resource_id` to its live `*.points.tsv.gz` path via a content ledger JSON."""
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    info = ledger["resources"].get(resource_id)
    if not info:
        raise KeyError(f"Resource {resource_id!r} not found in {ledger_path}")
    rel = info["live_release"]
    art = info["live_artifact"]
    if not rel or not art:
        raise ValueError(f"Resource {resource_id!r} has no live release artifact")
    path = releases_dir / rel / art
    if not path.is_file():
        raise FileNotFoundError(f"Missing live artifact: {path}")
    return path


def iter_points_tsv(path: pathlib.Path) -> Iterable[tuple[str, dict]]:
    """Stream `(point_id, payload_dict)` from a `*.points.tsv.gz` release artifact."""
    with gzip.open(path, "rt", encoding="utf-8") as gz:
        for line in gz:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 4:
                continue
            yield parts[0], json.loads(parts[3])


_RE_LEADING_SEC_NUM = re.compile(r"^\s*(\d{1,3})\.\s+")
_RE_BOILERPLATE_HEADING = re.compile(
    r"^(?:Book\s+[IVXLCDM\d]+\.?|Chapter\s+[IVXLCDM\d]+\.?[\s—–-].*|Argument[\s—–-].*|Preface(?:\.|[,—–-].*)|"
    r"The\s+(?:City\s+of\s+God|Confessions|Life\s+of\s+Constantine)\.?|translated\s+by|Rev\..*|—+)$",
    re.I,
)


def _is_heading_boilerplate(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if len(t) < 200 and _RE_BOILERPLATE_HEADING.match(t):
        return True
    if len(t) <= 35 and t.lower() in {
        "of the", "by", "blessed emperor constantine,", "eusebius pamphilus.",
        "prolegomena.", "book i.", "book ii.", "book iii.", "book iv.",
    }:
        return True
    return False


def _extract_en_ref_anf(
    pl: dict,
    *,
    has_books: bool = False,
    book_override: int | None = None,
    chapter_offset: int = 0,
    preface_div_is_zero: bool = False,
) -> CanonicalRef | None:
    """Extract canonical `(book, chapter, section)` from ANF/NPNF `div_path` + `div_titles`."""
    dp = pl.get("div_path") or []
    dt = pl.get("div_titles") or []
    text = (pl.get("text") or "").strip()

    # Detect leading section number in paragraph text (e.g. "1. Great art Thou...", "7. ...")
    m_sec = _RE_LEADING_SEC_NUM.match(text)
    sec_num = int(m_sec.group(1)) if m_sec else None

    if has_books:
        book = book_override
        ch: int | None = None
        is_pref = False

        if book is None and len(dp) >= 2:
            # Parse book from dp[1], e.g. 'I_1', 'II_1', 'iv.III', 'vi.X', 'iv.ii'
            seg1 = dp[1].split(".")[-1]
            book = parse_int_or_roman(seg1)

        if len(dp) >= 3:
            last_seg = dp[-1].split(".")[-1]
            ch_raw = parse_int_or_roman(last_seg)
            if ch_raw is not None:
                ch = ch_raw + chapter_offset
                if ch <= 0:
                    ch = 0
                    is_pref = True
        elif len(dp) == 2:
            # Book-level intro/preface paragraph
            ch = 0
            is_pref = True

        # Check div_titles for explicit "Preface" or "Chapter N"
        if dt:
            last_t = dt[-1]
            if "preface" in last_t.lower() and (ch is None or (preface_div_is_zero and ch == 1)):
                ch = 0
                is_pref = True

        if book is None or ch is None:
            return None
        return CanonicalRef(book=book, chapter=ch, section=sec_num, is_preface=is_pref)

    # Single-book work (1 Clement, Didache, Barnabas, Ignatius, Polycarp)
    if len(dp) >= 3:
        last_seg = dp[-1].split(".")[-1]
        ch_raw = parse_int_or_roman(last_seg)
        if ch_raw is not None:
            return CanonicalRef(book=None, chapter=ch_raw, section=sec_num, is_preface=False)
    # Salutation / inscription at work root (e.g. Polycarp salutation, Ignatius salutation)
    if len(dp) == 2:
        return CanonicalRef(book=None, chapter=0, section=sec_num, is_preface=True)
    return None


def load_english_work(
    path: pathlib.Path,
    *,
    resource_id: str,
    work_id: str,
    mode: str,
    work_filter: Callable[[dict], bool],
    has_books: bool = False,
    book_resolver: Callable[[dict], tuple[int | None, int]] | None = None,
) -> list[TextPassage]:
    """Load English body paragraphs for a work from a live release artifact.

    `mode`:
      - `'anf'`: ANF01 / ANF07 / NPNF201 structured `type == 'paragraph'` records.
      - `'npnf_ccel'`: NPNF101 / NPNF102 `block_type == 'paragraph'` records.
      - `'pg_book'`: Project Gutenberg corpus books (`record == 'passage'`, `kind == 'paragraph'`).
    `book_resolver`: optional `payload -> (book_num, chapter_offset)` override.
    """
    raw: list[tuple[int, str, dict]] = []
    for pid, pl in iter_points_tsv(path):
        if not work_filter(pl):
            continue
        if mode == "anf":
            if pl.get("type") != "paragraph":
                continue
            text = (pl.get("text") or "").strip()
        elif mode == "npnf_ccel":
            if pl.get("block_type") != "paragraph":
                continue
            text = (pl.get("text") or "").strip()
        elif mode == "pg_book":
            if pl.get("record") != "passage" or pl.get("kind") != "paragraph":
                continue
            text = (pl.get("content") or pl.get("text") or "").strip()
        else:
            raise ValueError(f"Unknown mode: {mode}")

        if _is_heading_boilerplate(text):
            continue
        seq = pl.get("seq")
        if seq is None:
            seq = pl.get("chunk_index", 0)
        raw.append((int(seq), pid, pl))

    raw.sort(key=lambda x: (x[0], x[1]))

    passages: list[TextPassage] = []
    for idx, (seq, pid, pl) in enumerate(raw, start=1):
        text = (pl.get("content") if mode == "pg_book" else pl.get("text") or "").strip()
        pkey = str(pl.get("id") or pl.get("key") or pl.get("ref") or pid)
        raw_ref = str(pl.get("ref") or pl.get("id") or pl.get("section_ref") or pkey)

        if mode == "pg_book":
            # pg3296.s2.p1 -> s2 = Book 1, ..., s14 = Book 13; s1 = Front matter
            m = re.search(r"\.s(\d+)(?:\.(\d+))?\.p(\d+)", raw_ref)
            if not m:
                continue
            s_idx = int(m.group(1))
            if s_idx < 2:
                continue  # Front matter
            book = s_idx - 1
            ref: CanonicalRef | None = CanonicalRef(book=book, chapter=0, section=None, is_preface=False)
        else:
            b_override, ch_off = book_resolver(pl) if book_resolver else (None, 0)
            ref = _extract_en_ref_anf(
                pl,
                has_books=has_books,
                book_override=b_override,
                chapter_offset=ch_off,
            )

        passages.append(
            TextPassage(
                passage_id=idx,
                passage_key=pkey,
                work_id=work_id,
                lang="en",
                resource=resource_id,
                text=text,
                ref=ref,
                raw_ref=raw_ref,
                seq=seq,
            )
        )
    return passages


def load_original_work(
    path: pathlib.Path,
    *,
    resource_id: str,
    work_id: str,
    orig_lang: str,
    has_books: bool = False,
    epistle_prefix: int | None = None,
    work_filter: Callable[[dict], bool] | None = None,
) -> list[TextPassage]:
    """Load original-language passages for a work from `fathers:orig-*` releases."""
    raw: list[tuple[int, str, dict]] = []
    for pid, pl in iter_points_tsv(path):
        if work_filter is not None:
            if not work_filter(pl):
                continue
        else:
            if pl.get("work_id") != work_id:
                continue
        text = (pl.get("text") or "").strip()
        if not text:
            continue
        sec_ref = str(pl.get("section_ref") or pl.get("ref") or "")
        if "TOC" in sec_ref.upper():
            continue
        # Skip duplicate standalone Lake 1912 excerpt rows when continuous chapter chunks exist
        if "(Lake 1912)" in sec_ref:
            continue
        seq = pl.get("chunk_index")
        if seq is None:
            seq = pl.get("seq", 0)
        raw.append((int(seq), pid, pl))

    raw.sort(key=lambda x: (x[0], x[1]))

    passages: list[TextPassage] = []
    for idx, (seq, pid, pl) in enumerate(raw, start=1):
        text = (pl.get("text") or "").strip()
        sec_ref = str(pl.get("section_ref") or pl.get("ref") or "")
        ref = parse_canonical_ref(sec_ref, has_books=has_books, epistle_prefix=epistle_prefix)
        passages.append(
            TextPassage(
                passage_id=idx,
                passage_key=str(pl.get("ref") or pid),
                work_id=work_id,
                lang=orig_lang,
                resource=resource_id,
                text=text,
                ref=ref,
                raw_ref=sec_ref,
                seq=seq,
            )
        )
    return passages


# --------------------------------------------------------------------------- Sentence-aware proportional sub-span splitting

_RE_SENT_SPLIT = re.compile(r"(?<=[.;:·!?;])\s+")


def split_text_proportionally(text: str, weights: Sequence[float]) -> list[str]:
    """Split `text` into `len(weights)` contiguous slices proportional to `weights`,
    snapping cut points to the nearest sentence boundary (or whitespace boundary if needed)."""
    k = len(weights)
    if k <= 0:
        return []
    if k == 1 or not text.strip():
        return [text.strip()]

    total_w = sum(max(w, 1.0) for w in weights)
    targets: list[float] = []
    acc = 0.0
    for w in weights[:-1]:
        acc += max(w, 1.0)
        targets.append(acc / total_w)

    # Candidate split points: prefer sentence boundaries, fall back to whitespace boundaries
    sents = _RE_SENT_SPLIT.split(text.strip())
    if len(sents) >= k:
        # Cumulative char positions at end of each sentence
        cum: list[int] = []
        pos = 0
        for s in sents:
            pos += len(s) + 1
            cum.append(pos)
        total_len = max(cum[-1], 1)

        cut_idxs: list[int] = []
        prev_idx = 0
        for step, frac in enumerate(targets):
            remaining = k - 1 - step
            lo = prev_idx + 1
            hi = len(sents) - remaining
            if lo > hi:
                cut_idxs.append(lo)
                prev_idx = lo
                continue
            target_pos = frac * total_len
            best_i = min(range(lo, hi + 1), key=lambda i: abs(cum[i - 1] - target_pos))
            cut_idxs.append(best_i)
            prev_idx = best_i

        slices: list[str] = []
        start = 0
        for ci in cut_idxs:
            slices.append(" ".join(sents[start:ci]).strip())
            start = ci
        slices.append(" ".join(sents[start:]).strip())
        if all(slices):
            return slices

    # Fallback: split on whitespace tokens proportionally
    toks = text.strip().split()
    n = len(toks)
    if n < k:
        return [text.strip()] + [""] * (k - 1)
    cuts: list[int] = []
    prev = 0
    for step, frac in enumerate(targets):
        remaining = k - 1 - step
        lo = prev + 1
        hi = n - remaining
        idx = max(lo, min(hi, round(frac * n)))
        cuts.append(idx)
        prev = idx
    out: list[str] = []
    s0 = 0
    for ci in cuts:
        out.append(" ".join(toks[s0:ci]))
        s0 = ci
    out.append(" ".join(toks[s0:]))
    return out


# --------------------------------------------------------------------------- Core aligner

def align_work_passages(
    en_passages: Sequence[TextPassage],
    orig_passages: Sequence[TextPassage],
    *,
    work_label: str,
    book_only_sequential: bool = False,
) -> tuple[list[AlignedPassagePair], dict]:
    """Align English passages to Original-language passages for one work.

    Returns `(aligned_pairs, stats_dict)` where `stats_dict` reports exact section
    and passage alignment coverage.
    """
    if not en_passages or not orig_passages:
        return [], {
            "en_passages": len(en_passages),
            "orig_passages": len(orig_passages),
            "en_aligned": 0,
            "orig_covered": 0,
            "en_pct": 0.0,
            "orig_pct": 0.0,
            "en_sections_total": 0,
            "en_sections_aligned": 0,
            "section_pct": 0.0,
        }

    orig_lang = orig_passages[0].lang
    orig_resource = orig_passages[0].resource
    aligned: list[AlignedPassagePair] = []
    covered_orig_ids: set[int] = set()

    if book_only_sequential:
        # Group both sides by `book` and proportionally project original chunks onto EN paragraphs
        en_by_book: dict[int | None, list[TextPassage]] = collections.defaultdict(list)
        or_by_book: dict[int | None, list[TextPassage]] = collections.defaultdict(list)
        for ep in en_passages:
            if ep.ref is not None:
                en_by_book[ep.ref.book].append(ep)
        for op in orig_passages:
            if op.ref is not None:
                or_by_book[op.ref.book].append(op)

        for bk in sorted(en_by_book, key=lambda x: -1 if x is None else x):
            eps = en_by_book[bk]
            ops = or_by_book.get(bk)
            if not ops:
                continue
            merged_text = " ".join(o.text for o in ops)
            weights = [float(max(len(e.text), 1)) for e in eps]
            slices = split_text_proportionally(merged_text, weights)
            # Map each EN passage to its proportional original ref
            n_en, n_or = len(eps), len(ops)
            for i, (ep, sl) in enumerate(zip(eps, slices)):
                if not sl:
                    continue
                oi = min(n_or - 1, int(i * n_or / max(n_en, 1)))
                op = ops[oi]
                covered_orig_ids.add(op.passage_id)
                cref = op.ref.format_ref(work_label) if op.ref else f"{work_label} {bk}.{i + 1}"
                aligned.append(
                    AlignedPassagePair(
                        en=ep,
                        orig_lang=orig_lang,
                        orig_resource=orig_resource,
                        orig_ref=op.raw_ref,
                        orig_text=sl,
                        canonical_ref=cref,
                        relation="sequential",
                        confidence=760,
                    )
                )
            for op in ops:
                covered_orig_ids.add(op.passage_id)
    else:
        # Index original passages by covered `(book, chapter)` keys
        orig_by_bc: dict[tuple[int | None, int], list[TextPassage]] = collections.defaultdict(list)
        for op in orig_passages:
            if op.ref is None:
                continue
            c0, c1 = op.ref.chapter_range
            for ch in range(c0, c1 + 1):
                orig_by_bc[(op.ref.book, ch)].append(op)

        # Group EN passages by `(book, chapter)`
        en_by_bc: dict[tuple[int | None, int], list[TextPassage]] = collections.defaultdict(list)
        for ep in en_passages:
            if ep.ref is None:
                continue
            en_by_bc[(ep.ref.book, ep.ref.chapter)].append(ep)

        # Detect multi-chapter original chunks: group chapters that share a single original chunk
        # so e.g. 1 Clem ch. 3 + ch. 4 split chunk `3.1–4.12` cleanly without duplicating text!
        orig_chunk_to_en: dict[int, list[TextPassage]] = collections.defaultdict(list)
        handled_en: set[int] = set()

        # Pass 1: Direct exact/chapter groups where every matched orig chunk is dedicated to this (book, ch)
        for bc, eps in sorted(en_by_bc.items(), key=lambda kv: (-1 if kv[0][0] is None else kv[0][0], kv[0][1])):
            ops = orig_by_bc.get(bc)
            if not ops:
                continue
            # Check if the matched orig passage(s) span multiple chapters (e.g. `3.1–4.12`)
            spans_multi = any(
                o.ref is not None and o.ref.chapter_range[0] != o.ref.chapter_range[1]
                for o in ops
            )
            if spans_multi and len(ops) == 1:
                for ep in eps:
                    orig_chunk_to_en[ops[0].passage_id].append(ep)
                    handled_en.add(ep.passage_id)
                continue

            # Try exact `(book, chapter, section)` match first when both sides carry section numbers
            ops_by_sec: dict[int, list[TextPassage]] = collections.defaultdict(list)
            for op in ops:
                if op.ref and op.ref.section is not None:
                    s0 = op.ref.section
                    s1 = op.ref.section_end if op.ref.section_end is not None else s0
                    for sec in range(s0, max(s0, s1) + 1):
                        ops_by_sec[sec].append(op)

            en_with_sec = [e for e in eps if e.ref and e.ref.section is not None and e.ref.section in ops_by_sec]
            if len(en_with_sec) >= max(1, len(eps) // 2) and ops_by_sec:
                # Match by exact section number where present, fall back to nearest section for unnumbered paragraphs
                used_in_sec: dict[int, list[TextPassage]] = collections.defaultdict(list)
                last_sec = min(ops_by_sec)
                for ep in eps:
                    sec = ep.ref.section if (ep.ref and ep.ref.section in ops_by_sec) else last_sec
                    last_sec = sec
                    used_in_sec[sec].append(ep)

                # Group by original chunk id so multi-section chunks (e.g. `1.5.5–6`) split cleanly
                sec_chunk_to_en: dict[tuple[int, ...], list[TextPassage]] = collections.defaultdict(list)
                for sec, sec_eps in sorted(used_in_sec.items()):
                    chunk_ids = tuple(o.passage_id for o in ops_by_sec[sec])
                    sec_chunk_to_en[chunk_ids].extend(sec_eps)

                op_by_id = {o.passage_id: o for o in ops}
                for cids, group_eps in sec_chunk_to_en.items():
                    c_ops = [op_by_id[cid] for cid in cids]
                    for o in c_ops:
                        covered_orig_ids.add(o.passage_id)
                    merged_orig = " ".join(o.text for o in c_ops)
                    orig_ref = c_ops[0].raw_ref if len(c_ops) == 1 else f"{c_ops[0].raw_ref}..{c_ops[-1].raw_ref}"
                    if len(group_eps) == 1:
                        rel = "exact" if len(c_ops) == 1 else "merged"
                        ep = group_eps[0]
                        cref = ep.ref.format_ref(work_label) if ep.ref else f"{work_label} {bc[1]}"
                        aligned.append(
                            AlignedPassagePair(ep, orig_lang, orig_resource, orig_ref, merged_orig, cref, rel, 980 if rel == "exact" else 940)
                        )
                        handled_en.add(ep.passage_id)
                    else:
                        slices = split_text_proportionally(merged_orig, [float(max(len(e.text), 1)) for e in group_eps])
                        for ep, sl in zip(group_eps, slices):
                            if not sl:
                                continue
                            cref = ep.ref.format_ref(work_label) if ep.ref else f"{work_label} {bc[1]}"
                            aligned.append(
                                AlignedPassagePair(ep, orig_lang, orig_resource, orig_ref, sl, cref, "subspan", 910)
                            )
                            handled_en.add(ep.passage_id)
                continue

            # Otherwise chapter-level pairing: merge ops for this chapter and split across eps
            for o in ops:
                covered_orig_ids.add(o.passage_id)
            merged_orig = " ".join(o.text for o in ops)
            orig_ref = ops[0].raw_ref if len(ops) == 1 else f"{ops[0].raw_ref}..{ops[-1].raw_ref}"
            if len(eps) == 1:
                rel = "exact" if len(ops) == 1 else "merged"
                ep = eps[0]
                cref = ep.ref.format_ref(work_label) if ep.ref else f"{work_label} {bc[1]}"
                aligned.append(
                    AlignedPassagePair(ep, orig_lang, orig_resource, orig_ref, merged_orig, cref, rel, 970 if rel == "exact" else 930)
                )
                handled_en.add(ep.passage_id)
            else:
                slices = split_text_proportionally(merged_orig, [float(max(len(e.text), 1)) for e in eps])
                for ep, sl in zip(eps, slices):
                    if not sl:
                        continue
                    cref = ep.ref.format_ref(work_label) if ep.ref else f"{work_label} {bc[1]}"
                    aligned.append(
                        AlignedPassagePair(ep, orig_lang, orig_resource, orig_ref, sl, cref, "subspan", 890)
                    )
                    handled_en.add(ep.passage_id)

        # Pass 2: Multi-chapter original chunks (split proportionally across all EN paragraphs in that chunk's chapters)
        orig_by_id = {o.passage_id: o for o in orig_passages}
        for oid, eps in sorted(orig_chunk_to_en.items()):
            op = orig_by_id[oid]
            covered_orig_ids.add(oid)
            # Preserve EN reading order
            eps.sort(key=lambda e: e.passage_id)
            if len(eps) == 1:
                ep = eps[0]
                cref = ep.ref.format_ref(work_label) if ep.ref else op.raw_ref
                aligned.append(
                    AlignedPassagePair(ep, orig_lang, orig_resource, op.raw_ref, op.text, cref, "exact", 950)
                )
            else:
                slices = split_text_proportionally(op.text, [float(max(len(e.text), 1)) for e in eps])
                for ep, sl in zip(eps, slices):
                    if not sl:
                        continue
                    cref = ep.ref.format_ref(work_label) if ep.ref else op.raw_ref
                    aligned.append(
                        AlignedPassagePair(ep, orig_lang, orig_resource, op.raw_ref, sl, cref, "subspan", 880)
                    )

        # Pass 3: Handle any remaining EN passages that overlapped multiple multi-chapter chunks (e.g. ch. 4 split across 3.1–4.12 & 4.13–5.7)
        remaining_en = [ep for ep in en_passages if ep.passage_id not in handled_en and ep.ref is not None]
        for ep in remaining_en:
            bc = (ep.ref.book, ep.ref.chapter)
            ops = orig_by_bc.get(bc)
            if not ops:
                continue
            for o in ops:
                covered_orig_ids.add(o.passage_id)
            merged_orig = " ".join(o.text for o in ops)
            orig_ref = ops[0].raw_ref if len(ops) == 1 else f"{ops[0].raw_ref}..{ops[-1].raw_ref}"
            cref = ep.ref.format_ref(work_label)
            aligned.append(
                AlignedPassagePair(ep, orig_lang, orig_resource, orig_ref, merged_orig, cref, "merged", 850)
            )

    # Sort final aligned pairs strictly by English passage reading order
    aligned.sort(key=lambda p: p.en.passage_id)

    # Compute section-level & passage-level alignment metrics
    en_sections = {
        (e.ref.book, e.ref.chapter)
        for e in en_passages
        if e.ref is not None
    }
    aligned_sections = {
        (p.en.ref.book, p.en.ref.chapter)
        for p in aligned
        if p.en.ref is not None
    }
    stats = {
        "en_passages": len(en_passages),
        "orig_passages": len(orig_passages),
        "en_aligned": len(aligned),
        "orig_covered": len(covered_orig_ids),
        "en_pct": round(100.0 * len(aligned) / max(len(en_passages), 1), 2),
        "orig_pct": round(100.0 * len(covered_orig_ids) / max(len(orig_passages), 1), 2),
        "en_sections_total": len(en_sections),
        "en_sections_aligned": len(aligned_sections),
        "section_pct": round(100.0 * len(aligned_sections) / max(len(en_sections), 1), 2),
    }
    return aligned, stats
