#!/usr/bin/env python3
"""STEPBible's TVTMS, read for the verse hub: the Expanded section's verse-by-verse mappings and the Condensed section's
tests (pipelines/crossrefs/versification/hub_points.py).

TVTMS ("Translators Versification Traditions with Methodology for Standardisation", Tyndale House Cambridge and
STEPBible.org, CC BY 4.0, STEPBible.github.io/STEPBible-Data) maps a Bible's own verse numbers onto its "Standard"
versification (the KJV's, with Psalm titles as their own unit). The file itself is never committed: it is read from a
local copy, pinned by sha256 (upstream STEPBible-Data pin, STEPBible-Data 5de0a47f).

Expanded rows: SourceType, SourceRef, StandardRef, Action, NoteMarker, notes…, Tests. A Bible follows a row when
every test of the row is true for it; for each SourceRef the first such row (in file order) gives its Standard place.
Tests (the file's own definitions, "FIELD DESCRIPTIONS"):
  Ref=Exist / Ref=NotExist   the verse has text / has none
  Ref.N=Exist / NotExist     the verse has subverse N (letter N: a=1); .0 is the verse itself
  Ref=Last                   the chapter's last verse is Ref
  Psa.N:TextBeforeV1=Exist   the psalm has a title before v.1
  A>B, A<B, A*2<B, A+B>C+D   word counts (with leeway in the source's design; compared plainly here)
A test this module cannot decide (word counts of a Bible whose text it doesn't have) is None, and a row with an
undecided test never matches.

Standard library only, Python 3.9.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

SHA256 = "c42cdfec1ae82d3e0c7e2f6a89d73bbed28ede4cf3fe18d5582626881e8d5c78"
COMMIT = "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"
FILENAME = ("TVTMS - Translators Versification Traditions with Methodology for Standardisation for "
            "Eng+Heb+Lat+Grk+Others - STEPBible.org CC BY.txt")
CREDIT = ("Verse mapping: TVTMS, Tyndale House Cambridge and STEPBible.org (www.STEPBible.org), CC BY 4.0, "
          "STEPBible.github.io/STEPBible-Data")


class TvtmsError(Exception):
    pass


# STEPBible's book codes -> OSIS (as the corpus's verse key, corpus builder).
# Est / Esg (Esther, the Greek with its additions numbered 10:4-16:24) and Ade (the additions alone) are split onto
# the key's Esth (1:1-10:3) and AddEsth (10:4-16:24) by std_book(); Lje (the Letter of Jeremiah) is Baruch 6 in the
# Standard; 4Es (the Latin 4 Ezra) has no hub book.
STEP_OSIS = {
    "Gen": "Gen", "Exo": "Exod", "Lev": "Lev", "Num": "Num", "Deu": "Deut", "Jos": "Josh", "Jdg": "Judg",
    "Rut": "Ruth", "1Sa": "1Sam", "2Sa": "2Sam", "1Ki": "1Kgs", "2Ki": "2Kgs", "1Ch": "1Chr", "2Ch": "2Chr",
    "Ezr": "Ezra", "Neh": "Neh", "Est": "Esth", "Job": "Job", "Psa": "Ps", "Pro": "Prov", "Ecc": "Eccl",
    "Sng": "Song", "Isa": "Isa", "Jer": "Jer", "Lam": "Lam", "Ezk": "Ezek", "Dan": "Dan", "Hos": "Hos",
    "Jol": "Joel", "Amo": "Amos", "Oba": "Obad", "Jon": "Jonah", "Mic": "Mic", "Nam": "Nah", "Hab": "Hab",
    "Zep": "Zeph", "Hag": "Hag", "Zec": "Zech", "Mal": "Mal", "Mat": "Matt", "Mrk": "Mark", "Luk": "Luke",
    "Jhn": "John", "Act": "Acts", "Rom": "Rom", "1Co": "1Cor", "2Co": "2Cor", "Gal": "Gal", "Eph": "Eph",
    "Php": "Phil", "Col": "Col", "1Th": "1Thess", "2Th": "2Thess", "1Ti": "1Tim", "2Ti": "2Tim", "Tit": "Titus",
    "Phm": "Phlm", "Heb": "Heb", "Jas": "Jas", "1Pe": "1Pet", "2Pe": "2Pet", "1Jn": "1John", "2Jn": "2John",
    "3Jn": "3John", "Jud": "Jude", "Rev": "Rev",
    "Tob": "Tob", "Jdt": "Jdt", "Esg": "Esth", "Ade": "AddEsth", "Wis": "Wis", "Sir": "Sir", "Bar": "Bar",
    "Lje": "EpJer", "S3Y": "PrAzar", "Sus": "Sus", "Bel": "Bel", "1Ma": "1Macc", "2Ma": "2Macc", "3Ma": "3Macc",
    "4Ma": "4Macc", "1Es": "1Esd", "2Es": "2Esd", "Man": "PrMan", "Ps2": "AddPs", "Oda": "Odes",
}
OSIS_STEP = {o: s for s, o in STEP_OSIS.items() if s not in ("Esg",)}
_CODE_CI = {k.lower(): k for k in STEP_OSIS}
_CODE_CI["4es"] = "4Es"

LETTERS = "abcdefghijklmnopqrstuvwxyz"


def letter_index(s: str) -> int:
    """a=1 … z=26, aa=27 …; digits are the number itself (`!0`, `.2`)."""
    if s.isdigit():
        return int(s)
    n = 0
    for ch in s:
        n = n * 26 + LETTERS.index(ch) + 1
    return n


def index_letter(n: int) -> str:
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = LETTERS[r] + out
    return out


def code_of(raw: str) -> str:
    c = _CODE_CI.get(raw.lower())
    if c is None:
        raise TvtmsError("unknown TVTMS book code %r" % raw)
    return c


# A source or standard reference: (code, chapter, verse, sub). chapter is a str (Esther's additions use A-F);
# verse 0 is a psalm's Title; sub None = the verse, else the subverse index (!a = 1, !0 = 0).
Ref = Tuple[str, str, int, Optional[int]]
_REF = re.compile(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.([0-9A-F]+):(Title|\d+)(?:([!.])([a-z]+|\d+)(\d*))?$")


def parse_ref_piece(s: str) -> Tuple[Ref, Optional[int]]:
    """A source reference and its piece: `1Ki.2:46!e1` is piece 1 of subverse e (a subverse holding several
    Standard verses, one row per piece)."""
    m = _REF.match(s.strip())
    if not m:
        raise TvtmsError("not a TVTMS reference: %r" % s)
    code, ch, v, _, sub, piece = m.groups()
    ref = (code_of(code), ch, 0 if v == "Title" else int(v), (letter_index(sub) if sub is not None else None))
    return ref, (int(piece) if piece else None)


def parse_ref(s: str) -> Ref:
    ref, piece = parse_ref_piece(s)
    if piece is not None:
        raise TvtmsError("a reference with a piece: %r" % s)
    return ref


def fmt_ref(r: Ref) -> str:
    code, ch, v, sub = r
    s = "%s.%s:%s" % (code, ch, "Title" if v == 0 else v)
    if sub is not None:
        s += "!" + (index_letter(sub) if sub else "0")
    return s


def expand_std(spec: str) -> List[Ref]:
    """A StandardRef cell -> its references, in order: `Gen.2:25`, `Gen.2:25-3:1`, `Gen.5:32; 6:1`,
    `1Ki.2:35; 4:29-30; 9:10,15`, `1Ki.2:35*a-n` (the verse and its subverses: the verse alone here)."""
    spec = spec.strip().replace(": ", "; ")
    m = re.match(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.(.*)$", spec)
    if not m:
        raise TvtmsError("not a StandardRef: %r" % spec)
    code = code_of(m.group(1))
    out: List[Ref] = []
    cur_ch: Optional[str] = None
    for piece in re.split(r"\s*;\s*", m.group(2)):
        bm = re.match(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.(.*)$", piece)
        if bm:  # another book (`Est.1:1; Est.11:2-12`)
            code, piece = code_of(bm.group(1)), bm.group(2)
        for part in re.split(r"\s*,\s*", piece):
            part = part.strip()
            if not part:
                continue
            part = re.sub(r"\*[a-z]-[a-z]+$", "", part)  # 1Ki.2:35*a-n: the LongVerse's own verse
            lm = re.fullmatch(r"(?:([0-9A-F]+):)?(\d+)([a-z])-([a-z])", part)
            if lm:  # 4:37a-c: the verse's Standard subverses a-c
                ch = lm.group(1) or cur_ch
                if ch is None:
                    raise TvtmsError("StandardRef %r: no chapter" % spec)
                cur_ch = ch
                v = int(lm.group(2))
                out += [(code, ch, v, s) for s in range(letter_index(lm.group(3)), letter_index(lm.group(4)) + 1)]
                continue
            pm = re.fullmatch(r"(?:([0-9A-F]+):)?(Title|\d+)(?:!([a-z]+|\d+))?(?:-(?:([0-9A-F]+):)?(\d+))?", part)
            if not pm:
                raise TvtmsError("StandardRef piece %r in %r" % (part, spec))
            ch = pm.group(1) or cur_ch
            if ch is None:
                raise TvtmsError("StandardRef %r: no chapter" % spec)
            cur_ch = ch
            v1 = 0 if pm.group(2) == "Title" else int(pm.group(2))
            sub = letter_index(pm.group(3)) if pm.group(3) is not None else None
            if pm.group(5) is None:
                out.append((code, ch, v1, sub))
                continue
            ch2, v2 = pm.group(4) or ch, int(pm.group(5))
            if ch2 == ch:
                out += [(code, ch, v, None) for v in range(v1, v2 + 1)]
            else:  # a range across chapters: needs the chapter lengths; the caller expands it
                out.append((code, ch, v1, None))
                out.append((code, "~", 0, None))  # marker: "through"
                out.append((code, ch2, v2, None))
                cur_ch = ch2
    return out


# --------------------------------------------------------------------------------------------- tests


class Inventory:
    """What a test needs to know of a Bible, in TVTMS's terms: which verses (and subverses) have text, the last verse
    of each chapter, which psalms have a title before v.1, and (when the text is at hand) each verse's word count."""

    def __init__(self) -> None:
        self.verses: Dict[Tuple[str, str, int], Set[int]] = {}   # (code, ch, v) -> subverse indexes present (0 = the verse)
        self.words: Dict[Tuple[str, str, int, int], int] = {}
        self.last: Dict[Tuple[str, str], int] = {}
        self.titled: Set[Tuple[str, str]] = set()
        self.has_words = False

    def add(self, code: str, ch: str, v: int, sub: int = 0, words: Optional[int] = None) -> None:
        if v == 0:
            self.titled.add((code, ch))
            return
        self.verses.setdefault((code, ch, v), set()).add(sub)
        if sub == 0 or (code, ch) not in self.last or v > self.last[(code, ch)]:
            self.last[(code, ch)] = max(v, self.last.get((code, ch), 0))
        if words is not None:
            self.words[(code, ch, v, sub)] = words
            self.has_words = True

    def exists(self, code: str, ch: str, v: int, sub: Optional[int]) -> bool:
        subs = self.verses.get((code, ch, v))
        if subs is None:
            return False
        if sub is None or sub == 0:
            return True
        return sub in subs

    def count(self, code: str, ch: str, v: int, sub: Optional[int]) -> Optional[int]:
        """A verse's words: the verse with all its subverses, or one subverse (.0: the verse's own part)."""
        if not self.has_words:
            return None
        subs = self.verses.get((code, ch, v))
        if subs is None:
            return 0
        if sub is None:
            return sum(self.words.get((code, ch, v, s), 0) for s in subs)
        return self.words.get((code, ch, v, sub), 0)


_TEST = re.compile(r"^(.+?)(=|<|>)(.+)$")


def _operand(s: str, inv: Inventory) -> Optional[float]:
    """`Gen.6:1`, `Gen.6:1.0`, `Gen.6:1*2`, `A+B` -> a word count."""
    total = 0.0
    for term in s.split("+"):
        term = term.strip()
        mul = 1.0
        mm = re.match(r"^(.*)\*(\d+)$", term)
        if mm:
            term, mul = mm.group(1), float(mm.group(2))
        code, ch, v, sub = _test_ref(term)
        n = inv.count(code, ch, v, sub)
        if n is None:
            return None
        total += n * mul
    return total


def _test_ref(s: str) -> Ref:
    m = re.match(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.([0-9A-F]+):(\d+)(?:\.(\d+))?$", s.strip())
    if not m:
        raise TvtmsError("test reference %r" % s)
    return code_of(m.group(1)), m.group(2), int(m.group(3)), (int(m.group(4)) if m.group(4) is not None else None)


def evaluate(test: str, inv: Inventory) -> Optional[bool]:
    test = test.strip()
    if not test:
        return True
    m = re.match(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.(\d+):TextBeforeV1=(Exist|NotExist)$", test)
    if m:
        has = (code_of(m.group(1)), m.group(2)) in inv.titled
        return has if m.group(3) == "Exist" else not has
    m = _TEST.match(test)
    if not m:
        raise TvtmsError("test %r" % test)
    left, op, right = m.groups()
    if op == "=":
        code, ch, v, sub = _test_ref(left)
        if right == "Exist":
            return inv.exists(code, ch, v, sub)
        if right == "NotExist":
            # The file's parenthesis ("and there IS text in the previous verse") is about empty verses; its own tests
            # use NotExist past a chapter's end (Psa.9:30=NotExist tells the Hebrew/English Ps 9 from the Greek's),
            # so here it is plainly "has no verse".
            return not inv.exists(code, ch, v, sub)
        if right == "Last":
            return inv.last.get((code, ch)) == v
        raise TvtmsError("test %r" % test)
    a, b = _operand(left, inv), _operand(right, inv)
    if a is None or b is None:
        return None
    return a > b if op == ">" else a < b


def parse_tests(cell: str, book: Optional[str] = None) -> List[str]:
    """The `&`-joined tests; a test that leaves its book out (`33:31=Exist`) takes the book of the test before it,
    or the row's own book."""
    out: List[str] = []
    for t in (x.strip() for x in cell.split("&")):
        if not t:
            continue
        m = re.match(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.", t)
        if m:
            book = m.group(1)
        elif book and re.match(r"^\d+:", t):
            t = book + "." + t
        out.append(t)
    return out


def all_true(tests: Sequence[str], inv: Inventory, memo: Dict[str, Optional[bool]]) -> Optional[bool]:
    """True when every test holds, False when one fails, None when none fails but one is undecided."""
    undecided = False
    for t in tests:
        if t not in memo:
            memo[t] = evaluate(t, inv)
        r = memo[t]
        if r is False:
            return False
        if r is None:
            undecided = True
    return None if undecided else True


# --------------------------------------------------------------------------------------------- the file


class Row:
    __slots__ = ("line", "stype", "src", "piece", "src_range", "std", "action", "tests")

    def __init__(self, line: int, stype: str, src: Optional[Ref], piece: Optional[int], src_range: bool,
                 std: List[Ref], action: str, tests: List[str]):
        self.line, self.stype, self.src, self.piece, self.src_range = line, stype, src, piece, src_range
        self.std, self.action, self.tests = std, action, tests

    @property
    def summary(self) -> bool:
        """A Concatenation row summarises the rows of its verse's parts (or names a range of source verses)."""
        return self.action.startswith("Concatenation") or self.src_range


class Section:
    """One Condensed record: its title, its columns (traditions) and each column's tests."""
    __slots__ = ("line", "title", "columns", "tests")

    def __init__(self, line: int, title: str, columns: List[str], tests: List[List[str]]):
        self.line, self.title, self.columns, self.tests = line, title, columns, tests


class Tvtms:
    def __init__(self, path: Path, check_sha: bool = True):
        data = path.read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        if check_sha and self.sha256 != SHA256:
            raise TvtmsError("%s: sha256 %s, pinned %s" % (path, self.sha256, SHA256))
        lines = data.decode("utf-8-sig").splitlines()
        self.rows = list(self._expanded(lines))
        self.sections = list(self._condensed(lines))
        self.by_src: Dict[Ref, List[Row]] = {}
        for r in self.rows:
            if r.src is not None and not r.src_range:
                self.by_src.setdefault(r.src, []).append(r)
        # Standard subverses: a source subverse the Standard keeps as its own (Greek2 Jos.24:33!a, !b)
        self.std_subverses: Set[Ref] = {r.src for r in self.rows if r.src is not None and r.src[3] not in (None, 0)
                                        and r.std == [r.src] and r.action.startswith("Keep")}
        self.titles: Set[Tuple[str, str]] = {(r.std[0][0], r.std[0][1]) for r in self.rows
                                             if r.action.startswith("Psalm title")}

    @staticmethod
    def _span(lines: List[str], name: str) -> Tuple[int, int]:
        try:
            s = next(i for i, l in enumerate(lines) if l.startswith("#DataStart(%s)" % name))
            e = next(i for i, l in enumerate(lines) if l.startswith("#DataEnd(%s)" % name))
        except StopIteration:
            raise TvtmsError("no %s section" % name)
        return s, e

    def _expanded(self, lines: List[str]) -> Iterable[Row]:
        s, e = self._span(lines, "Expanded")
        for i in range(s + 1, e):
            f = lines[i].split("\t")
            if len(f) < 9 or not f[1].strip() or f[0] == "SourceType":
                continue
            stype, src_s, std_s, action, tests = f[0].strip(), f[1].strip(), f[2].strip(), f[3].strip(), f[8]
            src_range = bool(re.search(r"\d-\d|;", src_s))
            src, piece = parse_ref_piece(re.split(r"[-;]", src_s)[0] if src_range else src_s)
            yield Row(i + 1, stype, src, piece, src_range, expand_std(std_s), action, parse_tests(tests, src[0]))

    def _condensed(self, lines: List[str]) -> Iterable[Section]:
        s, e = self._span(lines, "Condensed")
        cur: Optional[Section] = None
        for i in range(s + 1, e):
            f = lines[i].split("\t")
            head = f[0].strip()
            if head.startswith("$") and not head.startswith("$Section"):
                cols = [c.strip() for c in f[1:] if c.strip()]
                cur = Section(i + 1, head[1:], cols, [[] for _ in cols])
                yield cur
            elif cur is not None and head.startswith("TEST"):
                for j, c in enumerate(f[1:1 + len(cur.columns)]):
                    cur.tests[j] += parse_tests(c)


def section_traditions(tv: Tvtms, inv: Inventory) -> List[Tuple[Section, List[str], bool]]:
    """For each Condensed section whose books the Bible has: the columns (traditions) whose tests all hold, and
    whether any test was undecided. Report only; the mapping reads the Expanded rows."""
    out = []
    memo: Dict[str, Optional[bool]] = {}
    books = {k[0] for k in inv.verses} | {k[0] for k in inv.titled}
    for sec in tv.sections:
        m = re.match(r"^([1-4]?[A-Za-z][A-Za-z0-9]{1,2})\.", sec.title)
        if not m or code_of(m.group(1)) not in books:
            continue
        hits, undecided = [], False
        for col, tests in zip(sec.columns, sec.tests):
            try:
                r = all_true(tests, inv, memo)
            except TvtmsError:
                r = None
            if r is None:
                undecided = True
            elif r:
                hits.append(col)
        out.append((sec, hits, undecided))
    return out
