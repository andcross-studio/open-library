"""Verse keys for the app's Bibles: a Python port of the website's B2 mapping (decisions PM 28).

The website keys every verse of every translation in one versification, the KJV's (with the 1611 Apocrypha
as eBible.org's KJV numbers it, and the WEB's numbering for 3-4 Maccabees and Psalm 151), from exactly two
places, never from wording:

- SIL's versification files (libpalaso, MIT), applied mechanically as Paratext does: the translation's own
  `.vrs` -> the original (`org.vrs`) -> English (the inverse of `eng.vrs`). A chapter whose verse count fits
  another file rather than its own is read by that file (the Geneva's Hebrew-numbered Numbers 30, the
  Douay-Rheims's Psalms 115 and 147). A mapped reference that isn't a key verse stays unmapped.
- The hand-curated exceptions, `packages/andcross-corpus/sources/bibles-key-exceptions.json` (read here,
  never edited), where an edition's structure is known not to follow the files.

This file follows packages/andcross-corpus/src/bibles/vrs.ts and exceptions.ts line for line (same names
where it helps), so the app and the site give a verse the same key. Refs inside are USFM `BOOK c:v` strings;
OSIS only at the edge. Stdlib only.
"""
from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass, field

# B2's book table (packages/andcross-corpus/src/bibles/books.ts): USFM -> OSIS, and the composite source
# books whose every verse maps elsewhere. `ADE` is B2's own code for the KJV's "Rest of Esther" (10:4-16:24).
USFM_OSIS = dict(x.split(":") for x in """GEN:Gen EXO:Exod LEV:Lev NUM:Num DEU:Deut JOS:Josh JDG:Judg RUT:Ruth
1SA:1Sam 2SA:2Sam 1KI:1Kgs 2KI:2Kgs 1CH:1Chr 2CH:2Chr EZR:Ezra NEH:Neh EST:Esth JOB:Job PSA:Ps PRO:Prov
ECC:Eccl SNG:Song ISA:Isa JER:Jer LAM:Lam EZK:Ezek DAN:Dan HOS:Hos JOL:Joel AMO:Amos OBA:Obad JON:Jonah
MIC:Mic NAM:Nah HAB:Hab ZEP:Zeph HAG:Hag ZEC:Zech MAL:Mal 1ES:1Esd 2ES:2Esd TOB:Tob JDT:Jdt ADE:AddEsth
WIS:Wis SIR:Sir BAR:Bar LJE:EpJer S3Y:PrAzar SUS:Sus BEL:Bel MAN:PrMan 1MA:1Macc 2MA:2Macc 3MA:3Macc
4MA:4Macc PS2:AddPs ESG:EsthGr DAG:DanGr MAT:Matt MRK:Mark LUK:Luke JHN:John ACT:Acts ROM:Rom 1CO:1Cor
2CO:2Cor GAL:Gal EPH:Eph PHP:Phil COL:Col 1TH:1Thess 2TH:2Thess 1TI:1Tim 2TI:2Tim TIT:Titus PHM:Phlm
HEB:Heb JAS:Jas 1PE:1Pet 2PE:2Pet 1JN:1John 2JN:2John 3JN:3John JUD:Jude REV:Rev""".split())
OSIS_USFM = {o: u for u, o in USFM_OSIS.items()}
COMPOSITE = {"ESG", "DAG", "LJE"}
APOCRYPHA = {"1ES", "2ES", "TOB", "JDT", "ADE", "WIS", "SIR", "BAR", "LJE", "S3Y", "SUS", "BEL", "MAN", "1MA", "2MA",
             "3MA", "4MA", "PS2", "ESG", "DAG"}

# The app's translation ids -> B2's, for the exceptions file. A WEB edition shares the WEB's structure.
B2_ID = {"kjv": "kjv", "asv": "asv", "web": "web", "webbe": "web", "webcl": "web", "webc": "web", "ylt": "ylt",
         "dby": "darby", "dra": "drb", "brenton": "brenton", "gnv": "gnv", "bsb": "bsb"}


@dataclass(frozen=True)
class VRef:
    book: str
    chapter: int
    verse: int
    suffix: str = ""

    def key(self) -> str:
        return f"{self.book} {self.chapter}:{self.verse}{self.suffix}"

    def osis(self) -> str:
        return f"{USFM_OSIS[self.book]}.{self.chapter}.{self.verse}{self.suffix}"


_REF = re.compile(r"^([A-Z0-9]{3}) (\d+):(\d+)([a-z]?)(?:-(\d+)([a-z]?))?$")


def _side(s: str):
    m = _REF.match(s.strip())
    if not m:
        return None
    frm = int(m.group(3))
    to = frm if m.group(5) is None else int(m.group(5))
    if m.group(5) is not None and (m.group(4) or m.group(6)):
        return None  # a lettered range is not used by the files
    if to < frm:
        return None
    return m.group(1), int(m.group(2)), frm, to, m.group(4) or ""


@dataclass
class Versification:
    name: str
    max_verses: dict[str, list[int]] = field(default_factory=dict)
    to_original: dict[str, list[VRef]] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


def parse_vrs(name: str, text: str) -> Versification:
    v = Versification(name)
    for raw in text.splitlines():
        line = re.sub(r"#.*$", "", raw).strip()
        if not line:
            continue
        if "=" in line:
            parts = line.split("=")
            a = _side(parts[0]) if len(parts) == 2 else None
            b = _side(parts[1]) if len(parts) == 2 else None
            if a is None or b is None:
                v.skipped.append(raw.strip())
                continue
            n, m = a[3] - a[2], b[3] - b[2]
            if n != m and n != 0 and m != 0:
                v.skipped.append(raw.strip())
                continue
            for i in range(n + 1):
                src = VRef(a[0], a[1], a[2] + i, a[4]).key()
                dst = VRef(b[0], b[1], b[2] if m == 0 else b[2] + i, b[4])
                v.to_original.setdefault(src, []).append(dst)
            continue
        bm = re.match(r"^([A-Z0-9]{3}) ((?:\d+:\d+\s*)+)$", line)
        if bm:
            counts: list[int] = []
            for pair in bm.group(2).split():
                c, vv = (int(x) for x in pair.split(":"))
                while len(counts) < c:
                    counts.append(0)
                counts[c - 1] = vv
            v.max_verses[bm.group(1)] = counts
            continue
        if re.match(r"^-[A-Z0-9]{3} \d+:\d+", line):
            continue
        v.skipped.append(raw.strip())
    return v


def invert(v: Versification) -> dict[str, list[VRef]]:
    out: dict[str, list[VRef]] = {}
    for src, dsts in v.to_original.items():
        m = _REF.match(src)
        frm = VRef(m.group(1), int(m.group(2)), int(m.group(3)), m.group(4) or "")
        for d in dsts:
            out.setdefault(d.key(), []).append(frm)
    return out


class KeyVerses:
    """Every verse the KJV has (superscriptions as verse 0), plus the WEB's for books the KJV lacks."""

    def __init__(self, refs):
        self.verses: set[str] = set()
        self.books: set[str] = set()
        for r in refs:
            if r.suffix or r.book in COMPOSITE:
                continue
            self.verses.add(r.key())
            self.books.add(r.book)

    def has_book(self, book: str) -> bool:
        return book in self.books

    def has(self, r: VRef) -> bool:
        return not r.suffix and r.key() in self.verses


@dataclass(frozen=True)
class KeyMapping:
    key: VRef | None
    key_book: str
    basis: str  # identity | versification | unmapped
    note: str | None = None


class Mapper:
    """vrs.ts makeMapper: the translation's own versification, with the others as chapter alternatives."""

    def __init__(self, own: Versification, alternatives: list[Versification], key: KeyVerses):
        self.own, self.alts, self.keyset = own, alternatives, key
        eng = next((v for v in alternatives if v.name == "eng"), own)
        self.eng_from_original = invert(eng)

    def _choose(self, book: str, chapter: int, chapter_max: int | None) -> Versification:
        if chapter_max is None:
            return self.own
        own_counts = self.own.max_verses.get(book)
        if own_counts and len(own_counts) >= chapter and own_counts[chapter - 1] == chapter_max:
            return self.own
        for v in self.alts:
            c = v.max_verses.get(book)
            if v is not self.own and c and len(c) >= chapter and c[chapter - 1] == chapter_max:
                return v
        return self.own

    def _candidates(self, r: VRef, v: Versification) -> list[VRef]:
        if v.name == "eng":
            return [r]
        own = None if v.name == "org" else v.to_original.get(r.key())
        out: list[VRef] = []
        for o in own if own is not None else [r]:
            out.extend(self.eng_from_original.get(o.key(), []))
            out.append(o)
        return out

    def map(self, native: VRef, chapter_max: int | None) -> KeyMapping:
        v = self._choose(native.book, native.chapter, chapter_max)
        cands = self._candidates(native, v)
        for c in cands:
            if self.keyset.has(c):
                same = (c.book, c.chapter, c.verse) == (native.book, native.chapter, native.verse) and not native.suffix
                note = None if v is self.own else f"this chapter is numbered as {v.name}.vrs has it, not {self.own.name}.vrs"
                return KeyMapping(c, c.book, "identity" if same else "versification", note)
        book = next((c.book for c in cands if self.keyset.has_book(c.book)), native.book)
        note = ("lettered verse (a Septuagint addition)" if native.suffix else
                "a superscription the KJV doesn't print" if native.verse == 0 else "no such verse in the key")
        return KeyMapping(None, book, "unmapped", note)


# ---------------------------------------------------------------- exceptions (exceptions.ts)

_SOURCE = re.compile(r"^([1-4]?[A-Za-z]+)(?:\.(\*lettered|\*titled|(\d+)(?:\.(\d+)([a-z]?)(?:-(\d+))?)?))?$")
_KEY = re.compile(r"^([1-4]?[A-Za-z]+)\.(\d+)\.(\d+)(?:-(?:(\d+)\.)?(\d+))?$")
TITLED_KEY = "Ps.*.0-1"


def parse_key(key: str):
    m = _KEY.match(key)
    if not m:
        return None
    book, c, v = m.group(1), int(m.group(2)), int(m.group(3))
    if m.group(5) is None:
        return f"{book}.{c}.{v}", f"{book}.{c}.{v}", book, 1
    ec = c if m.group(4) is None else int(m.group(4))
    ev = int(m.group(5))
    if ec != c:
        return f"{book}.{c}.{v}", f"{book}.{ec}.{ev}", book, float("nan")
    if ev <= v:
        return None
    return f"{book}.{c}.{v}", f"{book}.{c}.{ev}", book, ev - v + 1


@dataclass(frozen=True)
class ExceptionHit:
    key: str | None
    key_end: str | None
    book: str  # OSIS key book
    reason: str
    split: bool
    index: int


class Exceptions:
    def __init__(self, entries: list[dict], titled: set[int]):
        self.titled = titled
        self.by_tr: dict[str, list[dict]] = {}
        for index, e in enumerate(entries):
            m = _SOURCE.match(e["source"])
            if not m:
                raise ValueError(f"{e['translation']} {e['source']}: malformed source")
            p = {"index": index, "e": e, "book": m.group(1)}
            if m.group(2) is None:
                p["precision"] = 0
            elif m.group(2) == "*titled":
                p.update(titled=True, precision=2)
            elif m.group(2) == "*lettered":
                p.update(lettered=True, precision=2)
            elif m.group(4) is None:
                p.update(chapter=int(m.group(3)), precision=1)
            else:
                p.update(chapter=int(m.group(3)), frm=int(m.group(4)),
                         to=int(m.group(6)) if m.group(6) else int(m.group(4)),
                         suffix=m.group(5) or "", precision=3 if m.group(6) else 4)
            self.by_tr.setdefault(e["translation"], []).append(p)

    def lookup(self, translation: str, book: str, chapter: int, verse: int, suffix: str) -> ExceptionHit | None:
        best = None
        for p in self.by_tr.get(translation, []):
            if p["book"] != book:
                continue
            if p.get("lettered") and not suffix:
                continue
            if p.get("titled") and (verse != 1 or suffix or chapter not in self.titled):
                continue
            if "chapter" in p and p["chapter"] != chapter:
                continue
            if "frm" in p:
                if p["precision"] == 4 and (verse != p["frm"] or suffix != p["suffix"]):
                    continue
                if p["precision"] == 3 and (suffix or verse < p["frm"] or verse > p["to"]):
                    continue
            if best is not None and p["precision"] == best["precision"]:
                raise ValueError(f"{translation} {p['e']['source']} overlaps {best['e']['source']} at {book}.{chapter}.{verse}{suffix}")
            if best is None or p["precision"] > best["precision"]:
                best = p
        if best is None:
            return None
        e = best["e"]
        range_source = "frm" in best and best["to"] > best["frm"]
        if e["key"] is None:
            return ExceptionHit(None, None, e["book"], e["reason"], False, best["index"])
        if best.get("titled"):
            return ExceptionHit(f"Ps.{chapter}.0", f"Ps.{chapter}.1", "Ps", e["reason"], bool(e.get("split")), best["index"])
        first, last, kbook, count = parse_key(e["key"])
        split = bool(e.get("split")) or (range_source and count == 1)
        if range_source and count > 1:
            kb, kc, kv = first.split(".")
            return ExceptionHit(f"{kb}.{kc}.{int(kv) + (verse - best['frm'])}", None, kbook, e["reason"], split, best["index"])
        if "frm" not in best and count > 1 and not best.get("lettered"):
            kb, kc, kv = first.split(".")
            return ExceptionHit(f"{kb}.{kc}.{int(kv) + (verse - 1)}", None, kbook, e["reason"], split, best["index"])
        return ExceptionHit(first, None if count == 1 else last, kbook, e["reason"], split, best["index"])


# ---------------------------------------------------------------- the per-translation keying

@dataclass(frozen=True)
class Keyed:
    key: str | None        # OSIS key ref (KJV versification), or None = linked at book level only
    key_end: str | None    # a verse that combines several of the KJV's
    key_book: str          # OSIS
    corpus: str            # scripture | apocrypha: the verse's own book (the exception's where one applies)
    basis: str             # identity | versification | rule | unmapped
    note: str | None


class Keyer:
    """Builds the key from the KJV (and WEB) as parsed, then keys any translation's verses."""

    def __init__(self, vrs_dir: pathlib.Path, exceptions_path: pathlib.Path, key_refs: list[VRef]):
        self.vrs = {n: parse_vrs(n, (vrs_dir / f"{n}.vrs").read_text(encoding="utf-8")) for n in ("org", "eng", "lxx", "vul")}
        self.key = KeyVerses(key_refs)
        titled = {r.chapter for r in key_refs if r.book == "PSA" and r.verse == 0}
        self.exceptions = Exceptions(json.loads(exceptions_path.read_text(encoding="utf-8"))["exceptions"], titled)
        self.used: set[int] = set()

    def mapper(self, own: str) -> Mapper:
        return Mapper(self.vrs[own], [self.vrs[n] for n in ("org", "eng", "lxx", "vul")], self.key)

    def key_verse(self, mapper: Mapper, translation: str, usfm_book: str, native: VRef, chapter_max: int | None,
                  empty: bool = False) -> Keyed:
        osis_book = USFM_OSIS[usfm_book]
        hit = self.exceptions.lookup(B2_ID.get(translation, translation), osis_book, native.chapter, native.verse, native.suffix)
        if hit is not None:
            self.used.add(hit.index)
            kb = OSIS_USFM.get(hit.book)
            if kb is None or kb in COMPOSITE:
                raise ValueError(f"{translation} {native.osis()}: exception book {hit.book} is not a key book")
            k = Keyed(hit.key, hit.key_end, hit.book, "apocrypha" if kb in APOCRYPHA else "scripture",
                      "unmapped" if hit.key is None else "rule", f"exception: {hit.reason}")
        elif usfm_book == "LJE" and self.key.has(VRef("BAR", 6, native.verse)):
            # The Letter of Jeremiah printed as its own book: the key prints it as Baruch 6, verse for verse
            # (the KJV's own structure, B2's books.ts). B2's exceptions cover the editions that shift it.
            k = Keyed(f"Bar.6.{native.verse}", None, "Bar", "apocrypha", "rule", "the Letter of Jeremiah is Baruch 6 in the key")
        elif usfm_book in COMPOSITE:
            # B2 makes this an error; here a composite verse with no exception (an edition B2 doesn't key)
            # stays at book level, in its own book, so it is never guessed.
            k = Keyed(None, None, osis_book, "apocrypha", "unmapped", "composite book with no exception")
        else:
            m = mapper.map(native, chapter_max)
            kb = m.key_book if m.key_book in USFM_OSIS else usfm_book
            k = Keyed(m.key.osis() if m.key else None, None, USFM_OSIS[kb],
                      "apocrypha" if usfm_book in APOCRYPHA else "scripture", m.basis, m.note)
        if empty:  # a verse printed empty holds no text to key (the WEB's Romans 16:25)
            k = Keyed(None, None, k.key_book, k.corpus, "unmapped", "printed empty in this edition")
        return k
