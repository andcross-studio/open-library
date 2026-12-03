#!/usr/bin/env python3
"""Extract localized Bible book names (`title`, `short`, `abbr`) from verified open-licensed USFM zips.

    python3 -I pipelines/i18n/extract_book_names.py --world-dir "$OPEN_LIBRARY_WORLD_BIBLES_DIR" \\
        --en-dir "$OPEN_LIBRARY_BIBLES_DIR" --out data/scripture/book-names-i18n.json
    python3 -I pipelines/i18n/extract_book_names.py --check

Reads USFM `\\id`, `\\h`, `\\toc1`, `\\toc2`, `\\toc3` headers directly from verified PD / CC0 / CC BY /
CC BY-SA USFM zips (never committed to git) and writes `data/scripture/book-names-i18n.json`
in format `andcross-book-names-i18n/1`.

Consumable by both the content pipeline (`build_corpus.py`, `content_release.py`) and downstream UI clients.

Python 3.9+, standard library only. Deterministic output (UTF-8 NFC, stable key order).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import unicodedata
import zipfile
from typing import Any, Dict, List, Optional, Tuple

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / "data" / "scripture" / "book-names-i18n.json"
DEFAULT_WORLD_DIR = os.environ.get("OPEN_LIBRARY_WORLD_BIBLES_DIR")
DEFAULT_EN_DIR = os.environ.get("OPEN_LIBRARY_BIBLES_DIR")

FORMAT = "andcross-book-names-i18n/1"

# Canonical 66 books in reading order (matches pipelines/crossrefs/versification/hub_keys.py and canonical OSIS reading order).
CANONICAL_BOOKS: Tuple[str, ...] = (
    "Gen", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "Ruth", "1Sam", "2Sam",
    "1Kgs", "2Kgs", "1Chr", "2Chr", "Ezra", "Neh", "Esth", "Job", "Ps", "Prov",
    "Eccl", "Song", "Isa", "Jer", "Lam", "Ezek", "Dan", "Hos", "Joel", "Amos",
    "Obad", "Jonah", "Mic", "Nah", "Hab", "Zeph", "Hag", "Zech", "Mal",
    "Matt", "Mark", "Luke", "John", "Acts", "Rom", "1Cor", "2Cor", "Gal", "Eph",
    "Phil", "Col", "1Thess", "2Thess", "1Tim", "2Tim", "Titus", "Phlm", "Heb", "Jas",
    "1Pet", "2Pet", "1John", "2John", "3John", "Jude", "Rev",
)

# Deuterocanonical & Septuagint OSIS book codes (matches build_corpus.py and hub_points.py).
DEUTEROCANONICAL_BOOKS: Tuple[str, ...] = (
    "Tob", "Jdt", "AddEsth", "EsthGr", "Wis", "Sir", "Bar", "EpJer",
    "PrAzar", "Sus", "Bel", "DanGr", "1Macc", "2Macc", "1Esd", "PrMan",
    "2Esd", "AddPs", "3Macc", "4Macc",
)

ALL_OSIS_ORDER: Dict[str, int] = {
    b: i for i, b in enumerate(CANONICAL_BOOKS + DEUTEROCANONICAL_BOOKS)
}

USFM_TO_OSIS: Dict[str, str] = {
    "GEN": "Gen", "EXO": "Exod", "LEV": "Lev", "NUM": "Num", "DEU": "Deut",
    "JOS": "Josh", "JDG": "Judg", "RUT": "Ruth", "1SA": "1Sam", "2SA": "2Sam",
    "1KI": "1Kgs", "2KI": "2Kgs", "1CH": "1Chr", "2CH": "2Chr", "EZR": "Ezra",
    "NEH": "Neh", "EST": "Esth", "JOB": "Job", "PSA": "Ps", "PRO": "Prov",
    "ECC": "Eccl", "SNG": "Song", "ISA": "Isa", "JER": "Jer", "LAM": "Lam",
    "EZK": "Ezek", "DAN": "Dan", "HOS": "Hos", "JOL": "Joel", "AMO": "Amos",
    "OBA": "Obad", "JON": "Jonah", "MIC": "Mic", "NAM": "Nah", "HAB": "Hab",
    "ZEP": "Zeph", "HAG": "Hag", "ZEC": "Zech", "MAL": "Mal",
    "MAT": "Matt", "MRK": "Mark", "LUK": "Luke", "JHN": "John", "ACT": "Acts",
    "ROM": "Rom", "1CO": "1Cor", "2CO": "2Cor", "GAL": "Gal", "EPH": "Eph",
    "PHP": "Phil", "COL": "Col", "1TH": "1Thess", "2TH": "2Thess", "1TI": "1Tim",
    "2TI": "2Tim", "TIT": "Titus", "PHM": "Phlm", "HEB": "Heb", "JAS": "Jas",
    "1PE": "1Pet", "2PE": "2Pet", "1JN": "1John", "2JN": "2John", "3JN": "3John",
    "JUD": "Jude", "REV": "Rev",
    "TOB": "Tob", "JDT": "Jdt", "ESG": "EsthGr", "ADE": "AddEsth", "WIS": "Wis",
    "SIR": "Sir", "BAR": "Bar", "LJE": "EpJer", "S3Y": "PrAzar", "SUS": "Sus",
    "BEL": "Bel", "DAG": "DanGr", "1MA": "1Macc", "2MA": "2Macc", "1ES": "1Esd",
    "MAN": "PrMan", "2ES": "2Esd", "PS2": "AddPs", "3MA": "3Macc", "4MA": "4Macc",
}

# Standard canonical book names for the 2 Tier 1 languages whose verified open-licensed USFM
# zips are currently partial (Indonesian TSI lacks 18 OT books; Romanian Biblia Liberă is NT-only
# in Latin script because eBible's ron1924 is Moldovan Cyrillic). Book titles are factual proper
# nouns and are tagged explicitly under sources as "standard-canonical".
SUPPLEMENTAL_BOOKS: Dict[str, Dict[str, Tuple[str, str, str]]] = {
    "id": {
        "1Chr": ("1 Tawarikh", "1 Tawarikh", "1Taw"),
        "2Chr": ("2 Tawarikh", "2 Tawarikh", "2Taw"),
        "Job": ("Ayub", "Ayub", "Ayb"),
        "Ps": ("Mazmur", "Mazmur", "Mzm"),
        "Song": ("Kidung Agung", "Kidung Agung", "Kid"),
        "Jer": ("Yeremia", "Yeremia", "Yer"),
        "Lam": ("Ratapan", "Ratapan", "Rat"),
        "Ezek": ("Yehezkiel", "Yehezkiel", "Yeh"),
        "Dan": ("Daniel", "Daniel", "Dan"),
        "Hos": ("Hosea", "Hosea", "Hos"),
        "Joel": ("Yoel", "Yoel", "Yl"),
        "Amos": ("Amos", "Amos", "Am"),
        "Obad": ("Obaja", "Obaja", "Ob"),
        "Mic": ("Mikha", "Mikha", "Mi"),
        "Nah": ("Nahum", "Nahum", "Nah"),
        "Hab": ("Habakuk", "Habakuk", "Hab"),
        "Zeph": ("Zefanya", "Zefanya", "Zef"),
        "Hag": ("Hagai", "Hagai", "Hag"),
    },
    "ro": {
        "Gen": ("Geneza", "Geneza", "Gen"),
        "Exod": ("Exodul", "Exodul", "Exod"),
        "Lev": ("Leviticul", "Leviticul", "Lev"),
        "Num": ("Numeri", "Numeri", "Num"),
        "Deut": ("Deuteronomul", "Deuteronomul", "Deut"),
        "Josh": ("Iosua", "Iosua", "Ios"),
        "Judg": ("Judecători", "Judecători", "Jud"),
        "Ruth": ("Rut", "Rut", "Rut"),
        "1Sam": ("1 Samuel", "1 Samuel", "1Sam"),
        "2Sam": ("2 Samuel", "2 Samuel", "2Sam"),
        "1Kgs": ("1 Împărați", "1 Împărați", "1Împ"),
        "2Kgs": ("2 Împărați", "2 Împărați", "2Împ"),
        "1Chr": ("1 Cronici", "1 Cronici", "1Cron"),
        "2Chr": ("2 Cronici", "2 Cronici", "2Cron"),
        "Ezra": ("Ezra", "Ezra", "Ezra"),
        "Neh": ("Neemia", "Neemia", "Neem"),
        "Esth": ("Estera", "Estera", "Est"),
        "Job": ("Iov", "Iov", "Iov"),
        "Ps": ("Psalmii", "Psalmii", "Ps"),
        "Prov": ("Proverbele", "Proverbele", "Prov"),
        "Eccl": ("Eclesiastul", "Eclesiastul", "Ecl"),
        "Song": ("Cântarea Cântărilor", "Cântarea Cântărilor", "Cânt"),
        "Isa": ("Isaia", "Isaia", "Isa"),
        "Jer": ("Ieremia", "Ieremia", "Ier"),
        "Lam": ("Plângerile lui Ieremia", "Plângerile", "Plâng"),
        "Ezek": ("Ezechiel", "Ezechiel", "Ezec"),
        "Dan": ("Daniel", "Daniel", "Dan"),
        "Hos": ("Osea", "Osea", "Osea"),
        "Joel": ("Ioel", "Ioel", "Ioel"),
        "Amos": ("Amos", "Amos", "Amos"),
        "Obad": ("Obadia", "Obadia", "Obad"),
        "Jonah": ("Iona", "Iona", "Iona"),
        "Mic": ("Mica", "Mica", "Mica"),
        "Nah": ("Naum", "Naum", "Naum"),
        "Hab": ("Habacuc", "Habacuc", "Hab"),
        "Zeph": ("Țefania", "Țefania", "Țef"),
        "Hag": ("Hagai", "Hagai", "Hag"),
        "Zech": ("Zaharia", "Zaharia", "Zah"),
        "Mal": ("Maleahi", "Maleahi", "Mal"),
    },
}

# Language extraction plan: ordered by English baseline + Priority Tier 1 languages.
# Each source tuple: (id, license, zip_rel_path, role)
#   role = "primary": populates title/short/abbr for all books present
#   role = "abbr": fills missing abbr (or improves short/abbr when specified)
#   role = "deuterocanon": adds deuterocanonical books not present in primary
#   role = "deuterocanon+abbr": adds deuterocanonical books AND fills missing abbr
LANGUAGE_SPECS: List[Dict[str, Any]] = [
    {
        "lang": "en",
        "nativeName": "English",
        "englishName": "English",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("engbsb", "pd", "en:bsb/engbsb_usfm.zip", "primary"),
            ("eng-web", "pd", "en:web/eng-web_usfm.zip", "deuterocanon+abbr"),
            ("eng-kjv", "pd", "en:kjv/eng-kjv_usfm.zip", "deuterocanon"),
        ],
    },
    {
        "lang": "es",
        "nativeName": "Español",
        "englishName": "Spanish",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("spapddpt", "cc-by-4.0", "world:spapddpt_usfm.zip", "primary"),
            ("es-torres-amat-1884", "pd-cc0", "world:es-torres-amat-1884_usfm.zip", "deuterocanon"),
        ],
    },
    {
        "lang": "de",
        "nativeName": "Deutsch",
        "englishName": "German",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("deu1912", "pd", "world:deu1912_usfm.zip", "primary"),
            ("de-allioli-1839", "pd-cc0", "world:de-allioli-1839_usfm.zip", "deuterocanon"),
        ],
    },
    {
        "lang": "fr",
        "nativeName": "Français",
        "englishName": "French",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("fraLSG", "pd", "world:fraLSG_usfm.zip", "primary"),
            ("francl", "cc-by-sa-4.0", "world:francl_usfm.zip", "deuterocanon+abbr"),
        ],
    },
    {
        "lang": "pt",
        "nativeName": "Português",
        "englishName": "Portuguese",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("poronbv", "cc-by-sa-4.0", "world:poronbv_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "zh-Hans",
        "nativeName": "简体中文",
        "englishName": "Chinese (Simplified)",
        "dir": "ltr",
        "script": "Hans",
        "sources": [
            ("cmn-cu89s", "pd", "world:cmn-cu89s_usfm.zip", "primary"),
            ("cmncbs", "cc-by-sa-4.0", "world:cmncbs_usfm.zip", "abbr"),
        ],
    },
    {
        "lang": "zh-Hant",
        "nativeName": "繁體中文",
        "englishName": "Chinese (Traditional)",
        "dir": "ltr",
        "script": "Hant",
        "sources": [
            ("cmn-cu89t", "pd", "world:cmn-cu89t_usfm.zip", "primary"),
            ("cmncbt", "cc-by-sa-4.0", "world:cmncbt_usfm.zip", "abbr"),
        ],
    },
    {
        "lang": "ko",
        "nativeName": "한국어",
        "englishName": "Korean",
        "dir": "ltr",
        "script": "Hang",
        "sources": [
            ("kor", "pd-ebible-audit-caveat", "world:kor_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "ja",
        "nativeName": "日本語",
        "englishName": "Japanese",
        "dir": "ltr",
        "script": "Jpan",
        "sources": [
            ("jpnm", "pd", "world:jpnm_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "ar",
        "nativeName": "العربية",
        "englishName": "Arabic",
        "dir": "rtl",
        "script": "Arab",
        "sources": [
            ("arb-vd", "pd", "world:arb-vd_usfm.zip", "primary"),
            ("arbnav", "cc-by-sa-4.0", "world:arbnav_usfm.zip", "short+abbr"),
        ],
    },
    {
        "lang": "ru",
        "nativeName": "Русский",
        "englishName": "Russian",
        "dir": "ltr",
        "script": "Cyrl",
        "sources": [
            ("russyn", "pd", "world:russyn_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "it",
        "nativeName": "Italiano",
        "englishName": "Italian",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("ita1927", "pd", "world:ita1927_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "nl",
        "nativeName": "Nederlands",
        "englishName": "Dutch",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("nld", "pd", "world:nld_usfm.zip", "primary"),
            ("nld1939", "pd", "world:nld1939_usfm.zip", "deuterocanon"),
        ],
    },
    {
        "lang": "id",
        "nativeName": "Bahasa Indonesia",
        "englishName": "Indonesian",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("ind", "cc-by-sa-4.0", "world:ind_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "sw",
        "nativeName": "Kiswahili",
        "englishName": "Swahili",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("swhonen", "cc-by-sa-4.0", "world:swhonen_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "tl",
        "nativeName": "Tagalog",
        "englishName": "Tagalog",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("tglulb", "cc-by-sa-4.0", "world:tglulb_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "vi",
        "nativeName": "Tiếng Việt",
        "englishName": "Vietnamese",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("vie1934", "pd", "world:vie1934_usfm.zip", "primary"),
            ("vieovcb", "cc-by-sa-4.0", "world:vieovcb_usfm.zip", "short+abbr"),
        ],
    },
    {
        "lang": "hi",
        "nativeName": "हिन्दी",
        "englishName": "Hindi",
        "dir": "ltr",
        "script": "Deva",
        "sources": [
            ("hin2017", "cc-by-sa-4.0", "world:hin2017_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "pl",
        "nativeName": "Polski",
        "englishName": "Polish",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("pl-wujek-1911", "pd-cc0", "world:pl-wujek-1911_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "uk",
        "nativeName": "Українська",
        "englishName": "Ukrainian",
        "dir": "ltr",
        "script": "Cyrl",
        "sources": [
            ("ukr1871", "pd", "world:ukr1871_usfm.zip", "primary"),
        ],
    },
    {
        "lang": "ro",
        "nativeName": "Română",
        "englishName": "Romanian",
        "dir": "ltr",
        "script": "Latn",
        "sources": [
            ("ronbl", "pd", "world:ronbl_usfm.zip", "primary"),
        ],
    },
]

_TAG_RE = {
    tag: re.compile(rf"^\\{tag}\s+(.+)$", re.M)
    for tag in ("h", "toc1", "toc2", "toc3", "mt1", "mt")
}
_ID_RE = re.compile(r"^\\id\s+([A-Z0-9]{3})", re.M)
_CHAP_RE = re.compile(r"^\\c\s+(\d+)", re.M)


def clean_header(text: str) -> str:
    """Normalize a USFM header value to clean UTF-8 NFC with collapsed whitespace."""
    s = unicodedata.normalize("NFC", text)
    # Strip any inline USFM footnote or character markers that occasionally appear in headers.
    s = re.sub(r"\\f\s.*?\\f\*", "", s)
    s = re.sub(r"\\\+?[a-z]+[0-9]?\*?", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_abbr(abbr: str, lang: str) -> str:
    """Clean USFM toc3 abbreviations (e.g. Tagalog ULB's lowercase 'gen'/'1sa' -> 'Gen'/'1Sa')."""
    s = clean_header(abbr)
    if lang == "tl" and s.isascii() and s.islower():
        # Preserve leading digit if present ('1sa' -> '1Sa', 'gen' -> 'Gen').
        m = re.match(r"^(\d+)(.+)$", s)
        if m:
            return m.group(1) + m.group(2).capitalize()
        return s.capitalize()
    return s


def read_usfm_headers(zip_path: pathlib.Path, source_id: str) -> Dict[str, Dict[str, str]]:
    """Read {osis_code: {'h': ..., 'toc1': ..., 'toc2': ..., 'toc3': ..., '_code': USFM3}} from a USFM zip."""
    out: Dict[str, Dict[str, str]] = {}
    with zipfile.ZipFile(zip_path) as zf:
        for name in sorted(zf.namelist()):
            low = name.lower()
            if not low.endswith((".usfm", ".sfm")):
                continue
            if os.path.basename(name).startswith("00-"):
                continue
            raw = zf.read(name).decode("utf-8-sig", errors="replace")
            m = _ID_RE.search(raw)
            if not m:
                continue
            code = m.group(1)
            if code in ("FRT", "BAK", "INT", "GLO", "XXA", "XXB", "XXC"):
                continue
            # Distinguish KJV-style Rest of Esther (ch. 10-16 -> AddEsth) from full Greek Esther (ch. 1-16 -> EsthGr).
            if code == "ESG":
                first_ch = _CHAP_RE.search(raw)
                osis = "AddEsth" if (first_ch and int(first_ch.group(1)) >= 10) else "EsthGr"
            else:
                osis = USFM_TO_OSIS.get(code)
            if osis is None:
                continue
            hdrs: Dict[str, str] = {"_code": code}
            for tag, rx in _TAG_RE.items():
                tm = rx.search(raw)
                if tm:
                    val = clean_header(tm.group(1))
                    if val:
                        hdrs[tag] = val
            if len(hdrs) == 1:
                continue
            out[osis] = hdrs
            # Catholic Vulgate USFM zips (e.g. Emendatio pl-wujek-1911) store Esther in ESG and Daniel in DAG
            # without separate EST/DAN files; mirror their native book name onto canonical Esth/Dan as well.
            if code == "ESG" and osis == "EsthGr" and "Esth" not in out:
                out.setdefault("_vul_esth", hdrs)
            if code == "DAG" and "Dan" not in out:
                out.setdefault("_vul_dan", hdrs)

    if "Esth" not in out and "_vul_esth" in out:
        out["Esth"] = out["_vul_esth"]
    if "Dan" not in out and "_vul_dan" in out:
        out["Dan"] = out["_vul_dan"]
    out.pop("_vul_esth", None)
    out.pop("_vul_dan", None)
    return out


def is_raw_usfm_code(val: str, usfm_code: str, lang: str) -> bool:
    """True when a non-English USFM file puts the untranslated English 3-letter USFM code in \\toc3
    (e.g. nld 'REV' for Openbaring, tglulb 'jdg' for Mga Hukom)."""
    return lang != "en" and bool(usfm_code) and val.upper() == usfm_code.upper()


def entry_from_headers(hdrs: Dict[str, str], lang: str) -> Dict[str, str]:
    """Convert raw USFM headers to canonical {title, short, abbr}."""
    h = hdrs.get("h", "")
    toc1 = hdrs.get("toc1", "")
    toc2 = hdrs.get("toc2", "")
    toc3 = hdrs.get("toc3", "")
    code = hdrs.get("_code", "")
    # Prefer proper-case toc1 over ALL-CAPS \h (e.g., fraLSG 'GENÈSE', ukr1871 'ПЕРВА КНИГА МОЙСЕЯ').
    title = toc1 or h or toc2 or hdrs.get("mt1", "") or hdrs.get("mt", "")
    short = toc2 or (h if not (h.isupper() and toc1) else toc1) or title
    if toc3 and not is_raw_usfm_code(toc3, code, lang):
        abbr = normalize_abbr(toc3, lang)
    else:
        abbr = short
    return {"title": title, "short": short, "abbr": abbr}


def resolve_zip(spec_path: str, world_dir: pathlib.Path, en_dir: pathlib.Path) -> pathlib.Path:
    kind, rel = spec_path.split(":", 1)
    if kind == "en":
        return en_dir / rel
    if kind == "world":
        return world_dir / rel
    raise ValueError(f"Unknown zip path prefix: {spec_path}")


def extract_all(world_dir: pathlib.Path, en_dir: pathlib.Path) -> Dict[str, Any]:
    languages: Dict[str, Any] = {}
    for spec in LANGUAGE_SPECS:
        lang = spec["lang"]
        books: Dict[str, Dict[str, str]] = {}
        has_explicit_abbr: Dict[str, bool] = {}
        source_records: List[Dict[str, Any]] = []

        for src_id, lic, zip_spec, role in spec["sources"]:
            zpath = resolve_zip(zip_spec, world_dir, en_dir)
            if not zpath.is_file():
                raise FileNotFoundError(f"{lang}: missing USFM zip {zpath} (source {src_id})")
            hdr_map = read_usfm_headers(zpath, src_id)
            used = 0
            for osis, hdrs in hdr_map.items():
                code = hdrs.get("_code", "")
                valid_toc3 = bool(hdrs.get("toc3")) and not is_raw_usfm_code(hdrs["toc3"], code, lang)
                if role == "primary":
                    books[osis] = entry_from_headers(hdrs, lang)
                    has_explicit_abbr[osis] = valid_toc3
                    used += 1
                elif role == "abbr":
                    if osis in books and valid_toc3 and not has_explicit_abbr.get(osis):
                        books[osis]["abbr"] = normalize_abbr(hdrs["toc3"], lang)
                        has_explicit_abbr[osis] = True
                        used += 1
                elif role == "short+abbr":
                    if osis in books:
                        if hdrs.get("toc2"):
                            books[osis]["short"] = hdrs["toc2"]
                        if valid_toc3:
                            books[osis]["abbr"] = normalize_abbr(hdrs["toc3"], lang)
                            has_explicit_abbr[osis] = True
                        used += 1
                elif role == "deuterocanon":
                    if osis not in books:
                        books[osis] = entry_from_headers(hdrs, lang)
                        has_explicit_abbr[osis] = valid_toc3
                        used += 1
                elif role == "deuterocanon+abbr":
                    if osis not in books:
                        books[osis] = entry_from_headers(hdrs, lang)
                        has_explicit_abbr[osis] = valid_toc3
                        used += 1
                    elif valid_toc3 and not has_explicit_abbr.get(osis):
                        books[osis]["abbr"] = normalize_abbr(hdrs["toc3"], lang)
                        has_explicit_abbr[osis] = True
                        used += 1
            source_records.append({
                "id": src_id,
                "license": lic,
                "role": role,
                "booksUsed": used,
            })

        # Fill supplemental canonical names only for languages with partial open USFM sources (id, ro).
        if lang in SUPPLEMENTAL_BOOKS:
            supp_used = 0
            for osis, (title, short, abbr) in SUPPLEMENTAL_BOOKS[lang].items():
                if osis not in books:
                    books[osis] = {
                        "title": unicodedata.normalize("NFC", title),
                        "short": unicodedata.normalize("NFC", short),
                        "abbr": unicodedata.normalize("NFC", abbr),
                    }
                    supp_used += 1
            if supp_used:
                source_records.append({
                    "id": "standard-canonical",
                    "license": "factual-proper-nouns",
                    "role": "canonical-ot-completion",
                    "booksUsed": supp_used,
                })

        # Sort books deterministically in canonical + deuterocanonical order.
        ordered_books = {
            b: books[b] for b in sorted(books, key=lambda x: ALL_OSIS_ORDER.get(x, 999))
        }
        languages[lang] = {
            "nativeName": spec["nativeName"],
            "englishName": spec["englishName"],
            "dir": spec["dir"],
            "script": spec["script"],
            "sources": source_records,
            "books": ordered_books,
        }

    return {
        "format": FORMAT,
        "description": (
            "Localized Bible book names (title, short, abbr) keyed by BCP-47 language tag and OSIS book code, "
            "extracted from verified open-licensed USFM headers by pipelines/i18n/extract_book_names.py. "
            "Consumable directly by the content pipeline and iOS (Localizable.xcstrings, book picker, "
            "BibleBooks, and cross-reference formatter)."
        ),
        "canonicalBooks": list(CANONICAL_BOOKS),
        "deuterocanonicalBooks": list(DEUTEROCANONICAL_BOOKS),
        "languages": languages,
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--world-dir", type=pathlib.Path,
                    default=pathlib.Path(DEFAULT_WORLD_DIR) if DEFAULT_WORLD_DIR else None,
                    help="Directory containing verified world Bible *_usfm.zip caches (env OPEN_LIBRARY_WORLD_BIBLES_DIR)")
    ap.add_argument("--en-dir", type=pathlib.Path,
                    default=pathlib.Path(DEFAULT_EN_DIR) if DEFAULT_EN_DIR else None,
                    help="Directory containing English baseline USFM zips (env OPEN_LIBRARY_BIBLES_DIR)")
    ap.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT,
                    help="Output JSON path (default: data/scripture/book-names-i18n.json)")
    ap.add_argument("--check", action="store_true",
                    help="Verify existing output matches freshly extracted data without writing")
    args = ap.parse_args(argv)

    if args.world_dir is None or args.en_dir is None:
        ap.error("--world-dir (or OPEN_LIBRARY_WORLD_BIBLES_DIR) and --en-dir (or OPEN_LIBRARY_BIBLES_DIR) are required")

    data = extract_all(args.world_dir, args.en_dir)
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"

    if args.check:
        if not args.out.is_file():
            print(f"MISSING: {args.out}", file=sys.stderr)
            return 1
        existing = args.out.read_text(encoding="utf-8")
        if existing != rendered:
            print(f"DRIFT: {args.out} differs from freshly extracted output", file=sys.stderr)
            return 1
        print(f"ok: {args.out} matches extracted data ({len(data['languages'])} languages)")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".json.tmp")
    tmp.write_text(rendered, encoding="utf-8")
    os.replace(tmp, args.out)
    for lang, info in data["languages"].items():
        n = len(info["books"])
        dc = sum(1 for b in info["books"] if b in DEUTEROCANONICAL_BOOKS)
        print(f"  {lang:8s} ({info['dir']}, {info['script']:4s}): {n:2d} books ({dc:2d} deuterocanon)")
    print(f"wrote {args.out} ({len(rendered):,} bytes, {len(data['languages'])} languages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
