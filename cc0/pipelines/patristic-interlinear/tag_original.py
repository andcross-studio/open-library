#!/usr/bin/env python3
"""Original-language morphological tagger bridge (`grc`, `la`, `syr`) linked directly
to `app-pack:original` (`original.sqlite`) with ZERO lexicon duplication.

Emits the exact 6-field wire format (raw DEFLATE RFC 1951, matching `verse.words`):
    surface \\t lemma_id \\t lemma \\t morph \\t gloss \\t translit

Standalone original-language taggers:
  - Latin (`la`): offline Clementine Vulgate corpus/suffix/enclitic analyzer mapped onto
    `original.sqlite`'s `lang = 'la'` `lemma:N` entries (with optional external Latin
    tagger plugin when `--latin-sources` is supplied).
  - Greek (`grc`): clean-room polytonic Greek morphological lemmatizer/tagger over
    `original.sqlite`'s `lang = 'grc'` (`G...` / `XG...`) lexicon + `gnt`/`lxx`
    inflected empirical forms + Greek declension/conjugation/augment/preverb analyzer
    + SBL academic transliterator.
  - Syriac (`syr`): `pipelines/syriac-peshitta/{syriac_morph,syriac_norm}.py` over
    `data/lexicon/syriac/` (Jennings 1926 & Payne Smith 1903, Worldwide PD) mapped onto
    `original.sqlite`'s `lang = 'syr'` `XS...` entries.

Pure Python 3.9+ stdlib, deterministic, clean-room.
"""
from __future__ import annotations

import collections
import dataclasses
import pathlib
import re
import sqlite3
import sys
import unicodedata
import zlib
from typing import Iterable, Sequence

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
SYR_TOOLS = REPO / "pipelines" / "syriac-peshitta"
SYR_LEXICON_DIR = REPO / "data" / "lexicon" / "syriac"


# --------------------------------------------------------------------------- 6-field wire format

@dataclasses.dataclass(slots=True)
class TaggedToken:
    """One morphologically tagged original-language token in the 6-field wire format."""

    surface: str
    lemma_id: str             # Canonical LemmaKey ('G3056', 'XG00042', 'lemma:94246', 'XS00001') or ''
    lemma: str                # Display headword
    morph: str                # Canonical morph code ('N-NSM', 'V-AAI-3S', 'L-...', 'S-...') or ''
    gloss: str                # Concise contextual English gloss
    translit: str             # Scholarly transliteration (SBL Greek, East Syriac; '' for Latin)
    in_original_sqlite: bool = False
    lexicon_row_id: int | None = None

    def to_tsv_line(self) -> str:
        fields = (self.surface, self.lemma_id, self.lemma, self.morph, self.gloss, self.translit)
        return "\t".join(f.replace("\t", " ").replace("\n", " ").replace("\r", " ") for f in fields)


def encode_tokens_blob(tokens: Sequence[TaggedToken]) -> bytes:
    """Encode 6-field tokens into a raw DEFLATE (wbits=-15) blob matching `verse.words`."""
    raw = "\n".join(t.to_tsv_line() for t in tokens).encode("utf-8")
    comp = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=-15)
    return comp.compress(raw) + comp.flush()


def decode_tokens_blob(blob: bytes) -> list[TaggedToken]:
    """Decode a raw DEFLATE (wbits=-15) 6-field TSV blob into `TaggedToken` objects."""
    if not blob:
        return []
    text = zlib.decompress(blob, -15).decode("utf-8")
    if not text:
        return []
    out: list[TaggedToken] = []
    for line in text.split("\n"):
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) != 6:
            raise ValueError(f"Expected 6 TSV fields, got {len(parts)}: {line!r}")
        out.append(TaggedToken(parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]))
    return out


# --------------------------------------------------------------------------- original.sqlite lexicon index

@dataclasses.dataclass(frozen=True, slots=True)
class LexEntry:
    id: int
    lang: str
    strongs: str              # '' if NULL in original.sqlite
    lemma: str
    lemma_key: str
    translit: str
    pos: str
    gloss: str
    freq: int


def strip_greek_diacritics(s: str) -> str:
    """Lowercase polytonic Greek with all accents, breathings, and iota subscripts stripped; final ς -> σ."""
    nfd = unicodedata.normalize("NFD", s.lower())
    out = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return out.replace("ς", "σ")


def normalize_greek_accents(s: str) -> str:
    """NFC lowercase polytonic Greek with grave accents folded to acute (matching lxx_keys form_key)."""
    nfd = unicodedata.normalize("NFD", s.lower())
    # Fold combining grave (U+0300) to combining acute (U+0301)
    nfd = nfd.replace("\u0300", "\u0301")
    return unicodedata.normalize("NFC", nfd)


def normalize_latin_key(s: str) -> str:
    """Canonical Latin lookup key: lowercase, strip diacritics, fold j->i, v->u, ligatures."""
    s = s.lower().replace("æ", "ae").replace("œ", "oe")
    nfd = unicodedata.normalize("NFD", s)
    plain = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    plain = plain.replace("j", "i").replace("v", "u")
    return re.sub(r"[^a-z]", "", plain)


class OriginalLexiconIndex:
    """Read-only index over `app-pack:original`'s `original.sqlite` (zero duplication)."""

    def __init__(self, db_path: pathlib.Path, *, load_grc_forms: bool = True, load_la_forms: bool = False):
        self.db_path = db_path
        self.by_id: dict[int, LexEntry] = {}
        self.by_strongs: dict[tuple[str, str], LexEntry] = {}
        self.by_lemma_key: dict[tuple[str, str], list[LexEntry]] = collections.defaultdict(list)
        self.morph_by_id: dict[int, str] = {}
        self.gloss_by_id: dict[int, str] = {}

        # Empirical inflected-form tables mined directly from original.sqlite's own tagged verses
        # Greek: form -> (LexEntry, morph_code, gloss, translit)
        self.grc_exact_forms: dict[str, tuple[LexEntry, str, str, str]] = {}
        self.grc_plain_forms: dict[str, tuple[LexEntry, str, str, str]] = {}
        # Latin fallback: norm_form -> (LexEntry, morph_code, gloss)
        self.la_vul_forms: dict[str, tuple[LexEntry, str, str]] = {}

        self._load(load_grc_forms=load_grc_forms, load_la_forms=load_la_forms)

    def _load(self, *, load_grc_forms: bool, load_la_forms: bool) -> None:
        con = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        try:
            for mid, code in con.execute("SELECT id, code FROM morph"):
                self.morph_by_id[mid] = code
            for gid, text in con.execute("SELECT id, text FROM gloss"):
                self.gloss_by_id[gid] = text

            for row in con.execute(
                "SELECT id, lang, strongs, lemma, lemma_key, translit, pos, gloss, "
                "count_ot + count_nt + count_lxx + words_ot + words_nt + words_lxx "
                "FROM lexicon WHERE lang IN ('grc', 'la', 'syr')"
            ):
                lid, lang, strongs, lemma, lkey, translit, pos, gloss, freq = row
                st = strongs or ""
                entry = LexEntry(
                    id=lid,
                    lang=lang,
                    strongs=st,
                    lemma=lemma or "",
                    lemma_key=lkey or "",
                    translit=translit or "",
                    pos=pos or "",
                    gloss=gloss or "",
                    freq=int(freq or 0),
                )
                self.by_id[lid] = entry
                if st:
                    prev = self.by_strongs.get((lang, st))
                    if prev is None or entry.freq > prev.freq:
                        self.by_strongs[(lang, st)] = entry
                if lang == "grc":
                    k = strip_greek_diacritics(lemma or lkey or "")
                    if k:
                        self.by_lemma_key[("grc", k)].append(entry)
                elif lang == "la":
                    k = normalize_latin_key(lemma or lkey or "")
                    if k:
                        self.by_lemma_key[("la", k)].append(entry)
                elif lang == "syr":
                    k = (lkey or lemma or "").strip()
                    if k:
                        self.by_lemma_key[("syr", k)].append(entry)

            # Rank candidate entries per (lang, lemma_key): prefer entries with a canonical LemmaKey (`strongs != ''`), then higher freq
            for key, entries in self.by_lemma_key.items():
                entries.sort(key=lambda e: (1 if e.strongs else 0, e.freq, -e.id), reverse=True)

            if load_grc_forms:
                self._load_verse_forms_grc(con)
            if load_la_forms:
                self._load_verse_forms_la(con)
        finally:
            con.close()

    def _load_verse_forms_grc(self, con: sqlite3.Connection) -> None:
        exact_counts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        plain_counts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        strip_p = re.compile(r"^[^\u0370-\u03FF\u1F00-\u1FFF]+|[^\u0370-\u03FF\u1F00-\u1FFF]+$")

        for layer, words_blob in con.execute("SELECT layer, words FROM verse WHERE layer IN ('gnt', 'lxx')"):
            if not words_blob:
                continue
            weight = 2 if layer == "gnt" else 1
            txt = zlib.decompress(words_blob, -15).decode("utf-8")
            for line in txt.split("\n"):
                if not line:
                    continue
                parts = line.split("\t")
                if len(parts) < 5 or not parts[2]:
                    continue
                lid = int(parts[2])
                entry = self.by_id.get(lid)
                if entry is None or entry.lang != "grc":
                    continue
                surf = strip_p.sub("", parts[0])
                if not surf:
                    continue
                mcode = self.morph_by_id.get(int(parts[3]), "") if parts[3] else ""
                gl = self.gloss_by_id.get(int(parts[4]), "") if parts[4] else ""
                tr = parts[1] or entry.translit
                payload = (lid, mcode, gl or entry.gloss, tr)
                ef = normalize_greek_accents(surf)
                pf = strip_greek_diacritics(surf)
                exact_counts[ef][payload] += weight
                plain_counts[pf][payload] += weight

        for ef, cnt in exact_counts.items():
            lid, mcode, gl, tr = cnt.most_common(1)[0][0]
            self.grc_exact_forms[ef] = (self.by_id[lid], mcode, gl, tr)
        for pf, cnt in plain_counts.items():
            lid, mcode, gl, tr = cnt.most_common(1)[0][0]
            self.grc_plain_forms[pf] = (self.by_id[lid], mcode, gl, tr)

    def _load_verse_forms_la(self, con: sqlite3.Connection) -> None:
        counts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for (words_blob,) in con.execute("SELECT words FROM verse WHERE layer = 'vul'"):
            if not words_blob:
                continue
            txt = zlib.decompress(words_blob, -15).decode("utf-8")
            for line in txt.split("\n"):
                if not line:
                    continue
                parts = line.split("\t")
                if len(parts) < 5 or not parts[2]:
                    continue
                lid = int(parts[2])
                entry = self.by_id.get(lid)
                if entry is None or entry.lang != "la":
                    continue
                nk = normalize_latin_key(parts[0])
                if not nk:
                    continue
                mcode = self.morph_by_id.get(int(parts[3]), "") if parts[3] else ""
                gl = self.gloss_by_id.get(int(parts[4]), "") if parts[4] else ""
                counts[nk][(lid, mcode, gl or entry.gloss)] += 1
        for nk, cnt in counts.items():
            lid, mcode, gl = cnt.most_common(1)[0][0]
            self.la_vul_forms[nk] = (self.by_id[lid], mcode, gl)

    def lookup_latin(self, lila_id: str | None, lemma_norm: str, pos_hint: str = "") -> LexEntry | None:
        if lila_id:
            hit = self.by_strongs.get(("la", lila_id))
            if hit is not None:
                return hit
        if lemma_norm:
            cands = self.by_lemma_key.get(("la", normalize_latin_key(lemma_norm)))
            if cands:
                if pos_hint:
                    p = pos_hint.split(":")[0]
                    for c in cands:
                        if c.pos.startswith(p):
                            return c
                return cands[0]
        return None

    def lookup_greek_lemma(self, plain_key: str) -> LexEntry | None:
        cands = self.by_lemma_key.get(("grc", plain_key))
        return cands[0] if cands else None

    def lookup_syriac_lemma(self, cons_key: str) -> LexEntry | None:
        cands = self.by_lemma_key.get(("syr", cons_key))
        return cands[0] if cands else None


# --------------------------------------------------------------------------- Clean-room Greek SBL transliterator

_GRC_SIMPLE: dict[str, str] = {
    "α": "a", "β": "b", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "ē", "θ": "th",
    "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p",
    "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "ph", "χ": "ch", "ψ": "ps", "ω": "ō",
}
_GRC_DIPHTHONG_U = {"α", "ε", "η", "ο"}


def translit_greek(word: str) -> str:
    """Clean-room SBL Handbook of Style (§5.3) academic transliteration of polytonic Greek."""
    if not word:
        return ""
    is_cap = any(ch.isupper() for ch in word[:2])
    nfd = unicodedata.normalize("NFD", word.lower())
    # Group base characters with their combining marks
    units: list[tuple[str, set[str]]] = []
    for ch in nfd:
        if unicodedata.category(ch) == "Mn":
            if units:
                units[-1][1].add(ch)
        elif ch in _GRC_SIMPLE:
            units.append((ch, set()))
    if not units:
        return ""

    out: list[str] = []
    has_rough = False
    # Rough breathing (U+0314) on initial vowel/diphthong or initial rho
    if "\u0314" in units[0][1] or (len(units) > 1 and "\u0314" in units[1][1] and units[0][0] in "αεηοουω"):
        has_rough = True
    if has_rough and units[0][0] != "ρ":
        out.append("h")

    n = len(units)
    for i, (base, marks) in enumerate(units):
        nxt = units[i + 1][0] if i + 1 < n else ""
        prv = units[i - 1][0] if i > 0 else ""
        if base == "γ" and nxt in ("γ", "κ", "ξ", "χ"):
            out.append("n")
        elif base == "ρ" and i == 0 and "\u0314" in marks:
            out.append("rh")
        elif base == "υ" and prv in _GRC_DIPHTHONG_U and "\u0308" not in marks:
            out.append("u")
        else:
            out.append(_GRC_SIMPLE[base])
        if "\u0345" in marks:  # iota subscript
            out.append("i")

    res = "".join(out)
    return res[:1].upper() + res[1:] if is_cap else res


# --------------------------------------------------------------------------- Clean-room Greek Morphological Tagger

_GRC_APOSTROPHES = "’ʼ'᾿΄῾"
_GRC_STRIP_PUNCT = re.compile(r"^[^\u0370-\u03FF\u1F00-\u1FFF’ʼ'᾿΄῾]+|[^\u0370-\u03FF\u1F00-\u1FFF’ʼ'᾿΄῾]+$")
_GRC_WORD_CHARS = re.compile(r"[\u0370-\u03FF\u1F00-\u1FFF]")

# Common Greek elisions (plain form without apostrophe -> full plain form)
_GRC_ELISIONS: dict[str, str] = {
    "δ": "δε", "τ": "τε", "θ": "τε", "γ": "γε", "αλλ": "αλλα",
    "μετ": "μετα", "μεθ": "μετα", "κατ": "κατα", "καθ": "κατα",
    "απ": "απο", "αφ": "απο", "επ": "επι", "εφ": "επι",
    "υπ": "υπο", "υφ": "υπο", "παρ": "παρα", "δι": "δια",
    "αν": "ανα", "αντ": "αντι", "ανθ": "αντι", "αμφ": "αμφι",
    "ουδ": "ουδε", "μηδ": "μηδε", "μηθ": "μητε", "ουθ": "ουτε",
    "τουτ": "τουτο", "ταυτ": "ταυτα", "ταυθ": "ταυτα", "αυτ": "αυτο",
    "ιν": "ινα", "οτ": "οτι", "επειδ": "επειδη", "ωσθ": "ωστε", "ωστ": "ωστε",
    "ειθ": "ειτα", "μαλισθ": "μαλιστα", "μαλιστ": "μαλιστα", "γενοιτ": "γενοιτο",
    "ουκ": "ου", "ουχ": "ου", "εξ": "εκ", "εσ": "εισ",
}

# Common Greek crasis forms (plain -> target lemma plain_key)
_GRC_CRASIS: dict[str, tuple[str, str]] = {
    "καγω": ("εγω", "P-1NS"),
    "καμοι": ("εγω", "P-1DS"),
    "καμε": ("εγω", "P-1AS"),
    "καν": ("καν", "CONJ"),
    "κακεινοσ": ("εκεινοσ", "D-NSM"),
    "κακεινο": ("εκεινοσ", "D-NSN"),
    "κακει": ("κακει", "ADV"),
    "κακειθεν": ("κακειθεν", "ADV"),
    "καπειτα": ("επειτα", "ADV"),
    "τουνομα": ("ονομα", "N-NSN"),
    "ταγαθα": ("αγαθοσ", "A-NPN"),
    "ταλλα": ("αλλοσ", "A-NPN"),
    "ταυτο": ("αυτοσ", "P-NSN"),
    "ταυτον": ("αυτοσ", "P-NSN"),
    "ταυτα": ("ουτοσ", "D-NPN"),
    "ταυτη": ("ουτοσ", "D-DSF"),
    "ταυτησ": ("ουτοσ", "D-GSF"),
    "θαιμα": ("αιμα", "N-NSN"),
    "τουναντιον": ("εναντιοσ", "A-ASN"),
    "ωγαθε": ("αγαθοσ", "A-VSM"),
    "καπι": ("επι", "PREP"),
}

# Patristic/Historical proper names (plain_key -> (display_lemma, English gloss))
_GRC_PATRISTIC_NAMES: dict[str, tuple[str, str]] = {
    "κωνσταντινοσ": ("Κωνσταντῖνος", "Constantine"),
    "κωνσταντινου": ("Κωνσταντῖνος", "Constantine"),
    "κωνσταντινω": ("Κωνσταντῖνος", "Constantine"),
    "κωνσταντινον": ("Κωνσταντῖνος", "Constantine"),
    "κωνσταντιοσ": ("Κωνστάντιος", "Constantius"),
    "κωνσταντιου": ("Κωνστάντιος", "Constantius"),
    "λικινιοσ": ("Λικίνιος", "Licinius"),
    "λικινιου": ("Λικίνιος", "Licinius"),
    "λικινιω": ("Λικίνιος", "Licinius"),
    "λικινιον": ("Λικίνιος", "Licinius"),
    "μαξεντιοσ": ("Μαξέντιος", "Maxentius"),
    "μαξεντιου": ("Μαξέντιος", "Maxentius"),
    "μαξεντιον": ("Μαξέντιος", "Maxentius"),
    "μαξιμινοσ": ("Μαξιμῖνος", "Maximinus"),
    "μαξιμινου": ("Μαξιμῖνος", "Maximinus"),
    "διοκλητιανοσ": ("Διοκλητιανός", "Diocletian"),
    "ευσεβιοσ": ("Εὐσέβιος", "Eusebius"),
    "ιγνατιοσ": ("Ἰγνάτιος", "Ignatius"),
    "πολυκαρποσ": ("Πολύκαρπος", "Polycarp"),
    "πολυκαρπου": ("Πολύκαρπος", "Polycarp"),
    "πολυκαρπω": ("Πολύκαρπος", "Polycarp"),
    "βουρρου": ("Βοῦρρος", "Burrhus"),
    "βουρρον": ("Βοῦρρος", "Burrhus"),
    "κροκοσ": ("Κρόκος", "Crocus"),
    "δαμασ": ("Δαμᾶς", "Damas"),
    "βασσοσ": ("Βάσσος", "Bassus"),
    "απολλωνιοσ": ("Ἀπολλώνιος", "Apollonius"),
    "σωτιων": ("Σωτίων", "Sotion"),
    "πολυβιοσ": ("Πολύβιος", "Polybius"),
    "βυζαντιον": ("Βυζάντιον", "Byzantium"),
    "νικαια": ("Νίκαια", "Nicaea"),
    "νικαιαν": ("Νίκαια", "Nicaea"),
    "νικομηδεια": ("Νικομήδεια", "Nicomedia"),
    "σμυρνα": ("Σμύρνα", "Smyrna"),
    "σμυρνη": ("Σμύρνα", "Smyrna"),
    "σμυρνησ": ("Σμύρνα", "Smyrna"),
    "φιλαδελφεια": ("Φιλαδέλφεια", "Philadelphia"),
    "τραλλεισ": ("Τράλλεις", "Tralles"),
    "μαγνησια": ("Μαγνησία", "Magnesia"),
    "μαγνησιαν": ("Μαγνησία", "Magnesia"),
    "βαρναβασ": ("Βαρνάβας", "Barnabas"),
    "κλημησ": ("Κλήμης", "Clement"),
    "αρειοσ": ("Ἄρειος", "Arius"),
    "αρειου": ("Ἄρειος", "Arius"),
    "αθανασιοσ": ("Ἀθανάσιος", "Athanasius"),
}

# Nominal/adjectival suffix rules: (inflected_suffix, candidate_lemma_endings, morph_code)
_GRC_NOM_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("ματοσ", ("μα",), "N-GSN"),
    ("ματι", ("μα",), "N-DSN"),
    ("ματα", ("μα",), "N-NPN"),
    ("ματων", ("μα",), "N-GPN"),
    ("μασιν", ("μα",), "N-DPN"),
    ("μασι", ("μα",), "N-DPN"),
    ("τητοσ", ("τησ",), "N-GSF"),
    ("τητι", ("τησ",), "N-DSF"),
    ("τητα", ("τησ",), "N-ASF"),
    ("τητεσ", ("τησ",), "N-NPF"),
    ("τητων", ("τησ",), "N-GPF"),
    ("εωσ", ("ισ", "ευσ", "υσ"), "N-GSF"),
    ("εων", ("ισ", "ευσ", "οσ"), "N-GPF"),
    ("εσι", ("ισ", "ευσ", "οσ"), "N-DPF"),
    ("εσιν", ("ισ", "ευσ", "οσ"), "N-DPF"),
    ("εισ", ("ισ", "ευσ", "ησ", "υσ"), "N-NPF"),
    ("ιν", ("ισ",), "N-ASF"),
    ("ουσα", ("ων", "ω", "εω"), "V-PAP-NSF"),
    ("ουσησ", ("ων", "ω", "εω"), "V-PAP-GSF"),
    ("ουση", ("ων", "ω", "εω"), "V-PAP-DSF"),
    ("ουσαν", ("ων", "ω", "εω"), "V-PAP-ASF"),
    ("ουσαι", ("ων", "ω", "εω"), "V-PAP-NPF"),
    ("ουσων", ("ων", "ω", "εω"), "V-PAP-GPF"),
    ("οντοσ", ("ων", "ω", "εω", "ομαι"), "V-PAP-GSM"),
    ("οντι", ("ων", "ω", "εω"), "V-PAP-DSM"),
    ("οντα", ("ων", "ω", "εω"), "V-PAP-ASM"),
    ("οντεσ", ("ων", "ω", "εω"), "V-PAP-NPM"),
    ("οντων", ("ων", "ω", "εω"), "V-PAP-GPM"),
    ("οντασ", ("ων", "ω", "εω"), "V-PAP-APM"),
    ("ουσι", ("ων", "ω", "εω"), "V-PAI-3P"),
    ("ουσιν", ("ων", "ω", "εω"), "V-PAI-3P"),
    ("ομενοσ", ("ω", "ομαι", "εω"), "V-PMP-NSM"),
    ("ομενη", ("ω", "ομαι", "εω"), "V-PMP-NSF"),
    ("ομενον", ("ω", "ομαι", "εω"), "V-PMP-NSN"),
    ("ομενου", ("ω", "ομαι", "εω"), "V-PMP-GSM"),
    ("ομενω", ("ω", "ομαι", "εω"), "V-PMP-DSM"),
    ("ομενοι", ("ω", "ομαι", "εω"), "V-PMP-NPM"),
    ("ομενων", ("ω", "ομαι", "εω"), "V-PMP-GPM"),
    ("ομενοισ", ("ω", "ομαι", "εω"), "V-PMP-DPM"),
    ("ομενουσ", ("ω", "ομαι", "εω"), "V-PMP-APM"),
    ("ομενησ", ("ω", "ομαι", "εω"), "V-PMP-GSF"),
    ("ομενην", ("ω", "ομαι", "εω"), "V-PMP-ASF"),
    ("ομενα", ("ω", "ομαι", "εω"), "V-PMP-NPN"),
    ("αμενοσ", ("ω", "αω", "ομαι", "αζω", "ανω"), "V-AMP-NSM"),
    ("αμενη", ("ω", "αω", "ομαι"), "V-AMP-NSF"),
    ("αμενον", ("ω", "αω", "ομαι"), "V-AMP-NSN"),
    ("αμενοι", ("ω", "αω", "ομαι"), "V-AMP-NPM"),
    ("αμενου", ("ω", "αω", "ομαι"), "V-AMP-GSM"),
    ("αμενων", ("ω", "αω", "ομαι"), "V-AMP-GPM"),
    ("αμενοισ", ("ω", "αω", "ομαι"), "V-AMP-DPM"),
    ("αμενουσ", ("ω", "αω", "ομαι"), "V-AMP-APM"),
    ("ημενοσ", ("εω", "αω", "ω", "εομαι"), "V-RPP-NSM"),
    ("ημενη", ("εω", "αω", "ω"), "V-RPP-NSF"),
    ("ημενον", ("εω", "αω", "ω"), "V-RPP-NSN"),
    ("ημενοι", ("εω", "αω", "ω"), "V-RPP-NPM"),
    ("ημενων", ("εω", "αω", "ω"), "V-RPP-GPM"),
    ("ημενουσ", ("εω", "αω", "ω"), "V-RPP-APM"),
    ("ημενα", ("εω", "αω", "ω"), "V-RPP-NPN"),
    ("ωμενοσ", ("οω", "αω", "ω"), "V-RPP-NSM"),
    ("ωμενον", ("οω", "αω", "ω"), "V-RPP-NSN"),
    ("ωμενοι", ("οω", "αω", "ω"), "V-RPP-NPM"),
    ("ωμενων", ("οω", "αω", "ω"), "V-RPP-GPM"),
    ("τεροσ", ("οσ", "ησ", "υσ"), "A-NSM-C"),
    ("τερα", ("οσ", "ησ", "υσ"), "A-NSF-C"),
    ("τερον", ("οσ", "ησ", "υσ"), "A-NSN-C"),
    ("τερου", ("οσ", "ησ", "υσ"), "A-GSM-C"),
    ("τερω", ("οσ", "ησ", "υσ"), "A-DSM-C"),
    ("τεροι", ("οσ", "ησ", "υσ"), "A-NPM-C"),
    ("τερων", ("οσ", "ησ", "υσ"), "A-GPM-C"),
    ("τεροισ", ("οσ", "ησ", "υσ"), "A-DPM-C"),
    ("τερουσ", ("οσ", "ησ", "υσ"), "A-APM-C"),
    ("τεραι", ("οσ", "ησ", "υσ"), "A-NPF-C"),
    ("τερωσ", ("οσ", "ησ", "υσ"), "ADV-C"),
    ("τατοσ", ("οσ", "ησ", "υσ"), "A-NSM-S"),
    ("τατη", ("οσ", "ησ", "υσ"), "A-NSF-S"),
    ("τατον", ("οσ", "ησ", "υσ"), "A-NSN-S"),
    ("τατου", ("οσ", "ησ", "υσ"), "A-GSM-S"),
    ("τατω", ("οσ", "ησ", "υσ"), "A-DSM-S"),
    ("τατοι", ("οσ", "ησ", "υσ"), "A-NPM-S"),
    ("τατων", ("οσ", "ησ", "υσ"), "A-GPM-S"),
    ("τατοισ", ("οσ", "ησ", "υσ"), "A-DPM-S"),
    ("τατουσ", ("οσ", "ησ", "υσ"), "A-APM-S"),
    ("τατα", ("οσ", "ησ", "υσ"), "A-NPN-S"),
    ("οισ", ("οσ", "ον"), "N-DPM"),
    ("ουσ", ("οσ",), "N-APM"),
    ("αισ", ("α", "η", "οσ"), "N-DPF"),
    ("ων", ("οσ", "ον", "α", "η", "ησ", "ισ"), "N-GPM"),
    ("ου", ("οσ", "ον", "ησ", "ασ"), "N-GSM"),
    ("οι", ("οσ",), "N-NPM"),
    ("ον", ("οσ", "ον"), "N-ASM"),
    ("ω", ("οσ", "ον"), "N-DSM"),
    ("ησ", ("η", "α", "οσ"), "N-GSF"),
    ("ην", ("η", "α", "οσ", "ησ"), "N-ASF"),
    ("ασ", ("α", "η", "οσ"), "N-APF"),
    ("αν", ("α", "οσ"), "N-ASF"),
    ("αι", ("α", "η", "οσ"), "N-NPF"),
    ("ωσ", ("οσ", "ησ", "υσ", "ων"), "ADV"),
    ("οσ", ("οσ", "ησ", "ισ", "ων"), "N-NSM"),
    ("η", ("η", "α", "οσ"), "N-NSF"),
    ("α", ("ον", "α", "οσ"), "N-NPN"),
    ("ει", ("οσ", "ισ", "ευσ", "ησ"), "N-DSN"),
    ("ι", ("σ", "ν", "ρ", "ισ"), "N-DSM"),
)

# Verbal inflection suffix rules: (suffix, candidate_lemma_endings, morph_code)
_GRC_VERB_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("εσθαι", ("ω", "ομαι", "εω", "εομαι"), "V-PMN"),
    ("ασθαι", ("ω", "αω", "αομαι", "ομαι"), "V-AMN"),
    ("ησθαι", ("εω", "αω", "ω", "εομαι"), "V-RMN"),
    ("ωσθαι", ("οω", "ω"), "V-RMN"),
    ("σθαι", ("ω", "ομαι", "μι"), "V-AMN"),
    ("θωμεν", ("ω", "εω", "αω", "οω", "ζω"), "V-APS-1P"),
    ("θηναι", ("ω", "εω", "αω", "οω", "ζω"), "V-APN"),
    ("θησαν", ("ω", "εω", "αω", "οω", "ζω"), "V-API-3P"),
    ("θημεν", ("ω", "εω", "αω", "οω"), "V-API-1P"),
    ("θητε", ("ω", "εω", "αω", "οω"), "V-API-2P"),
    ("σωμεν", ("ω", "εω", "αω", "οω", "ζω"), "V-AAS-1P"),
    ("σητε", ("ω", "εω", "αω", "οω", "ζω"), "V-AAS-2P"),
    ("σωσιν", ("ω", "εω", "αω", "οω", "ζω"), "V-AAS-3P"),
    ("σωσι", ("ω", "εω", "αω", "οω", "ζω"), "V-AAS-3P"),
    ("ησωμεν", ("εω", "αω", "ω"), "V-AAS-1P"),
    ("ωμεν", ("ω", "εω", "αω", "οω"), "V-PAS-1P"),
    ("ασθε", ("αω", "ω", "ομαι"), "V-PMI-2P"),
    ("ειτο", ("εω", "ω", "ομαι"), "V-IMI-3S"),
    ("οιτο", ("ω", "ομαι", "εω"), "V-PMO-3S"),
    ("θεισ", ("ω", "εω", "αω", "οω"), "V-APP-NSM"),
    ("θεισα", ("ω", "εω", "αω", "οω"), "V-APP-NSF"),
    ("θεντοσ", ("ω", "εω", "αω", "οω"), "V-APP-GSM"),
    ("θεντεσ", ("ω", "εω", "αω", "οω"), "V-APP-NPM"),
    ("θεντων", ("ω", "εω", "αω", "οω"), "V-APP-GPM"),
    ("θησεται", ("ω", "εω", "αω", "οω"), "V-FPI-3S"),
    ("θησονται", ("ω", "εω", "αω", "οω"), "V-FPI-3P"),
    ("θη", ("ω", "εω", "αω", "οω"), "V-API-3S"),
    ("θην", ("ω", "εω", "αω", "οω"), "V-API-1S"),
    ("σαντεσ", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-NPM"),
    ("σαντων", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-GPM"),
    ("σαντοσ", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-GSM"),
    ("σαντα", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-ASM"),
    ("σαντι", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-DSM"),
    ("σαντασ", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-APM"),
    ("σαμεν", ("ω", "εω", "αω", "οω", "ζω"), "V-AAI-1P"),
    ("σατε", ("ω", "εω", "αω", "οω", "ζω"), "V-AAI-2P"),
    ("σατω", ("ω", "εω", "αω", "οω", "ζω"), "V-AAM-3S"),
    ("σαν", ("ω", "εω", "αω", "οω", "ζω"), "V-AAI-3P"),
    ("σασ", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-NSM"),
    ("σασα", ("ω", "εω", "αω", "οω", "ζω"), "V-AAP-NSF"),
    ("σαι", ("ω", "εω", "αω", "οω", "ζω"), "V-AAN"),
    ("σειν", ("ω", "εω", "αω", "οω", "ζω"), "V-FAN"),
    ("σουσιν", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-3P"),
    ("σουσι", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-3P"),
    ("σομεν", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-1P"),
    ("σετε", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-2P"),
    ("σεισ", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-2S"),
    ("σει", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-3S"),
    ("σεν", ("ω", "εω", "αω", "οω", "ζω"), "V-AAI-3S"),
    ("σε", ("ω", "εω", "αω", "οω", "ζω"), "V-AAI-3S"),
    ("σα", ("ω", "εω", "αω", "οω", "ζω"), "V-AAI-1S"),
    ("σω", ("ω", "εω", "αω", "οω", "ζω"), "V-FAI-1S"),
    ("ησαν", ("εω", "αω", "ω"), "V-AAI-3P"),
    ("ησεν", ("εω", "αω", "ω"), "V-AAI-3S"),
    ("ησε", ("εω", "αω", "ω"), "V-AAI-3S"),
    ("ησασ", ("εω", "αω", "ω"), "V-AAP-NSM"),
    ("ησαι", ("εω", "αω", "ω"), "V-AAN"),
    ("ησει", ("εω", "αω", "ω"), "V-FAI-3S"),
    ("ωσαν", ("οω", "αω", "ω"), "V-AAI-3P"),
    ("ωσεν", ("οω", "ω"), "V-AAI-3S"),
    ("ωσε", ("οω", "ω"), "V-AAI-3S"),
    ("ωσασ", ("οω", "ω"), "V-AAP-NSM"),
    ("ωσαι", ("οω", "ω"), "V-AAN"),
    ("ομεθα", ("ω", "ομαι", "εω"), "V-PMI-1P"),
    ("εσθε", ("ω", "ομαι", "εω"), "V-PMI-2P"),
    ("ονται", ("ω", "ομαι", "εω"), "V-PMI-3P"),
    ("εται", ("ω", "ομαι", "εω"), "V-PMI-3S"),
    ("ομαι", ("ω", "ομαι", "εω"), "V-PMI-1S"),
    ("ετο", ("ω", "ομαι", "εω"), "V-IMI-3S"),
    ("οντο", ("ω", "ομαι", "εω"), "V-IMI-3P"),
    ("ατο", ("ω", "ομαι", "αω"), "V-AMI-3S"),
    ("αντο", ("ω", "ομαι", "αω"), "V-AMI-3P"),
    ("ειν", ("ω", "εω"), "V-PAN"),
    ("ει", ("ω", "εω"), "V-PAI-3S"),
    ("εισ", ("ω", "εω"), "V-PAI-2S"),
    ("ομεν", ("ω", "εω"), "V-PAI-1P"),
    ("ετε", ("ω", "εω"), "V-PAI-2P"),
    ("ουν", ("εω", "οω", "ω"), "V-IAI-3P"),
    ("ουσιν", ("ω", "εω", "οω"), "V-PAI-3P"),
    ("ουσι", ("ω", "εω", "οω"), "V-PAI-3P"),
    ("ωσιν", ("ω", "εω", "αω"), "V-PAS-3P"),
    ("ωσι", ("ω", "εω", "αω"), "V-PAS-3P"),
    ("εν", ("ω", "εω"), "V-IAI-3S"),
    ("ε", ("ω", "εω"), "V-IAI-3S"),
    ("ον", ("ω", "εω"), "V-IAI-3P"),
    ("κεν", ("ω", "εω", "αω", "οω"), "V-RAI-3S"),
    ("κε", ("ω", "εω", "αω", "οω"), "V-RAI-3S"),
    ("κασιν", ("ω", "εω", "αω", "οω"), "V-RAI-3P"),
    ("κωσ", ("ω", "εω", "αω", "οω"), "V-RAP-NSM"),
    ("κοτοσ", ("ω", "εω", "αω", "οω"), "V-RAP-GSM"),
    ("κοτεσ", ("ω", "εω", "αω", "οω"), "V-RAP-NPM"),
    ("κεναι", ("ω", "εω", "αω", "οω"), "V-RAN"),
    ("ται", ("ω", "ομαι", "εω", "αω", "οω"), "V-RPI-3S"),
    ("νται", ("ω", "ομαι", "εω", "αω", "οω"), "V-RPI-3P"),
    ("το", ("ω", "ομαι", "εω", "αω", "οω"), "V-LPI-3S"),
)

# Preverb + syllabic augment reconstructions (plain prefix -> unaugmented preverb prefix)
_GRC_PREVERB_AUG: tuple[tuple[str, str], ...] = (
    ("συγκατε", "συγκατα"),
    ("συνεπι", "συνεπι"),
    ("παρε", "παρα"),
    ("κατε", "κατα"),
    ("καθε", "κατα"),
    ("απε", "απο"),
    ("αφε", "απο"),
    ("συνε", "συν"),
    ("συνε", "συμ"),
    ("συνε", "συγ"),
    ("προσε", "προσ"),
    ("εξε", "εκ"),
    ("διε", "δια"),
    ("μετε", "μετα"),
    ("μεθε", "μετα"),
    ("υπε", "υπο"),
    ("υφε", "υπο"),
    ("επε", "επι"),
    ("εφε", "επι"),
    ("ανε", "ανα"),
    ("ενε", "εν"),
    ("περιε", "περι"),
    ("προε", "προ"),
    ("εισε", "εισ"),
    ("αντε", "αντι"),
    ("ανθε", "αντι"),
    ("υπερε", "υπερ"),
)


class GreekOriginalTagger:
    """Clean-room polytonic Greek morphological lemmatizer/tagger over `original.sqlite`."""

    def __init__(self, index: OriginalLexiconIndex):
        self.index = index
        self.missing_lemmas: collections.Counter = collections.Counter()
        self._cache: dict[tuple[str, bool], TaggedToken] = {}

    def _stem_candidates(self, plain: str) -> list[str]:
        """Generate unaugmented / unreduplicated stem variants for Greek verb/participle lookup."""
        cands = [plain]
        # Attic <-> Koine assimilation (ττ <-> σσ, ρρ <-> ρσ)
        if "ττ" in plain:
            cands.append(plain.replace("ττ", "σσ"))
        if "σσ" in plain:
            cands.append(plain.replace("σσ", "ττ"))
        if "ρρ" in plain:
            cands.append(plain.replace("ρρ", "ρσ"))

        # Strip syllabic augment ἐ-
        if plain.startswith("ε") and len(plain) > 4:
            cands.append(plain[1:])
        # Temporal augment η- -> α-/ε-, ω- -> ο-
        if plain.startswith("η") and len(plain) > 4:
            cands.append("α" + plain[1:])
            cands.append("ε" + plain[1:])
            if plain.startswith("ηυ"):
                cands.append("ευ" + plain[2:])
        if plain.startswith("ω") and len(plain) > 4:
            cands.append("ο" + plain[1:])

        # Reduplication (e.g. πεποιηκα -> ποιηκα, γεγραμμενος -> γραμμενος)
        if len(plain) > 5 and plain[1] == "ε" and plain[0] == plain[2]:
            cands.append(plain[2:])
        # Aspirated reduplication (τ-θ, π-φ, κ-χ)
        if len(plain) > 5 and plain[1] == "ε" and (plain[0], plain[2]) in (("τ", "θ"), ("π", "φ"), ("κ", "χ")):
            cands.append(plain[2:])

        # Preverb + augment
        for aug_pfx, base_pfx in _GRC_PREVERB_AUG:
            if plain.startswith(aug_pfx) and len(plain) > len(aug_pfx) + 2:
                rest = plain[len(aug_pfx):]
                cands.append(base_pfx + rest)
                # Preverb + reduplication inside compound (e.g. προγεγραμμενον)
                if len(rest) > 4 and rest[1] == "ε" and rest[0] == rest[2]:
                    cands.append(base_pfx + rest[2:])

        # Preverb + temporal augment (e.g. ανηλθεν -> ανα + ελθεν, απηλθεν -> απο + ελθεν)
        for pfx_short, pfx_full in (
            ("απη", "απο"), ("κατη", "κατα"), ("συνη", "συν"), ("ανη", "ανα"),
            ("παρη", "παρα"), ("επη", "επι"), ("εξη", "εκ"), ("προση", "προσ"),
            ("διη", "δια"), ("υπη", "υπο"), ("μετη", "μετα"), ("ενη", "εν"),
        ):
            if plain.startswith(pfx_short) and len(plain) > len(pfx_short) + 2:
                tail = plain[len(pfx_short):]
                cands.append(pfx_full + "α" + tail)
                cands.append(pfx_full + "ε" + tail)
                # Assimilated preverb before vowel (απο + αγ -> απαγ)
                cands.append(pfx_full[:-1] + "α" + tail)
                cands.append(pfx_full[:-1] + "ε" + tail)

        # Deduplicate preserving order
        seen: set[str] = set()
        out: list[str] = []
        for c in cands:
            if c not in seen:
                seen.add(c)
                out.append(c)
        return out

    def _analyze_inflected(self, plain: str) -> tuple[LexEntry, str] | None:
        # Try direct lemma & Attic/Koine variant first
        for cand in self._stem_candidates(plain):
            hit = self.index.lookup_greek_lemma(cand)
            if hit is not None:
                return hit, "N-NSM" if hit.pos.startswith("N") else ("V-PAI-1S" if hit.pos.startswith("V") else "")

        # Try nominal & adjectival declension suffixes
        for cand in self._stem_candidates(plain)[:3]:
            for suf, reps, mcode in _GRC_NOM_RULES:
                if cand.endswith(suf) and len(cand) > len(suf) + 2:
                    stem = cand[: -len(suf)]
                    for rep in reps:
                        hit = self.index.lookup_greek_lemma(stem + rep)
                        if hit is not None:
                            return hit, mcode

        # Try verbal conjugation suffixes across augmented/reduplicated/preverb candidates
        for cand in self._stem_candidates(plain):
            for suf, reps, mcode in _GRC_VERB_RULES:
                if cand.endswith(suf) and len(cand) > len(suf) + 2:
                    stem = cand[: -len(suf)]
                    for rep in reps:
                        hit = self.index.lookup_greek_lemma(stem + rep)
                        if hit is not None:
                            return hit, mcode
                    # Also handle consonant stem adjustments before -σ- (ξ -> γ/κ/χ, ψ -> β/π/φ)
                    if suf.startswith("σ") and stem.endswith(("ξ", "ψ")):
                        pass
            # Aorist/future with ξ/ψ (e.g. εγραψεν -> γραφω, εδοξαζεν -> δοξαζω)
            for end_ch, stem_chs in (("ξ", ("γ", "κ", "χ", "ζ", "σσ")), ("ψ", ("β", "π", "φ"))):
                for tail, mcode in (
                    ("α", "V-AAI-1S"), ("ασ", "V-AAP-NSM"), ("ε", "V-AAI-3S"), ("εν", "V-AAI-3S"),
                    ("αν", "V-AAI-3P"), ("αι", "V-AAN"), ("αμενοσ", "V-AMP-NSM"),
                    ("αντεσ", "V-AAP-NPM"), ("αντοσ", "V-AAP-GSM"), ("ει", "V-FAI-3S"), ("ω", "V-FAI-1S"),
                ):
                    full_suf = end_ch + tail
                    if cand.endswith(full_suf) and len(cand) > len(full_suf) + 2:
                        base = cand[: -len(full_suf)]
                        for sc in stem_chs:
                            for vend in ("ω", "ομαι"):
                                hit = self.index.lookup_greek_lemma(base + sc + vend)
                                if hit is not None:
                                    return hit, mcode
        return None

    def tag_token(self, surface: str, *, is_mid_cap: bool = False) -> TaggedToken:
        clean = _GRC_STRIP_PUNCT.sub("", unicodedata.normalize("NFC", surface))
        if not clean or not _GRC_WORD_CHARS.search(clean):
            return TaggedToken(surface, "", "", "", "", "", False, None)

        cache_key = (clean, is_mid_cap)
        cached = self._cache.get(cache_key)
        if cached is not None:
            if not cached.in_original_sqlite:
                gap_key = cached.lemma or clean.rstrip(_GRC_APOSTROPHES).lower()
                if gap_key:
                    self.missing_lemmas[(gap_key, "grc", cached.gloss)] += 1
            return TaggedToken(
                surface=surface,
                lemma_id=cached.lemma_id,
                lemma=cached.lemma,
                morph=cached.morph,
                gloss=cached.gloss,
                translit=cached.translit,
                in_original_sqlite=cached.in_original_sqlite,
                lexicon_row_id=cached.lexicon_row_id,
            )

        # Strip elision apostrophe
        elided = clean.endswith(tuple(_GRC_APOSTROPHES))
        core = clean.rstrip(_GRC_APOSTROPHES)
        ef = normalize_greek_accents(core)
        pf = strip_greek_diacritics(core)

        res: TaggedToken | None = None

        # 0. Elision expansion (δ' -> δέ, ἀλλ' -> ἀλλά, etc.)
        if elided and pf in _GRC_ELISIONS:
            exp = _GRC_ELISIONS[pf]
            hit_pair = self.index.grc_plain_forms.get(exp)
            if hit_pair:
                entry, mcode, gl, tr = hit_pair
                res = TaggedToken(surface, entry.strongs, entry.lemma, mcode, gl or entry.gloss, tr or translit_greek(core), True, entry.id)

        # 1. Exact accented empirical form in GNT/LXX
        if res is None and ef in self.index.grc_exact_forms:
            entry, mcode, gl, tr = self.index.grc_exact_forms[ef]
            res = TaggedToken(surface, entry.strongs, entry.lemma, mcode, gl or entry.gloss, tr or translit_greek(core), True, entry.id)

        # 2. Crasis table
        if res is None and pf in _GRC_CRASIS:
            lem_plain, mcode = _GRC_CRASIS[pf]
            entry = self.index.lookup_greek_lemma(lem_plain)
            if entry is not None:
                res = TaggedToken(surface, entry.strongs, entry.lemma, mcode, entry.gloss, translit_greek(core), True, entry.id)

        # 3. Accent-folded empirical form in GNT/LXX (also try stripping movable nu and Attic ττ->σσ)
        if res is None:
            variants = [pf]
            if pf in _GRC_ELISIONS:
                variants.append(_GRC_ELISIONS[pf])
            if pf.endswith("ν") and len(pf) > 3:
                variants.append(pf[:-1])
            elif pf.endswith(("σι", "ε")) and len(pf) > 3:
                variants.append(pf + "ν")
            if "ττ" in pf:
                variants.append(pf.replace("ττ", "σσ"))
            if "ρρ" in pf:
                variants.append(pf.replace("ρρ", "ρσ"))
            for v in variants:
                if v in self.index.grc_plain_forms:
                    entry, mcode, gl, tr = self.index.grc_plain_forms[v]
                    res = TaggedToken(surface, entry.strongs, entry.lemma, mcode, gl or entry.gloss, tr or translit_greek(core), True, entry.id)
                    break

        # 4. Clean-room Greek inflectional analyzer against original.sqlite's 14,350 grc lemmas
        if res is None:
            inf = self._analyze_inflected(pf)
            if inf is not None:
                entry, mcode = inf
                res = TaggedToken(surface, entry.strongs, entry.lemma, mcode, entry.gloss, translit_greek(core), True, entry.id)

        # 5. Known patristic/historical proper names (e.g. Constantine, Licinius, Ignatius, Polycarp)
        if res is None and pf in _GRC_PATRISTIC_NAMES:
            disp, eng = _GRC_PATRISTIC_NAMES[pf]
            res = TaggedToken(surface, "", disp, "N-PRI", eng, translit_greek(core), False, None)
            self.missing_lemmas[(disp, "grc", eng)] += 1

        # 6. Mid-sentence capitalized proper name fallback
        if res is None and is_mid_cap and core[:1].isupper() and len(pf) >= 3:
            tr = translit_greek(core)
            res = TaggedToken(surface, "", core, "N-PRI", tr, tr, False, None)
            self.missing_lemmas[(core, "grc", tr)] += 1

        # 7. Unresolved patristic/classical Greek word -> record gap for original v9
        if res is None:
            tr = translit_greek(core)
            res = TaggedToken(surface, "", "", "", "", tr, False, None)
            self.missing_lemmas[(core.lower(), "grc", "")] += 1

        if len(self._cache) < 200_000:
            self._cache[cache_key] = res
        return res

    def tag_passage(self, text: str) -> list[TaggedToken]:
        raw_toks = [t for t in text.split() if t]
        out: list[TaggedToken] = []
        for i, tok in enumerate(raw_toks):
            prev = raw_toks[i - 1] if i > 0 else ""
            is_start = i == 0 or prev.endswith((".", "!", "?", ";", ":", "·"))
            clean = _GRC_STRIP_PUNCT.sub("", tok)
            is_mid_cap = bool(clean) and clean[:1].isupper() and not is_start
            out.append(self.tag_token(tok, is_mid_cap=is_mid_cap))
        return out


# --------------------------------------------------------------------------- Latin Morphological Tagger Bridge

_LA_STRIP_PUNCT = re.compile(r"^[^A-Za-zÀ-ÿÆæŒœ]+|[^A-Za-zÀ-ÿÆæŒœ]+$")

# Lightweight Latin inflection fallback suffixes (used ONLY when raw Whitaker sources are absent)
_LA_FALLBACK_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("orum", ("us", "um", "er"), "L-N-GPM"),
    ("arum", ("a",), "L-N-GPF"),
    ("ibus", ("is", "us", "es", "or", "as", "o", ""), "L-N-DP"),
    ("tionis", ("tio",), "L-N-GSF"),
    ("tionem", ("tio",), "L-N-ASF"),
    ("tione", ("tio",), "L-N-AbSF"),
    ("tiones", ("tio",), "L-N-NPF"),
    ("tatis", ("tas",), "L-N-GSF"),
    ("tatem", ("tas",), "L-N-ASF"),
    ("tate", ("tas",), "L-N-AbSF"),
    ("tates", ("tas",), "L-N-NPF"),
    ("erunt", ("o", "eo", "io"), "L-V-RAI-3P"),
    ("bant", ("o", "eo", "io"), "L-V-IAI-3P"),
    ("bat", ("o", "eo", "io"), "L-V-IAI-3S"),
    ("ntur", ("o", "or", "eo", "eor"), "L-V-PPI-3P"),
    ("tur", ("o", "or", "eo", "eor"), "L-V-PPI-3S"),
    ("are", ("o",), "L-V-PAN"),
    ("ere", ("eo", "o"), "L-V-PAN"),
    ("ire", ("io",), "L-V-PAN"),
    ("um", ("us", "um"), "L-N-ASM"),
    ("am", ("a", "us"), "L-N-ASF"),
    ("ae", ("a", "us"), "L-N-GSF"),
    ("em", ("is", "es", "or", "s", ""), "L-N-AS"),
    ("es", ("is", "es", "s", ""), "L-N-NP"),
    ("is", ("us", "a", "um", "is", "s", ""), "L-N-GS"),
    ("os", ("us",), "L-N-APM"),
    ("as", ("a", "us"), "L-N-APF"),
    ("i", ("us", "um"), "L-N-GSM"),
    ("o", ("us", "um"), "L-N-AbSM"),
    ("e", ("is", "es", "or", "us", ""), "L-N-AbS"),
    ("nt", ("o", "eo", "io"), "L-V-PAI-3P"),
    ("t", ("o", "eo", "io"), "L-V-PAI-3S"),
)


class LatinOriginalTagger:
    """Latin morphological tagger bridge reusing `latin_tagger.py` directly against `original.sqlite`."""

    def __init__(
        self,
        index: OriginalLexiconIndex,
        latin_sources_dir: pathlib.Path | None = None,
    ):
        self.index = index
        self.latin_sources_dir = latin_sources_dir
        self._lt = None
        self.missing_lemmas: collections.Counter = collections.Counter()
        self.mode = "offline-vul-fallback"

        if latin_sources_dir is not None:
            try:
                import latin_tagger as lt  # type: ignore[import-not-found]
                if lt.LatinTagger.sources_present(latin_sources_dir):
                    self._lt = lt.LatinTagger.load(latin_sources_dir, strict_corrections=False)
                    self.mode = "latin_tagger.py (Whitaker+LiLa+L&S)"
            except ImportError:
                pass

    def tag_passage(self, text: str, *, parallel_glosses: list[str] | None = None) -> list[TaggedToken]:
        if self._lt is not None:
            return self._tag_with_latin_tagger(text, parallel_glosses=parallel_glosses)
        return self._tag_offline_fallback(text)

    def _tag_with_latin_tagger(self, text: str, *, parallel_glosses: list[str] | None = None) -> list[TaggedToken]:
        # Call latin_tagger.py's full Whitaker+LiLa+Lewis&Short disambiguator directly!
        raw_tagged = self._lt.tag_verse(text, parallel_glosses=parallel_glosses)
        out: list[TaggedToken] = []
        for surface, lemma_key, morph_code, _morph_desc, gloss in raw_tagged:
            meta = self._lt.used_lemmas.get(lemma_key) if lemma_key else None
            lila_id = meta.lila_id if meta else (lemma_key if (lemma_key and lemma_key.startswith("lemma:")) else None)
            disp_lemma = meta.lemma if meta else ""
            pos_hint = meta.pos if meta else ""

            entry = self.index.lookup_latin(lila_id, disp_lemma, pos_hint=pos_hint)
            if entry is not None:
                # Linked directly to original.sqlite's existing lang='la' lexicon!
                eff_id = entry.strongs or (lila_id or "")
                eff_lemma = entry.lemma or disp_lemma
                eff_gloss = gloss or entry.gloss
                out.append(TaggedToken(surface, eff_id, eff_lemma, morph_code or "", eff_gloss, "", True, entry.id))
            elif disp_lemma or lila_id:
                # Lemmatized by Whitaker+LiLa+L&S, but missing from Vulgate's 11,535-lemma subset -> log for original v9!
                eff_id = lila_id or ""
                out.append(TaggedToken(surface, eff_id, disp_lemma, morph_code or "", gloss or "", "", False, None))
                self.missing_lemmas[(eff_id or disp_lemma, disp_lemma, gloss or (meta.gloss if meta else ""))] += 1
            else:
                clean = _LA_STRIP_PUNCT.sub("", surface)
                out.append(TaggedToken(surface, "", "", morph_code or "", gloss or "", "", False, None))
                if clean and any(c.isalpha() for c in clean):
                    self.missing_lemmas[("", clean.lower(), "")] += 1
        return out

    def _tag_offline_fallback(self, text: str) -> list[TaggedToken]:
        out: list[TaggedToken] = []
        for surface in text.split():
            clean = _LA_STRIP_PUNCT.sub("", surface)
            nk = normalize_latin_key(clean)
            if not nk:
                out.append(TaggedToken(surface, "", "", "", "", "", False, None))
                continue
            # 1. Vulgate empirical form table in original.sqlite
            hit = self.index.la_vul_forms.get(nk)
            if hit is not None:
                entry, mcode, gl = hit
                out.append(TaggedToken(surface, entry.strongs, entry.lemma, mcode, gl or entry.gloss, "", True, entry.id))
                continue
            # 2. Enclitic stripping (-que, -ne, -ue)
            enc_hit = None
            for enc, esuf in (("que", "+Q"), ("ue", "+VE"), ("ne", "+NE")):
                if len(nk) > len(enc) + 2 and nk.endswith(enc):
                    host = nk[: -len(enc)]
                    if host in self.index.la_vul_forms:
                        e0, m0, g0 = self.index.la_vul_forms[host]
                        enc_hit = (e0, f"{m0}{esuf}" if m0 else "", g0)
                        break
            if enc_hit is not None:
                entry, mcode, gl = enc_hit
                out.append(TaggedToken(surface, entry.strongs, entry.lemma, mcode, gl or entry.gloss, "", True, entry.id))
                continue
            # 3. Direct lemma match in original.sqlite lang='la'
            entry = self.index.lookup_latin(None, nk)
            if entry is not None:
                out.append(TaggedToken(surface, entry.strongs, entry.lemma, "L-N-NSM", entry.gloss, "", True, entry.id))
                continue
            # 4. Suffix rules against original.sqlite lang='la'
            matched = None
            for suf, reps, mcode in _LA_FALLBACK_RULES:
                if nk.endswith(suf) and len(nk) > len(suf) + 2:
                    stem = nk[: -len(suf)]
                    for rep in reps:
                        e = self.index.lookup_latin(None, stem + rep)
                        if e is not None:
                            matched = (e, mcode)
                            break
                    if matched:
                        break
            if matched is not None:
                entry, mcode = matched
                out.append(TaggedToken(surface, entry.strongs, entry.lemma, mcode, entry.gloss, "", True, entry.id))
            else:
                out.append(TaggedToken(surface, "", "", "", "", "", False, None))
                self.missing_lemmas[("", clean.lower(), "")] += 1
        return out


# --------------------------------------------------------------------------- Syriac Morphological Tagger Bridge

class SyriacOriginalTagger:
    """Standalone Syriac morphological tagger backed by `pipelines/syriac-peshitta/`
    and `data/lexicon/syriac/` (Jennings 1926 & Payne Smith 1903, Worldwide PD)."""

    def __init__(self, index: OriginalLexiconIndex, lexicon_dir: pathlib.Path | None = None):
        self.index = index
        self.missing_lemmas: collections.Counter = collections.Counter()
        if str(SYR_TOOLS) not in sys.path:
            sys.path.insert(0, str(SYR_TOOLS))
        import syriac_morph as sm  # noqa: E402
        import syriac_norm as sn  # noqa: E402

        self._sn = sn
        lex_dir = lexicon_dir or SYR_LEXICON_DIR
        overrides = SYR_TOOLS / "data" / "syriac-lexicon-overrides.tsv"
        lex = sm.SyriacLexicon.load_dir(lex_dir, overrides_path=overrides if overrides.exists() else None)
        self._analyzer = sm.SyriacMorphAnalyzer(lex)
        self.mode = "syriac_morph.py (Jennings+PayneSmith)"

    def tag_passage(self, text: str, *, parallel_glosses: Sequence[str] = ()) -> list[TaggedToken]:
        par_words = frozenset(w.lower() for g in parallel_glosses for w in re.findall(r"[A-Za-z]{3,}", g)) or None
        analyses = self._analyzer.analyze_verse(text, parallel_words=par_words)
        out: list[TaggedToken] = []
        for a in analyses:
            cons_key = a.consonantal_key or self._sn.consonantal_key(a.surface)
            lemma_disp = a.lemma
            translit = self._sn.transliterate_syriac(a.surface)
            raw_m = (a.morph or "unk").upper().replace(":", "-")
            mcode = raw_m if raw_m.startswith("S-") else f"S-{raw_m}"
            entry = self.index.lookup_syriac_lemma(cons_key) if cons_key else None
            if entry is not None:
                out.append(
                    TaggedToken(
                        surface=a.surface,
                        lemma_id=entry.strongs,
                        lemma=entry.lemma or lemma_disp,
                        morph=mcode,
                        gloss=a.short_gloss or entry.gloss,
                        translit=translit or entry.translit,
                        in_original_sqlite=True,
                        lexicon_row_id=entry.id,
                    )
                )
            else:
                out.append(
                    TaggedToken(
                        surface=a.surface,
                        lemma_id="",
                        lemma=lemma_disp,
                        morph=mcode,
                        gloss=a.short_gloss or "",
                        translit=translit or "",
                        in_original_sqlite=False,
                        lexicon_row_id=None,
                    )
                )
                if cons_key or a.surface:
                    self.missing_lemmas[(cons_key or a.surface, lemma_disp, a.short_gloss or "")] += 1
        return out


# --------------------------------------------------------------------------- Factory & coverage stats

def build_tagger(
    lang: str,
    index: OriginalLexiconIndex,
    *,
    latin_sources_dir: pathlib.Path | None = None,
):
    if lang == "grc":
        return GreekOriginalTagger(index)
    if lang == "la":
        return LatinOriginalTagger(index, latin_sources_dir=latin_sources_dir)
    if lang == "syr":
        return SyriacOriginalTagger(index)
    raise ValueError(f"Unsupported original language: {lang!r}")


def summarize_tagging(passages_tokens: Sequence[Sequence[TaggedToken]]) -> dict:
    """Compute token-level lemmatization & `original.sqlite` Word Study linkage metrics."""
    total = 0
    lemmatized = 0
    linked_sqlite = 0
    linked_lemma_key = 0
    for toks in passages_tokens:
        for t in toks:
            # Count word tokens (skip pure punctuation/digits)
            if not any(ch.isalpha() for ch in t.surface):
                continue
            total += 1
            if t.lemma:
                lemmatized += 1
            if t.in_original_sqlite:
                linked_sqlite += 1
            if t.in_original_sqlite and t.lemma_id:
                linked_lemma_key += 1
    return {
        "total_tokens": total,
        "lemmatized_tokens": lemmatized,
        "lemmatized_pct": round(100.0 * lemmatized / max(total, 1), 2),
        "linked_sqlite_tokens": linked_sqlite,
        "linked_sqlite_pct": round(100.0 * linked_sqlite / max(total, 1), 2),
        "linked_lemma_key_tokens": linked_lemma_key,
        "linked_lemma_key_pct": round(100.0 * linked_lemma_key / max(total, 1), 2),
    }
