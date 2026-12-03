#!/usr/bin/env python3
"""Shared constants, canonical OSIS verse indexing, Greek utilities, and strict legal guards
for the Wave 1 Manuscripts, Canon Journey, Textual Variants & CNTR Witnesses pipeline.

Strict License & Isolation Policy (zero exceptions):
  * `app-pack:manuscripts` (`manuscripts.sqlite`) holds ONLY `CC0-1.0`, `PD`, and `CC-BY-4.0`.
  * `app-pack:cntr-witnesses` (`cntr-witnesses.sqlite`) is strictly isolated under `CC-BY-SA-4.0`.
  * Tier A IIIF manifests ONLY for commercial-safe CC0-1.0, CC-BY-4.0, or verified worldwide PD
    facsimiles. Tier B institutional NC/ARR endpoints MUST keep `iiif_manifest_url = NULL` and
    `license = 'LINK-ONLY'` on folios.
  * Henry Arthur Sanders's 1912 Codex Washingtonianus facsimile (`facsimileofwashi01sand`, d. Nov 16,
    1956) is on EU/UK copyright hold until 2027-01-01 and is explicitly blocked; Codex W uses
    Smithsonian Freer Gallery F1906.274 (`CC0-1.0`) ONLY.
"""
from __future__ import annotations

import os
import pathlib
import re
import unicodedata
from typing import Dict, List, Optional, Tuple

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
SCHEMA_SQL = HERE / "schema.sql"
DATA_DIR = HERE / "data"

_env_content_dir = os.environ.get("ANDCROSS_CONTENT_DIR")
if _env_content_dir:
    _CONTENT_ROOT = pathlib.Path(_env_content_dir).expanduser()
    DEFAULT_SOURCES_DIR = _CONTENT_ROOT / "sources" / "manuscripts"
    DEFAULT_OUTPUT_DIR = _CONTENT_ROOT / "inputs" / "manuscripts-wave1"
else:
    DEFAULT_SOURCES_DIR = HERE / ".data" / "sources"
    DEFAULT_OUTPUT_DIR = HERE / ".data" / "out"
USER_AGENT = "andcross-fetch/1.0"

# =============================================================================
# Strict Legal & Isolation Guardlists
# =============================================================================

ALLOWED_MANUSCRIPTS_LICENSES = frozenset({"CC0-1.0", "CC-BY-4.0", "PD"})
ALLOWED_FOLIO_LICENSES = frozenset({"CC0-1.0", "CC-BY-4.0", "PD", "LINK-ONLY"})

# Domains and IA slugs that MUST NEVER appear in `iiif_manifest_url` or `iiif_image_service`.
BLOCKED_IIIF_SUBSTRINGS = (
    "digi.vatlib.it",
    "cudl.lib.cam.ac.uk",
    "digitalcollections.manchester.ac.uk",
    "bodmerlab.unige.ch",
    "codexsinaiticus.org",
    "cdm21059.contentdm.oclc.org",
    "dss.collections.imj.org.il",
    "deadseascrolls.org.il",
    "facsimileofwashi01sand",        # Sanders 1912 (d. Nov 16, 1956) — EU/UK hold until 2027-01-01
    "washingtonmanus01artgoog",      # Sanders 1912 edition — EU/UK hold until 2027-01-01
    "Leningrad_Codex_Color_Images",  # Zuckerman 1990s photos mislabeled on IA
    "Aleppo_Codex_direct_scan",      # Ben-Zvi 1976 rip mislabeled on IA
)

# Sources strictly prohibited from ingestion anywhere in this pipeline.
BLOCKED_SOURCE_SUBSTRINGS = (
    "opengnt",
    "etcbc/dss",
    "codexsinaiticus.org",
    "thgnt",
    "dt-ucph/sp",
    "proiel-treebank",
    "metsudah",
    "facsimileofwashi01sand",
)


def assert_safe_tier_a_iiif(url: Optional[str], context: str = "") -> None:
    """Raise ValueError if a URL violates Tier A commercial-safe IIIF rules."""
    if not url:
        return
    low = url.lower()
    if not low.startswith("https://"):
        raise ValueError(f"IIIF URL must use https ({context}): {url!r}")
    for bad in BLOCKED_IIIF_SUBSTRINGS:
        if bad.lower() in low:
            raise ValueError(f"Blocked Tier B / non-commercial / held IIIF URL ({context}): {url!r} matched {bad!r}")


def assert_manuscripts_pack_license(license_str: str, context: str = "") -> None:
    """Raise ValueError if a license is not permitted inside `manuscripts.sqlite`."""
    if license_str not in ALLOWED_MANUSCRIPTS_LICENSES:
        raise ValueError(
            f"Disallowed license in manuscripts.sqlite ({context}): {license_str!r}; "
            f"allowed={sorted(ALLOWED_MANUSCRIPTS_LICENSES)}"
        )


def assert_no_blocked_source(text: str, context: str = "") -> None:
    """Raise ValueError if any blocked NC/ND/ARR/held source identifier appears."""
    low = text.lower()
    for bad in BLOCKED_SOURCE_SUBSTRINGS:
        if bad in low:
            raise ValueError(f"Blocked source reference ({context}): matched {bad!r} in {text!r}")


# =============================================================================
# Canonical OSIS Books & `canon` Integer Order (exact match to build_pack.py)
# =============================================================================

OT_OSIS: List[str] = [
    "Gen", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "Ruth", "1Sam", "2Sam",
    "1Kgs", "2Kgs", "1Chr", "2Chr", "Ezra", "Neh", "Esth", "Job", "Ps", "Prov",
    "Eccl", "Song", "Isa", "Jer", "Lam", "Ezek", "Dan", "Hos", "Joel", "Amos",
    "Obad", "Jonah", "Mic", "Nah", "Hab", "Zeph", "Hag", "Zech", "Mal",
]

DC_OSIS: List[str] = [
    "Tob", "Jdt", "AddEsth", "Wis", "Sir", "Bar", "EpJer", "PrAzar", "Sus", "Bel",
    "1Macc", "2Macc", "3Macc", "4Macc", "1Esd", "PrMan",
]

NT_OSIS: List[str] = [
    "Matt", "Mark", "Luke", "John", "Acts", "Rom", "1Cor", "2Cor", "Gal", "Eph",
    "Phil", "Col", "1Thess", "2Thess", "1Tim", "2Tim", "Titus", "Phlm", "Heb",
    "Jas", "1Pet", "2Pet", "1John", "2John", "3John", "Jude", "Rev",
]

ALL_OSIS: List[str] = OT_OSIS + DC_OSIS + NT_OSIS
BOOK_ORDER: Dict[str, int] = {b: i for i, b in enumerate(ALL_OSIS)}

BOOK_NAMES: Dict[str, str] = {
    "Gen": "Genesis", "Exod": "Exodus", "Lev": "Leviticus", "Num": "Numbers", "Deut": "Deuteronomy",
    "Josh": "Joshua", "Judg": "Judges", "Ruth": "Ruth", "1Sam": "1 Samuel", "2Sam": "2 Samuel",
    "1Kgs": "1 Kings", "2Kgs": "2 Kings", "1Chr": "1 Chronicles", "2Chr": "2 Chronicles",
    "Ezra": "Ezra", "Neh": "Nehemiah", "Esth": "Esther", "Job": "Job", "Ps": "Psalms",
    "Prov": "Proverbs", "Eccl": "Ecclesiastes", "Song": "Song of Songs", "Isa": "Isaiah",
    "Jer": "Jeremiah", "Lam": "Lamentations", "Ezek": "Ezekiel", "Dan": "Daniel", "Hos": "Hosea",
    "Joel": "Joel", "Amos": "Amos", "Obad": "Obadiah", "Jonah": "Jonah", "Mic": "Micah",
    "Nah": "Nahum", "Hab": "Habakkuk", "Zeph": "Zephaniah", "Hag": "Haggai", "Zech": "Zechariah",
    "Mal": "Malachi",
    "Tob": "Tobit", "Jdt": "Judith", "AddEsth": "Additions to Esther", "Wis": "Wisdom of Solomon",
    "Sir": "Sirach", "Bar": "Baruch", "EpJer": "Letter of Jeremiah", "PrAzar": "Prayer of Azariah",
    "Sus": "Susanna", "Bel": "Bel and the Dragon", "1Macc": "1 Maccabees", "2Macc": "2 Maccabees",
    "3Macc": "3 Maccabees", "4Macc": "4 Maccabees", "1Esd": "1 Esdras", "PrMan": "Prayer of Manasseh",
    "Matt": "Matthew", "Mark": "Mark", "Luke": "Luke", "John": "John", "Acts": "Acts",
    "Rom": "Romans", "1Cor": "1 Corinthians", "2Cor": "2 Corinthians", "Gal": "Galatians",
    "Eph": "Ephesians", "Phil": "Philippians", "Col": "Colossians", "1Thess": "1 Thessalonians",
    "2Thess": "2 Thessalonians", "1Tim": "1 Timothy", "2Tim": "2 Timothy", "Titus": "Titus",
    "Phlm": "Philemon", "Heb": "Hebrews", "Jas": "James", "1Pet": "1 Peter", "2Pet": "2 Peter",
    "1John": "1 John", "2John": "2 John", "3John": "3 John", "Jude": "Jude", "Rev": "Revelation",
}

# CNTR 2-digit NT book numbers (40 = Matt .. 66 = Rev) -> OSIS
CNTR_BOOK_TO_OSIS: Dict[int, str] = {40 + i: b for i, b in enumerate(NT_OSIS)}
OSIS_TO_CNTR_BOOK: Dict[str, int] = {b: 40 + i for i, b in enumerate(NT_OSIS)}

# STEPBible 3-letter codes (TAHOT) -> OSIS
STEP_OSIS: Dict[str, str] = {
    "Gen": "Gen", "Exo": "Exod", "Lev": "Lev", "Num": "Num", "Deu": "Deut",
    "Jos": "Josh", "Jdg": "Judg", "Rut": "Ruth", "1Sa": "1Sam", "2Sa": "2Sam",
    "1Ki": "1Kgs", "2Ki": "2Kgs", "1Ch": "1Chr", "2Ch": "2Chr", "Ezr": "Ezra",
    "Neh": "Neh", "Est": "Esth", "Job": "Job", "Psa": "Ps", "Pro": "Prov",
    "Ecc": "Eccl", "Sng": "Song", "Isa": "Isa", "Jer": "Jer", "Lam": "Lam",
    "Ezk": "Ezek", "Dan": "Dan", "Hos": "Hos", "Jol": "Joel", "Amo": "Amos",
    "Oba": "Obad", "Jon": "Jonah", "Mic": "Mic", "Nam": "Nah", "Hab": "Hab",
    "Zep": "Zeph", "Hag": "Hag", "Zec": "Zech", "Mal": "Mal",
}

# RP / Tischendorf book filename codes -> OSIS
BYZ_TISCH_BOOK_TO_OSIS: Dict[str, str] = {
    "MT": "Matt", "MAT": "Matt", "MR": "Mark", "MAR": "Mark", "LU": "Luke", "LUK": "Luke",
    "JOH": "John", "JHN": "John", "AC": "Acts", "ACT": "Acts", "RO": "Rom", "ROM": "Rom",
    "1CO": "1Cor", "2CO": "2Cor", "GA": "Gal", "GAL": "Gal", "EPH": "Eph",
    "PHP": "Phil", "PHI": "Phil", "COL": "Col", "1TH": "1Thess", "2TH": "2Thess",
    "1TI": "1Tim", "2TI": "2Tim", "TIT": "Titus", "PHM": "Phlm", "HEB": "Heb",
    "JAS": "Jas", "JAM": "Jas", "1PE": "1Pet", "2PE": "2Pet",
    "1JO": "1John", "1JN": "1John", "2JO": "2John", "2JN": "2John", "3JO": "3John", "3JN": "3John",
    "JUDE": "Jude", "JUD": "Jude", "RE": "Rev", "REV": "Rev",
}


def canon_index(vk: str) -> int:
    """Return exact sortable canonical integer matching `apps/ios/Packages/AndcrossOriginal/scripts/build_pack.py`."""
    parts = vk.split(".")
    if len(parts) != 3:
        raise ValueError(f"Invalid OSIS verse key: {vk!r}")
    b, c, v = parts
    if b not in BOOK_ORDER:
        raise ValueError(f"Unknown OSIS book code in {vk!r}")
    m = re.match(r"(\d+)", v)
    ch = int(c) if c.isdigit() else 0
    vs = int(m.group(1)) if m else 0
    return BOOK_ORDER[b] * 1_000_000 + ch * 1000 + vs


def bbcccvvv_to_osis(key: str) -> Tuple[str, int]:
    """Convert an 8-digit CNTR key (`43001018`) to `(vk, canon)` -> `('John.1.18', ...)`."""
    if len(key) != 8 or not key.isdigit():
        raise ValueError(f"Invalid BBCCCVVV key: {key!r}")
    bk = int(key[:2])
    ch = int(key[2:5])
    vs = int(key[5:8])
    osis_book = CNTR_BOOK_TO_OSIS.get(bk)
    if not osis_book:
        raise ValueError(f"Unknown CNTR book number {bk} in {key!r}")
    vk = f"{osis_book}.{ch}.{vs}"
    return vk, canon_index(vk)


def load_pack_schema(pack_name: str, schema_path: pathlib.Path = SCHEMA_SQL) -> str:
    """Slice DDL for a single pack (`manuscripts` or `cntr-witnesses`) from `cc0/pipelines/manuscripts/schema.sql`."""
    text = schema_path.read_text(encoding="utf-8")
    start_marker = f"-- @pack: {pack_name}"
    end_marker = f"-- @endpack: {pack_name}"
    s = text.find(start_marker)
    e = text.find(end_marker)
    if s == -1 or e == -1 or e <= s:
        raise ValueError(f"Pack markers for {pack_name!r} not found in {schema_path}")
    return text[s:e + len(end_marker)]


# =============================================================================
# Greek Normalization & Transliteration Helpers
# =============================================================================

_PUNCT_RE = re.compile(r"[\s\.,;·:!?\"'’ʼ‘«»()\[\]⸀⸁⸂⸃⸄⸅¶˚†—–\-]+")


def strip_greek_diacritics(s: str) -> str:
    """Lowercase Greek with accents/breathings/punctuation stripped and final sigma normalized."""
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = unicodedata.normalize("NFC", s).lower().replace("ς", "σ")
    return s


def normalize_greek_word(w: str) -> str:
    """Normalize a Greek word for lexical comparison (strip diacritics, punctuation, final sigma)."""
    w = _PUNCT_RE.sub("", w)
    return strip_greek_diacritics(w)


def is_movable_nu_pair(w1: str, w2: str) -> bool:
    """Return True if two normalized Greek words differ only by movable nu (e.g. ειπεν / ειπε, εστιν / εστι)."""
    a, b = normalize_greek_word(w1), normalize_greek_word(w2)
    if not a or not b or a == b:
        return False
    if len(a) == len(b) + 1 and a.endswith("ν") and a[:-1] == b:
        return True
    if len(b) == len(a) + 1 and b.endswith("ν") and b[:-1] == a:
        return True
    return False


# Common orthographic / itacistic / elision / crasis pairs in Greek NT editions
_ORTHO_MAP = {
    "δαυιδ": "δαυειδ",
    "δαβιδ": "δαυειδ",
    "ιωαννης": "ιωανης",
    "ιωαννην": "ιωανην",
    "ιωαννου": "ιωανου",
    "ιωαννη": "ιωανη",
    "ναζαρεθ": "ναζαρετ",
    "καφαρναουμ": "καπερναουμ",
    "πιλατος": "πειλατος",
    "πιλατου": "πειλατου",
    "πιλατω": "πειλατω",
    "πιλατον": "πειλατον",
    "ιεροσολυμα": "ιερουσαλημ",
    "ουτως": "ουτω",
    "αχρις": "αχρι",
    "μεχρις": "μεχρι",
    "εαν": "αν",
    "καγω": "καιεγω",
    "καμοι": "καιεμοι",
    "καμε": "καιεμε",
    "κακεινος": "καιεκεινος",
    "κακει": "καιεκει",
    "τουτεστιν": "τουτοεστιν",
    "τουτεστι": "τουτοεστι",
    "αλλα": "αλλ",
    "απο": "απ",
    "δια": "δι",
    "επι": "επ",
    "κατα": "κατ",
    "μετα": "μετ",
    "παρα": "παρ",
    "υπο": "υπ",
    "ουδε": "ουδ",
    "μηδε": "μηδ",
    "δε": "δ",
    "τε": "τ",
}


def ortho_canonical_tokens(text: str) -> List[str]:
    """Produce orthographic-invariant token stream (strips movable nu, crasis/elision, spelling variants)."""
    cleaned = _PUNCT_RE.sub(" ", text).strip()
    out: List[str] = []
    for raw in cleaned.split():
        n = normalize_greek_word(raw)
        if not n:
            continue
        # Strip movable nu on common verb/dative endings
        if len(n) >= 4 and n.endswith(("εν", "σιν", "εστιν")):
            n = n[:-1]
        n = _ORTHO_MAP.get(n, n)
        # Normalize ει/ι itacisms in proper names & common forms only lightly
        out.append(n)
    return out


_GR_TRANSLIT = {
    "α": "a", "β": "b", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "ē", "θ": "th",
    "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p",
    "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "u", "φ": "ph", "χ": "ch", "ψ": "ps", "ω": "ō",
}


def transliterate_greek(text: str) -> str:
    """Clean scholarly Latin transliteration of polytonic Greek."""
    if not text:
        return ""
    tokens = text.split()
    out_words: List[str] = []
    for tok in tokens:
        nfd = unicodedata.normalize("NFD", tok)
        rough = "\u0314" in nfd
        base = "".join(ch for ch in nfd if not unicodedata.combining(ch))
        low = base.lower()
        chars: List[str] = []
        if rough and low and low[0] in "αεηιουωρ":
            if low[0] != "ρ":
                chars.append("h")
        i = 0
        while i < len(low):
            ch = low[i]
            # Nasal gamma before γ, κ, χ, ξ
            if ch == "γ" and i + 1 < len(low) and low[i + 1] in "γκχξ":
                chars.append("n")
            elif ch == "υ" and (i == 0 or low[i - 1] not in "αεηο"):
                chars.append("y")
            elif ch == "ρ" and i == 0 and rough:
                chars.append("rh")
            elif ch in _GR_TRANSLIT:
                chars.append(_GR_TRANSLIT[ch])
            elif ch.isalnum() or ch in "-'":
                chars.append(ch)
            i += 1
        word = "".join(chars)
        if base and base[0].isupper() and word:
            word = word[0].upper() + word[1:]
        if word:
            out_words.append(word)
    return " ".join(out_words)
