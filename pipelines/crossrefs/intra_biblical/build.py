#!/usr/bin/env python3
"""Build the intra-biblical references dataset (decisions maintainers 33; contract:
docs/data/intra-biblical-refs.md).

    python3 -I pipelines/crossrefs/intra_biblical/fetch.py          # the pinned inputs, sha256-checked
    python3 -I pipelines/crossrefs/intra_biblical/build.py          # → pipelines/crossrefs/intra_biblical/.data/out/
    python3 -I pipelines/crossrefs/intra_biblical/build.py --probe Matt.2.15:Hos.11.1 Heb.1.5:Ps.2.7

Steps: candidate links from TSK and OpenBible.info → oriented (the citing verse first: NT cites
OT; between OT books, the later book cites the earlier, by the traditional order in ORDER) →
verified by wording (verify.py) → typed and scored (classify) → written as
`intra-biblical-refs.json` with its schema, a manifest and per-book stats.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sources as S  # noqa: E402
import spans as SP  # noqa: E402
from verify import ENGLISH_STOP, GREEK_STOP, GREEK_STOP_STRONGS, HEBREW_STOP, Lang, Match, greek_formula, hebrew_formula, match, ngrams, phrase  # noqa: E402

SCHEMA_VERSION = 1
REPO = HERE.parents[1]
# Every default is inside the repository (git-ignored), so a clean clone builds with no private
# folders; each can be pointed elsewhere by its environment variable.
RAW = Path(os.environ.get("XR_RAW", HERE / ".data/raw"))
OUT = Path(os.environ.get("XR_OUT", HERE / ".data/out"))
# The app's content pack, for the English (BSB, KJV), where apps/ios/Packages/AndcrossContent's
# scripts/install-pack puts it (`--build` makes it from pinned public-domain sources).
PACK = Path(os.environ.get("XR_PACK", REPO / "apps/ios/Packages/AndcrossContent/Sources/AndcrossContent/Resources/Pack/bundle-app.sqlite"))
# Lane OL's pack (decisions maintainers 34): the MT↔LXX mapping and Swete's tagged Greek. Built by
# apps/ios/Packages/AndcrossOriginal/scripts/install-pack; without it the build falls back to its own
# alignment and says so in the manifest.
OL = Path(os.environ.get("XR_OL", REPO / "apps/ios/Packages/AndcrossOriginal/Sources/AndcrossOriginal/Resources/Pack/original.sqlite"))

# Which OT book cites which: the traditional order of writing (conservative dating, documented in
# the contract). Lower is earlier. Within one rank, the later book in canonical order cites the
# earlier; within one book, the later verse cites the earlier (Ps 108 cites Ps 57 and 60).
ORDER = {
    "Gen": 1, "Exod": 1, "Lev": 1, "Num": 1, "Deut": 1, "Job": 2, "Josh": 3, "Judg": 4, "Ruth": 5,
    "1Sam": 6, "2Sam": 6, "Ps": 7, "Prov": 8, "Eccl": 8, "Song": 8, "Obad": 9, "Joel": 9, "Jonah": 10,
    "Amos": 11, "Hos": 11, "Isa": 12, "Mic": 12, "Nah": 13, "Zeph": 14, "Hab": 14, "Jer": 15, "Lam": 16,
    "1Kgs": 16, "2Kgs": 16, "Ezek": 17, "Dan": 18, "Hag": 19, "Zech": 19, "Esth": 20, "1Chr": 21,
    "2Chr": 21, "Ezra": 21, "Neh": 22, "Mal": 22,
}

# Synoptic OT passages: long shared wording between these book pairs is a parallel (one account
# in two books) more than a citation; the link keeps its direction and says `parallel: true`.
PARALLEL_BOOKS = [
    ({"1Chr", "2Chr"}, {"Gen", "Exod", "Num", "Josh", "Ruth", "1Sam", "2Sam", "1Kgs", "2Kgs", "Ps"}),
    ({"2Sam"}, {"Ps"}), ({"2Kgs"}, {"Isa", "Jer"}), ({"Ezra"}, {"Neh", "2Chr"}), ({"Mic"}, {"Isa"}),
    ({"Ps"}, {"Ps"}), ({"Deut"}, {"Exod", "Lev", "Num"}), ({"1Kgs", "2Kgs"}, {"2Chr"}),
]

TYPES = ("quotation-formula", "quotation", "allusion", "echo")
MARK_THRESHOLD = 0.80   # a link can become a mark (rule or dotted mark) at this confidence or above
MARK_SHARE = 0.6        # … and only when its evidence is at least this share of its verse's strongest


# One work in two books: links between them are repetition inside a work, not citation.
WORK = {"1Sam": "Sam", "2Sam": "Sam", "1Kgs": "Kgs", "2Kgs": "Kgs", "1Chr": "Chr", "2Chr": "Chr"}
PENTATEUCH = {"Gen", "Exod", "Lev", "Num", "Deut"}
# Books whose repeated units are worth linking inside the book (shown as parallels).
WITHIN_BOOK = {"Ps", "Prov"}


def in_scope(citing: str, cited: str) -> bool:
    """OT→OT scope (maintainers 33): the law cited or echoed in the Prophets and Writings, Chronicles and
    Samuel–Kings, Psalms within Psalms and so on; not one book or work repeating itself (the
    tabernacle built as it was commanded, Numbers 7's twelve offerings), and inside the Pentateuch
    only Deuteronomy restating Exodus–Numbers."""
    if WORK.get(citing, citing) == WORK.get(cited, cited):
        return citing in WITHIN_BOOK
    if citing in PENTATEUCH and cited in PENTATEUCH:
        return citing == "Deut"
    return True


def oriented(a: int, b: int) -> tuple[int, int] | None:
    """(citing, cited) for two verse keys, or None when out of scope (NT↔NT, the same verse or
    chapter, one book repeating itself)."""
    ba, bb = S.BY_N[a // 1_000_000], S.BY_N[b // 1_000_000]
    if ba.nt and bb.nt:
        return None
    if a // 1000 == b // 1000:
        return None
    if ba.nt:
        return a, b
    if bb.nt:
        return b, a
    ra, rb = ORDER[ba.osis], ORDER[bb.osis]
    if ra != rb:
        pair = (a, b) if ra > rb else (b, a)
    else:
        pair = (a, b) if a > b else (b, a)
    c1, c2 = (S.BY_N[k // 1_000_000].osis for k in pair)
    return pair if in_scope(c1, c2) else None


def is_parallel(a: str, b: str) -> bool:
    if a == b:
        return a in WITHIN_BOOK
    return any((a in x and b in y) or (a in y and b in x) for x, y in PARALLEL_BOOKS)


@dataclass
class Candidate:
    citing: int
    first: int          # the cited range as the sources give it
    last: int
    tsk: bool = False
    tsk_keyword: str = ""
    votes: int | None = None
    both_ways: bool = False  # the sources list the pair from both verses (TSK at both, or OpenBible both ways)


@dataclass
class Link:
    citing: int
    cited: tuple[int, int]
    type: str
    confidence: float
    mark: bool
    parallel: bool
    sources: list[str]
    votes: int | None
    evidence: dict
    spans: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------------------------

class Corpus:
    def __init__(self):
        t = time.time()
        self.nt = S.tagnt([RAW / "tagnt-mat-jhn.txt", RAW / "tagnt-act-rev.txt"])
        self.ot = S.tahot([RAW / f for f in ("tahot-gen-deu.txt", "tahot-jos-est.txt", "tahot-job-sng.txt", "tahot-isa-mal.txt")])
        self.lxx = S.lxx(RAW / "grcbrent_usfm.zip")
        bsb, kjv = S.english(PACK, "bible:bsb"), S.english(PACK, "bible:kjv")
        self.bsb_text = bsb
        names = S.english_names(list(bsb.values()) + list(kjv.values()))
        self.bsb = {k: S.english_words(v, names) for k, v in bsb.items()}
        self.kjv = {k: S.english_words(v, names) for k, v in kjv.items()}
        self.lxx_en = S.lxx(RAW / "eng-Brenton_usfm.zip", names)
        self.ol = S.OriginalPack(OL) if OL.exists() else None
        if self.ol is None:
            print(f"WARNING: no OL pack at {OL}: the Septuagint twin falls back to XR's own alignment", file=sys.stderr)
        self.nt_lemma = {k: S.nt_lemma_words(v) for k, v in self.nt.items()}
        self.greek_lemma = Lang("greek-lemma", list(self.nt_lemma.values()) + (list(self.ol.all_lxx()) if self.ol else []),
                                stop=GREEK_STOP_STRONGS)
        self.twins: dict[int, tuple[int, int, int] | None] = {}
        self.greek = Lang("greek", [v.words for v in self.nt.values()] + [v.words for v in self.lxx.values()],
                          stop=GREEK_STOP, use_alt=True)
        self.hebrew = Lang("hebrew", [v.words for v in self.ot.values()], stop=HEBREW_STOP, stop_prefix="H9")
        self.english = Lang("english", list(self.bsb.values()) + list(self.kjv.values()), stop=ENGLISH_STOP)
        self.hebrew_4grams: Counter = Counter()
        for v in self.ot.values():
            self.hebrew_4grams.update(ngrams([w.key for w in v.words]))
        self.greek_4grams: Counter = Counter()
        for v in list(self.nt.values()) + list(self.lxx.values()):
            self.greek_4grams.update(ngrams([w.key for w in v.words]))
        self.lxx_by_chapter: dict[tuple[int, int], list[tuple[int, S.Verse]]] = defaultdict(list)
        for (b, c, v), verse in self.lxx.items():
            self.lxx_by_chapter[(b, c)].append((v, verse))
        print(f"corpus: NT {len(self.nt)}, OT {len(self.ot)}, LXX {len(self.lxx)}, BSB {len(self.bsb)}, "
              f"KJV {len(self.kjv)} verses ({time.time() - t:.1f}s)", file=sys.stderr)

    def twin(self, cited: int) -> tuple[int, int, int] | None:
        """The LXX verse that is the cited verse (versification): among the LXX verses near it
        (S.lxx_chapters; two verses either side, the whole chapter where whole blocks move), the
        one whose Brenton English shares most wording with the cited verse's KJV. None when no
        LXX verse shares any (a verse the LXX lacks)."""
        if cited in self.twins:
            return self.twins[cited]
        if self.ol is not None:
            # OL's mapping (one table for every lane): the Brenton verse that answers the key
            self.twins[cited] = self.ol.brenton_key(S.osis(cited)) or (S.split_vk(cited) if S.split_vk(cited) in self.lxx else None)
            return self.twins[cited]
        b, c, v = S.split_vk(cited)
        book = S.BY_N[b]
        kjv = self.kjv.get(cited)
        best, key = (0.0, 0.0), None
        if kjv:
            for lc in S.lxx_chapters(book, c, v):
                moved = lc != c and book.osis in ("Jer", "Mal", "Joel", "Ps")
                for lv, verse in self.lxx_by_chapter.get((b, lc), []):
                    if not moved and not v - 2 <= lv <= v + 2:
                        continue
                    if moved and book.osis == "Ps" and not v - 3 <= lv <= v + 3:
                        continue
                    en = self.lxx_en.get((b, lc, lv))
                    if not en:
                        continue
                    m = match(self.english, kjv, en.words)
                    score = (m.shared, -abs(lv - v))
                    if score > best:
                        best, key = score, (b, lc, lv)
        self.twins[cited] = key if best[0] > 0 else None
        return self.twins[cited]

    def lxx_for(self, cited: int, nt_words: list[S.Word]) -> tuple[Match, tuple[int, int, int] | None, tuple]:
        """The NT verse against the cited verse's LXX twin: the content-word match and the longest
        verbatim run (every word, a rare 4-gram in it)."""
        key = self.twin(cited)
        if not key:
            return Match(), None, (0, None, None)
        verse = self.lxx[key] if key in self.lxx else None
        if not verse:
            return Match(), None, (0, None, None)
        m = match(self.greek, nt_words, verse.words)
        p = phrase([w.key for w in nt_words], [w.key for w in verse.words], self.greek_4grams)
        return m, key, p


def gather_candidates() -> dict[tuple[int, int, int], Candidate]:
    cands: dict[tuple[int, int, int], Candidate] = {}

    def add(a_first: int, a_last: int, b_first: int, b_last: int, *, tsk: str | None = None, votes: int | None = None):
        # orient by the first verses; expand a citing range verse by verse (at most six)
        o = oriented(a_first, b_first)
        if not o:
            return
        if o[0] == a_first:
            citing_range, cited = (a_first, a_last), (b_first, b_last)
        else:
            citing_range, cited = (b_first, b_last), (a_first, a_last)
        for c in S.verses_between(*citing_range, limit=6):
            key = (c, cited[0], cited[1])
            cand = cands.get(key)
            if cand is None:
                cand = cands[key] = Candidate(c, cited[0], cited[1])
            if tsk is not None:
                cand.tsk = True
                cand.tsk_keyword = cand.tsk_keyword or tsk
            if votes is not None:
                cand.votes = max(votes, cand.votes or votes)

    bad = 0
    tsk_pairs: set[tuple[int, int]] = set()
    ob_pairs: set[tuple[int, int]] = set()
    for k, text in S.tsk_entries(RAW / "crosswire-TSK.zip"):
        refs, b = S.parse_tsk_refs(text, k)
        bad += b
        for r in refs:
            add(k, k, r.first, r.last, tsk=r.keyword)
            tsk_pairs.update((k, v) for v in S.verses_between(r.first, r.last, limit=8))
    for f1, f2, t1, t2, votes in S.openbible_rows(RAW / "openbible-cross-references.zip"):
        add(f1, f2, t1, t2, votes=votes)
        for a in S.verses_between(f1, f2, limit=6):
            ob_pairs.update((a, v) for v in S.verses_between(t1, t2, limit=8))
    for cand in cands.values():
        for t in S.verses_between(cand.first, cand.last, limit=8):
            fwd, back = (cand.citing, t), (t, cand.citing)
            if (fwd in tsk_pairs and back in tsk_pairs) or (fwd in ob_pairs and back in ob_pairs):
                cand.both_ways = True
                break
    print(f"candidates: {len(cands)} (TSK pieces unread: {bad})", file=sys.stderr)
    return cands


def features(corpus: Corpus, citing: int, cited: int) -> dict:
    """Every comparison for one (citing verse, cited verse) pair."""
    f: dict = {}
    nt = S.BY_N[citing // 1_000_000].nt
    for name, src in (("bsb", corpus.bsb), ("kjv", corpus.kjv)):
        a, b = src.get(citing), src.get(cited)
        f[name] = match(corpus.english, a, b) if a and b else Match()
    if nt:
        g = corpus.nt.get(citing)
        f["lxx"], f["lxxKey"], f["phrase"] = corpus.lxx_for(cited, g.words) if g else (Match(), None, (0, None, None))
        f["lxxRef"] = corpus.lxx[f["lxxKey"]].ref if f["lxxKey"] else None
        # Swete (OL's tagged Septuagint), by lexicon entry: the same verse OL shows for the key
        if corpus.ol is not None and citing in corpus.nt_lemma:
            sw = corpus.ol.lxx_words(S.osis(cited))
            f["swete"] = match(corpus.greek_lemma, corpus.nt_lemma[citing], sw) if sw else Match()
            refs = corpus.ol.lxx_refs.get(S.osis(cited))
            if refs:
                f["sweteRef"] = "LXX " + "; ".join(refs)
        prev = corpus.nt.get(citing - 1)
        f["formula"] = greek_formula([S.greek_plain(w.text) for w in (g.words if g else [])],
                                     [S.greek_plain(w.text) for w in (prev.words[-8:] if prev else [])],
                                     S.BY_N[citing // 1_000_000].osis)
    else:
        a, b = corpus.ot.get(citing), corpus.ot.get(cited)
        f["hebrew"] = match(corpus.hebrew, a.words, b.words) if a and b else Match()
        if a and b:
            f["shortest"] = min(len(corpus.hebrew.content(a.words)), len(corpus.hebrew.content(b.words)))
            f["phrase"] = phrase([w.key for w in a.words], [w.key for w in b.words], corpus.hebrew_4grams)
        f["formula"] = hebrew_formula([w.key for w in (a.words if a else [])], [])
    return f


def english(f: dict) -> Match:
    """The English evidence: the better of BSB and KJV, which both translate the Hebrew; the other
    must show at least two of the same words (one translation's wording alone is not enough)."""
    a, b = sorted((f["bsb"], f["kjv"]), key=lambda m: (m.weight, m.shared), reverse=True)
    if b.size >= 2 or a.size <= 1:
        return a
    return Match(size=2, weight=min(a.weight, 8.0), shared=b.shared, shared_plain=b.shared_plain,
                 plain=min(a.plain, 2), plain_weight=min(a.plain_weight, 8.0),
                 a_span=a.a_span, b_span=a.b_span, words=a.words)


def strength(f: dict) -> tuple[Match, str]:
    """The strongest original-language or English evidence, and which it was."""
    options = []
    if "lxx" in f:
        options.append((f["lxx"], "lxx"))
    if "swete" in f:
        options.append((f["swete"], "lxx"))
    if "hebrew" in f:
        options.append((f["hebrew"], "hebrew"))
    options.append((english(f), "english"))
    return max(options, key=lambda x: (x[0].weight, x[0].shared))


def destocked(f: dict) -> dict:
    """A stock phrase ("as I live, declares the LORD", "out of the land of Egypt") counts as shared
    vocabulary only."""
    return {k: (Match(size=1, weight=0.0, shared=v.shared, shared_n=v.shared_n, plain=1, shared_plain=v.shared_plain)
                if isinstance(v, Match) and v.stock else v) for k, v in f.items()}


def classify(f: dict, cand: Candidate, parallel_pair: bool, formula_ok: bool = True) -> tuple[str, float, bool, dict]:
    """(type, confidence, parallel, evidence). `formula_ok` is false for every link of a verse but
    its best-matching ones: a formula introduces one quotation, not every reference the verse has.
    Whether a link is drawn as a mark is decided after, per verse (`marks`). Round 2 of the rules
    (README.md, "Hill climb"); frozen before the round-2 sample was drawn."""
    f = destocked(f)
    nt = "lxx" in f
    m, lang = strength(f)
    eng = english(f)
    # the original language: the Hebrew (OT→OT), or the better of the two Septuagint comparisons
    # (Brenton's Greek by stem, Swete's by lexicon entry through OL)
    orig = max((f[k] for k in ("lxx", "swete") if k in f), key=lambda x: (x.weight, x.shared)) if nt else f.get("hebrew", Match())
    endorse = (0.02 if cand.tsk else 0.0) + (0.02 if cand.votes is not None else 0.0) + \
              (0.02 * min(1.0, max(0, cand.votes or 0) / 40)) + (0.04 if cand.both_ways else 0.0)
    formula = f.get("formula") if formula_ok else None
    phrase_len = f.get("phrase", (0,))[0]
    # a quotation reproduces a run of the cited wording: four weighty words of it in order in the
    # original language (the Hebrew for OT→OT; the Septuagint for NT→OT), a verbatim phrase of five
    # or more words holding a rare 4-gram, half the shorter verse, or (NT) four words of it in both
    # English translations of the Hebrew (a quotation that follows the Hebrew, Matt 2:15). Three
    # shared words are an allusion (round 1: "forty days and forty nights", "voice of many waters").
    orig_run = (orig.size >= 4 and orig.plain >= 3 and orig.weight >= 16) or phrase_len >= (5 if nt else 6) or \
               (orig.size >= 4 and orig.plain >= 3 and orig.weight >= 8 and orig.size >= 0.5 * f.get("shortest", 99))
    eng_run = nt and eng.size >= 4 and eng.plain >= 3 and eng.weight >= 15 and min(f["bsb"].size, f["kjv"].size) >= 3
    verbatim = orig_run or eng_run
    # (six verbatim Greek words holding a rare 4-gram, against the cited verse's own LXX twin, is a
    # quotation however common the words: Heb 1:6 and LXX Deut 32:43)
    strong_run = (orig.size >= 5 and orig.plain >= 4 and orig.weight >= 22) or phrase_len >= (6 if nt else 8) or \
                 (nt and eng.size >= 6 and eng.plain >= 4 and eng.weight >= 25)
    a2 = orig.size >= 2 and orig.plain >= 2 and orig.weight >= 10
    e2 = eng.size >= 2 and eng.plain >= 2 and eng.weight >= 10
    run3 = m.size >= 3 and m.plain >= 2 and m.weight >= 12 and (nt or lang == "hebrew")
    some_run = m.size >= 2 and m.plain >= 1 and m.weight >= 7 and m.plain_weight >= 5
    shared = max(m.shared, orig.shared, eng.shared)
    shared_plain = max(m.shared_plain, orig.shared_plain, eng.shared_plain)
    # a formula announces a quotation, so less is enough beside one: three of the cited verse's
    # words in both English translations of the Hebrew (in any order: the KJV has "Out of Egypt
    # have I called my son" against Hosea's "called my son out of Egypt"), or two weighty words in
    # the original language. (NT only: the OT's "written in the Law" names the law it keeps, quoted
    # or not, round 1.)
    short = nt and (min(f["bsb"].shared_n, f["kjv"].shared_n) >= 3 or a2)
    short = short or phrase_len >= 4
    if formula and (verbatim or short):
        t = "quotation-formula"
        conf = 0.84 + 0.05 * strong_run + endorse
    elif verbatim:
        t = "quotation"
        conf = 0.80 + 0.08 * strong_run + endorse
    elif some_run or shared_plain >= 12:
        t = "allusion"
        conf = 0.50 + 0.10 * a2 + 0.06 * e2 + 0.08 * run3 + 0.006 * min(shared_plain, 20) + endorse
    elif shared >= 7:
        t = "echo"
        conf = 0.20 + 0.01 * min(shared, 10) + endorse
    else:
        return "", 0.0, False, {}
    conf = round(min(conf, 0.99), 2)
    parallel = parallel_pair and t in ("quotation", "quotation-formula")
    ev = {
        "basis": lang,
        "run": m.size,
        "weight": round(m.weight, 1),
        "shared": round(shared, 1),
        "english": {"bsb": f["bsb"].size, "kjv": f["kjv"].size},
        "bothWays": cand.both_ways,
        "strong": bool(strong_run),
        "originalPair": bool(a2),
    }
    if nt:
        ev["lxx"] = {"run": f["lxx"].size, "weight": round(f["lxx"].weight, 1), "ref": f.get("lxxRef")}
        if phrase_len >= 4:
            ev["lxx"]["phrase"] = phrase_len
        # which text form the NT wording follows: the LXX, the Hebrew (as the English
        # translations of the Hebrew render it), or both
        if "swete" in f:
            ev["swete"] = {"run": f["swete"].size, "weight": round(f["swete"].weight, 1), "ref": f.get("sweteRef")}
        # which text an NT quotation follows (for VA's peek: show the LXX wording). "lxx": the
        # Greek matches the Septuagint and the English of the Hebrew much less (Heb 10:5's "a body
        # you prepared for me" against Ps 40:6's "my ears you have opened"); "mt": the reverse
        # (Matt 2:15, "out of Egypt I called my son", against the LXX's "his children"); "both":
        # the two agree here; null: no quotation to say.
        lx_w = max(orig.weight, 4.0 * phrase_len if phrase_len >= 5 else 0.0)
        lx = lx_w >= 9 and (orig.size >= 2 or phrase_len >= 5)
        # the English of the Hebrew: an in-order run, or the same words in both translations in any
        # order (the KJV's "Out of Egypt have I called my son")
        he_w = max(eng.weight, min(f["bsb"].shared, f["kjv"].shared))
        he = he_w >= 8 and (eng.size >= 3 or min(f["bsb"].shared_n, f["kjv"].shared_n) >= 3)
        if lx and (not he or he_w < 0.6 * lx_w):
            form = "lxx"
        elif he and (not lx or lx_w < 0.6 * he_w) and orig.size <= 1:
            form = "mt"
        elif lx and he:
            form = "both"
        else:
            form = None
        ev["textForm"] = form if t != "echo" else None
    if "hebrew" in f:
        ev["hebrew"] = {"run": f["hebrew"].size, "weight": round(f["hebrew"].weight, 1)}
        if phrase_len >= 4:
            ev["hebrew"]["phrase"] = phrase_len
    if formula:
        ev["formula"] = formula
    if cand.tsk_keyword:
        ev["tskKeyword"] = cand.tsk_keyword
    return t, conf, parallel, ev


def is_mark(link: "Link", score: float, top: float) -> bool:
    """Whether a link is drawn beside the text (round 2):
    - only the citing verse's leading links (score ≥ MARK_SHARE of its strongest): a verse that
      quotes Prov 25:21 does not also mark Ps 140:10 for "burning coals" (round 1);
    - a quotation under a formula: confidence ≥ MARK_THRESHOLD;
    - any other quotation: confidence ≥ MARK_THRESHOLD, and either a strong run or listed from both
      verses by the sources (round 1: quotations listed both ways were right 18 of 18, one-way 20 of 37);
    - an allusion: confidence ≥ MARK_THRESHOLD, listed both ways, and the original language shows
      two weighty words of it;
    - never an echo."""
    if link.type == "echo" or link.confidence < MARK_THRESHOLD or score < MARK_SHARE * top:
        return False
    ev = link.evidence
    if link.type == "quotation-formula":
        return True
    if link.type == "quotation":
        return ev["strong"] or ev["bothWays"]
    return ev["bothWays"] and ev["originalPair"]


def link_spans(f: dict) -> dict:
    """The shared words on each side (word indices, inclusive) in the texts the pass compared."""
    spans = {}
    ph = f.get("phrase", (0, None, None))
    if "lxx" in f and ph[0] >= 6 and ph[0] > f["lxx"].size:
        spans["citing"] = {"text": "grc-tagnt", "words": list(ph[1])}
        spans["lxx"] = {"text": "grc-lxx-brenton", "ref": f.get("lxxRef"), "words": list(ph[2])}
    elif "lxx" in f and f["lxx"].a_span:
        spans["citing"] = {"text": "grc-tagnt", "words": list(f["lxx"].a_span)}
        spans["lxx"] = {"text": "grc-lxx-brenton", "ref": f.get("lxxRef"), "words": list(f["lxx"].b_span)}
    use_phrase = ph[0] >= 6 and ph[0] > f.get("hebrew", Match()).size
    if "hebrew" in f and (f["hebrew"].a_span or use_phrase):
        spans["citing"] = {"text": "hbo-tahot", "words": list(ph[1] if use_phrase else f["hebrew"].a_span)}
        spans["cited"] = {"text": "hbo-tahot", "words": list(ph[2] if use_phrase else f["hebrew"].b_span)}
    if f["bsb"].a_span:
        spans["citingEnglish"] = {"text": "eng-bsb", "words": list(f["bsb"].a_span)}
        spans["citedEnglish"] = {"text": "eng-bsb", "words": list(f["bsb"].b_span)}
    return spans



def strength_score(f: dict) -> tuple[float, float]:
    m, _ = strength(destocked(f))
    return max(m.weight, 4.0 * f.get("phrase", (0,))[0]), m.shared


def best_cited(corpus: Corpus, cand: Candidate) -> tuple[int, dict] | None:
    """The verse of the cited range whose wording the citing verse shares most."""
    scored = []
    for t in S.verses_between(cand.first, cand.last, limit=8):
        # a cited range may run into the citing verse's own chapter or turn the direction round:
        # each verse of it must pass the same scope and orientation as the pair
        if oriented(cand.citing, t) != (cand.citing, t):
            continue
        f = features(corpus, cand.citing, t)
        scored.append((strength_score(f), t, f))
    if not scored:
        return None
    _, t, f = max(scored, key=lambda x: x[0])
    return t, f


def highlight_spans(corpus: Corpus, spans: dict, citing: int, cited: int, quotation: bool):
    """Widen the BSB spans to what a highlight tints (spans.py; lane R's panel, maintainers 36): a
    quotation to its quotation marks on the citing side, else to its clause, on both sides. A
    quotation with no shared English run (one that follows the LXX where the English follows the
    Hebrew) takes its quotation marks on the citing side."""
    a_text, b_text = corpus.bsb_text.get(citing, ""), corpus.bsb_text.get(cited, "")
    ce, de = spans.get("citingEnglish"), spans.get("citedEnglish")
    if ce:
        ce["words"] = list(SP.widen(a_text, tuple(ce["words"]), quotation, citing=True))
    elif quotation:
        segs = [(s, e) for s, e in SP.quote_segments(a_text)]
        ws = SP.words(a_text)
        if segs and ws:
            s, e = max(segs, key=lambda x: x[1] - x[0])
            inside = [i for i, (x, y) in enumerate(ws) if x >= s and y <= e]
            if inside:
                spans["citingEnglish"] = {"text": "eng-bsb", "words": [inside[0], inside[-1]]}
    if de:
        de["words"] = list(SP.widen(b_text, tuple(de["words"]), quotation, citing=False))


def build(corpus: Corpus, cands: dict) -> list[Link]:
    links: dict[tuple[int, int], Link] = {}
    scores: dict[tuple[int, int], float] = {}
    t0 = time.time()
    by_citing: dict[int, list[Candidate]] = defaultdict(list)
    for cand in cands.values():
        by_citing[cand.citing].append(cand)
    done = 0
    for citing, group in by_citing.items():
        scored = []
        for cand in group:
            r = best_cited(corpus, cand)
            if r:
                scored.append((cand, r[0], r[1], strength_score(r[1])[0]))
        if not scored:
            continue
        top = max(sc for *_, sc in scored)
        verse_links = []
        for cand, t, f, sc in scored:
            # a formula goes to the verse's best-matching passages only
            formula_ok = sc >= 0.75 * top
            a, b = S.BY_N[citing // 1_000_000].osis, S.BY_N[t // 1_000_000].osis
            typ, conf, parallel, ev = classify(f, cand, is_parallel(a, b), formula_ok)
            if not typ:
                continue
            sources = (["tsk"] if cand.tsk else []) + (["openbible"] if cand.votes is not None else [])
            spans = link_spans(f) if typ != "echo" else {}  # an echo has no run worth pointing at
            if typ != "echo":
                highlight_spans(corpus, spans, citing, t, typ.startswith("quotation"))
            link = Link(citing, (t, t), typ, conf, False, parallel, sources, cand.votes, ev, spans)
            old = links.get((citing, t))
            if old is not None:
                srcs = sorted(set(link.sources) | set(old.sources), key=["tsk", "openbible"].index)
                votes = max(filter(lambda x: x is not None, [link.votes, old.votes]), default=None)
                both = link.evidence["bothWays"] or old.evidence["bothWays"]
                if (link.confidence, len(link.sources)) <= (old.confidence, len(old.sources)):
                    link = old
                link.sources, link.votes = srcs, votes
                link.evidence["bothWays"] = both
            links[(citing, t)] = link
            scores[(citing, t)] = max(sc, scores.get((citing, t), 0.0))
            verse_links.append((citing, t))
        for key in set(verse_links):
            links[key].mark = is_mark(links[key], scores[key], top)
        done += len(group)
        if done // 50000 != (done - len(group)) // 50000:
            print(f"  {done}/{len(cands)} ({time.time() - t0:.0f}s)", file=sys.stderr)
    return sorted(links.values(), key=lambda l: (l.citing, l.cited))


# ---------------------------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------------------------

def link_json(l: Link) -> dict:
    out = {
        "from": S.osis(l.citing),
        "to": S.osis_range(*l.cited),
        "type": l.type,
        "confidence": l.confidence,
        "mark": l.mark,
        "parallel": l.parallel,
        "sources": l.sources,
        "votes": l.votes,
        "evidence": l.evidence,
        "spans": l.spans,
    }
    return out


def corpus_ol_version() -> str:
    try:
        return S.OriginalPack(OL).pack_version
    except Exception:  # noqa: BLE001
        return "?"


def stats(links: list[Link]) -> dict:
    per_book: dict[str, Counter] = defaultdict(Counter)
    totals: Counter = Counter()
    for l in links:
        for side, k in (("from", l.citing), ("to", l.cited[0])):
            b = S.BY_N[k // 1_000_000].osis
            per_book[b][f"{side}:{l.type}"] += 1
            per_book[b][f"{side}:mark"] += l.mark
        totals[l.type] += 1
        totals["mark"] += l.mark
        totals["nt->ot" if S.BY_N[l.citing // 1_000_000].nt else "ot->ot"] += 1
        band = "high" if l.confidence >= MARK_THRESHOLD else "medium" if l.confidence >= 0.5 else "low"
        totals[f"confidence:{band}"] += 1
        totals[f"{l.type}:{band}"] += 1
    return {"totals": dict(totals), "books": {b.osis: dict(per_book[b.osis]) for b in S.CANON if b.osis in per_book}}


def stats_markdown(st: dict, n: int) -> str:
    """The per-book table committed as STATS.md (small; the data itself is not committed)."""
    t = st["totals"]
    out = [
        "# Intra-biblical references: statistics", "",
        f"Generated by `build.py` (schemaVersion {SCHEMA_VERSION}). {n:,} links: {t.get('nt->ot', 0):,} NT→OT and "
        f"{t.get('ot->ot', 0):,} OT→OT; {t.get('mark', 0):,} drawn as marks (confidence ≥ {MARK_THRESHOLD} and the mark "
        "rule in README.md).", "",
        "| type | links | high (≥ 0.8) | medium (0.5–0.8) | low (< 0.5) |", "|---|---:|---:|---:|---:|",
    ]
    for typ in TYPES:
        out.append(f"| {typ} | {t.get(typ, 0):,} | {t.get(typ + ':high', 0):,} | {t.get(typ + ':medium', 0):,} | {t.get(typ + ':low', 0):,} |")
    out += ["", "Per book. **Cites**: links from the book's verses (formula quotation / quotation / allusion / echo, "
            "then marks). **Cited by**: links to them, the reverse.", "",
            "| book | cites F | Q | A | E | marks | cited by F | Q | A | E | marks |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for b in S.CANON:
        r = st["books"].get(b.osis)
        if not r:
            continue
        f = lambda side, k: r.get(f"{side}:{k}", 0)
        out.append(f"| {b.osis} | " + " | ".join(str(f("from", k)) for k in (*TYPES, "mark")) + " | "
                   + " | ".join(str(f("to", k)) for k in (*TYPES, "mark")) + " |")
    return "\n".join(out) + "\n"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write(links: list[Link]):
    OUT.mkdir(parents=True, exist_ok=True)
    src = json.loads((HERE / "sources.json").read_text())
    data = {
        "schemaVersion": SCHEMA_VERSION,
        "versification": "KJV (OSIS ids; the pack's verse keys, decisions PM 26)",
        "markThreshold": MARK_THRESHOLD,
        "attribution": [
            "Cross references: OpenBible.info, CC BY (www.openbible.info)",
            "Hebrew OT, Greek NT and the Hebrew–Greek–English verse mapping: STEPBible.org TAHOT, TAGNT and TVTMS (through lane OL's mapping), Tyndale House, Cambridge, CC BY 4.0",
            "The Treasury of Scripture Knowledge (c. 1880), public domain",
            "The Septuagint, Brenton's edition (1851), public domain",
        ],
        "sources": [{k: s[k] for k in ("id", "title", "licence", "role")} for s in src["sources"]],
        "links": [link_json(l) for l in links],
    }
    path = OUT / "intra-biblical-refs.json"
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=False) + "\n")
    schema_path = OUT / "intra-biblical-refs.schema.json"
    schema_path.write_text((HERE / "intra-biblical-refs.schema.json").read_text())
    sqlite_path = OUT / "intra-biblical-refs.sqlite"
    write_sqlite(links, sqlite_path, data["attribution"])
    st = stats(links)
    (OUT / "intra-biblical-refs.stats.json").write_text(json.dumps(st, indent=1) + "\n")
    (HERE / "STATS.md").write_text(stats_markdown(st, len(links)))
    inputs = []
    for s in src["sources"]:
        for f in s.get("files", [s.get("file")]):
            inputs.append({"file": f, "sha256": sha(RAW / f)})
    inputs.append({"file": "bundle-app.sqlite (English: BSB, KJV)", "sha256": sha(PACK)})
    if OL.exists():
        inputs.append({"file": "original.sqlite (lane OL: MT↔LXX mapping, Swete)", "sha256": sha(OL)})
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "gitSha": os.popen(f"git -C {HERE} rev-parse HEAD 2>/dev/null").read().strip(),
        "inputs": inputs,
        "files": [{"path": p.name, "bytes": p.stat().st_size, "sha256": sha(p)} for p in (path, schema_path, sqlite_path)],
        "rows": len(links),
        "versification": (f"lane OL's original.sqlite (packVersion {corpus_ol_version()})" if OL.exists()
                          else "XR's own alignment (no OL pack)"),
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"wrote {path} ({path.stat().st_size / 1e6:.1f} MB, {len(links)} links)", file=sys.stderr)
    print(json.dumps(st["totals"], indent=1))


TYPE_CODE = {"quotation-formula": 0, "quotation": 1, "allusion": 2, "echo": 3}
SQLITE_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE books (id INTEGER PRIMARY KEY, osis TEXT NOT NULL UNIQUE);
-- one row per link, from the citing verse to the cited verse; "cited by" reads links_by_to.
-- Verse keys: book * 1000000 + chapter * 1000 + verse, KJV versification (the pack's keys).
CREATE TABLE links (
  from_vk INTEGER NOT NULL, to_vk INTEGER NOT NULL,
  type INTEGER NOT NULL,          -- 0 quotation-formula, 1 quotation, 2 allusion, 3 echo
  confidence REAL NOT NULL,
  mark INTEGER NOT NULL,          -- 1: drawn beside the citing verse (a rule or the dotted mark)
  parallel INTEGER NOT NULL,      -- 1: synoptic OT passages
  sources INTEGER NOT NULL,       -- bit 0 TSK, bit 1 OpenBible.info
  votes INTEGER,                  -- OpenBible.info's votes
  text_form TEXT,                 -- NT quotations: lxx | mt | both
  lxx_ref TEXT,                   -- the LXX verse compared (LXX numbering)
  from_first INTEGER, from_last INTEGER,   -- the shared words in the citing verse (BSB word indices)
  to_first INTEGER, to_last INTEGER,       -- … and in the cited verse
  PRIMARY KEY (from_vk, to_vk)
) WITHOUT ROWID;
CREATE INDEX links_by_to ON links (to_vk);
"""


def write_sqlite(links: list[Link], path: Path, attribution: list[str]):
    """The app's copy (installed beside the content pack by apps/ios/.../scripts/install-pack): the
    same links, compact. Its own file, so the pack's bytes and its manifest stay as they are."""
    import sqlite3
    if path.exists():
        path.unlink()
    db = sqlite3.connect(path)
    db.executescript(SQLITE_SCHEMA)
    db.executemany("INSERT INTO meta VALUES (?, ?)", [
        ("schemaVersion", str(SCHEMA_VERSION)), ("markThreshold", str(MARK_THRESHOLD)),
        ("versification", "KJV"), ("attribution", "\n".join(attribution)),
        ("contract", "docs/data/intra-biblical-refs.md"),
    ])
    db.executemany("INSERT INTO books VALUES (?, ?)", [(b.n, b.osis) for b in S.CANON])
    rows = []
    for l in links:
        sp = l.spans
        fe, te = sp.get("citingEnglish", {}).get("words"), sp.get("citedEnglish", {}).get("words")
        rows.append((l.citing, l.cited[0], TYPE_CODE[l.type], l.confidence, int(l.mark), int(l.parallel),
                     ("tsk" in l.sources) | (("openbible" in l.sources) << 1), l.votes,
                     l.evidence.get("textForm"), (l.evidence.get("lxx") or {}).get("ref"),
                     fe[0] if fe else None, fe[1] if fe else None, te[0] if te else None, te[1] if te else None))
    db.executemany("INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()
    db.execute("VACUUM")
    db.close()


def probe(corpus: Corpus, pairs: list[str]):
    for p in pairs:
        a, b = p.split(":")
        ka, kb = S.parse_osis(a), S.parse_osis(b)
        f = features(corpus, ka, kb)
        cand = Candidate(ka, kb, kb, tsk=True, votes=10)
        typ, conf, par, ev = classify(f, cand, is_parallel(a.split(".")[0], b.split(".")[0]))
        show = {k: (v.__dict__ if isinstance(v, Match) else v) for k, v in f.items()}
        print(p, typ, conf, json.dumps(ev, ensure_ascii=False))
        for k in ("lxx", "hebrew", "bsb", "kjv"):
            if k in show:
                print("   ", k, show[k]["size"], round(show[k]["weight"], 1), round(show[k]["shared"], 1), " ".join(show[k]["words"]))


def require_inputs():
    """A clear message, not a traceback, when an input isn't there (a clean clone)."""
    if not RAW.exists() or not any(RAW.iterdir()):
        sys.exit(f"no pinned inputs in {RAW}: run pipelines/crossrefs/intra_biblical/fetch.py first (or set XR_RAW)")
    if not PACK.exists():
        sys.exit(f"no content pack at {PACK}: run apps/ios/Packages/AndcrossContent/scripts/install-pack "
                 "(--build from a clean clone), or set XR_PACK")


def main():
    require_inputs()
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", nargs="*")
    args = ap.parse_args()
    corpus = Corpus()
    if args.probe:
        probe(corpus, args.probe)
        return
    cands = gather_candidates()
    links = build(corpus, cands)
    write(links)


if __name__ == "__main__":
    main()
