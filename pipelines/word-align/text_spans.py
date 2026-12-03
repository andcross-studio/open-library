"""UTF-16 span math, English tokenization, phonetic skeletons, role classification,
rendering summaries, SQLite DDL, and hard-invariant validation.

Pure Python 3.9+ stdlib, deterministic, offline.
"""
from __future__ import annotations

import collections
import dataclasses
import functools
import re
import unicodedata
from typing import Iterable, Sequence

# ----------------------------------------------------------------------------- SQLite schema

WORD_ALIGN_FORMAT = "andcross-word-align/1"

WORD_ALIGN_DDL = """
CREATE TABLE IF NOT EXISTS word_align (
  passage_id INTEGER NOT NULL,
  hk INTEGER NOT NULL,
  start_u16 INTEGER NOT NULL,
  end_u16 INTEGER NOT NULL,
  layer TEXT NOT NULL,
  orig_pos INTEGER NOT NULL,
  strongs TEXT NOT NULL,
  role TEXT NOT NULL,
  confidence INTEGER NOT NULL,
  PRIMARY KEY (passage_id, hk, layer, orig_pos, start_u16)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS word_align_by_strongs ON word_align (strongs, hk);
CREATE INDEX IF NOT EXISTS word_align_by_orig ON word_align (hk, layer, orig_pos);
CREATE TABLE IF NOT EXISTS rendering_summary (
  strongs TEXT NOT NULL,
  rendering TEXT NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (strongs, rendering)
) WITHOUT ROWID;
"""

VALID_LAYERS = frozenset({"hb", "gnt", "lxx"})
VALID_ROLES = frozenset({"content", "function"})

# ----------------------------------------------------------------------------- UTF-16 helpers


def u16_offsets(text: str) -> list[int]:
    """Return a list `offs` of length `len(text) + 1` where `offs[i]` is the exact
    UTF-16 code-unit offset of code point index `i` (matching Swift `NSRange` 1:1)."""
    out = [0] * (len(text) + 1)
    u = 0
    for i, ch in enumerate(text):
        out[i] = u
        u += 2 if ord(ch) > 0xFFFF else 1
    out[len(text)] = u
    return out


def u16len(text: str) -> int:
    """Exact UTF-16 code-unit length of `text`."""
    return len(text.encode("utf-16-le")) // 2


def u16_to_cp_map(text: str) -> dict[int, int]:
    """Map every valid UTF-16 boundary offset in `text` to its Python code-point index."""
    mapping: dict[int, int] = {}
    u = 0
    for i, ch in enumerate(text):
        mapping[u] = i
        u += 2 if ord(ch) > 0xFFFF else 1
    mapping[u] = len(text)
    return mapping


def u16_slice(text: str, start_u16: int, end_u16: int) -> str:
    """Slice `text` by exact UTF-16 code-unit offsets; raises ValueError if mid-surrogate or out of bounds."""
    m = u16_to_cp_map(text)
    if start_u16 not in m or end_u16 not in m or not (0 <= start_u16 < end_u16):
        raise ValueError(f"invalid UTF-16 span ({start_u16}, {end_u16}) for u16len={u16len(text)}")
    return text[m[start_u16]: m[end_u16]]


# ----------------------------------------------------------------------------- English normalization & tokenization

# Unicode word tokens keeping internal straight/curly apostrophes (e.g. ram’s, don’t, Israel's).
# Splits on hyphens so compounds like loving-kindness or Beth-el align cleanly to component words.
_RE_EN_TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_RE_EN_WORD = re.compile(r"[a-z]{2,}")

# Archaic -> modern English normalizations (for cross-translation pivot & lexical matching).
ARCHAIC_TO_MODERN: dict[str, str] = {
    "thee": "you", "thou": "you", "ye": "you", "thy": "your", "thine": "your",
    "thyself": "yourself", "yourselves": "yourself",
    "hath": "has", "hast": "have", "hadst": "had",
    "doth": "does", "dost": "do", "didst": "did",
    "shalt": "shall", "wilt": "will", "wouldest": "would", "wouldst": "would",
    "shouldest": "should", "shouldst": "should", "mayest": "may", "mightest": "might",
    "canst": "can", "couldest": "could", "art": "are", "wert": "were", "wast": "was",
    "unto": "to", "thereof": "of", "therein": "in", "thereunto": "to", "wherefore": "therefore",
    "spake": "spoke", "saith": "says", "sayeth": "says", "sayest": "say",
    "shew": "show", "shewed": "showed", "sheweth": "shows", "shewing": "showing",
    "cometh": "comes", "goeth": "goes", "giveth": "gives", "maketh": "makes",
    "taketh": "takes", "seeth": "sees", "knoweth": "knows", "loveth": "loves",
    "liveth": "lives", "walketh": "walks", "speaketh": "speaks", "heareth": "hears",
    "bringeth": "brings", "sendeth": "sends", "calleth": "calls", "keepeth": "keeps",
    "leaveth": "leaves", "abideth": "abides", "beareth": "bears", "believeth": "believes",
    "lo": "behold", "verily": "truly", "nay": "no", "yea": "yes", "whoso": "whoever",
    "whosoever": "whoever", "whatsoever": "whatever", "whensoever": "whenever",
    "whither": "where", "whence": "where", "hither": "here", "thither": "there",
    "begat": "fathered", "gat": "got", "sware": "swore", "brake": "broke",
    "drave": "drove", "clave": "clung", "smote": "struck", "slew": "killed",
    "jehovah": "lord", "yahweh": "lord", "yah": "lord",
    "sion": "zion", "emmanuel": "immanuel", "esaias": "isaiah", "jeremias": "jeremiah",
    "elias": "elijah", "eliseus": "elisha", "noe": "noah", "jonas": "jonah",
    "judas": "judah", "osee": "hosea", "zacharias": "zechariah", "mardochaeus": "mordecai",
    "fulness": "fullness", "honour": "honor", "favour": "favor", "saviour": "savior",
    "labour": "labor", "colour": "color", "neighbour": "neighbor", "armour": "armor",
    "judgement": "judgment", "acknowledgement": "acknowledgment",
    "plough": "plow", "baptise": "baptize", "baptised": "baptized", "baptising": "baptizing",
    "shepherd": "shepherd", "tends": "shepherd",
}

# English function words (never stand alone as content unless the original word itself is function).
EN_FUNC_WORDS = frozenset({
    "a", "an", "the", "of", "to", "unto", "in", "into", "on", "upon", "at", "by", "for",
    "from", "with", "out", "off", "up", "down", "over", "under", "about", "through",
    "against", "among", "between", "before", "after", "as", "or", "and", "but", "nor",
    "yet", "so", "if", "that", "this", "these", "those", "which", "who", "whom", "whose",
    "what", "where", "when", "why", "how", "than", "then", "now", "also", "even", "there",
    "here", "be", "is", "are", "was", "were", "am", "been", "being", "art", "wert", "wast",
    "do", "does", "did", "doth", "dost", "didst", "have", "has", "had", "hath", "hast", "hadst",
    "will", "shall", "wilt", "shalt", "would", "should", "may", "might", "can", "could", "must",
    "he", "she", "it", "they", "we", "you", "ye", "thou", "thee", "i", "me", "him", "her",
    "us", "them", "my", "mine", "your", "yours", "thy", "thine", "his", "hers", "its", "our",
    "ours", "their", "theirs", "myself", "himself", "herself", "itself", "ourselves",
    "themselves", "yourself", "yourselves", "thyself",
    "not", "no", "none", "neither", "let", "o", "oh",
})

# Leading/trailing trim words when narrowing a gold phrase (e.g. "In the beginning" -> "beginning",
# "the ram's horn" -> "ram's horn", "My shepherd" -> "shepherd").
LEAD_TRIM_WORDS = EN_FUNC_WORDS | frozenset({"therefore", "however", "nevertheless", "moreover", "forasmuch"})
TRAIL_TRIM_WORDS = frozenset({
    "a", "an", "the", "of", "to", "unto", "in", "into", "on", "upon", "at", "by", "for",
    "from", "with", "him", "her", "them", "it", "me", "us", "you", "thee", "ye",
    "my", "his", "our", "your", "their", "thy", "is", "are", "was", "were", "be",
})
ARTICLES = frozenset({"a", "an", "the"})

# Rendering summary noise drop list (mirrors study.py FUNCTION_WORDS)
SUMMARY_FUNC_DROP = frozenset({
    "the", "a", "an", "of", "to", "unto", "in", "and", "that", "for", "by", "with",
    "be", "is", "was", "were", "it", "he", "his", "they", "them", "their",
    "i", "my", "me", "thee", "thy", "ye", "you", "your", "him", "her", "us", "our",
})

EN_STOPWORDS = EN_FUNC_WORDS | frozenset({
    "one", "ones", "self", "some", "any", "obj", "etc", "lit", "fig", "esp", "prob",
    "very", "non", "perh", "e.g", "i.e", "something", "someone", "person", "thing",
})


def strip_possessive(w: str) -> str:
    """Fold apostrophes and strip trailing possessive 's / ’s."""
    w = w.replace("’", "'")
    if w.endswith("'s") and len(w) > 3:
        return w[:-2]
    if w.endswith("'") and len(w) > 2:
        return w[:-1]
    return w


def norm_en(word: str) -> str:
    """Normalize an English surface token to a canonical modern lowercase form."""
    w = strip_possessive(word.lower())
    if w in ARCHAIC_TO_MODERN:
        return ARCHAIC_TO_MODERN[w]
    # Regular archaic 3sg -eth / 2sg -est verbal endings (e.g. covereth -> cover, prepareth -> prepare)
    if len(w) >= 6 and w.endswith("eth"):
        base = w[:-3]
        if base in ARCHAIC_TO_MODERN:
            return ARCHAIC_TO_MODERN[base]
        return base
    if len(w) >= 6 and w.endswith("est") and not w.endswith(("iest", "best", "rest", "west", "test")):
        base = w[:-3]
        if len(base) >= 3:
            return base
    return w


def stem_en(word: str) -> str:
    """Lightweight deterministic English stemmer for gloss & cross-translation matching."""
    w = norm_en(word)
    if len(w) <= 3:
        return w
    for suf, rep in (
        ("ies", "y"), ("ied", "y"), ("ing", ""), ("ment", ""), ("ness", ""),
        ("tion", "t"), ("sion", "s"), ("able", ""), ("ible", ""),
        ("ed", ""), ("es", ""), ("ly", ""), ("er", ""), ("s", ""),
    ):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)] + rep
            break
    return w


@dataclasses.dataclass(slots=True)
class EnToken:
    idx: int
    text: str
    lower: str
    norm: str
    stem: str
    cp_start: int
    cp_end: int
    start_u16: int
    end_u16: int
    is_func: bool
    is_cap: bool


def tokenize_english(content: str) -> list[EnToken]:
    """Tokenize `content` into exact UTF-16 `EnToken` spans on clean word boundaries."""
    offs = u16_offsets(content)
    tokens: list[EnToken] = []
    for idx, m in enumerate(_RE_EN_TOKEN.finditer(content)):
        s, e = m.start(), m.end()
        txt = m.group(0)
        low = txt.lower()
        nrm = norm_en(txt)
        stm = stem_en(txt)
        is_f = (low in EN_FUNC_WORDS) or (nrm in EN_FUNC_WORDS)
        is_c = bool(txt) and txt[0].isupper()
        tokens.append(
            EnToken(
                idx=idx,
                text=txt,
                lower=low,
                norm=nrm,
                stem=stm,
                cp_start=s,
                cp_end=e,
                start_u16=offs[s],
                end_u16=offs[e],
                is_func=is_f,
                is_cap=is_c,
            )
        )
    return tokens


# ----------------------------------------------------------------------------- Gloss & Phonetic skeletons

_RE_ABBOTT_LXX = re.compile(r"\[in LXX[^\]]*\]", re.S)

_HEB_PHON = {
    "א": "", "ע": "", "ה": "",
    "ב": "b", "ג": "g", "ד": "d", "ו": "w", "ז": "z", "ח": "h",
    "ט": "t", "י": "y", "כ": "k", "ך": "k", "ל": "l", "מ": "m", "ם": "m",
    "נ": "n", "ן": "n", "ס": "s", "פ": "p", "ף": "p", "צ": "s", "ץ": "s",
    "ק": "k", "ר": "r", "ש": "s", "ת": "t",
}

_GRC_PHON = {
    "α": "", "ε": "", "η": "", "ι": "y", "ο": "", "υ": "w", "ω": "",
    "β": "b", "γ": "g", "δ": "d", "ζ": "z", "θ": "t", "κ": "k", "λ": "l",
    "μ": "m", "ν": "n", "ξ": "ks", "π": "p", "ρ": "r", "σ": "s", "ς": "s",
    "τ": "t", "φ": "p", "χ": "k", "ψ": "ps",
}

_GRC_CASE_ENDINGS = ("ους", "ης", "ος", "ον", "ου", "ας", "αν", "αι", "οι", "ις", "ιν", "ευς", "α", "η", "ο")

_EN_PHON = {
    "a": "", "e": "", "i": "", "o": "", "u": "", "h": "", "w": "w", "y": "y",
    "b": "b", "c": "k", "d": "d", "f": "p", "g": "g", "j": "y", "k": "k",
    "l": "l", "m": "m", "n": "n", "p": "p", "q": "k", "r": "r", "s": "s",
    "t": "t", "v": "b", "x": "ks", "z": "s",
}


def hebrew_skeleton(lemma: str) -> str:
    if not lemma:
        return ""
    out: list[str] = []
    for ch in lemma:
        p = _HEB_PHON.get(ch, "")
        if p and (not out or out[-1] != p):
            out.append(p)
    return "".join(out)


def greek_skeleton(lemma: str) -> str:
    if not lemma:
        return ""
    s = lemma.split(",", 1)[0].strip()
    nfd = unicodedata.normalize("NFD", s)
    base = "".join(ch for ch in nfd if not unicodedata.combining(ch)).lower()
    base = "".join(ch for ch in base if "\u0370" <= ch <= "\u03FF")
    if not base:
        return ""
    for end in _GRC_CASE_ENDINGS:
        if len(base) >= len(end) + 3 and base.endswith(end):
            base = base[:-len(end)]
            break
    out: list[str] = []
    for ch in base:
        p = _GRC_PHON.get(ch, "")
        for c in p:
            if not out or out[-1] != c:
                out.append(c)
    return "".join(out)


@functools.lru_cache(maxsize=65536)
def english_skeleton(word: str) -> str:
    if not word:
        return ""
    s = unicodedata.normalize("NFD", strip_possessive(word.lower()))
    s = "".join(ch for ch in s if "a" <= ch <= "z")
    # Handle digraphs before single letters (ph->p, sh/ch/th/tz/ts->s/k/t)
    s = s.replace("ph", "p").replace("sh", "s").replace("ch", "k").replace("th", "t").replace("tz", "s").replace("ts", "s")
    out: list[str] = []
    for ch in s:
        p = _EN_PHON.get(ch, "")
        for c in p:
            if not out or out[-1] != c:
                out.append(c)
    return "".join(out)


@functools.lru_cache(maxsize=131072)
def skeleton_sim(a: str, b: str) -> float:
    """Normalized LCS similarity on consonant skeletons (for proper names & loanwords)."""
    if not a or not b:
        return 0.0

    def core(x: str) -> str:
        c = x.replace("w", "").replace("y", "").replace("h", "")
        return c if len(c) >= 2 else x

    ca, cb = core(a), core(b)
    if ca == cb and len(ca) >= 2:
        return 1.0
    la, lb = len(ca), len(cb)
    if min(la, lb) < 2 or abs(la - lb) > max(2, min(la, lb)):
        return 0.0
    prev = [0] * (lb + 1)
    for ch_a in ca:
        cur = [0] * (lb + 1)
        for j, ch_b in enumerate(cb, 1):
            if ch_a == ch_b:
                cur[j] = prev[j - 1] + 1
            else:
                cur[j] = cur[j - 1] if cur[j - 1] >= prev[j] else prev[j]
        prev = cur
    return (2.0 * prev[lb]) / (la + lb)


def extract_gloss_terms(text: str | None, max_lines: int = 1) -> set[str]:
    """Extract normalized English stem terms from a lexicon gloss or definition."""
    if not text:
        return set()
    cleaned = _RE_ABBOTT_LXX.sub(" ", text)
    s = " ".join(cleaned.splitlines()[:max_lines]).lower()
    out: set[str] = set()
    for m in _RE_EN_WORD.findall(s):
        if m in EN_STOPWORDS:
            continue
        st = stem_en(m)
        if len(st) >= 2 and st not in EN_STOPWORDS:
            out.add(st)
    return out


# ----------------------------------------------------------------------------- Strong's & POS / Role classification

_RE_STRONGS_BASE = re.compile(r"^([HG])0*(\d+)")
_RE_SUPP_STRONGS = re.compile(r"^(X[GHS]\d+)")

# Strong's equivalence aliases between STEPBible TAGNT/TAHOT and KJV/Berean/ABP numbering.
STRONGS_ALIASES: dict[str, tuple[str, ...]] = {
    "G1492": ("G3708",), "G3708": ("G1492", "G3700"), "G6063": ("G1492",),
    "G3004": ("G2036",), "G2036": ("G3004",),
    "G757": ("G756",), "G3441": ("G3440",), "G4413": ("G4412",),
    "G3700": ("G3708",), "G4483": ("G2046",), "G681": ("G680",),
    "H1840": ("H1841",), "H2895": ("H2896",), "G1511": ("G1510",),
    "G1510": ("G1511", "G1488", "G1498", "G1526", "G2070", "G2071", "G2075", "G2076",
              "G2252", "G2258", "G2468", "G5600", "G5607"),
    "G2258": ("G1510",), "G2076": ("G1510",), "G1526": ("G1510",),
    "G2071": ("G1510",), "G5607": ("G1510",), "G1488": ("G1510",),
    "G3165": ("G1473",), "G1473": ("G3165", "G3427", "G3450", "G2249", "G2257", "G2254", "G2248"),
    "G4771": ("G4671", "G4675", "G4571", "G5210", "G5216", "G5213", "G5209"),
    "G3762": ("G3761", "G3756"),
    "H3068": ("H3069",), "H3069": ("H3068",),
}

HEB_SUFFIX_STRONGS = frozenset({
    "H9030", "H9031", "H9032", "H9033", "H9034",
    "H9035", "H9036", "H9037", "H9038", "H9039",
})

CONTENT_POS = frozenset({"NOUN", "PROPN", "VERB", "VPART", "ADJ", "NUM", "ADV", "INTJ"})
FUNCTION_POS = frozenset({"ART", "PREP", "CONJ", "PRON", "PRT", "OBJ"})


def strongs_base(s: str | None) -> str | None:
    """Normalize 'H0430G' -> 'H430', 'G2316' -> 'G2316', 'XG01016' -> 'XG01016'."""
    if not s:
        return None
    s = s.strip()
    m = _RE_STRONGS_BASE.match(s)
    if m:
        return f"{m.group(1)}{int(m.group(2))}"
    m2 = _RE_SUPP_STRONGS.match(s)
    if m2:
        return m2.group(1)
    return None


def strongs_match(a: str | None, b: str | None) -> bool:
    """Return True if two Strong's codes match directly or via known aliases."""
    if not a or not b:
        return False
    ba, bb = strongs_base(a), strongs_base(b)
    if not ba or not bb:
        return False
    if ba == bb:
        return True
    return (bb in STRONGS_ALIASES.get(ba, ())) or (ba in STRONGS_ALIASES.get(bb, ()))


def greek_coarse_pos(morph_code: str, lex_pos: str | None, strongs: str | None = None) -> str:
    if strongs == "G3588" or (morph_code and morph_code.startswith("T-")):
        return "ART"
    if morph_code:
        p = morph_code.split("-", 1)[0].split(" ", 1)[0]
        if p == "N":
            return "PROPN" if "PRI" in morph_code else "NOUN"
        if p == "V":
            return "VERB"
        if p == "A":
            return "NUM" if "NUI" in morph_code else "ADJ"
        if p == "T":
            return "ART"
        if p in ("P", "D", "R", "I", "F", "S", "K", "X", "C", "Q"):
            return "PRON"
        if p == "PREP":
            return "PREP"
        if p in ("CONJ", "COND"):
            return "CONJ"
        if p == "ADV":
            return "ADV"
        if p == "PRT":
            return "PRT"
        if p == "INJ":
            return "INTJ"
    if lex_pos:
        lp = lex_pos.upper()
        if lp.startswith("N:N"):
            return "PROPN"
        if ":V" in lp:
            return "VERB"
        if ":N" in lp:
            return "NOUN"
        if ":A-NUI" in lp:
            return "NUM"
        if ":A" in lp:
            return "ADJ"
        if ":ADV" in lp:
            return "ADV"
        if ":PREP" in lp:
            return "PREP"
        if ":CONJ" in lp or ":COND" in lp:
            return "CONJ"
        if ":PRT" in lp:
            return "PRT"
        if ":INJ" in lp:
            return "INTJ"
        if ":T" in lp:
            return "ART"
        if any(k in lp for k in (":P", ":D", ":R", ":I", ":F", ":S")):
            return "PRON"
    return "OTHER"


def hebrew_coarse_pos(morph_code: str, lex_pos: str | None, strongs: str | None = None) -> str:
    if strongs in HEB_SUFFIX_STRONGS:
        return "PRON"
    if strongs == "H853":
        return "OBJ"
    if morph_code and len(morph_code) >= 2 and morph_code[0] in ("H", "A"):
        parts = morph_code[1:].split("/")
        # Find the lexical stem segment (skipping leading prefixes C, R, Td, Ti, Tr and trailing Sp*)
        stem = ""
        for seg in parts:
            if not seg or seg.startswith("Sp"):
                continue
            if seg in ("C", "R", "Td", "Ti", "Tr") and len(parts) > 1:
                continue
            stem = seg
            break
        if not stem and parts:
            stem = parts[-1]
        if stem:
            c0 = stem[0]
            if c0 == "N":
                return "PROPN" if len(stem) >= 2 and stem[1] == "p" else "NOUN"
            if c0 == "V":
                return "VPART" if len(stem) >= 4 and stem[3] in ("r", "s") else "VERB"
            if c0 == "A":
                return "NUM" if len(stem) >= 2 and stem[1] in ("c", "o") else "ADJ"
            if c0 == "D":
                return "ADV"
            if c0 == "R":
                return "PREP"
            if c0 in ("C", "c"):
                return "CONJ"
            if c0 == "P":
                return "PRON"
            if c0 == "T":
                if len(stem) >= 2:
                    t1 = stem[1]
                    if t1 == "o":
                        return "OBJ"
                    if t1 == "j":
                        return "INTJ"
                    if t1 == "r":
                        return "PRON"
                    if t1 == "c":
                        return "CONJ"
                return "PRT"
            if stem.startswith("Sp"):
                return "PRON"
    if lex_pos:
        lp = lex_pos.upper()
        if lp.startswith("N:N"):
            return "PROPN"
        if ":V" in lp:
            return "VERB"
        if ":N" in lp:
            return "NOUN"
        if ":A" in lp:
            return "ADJ"
        if ":ADV" in lp:
            return "ADV"
        if ":PREP" in lp:
            return "PREP"
        if ":CONJ" in lp:
            return "CONJ"
        if ":NEG" in lp or ":PART" in lp:
            return "PRT"
        if ":INTJ" in lp:
            return "INTJ"
        if ":P" in lp:
            return "PRON"
    return "OTHER"


def role_for_pos(coarse_pos: str, strongs: str | None = None) -> str:
    """Return 'content' or 'function', consistent with mt_lxx_align conventions."""
    if strongs in ("G3588", "H853") or strongs in HEB_SUFFIX_STRONGS:
        return "function"
    if coarse_pos in CONTENT_POS:
        return "content"
    if coarse_pos in FUNCTION_POS:
        return "function"
    # Default fallback for rare untagged LXX words (usually proper names or nouns)
    return "content"


# ----------------------------------------------------------------------------- Span trimming & rendering summary

def trim_span_tokens(
    tokens: Sequence[EnToken],
    start_idx: int,
    end_idx: int,
    role: str,
) -> tuple[int, int] | None:
    """Narrow a multi-token English span `[start_idx, end_idx]` (inclusive) for a content word
    by trimming leading/trailing English function words (e.g. 'In the beginning' -> 'beginning',
    'the ram’s horn' -> 'ram’s horn'). Returns `(new_start_idx, new_end_idx)` or `None` for
    a bare article attached to a content word."""
    if start_idx > end_idx or start_idx < 0 or end_idx >= len(tokens):
        return None
    i, j = start_idx, end_idx
    if role == "content":
        while i < j and (tokens[i].lower in LEAD_TRIM_WORDS or tokens[i].norm in LEAD_TRIM_WORDS):
            i += 1
        while j > i and (tokens[j].lower in TRAIL_TRIM_WORDS or tokens[j].norm in TRAIL_TRIM_WORDS):
            j -= 1
        if i == j and tokens[i].lower in ARTICLES:
            return None
    return i, j


def normalize_rendering_text(span_text: str) -> str:
    """Normalize an aligned span for `rendering_summary` (collapse whitespace, strip outer punct)."""
    s = " ".join(span_text.split()).strip(" \t\r\n.,;:!?\"'()[]{}—–-“”‘’«»")
    return s


def build_rendering_summary(
    rows: Iterable[tuple[int, int, int, int, str, int, str, str, int]],
    content_by_passage: dict[int, str],
) -> list[tuple[str, str, int]]:
    """Aggregate `(strongs, rendering, n)` from `role = 'content'` aligned spans.

    Mirrors `study.py`'s `study_rendering` normalization: folds case to pick the most
    frequent display spelling per lowercase form, and drops stray function-word tags
    occurring in under 10% of a Strong's number's occurrences.
    """
    by: dict[str, dict[str, collections.Counter]] = collections.defaultdict(
        lambda: collections.defaultdict(collections.Counter)
    )
    u16_cache: dict[int, dict[int, int]] = {}
    for passage_id, _hk, start_u16, end_u16, _layer, _orig_pos, strongs, role, _conf in rows:
        if role != "content" or not strongs:
            continue
        content = content_by_passage.get(passage_id)
        if content is None:
            continue
        mp = u16_cache.get(passage_id)
        if mp is None:
            mp = u16_to_cp_map(content)
            u16_cache[passage_id] = mp
        cs, ce = mp.get(start_u16), mp.get(end_u16)
        if cs is None or ce is None or cs >= ce:
            continue
        txt = normalize_rendering_text(content[cs:ce])
        if not txt:
            continue
        by[strongs][txt.lower()][txt] += 1

    out: list[tuple[str, str, int]] = []
    for strongs in sorted(by):
        words = by[strongs]
        total = sum(sum(c.values()) for c in words.values())
        for lower, spellings in sorted(words.items()):
            n = sum(spellings.values())
            if lower in SUMMARY_FUNC_DROP and n * 10 < total:
                continue
            shown = sorted(spellings.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            out.append((strongs, shown, n))
    out.sort(key=lambda r: (r[0], r[1]))
    return out


# ----------------------------------------------------------------------------- Hard-invariant validator

def validate_word_align(
    rows: Iterable[tuple[int, int, int, int, str, int, str, str, int]],
    content_by_passage: dict[int, str],
    *,
    max_errors: int = 20,
) -> list[str]:
    """Validate every hard invariant on `word_align` rows against stored `passages.content`.

    Checks:
      1. `passage_id` exists in `content_by_passage`.
      2. `0 <= start_u16 < end_u16 <= u16len(content)`.
      3. Neither `start_u16` nor `end_u16` splits a UTF-16 surrogate pair.
      4. Span lies on clean word boundaries (never mid-word; starts and ends with alnum).
      5. `layer in {'hb', 'gnt', 'lxx'}`, `orig_pos >= 0`, `role in {'content', 'function'}`,
         `1 <= confidence <= 1000`, `hk > 0`.
      6. Primary key uniqueness `(passage_id, hk, layer, orig_pos, start_u16)`.
    """
    errors: list[str] = []
    u16_maps: dict[int, tuple[dict[int, int], int]] = {}
    seen_pk: set[tuple[int, int, str, int, int]] = set()

    for row in rows:
        if len(errors) >= max_errors:
            break
        passage_id, hk, start_u16, end_u16, layer, orig_pos, strongs, role, conf = row
        content = content_by_passage.get(passage_id)
        if content is None:
            errors.append(f"unknown passage_id={passage_id}")
            continue
        pk = (passage_id, hk, layer, orig_pos, start_u16)
        if pk in seen_pk:
            errors.append(f"duplicate PK {pk}")
            continue
        seen_pk.add(pk)

        if hk <= 0:
            errors.append(f"invalid hk={hk} for passage_id={passage_id}")
        if layer not in VALID_LAYERS:
            errors.append(f"invalid layer={layer!r} for passage_id={passage_id}")
        if orig_pos < 0:
            errors.append(f"invalid orig_pos={orig_pos} for passage_id={passage_id}")
        if role not in VALID_ROLES:
            errors.append(f"invalid role={role!r} for passage_id={passage_id}")
        if not (1 <= conf <= 1000):
            errors.append(f"invalid confidence={conf} for passage_id={passage_id}")

        cached = u16_maps.get(passage_id)
        if cached is None:
            mp = u16_to_cp_map(content)
            cached = (mp, u16len(content))
            u16_maps[passage_id] = cached
        mp, ulen = cached

        if not (0 <= start_u16 < end_u16 <= ulen):
            errors.append(
                f"out-of-bounds UTF-16 span ({start_u16}, {end_u16}) vs u16len={ulen} for passage_id={passage_id}"
            )
            continue
        cs = mp.get(start_u16)
        ce = mp.get(end_u16)
        if cs is None or ce is None:
            errors.append(
                f"mid-surrogate UTF-16 span ({start_u16}, {end_u16}) for passage_id={passage_id}"
            )
            continue
        if cs > 0 and content[cs - 1].isalnum():
            errors.append(
                f"mid-word start ({start_u16}, {end_u16})={content[cs:ce]!r} preceded by {content[cs - 1]!r} in passage_id={passage_id}"
            )
        if ce < len(content) and content[ce].isalnum():
            errors.append(
                f"mid-word end ({start_u16}, {end_u16})={content[cs:ce]!r} followed by {content[ce]!r} in passage_id={passage_id}"
            )
        sliced = content[cs:ce]
        if not sliced or not sliced[0].isalnum() or not sliced[-1].isalnum():
            errors.append(
                f"unclean span edge ({start_u16}, {end_u16})={sliced!r} in passage_id={passage_id}"
            )
    return errors
