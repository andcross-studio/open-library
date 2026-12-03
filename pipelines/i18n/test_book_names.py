#!/usr/bin/env python3
"""Offline unit tests for data/scripture/book-names-i18n.json and extract_book_names.py.

    python3 -I pipelines/i18n/test_book_names.py -v

Runs completely offline (no network, no downloaded USFM zips required), verifying:
- JSON schema & format version (`andcross-book-names-i18n/1`)
- Canonical BCP-47 language tags, script codes, and LTR/RTL directionality
- Complete 66 canonical OSIS book codes in exact reading order for every language
- Deuterocanonical OSIS codes validity and coverage for deuterocanon-bearing languages
- Non-empty UTF-8 NFC native strings, free of USFM escapes or raw English USFM codes
- RTL Arabic, CJK Simplified/Traditional, Korean Hangul, Japanese, Cyrillic, and Devanagari script fidelity
- Extractor helper unit tests (header parsing, ALL-CAPS fallback, raw USFM toc3 filtering, Vulgate ESG/DAG mirroring)
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import tempfile
import unicodedata
import unittest
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import extract_book_names as ex  # noqa: E402

DATA_PATH = REPO / "data" / "scripture" / "book-names-i18n.json"

REQUIRED_TIER1_LANGS = {
    "en", "es", "de", "fr", "pt", "zh-Hans", "zh-Hant", "ko", "ja",
    "ar", "ru", "it", "nl", "id", "sw", "tl", "vi", "hi", "pl", "uk", "ro",
}
BCP47_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?$")
SCRIPT_RE = re.compile(r"^[A-Z][a-z]{3}$")

# Unicode block checks for non-Latin scripts.
ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
CJK_RE = re.compile(r"[\u4E00-\u9FFF]")
HANGUL_RE = re.compile(r"[\uAC00-\uD7AF]")
JP_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


class TestBookNamesI18nData(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = DATA_PATH.read_text(encoding="utf-8")
        cls.data = json.loads(cls.raw)

    def test_top_level_schema(self) -> None:
        self.assertEqual(self.data["format"], "andcross-book-names-i18n/1")
        self.assertIsInstance(self.data["description"], str)
        self.assertTrue(self.data["description"].strip())
        self.assertEqual(len(self.data["canonicalBooks"]), 66)
        self.assertEqual(self.data["canonicalBooks"][0], "Gen")
        self.assertEqual(self.data["canonicalBooks"][38], "Mal")
        self.assertEqual(self.data["canonicalBooks"][39], "Matt")
        self.assertEqual(self.data["canonicalBooks"][65], "Rev")
        self.assertEqual(self.data["canonicalBooks"], list(ex.CANONICAL_BOOKS))
        self.assertEqual(self.data["deuterocanonicalBooks"], list(ex.DEUTEROCANONICAL_BOOKS))
        self.assertIsInstance(self.data["languages"], dict)

    def test_required_bcp47_languages_present(self) -> None:
        langs = set(self.data["languages"].keys())
        self.assertTrue(REQUIRED_TIER1_LANGS.issubset(langs), f"missing: {REQUIRED_TIER1_LANGS - langs}")
        for tag in langs:
            self.assertRegex(tag, BCP47_RE, f"invalid BCP-47 tag: {tag}")

    def test_language_metadata_and_direction(self) -> None:
        for lang, info in self.data["languages"].items():
            self.assertIn(info["dir"], ("ltr", "rtl"), f"{lang}: invalid dir")
            if lang == "ar":
                self.assertEqual(info["dir"], "rtl")
            else:
                self.assertEqual(info["dir"], "ltr")
            self.assertRegex(info["script"], SCRIPT_RE, f"{lang}: invalid ISO 15924 script")
            self.assertTrue(info["nativeName"].strip(), f"{lang}: empty nativeName")
            self.assertTrue(info["englishName"].strip(), f"{lang}: empty englishName")
            self.assertIsInstance(info["sources"], list)
            self.assertGreater(len(info["sources"]), 0, f"{lang}: no sources listed")
            for src in info["sources"]:
                self.assertTrue(src["id"])
                self.assertTrue(src["license"])
                self.assertGreater(src["booksUsed"], 0)

    def test_all_66_canonical_books_and_valid_osis_codes(self) -> None:
        valid_osis = set(ex.CANONICAL_BOOKS) | set(ex.DEUTEROCANONICAL_BOOKS)
        for lang, info in self.data["languages"].items():
            books = info["books"]
            book_keys = list(books.keys())
            for osis in book_keys:
                self.assertIn(osis, valid_osis, f"{lang}: unknown OSIS code {osis}")
            # First 66 keys must be the exact canonical books in canonical reading order.
            self.assertEqual(
                book_keys[:66],
                list(ex.CANONICAL_BOOKS),
                f"{lang}: canonical books missing or out of order",
            )
            for osis, entry in books.items():
                self.assertEqual(set(entry.keys()), {"title", "short", "abbr"}, f"{lang} {osis}: bad keys")
                for fld in ("title", "short", "abbr"):
                    val = entry[fld]
                    self.assertIsInstance(val, str, f"{lang} {osis}.{fld}: not str")
                    self.assertTrue(val.strip(), f"{lang} {osis}.{fld}: empty")
                    self.assertEqual(val, val.strip(), f"{lang} {osis}.{fld}: outer whitespace")
                    self.assertEqual(val, unicodedata.normalize("NFC", val), f"{lang} {osis}.{fld}: not NFC")
                    self.assertNotIn("\\", val, f"{lang} {osis}.{fld}: leftover USFM marker in {val!r}")
                    self.assertNotIn("\n", val, f"{lang} {osis}.{fld}: newline in {val!r}")

    def test_deuterocanon_coverage(self) -> None:
        catholic_7 = {"Tob", "Jdt", "Wis", "Sir", "Bar", "1Macc", "2Macc"}
        for lang in ("en", "es", "de", "fr", "nl", "pl"):
            books = set(self.data["languages"][lang]["books"].keys())
            self.assertTrue(
                catholic_7.issubset(books),
                f"{lang}: missing deuterocanonical books {catholic_7 - books}",
            )
        # English baseline from BSB/WEB/KJV includes wider Septuagint/Apocrypha set too.
        en_books = set(self.data["languages"]["en"]["books"].keys())
        for extra in ("1Esd", "2Esd", "PrMan", "AddPs", "3Macc", "4Macc", "AddEsth", "EsthGr", "DanGr"):
            self.assertIn(extra, en_books)

    def test_rtl_cjk_and_non_latin_script_encoding(self) -> None:
        langs = self.data["languages"]
        # Arabic (RTL)
        for osis in ("Gen", "Ps", "Matt", "John", "Rev"):
            for fld in ("title", "short", "abbr"):
                self.assertRegex(langs["ar"]["books"][osis][fld], ARABIC_RE, f"ar {osis}.{fld} not Arabic")
        # Chinese Simplified vs Traditional distinction
        self.assertEqual(langs["zh-Hans"]["books"]["Gen"]["short"], "创世记")
        self.assertEqual(langs["zh-Hant"]["books"]["Gen"]["short"], "創世記")
        self.assertEqual(langs["zh-Hans"]["books"]["Rev"]["short"], "启示录")
        self.assertEqual(langs["zh-Hant"]["books"]["Rev"]["short"], "啟示錄")
        for zh in ("zh-Hans", "zh-Hant"):
            for osis in ex.CANONICAL_BOOKS:
                self.assertRegex(langs[zh]["books"][osis]["short"], CJK_RE, f"{zh} {osis} not CJK")
                self.assertRegex(langs[zh]["books"][osis]["abbr"], CJK_RE, f"{zh} {osis} abbr not CJK")
        # Korean Hangul
        for osis in ex.CANONICAL_BOOKS:
            self.assertRegex(langs["ko"]["books"][osis]["short"], HANGUL_RE, f"ko {osis} not Hangul")
        # Japanese
        for osis in ex.CANONICAL_BOOKS:
            self.assertRegex(langs["ja"]["books"][osis]["short"], JP_RE, f"ja {osis} not Japanese")
        # Russian & Ukrainian Cyrillic
        for cyr in ("ru", "uk"):
            for osis in ex.CANONICAL_BOOKS:
                self.assertRegex(langs[cyr]["books"][osis]["short"], CYRILLIC_RE, f"{cyr} {osis} not Cyrillic")
        # Hindi Devanagari
        for osis in ex.CANONICAL_BOOKS:
            self.assertRegex(langs["hi"]["books"][osis]["short"], DEVANAGARI_RE, f"hi {osis} not Devanagari")
        # Romanian must be modern Latin script (NOT Moldovan Cyrillic!)
        for osis in ex.CANONICAL_BOOKS:
            self.assertNotRegex(langs["ro"]["books"][osis]["short"], CYRILLIC_RE, f"ro {osis} is Cyrillic")

    def test_no_raw_english_usfm_codes_leaked_into_non_english_abbr(self) -> None:
        # Specifically catch regressions like Dutch "REV"/"JDG" or Tagalog "Psa"/"Rev" leaking from raw USFM codes.
        self.assertNotEqual(self.data["languages"]["nl"]["books"]["Rev"]["abbr"].upper(), "REV")
        self.assertNotEqual(self.data["languages"]["nl"]["books"]["Judg"]["abbr"].upper(), "JDG")
        self.assertNotEqual(self.data["languages"]["tl"]["books"]["Rev"]["abbr"].upper(), "REV")
        self.assertNotEqual(self.data["languages"]["tl"]["books"]["Ps"]["abbr"].upper(), "PSA")


class TestExtractorHelpers(unittest.TestCase):
    def test_clean_header_strips_usfm_and_normalizes_nfc(self) -> None:
        nfd = unicodedata.normalize("NFD", "Génesis \\f + note \\f*  ")
        self.assertEqual(ex.clean_header(nfd), unicodedata.normalize("NFC", "Génesis"))

    def test_entry_prefers_proper_case_toc1_over_all_caps_h(self) -> None:
        hdrs = {"_code": "GEN", "h": "GENÈSE", "toc1": "Genèse", "toc2": "Genèse", "toc3": "Gn"}
        self.assertEqual(
            ex.entry_from_headers(hdrs, "fr"),
            {"title": "Genèse", "short": "Genèse", "abbr": "Gn"},
        )

    def test_raw_usfm_code_filtered_for_non_english(self) -> None:
        hdrs = {"_code": "REV", "h": "Openbaring", "toc1": "Openbaring", "toc2": "Openbaring", "toc3": "REV"}
        self.assertEqual(
            ex.entry_from_headers(hdrs, "nl"),
            {"title": "Openbaring", "short": "Openbaring", "abbr": "Openbaring"},
        )
        # English legitimately uses "Rev" for Revelation.
        en_hdrs = {"_code": "REV", "h": "Revelation", "toc1": "Revelation", "toc2": "Revelation", "toc3": "Rev"}
        self.assertEqual(ex.entry_from_headers(en_hdrs, "en")["abbr"], "Rev")

    def test_read_usfm_headers_mirrors_vulgate_esg_and_dag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            zp = pathlib.Path(td) / "test_usfm.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("ESG.usfm", "\\id ESG Test\n\\h Księga Estery\n\\c 1\n\\v 1 Test\n")
                zf.writestr("DAG.usfm", "\\id DAG Test\n\\h Księga Daniela\n\\c 1\n\\v 1 Test\n")
            got = ex.read_usfm_headers(zp, "test")
            self.assertEqual(got["EsthGr"]["h"], "Księga Estery")
            self.assertEqual(got["Esth"]["h"], "Księga Estery")
            self.assertEqual(got["DanGr"]["h"], "Księga Daniela")
            self.assertEqual(got["Dan"]["h"], "Księga Daniela")


if __name__ == "__main__":
    unittest.main()
