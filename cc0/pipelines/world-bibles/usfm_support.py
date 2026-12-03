#!/usr/bin/env python3
"""Standalone USFM parser, canonical book tables, and SQLite pack schema for World Bibles.

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import re
import uuid
from typing import Dict, List, Tuple

NORMALISATION_VERSION = "andcross-strict-v1"
JS_WS = re.compile("[\t\n\u000b\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+")
NAMESPACE = uuid.UUID("6f6c1b0e-6a1e-5d0c-9a49-616e64637273")

USFM_TO_OSIS: Dict[str, str] = dict(
    x.split(":")
    for x in (
        "GEN:Gen EXO:Exod LEV:Lev NUM:Num DEU:Deut JOS:Josh JDG:Judg RUT:Ruth "
        "1SA:1Sam 2SA:2Sam 1KI:1Kgs 2KI:2Kgs 1CH:1Chr 2CH:2Chr EZR:Ezra NEH:Neh EST:Esth JOB:Job PSA:Ps PRO:Prov "
        "ECC:Eccl SNG:Song ISA:Isa JER:Jer LAM:Lam EZK:Ezek DAN:Dan HOS:Hos JOL:Joel AMO:Amos OBA:Obad JON:Jonah "
        "MIC:Mic NAM:Nah HAB:Hab ZEP:Zeph HAG:Hag ZEC:Zech MAL:Mal MAT:Matt MRK:Mark LUK:Luke JHN:John ACT:Acts "
        "ROM:Rom 1CO:1Cor 2CO:2Cor GAL:Gal EPH:Eph PHP:Phil COL:Col 1TH:1Thess 2TH:2Thess 1TI:1Tim 2TI:2Tim "
        "TIT:Titus PHM:Phlm HEB:Heb JAS:Jas 1PE:1Pet 2PE:2Pet 1JN:1John 2JN:2John 3JN:3John JUD:Jude REV:Rev "
        "TOB:Tob JDT:Jdt ESG:AddEsth WIS:Wis SIR:Sir BAR:Bar S3Y:PrAzar SUS:Sus BEL:Bel 1MA:1Macc 2MA:2Macc "
        "1ES:1Esd MAN:PrMan 2ES:2Esd PS2:AddPs 3MA:3Macc 4MA:4Macc DAG:DanGr"
    ).split()
)

DEUTERO = {
    "Tob", "Jdt", "AddEsth", "EsthGr", "Wis", "Sir", "Bar", "PrAzar", "Sus", "Bel", "DanGr",
    "1Macc", "2Macc", "3Macc", "4Macc", "1Esd", "PrMan", "2Esd", "AddPs",
}

OT_BOOKS = set(
    "Gen Exod Lev Num Deut Josh Judg Ruth 1Sam 2Sam 1Kgs 2Kgs 1Chr 2Chr Ezra Neh Esth Job Ps Prov Eccl Song "
    "Isa Jer Lam Ezek Dan Hos Joel Amos Obad Jonah Mic Nah Hab Zeph Hag Zech Mal".split()
)

BOOK_NO = {osis: i + 1 for i, osis in enumerate([*USFM_TO_OSIS.values(), "EsthGr"])}

SCHEMA = """
PRAGMA journal_mode = OFF;
PRAGMA page_size = 4096;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE collections (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('bible','volume','book')),
  abbrev TEXT, title TEXT NOT NULL, licence TEXT NOT NULL, attribution TEXT NOT NULL, ord INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE works (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT,
  corpus TEXT NOT NULL CHECK (corpus IN ('scripture','apocrypha','writings','reference')),
  year INTEGER, age_id TEXT, author_short TEXT
) WITHOUT ROWID;
CREATE TABLE texts (
  id TEXT PRIMARY KEY,
  collection_id TEXT NOT NULL REFERENCES collections(id),
  work_id TEXT NOT NULL REFERENCES works(id),
  ord INTEGER NOT NULL, title TEXT NOT NULL,
  strict_hash TEXT NOT NULL, normalisation_version TEXT NOT NULL, body_length INTEGER NOT NULL
) WITHOUT ROWID;
CREATE UNIQUE INDEX texts_by_collection ON texts(collection_id, ord);
CREATE TABLE passages (
  id INTEGER PRIMARY KEY,
  text_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  style TEXT,
  ref TEXT,
  vk INTEGER,
  vk_end INTEGER,
  chapter INTEGER, verse INTEGER,
  body_start INTEGER NOT NULL, body_end INTEGER NOT NULL,
  content TEXT NOT NULL,
  osis TEXT,
  house TEXT,
  role TEXT,
  at INTEGER,
  speaker TEXT,
  reporter TEXT,
  italics TEXT,
  wj TEXT,
  hk TEXT,
  part TEXT
);
CREATE INDEX passages_by_text ON passages(text_id, chapter, id);
CREATE INDEX passages_by_key ON passages(vk, vk_end) WHERE vk IS NOT NULL;
CREATE TABLE lines (
  passage_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  at INTEGER NOT NULL,
  style TEXT NOT NULL,
  PRIMARY KEY (passage_id, seq)
) WITHOUT ROWID;
CREATE TABLE footnotes (
  passage_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  at INTEGER NOT NULL,
  text TEXT NOT NULL,
  italics TEXT,
  kind TEXT,
  PRIMARY KEY (passage_id, seq)
) WITHOUT ROWID;
CREATE TABLE footnote_refs (
  passage_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  n INTEGER NOT NULL,
  start INTEGER NOT NULL, "end" INTEGER NOT NULL,
  osis TEXT NOT NULL,
  how TEXT NOT NULL,
  rel TEXT,
  house TEXT,
  PRIMARY KEY (passage_id, seq, n)
) WITHOUT ROWID;
CREATE TABLE margin_notes (
  passage_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  at INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('scripture','gloss')),
  osis TEXT,
  text TEXT NOT NULL,
  lxx TEXT,
  PRIMARY KEY (passage_id, seq)
) WITHOUT ROWID;
CREATE TABLE section_marks (
  passage_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  at INTEGER NOT NULL,
  n TEXT NOT NULL,
  PRIMARY KEY (passage_id, seq)
) WITHOUT ROWID;
CREATE TABLE cited_passages (
  id TEXT NOT NULL UNIQUE,
  ord INTEGER NOT NULL,
  volume TEXT NOT NULL, work_key TEXT NOT NULL, ccel_id TEXT NOT NULL,
  locator TEXT NOT NULL,
  author TEXT, work TEXT NOT NULL, place TEXT,
  text TEXT NOT NULL,
  source TEXT NOT NULL,
  status TEXT NOT NULL
);
CREATE TABLE citations (
  passage_id TEXT NOT NULL, n INTEGER NOT NULL,
  osis TEXT NOT NULL, from_vk INTEGER NOT NULL, to_vk INTEGER NOT NULL,
  label TEXT NOT NULL,
  at INTEGER,
  tier TEXT NOT NULL,
  origin TEXT NOT NULL,
  PRIMARY KEY (passage_id, n)
) WITHOUT ROWID;
CREATE INDEX citations_by_vk ON citations(from_vk, to_vk);
CREATE TABLE books (id INTEGER PRIMARY KEY, osis TEXT NOT NULL UNIQUE, usfm TEXT NOT NULL);
CREATE TABLE sections (
  id INTEGER PRIMARY KEY, text_id TEXT NOT NULL, depth INTEGER NOT NULL, title TEXT NOT NULL,
  ref TEXT, first_passage INTEGER NOT NULL, last_passage INTEGER NOT NULL,
  num INTEGER, summary TEXT
);
CREATE INDEX sections_by_text ON sections(text_id, id);
CREATE TABLE chunks (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('verse','pericope','paragraphs')),
  collection_id TEXT NOT NULL, text_id TEXT NOT NULL,
  corpus TEXT NOT NULL,
  first_passage INTEGER NOT NULL, last_passage INTEGER NOT NULL,
  label TEXT NOT NULL,
  vk_start INTEGER, vk_end INTEGER,
  body_start INTEGER, body_end INTEGER
);
CREATE INDEX chunks_by_key ON chunks(vk_start) WHERE vk_start IS NOT NULL;
CREATE TABLE crossrefs (
  from_vk INTEGER NOT NULL, to_start INTEGER NOT NULL, to_end INTEGER NOT NULL,
  votes INTEGER NOT NULL, source INTEGER NOT NULL,
  kind INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (from_vk, to_start, to_end, source, kind)
) WITHOUT ROWID;
"""

# ---------------------------------------------------------------------------
# USFM parsing & Words-of-Jesus (\wj) range tracking
# ---------------------------------------------------------------------------

CHAR_STRIP = [
    (re.compile(r"\\f\s.*?\\f\*", re.S), ""),
    (re.compile(r"\\x\s.*?\\x\*", re.S), ""),
    (re.compile(r"\\fig\s.*?\\fig\*", re.S), ""),
    (re.compile(r"\\\+?w\s+([^|\\]*?)(\|[^\\]*)?\\\+?w\*"), r"\1"),
    (re.compile(r"\\\+?[a-z]+[0-9]?\*"), ""),
    (re.compile(r"\\\+?(add|nd|wj|qs|tl|sc|it|bd|em|k|pn|qt|sig|bk|ord|no|dc|bdit|sls)\s"), ""),
]
LINE_MARK = re.compile("\ue000([a-z0-9]+)\ue001")
NOTE = re.compile(r"\\(f|x)\s(.*?)\\\1\*", re.S)
NOTE_MARK = re.compile("\ue002(\\d+)\ue003")

_WJ_OPEN_CH, _WJ_CLOSE_CH = "\ue004", "\ue005"
_WJ_SENTINELS = _WJ_OPEN_CH + _WJ_CLOSE_CH
_WJ_BEFORE_VERSE = re.compile(r"\\(\+?)wj[ \t]+(\\v[ \t]+\S+[ \t]+)")
_WJ_OPEN_RE = re.compile(r"\\\+?wj(?=\s)[ \t]?")
_WJ_CLOSE_RE = re.compile(r"\\\+?wj\*")
_WJ_ANY_RE = re.compile(r"\\\+?wj[\s*]")
_WJ_EMPTY_RE = re.compile(r"\\\+?wj\s*\\\+?wj\*")


def u16len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def clean(s: str) -> str:
    for rx, rep in CHAR_STRIP:
        s = rx.sub(rep, s)
    s = s.replace("¶", "")
    s = re.sub(r"\\[a-z]+[0-9]?\s?", "", s)
    return re.sub(r"\s+", " ", s).strip()


def line_mark(styles: List[str]) -> str:
    return "".join(f"\ue000{s}\ue001" for s in styles)


def extract_lines(s: str) -> Tuple[str, List[Tuple[int, str]]]:
    parts = LINE_MARK.split(s)
    text, lines, marks = "", [], []
    for i, part in enumerate(parts):
        if i % 2:
            marks.append(part)
            continue
        if marks:
            part = part.lstrip(" ")
            if not part:
                continue
            text = text.rstrip(" ")
            if text:
                text += " "
            lines += [(u16len(text), m) for m in marks]
            marks = []
        text += part
    return text.strip(" "), lines


def _extract_italics(html_str: str) -> Tuple[str, List[List[int]]]:
    text = ""
    spans: List[List[int]] = []
    start: int | None = None
    for tok in re.split(r"(</?i>)", html_str):
        if tok == "<i>":
            start = u16len(text)
        elif tok == "</i>":
            if start is not None and u16len(text) > start:
                spans.append([start, u16len(text)])
            start = None
        else:
            text += tok.replace("&lt;", "<")
    text = re.sub(r"\s+", " ", text).strip()
    n = u16len(text)
    clamped = [[min(s, n), min(e, n)] for s, e in spans if min(s, n) < min(e, n)]
    return text, clamped


def usfm_note(raw: str) -> Tuple[str, List[List[int]]]:
    s = re.sub(r"^\s*[+\-]\s*", "", raw)
    s = re.sub(r"\\ref\s+([^|\\]*)\|[^\\]*\\ref\*", r"\1", s)
    s = re.sub(r"\\fr\s[^\\]*", "", s)
    s = re.sub(r"\\xo\s[^\\]*", "", s)
    s = re.sub(r"\\\+?(?!f[a-z]*[\s*])[a-z]+[0-9]?(\*|\s)", "", s)
    out, italic = "", False
    for tok in re.split(r"(\\f[a-z]+\*?\s?)", s):
        m = re.fullmatch(r"\\(f[a-z]+)(\*?)\s?", tok)
        if m:
            want = m.group(1) in ("fq", "fqa") and not m.group(2)
            if want != italic:
                out += "<i>" if want else "</i>"
                italic = want
            continue
        out += tok.replace("<", "&lt;")
    if italic:
        out += "</i>"
    return _extract_italics(out)


def strip_notes(text: str, lines: List[Tuple[int, str]]):
    out, notes, shift = "", [], []
    pos, removed = 0, 0
    for m in NOTE_MARK.finditer(text):
        seg = text[pos : m.start()]
        out += seg
        cut = len(m.group(0))
        if out.endswith(" ") and text[m.end() : m.end() + 1] in (" ", ""):
            out, cut = out[:-1], cut + 1
        notes.append((u16len(out), int(m.group(1))))
        removed += cut
        shift.append((u16len(text[: m.end()]), removed))
        pos = m.end()
    out += text[pos:]
    moved = [(at - max([r for end, r in shift if end <= at] or [0]), st) for at, st in lines]
    lead = len(out) - len(out.lstrip(" "))
    out = out.strip(" ")
    n = u16len(out)
    return (
        out,
        [(min(max(0, at - lead), n), st) for at, st in moved],
        [(min(max(0, at - lead), n), k) for at, k in notes],
    )


def one_verse_per_line(src: str) -> str:
    out = []
    pending = None
    psalms = False
    for raw in src.splitlines():
        line = raw.strip()
        if line.startswith("\\id "):
            psalms = line.split()[1:2] == ["PSA"]
        if re.fullmatch(r"\\d\s+Psalms\s+\d+[–-]\d+", line):
            out.append("\\mr " + line[2:].strip())
            continue
        m = re.match(r"\\d\s+\\v\s+(\d+[a-z]?)\s+(.*)", line)
        if m and psalms:
            out.append(f"\\d {m.group(2)}")
            pending = f"\\v {m.group(1)} "
            continue
        if m:
            line = f"\\v {m.group(1)} {m.group(2)}"
        parts = re.split(r"(?=\\v\s+\d)", line)
        head, verses = parts[0].strip(), [p.strip() for p in parts[1:]]
        if pending:
            tm = re.match(r"(\\[a-z]+[0-9]?)\s*(.*)", head) if head else None
            if tm and tm.group(1) in ("\\b",):
                out.append(head)
                continue
            if tm and tm.group(2):
                out.append(tm.group(1))
                out.append(pending + tm.group(2))
                pending, head = None, ""
            elif head and not tm:
                out.append(pending + head)
                pending, head = None, ""
            elif verses:
                out.append(pending.strip())
                pending = None
        if head:
            out.append(head)
        out.extend(verses)
    return "\n".join(out)


def _wj_runs(text: str, flags: List[bool]) -> List[List[int]]:
    out: List[List[int]] = []
    i, n = 0, len(text)
    while i < n:
        if not flags[i]:
            i += 1
            continue
        j = i
        while j < n and flags[j]:
            j += 1
        a, b = i, j
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a < b:
            out.append([u16len(text[:a]), u16len(text[:b])])
        i = j
    return out


def _read_wj_marks(content: str, active: bool) -> Tuple[str, List[bool], bool]:
    chars: List[str] = []
    flags: List[bool] = []
    for ch in content:
        if ch == _WJ_OPEN_CH:
            active = True
        elif ch == _WJ_CLOSE_CH:
            active = False
        elif ch == " " and chars and chars[-1] == " ":
            flags[-1] = flags[-1] or active
        else:
            chars.append(ch)
            flags.append(active)
    while chars and chars[0] == " ":
        chars.pop(0)
        flags.pop(0)
    while chars and chars[-1] == " ":
        chars.pop()
        flags.pop()
    return "".join(chars), flags, active


def _parse_usfm_once(src: str, osis: Dict[str, str], notes: bool):
    src = one_verse_per_line(src)
    bodies: List[Tuple[str, str]] = []
    if notes:
        def mark(m):
            bodies.append((m.group(1), m.group(2)))
            return f"\ue002{len(bodies) - 1}\ue003"
        src = NOTE.sub(mark, src)
    book = None
    passages = []
    chapter = 0
    in_verses = False
    style = None
    cur = None
    marks: List[str] = []
    nhead = 0

    def head(p):
        nonlocal nhead
        if cur is not None:
            nhead += 1
            p["_mark"] = nhead
            cur["raw"] += f" \ue000headmark{nhead}\ue001 "
        passages.append(p)

    def take_marks() -> str:
        out = line_mark(marks)
        marks.clear()
        return out

    for raw in src.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"\\([a-z]+[0-9]?)\s?(.*)", line)
        if not m:
            if cur is not None:
                cur["raw"] += " " + take_marks() + line
            continue
        tag, rest = m.group(1), m.group(2)
        if tag == "id":
            book = osis.get(rest.split()[0])
        elif tag == "c":
            chapter = int(rest.split()[0])
            cur = None
            in_verses = False
            marks.clear()
        elif tag in ("s1", "s", "s2", "ms", "ms1", "mr", "sr", "r", "d", "sp", "qa"):
            if tag in ("s1", "s", "s2", "ms", "ms1"):
                t = clean(rest)
                marks.clear()
                if t:
                    head({
                        "kind": "heading", "style": tag, "ref": f"{book}.{chapter}",
                        "chapter": chapter, "verse": 0, "content": t, "usfm": line,
                    })
            elif tag == "d":
                cur = {
                    "kind": "superscription", "style": "d", "ref": f"{book}.{chapter}.0",
                    "key_ref": None, "chapter": chapter, "verse": 0, "raw": rest,
                }
                passages.append(cur)
                marks.clear()
            else:
                t = clean(re.sub(r"\|[^\\|]*?(?=\\[a-z]+[0-9]?\*)", "", rest))
                if t:
                    head({
                        "kind": "heading", "style": tag, "ref": f"{book}.{chapter}",
                        "chapter": chapter, "verse": 0, "content": t, "usfm": line,
                        "original": line, "house_rules": ["usfm-apparatus-kept"],
                    })
        elif tag == "v":
            in_verses = True
            vm = re.match(r"(\d+)(?:[-–](\d+))?([a-z]?)\s*(.*)", rest)
            if not vm:
                continue
            v1, v2, letter, txt = int(vm.group(1)), vm.group(2), vm.group(3), vm.group(4)
            ref = f"{book}.{chapter}.{v1}{letter}" + (f"-{book}.{chapter}.{v2}" if v2 else "")
            cur = {
                "kind": "verse", "style": style, "ref": ref,
                "key_ref": None if letter else f"{book}.{chapter}.{v1}",
                "key_end": None if letter else f"{book}.{chapter}.{v2 or v1}",
                "chapter": chapter, "verse": v1, "raw": take_marks() + txt,
            }
            style = None
            passages.append(cur)
        elif tag in (
            "p", "m", "pi", "pi1", "pi2", "q", "q1", "q2", "q3", "qc", "qr", "b", "nb",
            "li", "li1", "li2", "pc", "mi", "pmo", "pm", "qm1", "qm2", "pmr",
        ):
            style = tag
            marks.append(tag)
            if rest and cur is not None:
                cur["raw"] += " " + take_marks() + rest
            elif rest and cur is None and chapter > 0 and not in_verses:
                cur = {
                    "kind": "superscription", "style": tag, "ref": f"{book}.{chapter}.0",
                    "key_ref": None, "chapter": chapter, "verse": 0, "raw": rest,
                }
                passages.append(cur)
                marks.clear()
        elif tag in (
            "h", "toc1", "toc2", "toc3", "mt", "mt1", "mt2", "mt3", "ide", "rem", "imt",
            "ip", "is", "io1", "io2", "cl", "cp", "ca", "va", "periph", "usfm", "sts",
            "restore", "imt1", "imt2", "is1", "iot", "ili", "ipr", "im", "ie", "ior",
        ):
            cur = None if tag not in ("ca", "va") else cur
        else:
            if cur is not None:
                cur["raw"] += " " + take_marks() + line

    out = []
    pending = []
    for p in passages:
        if "raw" in p:
            p["content"], p["lines"] = extract_lines(clean(p.pop("raw")))
        if notes:
            p["content"], p["lines"], nmarks = strip_notes(p["content"], p.get("lines") or [])
            got = [
                ((at, *usfm_note(bodies[n][1])), (f"\\{bodies[n][0]} {bodies[n][1]}\\{bodies[n][0]}*", ["usfm-note"]))
                for at, n in nmarks
            ]
            if p["kind"] == "heading":
                pending += [((0, *n[1:]), (o, [*r, "note-of-heading"])) for n, (o, r) in got]
            elif not p["content"] and got:
                prev = next((q for q in reversed(out) if q["kind"] != "heading"), None)
                moved = [
                    ((u16len(prev["content"]) if prev else 0, *n[1:]), (o, [*r, "note-of-omitted-verse"]))
                    for n, (o, r) in got
                ]
                if prev:
                    prev.setdefault("notes", []).extend(n for n, _ in moved)
                    prev.setdefault("notes_original", []).extend(o for _, o in moved)
                else:
                    pending += moved
            else:
                got, pending = [*pending, *got], []
                p["notes"] = [n for n, _ in got]
                p["notes_original"] = [o for _, o in got]
        if p["content"]:
            out.append(p)
    return book, out


def parse_usfm(src: str, osis: Dict[str, str] = USFM_TO_OSIS, notes: bool = False):
    """Parse USFM book text into `(book_osis, passages)` with optional footnotes and `\\wj` ranges."""
    book, out = _parse_usfm_once(src, osis, notes)
    if _WJ_ANY_RE.search(src) and not _WJ_EMPTY_RE.search(src) and not any(c in src for c in _WJ_SENTINELS):
        marked_src = _WJ_BEFORE_VERSE.sub(lambda m: f"{m.group(2)}\\{m.group(1)}wj ", src)
        marked_src = _WJ_CLOSE_RE.sub(_WJ_CLOSE_CH, _WJ_OPEN_RE.sub(_WJ_OPEN_CH, marked_src))
        _, marked = _parse_usfm_once(marked_src, osis, notes)
        active, k = False, 0
        for m in marked:
            if m["kind"] == "heading":
                k += 1
                continue
            text, flags, active = _read_wj_marks(m["content"], active)
            if not text or k >= len(out):
                continue
            if text == out[k]["content"]:
                runs = _wj_runs(text, flags)
                if runs:
                    out[k]["wj"] = runs
            k += 1
    return book, out


def pericopes(passages: list) -> list:
    """Extract pericope sections opened by `s1`/`s` headings and closed by `ms`/`ms1`."""
    per, closed = [], False
    for i, p in enumerate(passages):
        if p["kind"] == "heading" and p["style"] in ("s1", "s"):
            per.append([p["content"], i, i])
            closed = False
        elif p["kind"] == "heading" and p["style"] in ("ms", "ms1"):
            closed = True
        elif per and not closed:
            per[-1][2] = i
    return [(1, t, passages[a]["ref"], a, b) for t, a, b in per]
