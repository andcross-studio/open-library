"""Readers for the Strong's side and the Latin side of the alignment.

- `read_tagged`: STEPBible TAGNT (Greek NT) and TAHOT (Hebrew OT) → verses of Strong's tokens.
  STEPBible's disambiguated numbers (`G2424G`, `{H7225G}`) are folded to Strong's own (`G2424`,
  `H7225`); its prefix and suffix numbers (`H9001`–`H9049`: "and", "the", "in", "my" …) are kept
  as alignment tokens but are not Strong's numbers and never map.
- `read_vulgate`: the Clementine Vulgate (eBible USFM) → verse text, footnotes (the Glossa
  Ordinaria) and markers removed.
- `read_tvtms`: STEPBible TVTMS → the Hebrew and Latin numbering of every verse that differs from
  the standard (English) numbering, so `units` can put each tagged verse beside its Latin verse(s).
- `read_lexicon_greek` / `read_lexicon_hebrew`: the key (every Strong's number, its lemma, whether
  it is a name) with the English used by the gloss check.

Book codes: STEPBible's (`Gen`, `1Sa`, `Jhn`) upper-cased are USFM's (`GEN`, `1SA`, `JHN`), so a
reference is (USFM book, chapter, verse) everywhere; a psalm title is verse 0.
Python 3 standard library only.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

Ref = tuple[str, int, int]  # (USFM book, chapter, verse); verse 0 = a psalm title

# --- references ---------------------------------------------------------------------------------

_REF = re.compile(r"^([0-9]?[A-Za-z][0-9A-Za-z]*)\.(\d+)[.:](\d+|Title)(?:\.\d+)?$")


def parse_ref(s: str) -> Ref | None:
    """`Gen.1.1`, `Psa.3:Title`, `Exo.28:22.1` (a subverse: its verse) → ("GEN", 1, 1)."""
    m = _REF.match(s.strip())
    if not m:
        return None
    book, ch, v = m.groups()
    return (book.upper(), int(ch), 0 if v == "Title" else int(v))


def fmt_ref(r: Ref) -> str:
    return f"{r[0]}.{r[1]}.{r[2]}"


# --- the tagged texts ---------------------------------------------------------------------------

_STRONG = re.compile(r"([GH])0*(\d+)[A-Za-z]?")
FILLER_MIN = 9000  # H9001…: STEPBible's prefixes and suffixes, not Strong's numbers


def strong_id(tag: str) -> str | None:
    """`G2424G` → `G2424`; `{H7225G}` → `H7225`; `H9003` → `H9003`; anything else → None."""
    m = _STRONG.search(tag)
    return f"{m.group(1)}{int(m.group(2))}" if m else None


def is_filler(sid: str) -> bool:
    return sid.startswith("H") and int(sid[1:]) >= FILLER_MIN


@dataclass
class Verse:
    ref: Ref  # the key used for versification: Hebrew numbering (OT), standard numbering (NT)
    tokens: list[str] = field(default_factory=list)  # Strong's IDs in text order (fillers kept)


# TAHOT row types we read: L (Leningrad) and its marked variants, Q (qere). Not K-only, X (words
# only in other witnesses), R (restored) or V (variant readings).
_TAHOT_ROW = re.compile(r"^([0-9]?[A-Za-z]+\.\d+\.\d+)(?:\((\d+\.\d+)\))?#\d+=([A-Za-z]+)")
_TAGNT_ROW = re.compile(r"^([0-9]?[A-Za-z]+\.\d+\.\d+)#\d+=([A-Za-z]+)")


def _tahot_rows(lines: Iterable[str]) -> Iterator[tuple[Ref, list[str]]]:
    for line in lines:
        m = _TAHOT_ROW.match(line)
        if not m:
            continue
        eng, heb, kind = m.groups()
        if not (kind[0] in "LQ"):
            continue
        r = parse_ref(eng)
        if heb:  # the Hebrew chapter.verse when it differs from the English
            ch, v = heb.split(".")
            r = (r[0], int(ch), int(v))
        cols = line.rstrip("\n").split("\t")
        tags = cols[4] if len(cols) > 4 else ""
        ids = [s for s in (strong_id(t) for t in re.split(r"[/\\]", tags)) if s]
        yield r, ids


def greek_key(s: str) -> str:
    """Greek without accents or breathings, lower case, final sigma folded: ὑμῖν → υμιν."""
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c) and c.isalpha()).replace("ς", "σ")


# Strong's numbered some common inflected forms on their own (G2076 ἐστί, G5213 ὑμῖν, G2258 ἦν);
# STEPBible tags the word with its lemma's number and gives Strong's form number in "Alt Strongs".
FORM_NUMBERS: dict[str, str] = {}  # filled by use_form_numbers(): Strong's number → its Greek key
FORM_NUMBERS_SPACED: dict[str, str] = {}  # the same, words kept apart (ἵνα μή → "ινα μη")


def use_form_numbers(lemmas: dict[str, str]) -> None:
    FORM_NUMBERS.clear()
    FORM_NUMBERS.update({sid: greek_key(lem) for sid, lem in lemmas.items() if lem})
    FORM_NUMBERS_SPACED.clear()
    FORM_NUMBERS_SPACED.update({sid: " ".join(greek_key(p) for p in lem.split()) for sid, lem in lemmas.items() if lem})


def _form_number(word: str, alt: str) -> str | None:
    """The Alt Strongs number when Strong's spells it like the word (a form number), else None."""
    alts = [a for a in (strong_id(x) for x in alt.split(",")) if a]
    if len(alts) != 1 or alts[0] not in FORM_NUMBERS:
        return None
    w, a = greek_key(word.split("(")[0]), FORM_NUMBERS[alts[0]]
    if not w or not a:
        return None
    if w == a or w.rstrip("ν") == a.rstrip("ν") or difflib.SequenceMatcher(None, w, a).ratio() >= 0.8:
        return alts[0]
    if " " in FORM_NUMBERS_SPACED.get(alts[0], "") and FORM_NUMBERS_SPACED[alts[0]].split()[0] == w:
        return alts[0]  # a two-word number (G3363 ἵνα μή) on its first word
    return None


def _tagnt_rows(lines: Iterable[str]) -> Iterator[tuple[Ref, list[str]]]:
    for line in lines:
        m = _TAGNT_ROW.match(line)
        if not m:
            continue
        r = parse_ref(m.group(1))
        cols = line.rstrip("\n").split("\t")
        tag = cols[3].split("=")[0] if len(cols) > 3 else ""
        ids = [s for s in (strong_id(t) for t in tag.split("+")) if s]
        if len(ids) == 1 and len(cols) > 12 and cols[12].strip():
            ids = [_form_number(cols[1], cols[12]) or ids[0]]
        yield r, ids


def read_tagged(paths: Iterable[Path], kind: str) -> list[Verse]:
    """Verses in file order. `kind` is "tahot" (OT; keyed by the Hebrew reference) or "tagnt"."""
    rows = _tahot_rows if kind == "tahot" else _tagnt_rows
    verses: dict[Ref, Verse] = {}
    for p in paths:
        with open(p, encoding="utf-8-sig") as f:
            for r, ids in rows(f):
                verses.setdefault(r, Verse(r)).tokens.extend(ids)
    return list(verses.values())


# --- the Vulgate --------------------------------------------------------------------------------

_FOOTNOTE = re.compile(r"\\f\s.*?\\f\*", re.S)
_MARKER = re.compile(r"\\[a-z]+[0-9]*\*?")


def _usfm_verses(text: str) -> Iterator[tuple[int, int, str]]:
    text = _FOOTNOTE.sub(" ", text)
    ch = 0
    cur: list | None = None
    for tok in re.split(r"(\\c\s+\d+|\\v\s+\d+)", text):
        if tok.startswith("\\c"):
            if cur:
                yield cur[0], cur[1], " ".join(cur[2])
            cur = None
            ch = int(tok.split()[1])
        elif tok.startswith("\\v"):
            if cur:
                yield cur[0], cur[1], " ".join(cur[2])
            cur = [ch, int(tok.split()[1]), []]
        elif cur is not None:
            cur[2].append(_MARKER.sub(" ", tok))
    if cur:
        yield cur[0], cur[1], " ".join(cur[2])


def read_vulgate(zip_path: Path) -> dict[Ref, str]:
    """Every verse of the Clementine Vulgate, keyed in its own (Latin) numbering."""
    out: dict[Ref, str] = {}
    with zipfile.ZipFile(zip_path) as z:
        for name in sorted(z.namelist()):
            if not name.endswith(".usfm"):
                continue
            text = z.read(name).decode("utf-8-sig")
            m = re.search(r"\\id\s+([0-9A-Z]{3})", text)
            if not m:
                continue
            book = m.group(1)
            for ch, v, body in _usfm_verses(text):
                out[(book, ch, v)] = " ".join(body.split())
    return out


_WORD = re.compile(r"[A-Za-zÀ-ÿæœÆŒ]+")


def latin_words(text: str) -> list[str]:
    """The words of a Latin verse, as printed (case and marks kept)."""
    return _WORD.findall(text)


# --- versification (TVTMS, expanded section) ----------------------------------------------------


def read_tvtms(path: Path) -> dict[str, dict[Ref, set[Ref]]]:
    """For "Hebrew" and "Latin": source reference → the standard references it stands for, from
    every expanded row whose SourceType names that tradition (`Latin`, `Hebrew+Latin+Greek`, …; not
    `Latin2`). A reference not listed is the same in both numberings."""
    want = {"Hebrew", "Latin"}
    out: dict[str, dict[Ref, set[Ref]]] = {t: defaultdict(set) for t in want}
    inside = False
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            if line.startswith("#DataStart(Expanded)"):
                inside = True
                continue
            if line.startswith("#DataEnd(Expanded)"):
                break
            if not inside:
                continue
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 3:
                continue
            types = set(cols[0].strip().split("+"))
            src, std = parse_ref(cols[1]), parse_ref(cols[2])
            if not src or not std:
                continue
            for t in types & want:
                out[t][src].add(std)
    return {t: dict(m) for t, m in out.items()}


@dataclass
class Unit:
    """Tagged verse(s) and the Latin verse(s) that translate them: the alignment's sentence pair."""

    tagged: list[Ref]
    latin: list[Ref]
    tokens: list[str]  # Strong's IDs (fillers kept), in order
    words: list[str]  # Latin words as printed, in order

    @property
    def ref(self) -> str:
        return fmt_ref(self.tagged[0])


def units(tagged: list[Verse], vulgate: dict[Ref, str], tvtms: dict[str, dict[Ref, set[Ref]]], testament: str) -> list[Unit]:
    """Pair tagged verses with Vulgate verses through the standard numbering, as connected groups
    (a verse the Vulgate splits or merges joins its neighbours in one unit). OT verses are keyed by
    their Hebrew reference, NT verses by the standard one; Vulgate verses by their Latin reference.
    Tagged verses with no Vulgate verse (and Vulgate verses with no tagged verse) are dropped."""
    heb = tvtms["Hebrew"] if testament == "OT" else {}
    lat = tvtms["Latin"]
    books = {v.ref[0] for v in tagged}
    parent: dict[tuple, tuple] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for v in tagged:
        for std in heb.get(v.ref, {v.ref}):
            union(("t",) + v.ref, ("s",) + std)
    for r in vulgate:
        if r[0] not in books:
            continue
        for std in lat.get(r, {r}):
            union(("l",) + r, ("s",) + std)
    groups: dict[tuple, dict[str, list[Ref]]] = defaultdict(lambda: {"t": [], "l": []})
    for node in list(parent):
        if node[0] in "tl":
            groups[find(node)][node[0]].append(node[1:])
    by_ref = {v.ref: v for v in tagged}
    order = {v.ref: i for i, v in enumerate(tagged)}
    out = []
    for g in groups.values():
        if not g["t"] or not g["l"]:
            continue
        t = sorted(g["t"], key=order.__getitem__)
        latin = sorted(g["l"])
        out.append(Unit(t, latin, [s for r in t for s in by_ref[r].tokens], [w for r in latin for w in latin_words(vulgate[r])]))
    out.sort(key=lambda u: order[u.tagged[0]])
    return out


def merge_short(us: list[Unit], low: float = 0.4, high: float = 3.0, most: int = 4) -> list[Unit]:
    """Join a unit to the next when its Latin is far shorter or longer than its source (Jerome's
    verse breaks often fall elsewhere: Lev 5:23 is "convicta delicti," in Latin 6:4), until the
    ratio is plausible or `most` verses are joined. Only neighbours in one book are joined."""

    def ratio(u: Unit) -> float:
        n = sum(1 for t in u.tokens if not is_filler(t))
        return len(u.words) / n if n else 1.0

    out: list[Unit] = []
    for u in us:
        prev = out[-1] if out else None
        if prev and prev.tagged[0][0] == u.tagged[0][0] and len(prev.tagged) < most and not (low <= ratio(prev) <= high):
            out[-1] = Unit(prev.tagged + u.tagged, sorted(set(prev.latin + u.latin)), prev.tokens + u.tokens, prev.words + u.words)
        else:
            out.append(u)
    return out


# --- the key: Strong's numbers and their English ------------------------------------------------


@dataclass
class Number:
    id: str  # "G26", "H430"
    lemma: str
    used: bool = True  # False: Strong's "Not Used" numbers (G2717, G3203–G3302)
    name: bool = False  # a proper name (Strong's pos n-pr*, STEPBible morph "N:")
    lang: str = ""  # "greek", "hebrew", "aramaic"
    translit: str = ""  # Strong's transliteration (for names)
    pos: frozenset = frozenset()  # coarse parts of speech, from STEPBible's word types
    gloss: str = ""  # STEPBible's short gloss
    english: str = ""  # Strong's definition and KJV renderings, plus Abbott-Smith (G) or BDB (H)


def read_stepbible_lexicon(path: Path, definitions: bool) -> dict[str, dict]:
    """TBESG / TBESH rows by Strong's number: the glosses and word types of the number's
    disambiguated entries; with `definitions`, also their definitions (TBESG only: TBESH's are
    Abridged BDB, which STEPBible says needs Online Bible's permission, so they are never read)."""
    out: dict[str, dict] = {}
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 7 or not re.match(r"^[GH]\d{4}", cols[0]):
                continue
            sid = strong_id(cols[0])
            d = out.setdefault(sid, {"gloss": [], "morph": [], "defs": []})
            d["gloss"].append(cols[6].strip())
            d["morph"].append(cols[5].strip())
            if definitions and len(cols) > 7:
                d["defs"].append(re.sub(r"<[^>]+>", " ", cols[7]))
    return out


_MORPH_POS = {"N": "noun", "V": "verb", "A": "adjective", "ADV": "adverb", "PREP": "preposition", "CONJ": "conjunction",
              "COND": "conjunction", "PRT": "particle", "NEG": "particle", "INJ": "interjection", "INTJ": "interjection",
              "P": "pronoun", "R": "pronoun", "D": "pronoun", "F": "pronoun", "S": "pronoun", "Q": "pronoun", "K": "pronoun",
              "I": "pronoun", "PERP": "pronoun", "DEMP": "pronoun", "INTG": "pronoun", "RELP": "pronoun", "INTP": "pronoun"}


def morph_pos(morphs: list[str]) -> frozenset[str]:
    """STEPBible's word types (`G:N-F`, `H:Adv`, `A:DemP`, `N:N-M-P`) → coarse parts of speech."""
    out = set()
    for m in morphs:
        for part in m.split("/"):
            code = part.strip().split(":", 1)[-1].split("-")[0].upper()
            if code in _MORPH_POS:
                out.add(_MORPH_POS[code])
    return frozenset(out)


def _is_name_morph(morphs: list[str]) -> bool:
    return bool(morphs) and all(m.startswith("N:") for m in morphs if m)


def read_lexicon_greek(strongs_xml: Path, tbesg: Path) -> dict[str, Number]:
    root = ET.parse(strongs_xml).getroot()
    step = read_stepbible_lexicon(tbesg, definitions=True)
    out: dict[str, Number] = {}
    for e in root.iter("entry"):
        n = int(e.get("strongs", "0"))
        sid = f"G{n}"
        greek = e.find("greek")
        s = step.get(sid, {"gloss": [], "morph": [], "defs": []})
        if greek is None:
            out[sid] = Number(sid, "", used=False, lang="greek")
            continue
        text = " ".join(" ".join(x.itertext()) for x in (e.find("strongs_def"), e.find("kjv_def")) if x is not None)
        out[sid] = Number(
            sid, greek.get("unicode", "").strip(), name=_is_name_morph(s["morph"]), lang="greek", translit=greek.get("translit", ""),
            gloss="; ".join(dict.fromkeys(g for g in s["gloss"] if g)), pos=morph_pos(s["morph"]),
            english=" ".join([text, *s["gloss"], *s["defs"]]),
        )
    return out


_OSHB = "{http://openscriptures.github.com/morphhb/namespace}"


def read_bdb(bdb_xml: Path, index_xml: Path) -> dict[str, str]:
    """Strong's H-number → the definitions (`<def>`) of its BDB entries."""
    defs: dict[str, list[str]] = {}
    for e in ET.parse(bdb_xml).getroot().iter(_OSHB + "entry"):
        defs[e.get("id")] = [" ".join(d.itertext()) for d in e.iter(_OSHB + "def")]
    out: dict[str, list[str]] = defaultdict(list)
    for e in ET.parse(index_xml).getroot().iter(_OSHB + "entry"):
        xref = e.find(_OSHB + "xref")
        if xref is None or not xref.get("strong") or not xref.get("bdb"):
            continue
        sid = f"H{int(re.sub(r'[^0-9]', '', xref.get('strong')) or 0)}"
        out[sid].extend(defs.get(xref.get("bdb"), []))
    return {k: "; ".join(v) for k, v in out.items()}


def read_lexicon_hebrew(strongs_xml: Path, tbesh: Path, bdb: dict[str, str]) -> dict[str, Number]:
    step = read_stepbible_lexicon(tbesh, definitions=False)
    out: dict[str, Number] = {}
    for e in ET.parse(strongs_xml).getroot().iter(_OSHB + "entry"):
        sid = e.get("id")
        w = e.find(_OSHB + "w")
        pos = (w.get("pos") or "") if w is not None else ""
        lang = (w.get("{http://www.w3.org/XML/1998/namespace}lang") or "") if w is not None else ""
        s = step.get(sid, {"gloss": [], "morph": []})
        text = " ".join(" ".join(x.itertext()) for x in (e.find(_OSHB + "meaning"), e.find(_OSHB + "usage")) if x is not None)
        out[sid] = Number(
            sid, (w.text or "").strip() if w is not None else "",
            name=pos.startswith("n-pr") or lang == "x-pn" or _is_name_morph(s["morph"]),
            lang={"heb": "hebrew", "arc": "aramaic", "x-pn": "hebrew"}.get(lang, lang),
            translit=(w.get("xlit") or "") if w is not None else "",
            gloss="; ".join(dict.fromkeys(g for g in s["gloss"] if g)), pos=morph_pos(s["morph"]),
            english=" ".join([text, *s["gloss"], bdb.get(sid, "")]),
        )
    return out
