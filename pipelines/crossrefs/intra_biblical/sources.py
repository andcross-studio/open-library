"""Readers for the pinned inputs (sources.json): the canon table, TSK, OpenBible.info, STEPBible's
TAHOT (Hebrew OT) and TAGNT (Greek NT), Brenton's Greek Septuagint, and the English of the app's
content pack. Everything is keyed by verse key `vk = book * 1_000_000 + chapter * 1_000 + verse` in
the KJV versification (the pack's PM 26 keyRef), and named in OSIS (`Matt.2.15`).

Standard library only (decisions: no new dependencies), run with `python3 -I`.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import struct
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------------------------
# The canon: 66 books in the Protestant order, OSIS, USFM, TSK and STEPBible codes, KJV verses
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Book:
    n: int
    osis: str
    usfm: str
    tsk: str
    step: str
    verses: tuple[int, ...]  # KJV verses per chapter

    @property
    def nt(self) -> bool:
        return self.n >= 40


def load_canon() -> list[Book]:
    rows = json.loads((HERE / "data" / "canon.json").read_text())
    return [Book(r["n"], r["osis"], r["usfm"], r["tsk"], r["step"], tuple(r["verses"])) for r in rows]


CANON = load_canon()
BY_OSIS = {b.osis: b for b in CANON}
BY_N = {b.n: b for b in CANON}
BY_TSK = {b.tsk: b for b in CANON}
BY_STEP = {b.step: b for b in CANON}
BY_USFM = {b.usfm: b for b in CANON}


def vk(book: int, chapter: int, verse: int) -> int:
    return book * 1_000_000 + chapter * 1_000 + verse


def split_vk(k: int) -> tuple[int, int, int]:
    return k // 1_000_000, (k // 1_000) % 1_000, k % 1_000


def is_valid(k: int) -> bool:
    b, c, v = split_vk(k)
    book = BY_N.get(b)
    return book is not None and 1 <= c <= len(book.verses) and 1 <= v <= book.verses[c - 1]


def osis(k: int) -> str:
    b, c, v = split_vk(k)
    return f"{BY_N[b].osis}.{c}.{v}"


def osis_range(a: int, b: int) -> str:
    return osis(a) if a == b else f"{osis(a)}-{osis(b)}"


_OSIS_VERSE = re.compile(r"^([1-3]?[A-Za-z]+)\.([0-9]+)\.([0-9]+)$")


def parse_osis(s: str) -> int | None:
    """`Matt.2.15` → its verse key; None for anything else (a chapter, an unknown book)."""
    m = _OSIS_VERSE.match(s)
    if not m or m.group(1) not in BY_OSIS:
        return None
    k = vk(BY_OSIS[m.group(1)].n, int(m.group(2)), int(m.group(3)))
    return k if is_valid(k) else None


def parse_osis_range(s: str) -> tuple[int, int] | None:
    """`Isa.40.3-Isa.40.5` or `Isa.40.3` → (first, last) verse keys."""
    parts = s.split("-")
    if len(parts) == 1:
        k = parse_osis(parts[0])
        return (k, k) if k else None
    if len(parts) == 2:
        a, b = parse_osis(parts[0]), parse_osis(parts[1])
        if a and b and a <= b:
            return a, b
    return None


def verses_between(a: int, b: int, limit: int = 40) -> list[int]:
    """Every verse key from a to b inclusive, in order, across chapter ends (at most `limit`)."""
    out = []
    k = a
    while k <= b and len(out) < limit:
        if is_valid(k):
            out.append(k)
            k += 1
        else:
            bk, c, _ = split_vk(k)
            book = BY_N[bk]
            if c < len(book.verses):
                k = vk(bk, c + 1, 1)
            else:
                break
    return out


# ---------------------------------------------------------------------------------------------
# Treasury of Scripture Knowledge (CrossWire SWORD zCom module, ThML)
# ---------------------------------------------------------------------------------------------

def _zcom(zf: zipfile.ZipFile, testament: str):
    base = "modules/comments/zcom/tsk/" + testament
    bzs, bzv, bzz = (zf.read(base + ext) for ext in (".bzs", ".bzv", ".bzz"))
    blocks = [struct.unpack_from("<III", bzs, i) for i in range(0, len(bzs), 12)]
    index = [struct.unpack_from("<IIH", bzv, i) for i in range(0, len(bzv), 10)]
    cache: dict[int, bytes] = {}

    def entry(i: int) -> str:
        b, off, size = index[i]
        if size == 0:
            return ""
        if b not in cache:
            o, c, _ = blocks[b]
            cache.clear()
            cache[b] = zlib.decompress(bzz[o:o + c])
        return cache[b][off:off + size].decode("utf-8", "replace")

    return index, entry


def tsk_entries(path: Path):
    """Yield (vk, ThML text) for every verse of TSK. The SWORD verse index for the KJV
    versification: two testament headers, then per book a header, per chapter a header, then the
    verses (so its length is 2 + books + chapters + verses, checked here)."""
    with zipfile.ZipFile(path) as zf:
        for testament, books in (("ot", [b for b in CANON if not b.nt]), ("nt", [b for b in CANON if b.nt])):
            index, entry = _zcom(zf, testament)
            expected = 2 + len(books) + sum(len(b.verses) for b in books) + sum(sum(b.verses) for b in books)
            if len(index) != expected:
                raise SystemExit(f"TSK {testament}: index has {len(index)} entries, KJV versification needs {expected}")
            i = 2
            for b in books:
                i += 1
                for c, n in enumerate(b.verses, 1):
                    i += 1
                    for v in range(1, n + 1):
                        yield vk(b.n, c, v), entry(i)
                        i += 1


_SCRIPREF = re.compile(r"<scripRef(?:\s[^>]*)?>(.*?)</scripRef>", re.S)
_TSK_BOOK = re.compile(r"^((?:[1-3])?[A-Z][a-z]+)\s+(.*)$")


@dataclass
class TskRef:
    first: int
    last: int
    keyword: str  # the KJV word or phrase of the source verse the reference hangs on


def parse_tsk_refs(text: str, here: int) -> tuple[list[TskRef], int]:
    """The references in one TSK verse entry. Book and chapter carry forward within a list ("Ps
    33:6,9; 148:5"); bare verses ("10,12") are in the source verse's chapter. Returns the refs and
    how many pieces could not be read."""
    hb, hc, _ = split_vk(here)
    out: list[TskRef] = []
    bad = 0
    keyword = ""
    pos = 0
    # the keyword before each list: "<br />without.<br /><scripRef>…"
    for m in _SCRIPREF.finditer(text):
        before = re.sub(r"<[^>]+>", "\n", text[pos:m.start()])
        lines = [x.strip() for x in before.split("\n") if x.strip()]
        if lines:
            keyword = lines[-1].rstrip(".").strip()
        pos = m.end()
        if 'passage="' in text[m.start():m.start() + 40]:
            continue  # the chapter summary's verse links, not references
        book, chapter = hb, hc
        for piece in m.group(1).split(";"):
            piece = piece.strip().rstrip(".")
            if not piece:
                continue
            bm = _TSK_BOOK.match(piece)
            if bm and bm.group(1) in BY_TSK:
                book = BY_TSK[bm.group(1)].n
                piece = bm.group(2).strip()
                chapter = None
            elif bm:
                bad += 1
                continue
            for item in piece.split(","):
                item = item.strip()
                if not item:
                    continue
                r = re.match(r"^(?:([0-9]+):)?([0-9]+)(?:-(?:([0-9]+):)?([0-9]+))?$", item)
                if not r:
                    bad += 1
                    continue
                c1 = int(r.group(1)) if r.group(1) else chapter
                if c1 is None:
                    # a chapter alone ("Ps 23"): the whole chapter is not a verse link; skip
                    bad += 1
                    continue
                v1 = int(r.group(2))
                c2 = int(r.group(3)) if r.group(3) else c1
                v2 = int(r.group(4)) if r.group(4) else v1
                chapter = c2
                a, z = vk(book, c1, v1), vk(book, c2, v2)
                if is_valid(a) and is_valid(z) and a <= z:
                    out.append(TskRef(a, z, keyword))
                else:
                    bad += 1
    return out, bad


# ---------------------------------------------------------------------------------------------
# OpenBible.info cross references
# ---------------------------------------------------------------------------------------------

def openbible_rows(path: Path):
    """Yield (from vk first, from vk last, to first, to last, votes)."""
    with zipfile.ZipFile(path) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".txt"))
        for line in io.TextIOWrapper(zf.open(name), encoding="utf-8"):
            if line.startswith("From Verse") or line.startswith("#") or not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            f, t = parse_osis_range(parts[0]), parse_osis_range(parts[1])
            if not f or not t:
                continue
            yield f[0], f[1], t[0], t[1], int(parts[2])


# ---------------------------------------------------------------------------------------------
# Greek: normalisation shared by the NT and the LXX
# ---------------------------------------------------------------------------------------------

def greek_plain(word: str) -> str:
    """Lower case, no accents or breathings, final sigma folded, letters only."""
    d = unicodedata.normalize("NFD", word.lower())
    d = "".join(ch for ch in d if unicodedata.category(ch) != "Mn")
    d = d.replace("ς", "σ")
    return "".join(ch for ch in d if "α" <= ch <= "ω")


def greek_stem(word: str) -> str:
    p = greek_plain(word)
    return p[:5]


@dataclass
class Word:
    text: str           # as printed
    key: str            # what is compared (a stem, a lemma or a Strong's number)
    alt: str = ""       # a second key (the NT lemma's stem), matched as well as `key`
    strong: str = ""    # the NT word's Strong's number (TAGNT)
    name: bool = False  # a proper noun (a person, place, people or title)


@dataclass
class Verse:
    ref: str            # its own reference (OSIS; an LXX verse in LXX numbering)
    words: list[Word] = field(default_factory=list)


_TAG_REF = re.compile(r"^([1-3]?[A-Za-z]+)\.([0-9]+)\.([0-9]+)(?:\([0-9.]+\))?#([0-9]+)=(\S+)")


def tagnt(paths: list[Path]) -> dict[int, Verse]:
    """The Greek NT from TAGNT: the words of the NA text (type N), with lemma and Strong's."""
    out: dict[int, Verse] = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            m = _TAG_REF.match(line)
            if not m or "N" not in m.group(5):
                continue
            book = BY_STEP.get(m.group(1))
            if not book:
                continue
            k = vk(book.n, int(m.group(2)), int(m.group(3)))
            cols = line.split("\t")
            surface = cols[1].split(" (")[0].strip()
            strong = cols[3].split("=")[0] if len(cols) > 3 else ""
            lemma = cols[4].split("=")[0] if len(cols) > 4 else ""
            v = out.setdefault(k, Verse(osis(k) if is_valid(k) else f"{book.osis}.{m.group(2)}.{m.group(3)}"))
            grammar = cols[3].split("=")[1] if len(cols) > 3 and "=" in cols[3] else ""
            name = bool(re.search(r"-[PLT][A-Z]?$", grammar))
            v.words.append(Word(surface, greek_stem(surface), greek_stem(lemma), strong, name))
    return out


def tahot(paths: list[Path]) -> dict[int, Verse]:
    """The Hebrew OT from TAHOT, by the English (KJV/NRSV) reference: one word per word number,
    keyed by its main Strong's number (the braces), particles (H9xxx) kept but marked."""
    out: dict[int, Verse] = {}
    seen: set[tuple[int, str]] = set()
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            m = _TAG_REF.match(line)
            if not m:
                continue
            book = BY_STEP.get(m.group(1))
            if not book:
                continue
            k = vk(book.n, int(m.group(2)), int(m.group(3)))
            if (k, m.group(4)) in seen:
                continue
            seen.add((k, m.group(4)))
            cols = line.split("\t")
            hebrew = cols[1] if len(cols) > 1 else ""
            tags = cols[4] if len(cols) > 4 else ""
            main = re.search(r"\{(H[0-9]+)[A-Z]?\}", tags)
            key = main.group(1) if main else ""
            parts = re.split(r"[/\\]", tags)
            grammar = re.split(r"[/\\]", cols[5] if len(cols) > 5 else "")
            gi = next((i for i, t in enumerate(parts) if t.startswith("{")), 0)
            g = grammar[gi] if gi < len(grammar) else ""
            name = "Np" in g or "Ng" in g  # proper nouns and gentilics (Hittites, Jebusites)
            v = out.setdefault(k, Verse(osis(k) if is_valid(k) else f"{book.osis}.{m.group(2)}.{m.group(3)}"))
            v.words.append(Word(hebrew.replace("/", ""), key, name=name))
    return out


# ---------------------------------------------------------------------------------------------
# The Septuagint (Brenton's Greek, USFM, LXX versification)
# ---------------------------------------------------------------------------------------------

# Greek books whose USFM code differs from the Hebrew canon's
LXX_USFM = {"ESG": "EST", "DAG": "DAN"}


def _usfm_verses(text: str):
    text = re.sub(r"\\f .*?\\f\*", " ", text, flags=re.S)
    text = re.sub(r"\\x .*?\\x\*", " ", text, flags=re.S)
    text = re.sub(r"\\w ([^|\\]*)\|[^\\]*\\w\*", r"\1", text)
    chapter = 0
    for line in text.splitlines():
        mc = re.match(r"^\\c\s+([0-9]+)", line)
        if mc:
            chapter = int(mc.group(1))
            continue
        mv = re.match(r"^\\v\s+([0-9]+)[a-z]?(?:-[0-9]+)?\s*(.*)$", line)
        if mv and chapter:
            yield chapter, int(mv.group(1)), mv.group(2)
        elif chapter and not line.startswith("\\c") and line.strip() and not re.match(r"^\\(id|h|toc|mt|ms|s|r|d|ide|rem)", line):
            body = re.sub(r"^\\[a-z0-9]+\s*", "", line)
            if body.strip():
                yield chapter, None, body


def lxx(path: Path, english_names: set[str] | None = None) -> dict[tuple[int, int, int], Verse]:
    """{(book, LXX chapter, LXX verse): Verse} from Brenton's Greek, or, with `english_names`, from
    Brenton's English (the same numbering), whose words are compared with the KJV and BSB to find
    which LXX verse is the cited verse's twin (versification). Nehemiah is 2 Esdras 11–23 inside
    EZR."""
    out: dict[tuple[int, int, int], Verse] = {}
    english = english_names is not None
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            m = re.match(r"^[0-9]+-([0-9A-Z]{3})(?:grcbrent|eng-Brenton)\.usfm$", name)
            if not m:
                continue
            code = LXX_USFM.get(m.group(1), m.group(1))
            book = BY_USFM.get(code)
            if not book:
                continue
            last = None
            for c, v, body in _usfm_verses(zf.read(name).decode("utf-8")):
                key = (book.n, c, v) if v else last
                if key is None:
                    continue
                last = key
                verse = out.setdefault(key, Verse(f"LXX {book.osis}.{key[1]}.{key[2]}"))
                body = re.sub(r"\\[a-z0-9]+\*?", " ", body)
                if english:
                    verse.words.extend(english_words(body, english_names))
                    continue
                for w in re.findall(r"[^\s·,.;:!?()\[\]‘’“”\"'ʼ]+", body):
                    if greek_plain(w):
                        first = unicodedata.normalize("NFD", w)[0]
                        verse.words.append(Word(w, greek_stem(w), name=bool(verse.words) and first.isupper()))
    return out


# MT (English) chapter → LXX chapter, where they differ. The verse is then found by wording in the
# mapped chapter and its neighbours (versification.lxx_candidates), which absorbs the verse shifts
# (Psalm titles, Mal 4 = LXX Mal 3:19–24, Joel 2:28 = LXX Joel 3:1).
def _psalm(c: int, v: int) -> list[int]:
    if c <= 8 or c >= 148:
        return [c]
    if c in (9, 10):
        return [9]
    if c <= 113:
        return [c - 1]
    if c in (114, 115):
        return [113]
    if c == 116:
        return [114] if v <= 9 else [115]
    if c <= 146:
        return [c - 1]
    return [146] if v <= 11 else [147]  # 147


_JER = {25: [25, 32], 26: [33], 27: [34], 28: [35], 29: [36], 30: [37], 31: [38], 32: [39], 33: [40],
        34: [41], 35: [42], 36: [43], 37: [44], 38: [45], 39: [46], 40: [47], 41: [48], 42: [49],
        43: [50], 44: [51], 45: [51], 46: [26], 47: [29], 48: [31], 49: [30, 29, 25], 50: [27], 51: [28]}


def lxx_chapters(book: Book, c: int, v: int) -> list[int]:
    if book.osis == "Ps":
        return _psalm(c, v)
    if book.osis == "Jer":
        return _JER.get(c, [c])
    if book.osis == "Neh":
        return [c + 10]
    if book.osis == "Mal" and c == 4:
        return [3, 4]
    if book.osis == "Joel" and c == 2 and v >= 28:
        return [3]
    if book.osis == "Joel" and c == 3:
        return [4, 3]
    return [c]


# ---------------------------------------------------------------------------------------------
# English (BSB, KJV) from the app's content pack
# ---------------------------------------------------------------------------------------------

def english(pack: Path, collection: str) -> dict[int, str]:
    db = sqlite3.connect(f"file:{pack}?mode=ro", uri=True)
    rows = db.execute(
        "SELECT p.vk, p.content FROM passages p JOIN texts t ON t.id = p.text_id "
        "WHERE t.collection_id = ? AND p.vk IS NOT NULL AND p.kind = 'verse' AND p.vk < 67000000", (collection,))
    out: dict[int, str] = {}
    for k, content in rows:
        out[k] = (out.get(k, "") + " " + content).strip()
    db.close()
    return out


_EN_SUFFIX = ("eth", "est", "ing", "ed", "es", "s")


def english_names(texts) -> set[str]:
    """Stems written capitalised in at least 80% of their occurrences after a verse's first word:
    proper nouns (and God, LORD, which are common and weigh little anyway)."""
    cap: dict[str, list[int]] = {}
    for text in texts:
        ws = re.findall(r"[A-Za-z]+(?:'[a-z]+)?", text)
        prev = ""
        for i, w in enumerate(ws):
            if i and w != "I":
                c = cap.setdefault(w.lower().replace("'s", ""), [0, 0])
                c[0] += w[0].isupper()
                c[1] += 1
    return {k for k, (u, n) in cap.items() if n >= 2 and u >= 0.8 * n}


def english_words(text: str, names: set[str] = frozenset()) -> list[Word]:
    out = []
    for w in re.findall(r"[A-Za-z]+(?:'[a-z]+)?", text):
        p = w.lower().replace("'s", "")
        s = p
        if len(s) > 4:
            for suf in _EN_SUFFIX:
                if s.endswith(suf) and len(s) - len(suf) >= 3:
                    s = s[: -len(suf)]
                    break
        out.append(Word(w, s, name=p in names))
    return out


# ---------------------------------------------------------------------------------------------
# Lane OL's original-language pack (decisions maintainers 34): the one MT↔LXX mapping and the tagged
# Septuagint. XR reads it at build time instead of keeping a versification table of its own.
# ---------------------------------------------------------------------------------------------

def strongs_key(s: str) -> str:
    """'G0001', 'G2264G', 'G1' → 'G1' / 'G2264': the letter, then the number without padding or
    STEPBible's disambiguating suffix."""
    m = re.match(r"^([GH])0*([0-9]+)", s or "")
    return f"{m.group(1)}{m.group(2)}" if m else ""


class OriginalPack:
    """`original.sqlite` (apps/ios/Packages/AndcrossOriginal, schema version 1): `verse_key` says
    which Septuagint (Swete) verses answer an app key, `brenton_key` which Brenton verses, and each
    Swete word carries its lexicon entry (Strong's number, or the lemma for LXX-only words)."""

    SCHEMA_VERSION = "1"

    def __init__(self, path: Path):
        self.path = path
        # pinned by OL's own manifest beside the pack
        manifest = path.parent / "manifest.json"
        if manifest.exists():
            want = next((f["sha256"] for f in json.loads(manifest.read_text())["files"] if f["path"] == path.name), None)
            got = hashlib.sha256(path.read_bytes()).hexdigest()
            if want and want != got:
                raise SystemExit(f"{path}: sha256 {got} is not its manifest's {want}")
            self.sha256 = got
        else:
            self.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        meta = dict(self.db.execute("SELECT key, value FROM meta"))
        if meta.get("schemaVersion") != self.SCHEMA_VERSION:
            raise SystemExit(f"{path}: OL pack schemaVersion {meta.get('schemaVersion')}, XR reads {self.SCHEMA_VERSION}")
        self.pack_version = meta.get("packVersion", "")
        self.lexicon = {i: (strongs_key(s) or ("L:" + (lk or ""))) for i, s, lk in
                        self.db.execute("SELECT id, strongs, lemma_key FROM lexicon")}
        self.brenton: dict[str, list[str]] = defaultdict_list()
        # (OL's notes: an `added` row is Greek-only text set at a key, never the key's own verse)
        for key, ref in self.db.execute(
                "SELECT bk.key_ref, b.ref FROM brenton_key bk JOIN brenton b ON b.id = bk.brenton_id "
                "WHERE bk.relation != 'added' ORDER BY bk.key_ref, bk.ord"):
            self.brenton[key].append(ref)
        self.lxx_refs: dict[str, list[str]] = defaultdict_list()
        self.lxx_relation: dict[str, str] = {}
        self._lxx_words: dict[str, list[Word]] = {}
        rows = self.db.execute(
            "SELECT vk.key_ref, v.ref, vk.relation, v.words FROM verse_key vk JOIN verse v ON v.id = vk.verse_id "
            # the key's own Greek: not Greek-only additions (Esther A–F, Ps 151), and for Daniel
            # Theodotion's text, not the parallel Old Greek; split and merged keys take every verse
            "WHERE v.layer = 'lxx' AND vk.relation != 'added' AND (v.edition IS NULL OR v.edition != 'Swete (Old Greek)') "
            "ORDER BY vk.key_ref, vk.ord")
        for key, ref, relation, blob in rows:
            self.lxx_refs[key].append(ref)
            self.lxx_relation.setdefault(key, relation)
            words = self._lxx_words.setdefault(key, [])
            for line in zlib.decompress(blob, -15).decode("utf-8").splitlines():
                cols = line.split("\t")
                if len(cols) < 3 or not cols[0]:
                    continue
                lex = self.lexicon.get(int(cols[2])) if cols[2].isdigit() else None
                words.append(Word(cols[0], lex or ("L:" + greek_plain(cols[0]))))

    def lxx_words(self, key: str) -> list[Word]:
        """Swete's Greek for an app key (every Greek verse that answers it), keyed by lexicon entry."""
        return self._lxx_words.get(key, [])

    def all_lxx(self):
        return self._lxx_words.values()

    def brenton_key(self, key: str) -> tuple[int, int, int] | None:
        """The Brenton verse (book, LXX chapter, LXX verse) that answers an app key, by OL's table."""
        for ref in self.brenton.get(key, []):
            m = _OSIS_VERSE.match(ref)
            if m and m.group(1) in BY_OSIS:
                return BY_OSIS[m.group(1)].n, int(m.group(2)), int(m.group(3))
        return None


def defaultdict_list():
    from collections import defaultdict
    return defaultdict(list)


def nt_lemma_words(verse: Verse) -> list[Word]:
    """A TAGNT verse keyed by Strong's number, to compare with OL's Swete by lexicon entry."""
    return [Word(w.text, strongs_key(w.strong) or ("L:" + greek_plain(w.text))) for w in verse.words]
