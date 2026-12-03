#!/usr/bin/env python3
"""The cross-reference echo producer: the words a cross-reference's two verses share, as a points file.

When the reader opens a cross-reference, the app marks the words the referenced verse shares with the reader's verse.
This producer decides which pairs earn that, and which words: it writes the registry's file collection `crossref_echo`
(content registry, resource `crossrefs:echo`), which release tooling releases with
`build --from-file crossref_echo=PATH`. The shapes are in the content contract, §19 (docs/data/content-contract.md).

The rule (specification v1/v2; v2 the same day):

  A pair (from verse, to verse or range) gets echo rows only if the two share at least two content lemmas, or one
  rare content lemma.

  - Content lemma: a noun, verb, adjective or proper name (CONTENT below), never an article, particle, conjunction,
    preposition or pronoun. Read from the original pack's lexicon.pos; where an entry has none, from the word's morph.
  - The stop-list (echo_stoplist.tsv: be, say/speak, all, do/make, give, go, come, have) doesn't count toward the two.
    A stop-listed lemma could still pass as the one rare lemma; none is rare. A passing pair keeps its rows.
  - Rare: the lemma occurs in at most 0.25 % of its testament's verses, rounded (RARE_SHARE): 58 of the Hebrew Bible's
    23,261 verses (lexicon.count_ot), 20 of the Greek NT's 7,949 (count_nt), 71 of the Septuagint's 28,577
    (count_lxx).
  - Same-testament pairs compare within a layer: Hebrew with Hebrew (`hb`), the NT's Greek with itself (`gnt`).
  - A pair across the testaments compares through the Septuagint (`lxx`): the OT verse's Septuagint verses (the pack's
    `lxx` layer, through verse_key), their Greek lemmas, against the NT verse's. A Greek lemma met that way is rare by
    its NT count (LXX_RARE): the word the reader sees marked in the NT verse is that lemma, and the NT count is the one
    the reader's own word study shows. So is a pair with an Apocrypha verse (Greek only); between two OT or Apocrypha
    verses, by the Septuagint's count.
  - An OT↔NT pair that fails that takes a second pass, the same rule on the Hebrew side (`hebrew`): the NT verse's Greek
    lemmas against the OT verse's Hebrew, through the lexicon link (Bridge.dict: the Hebrew lemmas a Greek lemma
    regularly renders in the Septuagint), one to one. A link is rare by its Greek lemma's NT count. Matthew's quotations
    that follow the Hebrew pass here (Matt 2:15 → Hos 11:1: son, Egypt, call).
  - A range target within one chapter takes the union of its verses' lemmas; each echoed lemma gets a row per verse of
    the range that has it. A range wider than one chapter is judged verse by verse: only the verses that pass the rule
    alone against the from verse keep rows.

An echo row names each side's lemma (the original pack's lexicon ids). Within a language they are the same id. Across
the testaments the NT side is the Greek lemma and the OT side the Hebrew lemma of that verse that the Greek renders
(the bridge: IBM Model 1 over every OT verse and its Septuagint, class Bridge). With no such Hebrew lemma the OT side
keeps the Greek id (`lemma_lxx` names the Greek either way). A `hebrew` row names the NT side's Greek and the OT
side's Hebrew.

Word positions: for each verse of a passing pair, where the English of the BSB and the KJV renders each echoed lemma,
as UTF-16 ranges over the pack's own verse text (`passages.content`):

  - KJV: the pack's tagged_english words (the KJV's own Strong's tagging), in order, placed on the KJV text;
  - BSB: the Berean tables (pipelines/crossrefs/berean_tables.py): each English phrase and the
    original words it renders, placed on the BSB text (the tables' own offsets where the text is the publisher's, the
    phrase's words in order where the pack has corrected it).

A lemma matches an English word by its Strong's number (the base number: H7225, G2316).

  python3 -I pipelines/crossrefs/crossref_echo.py --original ORIGINAL.sqlite --bundle BUNDLE-APP.sqlite \\
      --bsb-tables BSB_TABLES.tsv --out build/crossref-echo

Writes <out>/crossref_echo.points.jsonl (ascending point id) and <out>/crossref_echo.report.json (every count, the
alignment rates and the sample pairs). Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import random
import re
import sqlite3
import sys
import uuid
import zlib
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

HERE = Path(__file__).resolve().parent
BT_DIR = HERE

FORMAT = "andcross-crossref-echo/1"
POINT_NS = uuid.uuid5(uuid.NAMESPACE_URL, "https://andcross.studio/content/crossref-echo")
KEY = "crossrefs:echo"
MIN_SHARED = 2          # content lemmas a pair must share, unless one of them is rare
RARE_SHARE = 0.0025     # rare: in at most this share of its testament's verses (rounded to a whole verse)
LXX_RARE = "nt"         # a Greek lemma met through the Septuagint is rare by its NT count (module docstring)
BRIDGE_ITERATIONS = 5  # the Hebrew a Greek lemma renders (class Bridge)
BRIDGE_MIN_POST = 0.5
NULL = 0               # Bridge's empty word (no lexicon id is 0)
DICT_MIN_COUNT = 3.0   # the Hebrew-side pass's lexicon link (Bridge.dict)
DICT_MIN_SHARE = 0.1
STOPLIST = HERE / "echo_stoplist.tsv"
HEBREW_SAMPLE_SEED = 20261202
TRANSLATIONS = ("bsb", "kjv")
SAMPLES = [("Matt.2.15", "Hos.11.1"), ("Heb.7.1", "Gen.14.18"), ("John.1.1", "Gen.1.1"), ("Gen.1.1", "John.1.1"),
           ("Matt.1.23", "Isa.7.14"), ("Rom.4.3", "Gen.15.6")]

# The lexicon's part-of-speech tags that make a content lemma: a noun (N, N-M, N-PRI, …), verb (V) or adjective (A,
# A-NUI, …) of Hebrew (H:), Aramaic (A:) or Greek (G:), and every name (N:). Not ADV/Adv, Prep, Conj, PRT, D, P-*, R,
# T, INJ/Intj, COND/Cond, Neg, Intg, DemP, RelP, Part, Prefix, Suffix, Punct. A tag of several parts ("G:A / G:ADV",
# "H:N-M / H:A") is content when one part is.
CONTENT_TAG = re.compile(r"(?:N|V|A)(?:-|$)")
# A word whose entry has no tag (the Septuagint's own entries): its morph code, the same letters (N-GSM, V-AAI-3S, A-…).
CONTENT_MORPH = re.compile(r"(?:N|V|A)(?:-|$)")
# English words a tagged word's span carries at its edges (the KJV's "the Son", "he that acknowledgeth", the BSB's
# "Then Melchizedek", "will be with child", "will give birth to"): trimmed, so the echo marks the word itself. A span of
# nothing but these keeps them all ("was" for εἰμί), except an article alone (the KJV's "the" tagged as θεός in "the
# most high God"), which is not marked.
LEAD = {"a", "an", "the", "of", "to", "in", "into", "unto", "by", "for", "with", "from", "and", "that", "which",
        "who", "he", "she", "it", "they", "we", "ye", "you", "i", "thou", "shall", "shalt", "will", "wilt", "would",
        "do", "did", "doth", "be", "is", "was", "were", "are", "been", "hath", "have", "has", "had", "as", "my", "his",
        "her", "their", "our", "your", "thy", "not", "him", "them", "me", "us", "on", "upon", "at", "then", "so",
        "but", "now", "also", "there", "this", "these", "those", "its", "let", "may", "might", "can", "could", "out",
        "over", "under", "through", "before", "after", "about", "against", "among", "between", "when", "if"}
TRAIL = {"a", "an", "the", "of", "to", "in", "into", "unto", "by", "for", "with", "from", "on", "upon", "at", "up",
         "out", "him", "her", "them", "it", "me", "us", "you"}
ARTICLES = {"a", "an", "the"}

# The Strong's numbers the English taggings use where the pack's lexicon (STEPBible's) numbers a lemma otherwise: the
# pack's number -> the others an English word may carry for it. The BSB's are every pair that stands unmatched in the
# same verse in at least 20 verses and half the pack lemma's unmatched verses (the tables against the pack, 2026-12-02;
# G3165 -> G1473, a pronoun, is left out); the KJV's are the TR numbering's forms of εἰμί (G2258 ἦν, G2076 ἐστί, …).
STRONGS_ALIASES = {
    "G1492": ("G3708",), "G6063": ("G1492",), "G3004": ("G2036",), "G757": ("G756",), "G3441": ("G3440",),
    "G4413": ("G4412",), "G3700": ("G3708",), "G4483": ("G2046",), "G681": ("G680",), "H1840": ("H1841",),
    "H2895": ("H2896",), "G1511": ("G1510",),
    "G1510": ("G1511", "G1488", "G1498", "G1526", "G2070", "G2071", "G2075", "G2076", "G2252", "G2258", "G2468",
              "G5600", "G5607"),
}

OT, NT, AP = "ot", "nt", "ap"


# ---------------------------------------------------------------- small helpers

def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def testament(vk: int) -> str:
    b = vk // 1000000
    return OT if b <= 39 else NT if b <= 66 else AP


def strongs_base(s: Optional[str]) -> Optional[str]:
    """'H0430G' -> 'H430'; 'G2316' -> 'G2316'; an andcross supplemental id ('XG01016') or none -> None."""
    m = re.match(r"([HG])0*(\d+)", s or "")
    return "%s%d" % (m.group(1), int(m.group(2))) if m else None


def pos_content(pos: Optional[str]) -> Optional[bool]:
    """True/False from a lexicon tag; None when the entry has none (decide by the word's morph)."""
    if not pos or not pos.strip():
        return None
    for part in re.split(r"\s*(?:/|\+)\s*", pos):
        lang, _, tag = part.strip().partition(":")
        if not tag:
            continue
        if lang == "N" or (lang in ("H", "A", "G") and CONTENT_TAG.match(tag)):
            return True
    return False


def gnt_in_na(flags: str) -> bool:
    """A TAGNT word printed in NA27/28: its type has a capital N ('' is NKO, the commonest)."""
    return flags == "" or "N" in flags


def u16(s: str) -> List[int]:
    """UTF-16 offset of every code point index of s (and of len(s))."""
    out, n = [], 0
    for ch in s:
        out.append(n)
        n += 2 if ord(ch) > 0xFFFF else 1
    out.append(n)
    return out


def point(key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": str(uuid.uuid5(POINT_NS, key)), "payload": dict(payload, key=key)}


# ---------------------------------------------------------------- the original pack

class Original:
    """The original pack's lexicon, each verse's content lemmas, and its key verses (verse_key)."""

    def __init__(self, path: Path):
        db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        meta = dict(db.execute("SELECT key, value FROM meta"))
        self.meta = {k: meta.get(k) for k in ("packId", "packVersion", "lexiconVersion", "schemaVersion")}
        self.lex: Dict[int, Tuple[str, Optional[str], Optional[bool], int, int, int]] = {}
        for lid, lang, strongs, pos, cot, cnt, clxx in db.execute(
                "SELECT id, lang, strongs, pos, count_ot, count_nt, count_lxx FROM lexicon"):
            self.lex[lid] = (lang, strongs_base(strongs), pos_content(pos), cot, cnt, clxx)
        morph = dict(db.execute("SELECT id, code FROM morph"))
        self.layer_verses = dict(db.execute("SELECT layer, count(*) FROM verse GROUP BY layer"))
        self.rare_max = {layer: int(round(n * RARE_SHARE)) for layer, n in self.layer_verses.items()}
        # content lemmas per verse id, in first-occurrence order
        self.verse_lemmas: Dict[int, List[int]] = {}
        self.verse_layer: Dict[int, str] = {}
        self.stats: Counter = Counter()
        for vid, layer, blob in db.execute("SELECT id, layer, words FROM verse"):
            self.verse_layer[vid] = layer
            seen: Dict[int, None] = {}
            for line in zlib.decompress(blob, -15).decode("utf-8").split("\n"):
                f = line.split("\t")
                if len(f) < 6 or not f[2]:
                    continue
                lid = int(f[2])
                if layer == "gnt" and not gnt_in_na(f[5]):
                    self.stats["gnt words outside NA27/28 (skipped)"] += 1
                    continue
                c = self.lex[lid][2]
                if c is None:
                    code = morph.get(int(f[3]), "") if f[3] else ""
                    c = bool(CONTENT_MORPH.match(code)) or f[5] == "morpheus-proper"
                    self.stats["words decided by morph"] += 1
                if c:
                    seen.setdefault(lid)
            self.verse_lemmas[vid] = list(seen)
        self.key_verses: Dict[str, Dict[str, List[int]]] = defaultdict(lambda: defaultdict(list))
        for key_ref, vid, ordn in db.execute("SELECT key_ref, verse_id, ord FROM verse_key ORDER BY key_ref, ord"):
            self.key_verses[key_ref][self.verse_layer[vid]].append(vid)
        self.lxx_gap = {k for (k,) in db.execute("SELECT key_ref FROM lxx_gap")}
        self.tagged: Dict[str, List[Tuple[str, List[str]]]] = {}
        for key_ref, blob in db.execute("SELECT key_ref, words FROM tagged_english WHERE translation='kjv'"):
            words = []
            for line in zlib.decompress(blob, -15).decode("utf-8").split("\n"):
                f = line.split("\t")
                if len(f) >= 2 and f[0].strip():
                    nums = [b for b in (strongs_base(s) for s in re.split(r"[\s,]+", f[1])) if b]
                    words.append((f[0].strip(), nums))
            self.tagged[key_ref] = words
        db.close()

    def lemmas(self, key_ref: str, layer: str) -> List[int]:
        out: Dict[int, None] = {}
        for vid in self.key_verses.get(key_ref, {}).get(layer, []):
            for lid in self.verse_lemmas[vid]:
                out.setdefault(lid)
        return list(out)

    def rare(self, lid: int, via: str, sides: Tuple[str, str]) -> bool:
        _, _, _, cot, cnt, clxx = self.lex[lid]
        if via == "hb":
            return cot <= self.rare_max["hb"]
        if via == "gnt":
            return cnt <= self.rare_max["gnt"]
        if NT in sides and LXX_RARE == "nt":
            return cnt <= self.rare_max["gnt"]
        return clxx <= self.rare_max["lxx"]


class Bridge:
    """Greek -> Hebrew: which Hebrew lemma of an OT verse a Greek lemma of its Septuagint renders. IBM Model 1
    (BRIDGE_ITERATIONS rounds of EM) over every key verse that has both, its content lemmas as sets, the Greek generated
    from the verse's Hebrew lemmas or from no word (NULL, so a Greek word the Hebrew lacks, the copula εἰμί of a
    nominal clause, finds no Hebrew rather than the likeliest bystander). In a verse, the Greek lemma takes the Hebrew
    lemma of highest posterior when that is no NULL and at least BRIDGE_MIN_POST."""

    def __init__(self, orig: Original):
        verses = []
        for key_ref in sorted(orig.key_verses):
            layers = orig.key_verses[key_ref]
            if "hb" in layers and "lxx" in layers:
                hs, gs = orig.lemmas(key_ref, "hb"), orig.lemmas(key_ref, "lxx")
                if hs and gs:
                    verses.append((gs, hs + [NULL]))
        t: Dict[Tuple[int, int], float] = {}
        for gs, hs in verses:
            for g in gs:
                for h in hs:
                    t[(g, h)] = 1.0
        for _ in range(BRIDGE_ITERATIONS):
            count: Dict[Tuple[int, int], float] = defaultdict(float)
            total: Dict[int, float] = defaultdict(float)
            for gs, hs in verses:
                for g in gs:
                    z = sum(t[(g, h)] for h in hs)
                    for h in hs:
                        c = t[(g, h)] / z
                        count[(g, h)] += c
                        total[h] += c
            t = {k: v / total[k[1]] for k, v in count.items()}
        self.t = t
        # The lexicon link for the Hebrew-side pass: {Greek lemma: {Hebrew lemma: share}}, the Hebrew lemmas the last
        # round's expected counts give at least DICT_MIN_COUNT verses and DICT_MIN_SHARE of the Greek lemma's own
        # count (NULL's included), so a Greek word is linked only to the Hebrew it regularly renders.
        per_g: Dict[int, float] = defaultdict(float)
        for (g, _), c in count.items():
            per_g[g] += c
        self.dict: Dict[int, Dict[int, float]] = defaultdict(dict)
        for (g, h), c in count.items():
            if h != NULL and c >= DICT_MIN_COUNT and c / per_g[g] >= DICT_MIN_SHARE:
                self.dict[g][h] = c / per_g[g]

    def _posterior(self, g: int, hs: List[int]) -> List[Tuple[float, int]]:
        ps = [(self.t.get((g, h), 0.0), h) for h in hs + [NULL]]
        z = sum(p for p, _ in ps)
        return [(p / z, h) for p, h in ps] if z > 0 else []

    def link(self, greek: Iterable[int], hebrew: Iterable[int]) -> Dict[int, int]:
        """{Greek lemma: Hebrew lemma} for one verse, one to one (competitive linking): the pairs of highest posterior
        first, each Hebrew lemma taken once; a Greek lemma whose best was taken tries again over the Hebrew left."""
        gs, hs = sorted(set(greek)), sorted(set(hebrew))
        out: Dict[int, int] = {}
        for _ in range(2):
            left = [h for h in hs if h not in out.values()]
            cand = sorted(((p, -g, -h) for g in gs if g not in out
                           for p, h in self._posterior(g, left) if h != NULL and p >= BRIDGE_MIN_POST), reverse=True)
            for p, g, h in cand:
                g, h = -g, -h
                if g not in out and h not in out.values():
                    out[g] = h
        return out

    def lexical(self, greek: Iterable[int], hebrew: Iterable[int]) -> List[Tuple[int, int]]:
        """The Hebrew-side pass's links: (Greek, Hebrew) pairs of the lexicon link (self.dict) between an NT verse's
        Greek lemmas and an OT verse's Hebrew lemmas, one to one, the highest share first."""
        hs = set(hebrew)
        cand = sorted(((sh, -g, -h) for g in set(greek) for h, sh in self.dict.get(g, {}).items() if h in hs),
                      reverse=True)
        out: List[Tuple[int, int]] = []
        used_g: Set[int] = set()
        used_h: Set[int] = set()
        for _, g, h in cand:
            g, h = -g, -h
            if g not in used_g and h not in used_h:
                out.append((g, h))
                used_g.add(g)
                used_h.add(h)
        return sorted(out)


def read_stoplist(path: Path, orig: "Original") -> Set[int]:
    """echo_stoplist.tsv's lexicon ids, each checked against the pack: the entry must exist with the row's language and
    Strong's number, so a pack whose ids moved refuses the list instead of stopping other words."""
    out: Set[int] = set()
    rows = [l.split("\t") for l in path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    if not rows or rows[0][:3] != ["id", "lang", "strongs"]:
        raise SystemExit("%s: expected the header id, lang, strongs, lemma, gloss" % path)
    for r in rows[1:]:
        lid = int(r[0])
        lex = orig.lex.get(lid)
        if lex is None or lex[0] != r[1] or lex[1] != strongs_base(r[2]):
            raise SystemExit("%s: id %s is %s in this pack, not %s %s" % (path, r[0], lex and lex[:2], r[1], r[2]))
        out.add(lid)
    return out


# ---------------------------------------------------------------- the bundle: crossrefs and verse texts

def read_bundle(path: Path):
    db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    pairs: Dict[Tuple[int, int, int], Set[Tuple[int, int]]] = defaultdict(set)
    h = hashlib.sha256()
    for row in db.execute("SELECT from_vk, to_start, to_end, votes, source, kind FROM crossrefs "
                          "ORDER BY from_vk, to_start, to_end, source, kind"):
        h.update(("%d\t%d\t%d\t%d\t%d\t%d\n" % row).encode())
        pairs[(row[0], row[1], row[2])].add((row[4], row[5]))
    texts: Dict[str, Dict[int, Tuple[str, str]]] = {}
    for tr in TRANSLATIONS:
        texts[tr] = {vk: (ref, content) for ref, vk, content in db.execute(
            "SELECT p.ref, p.vk, p.content FROM passages p JOIN texts t ON t.id = p.text_id "
            "WHERE t.collection_id = ? AND p.kind = 'verse' AND p.vk IS NOT NULL", ("bible:" + tr,))}
    db.close()
    return pairs, h.hexdigest(), texts


# ---------------------------------------------------------------- English alignment

def _find(content: str, phrase: str, start: int) -> Optional[Tuple[int, int]]:
    """phrase in content at or after start, on word boundaries: exact, then ignoring case."""
    pat = r"(?<![\w’'])" + r"\s+".join(re.escape(w) for w in phrase.split()) + r"(?![\w])"
    for flags in (0, re.IGNORECASE):
        m = re.compile(pat, flags).search(content, start)
        if m:
            return m.start(), m.end()
    return None


def _trim(content: str, a: int, b: int) -> Optional[Tuple[int, int]]:
    """A span without the punctuation and the function words at its edges (LEAD, TRAIL); None for an article alone."""
    toks = [(a + m.start(), a + m.end(), m.group(0).lower()) for m in re.finditer(r"\w+(?:[’']\w+)*", content[a:b])]
    if not toks:
        return None
    i, j = 0, len(toks)
    while i < j - 1 and toks[i][2] in LEAD:
        i += 1
    while j - 1 > i and toks[j - 1][2] in TRAIL:
        j -= 1
    if j - i == 1 and toks[i][2] in ARTICLES:
        return None
    return toks[i][0], toks[j - 1][1]


def kjv_positions(content: str, words: List[Tuple[str, List[str]]], stats: Counter) -> Dict[str, List[Tuple[int, int]]]:
    """{Strong's base: [(start, end) code point offsets]} for the KJV's tagged words, placed in order."""
    out: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    cur = 0
    for word, nums in words:
        if not nums:
            continue
        stats["kjv tagged words"] += 1
        found = _find(content, word, cur)
        if found is None:
            stats["kjv tagged words not placed"] += 1
            continue
        cur = found[1]
        span = _trim(content, *found)
        if span is None:
            stats["kjv tagged words: an article alone (not marked)"] += 1
            continue
        for n in nums:
            out[n].append(span)
    return out


def bsb_positions(content: str, verse, bt, stats: Counter) -> Dict[str, List[Tuple[int, int]]]:
    """{Strong's base: [(start, end)]} for the BSB's phrases, by the Berean tables' alignment."""
    out: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    a = bt.align(verse)
    offs = bt.phrase_offsets(content, a)
    stats["bsb verses"] += 1
    if offs is not None:
        stats["bsb verses exact"] += 1
        # phrase_offsets counts UTF-16 units; back to code points
        units = u16(content)
        back = {u: i for i, u in enumerate(units)}
        offs = [(back[s], back[e]) for s, e in offs]
    cur = 0
    for k, e in enumerate(a["english"]):
        nums = sorted({b for b in (strongs_base(a["original"][o]["strongs"]) for o in e["original"]) if b})
        text = "".join(t for t, _ in e["parts"]).strip()
        if not nums or not text:
            continue
        stats["bsb phrases"] += 1
        if offs is not None:
            span = _trim(content, *offs[k])
        else:
            found = _find(content, text, cur)
            if found is None:
                stats["bsb phrases not placed"] += 1
                continue
            cur = found[1]
            span = _trim(content, *found)
        if span is None:
            stats["bsb phrases: an article alone (not marked)"] += 1
            continue
        for n in nums:
            out[n].append(span)
    return out


# ---------------------------------------------------------------- the echo

def produce(original: Path, bundle: Path, bsb_tables: Path,
            stoplist: Path = STOPLIST) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    orig = Original(original)
    bridge = Bridge(orig)
    pairs, crossrefs_hash, texts = read_bundle(bundle)
    kjv = texts["kjv"]
    ref_of = {vk: ref for vk, (ref, _) in kjv.items()}
    keys = sorted(ref_of)
    stats: Counter = Counter()

    side_cache: Dict[Tuple[int, str], List[int]] = {}

    def side(vk: int, layer: str) -> List[int]:
        k = (vk, layer)
        if k not in side_cache:
            ref = ref_of.get(vk)
            side_cache[k] = orig.lemmas(ref, layer) if ref else []
        return side_cache[k]

    stop = read_stoplist(stoplist, orig)
    rare_nt = orig.rare_max["gnt"]
    rows: List[Tuple[int, int, int, int, int, int, int, str, int]] = []   # from, to_start, to_end, to, lf, lt, rare, via, lxx
    passing: Dict[str, int] = Counter()
    considered: Dict[str, int] = Counter()
    shared_lemmas: Counter = Counter()
    pass_reason: Counter = Counter()
    stopped: Counter = Counter()
    ranges: Counter = Counter()
    hebrew_pairs: List[Tuple[int, int, int, List[Tuple[int, int]]]] = []
    samples: Dict[Tuple[int, int], Dict[str, Any]] = {}
    want_samples = {}
    for f, t in SAMPLES:
        fv = next((vk for vk, r in ref_of.items() if r == f), None)
        tv = next((vk for vk, r in ref_of.items() if r == t), None)
        if fv and tv:
            want_samples[(fv, tv)] = (f, t)
    failing_sample = None
    link_cache: Dict[int, Dict[int, int]] = {}

    def linked(vk: int) -> Dict[int, int]:
        """An OT verse's Septuagint lemmas -> its Hebrew lemmas (Bridge.link)."""
        if vk not in link_cache:
            link_cache[vk] = bridge.link(side(vk, "lxx"), side(vk, "hb"))
        return link_cache[vk]

    def judge(fvk: int, ts: int, te: int, targets: List[int], tf: str, tt: str) -> Dict[str, Any]:
        """The rule for a from verse and target verses taken together (their lemmas' union): the first test (within
        a layer, or through the Septuagint), then for an OT↔NT pair it fails the Hebrew-side pass. Returns
        {status: empty | fail | pass, via, rows, shared, rare, unstopped (it would pass without the stop-list)}."""
        if tf == OT and tt == OT:
            via, lf, lt = "hb", "hb", "hb"
        elif tf == NT and tt == NT:
            via, lf, lt = "gnt", "gnt", "gnt"
        else:
            via = "lxx"
            lf = "gnt" if tf == NT else "lxx"
            lt = "gnt" if tt == NT else "lxx"
        out: Dict[str, Any] = {"status": "empty", "via": via, "rows": [], "shared": [], "rare": set(), "unstopped": False,
                               "first": "empty"}
        from_set = side(fvk, lf)
        to_where: Dict[int, List[int]] = {}
        for t in targets:
            for lid in side(t, lt):
                to_where.setdefault(lid, []).append(t)
        if from_set and to_where:
            out["status"] = out["first"] = "fail"
            shared = [lid for lid in from_set if lid in to_where]
            rare = {lid for lid in shared if orig.rare(lid, via, (tf, tt))}
            many = sum(1 for lid in shared if lid not in stop) >= MIN_SHARED
            out["unstopped"] = len(shared) >= MIN_SHARED or bool(rare)
            out.update(shared=shared, rare=rare)
            if many or rare:
                out["status"] = "pass"
                for lid in shared:
                    r = 1 if lid in rare else 0
                    for t in to_where[lid]:
                        lfrom, lto = lid, lid
                        if via == "lxx":
                            if tf == OT:
                                lfrom = linked(fvk).get(lid) or lid
                            if tt == OT:
                                lto = linked(t).get(lid) or lid
                        out["rows"].append((fvk * 100, ts * 100, te * 100, t * 100, lfrom, lto, r, via,
                                            lid if via == "lxx" else 0))
                return out
        if {tf, tt} != {OT, NT}:
            return out
        # the Hebrew-side pass: the NT verse's Greek lemmas against the OT verse's Hebrew, through the lexicon link
        ot_from = tf == OT
        g_where: Dict[int, List[int]] = {}
        h_where: Dict[int, List[int]] = {}
        for g in (side_all(targets, "gnt") if ot_from else side(fvk, "gnt")):
            g_where[g] = [t for t in targets if g in side(t, "gnt")] if ot_from else [fvk]
        for h in (side(fvk, "hb") if ot_from else side_all(targets, "hb")):
            h_where[h] = [fvk] if ot_from else [t for t in targets if h in side(t, "hb")]
        if not g_where or not h_where:
            return out
        if out["status"] == "empty":
            out["status"] = "fail"
        links = bridge.lexical(g_where, h_where)
        rare = {g for g, h in links if orig.lex[g][4] <= rare_nt}
        many = sum(1 for g, h in links if g not in stop and h not in stop) >= MIN_SHARED
        out["unstopped"] = out["unstopped"] or len(links) >= MIN_SHARED or bool(rare)
        if not (many or rare):
            return out
        out.update(status="pass", via="hebrew", shared=links, rare=rare, rows=[])
        for g, h in links:
            r = 1 if g in rare else 0
            for t in (g_where[g] if ot_from else h_where[h]):
                lfrom, lto = (h, g) if ot_from else (g, h)
                out["rows"].append((fvk * 100, ts * 100, te * 100, t * 100, lfrom, lto, r, "hebrew", 0))
        return out

    def side_all(vks: List[int], layer: str) -> List[int]:
        return list({lid: None for v in vks for lid in side(v, layer)})

    def label(x: Any) -> str:
        if isinstance(x, tuple):
            return "%s ↔ %s" % (orig_lemma_label(original, x[0]), orig_lemma_label(original, x[1]))
        return orig_lemma_label(original, x)

    for (fvk, ts, te) in sorted(pairs):
        tf, tt = testament(fvk), testament(ts)
        if tt != testament(te):
            stats["pairs whose range crosses testaments (skipped)"] += 1
            continue
        if fvk not in ref_of:
            stats["pairs from a verse the KJV lacks (skipped)"] += 1
            continue
        targets = keys[bisect.bisect_left(keys, ts):bisect.bisect_right(keys, te)]
        if not targets:
            stats["pairs to verses the KJV lacks (skipped)"] += 1
            continue
        split = "same testament" if tf == tt and tf != AP else (
            "OT↔NT" if NT in (tf, tt) and AP not in (tf, tt) else "with the Apocrypha")
        if ts // 1000 != te // 1000:
            # a range wider than one chapter: each verse of it is judged alone, and only those that pass keep rows
            union = judge(fvk, ts, te, targets, tf, tt)
            each = [judge(fvk, ts, te, [t], tf, tt) for t in targets]
            got = [j for j in each if j["status"] == "pass"]
            res = {"status": "pass" if got else ("empty" if all(j["status"] == "empty" for j in each) else "fail"),
                   "via": got[0]["via"] if got else union["via"], "rows": [r for j in got for r in j["rows"]],
                   "shared": [x for j in got for x in j["shared"]], "rare": {x for j in got for x in j["rare"]},
                   "unstopped": any(j["unstopped"] for j in each),
                   "first": "fail" if any(j["first"] != "empty" for j in each) else "empty"}
            ranges["pairs"] += 1
            ranges["rows with the union (v1)"] += len(union["rows"]) if union["status"] == "pass" else 0
            ranges["rows verse by verse"] += len(res["rows"])
            ranges["verses"] += len(targets)
            ranges["verses passing"] += len(got)
            if ref_of[fvk] == "Heb.11.21" and ref_of[ts] == "Gen.27.1":
                ranges["example Heb 11:21 → Gen 27–50: rows with the union"] = len(union["rows"])
                ranges["example Heb 11:21 → Gen 27–50: rows verse by verse"] = len(res["rows"])
                ranges["example Heb 11:21 → Gen 27–50: verses passing"] = len(got)
        else:
            res = judge(fvk, ts, te, targets, tf, tt)
        if res["status"] == "empty":
            stats["pairs with no lemmas on a side (%s)" % res["via"]] += 1
            continue
        considered[split] += 1
        considered["all"] += 1
        ok = res["status"] == "pass"
        if (fvk, ts) in want_samples and ts == te:
            samples[(fvk, ts)] = {"from": ref_of[fvk], "to": ref_of[ts], "via": res["via"], "passes": ok,
                                  "shared": [label(x) for x in res["shared"]],
                                  "rare": [label(x) for x in sorted(res["rare"])]}
        if not ok:
            if res["unstopped"]:
                stopped[split] += 1
                stopped["all"] += 1
            if failing_sample is None and split == "OT↔NT" and ts == te and len(res["shared"]) == 1:
                failing_sample = {"from": ref_of[fvk], "to": ref_of[ts], "via": res["via"],
                                  "shared": [label(x) for x in res["shared"]], "passes": False}
            continue
        passing[split] += 1
        passing["all"] += 1
        if res["via"] == "hebrew":
            passing["OT↔NT through the Hebrew"] += 1
            if res["first"] == "empty":
                passing["OT↔NT through the Hebrew, no Septuagint verse"] += 1
            hebrew_pairs.append((fvk, ts, te, list(res["shared"])))
        pass_reason["a rare lemma" if res["rare"] else "two or more, none rare"] += 1
        for x in res["shared"]:
            shared_lemmas[x] += 1
        rows.extend(res["rows"])

    rows.sort()
    for fh, _, _, th, lfrom, lto, _, via, _ in rows:
        if via == "lxx":   # an OT side bridged to its Hebrew, or kept Greek
            for vk, lid in ((fh // 100, lfrom), (th // 100, lto)):
                if testament(vk) == OT:
                    stats["lxx rows: OT side bridged" if orig.lex[lid][0] != "grc" else "lxx rows: OT side not bridged"] += 1
    # ---- word positions
    need: Dict[int, Set[int]] = defaultdict(set)     # vk -> lemma ids to place
    for fh, _, _, th, lfrom, lto, _, _, _ in rows:
        need[fh // 100].add(lfrom)
        need[th // 100].add(lto)
    sys.path.insert(0, str(BT_DIR))
    import berean_tables as bt  # noqa: E402  (beside the pack's build scripts)
    tables = {v.key: v for v in bt.read(str(bsb_tables))}
    words_points: List[Dict[str, Any]] = []
    align: Counter = Counter()
    for vk in sorted(need):
        for tr in TRANSLATIONS:
            got = texts[tr].get(vk)
            if not got:
                continue
            ref, content = got
            if tr == "kjv":
                if ref not in orig.tagged:
                    align["kjv verses untagged"] += 1
                    pos = {}
                else:
                    pos = kjv_positions(content, orig.tagged[ref], align)
            else:
                v = tables.get(ref)
                if v is None:
                    align["bsb verses not in the tables"] += 1
                    pos = {}
                else:
                    pos = bsb_positions(content, v, bt, align)
            units = u16(content)
            out = []
            for lid in sorted(need[vk]):
                if testament(vk) == AP:
                    align["%s lemmas in the Apocrypha (no tagging; not counted)" % tr] += 1
                    continue
                if testament(vk) == OT and orig.lex[lid][0] == "grc":
                    align["%s lemmas: an unbridged Greek lemma on an OT verse (not counted)" % tr] += 1
                    continue
                align["%s lemmas wanted" % tr] += 1
                sb = orig.lex[lid][1]
                spans = sorted({sp for n in ((sb,) + STRONGS_ALIASES.get(sb, ())) if sb for sp in pos.get(n, [])})
                if not spans:
                    align["%s lemmas not found" % tr] += 1
                    continue
                out.append([lid, [[units[a], units[b]] for a, b in spans]])
            if out:
                words_points.append(point("%s:words:%s:%s" % (KEY, tr, ref), {
                    "record": "echo_words", "translation": tr, "hk": vk * 100, "ref": ref, "words": out}))

    # ---- points
    pts: List[Dict[str, Any]] = []
    by_from: Dict[int, Dict[Tuple[int, int, str], List[List[int]]]] = defaultdict(dict)
    for fh, sh, eh, th, lfrom, lto, r, via, lxx in rows:
        by_from[fh].setdefault((sh, eh, via), []).append([th, lfrom, lto, r] + ([lxx] if via == "lxx" else []))
    for fh, prs in by_from.items():
        pts.append(point("%s:%s" % (KEY, ref_of[fh // 100]), {
            "record": "crossref_echo", "from_hk": fh, "ref": ref_of[fh // 100],
            "pairs": [[sh, eh, via, echo] for (sh, eh, via), echo in sorted(prs.items())]}))
    pts += words_points

    rate = lambda tr: round(1 - align["%s lemmas not found" % tr] / max(1, align["%s lemmas wanted" % tr]), 4)
    top = [[label(x), n] for x, n in shared_lemmas.most_common(25)]
    rng = random.Random(HEBREW_SAMPLE_SEED)
    hebrew_sample = [{"from": ref_of[f], "to": ref_of[s] if s == e else "%s-%s" % (ref_of[s], ref_of[e]),
                      "shared": [label(x) for x in links]}
                     for f, s, e, links in rng.sample(hebrew_pairs, min(20, len(hebrew_pairs)))]
    counts = {
        "crossref rows": sum(len(s) for s in pairs.values()),
        "pairs": len(pairs),
        "pairs considered": dict(considered),
        "pairs passing": dict(passing),
        "passing by": dict(pass_reason),
        "rows": len(rows),
        "rows by via": dict(Counter(r[7] for r in rows)),
        "pairs the stop-list fails": dict(stopped),
        "ranges wider than one chapter": dict(ranges),
        "rare rows": sum(r[6] for r in rows),
        "echo_words points": len(words_points),
        "skipped": {k: v for k, v in stats.items() if "skipped" in k or "no lemmas" in k},
        "bridge": {k: v for k, v in stats.items() if k.startswith("lxx rows")},
    }
    alignment = {
        "kjv": {"lemmas placed": rate("kjv"), "tagged words placed": round(
            1 - align["kjv tagged words not placed"] / max(1, align["kjv tagged words"]), 4)},
        "bsb": {"lemmas placed": rate("bsb"), "phrases placed": round(
            1 - align["bsb phrases not placed"] / max(1, align["bsb phrases"]), 4),
            "verses on the tables' own offsets": round(align["bsb verses exact"] / max(1, align["bsb verses"]), 4)},
        "counts": dict(align),
    }
    rule = {
        "min_shared": MIN_SHARED, "rare_share": RARE_SHARE, "rare_max": orig.rare_max,
        "layer_verses": orig.layer_verses, "lxx_rare": LXX_RARE,
        "content": "lexicon.pos N:* (names); H:/A:/G: N…, V…, A… (not ADV/Adv); else the word's morph N-/V-/A- or a "
                   "Septuagint name (morpheus-proper)",
        "gnt": "NA27/28's words (TAGNT type with N)",
        "bridge": {"model": "IBM Model 1 with NULL, content lemma sets", "iterations": BRIDGE_ITERATIONS,
                   "min_posterior": BRIDGE_MIN_POST},
        "hebrew_pass": {"link": "IBM Model 1's expected counts", "min_count": DICT_MIN_COUNT,
                        "min_share": DICT_MIN_SHARE, "rare": "the Greek lemma's NT count"},
        "stoplist": sorted(stop),
        "ranges": "a target range wider than one chapter: each verse judged alone",
    }
    meta = point("%s:meta" % KEY, {
        "record": "crossref_echo_meta", "format": FORMAT, "rule": rule, "counts": counts, "alignment": alignment,
        "columns": {"pairs": ["to_start_hk", "to_end_hk", "via", "echo"],
                    "echo": ["to_hk", "lemma_from", "lemma_to", "rare", "lemma_lxx (via lxx only)"],
                    "words": ["lemma", "ranges"]},
        "inputs": {"original": dict(orig.meta, sha256=sha256_file(original)), "crossrefs_sha256": crossrefs_hash,
                   "bsb_tables_sha256": sha256_file(bsb_tables),
                   "texts_sha256": {tr: hashlib.sha256("\n".join("%d\t%s" % (vk, c) for vk, (_, c) in sorted(
                       texts[tr].items())).encode()).hexdigest() for tr in TRANSLATIONS}},
    })
    pts.append(meta)
    pts.sort(key=lambda p: p["id"])
    report = {"counts": counts, "alignment": alignment, "rule": rule, "original_stats": dict(orig.stats),
              "top_shared_lemmas": top,
              "samples": [samples.get(k, {"from": v[0], "to": v[1], "missing": True}) for k, v in want_samples.items()],
              "failing_sample": failing_sample,
              "hebrew_sample": hebrew_sample}
    return pts, report


_LABELS: Dict[str, Dict[int, str]] = {}


def orig_lemma_label(original: Path, lid: int) -> str:
    """'12542 Μελχισεδέκ (G3198, Melchizedek)', for the report."""
    key = str(original)
    if key not in _LABELS:
        db = sqlite3.connect("file:%s?mode=ro" % original, uri=True)
        _LABELS[key] = {i: "%s %s (%s, %s)" % (i, lemma, strongs or "-", gloss or "")
                        for i, lemma, strongs, gloss in db.execute("SELECT id, lemma, strongs, gloss FROM lexicon")}
        db.close()
    return _LABELS[key].get(lid, str(lid))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--original", required=True, type=Path, help="the original-language pack (original.sqlite)")
    ap.add_argument("--bundle", required=True, type=Path, help="the export's bundle-app.sqlite (crossrefs, verse texts)")
    ap.add_argument("--bsb-tables", required=True, type=Path, help="bereanbible.com's bsb_tables.tsv")
    ap.add_argument("--stoplist", type=Path, default=STOPLIST, help="the stop-list (default: echo_stoplist.tsv here)")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    pts, report = produce(a.original, a.bundle, a.bsb_tables, a.stoplist)
    a.out.mkdir(parents=True, exist_ok=True)
    with open(a.out / "crossref_echo.points.jsonl", "w", encoding="utf-8") as f:
        for p in pts:
            f.write(json.dumps(p, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    (a.out / "crossref_echo.report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n",
                                                    encoding="utf-8")
    c = report["counts"]
    print("%d pairs, %s considered, %s passing, %d rows; %d points" % (
        c["pairs"], c["pairs considered"].get("all"), c["pairs passing"].get("all"), c["rows"], len(pts)))
    print("alignment: %s" % json.dumps({k: v for k, v in report["alignment"].items() if k != "counts"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
