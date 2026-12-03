#!/usr/bin/env python3
"""Ingest Wave 1 World-Language Bibles (16 clean languages, 22 full Bibles) from verified USFM zips.

    python3 -I cc0/pipelines/world-bibles/ingest_world_bibles.py \\
        --usfm-dir "$ANDCROSS_WORLD_BIBLES_DIR/usfm" \\
        --tvtms "$ANDCROSS_TVTMS" \\
        --out "$ANDCROSS_WORLD_BIBLES_OUT"

Produces outside git:
  <out>/jsonl/bible_<id>.points.jsonl                   per-Bible release points (bible:<id>)
  <out>/world-bibles-wave1.points.jsonl.gz              combined file-collection points (world_bibles)
  <out>/versification/versification_hub-<id>.points.jsonl
  <out>/world-bibles-wave1.versification.points.jsonl.gz
  <out>/packs/bible.<id>/item.sqlite                    standalone per-Bible SQLite pack
  <out>/packs/bible.<id>/item.sqlite.xz                 xz-compressed pack (preset 6, CRC64)
  <out>/packs/bible.<id>/descriptor.json                andcross-files/1 pack descriptor
  <out>/wave1-report.json                               full audit & verification report

Strict compliance gates (docs/data/world-bibles-catalog.md):
  - Strictly the 16 approved clean Tier 1 languages (ZERO held ko/ja/id/ro).
  - Strictly pd / cc0 / cc-by / cc-by-sa licenses (ZERO NC / ND / GPL / GFDL / ARR).
  - CC BY-SA 4.0 Bibles stay strictly isolated per standalone on-demand pack.
  - Preserves canonical book order, chapter/verse numbers, UTF-8 NFC, RTL cleanliness,
    universal verse-hub alignment (versification:hub-<id>), and poetic formatting (lines table).

Python 3.9+, standard library only. Deterministic output.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import gzip
import hashlib
import io
import json
import lzma
import os
import pathlib
import platform
import re
import sqlite3
import sys
import unicodedata
import uuid
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]

# Sibling pipeline modules (standard library only; -I omits script dirs from sys.path)
_VERS_DIR = REPO / "pipelines" / "crossrefs" / "versification"
for _d in (HERE, _VERS_DIR):
    _s = str(_d)
    if _s not in sys.path:
        sys.path.insert(0, _s)

import hub_points as hp  # noqa: E402
import project_poetry as poetry  # noqa: E402
import tvtms as T  # noqa: E402
import usfm_support as bc  # noqa: E402

# ------------------------------------------------------------------------------------------------- constants & gates

FORMAT_REPORT = "andcross-world-bibles-wave1-report/1"
PACK_FORMAT = "andcross-files/1"
NORMALISATION_VERSION = bc.NORMALISATION_VERSION
NAMESPACE = bc.NAMESPACE
POINT_NS = uuid.uuid5(NAMESPACE, "andcross_pack")
JS_WS = bc.JS_WS
PART_BYTES = 24 * 1024 * 1024
XZ_PRESET = 6
CHUNK = 1024 * 1024

# Strict Wave 1 governance gates (docs/data/world-bibles-catalog.md)
CLEAN_WAVE1_LANGUAGES: frozenset[str] = frozenset({
    "es", "de", "fr", "pt", "zh-Hans", "zh-Hant", "ar", "ru",
    "it", "nl", "sw", "tl", "vi", "hi", "pl", "uk",
})
HELD_LANGUAGES: frozenset[str] = frozenset({"ko", "ja", "id", "ro"})
ALLOWED_LICENSES: frozenset[str] = frozenset({"pd", "cc0", "cc-by", "cc-by-sa"})
RTL_LANGUAGES: frozenset[str] = frozenset({"ar", "fa", "ur", "he"})
CJK_SCRIPTS: frozenset[str] = frozenset({"Hans", "Hant", "Jpan"})

# Forbidden BiDi override / isolate controls that corrupt rendering; stripped during normalization.
# Legitimate ZWNJ (U+200C), ZWJ (U+200D), and combining diacritics/tashkeel are preserved.
FORBIDDEN_BIDI_RE = re.compile("[\u202a-\u202e\u2066-\u2069\ufeff\x00]")

# Canonical biblical book order (Catholic traditional slots for DC so 66-book and 73-book canons
# both read in exact canonical order; EsthGr takes Esth's slot when Esth is absent, DanGr takes Dan's).
CANONICAL_ORDER: Tuple[str, ...] = (
    "Gen", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "Ruth",
    "1Sam", "2Sam", "1Kgs", "2Kgs", "1Chr", "2Chr", "Ezra", "Neh",
    "Tob", "Jdt", "Esth", "EsthGr", "AddEsth",
    "Job", "Ps", "AddPs", "Prov", "Eccl", "Song", "Wis", "Sir",
    "Isa", "Jer", "Lam", "Bar", "EpJer", "Ezek", "Dan", "DanGr", "PrAzar", "Sus", "Bel",
    "Hos", "Joel", "Amos", "Obad", "Jonah", "Mic", "Nah", "Hab", "Zeph", "Hag", "Zech", "Mal",
    "1Macc", "2Macc", "3Macc", "4Macc", "1Esd", "PrMan", "2Esd",
    "Matt", "Mark", "Luke", "John", "Acts",
    "Rom", "1Cor", "2Cor", "Gal", "Eph", "Phil", "Col",
    "1Thess", "2Thess", "1Tim", "2Tim", "Titus", "Phlm",
    "Heb", "Jas", "1Pet", "2Pet", "1John", "2John", "3John", "Jude", "Rev",
)
CANONICAL_RANK: Dict[str, int] = {b: i for i, b in enumerate(CANONICAL_ORDER)}

OT_CANONICAL: frozenset[str] = frozenset(bc.OT_BOOKS)
NT_CANONICAL: frozenset[str] = frozenset(hp.NT)
EXTRA_OSIS: Dict[str, str] = {"PS2": "AddPs", "3MA": "3Macc", "4MA": "4Macc", "DAG": "DanGr", "LJE": "EpJer"}

# Script verification regexes (verify that each Bible's text genuinely carries its declared script)
SCRIPT_CHAR_RE: Dict[str, re.Pattern[str]] = {
    "Arab": re.compile(r"[\u0600-\u06FF]"),
    "Hebr": re.compile(r"[\u0590-\u05FF]"),
    "Cyrl": re.compile(r"[\u0400-\u04FF]"),
    "Hans": re.compile(r"[\u4E00-\u9FFF]"),
    "Hant": re.compile(r"[\u4E00-\u9FFF]"),
    "Deva": re.compile(r"[\u0900-\u097F]"),
    "Latn": re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]"),
}

# Verified Wave 1 Catalog — strictly the 16 clean Tier 1 languages, 22 full Bibles
# (15 primary 66-book + 5 Catholic 73-book Deuterocanon incl. Polish primary + 2 modern CC BY 4.0).
# Every SHA-256 and license statement matches docs/data/world-bibles-catalog.md.
WAVE1_BIBLES: Tuple[Dict[str, Any], ...] = (
    {
        "id": "es-rv1909",
        "language": "es",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "RVR1909",
        "title": "Spanish Reina-Valera 1909",
        "native_title": "Santa Biblia — Reina-Valera 1909",
        "year": 1909,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "spaRV1909_usfm.zip",
        "sha256": "56937c2be9ad278aed91370d6a15a98fe976f275d0cbaa6e26910291d949c7a5",
        "upstream_url": "https://ebible.org/Scriptures/spaRV1909_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=spaRV1909",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "The Holy Bible in Spanish, Reina-Valera translation of 1909. Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "es-pddpt",
        "language": "es",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "PDDPT",
        "title": "Spanish Palabra de Dios para ti",
        "native_title": "Palabra de Dios para ti",
        "year": 2020,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "spapddpt_usfm.zip",
        "sha256": "e0d556bb087b16b039a7b7bded086ec3ab95a7bff5eb18b89751f2e8f8785e1b",
        "upstream_url": "https://ebible.org/Scriptures/spapddpt_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=spapddpt",
        "license_id": "world-bible-es-pddpt-cc-by",
        "license_kind": "cc-by",
        "license_spdx": "CC-BY-4.0",
        "license_statement": "Palabra de Dios para ti, copyright © 2020 Asociación Bíblica Latinoamericana, CC BY 4.0.",
        "attribution": "Palabra de Dios para ti, © 2020 Asociación Bíblica Latinoamericana, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "es-torres1884",
        "language": "es",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "TA1884",
        "title": "Spanish Torres Amat 1884",
        "native_title": "La Sagrada Biblia — Torres Amat (1884)",
        "year": 1884,
        "tradition": "Catholic",
        "versification": "vul",
        "expected_books": 73,
        "deuterocanon": True,
        "zip_name": "es-torres-amat-1884_usfm.zip",
        "sha256": "28413518af5cf19dd60d823b8007bdb40cc84f6a08c0d6838b3d2bb9cf3e7f4d",
        "upstream_url": "https://emendatio.reverdin.eu/scarica/es-torres-amat-1884.usfm.zip",
        "source_page": "https://emendatio.reverdin.eu/en/licenza/",
        "license_id": "world-bible-emendatio-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain / CC0-1.0",
        "license_statement": "La Sagrada Biblia, tr. Félix Torres Amat (1884), Public Domain; Emendatio digital edition dedicated under CC0 1.0 Universal.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "de-luther1912",
        "language": "de",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "LUT1912",
        "title": "German Lutherbibel 1912",
        "native_title": "Lutherbibel 1912",
        "year": 1912,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "deu1912_usfm.zip",
        "sha256": "76fb83f108dd9029e2ec63c582b5a7e2acc46736d7b1659f802dff27f5563af7",
        "upstream_url": "https://ebible.org/Scriptures/deu1912_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=deu1912",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "The Holy Bible in German, Luther 1912. Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "de-schlachter1951",
        "language": "de",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "SCH1951",
        "title": "German Schlachter-Bibel 1951",
        "native_title": "Die Schlachter-Bibel 1951",
        "year": 1951,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "deu1951_usfm.zip",
        "sha256": "c61ecc937a33fb8d9946ba49169bcb6648d4774a4b8a639ba1daac86c7614076",
        "upstream_url": "https://ebible.org/Scriptures/deu1951_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=deu1951",
        "license_id": "world-bible-de-schlachter1951-cc-by",
        "license_kind": "cc-by",
        "license_spdx": "CC-BY-4.0",
        "license_statement": "Die Schlachter-Bibel 1951, copyright © 1951 Genfer Bibelgesellschaft, CC BY 4.0.",
        "attribution": "Die Schlachter-Bibel 1951, © 1951 Genfer Bibelgesellschaft, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "de-allioli1839",
        "language": "de",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "ALL1839",
        "title": "German Allioli 1839",
        "native_title": "Die Heilige Schrift — Allioli (1839)",
        "year": 1839,
        "tradition": "Catholic",
        "versification": "vul",
        "expected_books": 73,
        "deuterocanon": True,
        "zip_name": "de-allioli-1839_usfm.zip",
        "sha256": "d47502977446c9ac230b6b8fb57754da23e64910bc458fc7011a1a054046781d",
        "upstream_url": "https://emendatio.reverdin.eu/scarica/de-allioli-1839.usfm.zip",
        "source_page": "https://emendatio.reverdin.eu/en/licenza/",
        "license_id": "world-bible-emendatio-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain / CC0-1.0",
        "license_statement": "Die Heilige Schrift, tr. Joseph Franz von Allioli (1839), Public Domain; Emendatio digital edition dedicated under CC0 1.0 Universal.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "fr-lsg1910",
        "language": "fr",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "LSG",
        "title": "French Louis Segond 1910",
        "native_title": "La Sainte Bible — Louis Segond 1910",
        "year": 1910,
        "tradition": "Protestant",
        "versification": "segond",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "fraLSG_usfm.zip",
        "sha256": "64c4fe2a84d92f958deb0d1add4247d126a21c8a51e5b3058338f661a42d4900",
        "upstream_url": "https://ebible.org/Scriptures/fraLSG_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=fraLSG",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "The Holy Bible in French, Louis Segond version of 1910. Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "fr-ncl",
        "language": "fr",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "NCL",
        "title": "French Sainte Bible néo-Crampon Libre",
        "native_title": "Sainte Bible néo-Crampon Libre",
        "year": 2022,
        "tradition": "Catholic",
        "versification": "org",
        "expected_books": 73,
        "deuterocanon": True,
        "zip_name": "francl_usfm.zip",
        "sha256": "bb0a849f3db97352d990462ab0984162d0f5b790f2dd5250eb444b233d476d49",
        "upstream_url": "https://ebible.org/Scriptures/francl_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=francl",
        "license_id": "world-bible-fr-ncl-cc-by-sa",
        "license_kind": "cc-by-sa",
        "license_spdx": "CC-BY-SA-4.0",
        "license_statement": "Sainte Bible néo-Crampon Libre, copyright © 2022 Fraternité de Tibériade, CC BY-SA 4.0.",
        "attribution": "Sainte Bible néo-Crampon Libre, © 2022 Fraternité de Tibériade, CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "pt-onbv",
        "language": "pt",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "ONBV",
        "title": "Portuguese Open Nova Bíblia Viva",
        "native_title": "Biblica® Open Nova Bíblia Viva",
        "year": 2010,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "poronbv_usfm.zip",
        "sha256": "7737bf255a0c79d0d802e28d032672e81d275fbddae23da054341ed5e153b79c",
        "upstream_url": "https://ebible.org/Scriptures/poronbv_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=poronbv",
        "license_id": "world-bible-biblica-cc-by-sa",
        "license_kind": "cc-by-sa",
        "license_spdx": "CC-BY-SA-4.0",
        "license_statement": "Biblica® Open Nova Bíblia Viva™, Copyright © 2007, 2010 by Biblica, Inc., CC BY-SA 4.0.",
        "attribution": "Biblica® Open Nova Bíblia Viva™, © 2007, 2010 Biblica, Inc., CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "zh-hans-cuv",
        "language": "zh-Hans",
        "script": "Hans",
        "direction": "ltr",
        "abbreviation": "CUVS",
        "title": "Chinese Union Version (Simplified)",
        "native_title": "新标点和合本",
        "year": 1919,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "cmn-cu89s_usfm.zip",
        "sha256": "28a26d8503e9622d96260557eb77e4751de57f542098e4c2df0b20e5a96fd92f",
        "upstream_url": "https://ebible.org/Scriptures/cmn-cu89s_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=cmn-cu89s",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "Chinese Union Version 1919 (Simplified, 新标点和合本). Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "zh-hant-cuv",
        "language": "zh-Hant",
        "script": "Hant",
        "direction": "ltr",
        "abbreviation": "CUVT",
        "title": "Chinese Union Version (Traditional)",
        "native_title": "新標點和合本",
        "year": 1919,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "cmn-cu89t_usfm.zip",
        "sha256": "ccf6cc2c33dffb51bb524a0ef26b9d1c57ed7cdca522ef2994a11cfc7888e045",
        "upstream_url": "https://ebible.org/Scriptures/cmn-cu89t_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=cmn-cu89t",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "Chinese Union Version 1919 (Traditional, 新標點和合本). Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "ar-vd",
        "language": "ar",
        "script": "Arab",
        "direction": "rtl",
        "abbreviation": "SVD",
        "title": "Arabic Smith–Van Dyck Bible",
        "native_title": "الكتاب المقدس باللغة العربية، فان دايك",
        "year": 1865,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "arb-vd_usfm.zip",
        "sha256": "fd420ac7b224d42be23997fef298c2193d12788d95d2db7103904184cdda766a",
        "upstream_url": "https://ebible.org/Scriptures/arb-vd_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=arb-vd",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "Arabic Smith–Van Dyck translation of the Holy Bible (1865). Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "ru-synodal",
        "language": "ru",
        "script": "Cyrl",
        "direction": "ltr",
        "abbreviation": "SYNOD",
        "title": "Russian Synodal Translation",
        "native_title": "Синодальный перевод",
        "year": 1876,
        "tradition": "Orthodox",
        "versification": "rso",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "russyn_usfm.zip",
        "sha256": "9af20fe73fff9370acc8fd03cc0ffa718e1cf107d83fc401d41dcadc6c4e4a88",
        "upstream_url": "https://ebible.org/Scriptures/russyn_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=russyn",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "Synodal Translation of the Holy Bible in Russian (1876). Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "it-riveduta1927",
        "language": "it",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "RIV1927",
        "title": "Italian Riveduta 1927",
        "native_title": "La Sacra Bibbia Riveduta (1927)",
        "year": 1927,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "ita1927_usfm.zip",
        "sha256": "437eebe0f1b7a1bca857a36df76b8f473f0093a45b6ec42af78a889b202768f5",
        "upstream_url": "https://ebible.org/Scriptures/ita1927_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=ita1927",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "The Holy Bible in Italian, Riveduta 1927 (Giovanni Luzzi, d. 1948). Public Domain worldwide.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "nl-sv1917",
        "language": "nl",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "SV1917",
        "title": "Dutch Statenvertaling 1917",
        "native_title": "De Heilige Schrift 1917 (Statenvertaling)",
        "year": 1917,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "nld_usfm.zip",
        "sha256": "7c76b55b640789304a7ff0a505236f69e715fa7fca4ebcf8dd237ee6c16cf58c",
        "upstream_url": "https://ebible.org/Scriptures/nld_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=nld",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "De Heilige Schrift 1917 (Statenvertaling, 1637/1917). Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "nl-canisius1939",
        "language": "nl",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "PC1939",
        "title": "Dutch Petrus Canisiusvertaling 1939",
        "native_title": "Petrus Canisiusvertaling (1939)",
        "year": 1939,
        "tradition": "Catholic",
        "versification": "eng",
        "expected_books": 73,
        "deuterocanon": True,
        "zip_name": "nld1939_usfm.zip",
        "sha256": "5a811477f5df00f473781b3bcc26c69a9e0842c7350f506b90e8be540db33c1c",
        "upstream_url": "https://ebible.org/Scriptures/nld1939_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=nld1939",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "Petrus Canisiusvertaling 1939, cleared with Het Spectrum, KVO, and KBS as Public Domain.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "sw-neno",
        "language": "sw",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "NENO",
        "title": "Swahili Open Kiswahili Contemporary Version (Neno)",
        "native_title": "Biblica® Toleo Wazi Neno: Bibilia Takatifu",
        "year": 2015,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "swhonen_usfm.zip",
        "sha256": "9ad97f89077ba8a07c94b907c70f2b1980a00a1f43f411752bb57d106c9fc0c6",
        "upstream_url": "https://ebible.org/Scriptures/swhonen_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=swhonen",
        "license_id": "world-bible-biblica-cc-by-sa",
        "license_kind": "cc-by-sa",
        "license_spdx": "CC-BY-SA-4.0",
        "license_statement": "Biblica® Open Kiswahili Contemporary Version (Neno), Copyright © 1984, 1989, 2009, 2015 Biblica, Inc., CC BY-SA 4.0.",
        "attribution": "Biblica® Open Kiswahili Contemporary Version (Neno), © 1984, 1989, 2009, 2015 Biblica, Inc., CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "tl-ulb",
        "language": "tl",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "TGLULB",
        "title": "Tagalog Unlocked Literal Bible",
        "native_title": "Banal na Bibliya — Tagalog ULB",
        "year": 2018,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "tglulb_usfm.zip",
        "sha256": "05094b8218a03b5046158f6f5454838a837315400ae6dd340aec0de76c6e18b9",
        "upstream_url": "https://ebible.org/Scriptures/tglulb_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=tglulb",
        "license_id": "world-bible-door43-cc-by-sa",
        "license_kind": "cc-by-sa",
        "license_spdx": "CC-BY-SA-4.0",
        "license_statement": "Tagalog Unlocked Literal Bible, copyright © 2018 Door43 World Missions Community, CC BY-SA 4.0.",
        "attribution": "Tagalog Unlocked Literal Bible, © 2018 Door43 World Missions Community, CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "vi-cadman1934",
        "language": "vi",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "VI1934",
        "title": "Vietnamese Traditional Bible (Cadman 1925/1934)",
        "native_title": "Kinh Thánh (Bản Truyền Thống 1925)",
        "year": 1925,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "vie1934_usfm.zip",
        "sha256": "c4f34e28d0612776a53272f0ef735b9b0d3b7d47f584cfd2fbcb9cdd8386908b",
        "upstream_url": "https://ebible.org/Scriptures/vie1934_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=vie1934",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "Vietnamese Bible translated by William Cadman (d. 1948; NT 1923, OT 1925). Public Domain worldwide.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "hi-ocv",
        "language": "hi",
        "script": "Deva",
        "direction": "ltr",
        "abbreviation": "OHCV",
        "title": "Hindi Open Contemporary Version",
        "native_title": "Biblica® हिंदी समकालीन संस्करण",
        "year": 2019,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "hincv_usfm.zip",
        "sha256": "431b58b8a6657f0bd11aeb5a797e175ffcc340b540b3fc401660ec20e4fb86d3",
        "upstream_url": "https://ebible.org/Scriptures/hincv_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=hincv",
        "license_id": "world-bible-biblica-cc-by-sa",
        "license_kind": "cc-by-sa",
        "license_spdx": "CC-BY-SA-4.0",
        "license_statement": "Biblica® Open Hindi Contemporary Version™, Copyright © 1978, 2009, 2016, 2019 by Biblica, Inc., CC BY-SA 4.0.",
        "attribution": "Biblica® Open Hindi Contemporary Version™, © 1978, 2009, 2016, 2019 Biblica, Inc., CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/).",
        "tier": "on-demand",
    },
    {
        "id": "pl-wujek1911",
        "language": "pl",
        "script": "Latn",
        "direction": "ltr",
        "abbreviation": "WUJ1911",
        "title": "Polish Biblia Jakuba Wujka 1911",
        "native_title": "Pismo Święte — Biblia Jakuba Wujka (1911)",
        "year": 1911,
        "tradition": "Catholic",
        "versification": "vul",
        "expected_books": 73,
        "deuterocanon": True,
        "zip_name": "pl-wujek-1911_usfm.zip",
        "sha256": "d58dc2cc7f54641c81388e491a3ee1fba2be9dbeb42e86cb8bfc5518f50ac323",
        "upstream_url": "https://emendatio.reverdin.eu/scarica/pl-wujek-1911.usfm.zip",
        "source_page": "https://emendatio.reverdin.eu/en/licenza/",
        "license_id": "world-bible-emendatio-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain / CC0-1.0",
        "license_statement": "Pismo Święte, tr. Jakub Wujek (1599; 1911 reprint), Public Domain; Emendatio digital edition dedicated under CC0 1.0 Universal.",
        "attribution": None,
        "tier": "on-demand",
    },
    {
        "id": "uk-kulish1905",
        "language": "uk",
        "script": "Cyrl",
        "direction": "ltr",
        "abbreviation": "UKR1905",
        "title": "Ukrainian Kulish–Puluj Bible 1905",
        "native_title": "Біблія в пер. П. Куліша та І. Пулюя (1905)",
        "year": 1905,
        "tradition": "Protestant",
        "versification": "eng",
        "expected_books": 66,
        "deuterocanon": False,
        "zip_name": "ukr1871_usfm.zip",
        "sha256": "df5f0a70ed9720352b9a36c3c8bb981ebf3298a9e660cb552de4a71800344356",
        "upstream_url": "https://ebible.org/Scriptures/ukr1871_usfm.zip",
        "source_page": "https://ebible.org/find/details.php?id=ukr1871",
        "license_id": "world-bible-pd",
        "license_kind": "pd",
        "license_spdx": "Public Domain",
        "license_statement": "The Holy Bible in Ukrainian, translated by P. Kulish, I. Nechui-Levytsky, and I. Puluj (1905; all translators d. ≤1918). Public Domain worldwide.",
        "attribution": None,
        "tier": "on-demand",
    },
)

WAVE1_BY_ID: Dict[str, Dict[str, Any]] = {b["id"]: b for b in WAVE1_BIBLES}

# Reviewed verse-hub exceptions for well-known Vulgate / Segond / Kulish versification rows where TVTMS
# has a documented test slip (cf. docs/data/versification/hub-exceptions/dra.tsv).
VULGATE_TOBIT_SIRACH_EXCEPTIONS: Dict[str, Tuple[Tuple[str, Optional[str]], ...]] = {
    "Tob.6.18": (("Tob.6.16", "a"),),
    "Tob.6.19": (("Tob.6.16", "b"),),
    "Tob.6.20": (("Tob.6.17", "a"),),
    "Tob.6.21": (("Tob.6.17", "b"),),
    "Tob.6.22": (("Tob.6.17", "c"),),
    "Tob.7.15": (("Tob.7.13", None),),
    "Tob.10.13": (("Tob.10.12", None),),
    "Sir.44.26": (("Sir.44.23", None),),
    "Sir.44.27": (("Sir.45.1", None),),
}

SCHEME_EXCEPTIONS: Dict[str, Dict[str, Tuple[Tuple[str, Optional[str]], ...]]] = {
    "es-torres1884": dict(VULGATE_TOBIT_SIRACH_EXCEPTIONS),
    "de-allioli1839": dict(VULGATE_TOBIT_SIRACH_EXCEPTIONS),
    "pl-wujek1911": dict(VULGATE_TOBIT_SIRACH_EXCEPTIONS),
    "nl-canisius1939": {
        "Tob.3.18": (("Tob.3.14", None),),
        "Tob.3.19": (("Tob.3.15", "a"),),
        "Tob.3.20": (("Tob.3.15", "b"),),
        "Tob.3.21": (("Tob.3.15", "c"),),
        "Tob.3.22": (("Tob.3.15", "d"),),
        "Tob.3.23": (("Tob.3.15", "e"),),
        "Tob.6.18": (("Tob.6.16", "a"),),
        "Tob.6.19": (("Tob.6.16", "b"),),
        "Tob.6.20": (("Tob.6.17", "a"),),
        "Tob.6.21": (("Tob.6.17", "b"),),
        "Tob.6.22": (("Tob.6.17", "c"),),
        "Tob.7.15": (("Tob.7.13", None),),
        "Tob.10.13": (("Tob.10.12", None),),
        "Sir.36.27": (("Sir.36.26", None),),
    },
    "fr-lsg1910": {
        "Eccl.12.15": (("Eccl.12.13", None),),
        "Eccl.12.16": (("Eccl.12.14", None),),
        "Mark.9.51": (("Mark.9.50", None),),
        "Mark.10.53": (("Mark.10.52", None),),
    },
    "fr-ncl": {
        "Ps.101.9": (("Ps.101.8", None),),
        "Tob.6.18": (("Tob.6.17", "a"),),
        "Tob.6.19": (("Tob.6.17", "b"),),
        "Tob.10.13": (("Tob.10.12", None),),
        "Tob.10.14": (("Tob.10.12", "b"),),
    },
    "uk-kulish1905": {
        "Lev.5.20": (("Lev.6.1", None),),
        "Lev.5.21": (("Lev.6.2", None),),
        "Lev.5.22": (("Lev.6.3", None),),
        "Lev.5.23": (("Lev.6.4", None),),
        "Lev.5.24": (("Lev.6.5", None),),
        "Lev.5.25": (("Lev.6.6", None),),
        "Lev.5.26": (("Lev.6.7", None),),
        "Lev.5.27": (("Lev.6.7", "b"),),
        "Num.23.31": (("Num.23.30", None),),
        "Deut.28.69": (("Deut.29.1", None),),
        "2Sam.2.33": (("2Sam.2.32", None),),
        "Isa.9.22": (("Isa.9.21", None),),
    },
    "ru-synodal": {
        "Prov.13.26": (("Prov.13.25", None),),
    },
}

# ------------------------------------------------------------------------------------------------- validation & text helpers


class WorldBibleError(Exception):
    pass


def validate_spec(spec: Dict[str, Any]) -> None:
    """Enforce Wave 1 language, license, direction, and ID governance rules."""
    bid = spec["id"]
    lang = spec["language"]
    if lang in HELD_LANGUAGES:
        raise WorldBibleError(f"{bid}: language {lang!r} is HELD (excluded from Wave 1)")
    if lang not in CLEAN_WAVE1_LANGUAGES:
        raise WorldBibleError(f"{bid}: language {lang!r} is not in approved Wave 1 clean languages")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", bid):
        raise WorldBibleError(f"{bid}: invalid Bible ID")
    expected_prefix = lang.lower() + "-"
    if not bid.startswith(expected_prefix):
        raise WorldBibleError(f"{bid}: ID must start with BCP-47 prefix {expected_prefix!r}")
    lic = spec["license_kind"]
    if lic not in ALLOWED_LICENSES:
        raise WorldBibleError(f"{bid}: license {lic!r} rejected (only pd, cc0, cc-by, cc-by-sa allowed)")
    spdx = (spec.get("license_spdx") or "").upper()
    if any(tok in spdx for tok in ("NC", "ND", "GPL", "GFDL")):
        raise WorldBibleError(f"{bid}: license_spdx {spdx!r} carries forbidden restriction")
    direction = spec["direction"]
    if direction not in ("ltr", "rtl"):
        raise WorldBibleError(f"{bid}: invalid direction {direction!r}")
    if lang in RTL_LANGUAGES and direction != "rtl":
        raise WorldBibleError(f"{bid}: RTL language {lang!r} must declare direction='rtl'")
    if lang not in RTL_LANGUAGES and direction != "ltr":
        raise WorldBibleError(f"{bid}: LTR language {lang!r} must declare direction='ltr'")
    if spec.get("tier") != "on-demand":
        raise WorldBibleError(f"{bid}: world Bibles must use tier='on-demand' (never bundled)")


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def normalize_text(text: str, *, direction: str = "ltr") -> str:
    """UTF-8 NFC normalization + removal of forbidden BiDi override/isolate controls and BOM/NUL.

    Preserves legitimate RTL scripts (Arabic/Persian/Urdu/Hebrew), tashkeel/niqqud, ZWNJ/ZWJ,
    and French/CJK/Devanagari typography untouched.
    """
    text = unicodedata.normalize("NFC", text)
    text = FORBIDDEN_BIDI_RE.sub("", text)
    return text


def u16len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def strict_hash(body: str) -> str:
    norm = JS_WS.sub(" ", unicodedata.normalize("NFC", body)).strip(" ")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def point_id(key: str) -> str:
    return str(uuid.uuid5(POINT_NS, key))


def canon_payload(payload: Dict[str, Any]) -> bytes:
    return json.dumps(
        {k: v for k, v in payload.items() if k not in ("h", "hv")},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


# ------------------------------------------------------------------------------------------------- USFM reading


def _merge_consecutive_superscriptions(passages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge consecutive `\\d` superscriptions in the same chapter into one passage (e.g. Arabic
    Van Dyck Ps 56/57/59/88 split long Psalm titles across two `\\d` lines)."""
    out: List[Dict[str, Any]] = []
    for p in passages:
        if (
            p["kind"] == "superscription"
            and p.get("style") == "d"
            and out
            and out[-1]["kind"] == "superscription"
            and out[-1].get("style") == "d"
            and out[-1]["chapter"] == p["chapter"]
            and out[-1]["ref"] == p["ref"]
        ):
            prev = out[-1]
            sep = " " if prev["content"] and p["content"] else ""
            base_u16 = u16len(prev["content"] + sep)
            prev["content"] = prev["content"] + sep + p["content"]
            if p.get("notes"):
                prev.setdefault("notes", []).extend(
                    (at + base_u16, txt, it) for at, txt, it in p["notes"]
                )
            continue
        out.append(p)
    return out


def parse_world_usfm_zip(
    zip_path: pathlib.Path,
    *,
    direction: str = "ltr",
    keep_notes: bool = True,
) -> List[Tuple[str, str, List[Dict[str, Any]]]]:
    """Read a USFM zip into `[(usfm_code, osis_book, passages), ...]` in exact canonical book order.

    Applies UTF-8 NFC normalization + BiDi control cleanup before USFM parsing so all UTF-16
    offsets (`lines`, `wj`, `notes`) are exact over the final normalized text.
    """
    osis_base = {**bc.USFM_TO_OSIS, **EXTRA_OSIS}
    raw_books: List[Tuple[str, str, List[Dict[str, Any]]]] = []
    seen_books: Set[str] = set()
    with zipfile.ZipFile(zip_path) as zf:
        members = sorted(
            x for x in zf.namelist()
            if x.lower().endswith(".usfm") and not x.rsplit("/", 1)[-1].startswith("00-")
        )
        for name in members:
            src = zf.read(name).decode("utf-8-sig")
            src = normalize_text(src, direction=direction)
            m = re.search(r"^\\id\s+([A-Z0-9]{3})\b", src, re.M)
            if m is None:
                continue
            code = m.group(1)
            osis_map = dict(osis_base)
            if code == "ESG":
                first_c = re.search(r"^\\c\s+(\d+)", src, re.M)
                if first_c and int(first_c.group(1)) >= 10:
                    osis_map["ESG"] = "AddEsth"
                else:
                    osis_map["ESG"] = "EsthGr"
            book, passages = bc.parse_usfm(src, osis_map, notes=keep_notes)
            if book is None or book not in bc.BOOK_NO:
                continue
            if not any(p["kind"] == "verse" for p in passages):
                continue
            if book in seen_books:
                raise WorldBibleError(f"{zip_path.name}: duplicate book {book}")
            seen_books.add(book)
            passages = _merge_consecutive_superscriptions(passages)
            # Re-verify NFC on all final strings (never alter content spacing for non-English!)
            for p in passages:
                p["content"] = normalize_text(p["content"], direction=direction)
            raw_books.append((code, book, passages))

    # Sort strictly into canonical biblical order (fixes Emendatio alphabetical filenames)
    raw_books.sort(key=lambda item: (CANONICAL_RANK.get(item[1], 999), item[1]))
    return raw_books


# ------------------------------------------------------------------------------------------------- multilingual poetry projection

# Script-specific punctuation patterns (ZERO English word lists!)
_MULTILINGUAL_STRONG: Dict[str, re.Pattern[str]] = {
    "Hans": re.compile(r"[。！？；：][」』”’）】》]*"),
    "Hant": re.compile(r"[。！？；：][」』”’）】》]*"),
    "Arab": re.compile(r"(?:[؛؟!:\u06D4][»”’\"')\]]*\s+|\.(?!\s*\.)[»”’\"')\]]*\s+|—\s*)"),
    "Hebr": re.compile(r"(?:[;:!?׃][»”’\"')\]]*\s+|\.(?!\s*\.)[»”’\"')\]]*\s+|—\s*)"),
    "Deva": re.compile(r"(?:[।॥;:!?][”’\"')\]]*\s+|\.(?!\s*\.)[”’\"')\]]*\s+|—\s*)"),
    "DEFAULT": re.compile(
        r"(?:[;:!?][”’»\"')\]]*\s+|\.(?!\s*\.)[”’»\"')\]]*\s+|—\s*|\s+[–-]\s+)"
    ),
}
_MULTILINGUAL_COMMA: Dict[str, re.Pattern[str]] = {
    "Hans": re.compile(r"[，、][」』”’）】》]*"),
    "Hant": re.compile(r"[，、][」』”’）】》]*"),
    "Arab": re.compile(r"[،,][»”’\"')\]]*\s+"),
    "Hebr": re.compile(r",[»”’\"')\]]*\s+"),
    "Deva": re.compile(r",[”’\"')\]]*\s+"),
    "DEFAULT": re.compile(r",[”’»\"')\]]*\s+"),
}


def _is_combining_or_control(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat in ("Mn", "Mc", "Me", "Cf")


def _multilingual_candidate_breaks(text: str, script: str) -> List[Tuple[int, int, float, int]]:
    """Find script-safe punctuation colon-break candidates (never mid-word or mid-combining-mark)."""
    n = len(text)
    if n < 4:
        return []
    u16_of = poetry._u16_prefix_table(text)
    strong_re = _MULTILINGUAL_STRONG.get(script, _MULTILINGUAL_STRONG["DEFAULT"])
    comma_re = _MULTILINGUAL_COMMA.get(script, _MULTILINGUAL_COMMA["DEFAULT"])
    best: Dict[int, Tuple[float, int]] = {}

    def record(pos: int, cost: float, tier: int) -> None:
        if pos <= 0 or pos >= n:
            return
        ch = text[pos]
        if ch.isspace() or _is_combining_or_control(ch):
            return
        if ch in ",;:.!?)]}”’»。！？；：，、،؛؟।॥":
            return
        if poetry._unbalanced_paren_or_bracket(text[:pos]):
            return
        prev = best.get(pos)
        if prev is None or cost < prev[0]:
            best[pos] = (cost, tier)

    for m in strong_re.finditer(text):
        pos = m.end()
        if script in CJK_SCRIPTS:
            while pos < n and text[pos].isspace():
                pos += 1
        record(pos, 0.02, 1)

    for m in comma_re.finditer(text):
        pos = m.end()
        if script in CJK_SCRIPTS:
            while pos < n and text[pos].isspace():
                pos += 1
        record(pos, 0.14, 2)

    return [(pos, u16_of[pos], cost, tier) for pos, (cost, tier) in sorted(best.items())]


def _multilingual_colon_ok(
    text: str, a_char: int, b_char: int, a_u16: int, b_u16: int, style: str, total_u16: int, script: str
) -> bool:
    if b_u16 <= a_u16:
        return False
    seg = text[a_char:b_char].strip()
    if not seg:
        return False
    u_len = u16len(seg)
    if style == "qr":
        return len(seg) >= 2
    if script in CJK_SCRIPTS:
        return len(seg) >= (3 if total_u16 < 16 else 4)
    words = seg.split()
    if total_u16 < 24:
        return len(words) >= 2 and u_len >= 5
    return len(words) >= 2 and u_len >= 8


def project_multilingual_verse(
    text: str,
    hks: Sequence[int],
    *,
    script: str,
    upstream_style: Optional[str] = None,
    upstream_lines: Optional[Sequence[Tuple[int, str]]] = None,
    reference: Optional[Dict[int, poetry.PoeticEntry]] = None,
) -> Optional[poetry.PoeticProjection]:
    """Universal hub-aligned poetic projection for non-English Bibles.

    - Preserves all genuine multi-line upstream USFM poetry 100% untouched.
    - For prose or flat-q1 verses whose hub `hk` is poetic in `poetic-structure.tsv`, projects
      stanza breaks and punctuation-only cola splits using exact DP.
    - Never modifies `content`, never uses English word lists, and never splits combining marks.
    """
    if not text or not hks:
        return None
    if poetry.has_upstream_poetry(upstream_style, upstream_lines) and not poetry.is_flat_upstream_q1(
        upstream_style, upstream_lines
    ):
        return None

    ref_map = poetry.load_reference() if reference is None else reference
    entries = [ref_map.get(hk) for hk in hks if not poetry.is_psalm_title_hk(hk)]
    present = [e for e in entries if e is not None]
    if not present:
        return None

    # Use first poetic entry (or combine cleanly for verse bridges)
    entry = present[0]
    total_u16 = u16len(text)
    if total_u16 == 0:
        return None

    styles = entry.styles
    splits = entry.splits
    stanza0 = entry.stanza_before
    k_splits = len(splits)

    if k_splits == 0:
        base0 = styles[0][1]
        if not poetry.is_poetry_style(base0):
            return None
        lines: Tuple[Tuple[int, str], ...] = ((0, "b"), (0, base0)) if stanza0 else ()
        return poetry.PoeticProjection(style=base0, lines=lines)

    cands = _multilingual_candidate_breaks(text, script)
    n_cands = len(cands)
    dp: Dict[int, Tuple[float, List[Tuple[int, int]]]] = {-1: (0.0, [])}

    for k in range(k_splits):
        target = splits[k]
        next_has_b, next_style = styles[k + 1]
        prev_style_k = styles[k][1]
        is_p2p = (not poetry.is_poetry_style(prev_style_k)) and poetry.is_poetry_style(next_style)
        skip_pen = poetry.SKIP_COST + (0.12 if is_p2p else 0.0)
        new_dp: Dict[int, Tuple[float, List[Tuple[int, int]]]] = {}

        def relax(state: int, cost: float, path: List[Tuple[int, int]]) -> None:
            cur = new_dp.get(state)
            if cur is None or cost < cur[0]:
                new_dp[state] = (cost, path)

        for last_idx, (cur_cost, path) in dp.items():
            relax(last_idx, cur_cost + skip_pen, path)
            prev_char = cands[last_idx][0] if last_idx >= 0 else 0
            prev_u16 = cands[last_idx][1] if last_idx >= 0 else 0
            opening_style = styles[path[-1][0] + 1][1] if path else styles[0][1]
            for ci in range(last_idx + 1, n_cands):
                c_char, c_u16, tier_cost, tier_id = cands[ci]
                frac = c_u16 / total_u16
                drift = abs(frac - target)
                max_d = poetry.MAX_DRIFT_PUNCT if tier_id == 1 else poetry.MAX_DRIFT
                if drift > max_d:
                    if frac > target + max_d:
                        break
                    continue
                if not _multilingual_colon_ok(text, prev_char, c_char, prev_u16, c_u16, opening_style, total_u16, script):
                    continue
                if not _multilingual_colon_ok(text, c_char, len(text), c_u16, total_u16, next_style, total_u16, script):
                    continue
                bonus = -0.04 if (is_p2p or next_has_b) and tier_id == 1 else 0.0
                step_cost = max(0.0, tier_cost + poetry.DIST_WEIGHT * drift + bonus)
                relax(ci, cur_cost + step_cost, path + [(k, ci)])
        dp = new_dp

    best_cost = 1e9
    best_path: List[Tuple[int, int]] = []
    for _st, (cost, path) in dp.items():
        if cost < best_cost:
            best_cost = cost
            best_path = path

    base0 = styles[0][1]
    raw_lines: List[Tuple[int, str]] = []
    if stanza0:
        raw_lines.append((0, "b"))
    raw_lines.append((0, base0))
    for split_idx, ci in best_path:
        c_u16 = cands[ci][1]
        has_b, st = styles[split_idx + 1]
        if has_b:
            raw_lines.append((c_u16, "b"))
        raw_lines.append((c_u16, st))

    if not any(poetry.is_poetry_style(st) for _, st in raw_lines):
        return None
    final_lines: Tuple[Tuple[int, str], ...] = () if raw_lines == [(0, base0)] else tuple(raw_lines)
    proj = poetry.PoeticProjection(style=base0, lines=final_lines)
    poetry.validate_projection(text, proj)
    return proj


# ------------------------------------------------------------------------------------------------- verse hub alignment


class VerseHubContext:
    """Loaded STEPBible TVTMS + Hub + Compose context for generating versification:hub-<id>."""

    def __init__(
        self,
        tv: Optional[T.Tvtms],
        hub: hp.Hub,
        compose: Optional[hp.Compose],
        kjv_words: Dict[Tuple[str, int, int], int],
        kjv_counts: Dict[str, List[int]],
        tvtms_sha256: Optional[str],
    ):
        self.tv = tv
        self.hub = hub
        self.compose = compose
        self.kjv_words = kjv_words
        self.kjv_counts = kjv_counts
        self.tvtms_sha256 = tvtms_sha256

    @classmethod
    def load(
        cls,
        tvtms_path: Optional[pathlib.Path] = None,
        releases_dir: Optional[pathlib.Path] = None,
        ledger_path: Optional[pathlib.Path] = None,
    ) -> "VerseHubContext":
        kjv_counts = hp.read_counts(hp.KJV_TSV)
        lxx_counts = hp.read_counts(hp.LXX_TSV)
        if tvtms_path is not None and tvtms_path.is_file():
            tv = T.Tvtms(tvtms_path)
            web_books: Dict[str, List[int]] = {"AddPs": [7]}
            kjv_titles: List[Tuple[str, int]] = []
            web_titles: List[Tuple[str, int]] = []
            kjv_scheme: Optional[hp.Scheme] = None
            web_scheme: Optional[hp.Scheme] = None
            if releases_dir is not None and releases_dir.is_dir():
                try:
                    _, wb, _, kjv_scheme, web_scheme = hp.load_schemes(
                        str(releases_dir), str(ledger_path or hp.cr.LEDGER), None, ["kjv", "web"], []
                    )
                    web_books = wb
                    kjv_titles = [(v.book, v.chapter) for v in kjv_scheme.verses if v.kind == "title"]
                    web_titles = [(v.book, v.chapter) for v in web_scheme.verses if v.kind == "title"]
                except Exception:
                    pass
            hub = hp.build_hub(tv, kjv_counts, lxx_counts, web_books, kjv_titles, web_titles)
            compose = hp.hub_compose(tv, hub, kjv_scheme, web_scheme) if (kjv_scheme and web_scheme) else None
            kjv_words = (
                {(v.book, v.chapter, v.verse): v.words or 0 for v in kjv_scheme.verses if v.book == "Ps"}
                if kjv_scheme
                else {}
            )
            return cls(tv, hub, compose, kjv_words, kjv_counts, tv.sha256)

        # Offline fallback (for unit tests without TVTMS on disk): KJV + LXX hub
        hub = hp.Hub()
        for b, counts in kjv_counts.items():
            if b == "EpJer":
                continue
            hub.book_source[b] = "kjv"
            for c, n in enumerate(counts, 1):
                for v in range(4 if (b, c) == ("AddEsth", 10) else 1, n + 1):
                    hub.add((b, c, v, 0), "verse", "kjv")
        for b in hp.LES_KEY_BOOKS + tuple(hp.HUB_ONLY):
            if b in lxx_counts:
                hub.book_source[b] = "les"
                for c, n in enumerate(lxx_counts[b], 1):
                    for v in range(1, n + 1):
                        hub.add((b, c, v, 0), "verse", "les")
        return cls(None, hub, None, {}, kjv_counts, None)


def _scheme_exceptions_for(bid: str, hub: hp.Hub) -> List[hp.Exc]:
    raw = SCHEME_EXCEPTIONS.get(bid, {})
    out: List[hp.Exc] = []
    for line_no, (ref, targets) in enumerate(sorted(raw.items()), 1):
        parsed_targets = []
        for href, part in targets:
            u = hp.parse_unit(href)
            if u in hub.units:
                parsed_targets.append((u, part))
        if parsed_targets:
            out.append(hp.Exc(ref, parsed_targets, "map", "wave1-reviewed", line_no))
    return out


def align_bible_to_hub(
    spec: Dict[str, Any],
    books: List[Tuple[str, str, List[Dict[str, Any]]]],
    ctx: VerseHubContext,
) -> Tuple[
    Dict[Tuple[str, str], Tuple[List[int], Optional[List[Optional[str]]]]],
    List[Dict[str, Any]],
    Dict[str, Any],
]:
    """Align a Bible's verses and Psalm titles onto the Universal Verse Hub (`versification:hub-<id>`).

    Returns:
      - ref_to_hub: {(ref, kind): ([hk, ...], [part, ...] | None)}
      - vers_points: list of {"id", "payload"} records for `versification:hub-<id>`
      - stats: summary dict (rows, relation counts, mapped/unmapped counts)
    """
    bid = spec["id"]
    svs: List[hp.SVerse] = []
    seq = 0
    for _code, book, passages in books:
        for p in passages:
            if p["kind"] == "verse":
                seq += 1
                svs.append(hp.SVerse(p["ref"], "verse", len(p["content"].split()), [], seq))
            elif p["kind"] == "superscription" and book in ("Ps", "Sir"):
                seq += 1
                svs.append(hp.SVerse(p["ref"], "title", len(p["content"].split()), [], seq))

    sch = hp.Scheme(
        bid,
        f"bible:{bid}",
        svs,
        {f"bible:{bid}": {"zip": spec["zip_name"], "sha256": spec["sha256"]}},
        "none",
        name=spec["title"],
    )

    if ctx.tv is not None:
        all_excs = _scheme_exceptions_for(bid, ctx.hub)
        present_refs = {v.ref for v in svs}
        excs = [e for e in all_excs if e.ref in present_refs]
        mapped, diag = hp.map_scheme(ctx.tv, ctx.hub, sch, excs, ctx.compose, ctx.kjv_words)
    else:
        mapped = []
        diag = {"undecided": [], "none_passed": [], "title_in_v1": None}
        for v in svs:
            if v.kind == "title":
                u = (v.book, v.chapter, 0, 0)
                if u in ctx.hub.units:
                    mapped.append(hp.Mapped(v, [hp.Target(u, None, False, "identity")], "identity"))
                else:
                    mapped.append(hp.Mapped(v, [], "unexplained", None, "offline-no-title"))
                continue
            if v.verse_end != v.verse:
                ts = []
                for n in v.numbers:
                    u = hp.own_unit(v, n)
                    if u is not None and u in ctx.hub.units:
                        ts.append(hp.Target(u, None, False, "identity"))
                mapped.append(hp.Mapped(v, ts, "identity" if ts else "unexplained"))
            else:
                u = hp.own_unit(v)
                if u is not None and u in ctx.hub.units:
                    mapped.append(hp.Mapped(v, [hp.Target(u, None, False, "identity")], "identity"))
                else:
                    mapped.append(hp.Mapped(v, [], "unexplained"))

    # Guard: drop any target unit absent from hub.units (e.g., Synodal Ps.118.0 -> Ps.119.0 where KJV has no title)
    for m in mapped:
        valid_targets = [t for t in m.targets if t.unit in ctx.hub.units]
        if len(valid_targets) != len(m.targets):
            m.targets = valid_targets
            if not valid_targets:
                m.how = "unexplained"

    rows = hp.rows_of(sch, mapped, ctx.hub)
    errs = hp.check_rows(rows, ctx.hub, sch)
    if errs:
        raise WorldBibleError(f"{bid}: versification hub check failed: {errs[:5]}")

    rel_counts: Dict[str, int] = {}
    for r in rows:
        rel_counts[r["relation"]] = rel_counts.get(r["relation"], 0) + 1
    how_counts: Dict[str, int] = {}
    for m in mapped:
        how_counts[m.how] = how_counts.get(m.how, 0) + 1

    rid = hp.SCHEME_PREFIX + bid
    payloads: List[Dict[str, Any]] = []
    for r in rows:
        key = f"{rid}:{r['ref']}:{r['ord']}" if r["ref"] is not None else f"{rid}:absent:{r['hub']}"
        payloads.append(dict(r, record="scheme_map", key=key))
    meta = {
        "record": "scheme_meta",
        "key": f"{rid}:meta",
        "scheme": bid,
        "name": spec["title"],
        "title": hp.scheme_title(spec["title"]),
        "resource": f"bible:{bid}",
        "language": spec["language"],
        "script": spec["script"],
        "direction": spec["direction"],
        "rows": len(rows),
        "relation": dict(sorted(rel_counts.items())),
        "verses": len(svs),
        "how": dict(sorted(how_counts.items())),
        "live": "none",
        "books": sorted({v.book for v in svs}, key=lambda b: hp.KEY_ORDER.get(b, 999)),
        "titles": any(v.kind == "title" for v in svs),
        "title_in_v1": diag.get("title_in_v1"),
        "inputs": {
            f"bible:{bid}": {"zip": spec["zip_name"], "sha256": spec["sha256"]},
            **({"tvtms_sha256": ctx.tvtms_sha256} if ctx.tvtms_sha256 else {}),
        },
    }
    payloads.append(meta)
    vers_points = hp.to_points(payloads)

    ref_to_hub: Dict[Tuple[str, str], Tuple[List[int], Optional[List[Optional[str]]]]] = {}
    for m in mapped:
        if not m.targets:
            continue
        pkind = "superscription" if m.verse.kind == "title" else "verse"
        hks = [hp.hk_of(t.unit) for t in m.targets]
        parts_list = [t.part for t in m.targets]
        parts = parts_list if any(pt is not None for pt in parts_list) else None
        ref_to_hub[(m.verse.ref, pkind)] = (hks, parts)

    unexplained_verses = sum(1 for m in mapped if m.how == "unexplained" and m.verse.kind == "verse")
    stats = {
        "scheme": bid,
        "scheme_rows": len(rows),
        "mapped_verses": sum(1 for m in mapped if m.targets and m.verse.kind == "verse"),
        "unexplained_verses": unexplained_verses,
        "relations": dict(sorted(rel_counts.items())),
    }
    return ref_to_hub, vers_points, stats


def _vk_from_ref_if_valid(book: str, chapter: int, verse: int, kjv_counts: Dict[str, List[int]]) -> Optional[int]:
    if book == "EsthGr":
        book = "AddEsth" if (chapter, verse) >= (10, 4) else "Esth"
    elif book == "DanGr":
        book = "Dan"
    if book not in bc.BOOK_NO:
        return None
    counts = kjv_counts.get(book)
    if counts and 1 <= chapter <= len(counts) and 1 <= verse <= counts[chapter - 1]:
        return bc.BOOK_NO[book] * 1_000_000 + chapter * 1000 + verse
    return None


def assign_vk_and_poetry(
    spec: Dict[str, Any],
    books: List[Tuple[str, str, List[Dict[str, Any]]]],
    ref_to_hub: Dict[Tuple[str, str], Tuple[List[int], Optional[List[Optional[str]]]]],
    kjv_counts: Dict[str, List[int]],
    poetry_ref: Dict[int, poetry.PoeticEntry],
) -> Dict[str, int]:
    """Attach `hk`, `part`, valid `vk`/`vk_end` (100% coverage on verses), and poetic `lines`."""
    script = spec["script"]
    poetic_upstream = 0
    poetic_projected = 0
    vk_approx_count = 0

    for _code, book, passages in books:
        # Pass 1: attach hub hk/part and primary vk/vk_end
        for p in passages:
            if p["kind"] == "heading":
                p["vk"] = None
                p["vk_end"] = None
                continue
            got = ref_to_hub.get((p["ref"], p["kind"]))
            if got is not None:
                hks, parts = got
                p["hk"] = hks
                if parts is not None:
                    p["part"] = parts
                vks = [h // 100 for h in hks]
                p["vk"] = min(vks)
                p["vk_end"] = max(vks)
            elif p["kind"] == "verse":
                k = _vk_from_ref_if_valid(book, p["chapter"], p["verse"], kjv_counts)
                p["vk"] = k
                p["vk_end"] = k
                if k is not None:
                    p["vk_approx"] = True
            else:
                p["vk"] = None
                p["vk_end"] = None

        # Pass 2: fill any remaining missing verse vk from nearest neighbor in same book
        last_vk: Optional[int] = None
        pending: List[Dict[str, Any]] = []
        for p in passages:
            if p["kind"] != "verse":
                continue
            if p["vk"] is None:
                if last_vk is not None:
                    p["vk"] = last_vk
                    p["vk_end"] = last_vk
                    p["vk_approx"] = True
                    vk_approx_count += 1
                else:
                    pending.append(p)
                continue
            last_vk = p["vk_end"]
            for q in pending:
                q["vk"] = p["vk"]
                q["vk_end"] = p["vk"]
                q["vk_approx"] = True
                vk_approx_count += 1
            pending.clear()

        if pending:
            # Book had zero keyed verses — fallback to book's own BOOK_NO*1e6 + c*1e3 + v
            bno = bc.BOOK_NO.get(book, 1)
            for q in pending:
                k = bno * 1_000_000 + q["chapter"] * 1000 + q["verse"]
                q["vk"] = k
                q["vk_end"] = k
                q["vk_approx"] = True
                vk_approx_count += 1

        # Pass 3: universal poetic formatting (preserve genuine upstream multi-line poetry;
        # project script-safe punctuation cola splits onto prose / flat-q1 poetic verses)
        for p in passages:
            if p["kind"] != "verse":
                continue
            raw_lines = p.get("lines") or []
            headmarks = [(at, st) for at, st in raw_lines if st.startswith("headmark")]
            clean_lines = [(at, st) for at, st in raw_lines if not st.startswith("headmark")]
            if poetry.has_upstream_poetry(p.get("style"), clean_lines) and not poetry.is_flat_upstream_q1(
                p.get("style"), clean_lines
            ):
                poetic_upstream += 1
                continue
            hks = p.get("hk")
            if not hks and p.get("vk") is not None:
                hks = [k * 100 for k in range(p["vk"], (p["vk_end"] or p["vk"]) + 1)]
            if not hks:
                continue
            proj = project_multilingual_verse(
                p["content"],
                hks,
                script=script,
                upstream_style=p.get("style"),
                upstream_lines=clean_lines,
                reference=poetry_ref,
            )
            if proj is None:
                continue
            p["style"] = proj.style
            if headmarks:
                merged = list(proj.lines) if proj.lines else [(0, proj.style)]
                merged.extend(headmarks)
                merged.sort(key=lambda x: x[0])
                p["lines"] = merged
            else:
                p["lines"] = list(proj.lines)
            poetic_projected += 1

    return {
        "poetic_upstream": poetic_upstream,
        "poetic_projected": poetic_projected,
        "vk_approx": vk_approx_count,
    }


# ------------------------------------------------------------------------------------------------- points + SQLite pack builders


def _normalize_lines(lines: List[Tuple[int, str]], content: str) -> List[Tuple[int, str]]:
    """Canonicalize upstream USFM line markers to the universal `lines` invariant:
    strictly ascending UTF-16 offsets in [0, u16len(content)), allowing at most one `b`
    stanza break immediately before a non-`b` style at the same offset."""
    u_total = u16len(content)
    if not lines or u_total <= 0:
        return []
    grouped: Dict[int, List[str]] = {}
    for at, st in lines:
        if 0 <= at < u_total:
            grouped.setdefault(at, []).append(st)
    out: List[Tuple[int, str]] = []
    for at in sorted(grouped):
        sts = grouped[at]
        has_b = "b" in sts
        non_b = [s for s in sts if s != "b"]
        if has_b:
            out.append((at, "b"))
        if non_b:
            out.append((at, non_b[-1]))
    return out


def _strip_headmarks(passages: List[Dict[str, Any]]) -> None:
    """Resolve `headmark<k>` line marks emitted by parse_usfm into heading `at` offsets and normalize `lines`."""
    mark_at: Dict[int, int] = {}
    for p in passages:
        lines = p.get("lines")
        if not lines:
            continue
        kept = []
        for at, st in lines:
            if st.startswith("headmark"):
                mark_at[int(st[len("headmark"):])] = at
            else:
                kept.append((at, st))
        p["lines"] = _normalize_lines(kept, p["content"])
    for p in passages:
        mk = p.pop("_mark", None)
        if mk is not None and mk in mark_at:
            p["at"] = mark_at[mk]


def build_bible_points(
    spec: Dict[str, Any],
    books: List[Tuple[str, str, List[Dict[str, Any]]]],
    ord_collection: int = 0,
) -> List[Dict[str, Any]]:
    """Build exact `bible:<id>` JSONL points for standalone release packs."""
    bid = spec["id"]
    cid = f"bible:{bid}"
    points: Dict[str, Dict[str, Any]] = {}

    def add(key: str, record: str, payload: Dict[str, Any]) -> None:
        pid = point_id(key)
        if pid in points:
            raise WorldBibleError(f"{bid}: duplicate point key {key!r}")
        pl = {"record": record, "key": key, **payload}
        pl["h"] = hashlib.sha256(canon_payload(pl)).hexdigest()
        points[pid] = pl

    attr = spec["attribution"] or f"{spec['title']}. {spec['license_statement']} {spec['source_page']}"
    add(
        f"collection:{cid}",
        "collection",
        {
            "id": cid,
            "kind": "bible",
            "title": spec["title"],
            "native_title": spec["native_title"],
            "abbrev": spec["abbreviation"],
            "language": spec["language"],
            "script": spec["script"],
            "direction": spec["direction"],
            "versification": spec["versification"],
            "licence": spec["license_kind"],
            "attribution": attr,
            "ord": ord_collection,
        },
    )

    for ord_t, (_code, book, passages) in enumerate(books):
        _strip_headmarks(passages)
        text_key = f"text:{cid}:{book}"
        body_parts: List[str] = []
        passage_keys: List[str] = []
        seen_pkeys: Dict[str, int] = {}

        # Assign heading hseq and passage keys
        seq = 0
        hseq_by_ref: Dict[str, int] = collections.Counter()
        for p in passages:
            if p["kind"] == "heading":
                style = p.get("style") or "s1"
                hseq = hseq_by_ref[p["ref"]]
                hseq_by_ref[p["ref"]] += 1
                pkey = f"passage:{cid}:{p['ref']}:heading:{style}:{hseq}"
                if pkey in seen_pkeys:
                    seen_pkeys[pkey] += 1
                    pkey = f"{pkey}:{seen_pkeys[pkey]}"
                else:
                    seen_pkeys[pkey] = 0
                pl: Dict[str, Any] = {
                    "collection_id": cid,
                    "text": text_key,
                    "kind": "heading",
                    "style": style,
                    "ref": p["ref"],
                    "chapter": p["chapter"],
                    "verse": 0,
                    "seq": seq,
                    "hseq": hseq,
                    "content": p["content"],
                    "vk": None,
                    "vk_end": None,
                }
                if p.get("at") is not None:
                    pl["at"] = p["at"]
                add(pkey, "passage", pl)
                passage_keys.append(pkey)
                seq += 1
                continue

            kind = p["kind"]
            base_key = f"passage:{cid}:{p['ref']}:{kind}"
            idx = seen_pkeys.get(base_key, 0)
            seen_pkeys[base_key] = idx + 1
            pkey = f"{base_key}:{idx}"
            pl = {
                "collection_id": cid,
                "text": text_key,
                "kind": kind,
                "style": p.get("style"),
                "ref": p["ref"],
                "chapter": p["chapter"],
                "verse": p["verse"],
                "seq": seq,
                "content": p["content"],
                "vk": p.get("vk"),
                "vk_end": p.get("vk_end"),
            }
            if p.get("vk_approx"):
                pl["vk_approx"] = True
            if p.get("hk"):
                pl["hk"] = p["hk"]
            if p.get("part"):
                pl["part"] = p["part"]
            lines = p.get("lines") or []
            # Omit redundant single line at 0 matching style
            if lines and not (len(lines) == 1 and lines[0][0] == 0 and lines[0][1] == p.get("style")):
                pl["lines"] = [[at, st] for at, st in lines]
            if p.get("wj"):
                pl["wj"] = [list(r) for r in p["wj"]]
            if p.get("notes"):
                pl["notes"] = [[at, txt, ([list(r) for r in it] if it else None)] for at, txt, it in p["notes"]]
            add(pkey, "passage", pl)
            passage_keys.append(pkey)
            body_parts.append(p["content"])
            seq += 1

        joined = "\n".join(body_parts)
        sh = strict_hash(joined)
        tid = str(uuid.uuid5(NAMESPACE, f"{NORMALISATION_VERSION}:{sh}:{cid}"))
        add(
            text_key,
            "text",
            {
                "collection_id": cid,
                "work_id": f"bible:{book}",
                "title": book,
                "ord": ord_t,
                "id": tid,
                "strict_hash": sh,
                "normalisation_version": NORMALISATION_VERSION,
                "body_length": u16len(joined),
            },
        )

        # Sections (pericopes)
        sections = bc.pericopes(passages)
        sec_n: Dict[str, int] = collections.Counter()
        for depth, title, ref, a, b in sections:
            n = sec_n[ref]
            sec_n[ref] += 1
            skey = f"section:{cid}:{ref}:{depth}:{n}"
            add(
                skey,
                "section",
                {
                    "collection_id": cid,
                    "text": text_key,
                    "depth": depth,
                    "first": passage_keys[a],
                    "last": passage_keys[b],
                    "ref": ref,
                    "title": title,
                },
            )

    return [{"id": pid, "payload": points[pid]} for pid in sorted(points)]


def _fts_ddl_for_script(script: str) -> str:
    """Use SQLite's built-in trigram tokenizer for unspaced CJK scripts; unicode61 for alphabetic."""
    if script in CJK_SCRIPTS:
        return (
            "CREATE VIRTUAL TABLE passages_fts USING fts5("
            "content, content='', contentless_delete=1, tokenize='trigram')"
        )
    return (
        "CREATE VIRTUAL TABLE passages_fts USING fts5("
        "content, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 2')"
    )


def _fold_fts(t: Optional[str]) -> Optional[str]:
    if not t:
        return t
    return t.replace("æ", "ae").replace("Æ", "Ae").replace("œ", "oe").replace("Œ", "Oe")


def build_item_sqlite(
    spec: Dict[str, Any],
    points: List[Dict[str, Any]],
    out_sqlite: pathlib.Path,
) -> Dict[str, int]:
    """Write standalone `item.sqlite` matching `app_packs.py cut-items` exact schema + `passages_fts`."""
    out_sqlite.parent.mkdir(parents=True, exist_ok=True)
    out_sqlite.unlink(missing_ok=True)
    db = sqlite3.connect(out_sqlite)
    db.create_function("fold", 1, _fold_fts)

    # Create exact item.sqlite tables from build_corpus.SCHEMA
    item_tables = {
        "meta", "collections", "works", "texts", "passages", "lines",
        "footnotes", "footnote_refs", "margin_notes", "section_marks", "sections",
    }
    tmp_db = sqlite3.connect(":memory:")
    tmp_db.executescript(bc.SCHEMA)
    db.execute("PRAGMA journal_mode = OFF")
    db.execute("PRAGMA page_size = 4096")
    for t in (
        "meta", "collections", "works", "texts", "passages", "lines",
        "footnotes", "footnote_refs", "margin_notes", "section_marks", "sections",
    ):
        sql = tmp_db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
        db.execute(sql)
        for (idx_sql,) in tmp_db.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL ORDER BY name", (t,)
        ):
            db.execute(idx_sql)
    tmp_db.close()

    # Add stable `key` column + indexes matching app_packs.py cut_item()
    db.execute("ALTER TABLE passages ADD COLUMN key TEXT")
    db.execute("ALTER TABLE sections ADD COLUMN key TEXT")
    db.execute("CREATE UNIQUE INDEX passages_by_stable_key ON passages(key)")
    db.execute("CREATE UNIQUE INDEX sections_by_stable_key ON sections(key)")
    db.execute("CREATE INDEX sections_by_first_passage ON sections(first_passage)")
    db.execute("CREATE INDEX sections_by_last_passage ON sections(last_passage)")

    cid = f"bible:{spec['id']}"
    pack_id = f"app-pack:bible.{spec['id']}"
    fts_ddl = _fts_ddl_for_script(spec["script"])

    # Group records
    coll_pl: Optional[Dict[str, Any]] = None
    texts: List[Dict[str, Any]] = []
    passages_by_text: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    sections_list: List[Dict[str, Any]] = []

    for pt in points:
        pl = pt["payload"]
        rec = pl["record"]
        if rec == "collection":
            coll_pl = pl
        elif rec == "text":
            texts.append(pl)
        elif rec == "passage":
            passages_by_text[pl["text"]].append(pl)
        elif rec == "section":
            sections_list.append(pl)

    if coll_pl is None:
        raise WorldBibleError(f"{spec['id']}: missing collection point")

    meta_rows = [
        ("appPack", pack_id),
        ("schemaVersion", "1"),
        ("normalisationVersion", NORMALISATION_VERSION),
        ("textIdNamespace", str(NAMESPACE)),
        ("language", spec["language"]),
        ("script", spec["script"]),
        ("direction", spec["direction"]),
        ("license", spec["license_kind"]),
        ("versification", spec["versification"]),
        ("fts.ddl", fts_ddl),
        ("fts.kinds", "verse,superscription,paragraph"),
    ]
    db.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", meta_rows)
    db.execute(
        "INSERT INTO collections (id, kind, abbrev, title, licence, attribution, ord) VALUES (?,?,?,?,?,?,?)",
        (
            coll_pl["id"], coll_pl["kind"], coll_pl["abbrev"], coll_pl["title"],
            coll_pl["licence"], coll_pl["attribution"], coll_pl["ord"],
        ),
    )

    texts.sort(key=lambda t: t["ord"])
    pid_by_key: Dict[str, int] = {}
    tid_by_text_key: Dict[str, str] = {}
    next_pid = 1

    for t in texts:
        book = t["title"]
        corpus = "apocrypha" if book in bc.DEUTERO else "scripture"
        db.execute(
            "INSERT OR IGNORE INTO works (id, title, author, corpus, year, age_id, author_short) VALUES (?,?,?,?,?,?,?)",
            (t["work_id"], book, None, corpus, None, None, None),
        )
        db.execute(
            "INSERT INTO texts (id, collection_id, work_id, ord, title, strict_hash, normalisation_version, body_length) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                t["id"], t["collection_id"], t["work_id"], t["ord"], t["title"],
                t["strict_hash"], t["normalisation_version"], t["body_length"],
            ),
        )
        tid_by_text_key[t["key"]] = t["id"]

        plist = sorted(passages_by_text[t["key"]], key=lambda p: p["seq"])
        body_pos = 0
        line_rows: List[Tuple[int, int, int, str]] = []
        note_rows: List[Tuple[int, int, int, str, Optional[str], Optional[str]]] = []
        p_rows = []
        for p in plist:
            pid = next_pid
            next_pid += 1
            pid_by_key[p["key"]] = pid
            if p["kind"] == "heading":
                b_start, b_end = body_pos, body_pos
            else:
                if body_pos > 0:
                    body_pos += 1  # "\n" separator between body passages
                b_start = body_pos
                body_pos += u16len(p["content"])
                b_end = body_pos

            p_rows.append((
                pid, t["id"], p["kind"], p.get("style"), p.get("ref"),
                p.get("vk"), p.get("vk_end"), p.get("chapter"), p.get("verse"),
                b_start, b_end, p["content"],
                None, None, None, p.get("at"), None, None, None,
                json.dumps(p["wj"]) if p.get("wj") else None,
                json.dumps(p["hk"]) if p.get("hk") else None,
                json.dumps(p["part"]) if p.get("part") else None,
                p["key"],
            ))
            for lseq, (at, st) in enumerate(p.get("lines") or []):
                line_rows.append((pid, lseq, int(at), str(st)))
            for nseq, n in enumerate(p.get("notes") or []):
                at, txt, it = n[0], n[1], n[2]
                note_rows.append((pid, nseq, int(at), str(txt), json.dumps(it) if it else None, None))

        db.executemany(
            "INSERT INTO passages (id, text_id, kind, style, ref, vk, vk_end, chapter, verse, "
            "body_start, body_end, content, osis, house, role, at, speaker, reporter, italics, wj, hk, part, key) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            p_rows,
        )
        if line_rows:
            db.executemany("INSERT INTO lines (passage_id, seq, at, style) VALUES (?,?,?,?)", line_rows)
        if note_rows:
            db.executemany(
                "INSERT INTO footnotes (passage_id, seq, at, text, italics, kind) VALUES (?,?,?,?,?,?)",
                note_rows,
            )

    sections_list.sort(key=lambda s: (pid_by_key[s["first"]], s["key"]))
    for s in sections_list:
        db.execute(
            "INSERT INTO sections (text_id, depth, title, ref, first_passage, last_passage, num, summary, key) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                tid_by_text_key[s["text"]], s["depth"], s["title"], s["ref"],
                pid_by_key[s["first"]], pid_by_key[s["last"]], None, None, s["key"],
            ),
        )

    # Build FTS5 index
    db.execute(fts_ddl)
    db.execute(
        "INSERT INTO passages_fts(rowid, content) "
        "SELECT id, fold(content) FROM passages WHERE kind IN ('verse', 'superscription', 'paragraph')"
    )
    db.execute("INSERT INTO passages_fts(passages_fts) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")

    counts = {
        t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        for t in ("collections", "works", "texts", "passages", "lines", "footnotes", "sections")
    }
    db.close()
    return counts


def compress_xz(src: pathlib.Path, dst: pathlib.Path) -> Dict[str, Any]:
    """Compress `src` to `dst` using XZ preset 6 + CRC64 (exact app_packs.py format)."""
    raw_sha = sha256_file(src)
    raw_bytes = src.stat().st_size
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    comp = lzma.LZMACompressor(format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64, preset=XZ_PRESET)
    with src.open("rb") as fi, tmp.open("wb") as fo:
        for block in iter(lambda: fi.read(CHUNK), b""):
            fo.write(comp.compress(block))
        fo.write(comp.flush())
    os.replace(tmp, dst)
    enc_sha = sha256_file(dst)
    enc_bytes = dst.stat().st_size
    return {
        "sha256": raw_sha,
        "bytes": raw_bytes,
        "encoding": "xz",
        "encoded_sha256": enc_sha,
        "encoded_bytes": enc_bytes,
    }


def write_jsonl(path: pathlib.Path, points: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    n = 0
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for pt in points:
            f.write(json.dumps(pt, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
            n += 1
    os.replace(tmp, path)
    return n


def write_jsonl_gz(path: pathlib.Path, points: Iterable[Dict[str, Any]]) -> Tuple[int, str]:
    """Deterministic gzip (mtime=0) JSONL writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    n = 0
    with tmp.open("wb") as raw_f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_f, mtime=0) as gz:
            with io.TextIOWrapper(gz, encoding="utf-8", newline="\n") as f:
                for pt in points:
                    f.write(json.dumps(pt, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
                    n += 1
    os.replace(tmp, path)
    return n, sha256_file(path)


# ------------------------------------------------------------------------------------------------- pack verifier


def verify_pack(
    spec: Dict[str, Any],
    sqlite_path: pathlib.Path,
    xz_path: pathlib.Path,
    *,
    require_full_canon: bool = True,
) -> Dict[str, Any]:
    """Verify a built Wave 1 Bible pack end-to-end. Raises WorldBibleError on any invariant failure."""
    bid = spec["id"]
    validate_spec(spec)
    if not sqlite_path.is_file():
        raise WorldBibleError(f"{bid}: missing {sqlite_path}")
    if not xz_path.is_file():
        raise WorldBibleError(f"{bid}: missing {xz_path}")

    # 1. Verify .xz round-trip matches raw SQLite SHA-256 and fits under 24 MiB single-part budget
    xz_bytes = xz_path.stat().st_size
    if xz_bytes == 0 or xz_bytes > PART_BYTES:
        raise WorldBibleError(f"{bid}: xz size {xz_bytes} out of bounds (0, {PART_BYTES}]")
    raw_sha = sha256_file(sqlite_path)
    dec_h = hashlib.sha256()
    with lzma.open(xz_path, "rb") as lf:
        for block in iter(lambda: lf.read(CHUNK), b""):
            dec_h.update(block)
    if dec_h.hexdigest() != raw_sha:
        raise WorldBibleError(f"{bid}: xz round-trip SHA-256 mismatch")

    db = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        # 2. PRAGMA integrity_check
        ic = [r[0] for r in db.execute("PRAGMA integrity_check").fetchall()]
        if ic != ["ok"]:
            raise WorldBibleError(f"{bid}: PRAGMA integrity_check failed: {ic}")

        # 3. Metadata & license check
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        if meta.get("language") != spec["language"] or meta.get("script") != spec["script"] or meta.get("direction") != spec["direction"]:
            raise WorldBibleError(f"{bid}: meta mismatch {meta}")
        if meta.get("license") not in ALLOWED_LICENSES:
            raise WorldBibleError(f"{bid}: forbidden license in meta: {meta.get('license')}")

        # 4. Book coverage & canonical ordering check
        text_rows = db.execute("SELECT ord, title, id FROM texts ORDER BY ord").fetchall()
        books = [r[1] for r in text_rows]
        if [r[0] for r in text_rows] != list(range(len(text_rows))):
            raise WorldBibleError(f"{bid}: texts.ord is not dense 0..N-1")
        ranks = [CANONICAL_RANK.get(b, 999) for b in books]
        if ranks != sorted(ranks):
            raise WorldBibleError(f"{bid}: books out of canonical order: {books[:15]}")
        if require_full_canon:
            if len(books) != spec["expected_books"]:
                raise WorldBibleError(f"{bid}: expected {spec['expected_books']} books, got {len(books)}")
            book_set = set(books)
            missing_nt = sorted(NT_CANONICAL - book_set)
            if missing_nt:
                raise WorldBibleError(f"{bid}: missing NT books: {missing_nt}")
            # OT check (allow EsthGr in place of Esth and DanGr in place of Dan for Catholic DC)
            expected_ot = set(OT_CANONICAL)
            if "EsthGr" in book_set:
                expected_ot.discard("Esth")
            if "DanGr" in book_set:
                expected_ot.discard("Dan")
            missing_ot = sorted(expected_ot - book_set)
            if missing_ot:
                raise WorldBibleError(f"{bid}: missing OT books: {missing_ot}")

        # 5. Non-zero verses across OT and NT + 100% valid vk + NFC / RTL / script checks
        ot_verses = 0
        nt_verses = 0
        dc_verses = 0
        total_verses = 0
        null_vk = 0
        bad_vk = 0
        script_hits = 0
        script_re = SCRIPT_CHAR_RE.get(spec["script"])
        tid_to_book = {r[2]: r[1] for r in text_rows}

        for tid, kind, content, vk_val, vk_end_val in db.execute(
            "SELECT text_id, kind, content, vk, vk_end FROM passages"
        ):
            if "\ufffd" in content:
                raise WorldBibleError(f"{bid}: U+FFFD replacement char found in passage")
            if FORBIDDEN_BIDI_RE.search(content):
                raise WorldBibleError(f"{bid}: forbidden BiDi control char found in passage")
            if unicodedata.normalize("NFC", content) != content:
                raise WorldBibleError(f"{bid}: non-NFC passage text found")
            if script_re and script_re.search(content):
                script_hits += 1
            if kind == "verse":
                total_verses += 1
                bk = tid_to_book[tid]
                if bk in NT_CANONICAL:
                    nt_verses += 1
                elif bk in bc.DEUTERO:
                    dc_verses += 1
                else:
                    ot_verses += 1
                if vk_val is None or vk_end_val is None:
                    null_vk += 1
                elif vk_val < 1_001_000 or vk_end_val < vk_val:
                    bad_vk += 1

        if total_verses == 0:
            raise WorldBibleError(f"{bid}: zero verses")
        if require_full_canon and (ot_verses == 0 or nt_verses == 0):
            raise WorldBibleError(f"{bid}: OT={ot_verses} or NT={nt_verses} has zero verses")
        if null_vk or bad_vk:
            raise WorldBibleError(f"{bid}: invalid vk (null={null_vk}, bad={bad_vk})")
        if script_re and script_hits < max(1, total_verses // 2):
            raise WorldBibleError(f"{bid}: script {spec['script']} matched only {script_hits}/{total_verses} passages")

        # 6. Verify every `lines` row has valid UTF-16 offsets and never splits a combining mark
        bad_lines = 0
        lines_total = 0
        for pid, content in db.execute(
            "SELECT DISTINCT p.id, p.content FROM passages p JOIN lines l ON l.passage_id = p.id"
        ):
            u_total = u16len(content)
            u16_to_char: Dict[int, int] = {0: 0}
            acc = 0
            for ci, ch in enumerate(content):
                acc += 2 if ord(ch) > 0xFFFF else 1
                u16_to_char[acc] = ci + 1
            prev_at = -1
            prev_st = ""
            for at, st in db.execute("SELECT at, style FROM lines WHERE passage_id = ? ORDER BY seq", (pid,)):
                lines_total += 1
                if at < 0 or at >= u_total or at not in u16_to_char:
                    bad_lines += 1
                    continue
                ch = content[u16_to_char[at]]
                if _is_combining_or_control(ch):
                    bad_lines += 1
                if at < prev_at or (at == prev_at and prev_st != "b"):
                    bad_lines += 1
                prev_at, prev_st = at, st
        if bad_lines:
            raise WorldBibleError(f"{bid}: {bad_lines} invalid lines offsets")

        # 7. Verify FTS5 table is queryable
        fts_count = db.execute("SELECT count(*) FROM passages_fts").fetchone()[0]
        if fts_count < total_verses:
            raise WorldBibleError(f"{bid}: passages_fts has {fts_count} rows < {total_verses} verses")

        return {
            "id": bid,
            "language": spec["language"],
            "script": spec["script"],
            "direction": spec["direction"],
            "license": spec["license_kind"],
            "books": len(books),
            "verses": total_verses,
            "ot_verses": ot_verses,
            "nt_verses": nt_verses,
            "dc_verses": dc_verses,
            "lines_rows": lines_total,
            "fts_rows": fts_count,
            "raw_bytes": sqlite_path.stat().st_size,
            "xz_bytes": xz_bytes,
            "integrity_check": "ok",
        }
    finally:
        db.close()


# ------------------------------------------------------------------------------------------------- single-bible & wave-1 runners


def ingest_one(
    spec: Dict[str, Any],
    usfm_dir: pathlib.Path,
    out_dir: pathlib.Path,
    ctx: VerseHubContext,
    poetry_ref: Dict[int, poetry.PoeticEntry],
    *,
    ord_collection: int = 0,
    skip_sha256: bool = False,
    require_full_canon: bool = True,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Ingest, package, and verify one Wave 1 world Bible."""
    validate_spec(spec)
    bid = spec["id"]
    zip_path = usfm_dir / spec["zip_name"]
    if not zip_path.is_file():
        raise WorldBibleError(f"{bid}: missing USFM zip {zip_path}")
    if not skip_sha256:
        got_sha = sha256_file(zip_path)
        if got_sha != spec["sha256"]:
            raise WorldBibleError(f"{bid}: SHA-256 mismatch: got {got_sha}, expected {spec['sha256']}")

    books = parse_world_usfm_zip(zip_path, direction=spec["direction"], keep_notes=True)
    ref_to_hub, vers_points, hub_stats = align_bible_to_hub(spec, books, ctx)
    poet_stats = assign_vk_and_poetry(spec, books, ref_to_hub, ctx.kjv_counts, poetry_ref)
    bible_points = build_bible_points(spec, books, ord_collection=ord_collection)

    # Write per-Bible JSONL & versification JSONL
    jsonl_path = out_dir / "jsonl" / f"bible_{bid}.points.jsonl"
    vers_path = out_dir / "versification" / f"versification_hub-{bid}.points.jsonl"
    write_jsonl(jsonl_path, bible_points)
    write_jsonl(vers_path, vers_points)

    # Build SQLite pack + .xz + descriptor
    pack_dir = out_dir / "packs" / f"bible.{bid}"
    sqlite_path = pack_dir / "item.sqlite"
    xz_path = pack_dir / "item.sqlite.xz"
    counts = build_item_sqlite(spec, bible_points, sqlite_path)
    xz_info = compress_xz(sqlite_path, xz_path)

    # Verify the built pack strictly
    v_report = verify_pack(spec, sqlite_path, xz_path, require_full_canon=require_full_canon)

    # Write andcross-files/1 pack descriptor
    content_hash = hashlib.sha256(f"item.sqlite\t{xz_info['sha256']}\n".encode("utf-8")).hexdigest()
    descriptor = {
        "resource_id": f"app-pack:bible.{bid}",
        "kind": "app-pack",
        "title": spec["title"],
        "version": 1,
        "prev_version": None,
        "content_hash": content_hash,
        "prev_content_hash": None,
        "change_type": "add",
        "format": PACK_FORMAT,
        "tier": "on-demand",
        "install": {"when": "on-demand", "network": "any"},
        "min_app_pack_schema": 1,
        "files": [
            {
                "path": "item.sqlite",
                **xz_info,
                "parts": [{"sha256": xz_info["encoded_sha256"], "bytes": xz_info["encoded_bytes"]}],
            }
        ],
        "totals": {
            "files": 1,
            "bytes": xz_info["bytes"],
            "encoded_bytes": xz_info["encoded_bytes"],
            "parts": 1,
        },
        "license": {"kind": spec["license_kind"], "statement": spec["license_statement"]},
        "attribution": spec["attribution"],
        "info": {
            "created_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "language": spec["language"],
            "script": spec["script"],
            "direction": spec["direction"],
            "native_title": spec["native_title"],
            "abbreviation": spec["abbreviation"],
            "versification": spec["versification"],
            "collections": {f"bible:{bid}": counts["passages"]},
            "counts": counts,
            "poetry": poet_stats,
            "hub": hub_stats,
            "tooling": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version},
        },
    }
    desc_path = pack_dir / "descriptor.json"
    desc_tmp = desc_path.with_suffix(".json.tmp")
    desc_tmp.write_text(json.dumps(descriptor, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(desc_tmp, desc_path)

    summary = {
        **v_report,
        "points": len(bible_points),
        "versification_points": len(vers_points),
        "scheme_rows": hub_stats["scheme_rows"],
        "poetic_upstream": poet_stats["poetic_upstream"],
        "poetic_projected": poet_stats["poetic_projected"],
        "vk_approx": poet_stats["vk_approx"],
        "raw_sha256": xz_info["sha256"],
        "xz_sha256": xz_info["encoded_sha256"],
    }
    return bible_points, vers_points, summary


def check_catalog_consistency(registry_path: pathlib.Path) -> List[str]:
    """Offline check: verify WAVE1_BIBLES against governance gates and resources.json."""
    errors: List[str] = []
    seen_ids: Set[str] = set()
    langs_covered: Set[str] = set()
    for spec in WAVE1_BIBLES:
        try:
            validate_spec(spec)
        except WorldBibleError as e:
            errors.append(str(e))
        bid = spec["id"]
        if bid in seen_ids:
            errors.append(f"duplicate id in WAVE1_BIBLES: {bid}")
        seen_ids.add(bid)
        langs_covered.add(spec["language"])

    missing_langs = sorted(CLEAN_WAVE1_LANGUAGES - langs_covered)
    if missing_langs:
        errors.append(f"clean Wave 1 languages missing from WAVE1_BIBLES: {missing_langs}")

    if registry_path.is_file():
        reg = json.loads(registry_path.read_text(encoding="utf-8"))
        if "world_bibles" not in reg.get("collections", {}):
            errors.append("resources.json missing 'world_bibles' collection")
        wb_rules = {r["id"]: r for r in reg.get("rules", []) if r.get("collection") == "world_bibles"}
        for spec in WAVE1_BIBLES:
            rid = f"bible:{spec['id']}"
            r = wb_rules.get(rid)
            if r is None:
                errors.append(f"resources.json missing world_bibles rule for {rid}")
                continue
            for field, want in (
                ("language", spec["language"]),
                ("script", spec["script"]),
                ("direction", spec["direction"]),
                ("tier", "on-demand"),
                ("license", spec["license_id"]),
            ):
                if r.get(field) != want:
                    errors.append(f"resources.json {rid}: {field}={r.get(field)!r} != {want!r}")
    return errors


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--usfm-dir",
        default=os.path.join(os.environ["ANDCROSS_WORLD_BIBLES_DIR"], "usfm")
        if os.environ.get("ANDCROSS_WORLD_BIBLES_DIR")
        else None,
        help="Directory containing verified Wave 1 USFM zips (env: ANDCROSS_WORLD_BIBLES_DIR/usfm)",
    )
    ap.add_argument(
        "--out",
        default=os.environ.get("ANDCROSS_WORLD_BIBLES_OUT"),
        help="Output directory outside git (env: ANDCROSS_WORLD_BIBLES_OUT)",
    )
    ap.add_argument(
        "--tvtms",
        default=os.environ.get("ANDCROSS_TVTMS"),
        help="Path to STEPBible TVTMS file (env: ANDCROSS_TVTMS)",
    )
    ap.add_argument(
        "--releases",
        default=os.environ.get("ANDCROSS_CONTENT_RELEASES"),
        help="Content releases directory for KJV/WEB hub composition (env: ANDCROSS_CONTENT_RELEASES)",
    )
    ap.add_argument("--ledger", default=None, help="Optional content ledger JSON path")
    ap.add_argument("--only", action="append", help="Ingest only these Bible IDs (repeatable)")
    ap.add_argument("--workers", type=int, default=1, help="Parallel worker threads for multi-Bible runs (default: 1)")
    ap.add_argument("--skip-sha256", action="store_true", help="Skip zip SHA-256 check (for synthetic test fixtures)")
    ap.add_argument("--check", action="store_true", help="Offline catalog and license governance check")
    args = ap.parse_args(argv)

    if args.check:
        seen_ids: Set[str] = set()
        for spec in WAVE1_BIBLES:
            validate_spec(spec)
            if spec["id"] in seen_ids:
                print(f"ERROR: duplicate Bible ID {spec['id']}", file=sys.stderr)
                return 1
            seen_ids.add(spec["id"])
        print(
            f"world-bibles-wave1 catalog check: ok ({len(WAVE1_BIBLES)} Bibles, "
            f"{len(CLEAN_WAVE1_LANGUAGES)} clean languages, 0 held)"
        )
        return 0

    if not args.usfm_dir or not args.out:
        ap.error("--usfm-dir and --out are required (unless --check is passed)")

    usfm_dir = pathlib.Path(os.path.expanduser(args.usfm_dir))
    out_dir = pathlib.Path(os.path.expanduser(args.out))
    out_dir.mkdir(parents=True, exist_ok=True)

    selected: List[Dict[str, Any]]
    if args.only:
        unknown = [x for x in args.only if x not in WAVE1_BY_ID]
        if unknown:
            raise SystemExit(f"unknown or disallowed Bible IDs (not in clean Wave 1): {unknown}")
        selected = [WAVE1_BY_ID[x] for x in args.only]
    else:
        selected = list(WAVE1_BIBLES)

    tvtms_path = pathlib.Path(os.path.expanduser(args.tvtms)) if args.tvtms else None
    releases_dir = pathlib.Path(os.path.expanduser(args.releases)) if args.releases else None
    ctx = VerseHubContext.load(tvtms_path=tvtms_path, releases_dir=releases_dir, ledger_path=pathlib.Path(args.ledger))
    poetry_ref = poetry.load_reference()

    all_bible_points: List[Dict[str, Any]] = []
    all_vers_points: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []

    def _run_one(item: Tuple[int, Dict[str, Any]]) -> Tuple[int, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        ord_c, spec = item
        bpts, vpts, summ = ingest_one(
            spec,
            usfm_dir,
            out_dir,
            ctx,
            poetry_ref,
            ord_collection=ord_c,
            skip_sha256=args.skip_sha256,
        )
        return ord_c, bpts, vpts, summ

    indexed = list(enumerate(selected))
    if args.workers > 1 and len(indexed) > 1:
        import concurrent.futures
        results: List[Tuple[int, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            for res in pool.map(_run_one, indexed):
                results.append(res)
                _, _, _, summ = res
                print(
                    f"  {summ['id']:18s} {summ['language']:7s} {summ['direction']} {summ['license']:8s} "
                    f"{summ['books']:2d}b {summ['verses']:5d}v  lines={summ['lines_rows']:5d} "
                    f"(up={summ['poetic_upstream']:4d}, proj={summ['poetic_projected']:4d}) "
                    f"hub_rows={summ['scheme_rows']:4d}  "
                    f"raw={summ['raw_bytes']/1e6:5.2f}MB  xz={summ['xz_bytes']/1e6:4.2f}MB  [OK]",
                    flush=True,
                )
        results.sort(key=lambda r: r[0])
        for _, bpts, vpts, summ in results:
            all_bible_points.extend(bpts)
            all_vers_points.extend(vpts)
            summaries.append(summ)
    else:
        for item in indexed:
            _, bpts, vpts, summ = _run_one(item)
            all_bible_points.extend(bpts)
            all_vers_points.extend(vpts)
            summaries.append(summ)
            print(
                f"  {summ['id']:18s} {summ['language']:7s} {summ['direction']} {summ['license']:8s} "
                f"{summ['books']:2d}b {summ['verses']:5d}v  lines={summ['lines_rows']:5d} "
                f"(up={summ['poetic_upstream']:4d}, proj={summ['poetic_projected']:4d}) "
                f"hub_rows={summ['scheme_rows']:4d}  "
                f"raw={summ['raw_bytes']/1e6:5.2f}MB  xz={summ['xz_bytes']/1e6:4.2f}MB  [OK]",
                flush=True,
            )

    # Write combined sorted deterministic gzip archives
    all_bible_points.sort(key=lambda p: p["id"])
    all_vers_points.sort(key=lambda p: p["id"])
    b_count, b_sha = write_jsonl_gz(out_dir / "world-bibles-wave1.points.jsonl.gz", all_bible_points)
    v_count, v_sha = write_jsonl_gz(out_dir / "world-bibles-wave1.versification.points.jsonl.gz", all_vers_points)

    report = {
        "format": FORMAT_REPORT,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tooling": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version},
        "languages": sorted({s["language"] for s in summaries}),
        "count": len(summaries),
        "totals": {
            "books": sum(s["books"] for s in summaries),
            "verses": sum(s["verses"] for s in summaries),
            "lines_rows": sum(s["lines_rows"] for s in summaries),
            "bible_points": b_count,
            "versification_points": v_count,
            "raw_bytes": sum(s["raw_bytes"] for s in summaries),
            "xz_bytes": sum(s["xz_bytes"] for s in summaries),
        },
        "archives": {
            "world-bibles-wave1.points.jsonl.gz": {"records": b_count, "sha256": b_sha},
            "world-bibles-wave1.versification.points.jsonl.gz": {"records": v_count, "sha256": v_sha},
        },
        "bibles": summaries,
    }
    rep_path = out_dir / "wave1-report.json"
    rep_tmp = rep_path.with_suffix(".json.tmp")
    rep_tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(rep_tmp, rep_path)
    print(
        f"\nWave 1 complete: {len(summaries)} Bibles across {len(report['languages'])} languages, "
        f"{report['totals']['verses']:,} verses, "
        f"{report['totals']['raw_bytes']/1e6:.2f} MB raw / {report['totals']['xz_bytes']/1e6:.2f} MB xz -> {out_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
