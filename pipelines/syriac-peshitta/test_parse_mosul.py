#!/usr/bin/env python3
"""Offline unit tests for `ocr_mosul.py` and `parse_mosul_nt.py` (Python 3.9+ stdlib only).

Run:
    python3 -I -m unittest discover -s pipelines/syriac-peshitta -p 'test_*.py' -v
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ocr_mosul as om  # noqa: E402
import parse_mosul_nt as pm  # noqa: E402


class TestOcrMosulHelpers(unittest.TestCase):
    def test_parse_page_list_and_sharding(self) -> None:
        cfg = om.VOLUMES["vol3"]
        self.assertEqual(om.parse_page_list(cfg, 13, 16, None), [13, 14, 15, 16])
        self.assertEqual(om.parse_page_list(cfg, None, None, "13,17,438-440"), [13, 17, 438, 439, 440])
        shards = om.shard_pages([13, 14, 15, 16, 17], 2)
        self.assertEqual(shards, [[13, 15, 17], [14, 16]])

    def test_atomic_checkpoint_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = om.checkpoint_path(Path(td), 17)
            self.assertFalse(om.is_valid_checkpoint(p))
            om.atomic_write_json(p, {"pdf_page": 17, "lines": [{"x": 1, "y": 2, "w": 3, "h": 4, "col": "right", "text": "ܐ"}]})
            self.assertTrue(om.is_valid_checkpoint(p))
            p.write_text("{broken json", encoding="utf-8")
            self.assertFalse(om.is_valid_checkpoint(p))

    def test_extract_ordered_alto_boxes(self) -> None:
        alto = """<?xml version="1.0" encoding="UTF-8"?>
        <alto xmlns="http://www.loc.gov/standards/alto/ns-v4#">
          <Layout><Page ID="p1" WIDTH="1000" HEIGHT="1500">
            <PrintSpace><TextBlock ID="b1">
              <TextLine HPOS="100" VPOS="250" WIDTH="350" HEIGHT="40"><String CONTENT="LEFT_1"/></TextLine>
              <TextLine HPOS="550" VPOS="250" WIDTH="350" HEIGHT="40"><String CONTENT="RIGHT_1"/></TextLine>
              <TextLine HPOS="550" VPOS="350" WIDTH="350" HEIGHT="40"><String CONTENT="RIGHT_2"/></TextLine>
              <TextLine HPOS="100" VPOS="350" WIDTH="350" HEIGHT="40"><String CONTENT="LEFT_2"/></TextLine>
            </TextBlock></PrintSpace>
          </Page></Layout>
        </alto>"""
        boxes = om.extract_ordered_alto_boxes(alto)
        self.assertEqual([b["text"] for b in boxes], ["RIGHT_1", "RIGHT_2", "LEFT_1", "LEFT_2"])
        self.assertEqual([b["col"] for b in boxes], ["right", "right", "left", "left"])


class TestMosulNtParser(unittest.TestCase):
    def test_int_to_syriac_numeral_roundtrip(self) -> None:
        for n in (1, 2, 4, 9, 10, 11, 19, 20, 25, 38, 50, 72, 100, 150, 176):
            sym = pm.int_to_syriac_numeral(n)
            self.assertEqual(pm.sn.parse_syriac_numeral(sym), n, msg=(n, sym))

    def test_confusable_numeral_detection(self) -> None:
        # 1-dot ܪ (200) for ܕ (4), ܠ (30) for ܛ (9), ܚ (8) for ܝ (10), doubled ܟܟ for ܟ (20)
        self.assertTrue(pm.is_confusable_numeral("ܪ", 4))
        self.assertTrue(pm.is_confusable_numeral("ܠ", 9))
        self.assertTrue(pm.is_confusable_numeral("ܚ", 10))
        self.assertTrue(pm.is_confusable_numeral("ܟܟ", 20))
        self.assertFalse(pm.is_confusable_numeral("ܡܠܟܐ", 4))

    def test_monotonic_parsing_repairs_confusables_and_ignores_word_colons(self) -> None:
        lines = [
            (13, "ܠܐܘܿܢ: ܐ."),  # clipped ܩܦܠܐܘܢ ch 1
            (13, "ܐ: ܟܬ݂ܵܒ݂ܵܐ ܕܝܼܠܝܼܕ݂ܘܼܬ݂ܹܗ ܕܝܲܫܘܿܥ ܡܫܝܼܚܵܐ."),
            (13, "ܠܹܗ: ܘܐܸܡܲܪ ܒܲܓ݂ܘܼ ܦܣܘܿܩܵܐ."),  # word ending in colon (ܠܗ = 35!) must stay in v. 1!
            (13, "ܒ: ܐܲܒ݂ܪܵܗܵܡ ܐܵܘܠܸܕ݂ ܠܐܝܼܣܚܵܩ."),
            (13, "ܓ: ܝܲܗܘܼܕ݂ܵܐ ܐܵܘܠܸܕ݂ ܠܦܲܪܨ."),
            (13, "ܪ: ܐܵܪܵܡ ܐܵܘܠܸܕ݂ ܠܥܲܡܝܼܢܵܕ݂ܵܒ݂."),  # ܪ (200) confusable for ܕ (4), confirmed by ܗ (5)
            (13, "ܗ: ܣܲܠܡܘܿܢ ܐܵܘܠܸܕ݂ ܠܒ݂ܵܥܙ."),
            (14, "ܩܸܦܠܐܘܿܢ: ܒ."),
            (14, "ܐ: ܟܲܕ݂ ܕܹܝܢ ܐܸܬ݂ܝܼܠܸܕ݂ ܝܲܫܘܿܥ ܒܒܹܝܬ݂ ܠܚܸܡ."),
            (14, ": ܘܐܵܡܪܝܼܢ ܐܲܝܟܵܐ ܗ̄ܘ ܡܲܠܟܵܐ."),  # bare colon repaired to v. 2 via lookahead ܓ (3)
            (14, "ܓ. ܫܡܲܥ ܕܹܝܢ ܗܹܪܘܿܕܸܣ ܡܲܠܟܵܐ."),  # dot separator repaired to v. 3
            (14, "ܫܠܸܡ."),  # colophon at book end stripped
        ]
        events = []
        verses = pm.parse_book_lines("Matt", lines, report_events=events)
        self.assertEqual(
            [o for o, _, _ in verses],
            ["Matt.1.1", "Matt.1.2", "Matt.1.3", "Matt.1.4", "Matt.1.5", "Matt.2.1", "Matt.2.2", "Matt.2.3"],
        )
        # Word-with-colon stayed inside Matt.1.1
        self.assertIn("ܠܹܗ:", verses[0][1])
        # Colophon stripped
        self.assertNotIn("ܫܠܸܡ", verses[-1][1])
        kinds = {e["kind"] for e in events}
        self.assertIn("verse_num_repaired", kinds)
        self.assertIn("bare_colon_verse_repaired", kinds)
        self.assertIn("dot_separator_verse_repaired", kinds)
        self.assertIn("colophon_stripped", kinds)

    def test_clean_verse_text_strips_non_syriac_and_closes_punct(self) -> None:
        cleaned, stripped = pm.clean_verse_text("ܗܵܝܕܹܝܢ 20x ܫܲܒ݂ܩܹܗ . ܘܗܵܐ : ܡܲܠܲܐܟܹ̈ܐ .")
        self.assertEqual(stripped, ["20x"])
        self.assertEqual(cleaned, "ܗܵܝܕܹܝܢ ܫܲܒ݂ܩܹܗ. ܘܗܵܐ: ܡܲܠܲܐܟܹ̈ܐ.")

    def test_chapter_heading_rejects_verse_words_and_never_jumps_backwards(self) -> None:
        # `ܢܦܠܘܢ` ("they shall fall", Matt 24:29 / Mark 13:25) must never trigger chapter heading
        self.assertIsNone(pm.detect_chapter_heading("ܟܗ: ܘܟ݂ܵܘܟ݁ܒܹ̈ܐ ܢܸܦܠܘܼܢ ܡ̣ܢ ܫܡܲܝܵܐ.", 13, 16, cur_v=24))
        self.assertIsNone(pm.detect_chapter_heading("ܠܵܐ ܢܚܵܘܹܐ ܢܘܼܗܪܗ. ܘܟ݂ܵܘܟ݁ܒܹ̈ܐ ܢܸܦܠܘܼܢ ܡ̣ܢ", 24, 28, cur_v=29))
        # Backward chapter numeral (e.g. Matt 27 `ܟܙ` misread as `ܟܕ` 24) repairs forward to 27
        self.assertEqual(pm.detect_chapter_heading("ܩܸܦܠܐܘܿܢ: ܟܕ.", 26, 28, cur_v=75), (27, True))

    def test_detect_book_ranges_and_gnt_audit(self) -> None:
        cps = [{"pdf_page": p, "column_rule": {"is_book_opener": p in (13, 65)}} for p in range(13, 70)]
        ranges = pm.detect_book_ranges(cps, explicit_starts={"Matt": 13, "Mark": 65})
        self.assertEqual(ranges, [("Matt", 13, 64), ("Mark", 65, 69)])

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "orig.sqlite"
            con = sqlite3.connect(db_path)
            con.execute("CREATE TABLE verse (id INTEGER PRIMARY KEY, layer TEXT, ref TEXT, canon INTEGER)")
            con.executemany(
                "INSERT INTO verse VALUES (?, 'gnt', ?, ?)",
                [(1, "Matt.1.1", 1), (2, "Matt.1.2", 2), (3, "Matt.1.3", 3)],
            )
            con.commit()
            con.close()

            audit = pm.audit_against_gnt(
                [("Matt.1.1", "ܟܬ݂ܵܒ݂ܵܐ ܕܝܼܠܝܼܕ݂ܘܼܬ݂ܹܗ ܕܝܲܫܘܿܥ.", 13), ("Matt.1.2", "ܐܲܒ݂ܪܵܗܵܡ ܐܵܘܠܸܕ݂ ܠܐܝܼܣܚܵܩ.", 13)],
                db_path,
            )
            self.assertEqual(audit["gnt_total"], 3)
            self.assertEqual(audit["syr_total"], 2)
            self.assertEqual(audit["missing_in_syr"], ["Matt.1.3"])
            self.assertEqual(audit["extra_in_syr"], [])


if __name__ == "__main__":
    unittest.main()
