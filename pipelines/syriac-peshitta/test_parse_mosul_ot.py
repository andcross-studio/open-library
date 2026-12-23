#!/usr/bin/env python3
"""Offline unit tests for `parse_mosul_ot.py`, canonical `peshitta-ot-mosul.corrections.jsonl`,
`mosul-ot-qa-report.json`, and committed Mosul 1887–1888 OT + Deuterocanon TSV integrity.

Python 3.9+ stdlib only. Run:
    python3 -I -m unittest discover -s pipelines/syriac-peshitta -p 'test_*.py' -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import parse_mosul_ot as pot  # noqa: E402
import syriac_norm as sn  # noqa: E402


class TestMosulOtParserUnit(unittest.TestCase):
    def test_ot_confusable_numerals_and_dedup(self) -> None:
        # Doubled glyph dedup (`ܟܟ` -> 20, `ܝܚܚ` -> 18)
        self.assertEqual(pot.dedup_syriac_numeral("ܟܟ"), 20)
        self.assertEqual(pot.dedup_syriac_numeral("ܝܚܚ"), 18)
        self.assertIsNone(pot.dedup_syriac_numeral("ܟ"))
        # OT confusables (`ܙ` <-> `ܨ`/`ܢ`, `ܛ` <-> `ܡ`, stray ASCII glyph)
        self.assertTrue(pot.is_confusable_ot_numeral("ܠܨ", 37))
        self.assertTrue(pot.is_confusable_ot_numeral("ܠe", 37))
        self.assertTrue(pot.is_confusable_ot_numeral("ܡ", 9))
        self.assertTrue(pot.is_confusable_ot_numeral("ܝܚܚ", 18))
        self.assertFalse(pot.is_confusable_ot_numeral("ܡܠܟܐ", 9))

    def test_extract_book_lines_midpage_y_split_and_rtl_column_order(self) -> None:
        by_page = {
            420: {
                "pdf_page": 420,
                "image_size": [3167, 4811],
                "column_rule": {"y_top": 440},
                "lines": [
                    {"col": "right", "y": 290, "h": 50, "text": "ܐܘܠܝܬܐ ܕܐܪܡܝܐ: ܩܦܠܐܘܢ: ܕ."},  # running header
                    {"col": "left",  "y": 900, "h": 50, "text": "ܟܒ: ܓܡܪܘ ܚܛܗܝܟܝ."},
                    {"col": "right", "y": 760, "h": 50, "text": "ܝܛ: ܩܠܝܠܝܢ ܗܘܘ."},
                    {"col": "left",  "y": 2200, "h": 50, "text": "ܛ: ܒܢܦܫܢ ܢܥܠ ܠܚܡܐ."},
                    {"col": "right", "y": 2128, "h": 50, "text": "ܩܸܦܠܐܘܿܢ: ܗ."},
                    {"col": "right", "y": 2350, "h": 50, "text": "ܐ: ܐܬܕܟܪ ܡܪܝܐ."},
                ],
            }
        }
        # Upper half (Lam 4 closing verses): right before left, running header filtered
        upper = pot.extract_book_lines(by_page, 420, None, 420, 1800)
        self.assertEqual([t for _, _, _, t in upper], ["ܝܛ: ܩܠܝܠܝܢ ܗܘܘ.", "ܟܒ: ܓܡܪܘ ܚܛܗܝܟܝ."])

        # Lower half (Lam 5 opening verses): right before left
        lower = pot.extract_book_lines(by_page, 420, 1800, 420, None)
        self.assertEqual(
            [t for _, _, _, t in lower],
            ["ܩܸܦܠܐܘܿܢ: ܗ.", "ܐ: ܐܬܕܟܪ ܡܪܝܐ.", "ܛ: ܒܢܦܫܢ ܢܥܠ ܠܚܡܐ."],
        )

    def test_psalm_heading_ocr_confusion_running_header_and_short_psalm_advance(self) -> None:
        # Running header `ܡܙܡܘܪܐ ܕܕܘ` near top must be filtered as noise and never start a Psalm
        self.assertTrue(pot.is_ot_noise_line({"y": 363, "text": "ܡܙܡܘܪܐ ܕܕܘ"}, 4811))
        self.assertIsNone(pot.detect_ot_chapter_heading("Ps", "ܡܙܡܘܪܐ ܕܕܘ", 105, 150, cur_v=29))
        # Confused `ܡܲܙܡܘܿܟܐ: ܒܠܓ.` (ܪ -> ܟ) must advance Psalm monotonically
        self.assertEqual(pot.detect_ot_chapter_heading("Ps", "ܡܲܙܡܘܿܟܐ: ܒܠܓ.", 132, 150, cur_v=3), (133, True))

        # Short 3-verse Psalm followed by another Psalm with a missed heading (cur_v=3 >= 2 for Ps)
        lines = [
            (137, 457, "right", "ܡܲܙܡܘܿܪܐ: ܩܠܒ."),
            (137, 570, "right", "ܐ: ܗܐ ܡܐ ܛܒ ܘܡܐ ܫܦܝܪ."),
            (137, 680, "right", "ܒ: ܐܝܟ ܡܫܚܐ ܛܒܐ."),
            (137, 790, "right", "ܓ: ܐܝܟ ܛܠܐ ܕܚܪܡܘܢ."),
            (137, 1336, "right", "ܐ: ܒܪܟܘ ܠܡܪܝܐ ܟܠܟܘܢ ܥܒܕܘܗܝ."),
            (137, 1572, "right", "ܒ: ܐܪܝܡܘ ܐܝܕܝܟܘܢ ܠܩܘܕܫܐ."),
            (137, 1800, "right", "ܓ: ܢܒܪܟܟ ܡܪܝܐ ܡܢ ܨܗܝܘܢ."),
        ]
        events = []
        vs = pot.parse_ot_book_lines("Ps", lines, report_events=events, initial_chapter=132, max_chapter=150)
        self.assertEqual(
            [o for o, _, _ in vs],
            ["Ps.132.1", "Ps.132.2", "Ps.132.3", "Ps.133.1", "Ps.133.2", "Ps.133.3"],
        )

    def test_fragmented_heading_bare_colon_rejected_and_chronicles_transposition_recovered(self) -> None:
        # Ezra 1:11 followed by fragmented `ܩܦܠܐ` / `0` / `:ܒ` before ch. 2 v. 1 must NOT emit Ezra.1.12 = `ܒ`
        ezra_lines = [
            (640, 1779, "right", "ܝܐ: ܟܠ ܡܐܢܐ ܕܕܗܒܐ ܘܕܣܐܡܐ."),
            (640, 1950, "right", ":ܒ"),
            (640, 2100, "right", "ܐ: ܘܗܠܝܢ ܒܢܝ ܡܕܝܢܬܐ ܕܣܠܩܘ."),
            (640, 2240, "right", "ܒ: ܕܥܠܘ ܥܡ ܙܘܪܒܒܠ."),
        ]
        ev_ezra = []
        ez_vs = pot.parse_ot_book_lines(
            "Ezra", ezra_lines, report_events=ev_ezra, initial_chapter=1, max_chapter=10, initial_verse=11
        )
        self.assertEqual([o for o, _, _ in ez_vs], ["Ezra.1.11", "Ezra.2.1", "Ezra.2.2"])
        self.assertIn("fragmented_heading_numeral_skipped", {e["kind"] for e in ev_ezra})

        # 2Chr 28 transposition (23..25 printed before 16..18) + doubled numeral forward skip (`ܟܟ:` -> 20)
        chr_lines = [
            (624, 2415, "right", "ܝܕ: ܘܐܗܦܟܘܗ ܠܫܒܝܬܐ."),
            (624, 2641, "right", "ܝܗ: ܘܐܘܣܦ ܠܡܟܕܒܘ."),
            (624, 2862, "right", "ܟܓ: ܗܘ ܡܠܟܐ ܐܚܙ."),
            (624, 3447, "right", "ܟܕ: ܘܟܢܫ ܐܚܙ ܠܟܠܗܘܢ."),
            (624, 3914, "right", "ܟܗ: ܘܥܒܕ ܠܗ ܡܕܒܚܐ."),
            (624, 700, "left", "ܝܘ: ܒܗ ܒܙܒܢܐ ܗܘ ܫܕܪ."),
            (624, 926, "left", "ܝܙ: ܘܥܕܡܐ ܠܗܫܐ ܐܕܘܡܝܐ."),
            (624, 1273, "left", "ܝܚ: ܘܦܠܫܬܝܐ ܐܬܘ."),
            (624, 2415, "left", "ܟܟ: ܘܐܬܐ ܥܠܘܗܝ ܬܓܠܬ ܦܠܣܪ."),  # doubled `ܟܟ` after MS omission v.19!
            (624, 2654, "left", "ܟܐ: ܘܫܩܠ ܡܠܟܐ ܐܚܙ ܡܐܢܐ."),
        ]
        ev_chr = []
        chr_vs = pot.parse_ot_book_lines("2Chr", chr_lines, report_events=ev_chr, initial_chapter=28, max_chapter=36, initial_verse=14)
        self.assertEqual(
            [o for o, _, _ in chr_vs],
            [
                "2Chr.28.14", "2Chr.28.15", "2Chr.28.23", "2Chr.28.24", "2Chr.28.25",
                "2Chr.28.16", "2Chr.28.17", "2Chr.28.18", "2Chr.28.20", "2Chr.28.21",
            ],
        )
        self.assertIn("transposed_verse_recovered", {e["kind"] for e in ev_chr})

    def test_esther_10_4_subhead_kept_and_missing_leaf_continuation(self) -> None:
        esth_lines = [
            (722, 500, "right", "ܩܦܠܐܘܢ: ܝ."),
            (722, 600, "right", "ܐ: ܘܐܪܡܝ ܡܠܟܐ ܐܚܫܝܪܫ."),
            (722, 700, "right", "ܒ: ܘܟܠ ܥܒܕܐ ܕܚܝܠܗ."),
            (722, 800, "right", "ܓ: ܡܛܠ ܕܡܘܪܕܟܝ ܝܗܘܕܝܐ."),
            (722, 1000, "right", "ܩܦܠܐܘܢ: ܝ."),
            (722, 1100, "right", "ܕ: ܘܐܡܪ ܡܘܪܕܟܝ ܡܢ ܐܠܗܐ ܗܘܝ."),
            (722, 1200, "right", "ܗ: ܘܐܬܕܟܪܬ ܚܠܡܐ ܕܚܙܝܬ."),
        ]
        ev = []
        vs = pot.parse_ot_book_lines("Esth", esth_lines, report_events=ev, initial_chapter=10, max_chapter=16)
        self.assertEqual([o for o, _, _ in vs], ["Esth.10.1", "Esth.10.2", "Esth.10.3", "Esth.10.4", "Esth.10.5"])

        # Missing physical leaf continuation on Jer p342 -> Jer 6:19..20 -> Jer 7:1
        jer_lines = [
            (341, 3917, "left", "ܛ: ܥܠ ܗܠܝܢ ܠܐ ܐܦܩܘܕ."),
            (342, 471, "right", "ܒܝܫܬܐ ܥܠ ܥܡܐ ܗܢܐ."),
            (342, 821, "right", "ܟܟ: ܠܡܢܐ ܗܘܝܐ ܠܝ ܠܒܘܢܬܐ."),
            (342, 1284, "right", "ܟܐ: ܡܛܠ ܗܢܐ ܗܟܢܐ ܐܡܪ ܡܪܝܐ."),
            (342, 1310, "left", "ܩܦܠܐܘܢ: ܙ."),
            (342, 1495, "left", "ܐ: ܦܬܓܡܐ ܕܗܘܐ ܥܠ ܐܪܡܝܐ."),
        ]
        ev_j = []
        jvs = pot.parse_ot_book_lines("Jer", jer_lines, report_events=ev_j, initial_chapter=5, max_chapter=52, initial_verse=9)
        self.assertEqual([o for o, _, _ in jvs], ["Jer.5.9", "Jer.6.19", "Jer.6.20", "Jer.6.21", "Jer.7.1"])
        self.assertIn("missing_leaf_continuation", {e["kind"] for e in ev_j})

    def test_canonical_corrections_jsonl_text_listed_and_ms_omission(self) -> None:
        base = [
            ("1Kgs.22.22", "ܐܡܪ ܠܗ ܡܪܝܐ ܒܡܢܐ.", 505),
            ("2Kgs.1.3", "ܕܠܝܬ ܐܠܗܐ ܒܝܣܪܝܠ.", 506),
            ("Ruth.4.18", "ܦܪܨ ܐܘܠܕ ܠܚܨܪܘܢ. ܠܥܡܝܢܕܒ.", 381),
        ]
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "test.corrections.jsonl"
            ops = [
                {
                    "op": "text",
                    "volume": "vol1",
                    "osis": "Ruth.4.18",
                    "pdf_page": 381,
                    "before": "ܦܪܨ ܐܘܠܕ ܠܚܨܪܘܢ. ܠܥܡܝܢܕܒ.",
                    "after": "ܦܪܨ ܐܘܠܕ ܠܚܨܪܘܢ.",
                    "split_into": {
                        "osis": "Ruth.4.19",
                        "after_osis": "Ruth.4.18",
                        "pdf_page": 381,
                        "text": "ܚܨܪܘܢ ܐܘܠܕ ܠܐܪܡ: ܐܪܡ ܐܘܠܕ ܠܥܡܝܢܕܒ.",
                    },
                    "rule": "cross-column-merge-split",
                    "why": "test split",
                },
                {
                    "op": "listed",
                    "volume": "vol1",
                    "kind": "missing-leaf-restoration",
                    "osis": "1Kgs.22.23",
                    "after_osis": "1Kgs.22.22",
                    "was": "missing leaf",
                    "was-none": True,
                    "now": "ܘܗܫܐ ܗܐ ܝܗܒ ܡܪܝܐ ܪܘܚܐ ܕܫܘܩܪܐ.",
                    "pdf_page": 237,
                    "why": "restored from Urmia 1913",
                },
                {
                    "op": "listed",
                    "volume": "vol1",
                    "kind": "missing-leaf-restoration",
                    "osis": "2Kgs.1.3",
                    "prepend": True,
                    "was": "truncated opening",
                    "was-none": False,
                    "now": "ܘܡܠܐܟܗ ܕܡܪܝܐ ܐܡܪ ܠܐܠܝܐ: ܡܢ ܒܠܝ",
                    "pdf_page": 506,
                    "why": "prepend opening clause from Urmia 1913",
                },
                {
                    "op": "listed",
                    "volume": "vol1",
                    "kind": "ms-omission",
                    "osis": "1Chr.2-28",
                    "was": "genuine ancient MS omission",
                    "now": "",
                    "why": "confirmed by Urmia 1913 notice",
                },
            ]
            cpath.write_text("\n".join(json.dumps(o, ensure_ascii=False) for o in ops) + "\n", encoding="utf-8")
            loaded = pot.load_corrections_jsonl(cpath)
            patched, stats = pot.apply_corrections_jsonl(base, loaded, volume="vol1")

        self.assertEqual(stats["text_ops_applied"], 1)
        self.assertEqual(stats["listed_restorations_applied"], 2)
        self.assertEqual(stats["documented_omissions"], 1)
        self.assertEqual(stats["unmatched_ops"], [])
        self.assertEqual(
            [o for o, _, _ in patched],
            ["1Kgs.22.22", "1Kgs.22.23", "2Kgs.1.3", "Ruth.4.18", "Ruth.4.19"],
        )
        by_o = {o: t for o, t, _ in patched}
        self.assertIn("ܘܡܠܐܟܗ ܕܡܪܝܐ", by_o["2Kgs.1.3"])
        self.assertIn("ܕܠܝܬ ܐܠܗܐ ܒܝܣܪܝܠ.", by_o["2Kgs.1.3"])
        self.assertEqual(by_o["Ruth.4.19"], "ܚܨܪܘܢ ܐܘܠܕ ܠܐܪܡ: ܐܪܡ ܐܘܠܕ ܠܥܡܝܢܕܒ.")


class TestCommittedMosulOtOutputs(unittest.TestCase):
    def test_committed_ot_tsvs_corrections_and_qa_report(self) -> None:
        ot1 = REPO / "cc0" / "scripture" / "syriac-peshitta" / "peshitta-ot1-mosul1887.tsv"
        ot2 = REPO / "cc0" / "scripture" / "syriac-peshitta" / "peshitta-ot2-mosul1888.tsv"
        corr = REPO / "cc0" / "scripture" / "syriac-peshitta" / "peshitta-ot-mosul.corrections.jsonl"
        qa = HERE / "data" / "mosul-ot-qa-report.json"

        for path in (ot1, ot2, corr, qa):
            self.assertTrue(path.is_file(), f"Missing expected artifact: {path}")
            # Strictly under 5 MiB open-source repo file-size cap
            self.assertLess(path.stat().st_size, 5 * 1024 * 1024, f"{path.name} exceeds 5 MiB cap")

        # Validate canonical corrections.jsonl schema
        ops = pot.load_corrections_jsonl(corr)
        self.assertGreaterEqual(len(ops), 80)
        for op in ops:
            self.assertIn(op["op"], ("text", "listed"))
            self.assertTrue(op.get("why"))

        # Read both TSVs and verify uniqueness, book count, Syriac content, and key restorations
        all_rows = []
        seen = set()
        for p in (ot1, ot2):
            for raw in p.read_text(encoding="utf-8").splitlines():
                if not raw.strip() or raw.startswith("#"):
                    continue
                osis, txt, pg_s = raw.split("\t")
                self.assertNotIn(osis, seen, f"Duplicate OSIS ref: {osis}")
                seen.add(osis)
                self.assertGreater(sn.syriac_char_count(txt), 0, f"{osis} has no Syriac characters")
                all_rows.append((osis, txt, int(pg_s)))

        books = {o.split(".")[0] for o, _, _ in all_rows}
        self.assertEqual(len(books), 46)
        self.assertEqual(books, set(pot.ALL_OT_BOOKS))
        self.assertGreater(len(all_rows), 27000)

        # Verify restored missing leaves & cross-column merge splits
        for ref in (
            "Gen.1.1", "Ruth.4.19", "1Kgs.22.23", "1Kgs.22.53", "2Kgs.1.1", "2Kgs.1.2", "2Kgs.1.3",
            "Ps.150.6", "Jer.5.10", "Jer.6.1", "Jer.6.19", "Lam.5.22", "Bar.1.1", "Bar.6.1",
            "Dan.13.1", "Dan.14.42", "Esth.16.24", "Mal.1.4", "1Macc.1.1", "2Macc.15.39",
        ):
            self.assertIn(ref, seen, f"Expected key OT/Deuterocanon verse missing: {ref}")

        # Verify QA report shows 1,389 pages, 46 books, 0 missing chapters, 0 unmatched ops, 0 short verses
        rep = json.loads(qa.read_text(encoding="utf-8"))
        self.assertEqual(rep["pages_parsed"], 1389)
        self.assertEqual(rep["vol1_pages"], 710)
        self.assertEqual(rep["vol2_pages"], 679)
        self.assertEqual(rep["books_parsed"], 46)
        self.assertEqual(rep["vol1_corrections"]["unmatched_ops"], [])
        self.assertEqual(rep["vol2_corrections"]["unmatched_ops"], [])
        self.assertEqual(rep["audit"]["short_verses"], [])
        self.assertGreater(rep["audit"]["overall_syriac_density"], 0.999)
        for brow in rep["audit"]["by_book"]:
            self.assertEqual(brow["missing_chapters"], [], f"{brow['book']} missing chapters")


class TestPublishedTextIsSyriac(unittest.TestCase):
    """On 23 December 2026, 30 published verses held a letter of another alphabet, and seven a page's heading or number."""

    def test_no_foreign_letter_and_no_page_heading(self) -> None:
        for rel in ("cc0/scripture/syriac-peshitta/peshitta-ot1-mosul1887.tsv", "cc0/scripture/syriac-peshitta/peshitta-ot2-mosul1888.tsv", "data/scripture/peshitta-nt-mosul1891.tsv"):
            for line in (REPO / rel).read_text(encoding="utf-8").splitlines():
                if line.startswith("#"):
                    continue
                osis, text, _ = line.split("\t")
                foreign = [c for c in text if not "\u0700" <= c <= "\u074f" and unicodedata.category(c)[0] in "LN" or unicodedata.category(c) == "Mc"]
                self.assertEqual(foreign, [], osis)
                plain = sn.strip_diacritics(text)
                self.assertNotRegex(plain, "ܣܦܪܐ ܕܬܢܝܢ ܢܡܘ|ܩܦܠܐܘܢ\\s*[:.]|ܡܙܡܘܪܐ\\s*:\\s*[ܐ-ܬ]{1,4}\\.", osis)


if __name__ == "__main__":
    unittest.main()
