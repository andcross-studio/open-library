#!/usr/bin/env python3
"""English <-> Original-Language patristic word-span aligner & additive SQLite writer.

Adapts `pipelines/word-align/` (`text_spans.py` & `align_bible.py`) to align English
patristic/historical translations to morphologically tagged original-language
tokens (`grc`, `la`, `syr`), emitting additive SQLite tables that are 100%
backward-compatible with `min_app_pack_schema: 1` and have ZERO lexicon duplication:

  - `passage_section_align`       (EN passage <-> canonical original section metadata)
  - `passage_orig_tokens`         (6-field raw-DEFLATE tagged original tokens per passage)
  - `passage_word_align`          (UTF-16 `(start_u16, end_u16)` <-> `orig_pos` + `lemma_id`)
  - `patristic_rendering_summary` (aggregated English renderings per `lemma_id`)

Pure Python 3.9+ stdlib, deterministic, offline.
"""
from __future__ import annotations

import collections
import dataclasses
import difflib
import math
import pathlib
import re
import sqlite3
import sys
from typing import Sequence

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
WA_DIR = REPO / "pipelines" / "word-align"
if str(WA_DIR) not in sys.path:
    sys.path.insert(0, str(WA_DIR))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from text_spans import (  # noqa: E402
    EN_FUNC_WORDS,
    EN_STOPWORDS,
    SUMMARY_FUNC_DROP,
    EnToken,
    english_skeleton,
    norm_en,
    skeleton_sim,
    stem_en,
    tokenize_english,
    u16_slice,
    u16_to_cp_map,
    u16len,
)
from align_sections import AlignedPassagePair  # noqa: E402
from tag_original import (  # noqa: E402
    OriginalLexiconIndex,
    TaggedToken,
    encode_tokens_blob,
    normalize_latin_key,
    strip_greek_diacritics,
)

# --------------------------------------------------------------------------- Additive SQLite Schema

PATRISTIC_INTERLINEAR_FORMAT = "andcross-patristic-interlinear/1"
VALID_ORIG_LANGS = frozenset({"grc", "la", "syr"})
VALID_ROLES = frozenset({"content", "function"})

PATRISTIC_INTERLINEAR_DDL = """
CREATE TABLE IF NOT EXISTS passage_section_align (
  passage_id INTEGER NOT NULL,
  passage_key TEXT NOT NULL,
  work_id TEXT NOT NULL,
  canonical_ref TEXT NOT NULL,
  orig_lang TEXT NOT NULL,
  orig_resource TEXT NOT NULL,
  orig_ref TEXT NOT NULL,
  relation TEXT NOT NULL,
  confidence INTEGER NOT NULL,
  PRIMARY KEY (passage_id, orig_lang)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS passage_section_align_work
  ON passage_section_align (work_id, canonical_ref);

CREATE TABLE IF NOT EXISTS passage_orig_tokens (
  passage_id INTEGER NOT NULL,
  orig_lang TEXT NOT NULL,
  orig_ref TEXT NOT NULL,
  word_count INTEGER NOT NULL,
  linked_count INTEGER NOT NULL,
  tokens BLOB NOT NULL,
  PRIMARY KEY (passage_id, orig_lang)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS passage_word_align (
  passage_id INTEGER NOT NULL,
  start_u16 INTEGER NOT NULL,
  end_u16 INTEGER NOT NULL,
  orig_lang TEXT NOT NULL,
  orig_pos INTEGER NOT NULL,
  lemma_id TEXT NOT NULL,
  role TEXT NOT NULL,
  confidence INTEGER NOT NULL,
  PRIMARY KEY (passage_id, orig_lang, orig_pos, start_u16)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS passage_word_align_by_lemma
  ON passage_word_align (lemma_id, passage_id);
CREATE INDEX IF NOT EXISTS passage_word_align_by_span
  ON passage_word_align (passage_id, start_u16, end_u16);

CREATE TABLE IF NOT EXISTS patristic_rendering_summary (
  lemma_id TEXT NOT NULL,
  orig_lang TEXT NOT NULL,
  rendering TEXT NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (lemma_id, orig_lang, rendering)
) WITHOUT ROWID;
"""

# Row tuple for `passage_word_align`
PatristicAlignRow = tuple[int, int, int, str, int, str, str, int]

# --------------------------------------------------------------------------- Clean-room lexical & morphological priors

_RE_EN_GLOSS_WORDS = re.compile(r"[a-zA-Z]{2,}")

# Clean-room Greek & Latin function-word priors (lemma_plain -> English norm set)
_FUNC_LEMMA_EN: dict[tuple[str, str], frozenset[str]] = {
    # Greek
    ("grc", "και"): frozenset({"and", "also", "even", "both"}),
    ("grc", "δε"): frozenset({"but", "and", "now", "however", "then"}),
    ("grc", "γαρ"): frozenset({"for", "because"}),
    ("grc", "ουν"): frozenset({"therefore", "then", "so"}),
    ("grc", "αλλα"): frozenset({"but", "yet", "rather"}),
    ("grc", "μεν"): frozenset({"indeed", "on"}),
    ("grc", "εν"): frozenset({"in", "among", "by", "with", "on", "at"}),
    ("grc", "εισ"): frozenset({"into", "to", "for", "toward", "in"}),
    ("grc", "εκ"): frozenset({"from", "out", "of"}),
    ("grc", "απο"): frozenset({"from", "of", "by", "away"}),
    ("grc", "προσ"): frozenset({"to", "with", "toward", "against", "for"}),
    ("grc", "επι"): frozenset({"on", "upon", "over", "at", "against", "to"}),
    ("grc", "δια"): frozenset({"through", "by", "because", "for"}),
    ("grc", "κατα"): frozenset({"according", "against", "throughout", "after", "down"}),
    ("grc", "μετα"): frozenset({"with", "after"}),
    ("grc", "υπο"): frozenset({"by", "under"}),
    ("grc", "υπερ"): frozenset({"for", "over", "above", "concerning", "on"}),
    ("grc", "περι"): frozenset({"concerning", "about", "around", "of"}),
    ("grc", "παρα"): frozenset({"from", "beside", "with", "beyond"}),
    ("grc", "συν"): frozenset({"with", "together"}),
    ("grc", "ου"): frozenset({"not", "no"}),
    ("grc", "μη"): frozenset({"not", "no", "lest"}),
    ("grc", "ουδε"): frozenset({"nor", "neither", "not"}),
    ("grc", "μηδε"): frozenset({"nor", "neither", "not"}),
    ("grc", "οτι"): frozenset({"that", "because", "for"}),
    ("grc", "ινα"): frozenset({"that", "so", "order"}),
    ("grc", "ωσ"): frozenset({"as", "like", "when", "that"}),
    ("grc", "ει"): frozenset({"if", "whether"}),
    ("grc", "εαν"): frozenset({"if"}),
    ("grc", "η"): frozenset({"or", "than", "either"}),
    ("grc", "ο"): frozenset({"the", "who", "which"}),
    ("grc", "οσ"): frozenset({"who", "which", "that", "whom", "whose"}),
    ("grc", "αυτοσ"): frozenset({"he", "him", "his", "she", "her", "it", "its", "they", "them", "their", "himself", "same"}),
    ("grc", "ουτοσ"): frozenset({"this", "these", "that", "those"}),
    ("grc", "εκεινοσ"): frozenset({"that", "those"}),
    ("grc", "εγω"): frozenset({"i", "me", "my", "we", "us", "our"}),
    ("grc", "συ"): frozenset({"you", "your", "yourself"}),
    ("grc", "ειμι"): frozenset({"is", "are", "was", "were", "be", "am", "being", "been"}),
    # Latin
    ("la", "et"): frozenset({"and", "also", "even", "both"}),
    ("la", "ac"): frozenset({"and"}),
    ("la", "atque"): frozenset({"and", "also"}),
    ("la", "sed"): frozenset({"but", "yet"}),
    ("la", "autem"): frozenset({"but", "however", "now", "moreover", "and"}),
    ("la", "uero"): frozenset({"but", "indeed", "truly", "however"}),
    ("la", "enim"): frozenset({"for", "indeed"}),
    ("la", "nam"): frozenset({"for"}),
    ("la", "namque"): frozenset({"for"}),
    ("la", "ergo"): frozenset({"therefore", "then", "so"}),
    ("la", "igitur"): frozenset({"therefore", "then"}),
    ("la", "itaque"): frozenset({"therefore", "thus", "so"}),
    ("la", "in"): frozenset({"in", "into", "on", "upon", "among", "against", "to"}),
    ("la", "de"): frozenset({"of", "from", "concerning", "about", "down"}),
    ("la", "ad"): frozenset({"to", "toward", "at", "for", "near"}),
    ("la", "ab"): frozenset({"from", "by", "of", "away"}),
    ("la", "ex"): frozenset({"from", "out", "of", "by"}),
    ("la", "per"): frozenset({"through", "by", "during"}),
    ("la", "cum"): frozenset({"with", "when", "since", "although", "while"}),
    ("la", "pro"): frozenset({"for", "before", "instead", "behalf"}),
    ("la", "inter"): frozenset({"among", "between"}),
    ("la", "sub"): frozenset({"under", "beneath"}),
    ("la", "super"): frozenset({"over", "above", "upon"}),
    ("la", "ante"): frozenset({"before"}),
    ("la", "post"): frozenset({"after", "behind"}),
    ("la", "contra"): frozenset({"against"}),
    ("la", "aduersus"): frozenset({"against"}),
    ("la", "sine"): frozenset({"without"}),
    ("la", "non"): frozenset({"not", "no"}),
    ("la", "nec"): frozenset({"nor", "neither", "not"}),
    ("la", "neque"): frozenset({"nor", "neither", "not"}),
    ("la", "ne"): frozenset({"not", "lest", "that"}),
    ("la", "ut"): frozenset({"that", "as", "so", "when", "how"}),
    ("la", "si"): frozenset({"if"}),
    ("la", "nisi"): frozenset({"unless", "except"}),
    ("la", "quia"): frozenset({"because", "for", "that"}),
    ("la", "quoniam"): frozenset({"because", "for", "since", "that"}),
    ("la", "quod"): frozenset({"that", "because", "which", "what"}),
    ("la", "quam"): frozenset({"than", "how", "as", "whom", "which"}),
    ("la", "aut"): frozenset({"or", "either"}),
    ("la", "uel"): frozenset({"or", "even"}),
    ("la", "siue"): frozenset({"or", "whether"}),
    ("la", "qui"): frozenset({"who", "which", "that", "whom", "whose"}),
    ("la", "quis"): frozenset({"who", "what", "which", "anyone"}),
    ("la", "hic"): frozenset({"this", "these", "here"}),
    ("la", "ille"): frozenset({"that", "those", "he", "him", "she", "they"}),
    ("la", "ipse"): frozenset({"himself", "itself", "herself", "themselves", "very", "self"}),
    ("la", "is"): frozenset({"he", "him", "his", "she", "her", "it", "its", "they", "them", "their", "that"}),
    ("la", "ego"): frozenset({"i", "me", "my", "myself"}),
    ("la", "nos"): frozenset({"we", "us", "our", "ourselves"}),
    ("la", "tu"): frozenset({"you", "your", "yourself"}),
    ("la", "uos"): frozenset({"you", "your", "yourselves"}),
    ("la", "sui"): frozenset({"himself", "herself", "itself", "themselves"}),
    ("la", "meus"): frozenset({"my", "mine"}),
    ("la", "tuus"): frozenset({"your", "yours"}),
    ("la", "suus"): frozenset({"his", "her", "its", "their", "own"}),
    ("la", "noster"): frozenset({"our", "ours"}),
    ("la", "uester"): frozenset({"your", "yours"}),
    ("la", "sum"): frozenset({"is", "are", "was", "were", "be", "am", "being", "been"}),
    ("la", "etiam"): frozenset({"also", "even", "too"}),
    ("la", "quoque"): frozenset({"also", "too"}),
    ("la", "tamen"): frozenset({"yet", "however", "nevertheless", "still"}),
    ("la", "iam"): frozenset({"now", "already"}),
    ("la", "nunc"): frozenset({"now"}),
    ("la", "tunc"): frozenset({"then"}),
    ("la", "sic"): frozenset({"thus", "so"}),
    ("la", "ita"): frozenset({"thus", "so"}),
}

# Curated high-frequency patristic content lexical boosts (clean-room linguistic equivalents)
_CONTENT_BOOST: dict[tuple[str, str], frozenset[str]] = {
    ("grc", "θεοσ"): frozenset({"god", "divine"}),
    ("grc", "κυριοσ"): frozenset({"lord", "master"}),
    ("grc", "χριστοσ"): frozenset({"christ", "anointed"}),
    ("grc", "ιησουσ"): frozenset({"jesus"}),
    ("grc", "πνευμα"): frozenset({"spirit", "breath", "wind"}),
    ("grc", "λογοσ"): frozenset({"word", "speech", "reason", "account", "doctrine", "discourse"}),
    ("grc", "εκκλησια"): frozenset({"church", "assembly", "congregation"}),
    ("grc", "επισκοποσ"): frozenset({"bishop", "overseer"}),
    ("grc", "πρεσβυτεροσ"): frozenset({"presbyter", "elder"}),
    ("grc", "διακονοσ"): frozenset({"deacon", "minister", "servant"}),
    ("grc", "πατηρ"): frozenset({"father", "fathers"}),
    ("grc", "υιοσ"): frozenset({"son", "sons"}),
    ("grc", "αδελφοσ"): frozenset({"brother", "brethren", "brothers"}),
    ("grc", "βασιλευσ"): frozenset({"king", "emperor", "sovereign", "prince"}),
    ("grc", "βασιλεια"): frozenset({"kingdom", "empire", "reign"}),
    ("grc", "ανθρωποσ"): frozenset({"man", "men", "mankind", "human", "person"}),
    ("grc", "ψυχη"): frozenset({"soul", "life", "mind"}),
    ("grc", "σαρξ"): frozenset({"flesh", "body"}),
    ("grc", "σωμα"): frozenset({"body"}),
    ("grc", "αγαπη"): frozenset({"love", "charity"}),
    ("grc", "πιστισ"): frozenset({"faith", "belief", "trust"}),
    ("grc", "χαρισ"): frozenset({"grace", "favor", "thanks"}),
    ("grc", "δοξα"): frozenset({"glory", "honor", "praise"}),
    ("grc", "αληθεια"): frozenset({"truth", "true"}),
    ("grc", "δικαιοσυνη"): frozenset({"righteousness", "justice"}),
    ("grc", "ζωη"): frozenset({"life"}),
    ("grc", "θανατοσ"): frozenset({"death"}),
    ("grc", "οδον"): frozenset({"way", "path", "road"}),
    ("grc", "οδοσ"): frozenset({"way", "path", "road"}),
    ("grc", "εντολη"): frozenset({"commandment", "precept", "command"}),
    ("grc", "διδαχη"): frozenset({"teaching", "doctrine"}),
    ("grc", "ευχαριστια"): frozenset({"eucharist", "thanksgiving"}),
    ("grc", "ειρηνη"): frozenset({"peace"}),
    ("grc", "ελεοσ"): frozenset({"mercy", "compassion"}),
    ("grc", "ονομα"): frozenset({"name"}),
    ("grc", "κοσμοσ"): frozenset({"world", "universe"}),
    ("grc", "ουρανοσ"): frozenset({"heaven", "heavens", "sky"}),
    ("grc", "γη"): frozenset({"earth", "land", "ground"}),
    ("grc", "ημερα"): frozenset({"day", "days"}),
    ("grc", "χρονοσ"): frozenset({"time", "times", "season"}),
    ("grc", "πολεμοσ"): frozenset({"war", "battle", "conflict"}),
    ("grc", "νικη"): frozenset({"victory", "triumph"}),
    ("la", "deus"): frozenset({"god", "gods", "deity"}),
    ("la", "dominus"): frozenset({"lord", "master"}),
    ("la", "christus"): frozenset({"christ"}),
    ("la", "iesus"): frozenset({"jesus"}),
    ("la", "spiritus"): frozenset({"spirit", "breath"}),
    ("la", "ciuitas"): frozenset({"city", "state", "commonwealth"}),
    ("la", "urbs"): frozenset({"city", "rome"}),
    ("la", "roma"): frozenset({"rome"}),
    ("la", "romanus"): frozenset({"roman", "romans"}),
    ("la", "homo"): frozenset({"man", "men", "mankind", "human"}),
    ("la", "uir"): frozenset({"man", "husband", "hero"}),
    ("la", "anima"): frozenset({"soul", "life", "mind"}),
    ("la", "animus"): frozenset({"mind", "soul", "spirit", "heart"}),
    ("la", "cor"): frozenset({"heart"}),
    ("la", "corpus"): frozenset({"body", "flesh"}),
    ("la", "caro"): frozenset({"flesh"}),
    ("la", "uita"): frozenset({"life"}),
    ("la", "mors"): frozenset({"death"}),
    ("la", "uerbum"): frozenset({"word", "words", "speech"}),
    ("la", "ueritas"): frozenset({"truth"}),
    ("la", "sapientia"): frozenset({"wisdom"}),
    ("la", "uirtus"): frozenset({"virtue", "power", "strength", "courage"}),
    ("la", "gratia"): frozenset({"grace", "favor", "thanks"}),
    ("la", "fides"): frozenset({"faith", "belief", "trust"}),
    ("la", "misericordia"): frozenset({"mercy", "compassion", "pity"}),
    ("la", "iustitia"): frozenset({"justice", "righteousness"}),
    ("la", "pax"): frozenset({"peace"}),
    ("la", "gloria"): frozenset({"glory", "renown", "fame"}),
    ("la", "caelum"): frozenset({"heaven", "heavens", "sky"}),
    ("la", "terra"): frozenset({"earth", "land", "ground", "world"}),
    ("la", "mundus"): frozenset({"world", "universe"}),
    ("la", "tempus"): frozenset({"time", "times", "season"}),
    ("la", "dies"): frozenset({"day", "days"}),
    ("la", "pater"): frozenset({"father", "fathers"}),
    ("la", "mater"): frozenset({"mother"}),
    ("la", "filius"): frozenset({"son", "child"}),
    ("la", "frater"): frozenset({"brother", "brethren"}),
    ("la", "rex"): frozenset({"king"}),
    ("la", "regnum"): frozenset({"kingdom", "reign", "empire"}),
    ("la", "imperium"): frozenset({"empire", "power", "rule", "command", "dominion"}),
    ("la", "bellum"): frozenset({"war", "wars", "battle"}),
    ("la", "hostis"): frozenset({"enemy", "enemies", "foe"}),
    ("la", "inimicus"): frozenset({"enemy", "enemies", "adversary"}),
    ("la", "populus"): frozenset({"people", "nation"}),
    ("la", "gens"): frozenset({"nation", "people", "race", "gentiles"}),
    ("la", "nomen"): frozenset({"name"}),
    ("la", "magnus"): frozenset({"great", "large", "mighty"}),
    ("la", "bonus"): frozenset({"good"}),
    ("la", "malus"): frozenset({"evil", "bad", "wicked"}),
    ("la", "omnis"): frozenset({"all", "every", "whole"}),
    ("la", "sanctus"): frozenset({"holy", "saint", "sacred"}),
    ("la", "dico"): frozenset({"say", "speak", "tell", "call", "said", "spoke"}),
    ("la", "facio"): frozenset({"make", "do", "made", "did", "done", "act"}),
    ("la", "uideo"): frozenset({"see", "saw", "seen", "behold", "seem", "appear"}),
    ("la", "scio"): frozenset({"know", "knew", "known"}),
    ("la", "uolo"): frozenset({"will", "wish", "want", "desire"}),
    ("la", "possum"): frozenset({"can", "able", "could", "power"}),
    ("la", "habeo"): frozenset({"have", "had", "has", "hold", "possess"}),
    ("la", "do"): frozenset({"give", "gave", "given", "grant"}),
    ("la", "uenio"): frozenset({"come", "came"}),
    ("la", "audio"): frozenset({"hear", "heard", "listen"}),
    ("la", "amo"): frozenset({"love", "loved"}),
    ("la", "diligo"): frozenset({"love", "loved"}),
    ("la", "laudo"): frozenset({"praise", "praised"}),
    ("la", "credo"): frozenset({"believe", "believed", "trust"}),
    ("la", "uiuo"): frozenset({"live", "lived", "living", "alive"}),
    ("la", "morior"): frozenset({"die", "died", "dead"}),
    ("la", "loquor"): frozenset({"speak", "spoke", "talk", "say"}),
    ("la", "scribo"): frozenset({"write", "wrote", "written"}),
    ("la", "lego"): frozenset({"read", "choose"}),
    ("la", "quaero"): frozenset({"seek", "ask", "search", "inquire"}),
    ("la", "inuenio"): frozenset({"find", "found", "discover"}),
}

# Precomputed diagonal decay table exp(-lambda * d) for d in [0, 1]
_EXP_STEPS = 256
_DIAG_LAMBDA = 3.2
_EXP_TABLE = [math.exp(-_DIAG_LAMBDA * (k / _EXP_STEPS)) for k in range(_EXP_STEPS + 2)]


def _diag_prior(i: int, m: int, j: int, n: int) -> float:
    d = abs((i + 0.5) / max(m, 1) - (j + 0.5) / max(n, 1))
    return _EXP_TABLE[min(_EXP_STEPS, int(d * _EXP_STEPS))]


def _orig_norm_lemma(tok: TaggedToken, lang: str) -> str:
    base = tok.lemma or tok.surface
    if lang == "grc":
        return strip_greek_diacritics(base)
    if lang == "la":
        return normalize_latin_key(base)
    return base.strip().lower()


def _is_orig_function(tok: TaggedToken, lang: str) -> bool:
    m = tok.morph
    if lang == "grc":
        if m.startswith(("T-", "CONJ", "PREP", "PRT", "P-", "D-", "R-", "F-", "C-")):
            return True
    elif lang == "la":
        if m.startswith(("L-CONJ", "L-PREP", "L-P", "L-D", "L-R", "L-F", "L-I", "L-INTJ")):
            return True
    elif lang == "syr":
        if m.startswith(("S-CONJ", "S-PREP", "S-PRON", "S-REL", "S-DEM", "S-PART")):
            return True
    return (lang, _orig_norm_lemma(tok, lang)) in _FUNC_LEMMA_EN


def _gloss_words_and_stems(gloss: str, extra_gloss: str = "") -> tuple[frozenset[str], frozenset[str]]:
    words: set[str] = set()
    stems: set[str] = set()
    for src in (gloss, extra_gloss):
        if not src:
            continue
        for m in _RE_EN_GLOSS_WORDS.finditer(src):
            w = norm_en(m.group(0))
            if w and w not in EN_STOPWORDS:
                words.add(w)
                st = stem_en(w)
                if len(st) >= 3:
                    stems.add(st)
    return frozenset(words), frozenset(stems)


def _cognate_sim(orig_latin_or_tr: str, en_norm: str) -> float:
    """Fast clean-room cognate similarity for Latin <-> English and Greek-translit <-> English."""
    if not orig_latin_or_tr or len(orig_latin_or_tr) < 4 or len(en_norm) < 4:
        return 0.0
    a = re.sub(r"[^a-z]", "", orig_latin_or_tr.lower().replace("ā", "a").replace("ē", "e").replace("ī", "i").replace("ō", "o").replace("ū", "u"))
    b = re.sub(r"[^a-z]", "", en_norm.lower())
    if len(a) < 4 or len(b) < 4:
        return 0.0
    # Quick first-letter filter (with Latin/Greek phonological pairs c/k, f/ph, u/v, i/j, a/e)
    c0, d0 = a[0], b[0]
    if c0 != d0 and (c0, d0) not in (("u", "v"), ("v", "u"), ("i", "j"), ("j", "i"), ("c", "k"), ("k", "c"), ("p", "f"), ("f", "p"), ("h", b[0])):
        return 0.0
    # Shared prefix length
    lcp = 0
    for ca, cb in zip(a, b):
        if ca == cb:
            lcp += 1
        else:
            break
    if lcp >= 5:
        return min(0.95, 0.55 + 0.07 * lcp)
    if lcp >= 4 and min(len(a), len(b)) <= 7:
        return 0.72
    if lcp >= 3:
        r = difflib.SequenceMatcher(None, a[:10], b[:10]).ratio()
        if r >= 0.76:
            return r * 0.85
    return 0.0


@dataclasses.dataclass(slots=True)
class _PreppedOrig:
    pos: int
    tok: TaggedToken
    lang: str
    lemma_norm: str
    key: str                  # EM vocabulary key (lemma_id or normalized lemma)
    is_func: bool
    gloss_words: frozenset[str]
    gloss_stems: frozenset[str]
    cognate_base: str
    skel: str


def _prep_orig_tokens(
    tokens: Sequence[TaggedToken],
    lang: str,
    index: OriginalLexiconIndex | None,
) -> list[_PreppedOrig]:
    out: list[_PreppedOrig] = []
    for pos, tok in enumerate(tokens):
        lnorm = _orig_norm_lemma(tok, lang)
        extra_gl = ""
        if index is not None and tok.lexicon_row_id is not None:
            le = index.by_id.get(tok.lexicon_row_id)
            if le is not None:
                extra_gl = le.gloss
        gw, gs = _gloss_words_and_stems(tok.gloss, extra_gl)
        is_fn = _is_orig_function(tok, lang)
        cog = lnorm if lang == "la" else (tok.translit or "")
        skel = english_skeleton(cog) if cog and len(cog) >= 3 else ""
        em_key = tok.lemma_id if tok.lemma_id else f"~{lnorm}"
        out.append(_PreppedOrig(pos, tok, lang, lnorm, em_key, is_fn, gw, gs, cog, skel))
    return out


def _direct_lex_score(ow: _PreppedOrig, ew: EnToken) -> float:
    """Deterministic clean-room direct similarity between an Original token and an English token."""
    lk = (ow.lang, ow.lemma_norm)

    # 1. Function-word compatibility
    if ow.is_func or ew.is_func:
        func_set = _FUNC_LEMMA_EN.get(lk)
        if func_set and (ew.norm in func_set or ew.lower in func_set):
            return 2.6
        if ow.is_func and ew.is_func:
            # Check gloss match for function words (e.g. "without", "before")
            if ew.norm in ow.gloss_words:
                return 2.0
            return 0.08
        # Content <-> function mismatch penalty (unless strong explicit boost)
        if lk in _CONTENT_BOOST and ew.norm in _CONTENT_BOOST[lk]:
            return 3.0
        return 0.0

    # 2. Curated patristic/theological content boost
    boost = _CONTENT_BOOST.get(lk)
    if boost and (ew.norm in boost or ew.lower in boost):
        return 4.2

    score = 0.0
    # 3. Direct lexicon gloss word / stem overlap
    if ew.norm in ow.gloss_words:
        score = max(score, 3.6)
    elif len(ew.stem) >= 3 and ew.stem in ow.gloss_stems:
        score = max(score, 2.7)

    # 4. Latin <-> English or Greek-translit <-> English cognate match
    if score < 3.0 and ow.cognate_base:
        csim = _cognate_sim(ow.cognate_base, ew.norm)
        if csim >= 0.65:
            score = max(score, 3.2 * csim)

    # 5. Proper-name phonetic consonant skeleton match
    if score < 3.0 and (ew.is_cap or ow.tok.morph in ("N-PRI", "L-NP", "S-N-PROP") or ow.tok.surface[:1].isupper()):
        if ow.skel:
            eskel = english_skeleton(ew.text)
            if eskel:
                ssim = skeleton_sim(ow.skel, eskel)
                if ssim >= 0.72:
                    score = max(score, 3.8 * ssim)

    return score


# --------------------------------------------------------------------------- Banded Bidirectional FastAlign EM + Decoder

def align_work_words(
    aligned_pairs: Sequence[AlignedPassagePair],
    tagged_orig_per_pair: Sequence[Sequence[TaggedToken]],
    index: OriginalLexiconIndex | None = None,
    *,
    em_iters: int = 3,
) -> tuple[list[PatristicAlignRow], dict]:
    """Align English word spans to tagged Original tokens across all passages of a work.

    Uses dual signals:
      1. Direct clean-room lexicon gloss + cognate + proper-name phonetic + function priors
      2. Work-level banded FastAlign IBM Model 1/2 EM (with diagonal prior & NULL state)
    """
    n_pairs = len(aligned_pairs)
    if n_pairs == 0:
        return [], {
            "passages": 0,
            "en_total_tokens": 0,
            "en_content_tokens": 0,
            "en_content_aligned": 0,
            "en_content_aligned_pct": 0.0,
            "en_all_aligned": 0,
            "en_all_aligned_pct": 0.0,
            "align_rows": 0,
        }

    # Prepare tokenized passages
    prepped: list[tuple[AlignedPassagePair, list[EnToken], list[_PreppedOrig]]] = []
    for pair, orig_toks in zip(aligned_pairs, tagged_orig_per_pair):
        en_toks = tokenize_english(pair.en.text)
        orig_prep = _prep_orig_tokens(orig_toks, pair.orig_lang, index)
        prepped.append((pair, en_toks, orig_prep))

    # Build sparse work-level lexical translation probabilities t(en_norm | orig_key) via banded EM
    # Seed EM counts from direct lexicon/cognate/phonetic hits so even 1-occurrence patristic words start accurate
    t_prob: dict[tuple[str, str], float] = {}
    null_prob = 0.14

    def _window_half(m: int, n: int) -> float:
        # Tighter relative window for long patristic paragraphs -> fast O(N) & clean locality
        mx = max(m, n)
        if mx <= 25:
            return 1.0
        if mx <= 80:
            return 0.45
        return 0.30

    for it in range(em_iters):
        counts: dict[tuple[str, str], float] = collections.defaultdict(float)
        totals: dict[str, float] = collections.defaultdict(float)

        for _pair, en_toks, orig_prep in prepped:
            m, n = len(en_toks), len(orig_prep)
            if m == 0 or n == 0:
                continue
            win = _window_half(m, n)
            for i, ew in enumerate(en_toks):
                ri = (i + 0.5) / m
                j_lo = max(0, int((ri - win) * n) - 2)
                j_hi = min(n, int((ri + win) * n) + 3)

                scores: list[tuple[int, float]] = []
                z = null_prob * 0.45
                for j in range(j_lo, j_hi):
                    ow = orig_prep[j]
                    if ow.is_func != ew.is_func and not (ew.is_cap and ow.skel):
                        continue
                    prior = _diag_prior(i, m, j, n)
                    if it == 0:
                        lex = _direct_lex_score(ow, ew)
                        base = 0.04 + 0.85 * lex
                    else:
                        tp = t_prob.get((ow.key, ew.norm), 0.002)
                        lex = _direct_lex_score(ow, ew)
                        base = tp + 0.12 * lex
                    sc = base * prior
                    if sc > 1e-6:
                        scores.append((j, sc))
                        z += sc
                if z <= 0:
                    continue
                inv_z = 1.0 / z
                for j, sc in scores:
                    post = sc * inv_z
                    if post >= 0.03:
                        key = (orig_prep[j].key, ew.norm)
                        counts[key] += post
                        totals[orig_prep[j].key] += post

        # M-step with Dirichlet smoothing
        t_prob.clear()
        for (okey, enw), c in counts.items():
            denom = totals[okey] + 1.5
            if c >= 0.15:
                t_prob[(okey, enw)] = c / denom

    # Final decoding: assign best Original token(s) per English token + build validated rows
    all_rows: list[PatristicAlignRow] = []
    en_total = 0
    en_content_total = 0
    en_content_aligned = 0
    en_all_aligned = 0

    for pair, en_toks, orig_prep in prepped:
        m, n = len(en_toks), len(orig_prep)
        en_total += m
        en_content_total += sum(1 for e in en_toks if not e.is_func)
        if m == 0 or n == 0:
            continue

        win = _window_half(m, n)
        used_orig_content: collections.Counter = collections.Counter()
        # Pass 1: high-confidence content words first (anchor points)
        chosen: dict[int, tuple[int, float]] = {}  # en_idx -> (orig_pos, score)
        content_cands: list[tuple[float, int, int]] = []

        for i, ew in enumerate(en_toks):
            if ew.is_func:
                continue
            ri = (i + 0.5) / m
            j_lo = max(0, int((ri - win) * n) - 2)
            j_hi = min(n, int((ri + win) * n) + 3)
            for j in range(j_lo, j_hi):
                ow = orig_prep[j]
                if ow.is_func:
                    continue
                lex = _direct_lex_score(ow, ew)
                tp = t_prob.get((ow.key, ew.norm), 0.0)
                diag = _diag_prior(i, m, j, n)
                # Combine lexical evidence + learned EM probability + diagonal locality
                comb = (lex * 0.72 + tp * 3.8) * (0.45 + 0.55 * diag)
                if comb >= 0.42:
                    content_cands.append((comb, i, j))

        content_cands.sort(key=lambda x: x[0], reverse=True)
        for comb, i, j in content_cands:
            if i in chosen:
                continue
            # Allow 1 original word to cover up to 2 English words (e.g. Latin verb -> "he praised", Greek compound -> 2 words)
            if used_orig_content[j] >= 2:
                continue
            # If already used once, require either adjacent EN word or strong lexical signal
            if used_orig_content[j] == 1 and comb < 1.15:
                continue
            chosen[i] = (j, comb)
            used_orig_content[j] += 1

        # Pass 2: anchor-guided fallback for remaining unaligned content words (interpolated local window)
        anchors = sorted((i, chosen[i][0]) for i in chosen)
        for i, ew in enumerate(en_toks):
            if ew.is_func or i in chosen:
                continue
            # Interpolate expected original index from nearest left/right content anchors
            left_a = [a for a in anchors if a[0] < i]
            right_a = [a for a in anchors if a[0] > i]
            if left_a and right_a:
                li, lj = left_a[-1]
                ri_a, rj = right_a[0]
                frac = (i - li) / max(ri_a - li, 1)
                exp_j = lj + frac * (rj - lj)
                rad = max(4, int(abs(rj - lj) * 0.6) + 3)
            elif left_a:
                li, lj = left_a[-1]
                exp_j = lj + (i - li) * (n / max(m, 1))
                rad = 7
            elif right_a:
                ri_a, rj = right_a[0]
                exp_j = rj - (ri_a - i) * (n / max(m, 1))
                rad = 7
            else:
                exp_j = (i + 0.5) * n / max(m, 1)
                rad = max(6, int(n * 0.25))

            j_lo = max(0, int(exp_j - rad))
            j_hi = min(n, int(exp_j + rad) + 1)
            best_j, best_sc = -1, 0.0
            for j in range(j_lo, j_hi):
                ow = orig_prep[j]
                if ow.is_func or used_orig_content[j] >= 2:
                    continue
                dist = abs(j - exp_j) / max(rad, 1)
                loc = math.exp(-1.8 * dist)
                lex = _direct_lex_score(ow, ew)
                tp = t_prob.get((ow.key, ew.norm), 0.0)
                unused_bonus = 0.28 if used_orig_content[j] == 0 else 0.0
                sc = (lex * 0.7 + tp * 3.5 + unused_bonus) * loc
                if sc > best_sc:
                    best_sc = sc
                    best_j = j
            if best_j >= 0 and best_sc >= 0.20:
                chosen[i] = (best_j, best_sc)
                used_orig_content[best_j] += 1

        # Pass 3: high-precision function-word alignment (prepositions, conjunctions, negation, pronouns)
        used_orig_func: set[int] = set()
        for i, ew in enumerate(en_toks):
            if not ew.is_func or i in chosen:
                continue
            ri = (i + 0.5) / m
            j_lo = max(0, int((ri - min(win, 0.22)) * n) - 3)
            j_hi = min(n, int((ri + min(win, 0.22)) * n) + 4)
            best_j, best_sc = -1, 0.0
            for j in range(j_lo, j_hi):
                ow = orig_prep[j]
                if not ow.is_func or j in used_orig_func:
                    continue
                lex = _direct_lex_score(ow, ew)
                if lex < 1.8:
                    continue
                sc = lex * _diag_prior(i, m, j, n)
                if sc > best_sc:
                    best_sc = sc
                    best_j = j
            if best_j >= 0 and best_sc >= 1.0:
                chosen[i] = (best_j, best_sc)
                used_orig_func.add(best_j)

        # Emit deduplicated rows sorted by (orig_pos, start_u16)
        pid = pair.en.passage_id
        lang = pair.orig_lang
        seen_keys: set[tuple[int, int]] = set()
        for i, (j, sc) in sorted(chosen.items()):
            ew = en_toks[i]
            ow = orig_prep[j]
            role = "function" if (ew.is_func or ow.is_func) else "content"
            # Calibrate confidence into 150..950
            conf = max(150, min(950, int(round(220 + 730 * (1.0 - math.exp(-0.65 * sc))))))
            k = (ow.pos, ew.start_u16)
            if k in seen_keys:
                continue
            seen_keys.add(k)
            all_rows.append((pid, ew.start_u16, ew.end_u16, lang, ow.pos, ow.tok.lemma_id, role, conf))
            en_all_aligned += 1
            if not ew.is_func:
                en_content_aligned += 1

    all_rows.sort(key=lambda r: (r[0], r[3], r[4], r[1]))
    stats = {
        "passages": n_pairs,
        "en_total_tokens": en_total,
        "en_content_tokens": en_content_total,
        "en_content_aligned": en_content_aligned,
        "en_content_aligned_pct": round(100.0 * en_content_aligned / max(en_content_total, 1), 2),
        "en_all_aligned": en_all_aligned,
        "en_all_aligned_pct": round(100.0 * en_all_aligned / max(en_total, 1), 2),
        "align_rows": len(all_rows),
    }
    return all_rows, stats


# --------------------------------------------------------------------------- Hard-invariant validator & rendering summary

def validate_patristic_word_align(
    en_texts_by_pid: dict[int, str],
    orig_counts_by_pid: dict[tuple[int, str], int],
    rows: Sequence[PatristicAlignRow],
) -> None:
    """Strictly verify UTF-16 span & token-index invariants (mirrors `validate_word_align`)."""
    cp_cache: dict[int, tuple[str, dict[int, int], int]] = {}
    for pid, su, eu, lang, opos, _lid, role, conf in rows:
        if lang not in VALID_ORIG_LANGS:
            raise ValueError(f"invalid orig_lang {lang!r} on passage {pid}")
        if role not in VALID_ROLES:
            raise ValueError(f"invalid role {role!r} on passage {pid}")
        if not (1 <= conf <= 1000):
            raise ValueError(f"invalid confidence {conf} on passage {pid}")
        max_orig = orig_counts_by_pid.get((pid, lang))
        if max_orig is None or not (0 <= opos < max_orig):
            raise ValueError(f"orig_pos {opos} out of bounds [0, {max_orig}) for ({pid}, {lang})")
        info = cp_cache.get(pid)
        if info is None:
            txt = en_texts_by_pid.get(pid)
            if txt is None:
                raise ValueError(f"missing English text for passage_id={pid}")
            info = (txt, u16_to_cp_map(txt), u16len(txt))
            cp_cache[pid] = info
        txt, cmap, tlen = info
        if not (0 <= su < eu <= tlen):
            raise ValueError(f"span ({su}, {eu}) out of bounds [0, {tlen}] for passage {pid}")
        if su not in cmap or eu not in cmap:
            raise ValueError(f"span ({su}, {eu}) splits UTF-16 surrogate pair on passage {pid}")
        sub = txt[cmap[su]: cmap[eu]]
        if not sub or sub[0].isspace() or sub[-1].isspace():
            raise ValueError(f"span ({su}, {eu}) has leading/trailing whitespace: {sub!r}")


def build_patristic_rendering_summary(
    en_texts_by_pid: dict[int, str],
    rows: Sequence[PatristicAlignRow],
) -> list[tuple[str, str, str, int]]:
    """Aggregate normalized content English renderings per `(lemma_id, orig_lang)`."""
    by_key: dict[tuple[str, str, str], collections.Counter] = collections.defaultdict(collections.Counter)
    for pid, su, eu, lang, _opos, lid, role, _conf in rows:
        if not lid or role != "content":
            continue
        txt = en_texts_by_pid.get(pid)
        if not txt:
            continue
        rend = u16_slice(txt, su, eu).strip()
        low = rend.lower()
        if not rend or low in SUMMARY_FUNC_DROP:
            continue
        by_key[(lid, lang, low)][rend] += 1

    out: list[tuple[str, str, str, int]] = []
    for (lid, lang, _low), spellings in sorted(by_key.items()):
        total = sum(spellings.values())
        best_spelling = spellings.most_common(1)[0][0]
        out.append((lid, lang, best_spelling, total))
    out.sort(key=lambda x: (x[0], x[1], -x[3], x[2]))
    return out


# --------------------------------------------------------------------------- Additive SQLite writer

def write_interlinear_sqlite(
    out_path: pathlib.Path,
    aligned_pairs: Sequence[AlignedPassagePair],
    tagged_orig_per_pair: Sequence[Sequence[TaggedToken]],
    align_rows: Sequence[PatristicAlignRow],
    *,
    meta: dict[str, str] | None = None,
    validate: bool = True,
) -> dict[str, int]:
    """Write the 4 additive patristic interlinear tables into a standalone or existing SQLite DB.

    When writing into an existing `item.sqlite`, never alters `passages`, `sections`,
    or `min_app_pack_schema`. Strictly zero lexicon tables are created.
    """
    en_texts_by_pid = {p.en.passage_id: p.en.text for p in aligned_pairs}
    orig_counts_by_pid = {
        (p.en.passage_id, p.orig_lang): len(toks)
        for p, toks in zip(aligned_pairs, tagged_orig_per_pair)
    }
    if validate:
        validate_patristic_word_align(en_texts_by_pid, orig_counts_by_pid, align_rows)

    summary_rows = build_patristic_rendering_summary(en_texts_by_pid, align_rows)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(out_path)
    try:
        con.executescript(PATRISTIC_INTERLINEAR_DDL)
        if meta:
            con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID")
            for k, v in meta.items():
                con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, str(v)))

        con.executemany(
            """INSERT OR REPLACE INTO passage_section_align
               (passage_id, passage_key, work_id, canonical_ref, orig_lang, orig_resource, orig_ref, relation, confidence)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    p.en.passage_id,
                    p.en.passage_key,
                    p.en.work_id,
                    p.canonical_ref,
                    p.orig_lang,
                    p.orig_resource,
                    p.orig_ref,
                    p.relation,
                    p.confidence,
                )
                for p in aligned_pairs
            ],
        )
        con.executemany(
            """INSERT OR REPLACE INTO passage_orig_tokens
               (passage_id, orig_lang, orig_ref, word_count, linked_count, tokens)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                (
                    p.en.passage_id,
                    p.orig_lang,
                    p.orig_ref,
                    len(toks),
                    sum(1 for t in toks if t.in_original_sqlite),
                    encode_tokens_blob(toks),
                )
                for p, toks in zip(aligned_pairs, tagged_orig_per_pair)
            ],
        )
        con.executemany(
            """INSERT OR REPLACE INTO passage_word_align
               (passage_id, start_u16, end_u16, orig_lang, orig_pos, lemma_id, role, confidence)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            align_rows,
        )
        con.executemany(
            """INSERT OR REPLACE INTO patristic_rendering_summary
               (lemma_id, orig_lang, rendering, n)
               VALUES (?, ?, ?, ?)""",
            summary_rows,
        )
        con.commit()
    finally:
        con.close()

    return {
        "passage_section_align": len(aligned_pairs),
        "passage_orig_tokens": len(aligned_pairs),
        "passage_word_align": len(align_rows),
        "patristic_rendering_summary": len(summary_rows),
    }
