"""A Latin lemmatizer from William Whitaker's WORDS data (DICTLINE.GEN + INFLECTS.LAT).

Our own code: WORDS' method (a form is a stem + an ending whose part of speech, declension or
conjugation and stem key agree with a dictionary line) on WORDS' public data, with no part of its
Ada program. `Analyzer.lemmas(word)` gives every dictionary entry the word can be a form of; the
alignment, not this module, decides among them.

- Spelling is compared with `normalize.norm` (marks stripped, æ → ae, j → i, v → u, lower case).
- Enclitics: when a word has no analysis, -que, -ne, -ve and -cum (mecum, nobiscum) are tried off
  the end; the enclitic is returned as its own word.
- `esse` is not a DICTLINE line (WORDS builds it in); it is added here as the line WORDS implies
  (stems s / – / fu / fut, conjugation 5 1, TO_BEING).
- UNIQUES.LAT (about 150 irregular forms with no lemma named) and ADDONS (prefixes, suffixes)
  are not used.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "lexicon"))  # after this folder: its build.py, fetch.py are ours
from normalize import norm  # noqa: E402  (pipelines/latin-vulgate/lexicon: one normalization for both tools)

# coarse parts of speech, as pipelines/latin-vulgate/lexicon names them (lila.POS values)
POS = {"N": "noun", "ADJ": "adjective", "V": "verb", "ADV": "adverb", "PREP": "preposition",
       "CONJ": "conjunction", "INTERJ": "interjection", "PRON": "pronoun", "NUM": "numeral", "PACK": "pronoun"}
FAMILY = {"VPAR": "V", "SUPINE": "V"}  # inflections that form a verb's participles and supines
_INFLECTED = {"N", "ADJ", "V", "VPAR", "SUPINE", "PRON", "NUM", "PACK"}


@dataclass(frozen=True)
class Entry:
    id: int  # the DICTLINE line number (1-based; 0 for the built-in esse)
    stems: tuple[str, str, str, str]  # normalized; "" = none
    pos: str  # WORDS' code: N, ADJ, V, …
    which: int
    var: int
    gender: str  # N: M F N C X; else ""
    kind: str  # N: noun kind (T thing, P person, N name, L place …); V: X, DEP, TRANS …; PRON: REL …
    freq: str  # A (very frequent) … F, I, M, N
    meaning: str
    citation: str = ""  # the dictionary form ("dico", "rex", "bonus"), normalized

    @property
    def coarse_pos(self) -> str:
        if self.pos == "N" and self.kind == "N":
            return "proper_noun"
        return POS.get(self.pos, "other")

    @property
    def deponent(self) -> bool:
        return self.pos == "V" and self.kind in ("DEP", "SEMIDEP")


@dataclass(frozen=True)
class Infl:
    pos: str
    which: int
    var: int
    fields: tuple[str, ...]  # N: case number gender; V: tense voice mood person number; …
    key: int  # which stem (1–4)
    ending: str  # normalized
    freq: str


_DICT = re.compile(r"^(.{19})(.{19})(.{19})(.{19})(\S+)(.*?)\s([A-Z]) ([A-Z]) ([A-Z]) ([A-Z]) ([A-Z]) (.*)$")


def read_dictline(path: Path) -> list[Entry]:
    out: list[Entry] = []
    with open(path, encoding="latin-1") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            m = _DICT.match(line.ljust(110))
            if not m:
                continue
            stems = tuple("" if s.strip() in ("", "zzz") else norm(s) for s in m.groups()[:4])
            pos = m.group(5)
            rest = m.group(6).split()
            meaning = m.group(12).strip()
            if meaning.startswith("|") and out:  # more senses of the line above
                prev = out[-1]
                if prev.stems == stems and prev.pos == pos:
                    out[-1] = Entry(**{**prev.__dict__, "meaning": prev.meaning + " " + meaning.lstrip("|")})
                    continue
            which = var = 0
            gender = kind = ""
            if pos in _INFLECTED and len(rest) >= 2 and rest[0].isdigit():
                which, var = int(rest[0]), int(rest[1])
                extra = rest[2:]
                if pos == "N":
                    gender = extra[0] if extra else "X"
                    kind = extra[1] if len(extra) > 1 else ""
                else:
                    kind = extra[0] if extra else ""
            else:
                kind = rest[0] if rest else ""
            out.append(Entry(n, stems, pos, which, var, gender, kind, m.group(10), meaning))
    out.append(Entry(0, ("s", "", "fu", "fut"), "V", 5, 1, "", "TO_BEING", "A",
                     "be; exist; (also used to form verb perfect passive tenses) with NOM PERF PPL", "sum"))
    return out


def read_inflects(path: Path) -> list[Infl]:
    out: list[Infl] = []
    with open(path, encoding="latin-1") as f:
        for line in f:
            line = line.split("--", 1)[0].strip()
            if not line:
                continue
            t = line.split()
            pos = t[0]
            if len(t) < 4:
                continue
            freq = t[-1]
            if t[-3] == "0":
                ending, key, mid = "", t[-4], t[1:-4]
            else:
                ending, key, mid = t[-3], t[-5], t[1:-5]
            which = var = 0
            if pos in _INFLECTED:
                which, var, mid = int(mid[0]), int(mid[1]), mid[2:]
            out.append(Infl(pos, which, var, tuple(mid), int(key), norm(ending) if ending else "", freq))
    return out


def read_uniques(path: Path) -> list[tuple[str, str, str]]:
    """UNIQUES.LAT: (normalized form, the grammar line, meaning), three lines per form."""
    lines = [x.rstrip("\r\n") for x in open(path, encoding="latin-1")]
    lines = [x for x in lines if x.strip() and not x.startswith("--")]
    out = []
    for k in range(0, len(lines) - 2, 3):
        out.append((norm(lines[k].strip()), lines[k + 1].strip(), lines[k + 2].strip()))
    return out


def _gender_ok(infl_g: str, entry_g: str) -> bool:
    if infl_g in ("X", "") or entry_g in ("X", ""):
        return True
    if infl_g == "C":
        return entry_g in "MFC"
    if entry_g == "C":
        return infl_g in "MFC"
    return infl_g == entry_g


def fits(i: Infl, e: Entry, for_citation: bool = False) -> bool:
    """Does inflection `i` apply to entry `e`? (part of speech, declension/conjugation, gender).
    `for_citation`: a qui/quis line's dictionary form may come from any variant of its class (WORDS
    writes one line per form: quae, quod …)."""
    if FAMILY.get(i.pos, i.pos) != e.pos and not (e.pos == "PACK" and i.pos == "PRON"):
        return False
    if for_citation and e.pos in ("PRON", "PACK") and e.which == 1 and i.which == 1:
        return True
    if i.pos not in _INFLECTED:
        return True
    if i.which != 0 and i.which != e.which:
        return False
    if i.var != 0 and e.var != 0 and i.var != e.var:  # var 0 on either side: any variant
        return False
    if i.pos == "N" and len(i.fields) >= 3 and not _gender_ok(i.fields[2], e.gender):
        return False
    return True


_FREQ = "ABCDEFIMN"


_NOMINAL_ORDER = (("NOM", "S"), ("NOM", "P"), ("GEN", "S"), ("GEN", "X"), ("GEN", "P"))
_GENDER_ORDER = "MCXFN"


def _citation_infl(e: Entry, infls: list[Infl]) -> Infl | None:
    """The inflection that gives the entry's dictionary form: nominative singular (masculine
    first; plural or genitive for words without one: nos, sui), first person singular present
    indicative (passive for deponents; third person for impersonals; perfect for defectives)."""

    def rank(i: Infl) -> tuple | None:
        if not fits(i, e, for_citation=True) or not (e.stems[i.key - 1] or e.id == 0):
            return None
        f = i.fields
        if e.pos in ("N", "PRON", "PACK", "ADJ", "NUM"):
            if i.pos != (e.pos if e.pos != "PACK" else "PRON") or len(f) < 3 or (f[0], f[1]) not in _NOMINAL_ORDER:
                return None
            if e.pos == "ADJ" and len(f) >= 4 and f[3] not in ("POS", "X"):
                return None
            if e.pos == "NUM" and (len(f) < 4 or f[3] != "CARD"):
                return None
            g = _GENDER_ORDER.find(f[2]) if f[2] in _GENDER_ORDER else 9
            if e.pos == "N":
                return (_NOMINAL_ORDER.index((f[0], f[1])), i.var != e.var, 0, 0)
            if e.pos in ("PRON", "PACK") and e.which == 1:  # the qui/quis family, one WORDS line per form
                want = "C" if e.kind in ("INTERR", "INDEF") else "M"
                if e.pos == "PACK":  # quidam, quicumque, quilibet; quisque, quisnam, quispiam
                    want = "M" if tackon(e) in _QUI_TACKONS else "C"
                g = 0 if f[2] == want else 1 + g
            return (_NOMINAL_ORDER.index((f[0], f[1])), g, _FREQ.find(i.freq), i.var != e.var)
        if e.pos == "V":
            if i.pos != "V" or len(f) < 5 or f[2] != "IND":
                return None
            voice = "PASSIVE" if e.kind == "DEP" else "ACTIVE"
            tense, person = ("PERF", "1") if e.kind == "PERFDEF" else ("PRES", "3" if e.kind == "IMPERS" else "1")
            if f[0] == tense and f[1] == voice and f[4] == "S" and f[3] == person:
                return (0, i.var != e.var, 0, 0)
            if f[0] == tense and f[1] == voice and f[4] == "S" and f[3] in "123":  # defective (aio: ait)
                return (1, i.var != e.var, int(f[3]), 0)
        return None

    ranked = [(r, i) for i in infls if (r := rank(i)) is not None]
    if not ranked:
        return None
    # (form, the entry's own variant before the class-wide one, gender), then stem 1, the commoner ending
    ranked.sort(key=lambda ri: (ri[0], ri[1].key, _FREQ.find(ri[1].freq) if ri[1].freq in _FREQ else 9))
    return ranked[0][1]


_QUI_TACKONS = {"dam", "cumque", "cunque", "libet", "lubet"}
_TACKON = re.compile(r"\(w/-([a-z]+)")


def tackon(e: Entry) -> str:
    """The particle a PACK line (and is/ea/id's -dem line) needs: quidam, quisque, idem."""
    m = _TACKON.match(e.meaning)
    return norm(m.group(1)) if m and (e.pos == "PACK" or (e.pos == "PRON" and "ONLY" in e.meaning[:12])) else ""


def citation(e: Entry, infls: list[Infl]) -> str:
    if e.citation:
        return e.citation
    if tackon(e):
        i = _citation_infl(e, infls)
        if i is not None:
            return e.stems[i.key - 1] + i.ending + tackon(e)
    if e.pos in _INFLECTED and not (e.pos == "N" and e.which == 9):
        i = _citation_infl(e, infls)
        if i is not None:
            return e.stems[i.key - 1] + i.ending
    return e.stems[0] or e.stems[1]


_STOP = {"be", "to", "of", "the", "a", "an", "and", "or", "in", "on", "at", "for", "with", "by", "w", "pl", "abb"}


def _meaning_words(m: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", m.lower()) if w not in _STOP]


ENCLITICS = ("que", "ne", "ue", "cum")


@dataclass
class Analyzer:
    entries: list[Entry]
    infls: list[Infl]
    by_ending: dict[str, list[Infl]] = field(default_factory=dict)
    by_stem: dict[tuple[str, int, str], list[Entry]] = field(default_factory=dict)
    _cache: dict[str, tuple[Entry, ...]] = field(default_factory=dict)
    tackon_lines: list[Entry] = field(default_factory=list)

    uniques: dict[str, list[Entry]] = field(default_factory=dict)

    @classmethod
    def load(cls, dictline: Path, inflects: Path, uniques: Path | None = None) -> Analyzer:
        """With `uniques`, an irregular form (vult) joins the dictionary lines with its part of
        speech and the very same meaning (volo); a unique form with no such line is not used."""
        infls = read_inflects(inflects)
        entries = [Entry(**{**e.__dict__, "citation": citation(e, infls)}) for e in read_dictline(dictline)]
        by_class: dict[tuple[str, int, int], list[Entry]] = defaultdict(list)
        for e in entries:
            by_class[(e.pos, e.which, e.var)].append(e)
        uniq: dict[str, list[Entry]] = defaultdict(list)
        for form, pos_line, meaning in read_uniques(uniques) if uniques else ():
            t = pos_line.split()
            if len(t) < 3 or not t[1].isdigit():
                continue
            words = set(_meaning_words(meaning))
            scored = [(len(words & set(_meaning_words(e.meaning))), e) for e in by_class.get((t[0], int(t[1]), int(t[2])), ())
                      if e.citation[:1] == form[:1]]
            best = max((n for n, _ in scored), default=0)
            if best:
                uniq[form].extend(e for n, e in scored if n == best)
        by_ending: dict[str, list[Infl]] = defaultdict(list)
        for i in infls:
            by_ending[i.ending].append(i)
        by_stem: dict[tuple[str, int, str], list[Entry]] = defaultdict(list)
        for e in entries:
            for k, s in enumerate(e.stems, 1):
                if s or e.id == 0:
                    by_stem[(s, k, e.pos)].append(e)
        return cls(entries, infls, dict(by_ending), dict(by_stem), uniques={k: v for k, v in uniq.items() if v},
                   tackon_lines=[e for e in entries if tackon(e)])

    def analyze(self, w: str) -> tuple[Entry, ...]:
        """The entries a normalized word can be a form of (no enclitic split)."""
        if w in self._cache:
            return self._cache[w]
        found: dict[int, Entry] = {e.id: e for e in self.uniques.get(w, ())}
        for cut in range(len(w), -1, -1):
            stem, ending = w[:cut], w[cut:]
            for i in self.by_ending.get(ending, ()):
                fam = FAMILY.get(i.pos, i.pos)
                for e in self.by_stem.get((stem, i.key, fam), ()):
                    if fits(i, e) and not (e.pos == "PRON" and tackon(e)):  # idem's line needs its -dem
                        found[e.id] = e
        for e in self.tackon_lines:  # quidam = qui + dam; eiusdem = eius + dem
            t = tackon(e)
            if len(w) > len(t) and w.endswith(t) and self._is_form(w[: -len(t)], e):
                found[e.id] = e
        out = tuple(sorted(found.values(), key=lambda e: e.id))
        self._cache[w] = out
        return out

    def _is_form(self, host: str, e: Entry) -> bool:
        for cut in range(len(host), -1, -1):
            for i in self.by_ending.get(host[cut:], ()):
                if i.pos == "PRON" and e.stems[i.key - 1] == host[:cut] and fits(i, e, for_citation=True):
                    return True
        return False

    def lemmas(self, word: str) -> list[tuple[Entry, ...]]:
        """The word's analyses as one or two words: [entries] or, for an enclitic, [host, enclitic]."""
        w = norm(word)
        if not w:
            return []
        whole = self.analyze(w)
        if whole:
            return [whole]
        for enc in ENCLITICS:
            if len(w) > len(enc) + 1 and w.endswith(enc):
                host = self.analyze(w[: -len(enc)])
                if host:
                    return [host, self.analyze(enc)]
        synco = self.syncope(w)
        if synco:
            return [synco]
        for k in range(2, len(w) - 4):  # unusquisque, unumquodque: a word + a PACK line
            right = tuple(e for e in self.analyze(w[k:]) if e.pos == "PACK")
            left = self.analyze(w[:k]) if right else ()
            if left:
                return [left, right]
        return [()]

    # contracted perfect endings → the full ones (normalized: v is u)
    _SYNCOPE = (("issent", "iuissent"), ("isset", "iuisset"), ("issem", "iuissem"), ("isse", "iuisse"), ("istis", "iuistis"),
                ("isti", "iuisti"), ("ierunt", "iuerunt"), ("ierant", "iuerant"), ("ierat", "iuerat"), ("ieram", "iueram"),
                ("ieritis", "iueritis"), ("ierit", "iuerit"), ("ierim", "iuerim"), ("iero", "iuero"), ("iit", "iuit"), ("ii", "iui"),
                ("assent", "auissent"), ("asset", "auisset"), ("asse", "auisse"), ("astis", "auistis"), ("asti", "auisti"),
                ("arunt", "auerunt"), ("arant", "auerant"), ("arat", "auerat"), ("aram", "aueram"),
                ("esse", "euisse"), ("erunt", "euerunt"), ("osse", "ouisse"), ("osti", "ouisti"), ("ostis", "ouistis"), ("orunt", "ouerunt"))

    def syncope(self, w: str) -> tuple[Entry, ...]:
        """Contracted perfects (abiit = abivit, audisset = audivisset, amasse = amavisse, nosti =
        novisti): verbs only."""
        for end, full in self._SYNCOPE:
            if w.endswith(end):
                got = tuple(e for e in self.analyze(w[: -len(end)] + full) if e.pos == "V")
                if got:
                    return got
        return ()
