#!/usr/bin/env python3
"""The verse hub: one neutral verse identity, `versification:hub`, and each Bible's map onto it.

The app keyed every verse by the KJV's numbering (B2's `vk`). The hub replaces that pivot with STEPBible's TVTMS
"Standard" versification (CC BY 4.0, Tyndale House and STEPBible.org; tools/versification/tvtms.py), which numbers the
66 books as the KJV does and adds what the KJV's numbers can't hold: Psalm titles as their own unit, and the Greek's
extra verses as subverses. Books TVTMS doesn't number (the Psalms of Solomon, 1 Enoch, the Odes) take the LES's
numbering, an andcross extension (docs/data/content-contract.md §18).

  hk = vk × 100 + sub        vk = book × 1_000_000 + chapter × 1_000 + verse (the corpus's key, BOOK_NO below)
                             sub 0 = the verse, 1–99 = its subverses; a Psalm title is verse 0 (`Ps.51.0`)
                             hub-only books are 86 (PssSol), 87 (1En), 88 (Odes): no vk book uses them

Each scheme (a Bible's own numbering) gets a table of `scheme_map` rows: every verse that isn't the hub verse of the
same reference, and every hub verse the scheme lacks (`absent`). The rows come from data only:
  (a) the Bible's verse inventory (its live release; the original-language pack's layers),
  (b) TVTMS: the Expanded section's first row whose tests hold for the Bible, per verse and subverse,
  (c) the scheme's reviewed exceptions file (docs/data/versification/hub-exceptions/<scheme>.tsv; the ABP's outside
      the repository, never committed), each row with its evidence.
The build fails on a verse neither (b) nor (c) explains, and on any disagreement with the live maps (each verse's
`vk`, the original pack's `verse_key`) that no exception row settles; it lists every one.

  python3 -I tools/versification/hub_points.py --out build/verse-hub        # needs $ANDCROSS_CONTENT_RELEASES
  python3 -I tools/content-release/content_release.py build --from-file versification=build/verse-hub/versification.points.jsonl

Writes <out>/versification.points.jsonl (with another producer's points of the same collection when --with names
them, so one release carries the whole collection) and <out>/hub.report.json. Deterministic; standard library only,
Python 3.9.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
_VERS_DIR = REPO / "pipelines" / "crossrefs" / "versification"
for _p in (HERE, _VERS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
cr = None
import tvtms as T  # noqa: E402

FORMAT = "andcross-verse-hub/1"
HUB = "versification:hub"
SCHEME_PREFIX = "versification:hub-"
POINT_NS = uuid.uuid5(uuid.NAMESPACE_URL, "https://andcross.studio/content/versification")
KJV_TSV = REPO / "data" / "scripture" / "kjv-versification.tsv"
LXX_TSV = REPO / "data" / "scripture" / "lxx-versification.tsv"
EXCEPTIONS_DIR = HERE / "hub-exceptions"
TRANSLATIONS = HERE / "translations.json"
LICENSED_EDITIONS = HERE / "licensed-editions.json"
# The original pack's layers, by name (its `source` table: STEPBible's TAHOT and TAGNT, Swete via Hidden Manna and
# QuantForge).
PACK_NAMES = {"hebrew-mt": "Hebrew Bible (Leningrad Codex)", "gnt": "Greek New Testament (STEPBible's TAGNT)",
              "swete": "Swete's Septuagint", "swete-og": "Swete's Septuagint, the Old Greek of Daniel"}
# The TVTMS file (the original pack's sources, stepbible/<tvtms.FILENAME>) and the original pack's original.sqlite come
# from the environment (ANDCROSS_TVTMS, ANDCROSS_ORIGINAL_PACK) or the flags.

# The corpus's verse key: book numbers as build_corpus.py's BOOK_NO (its USFM_TO_OSIS order, then EsthGr). DanGr (84,
# WEB's Greek Daniel) and EsthGr (85, WEB's Greek Esther) are key books but no hub books: the hub numbers their
# verses as Daniel, Esther and its Additions, Susanna, Bel and the Song of the Three (TVTMS). Hub-only books follow.
KEY_BOOKS = """Gen Exod Lev Num Deut Josh Judg Ruth 1Sam 2Sam 1Kgs 2Kgs 1Chr 2Chr Ezra Neh Esth Job Ps Prov Eccl Song Isa
Jer Lam Ezek Dan Hos Joel Amos Obad Jonah Mic Nah Hab Zeph Hag Zech Mal Matt Mark Luke John Acts Rom 1Cor 2Cor Gal Eph
Phil Col 1Thess 2Thess 1Tim 2Tim Titus Phlm Heb Jas 1Pet 2Pet 1John 2John 3John Jude Rev Tob Jdt AddEsth Wis Sir Bar
PrAzar Sus Bel 1Macc 2Macc 1Esd PrMan 2Esd AddPs 3Macc 4Macc DanGr EsthGr""".split()
HUB_ONLY = ["PssSol", "1En", "Odes"]
BOOK_NO = {b: i + 1 for i, b in enumerate(KEY_BOOKS + HUB_ONLY)}
NOT_HUB_BOOKS = {"DanGr", "EsthGr"}
HUB_BOOKS = [b for b in KEY_BOOKS + HUB_ONLY if b not in NOT_HUB_BOOKS]
NT = set(KEY_BOOKS[39:66])
# The key's books outside the KJV take the WEB's numbering (versification.py, KeyVerses). The hub keeps it for Psalm
# 151 only. 3–4 Maccabees take the books' house numbering, series-data/scripture/lxx-versification.tsv (Rahlfs), as the
# books' data lint does: the WEB's 4 Maccabees 7:24–8:29 and 12:14–20 sit elsewhere there (its table and `key_moved`).
WEB_BOOKS = ("AddPs",)
LES_KEY_BOOKS = ("3Macc", "4Macc")

# A scheme's own book ids -> TVTMS's codes, beyond tvtms.OSIS_STEP.
SCHEME_CODE = {"DanGr": "Dan", "EpJer": "Lje", "AddEsth": "Ade", "2Esd": "2Es", "AddPs": "Ps2", "PrAzar": "S3Y",
               "Odes": "Oda"}

RELATIONS = ("same", "renumbered", "split", "merged", "partial", "added", "absent")
KINDS = ("verse", "title", "subverse")
REF = re.compile(r"^([1-4]?[A-Za-z]+)\.(\d+|[A-F])\.(\d+)([a-z]*)$")
HUBREF = re.compile(r"^([1-4]?[A-Za-z]+)\.(\d+)\.(\d+)(?:\.(\d+))?$")
KEY_ORDER = {b: i for i, b in enumerate(KEY_BOOKS + HUB_ONLY + ["EpJer"])}


class HubError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------------------------------- the hub


Unit = Tuple[str, int, int, int]  # (book, chapter, verse, sub): verse 0 = a Psalm title, sub 0 = the verse


def hk_of(u: Unit) -> int:
    b, c, v, s = u
    if not 0 <= s <= 99 or c > 999 or v > 999:
        raise HubError("%s: out of the hk range" % (u,))
    return ((BOOK_NO[b] * 1000 + c) * 1000 + v) * 100 + s


def unit_ref(u: Unit) -> str:
    b, c, v, s = u
    return "%s.%d.%d" % (b, c, v) + (".%d" % s if s else "")


def parse_unit(s: str) -> Unit:
    m = HUBREF.match(s)
    if not m or m.group(1) not in BOOK_NO or m.group(1) in NOT_HUB_BOOKS:
        raise HubError("not a hub reference: %r" % s)
    return m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0)


def key_ref(u: Unit) -> str:
    """The KJV key a hub unit sits in (its verse; a title is verse 0)."""
    return "%s.%d.%d" % u[:3]


def read_counts(path: Path) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        book, chapters = line.split("\t", 1)
        counts: List[int] = []
        for pair in chapters.split():
            c, v = (int(x) for x in pair.split(":"))
            while len(counts) < c:
                counts.append(0)
            counts[c - 1] = v
        out[book] = counts
    return out


class Hub:
    """The hub's units, with their kind and where each comes from."""

    def __init__(self) -> None:
        self.units: Dict[Unit, Tuple[str, str]] = {}  # unit -> (kind, source)
        self.book_source: Dict[str, str] = {}
        self._last: Dict[Tuple[str, int], int] = {}

    def add(self, u: Unit, kind: str, source: str) -> None:
        if u[0] not in BOOK_NO or u[0] in NOT_HUB_BOOKS:
            raise HubError("%s: not a hub book" % (u,))
        if u not in self.units:
            self.units[u] = (kind, source)
            if u[3] == 0 and u[2] > self._last.get(u[:2], 0):
                self._last[u[:2]] = u[2]

    def chapter_last(self, book: str, ch: int) -> int:
        return self._last.get((book, ch), 0)

    def sorted_units(self) -> List[Unit]:
        return sorted(self.units, key=hk_of)


def std_book(code: str, ch: str, v: int) -> Tuple[str, int, int]:
    """A Standard reference's hub book: Esther (Est, Esg) runs 1:1-10:3 in Esth and 10:4-16:24 in AddEsth, as the
    key has them."""
    b = T.STEP_OSIS[code]
    if not ch.isdigit():
        raise HubError("Standard chapter %s.%s" % (code, ch))
    c = int(ch)
    if b in ("Esth", "AddEsth"):
        b = "AddEsth" if (c, v) >= (10, 4) else "Esth"
    return b, c, v


def std_subverses(tv: T.Tvtms) -> Set[Unit]:
    """TVTMS's Standard subverses: a Standard verse whose own text is `!0` and whose extra text is `!a`, `!b` …
    (Greek Dan 4:37a–c, 1 Kgs 9:24), and a source subverse the Standard keeps as its own (Greek2 Josh 24:33a–b)."""
    based = {(s[0], s[1], s[2]) for r in tv.rows for s in r.std if s[3] == 0}
    out: Set[Unit] = set()
    for r in tv.rows:
        for s in r.std:
            if s[3] is not None and s[3] >= 1 and ((s[0], s[1], s[2]) in based or s in tv.std_subverses):
                b, c, v = std_book(s[0], s[1], s[2])
                out.add((b, c, v, s[3]))
    return out


def build_hub(tv: T.Tvtms, kjv: Dict[str, List[int]], lxx: Dict[str, List[int]],
              web_books: Dict[str, List[int]], kjv_titles: Iterable[Tuple[str, int]] = (),
              web_titles: Iterable[Tuple[str, int]] = ()) -> Hub:
    """The KJV's verses (the 66 books and the Apocrypha), the WEB's Psalm 151, 3–4 Maccabees and the hub-only books'
    verses as lxx-versification.tsv numbers them (Rahlfs), TVTMS's Psalm titles, the KJV's other titles (Sirach's prologue, Sir.1.0, and its title of chapter 51), and
    TVTMS's Standard subverses."""
    hub = Hub()
    for b, counts in kjv.items():
        if b == "EpJer":  # printed twice in the KJV file; the key and TVTMS's Standard have it as Baruch 6
            continue
        hub.book_source[b] = "kjv"
        for c, n in enumerate(counts, 1):
            # the KJV's Additions to Esther begin at 10:4 (the file counts the chapter from 1)
            for v in range(4 if (b, c) == ("AddEsth", 10) else 1, n + 1):
                hub.add((b, c, v, 0), "verse", "kjv")
    for b in WEB_BOOKS:
        if b not in web_books:
            raise HubError("the WEB has no %s: the hub's %s takes its numbering" % (b, b))
        hub.book_source[b] = "web"
        for c, n in enumerate(web_books[b], 1):
            for v in range(1, n + 1):
                hub.add((b, c, v, 0), "verse", "web")
    for b in LES_KEY_BOOKS + tuple(HUB_ONLY):
        if b not in lxx:
            raise HubError("lxx-versification.tsv has no %s: the hub's %s takes its numbering" % (b, b))
        hub.book_source[b] = "les"
        for c, n in enumerate(lxx[b], 1):
            for v in range(1, n + 1):
                hub.add((b, c, v, 0), "verse", "les")
    for code, ch in sorted(tv.titles):
        hub.add((T.STEP_OSIS[code], int(ch), 0, 0), "title", "tvtms")
    for b, c in sorted(kjv_titles):
        if b != "Ps":
            hub.add((b, c, 0, 0), "title", "kjv")
    for b, c in sorted(web_titles):
        if b in WEB_BOOKS:
            hub.add((b, c, 0, 0), "title", "web")
    for u in sorted(std_subverses(tv)):
        hub.add(u, "subverse", "tvtms")
    return hub


# --------------------------------------------------------------------------------------------- schemes


def split_range(ref: str) -> Tuple[str, Optional[int]]:
    """A combined verse's reference (`4Macc.8.28-4Macc.8.29`, one passage holding verses 28 and 29 of one chapter)
    -> its first verse's reference and its last verse number; any other reference -> itself and None."""
    if "-" not in ref:
        return ref, None
    a, _, b = ref.partition("-")
    ma, mb = REF.match(a), REF.match(b)
    if (not ma or not mb or ma.group(1) != mb.group(1) or ma.group(2) != mb.group(2) or ma.group(4) or mb.group(4)
            or int(mb.group(3)) <= int(ma.group(3))):
        raise HubError("not a verse range within one chapter: %r" % ref)
    return a, int(mb.group(3))


class SVerse:
    """One verse (or title) of a scheme, as its records number it. A combined verse (`4Macc.8.28-4Macc.8.29`) holds
    the numbers verse..verse_end."""
    __slots__ = ("ref", "book", "chapter", "chs", "verse", "verse_end", "letter", "kind", "words", "live", "seq",
                 "approx", "origin", "added")

    def __init__(self, ref: str, kind: str, words: Optional[int], live: List[str], seq: int, approx: bool = False):
        first, end = split_range(ref)
        m = REF.match(first)
        if not m:
            raise HubError("not a verse reference: %r" % ref)
        self.ref, self.kind, self.words, self.live, self.seq, self.approx = ref, kind, words, live, seq, approx
        # chapter: Swete's Esther numbers its additions by letter (Esth.A.1): chs keeps the letter, chapter is 1000+
        self.book, self.chs, self.verse, self.letter = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        self.verse_end = self.verse if end is None else end
        self.chapter = int(self.chs) if self.chs.isdigit() else 1000 + "ABCDEF".index(self.chs) + 1
        self.origin: Optional[str] = None  # the original pack's verse.source (swete-hiddenmanna, swete-quantforge, …)
        self.added: List[str] = []         # the pack's `added` keys: text the key lacks, set after these keys

    @property
    def numbers(self) -> range:
        return range(self.verse, self.verse_end + 1)


class Scheme:
    def __init__(self, sid: str, resource: Optional[str], verses: List[SVerse], inputs: Dict[str, Any], live_name: str,
                 name: Optional[str] = None):
        self.id, self.resource, self.verses, self.inputs, self.live_name = sid, resource, verses, inputs, live_name
        self.name = name  # the Bible's own name (translations.json, licensed-editions.json, PACK_NAMES)


def bible_names() -> Dict[str, str]:
    """Each scheme's Bible, by name: translations.json's `name` for the open Bibles, licensed-editions.json's
    `title` for the licensed editions, and the original pack's layers."""
    out = {t["id"]: t["name"] for t in json.loads(TRANSLATIONS.read_text(encoding="utf-8"))["translations"]}
    for e in json.loads(LICENSED_EDITIONS.read_text(encoding="utf-8"))["editions"]:
        out[e["edition_id"].split(":", 1)[1]] = e["title"]
    out.update(PACK_NAMES)
    return out


def scheme_title(name: str) -> str:
    return "Verse numbers: %s" % name


def key_vk(key: str) -> int:
    """A key reference's verse key (`4Macc.7.24` -> 83007024)."""
    b, c, v = key.split(".")
    return (BOOK_NO[b] * 1000 + int(c)) * 1000 + int(v)


def osis_key(k: int) -> str:
    n = k // 1_000_000
    if not 1 <= n <= len(KEY_BOOKS):
        raise HubError("verse key %d: no book %d" % (k, n))
    return "%s.%d.%d" % (KEY_BOOKS[n - 1], (k // 1000) % 1000, k % 1000)


def live_keys(p: Dict[str, Any]) -> List[str]:
    vk, end = p.get("vk"), p.get("vk_end")
    if vk is None:
        return []
    end = vk if end is None else end
    if end < vk or end // 1000 != vk // 1000:
        return [osis_key(vk)]
    return [osis_key(k) for k in range(vk, end + 1)]


def read_bible(artifact: str) -> List[SVerse]:
    """A Bible release's verses and titles (`superscription` passages, verse 0), in reading order."""
    out: List[SVerse] = []
    seen: Set[str] = set()
    with gzip.open(artifact, "rt", encoding="utf-8") as f:
        for line in f:
            p = json.loads(line.rstrip("\n").split("\t", 4)[3])
            if p.get("record") != "passage" or not p.get("ref"):
                continue
            kind = {"verse": "verse", "superscription": "title"}.get(p.get("kind"))
            if kind is None:
                continue
            ref = p["ref"]
            m = REF.match(split_range(ref)[0]) if kind == "verse" and "-" in ref else REF.match(ref)
            if m is None or (kind == "title" and m.group(3) != "0"):
                if kind == "verse":
                    raise HubError("%s: a verse whose reference the hub can't read: %r" % (artifact, ref))
                continue
            if ref in seen:
                continue  # one verse in several records: the first holds the key
            seen.add(ref)
            words = len(str(p.get("content") or "").split())
            out.append(SVerse(ref, kind, words, live_keys(p), int(p.get("seq") or 0), bool(p.get("vk_approx"))))
    out.sort(key=lambda v: (KEY_ORDER.get(v.book, 999), v.seq, v.chapter, v.verse, v.letter))
    return out


def read_original(path: Path) -> Dict[str, List[SVerse]]:
    """The original-language pack's layers: hb (WLC, the Hebrew's numbering), lxx (Swete; Daniel, Susanna and Bel in
    Theodotion's text, the Old Greek's apart as swete-og), gnt (TAGNT), each verse with its `verse_key` keys."""
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    keys: Dict[int, List[Tuple[int, str, str]]] = {}
    for key_ref_, vid, rel, ordn in con.execute("SELECT key_ref, verse_id, relation, ord FROM verse_key"):
        keys.setdefault(vid, []).append((ordn, key_ref_, rel))
    layers: Dict[str, List[SVerse]] = {}
    by_ref: Dict[Tuple[str, str], SVerse] = {}
    for vid, layer, ref, edition, wc, source in con.execute(
            "SELECT id, layer, ref, edition, word_count, source FROM verse ORDER BY id"):
        sid = {"hb": "hebrew-mt", "gnt": "gnt", "lxx": "swete-og" if edition == "Swete (Old Greek)" else "swete",
               "vul": "vulgate", "syr": "peshitta"}.get(layer)
        if sid is None:
            continue
        ks = [k for _, k, rel in sorted(keys.get(vid, [])) if rel != "added"]
        added = [k for _, k, rel in sorted(keys.get(vid, [])) if rel == "added"]
        have = by_ref.get((sid, ref))
        if have is not None:  # the pack stores one verse in pieces (a Hebrew psalm's title words, then its v.1)
            have.words = (have.words or 0) + int(wc)
            have.live += [k for k in ks if k not in have.live]
            have.added += [k for k in added if k not in have.added]
            continue
        sv = SVerse(ref, "verse", int(wc), ks, vid)
        sv.origin, sv.added = source, added
        by_ref[(sid, ref)] = sv
        layers.setdefault(sid, []).append(sv)
    con.close()
    return layers


# --------------------------------------------------------------------------------------------- exceptions


class Exc:
    __slots__ = ("ref", "chapter_only", "targets", "relation", "evidence", "line", "used")

    def __init__(self, ref: str, targets: List[Tuple[Unit, Optional[str]]], relation: str, evidence: str, line: int):
        self.ref, self.targets, self.relation, self.evidence, self.line = ref, targets, relation, evidence, line
        self.chapter_only = bool(re.fullmatch(r"[1-4]?[A-Za-z]+\.\d+", ref))
        self.used = 0


EXC_RELATIONS = ("map", "tvtms", "live", "unmapped")
CHAPTER = re.compile(r"^[1-4]?[A-Za-z]+\.\d+$")


def read_exceptions(path: Path) -> List[Exc]:
    """`ref<TAB>hub<TAB>relation<TAB>evidence` rows (# comments):
      map      the scheme's verse is these hub units (`+`-joined, each with an optional `:part` letter); a chapter
               (`Ezra.11` -> `Neh.1`) maps every verse of the scheme's chapter to the same verse of the hub's
      tvtms    TVTMS's answer stands against the live key (hub column `-`)
      live     the live key stands: the verse's hub units are its live keys (hub column `-`)
      unmapped the verse has no hub unit (hub column `-`)
    Every row needs its evidence."""
    out: List[Exc] = []
    if not path.exists():
        return out
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        f = line.split("\t")
        if len(f) != 4 or not f[3].strip():
            raise HubError("%s:%d: needs ref, hub, relation and evidence" % (path.name, n))
        ref, hub, rel, ev = (x.strip() for x in f)
        if rel not in EXC_RELATIONS:
            raise HubError("%s:%d: relation %r" % (path.name, n, rel))
        targets: List[Tuple[Unit, Optional[str]]] = []
        if hub != "-":
            for t in hub.split("+"):
                part = None
                if ":" in t:
                    t, part = t.split(":", 1)
                if CHAPTER.match(t):
                    if not CHAPTER.match(ref):
                        raise HubError("%s:%d: a chapter maps only a chapter" % (path.name, n))
                    targets.append(((t.split(".")[0], int(t.split(".")[1]), -1, 0), None))
                else:
                    targets.append((parse_unit(t), part))
        if (rel == "map") != bool(targets):
            raise HubError("%s:%d: %s %s hub units" % (path.name, n, rel, "needs" if rel == "map" else "takes no"))
        out.append(Exc(ref, targets, rel, ev, n))
    return out


# --------------------------------------------------------------------------------------------- mapping


class Target:
    __slots__ = ("unit", "part", "partial", "source")

    def __init__(self, unit: Unit, part: Optional[str], partial: bool, source: str):
        self.unit, self.part, self.partial, self.source = unit, part, partial, source


class Mapped:
    __slots__ = ("verse", "targets", "how", "exception", "note")

    def __init__(self, verse: SVerse, targets: List[Target], how: str, exception: Optional[Exc] = None,
                 note: str = ""):
        self.verse, self.targets, self.how, self.exception, self.note = verse, targets, how, exception, note


def scheme_code(book: str, has_esth: bool) -> Optional[str]:
    if book == "EsthGr":
        return "Esg" if has_esth else "Est"
    if book in SCHEME_CODE:
        return SCHEME_CODE[book]
    return T.OSIS_STEP.get(book)


def inventory(verses: List[SVerse], has_esth: bool) -> T.Inventory:
    inv = T.Inventory()
    for v in verses:
        code = scheme_code(v.book, has_esth)
        if code is None:
            continue
        if v.kind == "title" or v.verse == 0:
            inv.add(code, v.chs, 0)
            continue
        inv.add(code, v.chs, v.verse, T.letter_index(v.letter) if v.letter else 0, v.words)
        for n in v.numbers[1:]:  # a combined verse: its other numbers exist, their words unknown
            inv.add(code, v.chs, n, 0, None)
    return inv


def tvtms_targets(hub: Hub, std: List[T.Ref], partial: bool, line: int) -> List[Target]:
    src = "tvtms:%d" % line
    out: List[Target] = []
    i = 0
    while i < len(std):
        s = std[i]
        if i + 2 < len(std) and std[i + 1][1] == "~":  # a range across chapters
            b, c1, v1 = std_book(*std[i][:3])
            _, c2, v2 = std_book(*std[i + 2][:3])
            for c in range(c1, c2 + 1):
                lo = v1 if c == c1 else 1
                hi = v2 if c == c2 else hub.chapter_last(b, c)
                out += [Target((b, c, v, 0), None, partial, src) for v in range(lo, hi + 1)]
            i += 3
            continue
        b, c, v = std_book(s[0], s[1], s[2])
        sub = s[3]
        if sub is not None and sub >= 1 and (b, c, v, sub) in hub.units:
            out.append(Target((b, c, v, sub), None, partial, src))
        elif sub is not None and sub >= 1:
            out.append(Target((b, c, v, 0), T.index_letter(sub), partial, src))
        else:
            out.append(Target((b, c, v, 0), None, partial, src))
        i += 1
    return out


APOCRYPHA = set(KEY_BOOKS[66:])
# Open Bibles whose lettered verses may add hub subverses (never the ABP's: no ABP-derived data in the hub).
LETTERING = {"brenton"}


class Compose:
    """TVTMS's Standard numbers the 66 books as the KJV does, but the Apocrypha as the NRSV does (Tobit 7, Sirach 44
    …), and the hub keeps the KJV's (hk/100 is the key). TVTMS's own rows for the KJV give the way back: each KJV
    verse's Standard place, inverted. A Standard place in the Apocrypha with no KJV verse of its own is checked:
    when the KJV verse of its number sits elsewhere in the Standard, the scheme's verse is unexplained."""

    def __init__(self, sources: List[Tuple[List["Mapped"], Set[str]]]):
        """sources: (TVTMS's reading of the Bible whose numbering the hub keeps, the books it keeps it for)."""
        self.back: Dict[Tuple[Unit, Optional[str]], List[Unit]] = {}
        self.moved: Set[Unit] = set()
        self.pairs: List[Tuple[str, List[str]]] = []
        self.books: Set[str] = set()
        for mapped, books in sources:
            self.books |= books
            self._add(mapped, books)

    def _add(self, mapped: List["Mapped"], books: Set[str]) -> None:
        for m in mapped:
            k = own_unit(m.verse)
            if k is None or k[0] not in books or not m.targets:
                continue
            if len(m.targets) == 1 and m.targets[0].unit == k and m.targets[0].part is None:
                continue
            self.moved.add(k)
            self.pairs.append((unit_ref(k), [unit_ref(t.unit) + (":" + t.part if t.part else "") for t in m.targets]))
            for t in m.targets:
                self.back.setdefault((t.unit, t.part), []).append(k)

    def __call__(self, ts: List["Target"]) -> Tuple[List["Target"], bool]:
        out: List[Target] = []
        ok = True
        for t in ts:
            if t.unit[0] not in self.books:
                out.append(t)
                continue
            ks = self.back.get((t.unit, t.part))
            if ks is None and t.part is None:
                parts = sorted(p for (u, p) in self.back if u == t.unit and p is not None)
                if parts:
                    ks = [k for p in parts for k in self.back[(t.unit, p)]]
            if ks is None and t.part is not None and (t.unit, None) in self.back:
                whole = self.back[(t.unit, None)]
                if len(whole) == 1:
                    out.append(Target(whole[0], t.part, t.partial, t.source))
                    continue
                ks = whole
            if ks is None:
                if t.unit in self.moved:
                    ok = False
                out.append(t)
                continue
            seen = set()
            for k in ks:
                if k not in seen:
                    seen.add(k)
                    out.append(Target(k, None, t.partial, t.source))
        return out, ok


# A scheme's own book that is no hub book, and the hub book of the same numbers (TVTMS reads both as its own code).
ALIAS_BOOK = {"DanGr": "Dan", "EsthGr": "Esth", "EpJer": "Bar"}


def own_unit(v: SVerse, n: Optional[int] = None) -> Optional[Unit]:
    """The hub unit a scheme verse names by its own numbers: its own reference when that is a hub reference; for
    WEB's and Brenton's DanGr and EsthGr, Daniel's and Esther's verse of the same numbers (Esther 10:4 on in the
    Additions, as the KJV prints them). A combined verse has none (`n` names one of its numbers)."""
    if v.letter or v.chapter > 999 or (n is None and v.verse_end != v.verse):
        return None
    n = v.verse if n is None else n
    if v.book in ("DanGr",):
        return ("Dan", v.chapter, n, 0)
    if v.book == "EsthGr":
        b, c, vv = std_book("Est", str(v.chapter), n)
        return (b, c, vv, 0)
    if v.book not in BOOK_NO or v.book in NOT_HUB_BOOKS:
        return None
    return (v.book, v.chapter, n, 0)


# Schemes whose source keys each verse itself (the original pack's verse_key): Swete's Septuagint. Its Hidden Manna
# verses take the pack's key (Hidden Manna's own Swete number for each English verse); its QuantForge verses take
# TVTMS when a row's tests hold for Swete's inventory, else the pack's key (TVTMS's KJV-row Greek note, Brenton's key,
# or the same number). See the README, "Swete".
PACK_KEYED = ("swete", "swete-og")
PACK_OWN = "swete-hiddenmanna"


def pack_targets(hub: Hub, v: SVerse, moves: Optional[Dict[str, List[str]]]) -> Optional[List["Target"]]:
    """The hub units of the pack's key for a verse (its `verse_key` rows, `added` ones aside): a key in 3–4
    Maccabees is the WEB's number, read through `moves`. None when the verse has no such key, or one the hub lacks."""
    if not v.live:
        return None
    out: List[Target] = []
    for k in v.live:
        for u in (moves or {}).get(k, [k]):
            ref, _, part = u.partition(":")
            m = HUBREF.match(ref)
            if not m or m.group(1) not in BOOK_NO:
                return None
            b = ALIAS_BOOK.get(m.group(1), m.group(1))
            unit = (b, int(m.group(2)), int(m.group(3)), int(m.group(4) or 0))
            if b in NOT_HUB_BOOKS or unit not in hub.units:
                return None
            out.append(Target(unit, part or None, False, "pack-key"))
    return out


def map_scheme(tv: T.Tvtms, hub: Hub, sch: Scheme, exceptions: List[Exc], compose: Optional[Compose] = None,
               kjv_words: Optional[Dict[Tuple[str, int, int], int]] = None,
               moves: Optional[Dict[str, List[str]]] = None, pack_keys: bool = True
               ) -> Tuple[List[Mapped], Dict[str, Any]]:
    """Each verse of the scheme onto the hub: an exception row, else TVTMS, else its own reference when the hub has
    it, else unexplained. The KJV is the hub's own numbering: its verses are themselves (hk/100 is the key)."""
    if sch.id == "kjv":
        return [Mapped(v, [Target((v.book, v.chapter, v.verse, 0), None, False, "hub-numbering")], "identity")
                if (v.book, v.chapter, v.verse, 0) in hub.units and not v.letter
                else Mapped(v, [], "unexplained", None, "the hub has no %s" % v.ref) for v in sch.verses], \
            {"undecided": [], "none_passed": [], "title_in_v1": None}
    hub_own = set(WEB_BOOKS) if sch.id == "web" else set()  # the WEB's Psalm 151 and 3–4 Maccabees are the hub's
    has_esth = any(v.book == "Esth" for v in sch.verses)
    inv = inventory(sch.verses, has_esth)
    memo: Dict[str, Optional[bool]] = {}
    exc_ref = {e.ref: e for e in exceptions if not e.chapter_only and e.relation != "tvtms"}
    exc_ch = {e.ref: e for e in exceptions if e.chapter_only and e.relation != "tvtms"}
    have = {(v.book, v.chapter, v.verse, v.letter) for v in sch.verses}
    subs_of: Dict[Tuple[str, str, int], List[int]] = {}
    for k in tv.by_src:
        if k[3] not in (None, 0):
            subs_of.setdefault(k[:3], []).append(k[3])
    out: List[Mapped] = []
    diag: Dict[str, Any] = {"undecided": [], "none_passed": [], "title_in_v1": None}
    merged_v1: List[Tuple[int, Unit, Optional[int], int, int]] = []
    own_words = {(v.book, v.chs, v.verse): v.words or 0 for v in sch.verses if not v.letter}

    def pick(key: T.Ref, ref: str) -> List[T.Row]:
        """The first row (per piece) whose tests all hold: TVTMS's rule."""
        got: Dict[Optional[int], T.Row] = {}
        undecided = False
        for r in tv.by_src.get(key, []):
            if r.summary or r.piece in got:
                continue
            ok = T.all_true(r.tests, inv, memo)
            if ok is None:
                undecided = True
            elif ok:
                got[r.piece] = r
        if undecided and not got:
            diag["undecided"].append(ref)
        return [got[p] for p in sorted(got, key=lambda p: p or 0)]

    def summary(key: T.Ref) -> Optional[T.Row]:
        for r in tv.by_src.get(key, []):
            if r.summary and not r.src_range and T.all_true(r.tests, inv, memo):
                return r
        return None

    for v in sch.verses:
        if v.book in hub_own and not v.letter and (v.book, v.chapter, v.verse, 0) in hub.units:
            out.append(Mapped(v, [Target((v.book, v.chapter, v.verse, 0), None, False, "hub-numbering")], "identity"))
            continue
        e = exc_ref.get(v.ref) or exc_ch.get("%s.%d" % (v.book, v.chapter))
        if e is not None:
            e.used += 1
            if e.relation == "unmapped":
                out.append(Mapped(v, [], "exception", e))
            elif e.relation == "live":
                ts = [Target(parse_unit(k), None, False, "live") for k in v.live]
                out.append(Mapped(v, ts, "exception", e))
            else:
                ts = [Target((u[0], u[1], v.verse, 0) if u[2] == -1 else u, part, False, "exception")
                      for u, part in e.targets]
                out.append(Mapped(v, ts, "exception", e))
            continue
        keyed = pack_keys and sch.id in PACK_KEYED
        if keyed and v.origin == PACK_OWN:
            ts = pack_targets(hub, v, moves)
            if ts:
                out.append(Mapped(v, ts, "pack-key"))
                continue
        code = scheme_code(v.book, has_esth)
        if code is None:
            ts = pack_targets(hub, v, moves) if keyed else None
            out.append(Mapped(v, ts, "pack-key") if ts else Mapped(v, [], "unexplained", None, "TVTMS has no book %s" % v.book))
            continue
        ch = v.chs
        if v.kind == "title" or v.verse == 0:
            rows = pick((code, ch, 0, None), v.ref)
            if rows:
                out.append(Mapped(v, tvtms_targets(hub, rows[0].std, False, rows[0].line), "tvtms"))
            elif (v.book, v.chapter, 0, 0) in hub.units:
                out.append(Mapped(v, [Target((v.book, v.chapter, 0, 0), None, False, "identity")], "identity"))
            elif sch.id in LETTERING and v.book in BOOK_NO and v.book not in NOT_HUB_BOOKS:
                # text before a chapter's v.1 that the Standard lacks (Brenton's Greek prologue to Lamentations)
                u = (v.book, v.chapter, 0, 0)
                hub.add(u, "title", "lettering:%s" % sch.id)
                out.append(Mapped(v, [Target(u, None, False, "lettering")], "lettering"))
            else:
                out.append(Mapped(v, [], "unexplained", None, "a title the hub lacks"))
            continue
        if v.verse_end != v.verse:
            # a combined verse: each of its numbers as a verse of its own (TVTMS, else the hub verse of the number),
            # in order; unexplained when one number is neither
            ts = []
            missing = []
            for n in v.numbers:
                rows = pick((code, ch, n, None), v.ref) + pick((code, ch, n, 0), v.ref)
                if rows:
                    ts += [t for r in rows for t in tvtms_targets(hub, r.std, r.action.startswith("CopiedFrom"), r.line)]
                    continue
                u = own_unit(v, n)
                if u is not None and u in hub.units:
                    ts.append(Target(u, None, False, "identity"))
                else:
                    missing.append(n)
            if compose is not None and not missing:
                ts, ok = compose(ts)
                if not ok:
                    missing.append(-1)
            if missing:
                out.append(Mapped(v, [], "unexplained", None, "a combined verse: no TVTMS row holds, and the hub has no "
                                  "verse %s" % ", ".join(str(n) for n in missing)))
                continue
            seen_r: Set[Tuple[Unit, Optional[str]]] = set()
            uniq_r = []
            for t in ts:
                if (t.unit, t.part) not in seen_r:
                    seen_r.add((t.unit, t.part))
                    uniq_r.append(t)
            out.append(Mapped(v, uniq_r, "tvtms" if any(t.source.startswith("tvtms") for t in ts) else "identity"))
            continue
        found: List[T.Row] = []
        if v.letter:
            found += pick((code, ch, v.verse, T.letter_index(v.letter)), v.ref)
        else:
            found += pick((code, ch, v.verse, None), v.ref)
            found += pick((code, ch, v.verse, 0), v.ref)
            # the subverses this scheme doesn't print apart are parts of this verse
            for s in sorted(set(subs_of.get((code, ch, v.verse), []))):
                if (v.book, v.chapter, v.verse, T.index_letter(s)) not in have:
                    found += pick((code, ch, v.verse, s), v.ref)
        if found:
            ts: List[Target] = []
            for r in found:
                more = tvtms_targets(hub, r.std, r.action.startswith("CopiedFrom"), r.line)
                if "TitleMerged" in r.stype and v.verse == 1 and not v.letter and more:
                    # TVTMS's *TitleMerged traditions have no title before v.1: either v.1 holds it, or the Bible
                    # leaves titles out. Which one is decided for the whole Bible below, from the words.
                    t0 = more[0].unit
                    if (t0[0], t0[1], 0, 0) in hub.units and t0[2] == 1:
                        merged_v1.append((len(out), t0, v.words, r.line, own_words.get((v.book, v.chs, 2), 0)))
                ts += more
            if compose is not None:
                ts, ok = compose(ts)
                if not ok:
                    out.append(Mapped(v, [], "unexplained", None, "a Standard place in the Apocrypha the KJV numbers "
                                      "elsewhere: %s" % ", ".join(unit_ref(t.unit) for t in ts)))
                    continue
            seen: Set[Tuple[Unit, Optional[str]]] = set()
            uniq = []
            for t in ts:  # the verse row and its `!0` row name the same place
                if (t.unit, t.part) not in seen:
                    seen.add((t.unit, t.part))
                    uniq.append(t)
            out.append(Mapped(v, uniq, "tvtms"))
            continue
        if keyed:
            ts = pack_targets(hub, v, moves)
            if ts:  # no TVTMS row holds: the pack's key stands
                out.append(Mapped(v, ts, "pack-key"))
                continue
        srow = summary((code, ch, v.verse, None))
        if srow is not None:
            ts = tvtms_targets(hub, srow.std, False, srow.line)
            if compose is not None:
                ts, _ = compose(ts)
            out.append(Mapped(v, ts, "tvtms"))
            continue
        u = own_unit(v)
        if u is not None and u in hub.units:
            if tv.by_src.get((code, ch, v.verse, None)):
                diag["none_passed"].append(v.ref)
            out.append(Mapped(v, [Target(u, None, False, "identity")], "identity"))
            continue
        if v.letter and sch.id in LETTERING:
            # a lettered verse no TVTMS row places: text the Standard lacks, kept after the hub verse its own verse
            # holds as the subverse of its letter (TVTMS's convention, a = 1); Brenton Gen 31:50a -> Gen.31.50.1
            base = next((m for m in reversed(out) if m.verse.book == v.book and m.verse.chs == v.chs
                         and m.verse.verse == v.verse and not m.verse.letter), None)
            if base is not None and base.targets:
                b = base.targets[-1].unit
                if b[3] == 0 and b[2] > 0:
                    u = (b[0], b[1], b[2], T.letter_index(v.letter))
                    hub.add(u, "subverse", "lettering:%s" % sch.id)
                    out.append(Mapped(v, [Target(u, None, False, "lettering")], "lettering"))
                    continue
        out.append(Mapped(v, [], "unexplained", None, "no TVTMS row holds, and the hub has no %s" % v.ref))
    if merged_v1 and kjv_words:
        # v.1 holds the title when, against v.2, it is nearer the KJV's title and v.1 than the KJV's v.1 alone, over
        # all the psalms concerned (ratios, so the language doesn't matter; the KJV prints the title apart, Ps.N.0)
        mine = sum(w or 0 for _, _, w, _, _ in merged_v1)
        mine2 = sum(w2 for _, _, _, _, w2 in merged_v1)
        v1 = sum(kjv_words.get(("Ps", u[1], 1), 0) for _, u, _, _, _ in merged_v1)
        v2 = sum(kjv_words.get(("Ps", u[1], 2), 0) for _, u, _, _, _ in merged_v1)
        title = sum(kjv_words.get(("Ps", u[1], 0), 0) for _, u, _, _, _ in merged_v1)
        ratio = mine / mine2 if mine2 else 0.0
        bare, full = (v1 / v2, (v1 + title) / v2) if v2 else (0.0, 0.0)
        holds = bool(mine2 and v2) and ratio > (bare + full) / 2
        diag["title_in_v1"] = {"psalms": len(merged_v1), "v1_to_v2": round(ratio, 3), "kjv_v1_to_v2": round(bare, 3),
                               "kjv_title_v1_to_v2": round(full, 3), "holds_title": holds}
        if holds:
            for i, t0, _, line, _ in merged_v1:
                out[i].targets.insert(0, Target((t0[0], t0[1], 0, 0), None, False, "tvtms:%d" % line))
    for e in exceptions:
        if e.relation != "tvtms" and e.used == 0:
            raise HubError("%s exceptions line %d (%s): matches no verse" % (sch.id, e.line, e.ref))
    return out, diag


# --------------------------------------------------------------------------------------------- rows and checks


def rows_of(sch: Scheme, mapped: List[Mapped], hub: Hub) -> List[Dict[str, Any]]:
    """scheme_map rows: every verse that isn't the hub verse of its own reference, then the hub units it lacks."""
    holders: Dict[Tuple[str, Unit], List[int]] = {}  # whole holders of a unit, within one of the scheme's books
    for i, m in enumerate(mapped):
        if len(m.targets) == 1 and m.targets[0].part is None and not m.targets[0].partial:
            holders.setdefault((m.verse.book, m.targets[0].unit), []).append(i)
    split_part: Dict[int, str] = {}
    for u, hs in holders.items():
        if len(hs) > 1:
            for n, i in enumerate(hs):
                split_part[i] = T.index_letter(n + 1)
    rows: List[Dict[str, Any]] = []
    covered: Set[Unit] = set()
    for i, m in enumerate(mapped):
        v = m.verse
        covered.update(t.unit for t in m.targets)
        if not m.targets:
            continue
        own = (v.book, v.chapter, 0, 0) if v.kind == "title" else own_unit(v)
        single = len(m.targets) == 1
        t0 = m.targets[0]
        if (single and t0.unit == own and t0.part is None and not t0.partial and i not in split_part
                and unit_ref(own) == v.ref):
            continue  # identity: not listed
        for j, t in enumerate(m.targets):
            part = t.part or (split_part.get(i) if single else None)
            kind = hub.units.get(t.unit, ("",))[0]
            if not single:
                rel = "partial" if t.partial else "merged"
            elif t.partial:
                rel = "partial"
            elif part is not None:
                rel = "split"
            elif kind == "subverse":
                rel = "added"
            elif t.unit == own:
                rel = "same"
            else:
                rel = "renumbered"
            src = t.source if m.exception is None else "exception:%d" % m.exception.line
            rows.append({"scheme": sch.id, "ref": v.ref, "hub": unit_ref(t.unit), "hk": hk_of(t.unit), "part": part,
                         "relation": rel, "ord": j, "source": src})
    last_ch: Dict[str, int] = {}
    for u in covered:
        if u[2] > 0:
            last_ch[u[0]] = max(last_ch.get(u[0], 0), u[1])
    titled = any(hub.units.get(u, ("",))[0] == "title" for u in covered)
    for u in hub.sorted_units():
        if u in covered or u[0] not in last_ch:
            continue
        if hub.units[u][0] == "subverse":
            continue  # a hub subverse no row of the scheme names is absent from it, unlisted
        if hub.units[u][0] == "title" and not titled:
            continue  # a Bible with no titles at all: its meta says so
        if u[1] > last_ch[u[0]]:
            continue  # past the scheme's last chapter of the book (its meta lists the books it has)
        rows.append({"scheme": sch.id, "ref": None, "hub": unit_ref(u), "hk": hk_of(u), "part": None,
                     "relation": "absent", "ord": 0, "source": "inventory"})
    return rows


def check_rows(rows: List[Dict[str, Any]], hub: Hub, sch: Scheme) -> List[str]:
    errs = []
    keys = set()
    for r in rows:
        k = (r["ref"], r["ord"]) if r["ref"] is not None else ("absent", r["hub"])
        if k in keys:
            errs.append("%s: %s listed twice" % (sch.id, k))
        keys.add(k)
        if r["relation"] not in RELATIONS:
            errs.append("%s %s: relation %s" % (sch.id, r["ref"], r["relation"]))
        u = parse_unit(r["hub"])
        if u not in hub.units:
            errs.append("%s %s: hub %s is no hub unit" % (sch.id, r["ref"], r["hub"]))
        elif hk_of(u) != r["hk"]:
            errs.append("%s %s: hk %s is not %s's" % (sch.id, r["ref"], r["hk"], r["hub"]))
    return errs


def key_sort(k: str) -> Tuple[int, int, int]:
    m = REF.match(k)
    return (KEY_ORDER.get(m.group(1), 999), int(m.group(2)), int(m.group(3))) if m else (999, 0, 0)


def key_moves(web_mapped: List[Mapped]) -> Dict[str, List[str]]:
    """The live key's numbers in 3–4 Maccabees are the WEB's (versification.py's KeyVerses), the hub's are Rahlfs's:
    each WEB number -> the hub units its WEB verse holds (`unit` or `unit:part`), for the numbers whose verse is not
    the hub verse of the same number. A combined verse's numbers each take the whole verse's units."""
    out: Dict[str, List[str]] = {}
    for m in web_mapped:
        v = m.verse
        if v.book not in LES_KEY_BOOKS or v.letter or v.kind != "verse":
            continue
        units = [unit_ref(t.unit) + (":" + t.part if t.part else "") for t in m.targets]
        for n in v.numbers:
            k = "%s.%d.%d" % (v.book, v.chapter, n)
            if units != [k]:
                out[k] = units
    return out


def compare_live(sch: Scheme, mapped: List[Mapped], exceptions: List[Exc],
                 title_in_v1: bool = False, moves: Optional[Dict[str, List[str]]] = None, pack_keyed: bool = False
                 ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Each verse's hub keys (the verse each hub unit sits in) against its live keys. A verse with no live key is
    linked by the hub alone (counted). An exception row for the verse (or its chapter) settles a disagreement, and
    rules do: `title-in-v1`, a Bible whose v.1 holds its psalm's title (decided from the words, the scheme's meta
    `title_in_v1`) where the live key has v.1 alone (SIL's eng.vrs can't say the title is there); `web-key`, a live
    key in 3–4 Maccabees, which is the WEB's number, read through the WEB's table (`moves`, key_moves()); `key_book`,
    a live key in WEB's own DanGr/EsthGr; and `swete-tests`, a Swete verse from QuantForge whose TVTMS row holds
    (`pack_keyed`)."""
    by_ref = {e.ref: e for e in exceptions if not e.chapter_only}
    by_ch = {e.ref: e for e in exceptions if e.chapter_only}
    out: List[Dict[str, Any]] = []
    tally = {"agree": 0, "hub_only": 0, "settled": 0, "disagree": 0}
    for m in mapped:
        v = m.verse
        if not v.live:
            tally["hub_only"] += 1
            continue
        hubk = sorted({key_ref(t.unit) for t in m.targets}, key=key_sort)
        live = sorted(set(v.live), key=key_sort)
        if moves and any(k in moves for k in live):
            # the live key is the WEB's number, which the hub puts elsewhere: compare where the WEB's table puts it
            live = sorted({u.split(":")[0] for k in live for u in moves.get(k, [k])}, key=key_sort)
            if live == hubk:
                tally["by_rule"] = tally.get("by_rule", 0) + 1
                tally["web_key"] = tally.get("web_key", 0) + 1
                continue
        if hubk == live:
            tally["agree"] += 1
            continue
        e = by_ref.get(v.ref) or by_ch.get("%s.%d" % (v.book, v.chapter))
        if e is not None and e.relation == "tvtms":
            e.used += 1
        if e is None and any(k.split(".")[0] in NOT_HUB_BOOKS for k in live):
            # the live key is WEB's own Greek Daniel or Esther (key books 84, 85), which the hub numbers as Daniel,
            # Esther, its Additions, the Song of the Three, Susanna and Bel (TVTMS): no content claim to compare
            tally["by_rule"] = tally.get("by_rule", 0) + 1
            tally["key_book"] = tally.get("key_book", 0) + 1
            continue
        if e is None and pack_keyed and m.how == "tvtms" and v.origin != PACK_OWN:
            # `swete-tests`: a QuantForge verse of Swete, whose pack key reads Swete's numbers as Rahlfs's (TVTMS's
            # KJV-row Greek notes) or as the KJV's; TVTMS's tests read Swete's own inventory, and its row stands
            tally["by_rule"] = tally.get("by_rule", 0) + 1
            tally["swete_tests"] = tally.get("swete_tests", 0) + 1
            continue
        extra = set(hubk) - set(live)
        if (e is None and title_in_v1 and set(live) <= set(hubk) and len(extra) == 1
                and next(iter(extra)).startswith("Ps.") and next(iter(extra)).endswith(".0")):
            tally["by_rule"] = tally.get("by_rule", 0) + 1
            continue
        ok = e is not None
        tally["settled" if ok else "disagree"] += 1
        out.append({"scheme": sch.id, "ref": v.ref, "hub": hubk, "live": live, "how": m.how, "settled": ok,
                    "units": [unit_ref(t.unit) + (":" + t.part if t.part else "") for t in m.targets],
                    "by": None if e is None else "%s:%d %s" % (sch.id, e.line, e.relation),
                    "approx": v.approx})
    for e in exceptions:
        if e.relation == "tvtms" and e.used == 0:
            raise HubError("%s exceptions line %d (%s): no disagreement to settle" % (sch.id, e.line, e.ref))
    return out, tally


# --------------------------------------------------------------------------------------------- points


CREDITS = [
    T.CREDIT + ". Changes: read verse by verse into andcross's hub (the Standard's references as hk numbers, Psalm "
    "titles as verse 0, Esther split into Esther 1:1–10:3 and its Additions 10:4–16:24 as the KJV prints them), with "
    "andcross's reviewed exceptions per Bible (tools/versification/README.md, \"The verse hub\").",
    "King James Version (1769, with the Apocrypha), public domain: the hub's verses.",
    "Psalm 151: the World English Bible's verse numbers (public domain).",
    "3–4 Maccabees, the Psalms of Solomon, 1 Enoch and the Odes: verse numbers as series-data/scripture/"
    "lxx-versification.tsv has them "
    "(Rahlfs's numbering from SIL Global's lxx.vrs, libpalaso, MIT License; Charles's 1 Enoch, 1917, public domain), "
    "standing in for the Lexham English Septuagint's.",
]


def hub_payloads(hub: Hub, inputs: Dict[str, Any]) -> List[Dict[str, Any]]:
    pts = []
    counts: Dict[str, int] = {}
    for u in hub.sorted_units():
        kind, source = hub.units[u]
        counts[kind] = counts.get(kind, 0) + 1
        ref = unit_ref(u)
        hk = hk_of(u)
        # vk: the verse number of the unit (hk // 100), so a hub verse is found by number (D1's records_vk). A
        # subverse shares its verse's; a title is verse 0; the hub-only books 86–88 have one too.
        pts.append({"record": "hub_verse", "key": "%s:%s" % (HUB, ref), "ref": ref, "hk": hk, "vk": hk // 100,
                    "book": u[0], "chapter": u[1], "verse": u[2], "sub": u[3], "kind": kind, "source": source})
    present = [b for b in HUB_BOOKS if b in hub.book_source]
    books = [{"book": b, "n": BOOK_NO[b], "ord": i, "source": hub.book_source[b],
              "group": "nt" if b in NT else "lxx" if b in HUB_ONLY else "ot" if KEY_BOOKS.index(b) < 39 else "apocrypha"}
             for i, b in enumerate(present)]
    pts.append({
        "record": "hub_meta", "key": "%s:meta" % HUB, "format": FORMAT,
        "rule": "hk = vk × 100 + sub; vk = book × 1000000 + chapter × 1000 + verse, the corpus's verse key and its book "
                "numbers. sub 0 is the whole verse, 1–99 its subverses. A Psalm title is verse 0. A hub_verse's vk is "
                "hk // 100 (its subverses share it). Books 84 (DanGr) and "
                "85 (EsthGr) are key books but no hub books; 86–88 are the hub's own (PssSol, 1En, Odes).",
        "kinds": {"verse": "a verse of the Standard (the KJV's numbering)", "title": "a Psalm's title, verse 0",
                  "subverse": "text the Standard keeps after a verse as its own unit (the Greek's extras)"},
        "books": books, "counts": dict(sorted(counts.items())), "inputs": inputs, "credits": CREDITS,
    })
    return pts


def to_points(payloads: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = [{"id": str(uuid.uuid5(POINT_NS, p["key"])), "payload": p} for p in payloads]
    out.sort(key=lambda p: p["id"])
    if len({p["id"] for p in out}) != len(out):
        raise HubError("two records share a point id")
    return out


class HubFail(Exception):
    def __init__(self, report: Dict[str, Any], errors: List[str], unsettled: List[Dict[str, Any]],
                 unexplained: List[Dict[str, Any]]):
        super().__init__("the verse hub fails its checks")
        self.report, self.errors, self.unsettled, self.unexplained = report, errors, unsettled, unexplained


def hub_compose(tv: T.Tvtms, hub: Hub, kjv: Scheme, web: Scheme) -> Compose:
    """TVTMS's reading of the KJV (for the Apocrypha) and of the WEB (for Psalm 151), each read as any other Bible:
    the way back from the Standard to the numbers the hub keeps. 3–4 Maccabees need none: the Standard numbers them
    as Rahlfs does (TVTMS's NRSV, Latin and Greek columns), and so does the hub."""
    k, _ = map_scheme(tv, hub, Scheme("kjv-as-read", kjv.resource, kjv.verses, kjv.inputs, kjv.live_name), [])
    w, _ = map_scheme(tv, hub, Scheme("web-as-read", web.resource, web.verses, web.inputs, web.live_name), [])
    return Compose([(k, APOCRYPHA - set(WEB_BOOKS) - set(LES_KEY_BOOKS)), (w, set(WEB_BOOKS))])


def produce(tv: T.Tvtms, hub: Hub, schemes: List[Scheme], exc_paths: Dict[str, Path], inputs: Dict[str, Any],
            kjv: Scheme, web: Scheme, strict: bool = True) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    payloads: List[Dict[str, Any]] = []
    compose = hub_compose(tv, hub, kjv, web)
    kjv_words = {(v.book, v.chapter, v.verse): v.words or 0 for v in kjv.verses if v.book == "Ps"}
    report: Dict[str, Any] = {"hub": {}, "schemes": {}, "disagreements": [], "unexplained": []}
    errors: List[str] = []
    # the WEB's own table first: the live key's 3–4 Maccabees numbers are the WEB's (key_moves)
    web_mapped, _ = map_scheme(tv, hub, web, read_exceptions(exc_paths.get("web", EXCEPTIONS_DIR / "web.tsv")),
                               compose, kjv_words)
    moves = key_moves(web_mapped)
    cross: Dict[str, Dict[str, Any]] = {}
    names = bible_names()
    for sch in schemes:
        sch.name = sch.name or names.get(sch.id)
    # the Bibles whose lettered verses add hub subverses go first, so every other scheme can name them
    for sch in sorted(schemes, key=lambda x: (x.id not in LETTERING, x.id)):
        path = exc_paths.get(sch.id, EXCEPTIONS_DIR / ("%s.tsv" % sch.id))
        excs = read_exceptions(path)
        mapped, diag = map_scheme(tv, hub, sch, excs, compose, kjv_words, moves)
        if sch.id in PACK_KEYED:
            # the cross-check: TVTMS's own reading of the verses that took the pack's key, counted and sampled
            alone, _ = map_scheme(tv, hub, sch, [], compose, kjv_words, moves, pack_keys=False)
            differ = [(m.verse.ref, [unit_ref(t.unit) for t in m.targets], [unit_ref(t.unit) for t in a.targets])
                      for m, a in zip(mapped, alone) if m.how == "pack-key"
                      and sorted({key_ref(t.unit) for t in m.targets}) != sorted({key_ref(t.unit) for t in a.targets})]
            cross[sch.id] = {"pack_key": sum(1 for m in mapped if m.how == "pack-key"), "tvtms_differs": len(differ),
                             "tvtms_differs_sample": [{"ref": r, "pack": pk, "tvtms": tk} for r, pk, tk in differ[:40]]}
        for m in mapped:
            for t in m.targets:
                if t.unit not in hub.units:
                    errors.append("%s %s: maps to %s, which the hub lacks" % (sch.id, m.verse.ref, unit_ref(t.unit)))
        unexplained = [m for m in mapped if m.how == "unexplained"]
        rows = rows_of(sch, mapped, hub) if not errors else []
        errors += check_rows(rows, hub, sch)
        dis, tally = compare_live(sch, mapped, excs, bool(diag["title_in_v1"] and diag["title_in_v1"]["holds_title"]),
                                  moves, sch.id in PACK_KEYED)
        rel: Dict[str, int] = {}
        for r in rows:
            rel[r["relation"]] = rel.get(r["relation"], 0) + 1
        how: Dict[str, int] = {}
        for m in mapped:
            how[m.how] = how.get(m.how, 0) + 1
        trad = T.section_traditions(tv, inventory(sch.verses, any(v.book == "Esth" for v in sch.verses)))
        follows = [{"section": s.title, "follows": cols, "undecided": und} for s, cols, und in trad
                   if not any(c.startswith("Eng") for c in cols)]
        if not sch.name:
            raise HubError("%s: no name (translations.json, licensed-editions.json or PACK_NAMES)" % sch.id)
        meta = {"name": sch.name, "title": scheme_title(sch.name),
                "resource": sch.resource, "rows": len(rows), "relation": dict(sorted(rel.items())),
                "verses": len(sch.verses), "how": dict(sorted(how.items())), "live": sch.live_name,
                "live_check": tally, "books": sorted({v.book for v in sch.verses}, key=lambda b: KEY_ORDER.get(b, 999)),
                "titles": any(v.kind == "title" or v.verse == 0 for v in sch.verses),
                "sections_not_english": follows, "title_in_v1": diag["title_in_v1"], "inputs": sch.inputs,
                "exceptions": {"rows": len(excs), "sha256": sha256_file(path) if path.exists() else None}}
        if sch.id in cross:
            meta["cross_check"] = {k: v for k, v in cross[sch.id].items() if not k.endswith("_sample")}
        rid = SCHEME_PREFIX + sch.id
        for r in rows:
            key = "%s:%s:%d" % (rid, r["ref"], r["ord"]) if r["ref"] is not None else "%s:absent:%s" % (rid, r["hub"])
            payloads.append(dict(r, record="scheme_map", key=key))
        payloads.append(dict(meta, record="scheme_meta", key="%s:meta" % rid, scheme=sch.id))
        report["schemes"][sch.id] = dict(meta, cross_sample=cross.get(sch.id, {}).get("tvtms_differs_sample", []),
                                         undecided=len(diag["undecided"]),
                                         undecided_sample=diag["undecided"][:20],
                                         none_passed=len(diag["none_passed"]),
                                         none_passed_sample=diag["none_passed"][:20],
                                         disagreements=len(dis), unsettled=sum(1 for d in dis if not d["settled"]),
                                         unexplained=len(unexplained))
        report["disagreements"] += dis
        report["unexplained"] += [{"scheme": sch.id, "ref": m.verse.ref, "note": m.note, "live": m.verse.live}
                                  for m in unexplained]
    hubp = hub_payloads(hub, inputs)
    hubp[-1]["apocrypha_standard"] = [{"kjv": k, "standard": s} for k, s in compose.pairs]
    # where hk / 100 is not the verse key: the WEB's 3–4 Maccabees numbers that the hub (Rahlfs) puts elsewhere
    hubp[-1]["key_moved"] = [{"key": k, "vk": key_vk(k), "hub": moves[k]} for k in sorted(moves, key=key_sort)]
    payloads = hubp + payloads
    report["hub"] = hubp[-1]["counts"]
    report["errors"] = errors
    unsettled = [d for d in report["disagreements"] if not d["settled"]]
    if strict and (errors or unsettled or report["unexplained"]):
        raise HubFail(report, errors, unsettled, report["unexplained"])
    return to_points(payloads), report


# --------------------------------------------------------------------------------------------- inputs


def live_artifact(releases: str, ledger: Dict[str, Any], rid: str) -> Tuple[str, Dict[str, Any]]:
    led = ledger["resources"].get(rid)
    if not led or not led.get("live_version"):
        raise HubError("%s is not live" % rid)
    art = os.path.join(releases, led["live_release"], led["live_artifact"])
    if not os.path.exists(art):
        raise HubError("%s: not on this host (release %s)" % (art, led["live_release"]))
    index = [(pid, h, hv) for pid, (h, hv) in cr.read_index(art).items()]
    got = cr.content_hash(index)
    if got != led["live_content_hash"]:
        raise HubError("%s: content hash %s, the ledger's live %s is %s" % (art, got, rid, led["live_content_hash"]))
    return art, led


def counts_of(verses: List[SVerse]) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = {}
    for v in verses:
        if v.letter or v.verse == 0:
            continue
        c = out.setdefault(v.book, [])
        while len(c) < v.chapter:
            c.append(0)
        c[v.chapter - 1] = max(c[v.chapter - 1], v.verse_end)
    return out


def load_schemes(releases: str, ledger_path: str, original: Optional[Path], only: Optional[List[str]],
                 skip: List[str]) -> Tuple[List[Scheme], Dict[str, List[int]], Dict[str, Any], Scheme, Scheme]:
    ledger = cr.load_ledger(ledger_path)
    schemes: List[Scheme] = []
    web_books: Dict[str, List[int]] = {}
    web_input: Dict[str, Any] = {}
    bibles = sorted(r for r, e in ledger["resources"].items()
                    if r.startswith("bible:") and e.get("live_version") and r != "bible:books-index")
    for rid in bibles:
        sid = rid.split(":", 1)[1]
        wanted = (not only or sid in only) and sid not in skip
        if not wanted and sid not in ("web", "kjv"):
            continue
        art, led = live_artifact(releases, ledger, rid)
        verses = read_bible(art)
        inputs = {rid: {"version": led["live_version"], "content_hash": led["live_content_hash"]}}
        if sid == "web":
            web = Scheme(sid, rid, verses, inputs, "vk")
            c = counts_of(verses)
            web_books = {b: c[b] for b in WEB_BOOKS if b in c}
            web_input = inputs
        if sid == "kjv":
            kjv = Scheme(sid, rid, verses, inputs, "vk")
        if wanted:
            schemes.append(Scheme(sid, rid, verses, inputs, "vk"))
    if original is not None:
        layers = read_original(original)
        osha = sha256_file(original)
        for sid in ("hebrew-mt", "swete", "swete-og", "gnt"):
            if (only and sid not in only) or sid in skip:
                continue
            schemes.append(Scheme(sid, "app-pack:original", layers.get(sid, []), {"original.sqlite": osha}, "verse_key"))
    return schemes, web_books, web_input, kjv, web


# USFM book codes -> the key's books, as build_corpus.py's USFM_TO_OSIS (ESG, the Greek Esther with its additions in
# place, as the WEB's override has it: EsthGr).
USFM_OSIS = dict(pair.split(":") for pair in """GEN:Gen EXO:Exod LEV:Lev NUM:Num DEU:Deut JOS:Josh JDG:Judg RUT:Ruth
1SA:1Sam 2SA:2Sam 1KI:1Kgs 2KI:2Kgs 1CH:1Chr 2CH:2Chr EZR:Ezra NEH:Neh EST:Esth JOB:Job PSA:Ps PRO:Prov ECC:Eccl SNG:Song
ISA:Isa JER:Jer LAM:Lam EZK:Ezek DAN:Dan HOS:Hos JOL:Joel AMO:Amos OBA:Obad JON:Jonah MIC:Mic NAM:Nah HAB:Hab ZEP:Zeph
HAG:Hag ZEC:Zech MAL:Mal MAT:Matt MRK:Mark LUK:Luke JHN:John ACT:Acts ROM:Rom 1CO:1Cor 2CO:2Cor GAL:Gal EPH:Eph PHP:Phil
COL:Col 1TH:1Thess 2TH:2Thess 1TI:1Tim 2TI:2Tim TIT:Titus PHM:Phlm HEB:Heb JAS:Jas 1PE:1Pet 2PE:2Pet 1JN:1John 2JN:2John
3JN:3John JUD:Jude REV:Rev TOB:Tob JDT:Jdt ESG:EsthGr WIS:Wis SIR:Sir BAR:Bar S3Y:PrAzar SUS:Sus BEL:Bel 1MA:1Macc
2MA:2Macc 1ES:1Esd MAN:PrMan 2ES:2Esd PS2:AddPs 3MA:3Macc 4MA:4Macc DAG:DanGr LJE:EpJer""".split())
LICENSED_FORMAT = "andcross-licensed-inventory/1"


def licensed_verse(book: str, chapter: str, vid: str) -> str:
    """An inventory's verse id within its chapter (`16`, a combined `20-21`, API.Bible's `20-NUM.1.21`) -> a scheme
    reference (`Num.1.20`, `Num.1.20-Num.1.21`)."""
    b = USFM_OSIS.get(book)
    if b is None:
        raise HubError("licensed inventory: book %r" % book)
    first, _, last = vid.partition("-")
    if not first.isdigit() or (last and not last.rsplit(".", 1)[-1].isdigit()):
        raise HubError("licensed inventory: %s %s verse %r" % (book, chapter, vid))
    ref = "%s.%s.%s" % (b, chapter, first)
    return ref + ("-%s.%s.%s" % (b, chapter, last.rsplit(".", 1)[-1]) if last else "")


def load_licensed(directory: Path, only: Optional[List[str]], skip: List[str]) -> List[Scheme]:
    """The licensed editions' schemes from their cached inventories (tools/versification/licensed_inventory.py):
    verse numbers only, no text, so no live key and no word counts. Each is mapped by TVTMS and exceptions alone."""
    out: List[Scheme] = []
    for path in sorted(directory.glob("*.json")):
        inv = json.loads(path.read_text(encoding="utf-8"))
        if inv.get("format") != LICENSED_FORMAT:
            raise HubError("%s: not a licensed inventory (%s)" % (path, inv.get("format")))
        sid = inv["edition"].split(":", 1)[1]
        if (only and sid not in only) or sid in skip:
            continue
        verses: List[SVerse] = []
        seq = 0
        for book in inv["books"]:
            for ch in sorted(inv["books"][book], key=int):
                for vid in inv["books"][book][ch]:
                    seq += 1
                    verses.append(SVerse(licensed_verse(book, ch, vid), "verse", None, [], seq))
        verses.sort(key=lambda v: (KEY_ORDER.get(v.book, 999), v.seq))
        inputs = {inv["edition"]: {"provider": inv["provider"], "provider_version_id": inv["provider_version_id"],
                                   "fetched": inv["fetched"], "endpoints": inv["endpoints"],
                                   "inventory_sha256": sha256_file(path)}}
        out.append(Scheme(sid, inv["edition"], verses, inputs, "none"))
    return out


def write_jsonl(path: Path, points: List[Dict[str, Any]]) -> None:
    with io.open(str(path) + ".part", "w", encoding="utf-8", newline="\n") as f:
        for p in points:
            f.write(json.dumps(p, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    os.replace(str(path) + ".part", path)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--releases", default=os.environ.get("ANDCROSS_CONTENT_RELEASES"))
    ap.add_argument("--ledger", default="")
    ap.add_argument("--tvtms", default=os.environ.get("ANDCROSS_TVTMS"), help="the local TVTMS file (env ANDCROSS_TVTMS)")
    ap.add_argument("--original", default=os.environ.get("ANDCROSS_ORIGINAL_PACK"),
                    help="the original-language pack's original.sqlite (- leaves its layers out)")
    ap.add_argument("--abp-exceptions", help="the ABP's exceptions file (never committed)")
    ap.add_argument("--licensed", help="the licensed editions' cached inventories (licensed_inventory.py; never "
                                       "committed): their schemes, for releases only")
    ap.add_argument("--scheme", action="append", help="only these schemes (repeatable)")
    ap.add_argument("--skip", action="append", default=[], help="leave this scheme out (repeatable)")
    ap.add_argument("--with", dest="with_", action="append", default=[],
                    help="another producer's points of the collection, written out with these (lxx-kjv's)")
    ap.add_argument("--report-only", action="store_true", help="write the report and the points even when checks fail")
    a = ap.parse_args(argv)
    if not a.releases:
        raise SystemExit("--releases or ANDCROSS_CONTENT_RELEASES is required")
    if not a.tvtms:
        raise SystemExit("--tvtms or ANDCROSS_TVTMS is required (the original pack's stepbible/%s)" % T.FILENAME)
    if not a.original:
        raise SystemExit("--original or ANDCROSS_ORIGINAL_PACK is required (- leaves the pack's layers out)")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        tv = T.Tvtms(Path(os.path.expanduser(a.tvtms)))
        original = None if a.original == "-" else Path(os.path.expanduser(a.original))
        if original is not None and not original.exists():
            raise HubError("%s is not on this host (--original - leaves its layers out)" % original)
        schemes, web_books, web_input, kjv, web = load_schemes(a.releases, a.ledger, original, a.scheme, a.skip)
        if a.licensed:
            schemes += load_licensed(Path(os.path.expanduser(a.licensed)), a.scheme, a.skip)
        hub = build_hub(tv, read_counts(KJV_TSV), read_counts(LXX_TSV), web_books,
                        [(v.book, v.chapter) for v in kjv.verses if v.kind == "title"],
                        [(v.book, v.chapter) for v in web.verses if v.kind == "title"])
        exc_paths: Dict[str, Path] = {}
        if a.abp_exceptions:
            exc_paths["abp"] = Path(os.path.expanduser(a.abp_exceptions))
        inputs = {"tvtms": {"sha256": tv.sha256, "commit": T.COMMIT}, "kjv-versification.tsv": sha256_file(KJV_TSV),
                  "lxx-versification.tsv": sha256_file(LXX_TSV), "web": web_input, "kjv": kjv.inputs}
        points, report = produce(tv, hub, schemes, exc_paths, inputs, kjv, web, strict=not a.report_only)
    except T.TvtmsError as e:
        raise SystemExit("TVTMS: %s" % e)
    except HubError as e:
        raise SystemExit(str(e))
    except HubFail as f:
        (out / "hub.report.json").write_text(json.dumps(f.report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        lines = ["the verse hub fails its checks (all of them in %s):" % (out / "hub.report.json")]
        lines += ["  error: %s" % e for e in f.errors[:40]]
        lines += ["  unexplained: %s %s (%s)" % (u["scheme"], u["ref"], u["note"]) for u in f.unexplained[:40]]
        lines += ["  disagrees: %s %s hub %s live %s" % (d["scheme"], d["ref"], d["hub"], d["live"])
                  for d in f.unsettled[:60]]
        lines.append("  totals: %d errors, %d unexplained, %d unsettled disagreements" % (
            len(f.errors), len(f.unexplained), len(f.unsettled)))
        raise SystemExit("\n".join(lines))
    extra = []
    for w in a.with_:
        with open(w, encoding="utf-8") as fh:
            extra += [json.loads(line) for line in fh if line.strip()]
    allp = sorted(points + extra, key=lambda p: p["id"])
    if len({p["id"] for p in allp}) != len(allp):
        raise SystemExit("--with: two points share an id")
    write_jsonl(out / "versification.points.jsonl", allp)
    (out / "hub.report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("hub %s -> %s" % (json.dumps(report["hub"]), out / "versification.points.jsonl"))
    for sid, s in report["schemes"].items():
        print("  %-10s %6d rows  %s  live %s" % (sid, s["rows"], json.dumps(s["relation"]), json.dumps(s["live_check"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
