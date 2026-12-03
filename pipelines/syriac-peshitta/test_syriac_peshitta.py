#!/usr/bin/env python3
"""Offline unit tests for pipelines/syriac-peshitta/ (Python 3.9+ stdlib only).

Covers Unicode Syriac normalization, diacritic/vowel stripping, transliteration,
Syriac numeral parsing, Mosul & BFBS verse parsing, two-column RTL ALTO sorting,
CER/WER metrics, and sources.json licence/manifest hygiene.

Run:
    python3 -I -m unittest discover -s pipelines/syriac-peshitta -p 'test_*.py'
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402


class TestSyriacNormalization(unittest.TestCase):
    def test_normalize_strips_controls_and_orders_marks(self) -> None:
        # Reverse order: seyame (U+0308) before pthaha (U+0732) before qushshaya (U+0741)
        raw = "\u200f\u0712\u0308\u0732\u0741\u200e  \u0724"
        got = sn.normalize_syriac(raw, fold_final_semkath=True)
        # Canonical order: qushshaya (1), pthaha (3), seyame (10); final semkath folded to ܣ
        self.assertEqual(got, "\u0712\u0741\u0732\u0308 \u0723")

    def test_strip_diacritics_and_seyame_option(self) -> None:
        matt_4_11 = "ܗܵܝܕܹܝܢ ܫܲܒ݂ܩܹܗ ܐܵܟܹܠܩܲܪܨܵܐ. ܘܗܵܐ ܡܲܠܲܐܟܹ̈ܐ ܩܪܸܒ݂ܘ ܘܲܡܫܲܡܫܝܼܢ ܗ̄ܘ̣ܵܘ ܠܹܗ."
        plain = sn.strip_diacritics(matt_4_11, keep_seyame=False)
        self.assertNotIn("\u0308", plain)
        self.assertNotIn("\u0735", plain)
        self.assertIn("ܡܠܐܟܐ", plain)

        with_seyame = sn.strip_diacritics(matt_4_11, keep_seyame=True)
        self.assertIn("\u0308", with_seyame)
        self.assertNotIn("\u0735", with_seyame)

    def test_consonantal_key_folds_final_semkath_and_punctuation(self) -> None:
        gen_1_1 = "ܒܪܹܫܝܼܬ݂ ܒܪܵܐ ܐܲܠܵܗܵܐ ܝܵܬ݂ ܫܡܲܝܵܐ ܘܝܵܬ݂ ܐܲܪܥܵܐ."
        self.assertEqual(
            sn.consonantal_key(gen_1_1),
            "ܒܪܫܝܬ ܒܪܐ ܐܠܗܐ ܝܬ ܫܡܝܐ ܘܝܬ ܐܪܥܐ",
        )
        # Final semkath (U+0724 ܤ) folds to regular semkath (U+0723 ܣ)
        self.assertEqual(sn.consonantal_key("ܦܵܘܠܘܿܤ."), "ܦܘܠܘܣ")

    def test_transliterate_gen1_and_matt4_11(self) -> None:
        gen_1_1 = "ܒܪܹܫܝܼܬ݂ ܒܪܵܐ ܐܲܠܵܗܵܐ"
        uni = sn.transliterate_syriac(gen_1_1, ascii_only=False)
        self.assertEqual(uni, "brēšīt brā ʾalāhā")
        asc = sn.transliterate_syriac(gen_1_1, ascii_only=True)
        self.assertEqual(asc, "breshit bra 'alaha")

        matt_4_11 = "ܗܵܝܕܹܝܢ ܫܲܒ݂ܩܹܗ ܐܵܟܹܠܩܲܪܨܵܐ."
        self.assertIn("ʾākēlq", sn.transliterate_syriac(matt_4_11, ascii_only=False))

    def test_tokenize_syriac_words(self) -> None:
        toks = sn.tokenize_syriac_words("ܐ: ܒܪܹܫܝܼܬ݂ ܒܪܵܐ ܐܲܠܵܗܵܐ ܀")
        self.assertEqual(toks, ["ܐ", "ܒܪܹܫܝܼܬ݂", "ܒܪܵܐ", "ܐܲܠܵܗܵܐ"])


class TestSyriacNumeralsAndVerseParsing(unittest.TestCase):
    def test_parse_syriac_numeral(self) -> None:
        cases = [
            ("ܐ", 1),
            ("ܒ", 2),
            ("ܝ", 10),
            ("ܝܐ", 11),
            ("ܝܛ", 19),
            ("ܟ", 20),
            ("ܟܗ", 25),
            ("ܠܐ", 31),
            ("ܩ", 100),
            ("ܩܢ", 150),
            ("ܩܥܘ", 176),
        ]
        for sym, expected in cases:
            self.assertEqual(sn.parse_syriac_numeral(sym), expected, msg=sym)

    def test_parse_syriac_numeral_rejects_invalid(self) -> None:
        # Ascending order (1 then 10) is not a valid Syriac numeral
        self.assertIsNone(sn.parse_syriac_numeral("ܐܝ"))
        # Ordinary Syriac word
        self.assertIsNone(sn.parse_syriac_numeral("ܐܠܗܐ"))
        # Empty / digits
        self.assertIsNone(sn.parse_syriac_numeral(""))
        self.assertIsNone(sn.parse_syriac_numeral("11"))

    def test_parse_mosul_verses(self) -> None:
        lines = [
            "ܩܸܦܠܐܘܿܢ: ܐ.",
            "ܐ: ܒܪܵܫܝܼܬ݂ ܒܪܵܐ ܐܲܠܵܗܵܐ ܝܵܬ݂ ܫܡܲܝܵܐ ܘܝܵܬ݂",
            "ܐܲܪܥܵܐ.",
            "ܒ: ܘܐܲܪܥܵܐ ܗܘܸܵܬ݂ ܬܘܿܗ ܘܒ݂ܘܿܗ.",
            "ܩܸܦܠܐܘܵܢ: ܗ.",
            "ܐ: ܟܲܕ݂ ܚܙܵܐ ܕܹܝܢ ܝܲܫܘܿܥ ܠܟܸܢܫܹ̈ܐ ܣܠܸܩ.",
        ]
        verses = sn.parse_mosul_verses(lines)
        self.assertEqual(len(verses), 3)
        self.assertEqual(verses[0][0], 1)
        self.assertEqual(verses[0][1], 1)
        self.assertTrue(verses[0][2].endswith("ܐܲܪܥܵܐ."))
        self.assertEqual(verses[1][:2], (1, 2))
        self.assertEqual(verses[2][:2], (5, 1))

    def test_parse_arabic_verses_bfbs(self) -> None:
        lines = [
            "Cap. iv. 10 ܗܳܝܕܶܝܢ ܐܶܡܰܪ ܠܶܗ ܝܶܫܽܘܥ.",
            "11 ܗܳܝܕܶܝܢ ܫܰܒܩܶܗ ܐܳܟܶܠܩܰܪܨܳܐ.",
            "ܘܗܳܐ ܡܰܠܰܐܟܶ̈ܐ ܩܪܶܒܘ ܘܰܡܫܰܡܫܺܝܢ ܗ݈ܘܰܘ ܠܶܗ܀",
            "12 ܟܰܕ ܫܡܰܥ ܕܶܝܢ ܝܶܫܽܘܥ",
        ]
        verses = sn.parse_arabic_verses(lines)
        self.assertEqual([(c, v) for c, v, _ in verses], [(4, 10), (4, 11), (4, 12)])
        self.assertIn("ܡܰܠܰܐܟܶ̈ܐ", verses[1][2])


class TestAltoColumnOrderAndMetrics(unittest.TestCase):
    def test_order_alto_columns_rtl_right_before_left(self) -> None:
        alto = """<?xml version="1.0" encoding="UTF-8"?>
        <alto xmlns="http://www.loc.gov/standards/alto/ns-v4#">
          <Layout><Page ID="p1" WIDTH="1000" HEIGHT="1500">
            <PrintSpace>
              <TextBlock ID="b1">
                <TextLine HPOS="100" VPOS="100" WIDTH="800" HEIGHT="40">
                  <String CONTENT="HEADING_TOP"/>
                </TextLine>
                <TextLine HPOS="100" VPOS="250" WIDTH="350" HEIGHT="40">
                  <String CONTENT="LEFT_1"/>
                </TextLine>
                <TextLine HPOS="550" VPOS="250" WIDTH="350" HEIGHT="40">
                  <String CONTENT="RIGHT_1"/>
                </TextLine>
                <TextLine HPOS="100" VPOS="350" WIDTH="350" HEIGHT="40">
                  <String CONTENT="LEFT_2"/>
                </TextLine>
                <TextLine HPOS="550" VPOS="350" WIDTH="350" HEIGHT="40">
                  <String CONTENT="RIGHT_2"/>
                </TextLine>
              </TextBlock>
            </PrintSpace>
          </Page></Layout>
        </alto>"""
        ordered = sn.order_alto_columns(alto)
        self.assertEqual(ordered, ["HEADING_TOP", "RIGHT_1", "RIGHT_2", "LEFT_1", "LEFT_2"])

    def test_cer_and_wer(self) -> None:
        ref = "ܒܪܫܝܬ ܒܪܐ ܐܠܗܐ"
        ed, ln, rate = sn.cer(ref, "ܒܪܫܝܬ ܒܪܐ ܐܠܗܐ", consonantal=True)
        self.assertEqual((ed, ln, rate), (0, len(ref), 0.0))

        ed2, _, rate2 = sn.cer(ref, "ܒܕܫܝܬ ܒܪܐ ܐܠܗܐ", consonantal=True)
        self.assertEqual(ed2, 1)
        self.assertAlmostEqual(rate2, 1 / len(ref))

        wed, wlen, wrate = sn.wer(ref, "ܒܕܫܝܬ ܒܪܐ ܐܠܗܐ", consonantal=True)
        self.assertEqual((wed, wlen), (1, 3))
        self.assertAlmostEqual(wrate, 1 / 3)


class TestSourcesManifestHygiene(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
        self.sources = self.manifest["sources"]

    def test_manifest_schema_and_hashes(self) -> None:
        self.assertGreaterEqual(len(self.sources), 10)
        seen_ids = set()
        seen_files = set()
        for s in self.sources:
            for req in ("id", "dir", "file", "url", "bytes", "sha256", "role", "title", "licence", "use"):
                self.assertIn(req, s, msg=f"missing {req} in {s.get('id')}")
            self.assertNotIn(s["id"], seen_ids)
            seen_ids.add(s["id"])
            self.assertNotIn((s["dir"], s["file"]), seen_files)
            seen_files.add((s["dir"], s["file"]))
            self.assertIn(s["dir"], {"raw", "tessdata", "models"})
            self.assertIsInstance(s["bytes"], int)
            self.assertGreater(s["bytes"], 0)
            self.assertRegex(s["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(s["url"].startswith("https://"))

    def test_zero_nc_or_restricted_sources(self) -> None:
        forbidden = ("cc by-nc", "by-nc", "noncommercial", "non-commercial", "sedra", "etcbc", "cal.huc", "crosswire", "ebible")
        for s in self.sources:
            blob = f"{s['url']} {s['title']} {s['licence']}".lower()
            for bad in forbidden:
                self.assertNotIn(bad, blob, msg=f"forbidden provenance/licence term '{bad}' in {s['id']}")
            lic = s["licence"].lower()
            self.assertTrue(
                "public domain" in lic or "apache-2.0" in lic,
                msg=f"source {s['id']} must be Public Domain or Apache-2.0, got: {s['licence']}",
            )

    def test_required_roles_covered(self) -> None:
        roles = {s["role"] for s in self.sources}
        for need in ("ocr-model", "authority-ot", "authority-nt", "lexicon-step2"):
            self.assertIn(need, roles)

    def test_gitignore_excludes_data(self) -> None:
        gi = (HERE / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".data/", gi)


if __name__ == "__main__":
    unittest.main()
