#!/usr/bin/env python3
"""Offline unit tests for cc0/pipelines/historic-books/ ingestion pipeline.

Verifies:
  - Clean sectioning across ThML, Project Gutenberg, IA OCR, and HTML bundle parsers
  - Zero Project Gutenberg / CCEL / Logos / Google Books boilerplate leakage
  - Valid age_id ("reformation"), track ("anabaptist"), date_start/date_end/century (16-17)
  - Zero copyrighted edition contamination (dual-jurisdiction PD <=1930 US / <=1955 EU-UK death + hard denylist)
  - Canonical OSIS Scripture citation extraction
  - Deterministic early_christian points & andcross-book/1 schema/hash compliance
  - Pinned integrity of sources_reformation.json and ocr_queue_reformation.json
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from licensing import (  # noqa: E402
    LicensingError,
    assert_clean_manifest,
    scan_text_contamination,
    validate_source_entry,
)
from normalize import (  # noqa: E402
    build_andcross_book_records,
    build_early_christian_points,
    compute_andcross_book_hashes,
    write_jsonl_gz,
)
from parsers import parse_source, strip_gutenberg_envelope  # noqa: E402
from scripture import extract_scripture_refs, normalize_osis_attr  # noqa: E402


class TestLicensingGuards(unittest.TestCase):
    def _base_entry(self, **overrides):
        e = {
            "id": "sample-work",
            "work_id": "sample-work",
            "title": "Sample Treatise",
            "author": "John Sample",
            "author_short": "Sample",
            "age_id": "reformation",
            "date_start": 1650,
            "date_end": 1650,
            "century": 17,
            "language": "en",
            "is_original": False,
            "format": "gutenberg",
            "url": "https://example.org/sample.txt",
            "local_file": "pg/sample.txt",
            "edition": "London: 1850",
            "translator": "Henry Translator",
            "editor": "Henry Translator",
            "pub_year": 1850,
            "death_year": 1890,
            "license": "pd-gutenberg",
        }
        e.update(overrides)
        return e

    def test_valid_dual_jurisdiction_pd_passes(self):
        self.assertEqual(validate_source_entry(self._base_entry()), [])

    def test_rejects_post_1930_us_pub_year(self):
        errs = validate_source_entry(self._base_entry(pub_year=1931))
        self.assertTrue(any("1931" in e for e in errs))

    def test_rejects_post_1955_eu_death_year(self):
        errs = validate_source_entry(self._base_entry(death_year=1956))
        self.assertTrue(any("1956" in e for e in errs))

    def test_rejects_nc_or_nd_license(self):
        errs = validate_source_entry(self._base_entry(license="cc-by-nc-4.0"))
        self.assertTrue(any("disallowed license" in e for e in errs))

    def test_rejects_all_blacklisted_modern_editions(self):
        forbidden_cases = [
            {"translator": "Ford Lewis Battles", "edition": "Westminster 1960"},
            {"edition": "Luther's Works American Edition, Fortress Press"},
            {"translator": "J. I. Packer and O. R. Johnston"},
            {"edition": "Banner of Truth Paperback"},
            {"edition": "Herald Press Classics of the Radical Reformation"},
            {"url": "https://gameo.org/index.php?title=Menno"},
            {"translator": "A. J. Krailsheimer"},
            {"editor": "Louis Lafuma"},
            {"translator": "John K. Ryan", "edition": "Image Books 1950"},
            {"translator": "Mildred Whitney Stillman"},
            {"translator": "Theodore G. Tappert"},
            {"editor": "Kolb-Wengert"},
            {"translator": "George Musgrave Giger", "editor": "James T. Dennison"},
            {"translator": "Kieran Kavanaugh & Otilio Rodriguez"},
            {"translator": "E. Allison Peers"},
            {"translator": "Theodore Graebner"},
            {"translator": "Robert E. Smith", "title": "Luther's Little Instruction Book"},
            {"translator": "Stan Reeves", "edition": "Founders Press 2017"},
        ]
        for case in forbidden_cases:
            with self.subTest(case=case):
                errs = validate_source_entry(self._base_entry(**case))
                self.assertTrue(len(errs) > 0, f"Expected rejection for {case}")

    def test_rejects_boilerplate_leakage_in_text(self):
        bad_samples = [
            "*** START OF THE PROJECT GUTENBERG EBOOK PILGRIM ***",
            "[Transcriber's Note: This is 'Part 1' of the work.]",
            "This text was prepared by Logos Research Systems, Inc.",
            "Produced by Jane Doe and the Online Distributed Proofreading Team at pgdp.net",
            "Digitized by the Internet Archive in 2009",
            "Translated by E. Allison Peers from P. Silverio de Santa Teresa",
            "From Luther's Small Catechism for noncommercial personal use",
        ]
        for sample in bad_samples:
            with self.subTest(sample=sample[:40]):
                hits = scan_text_contamination(sample)
                self.assertTrue(len(hits) > 0, f"Expected leak detection for {sample!r}")

    def test_committed_reformation_manifest_is_100_percent_clean_and_pinned(self):
        manifest_path = HERE / "sources_reformation.json"
        manifest = json.loads(manifest_path.read_text("utf-8"))
        assert_clean_manifest(manifest)

        sources = manifest["sources"]
        self.assertGreaterEqual(len(sources), 45)
        ids = set()
        anabaptist_ids = set()
        for entry in sources:
            sid = entry["id"]
            self.assertNotIn(sid, ids, f"Duplicate source id {sid}")
            ids.add(sid)
            self.assertEqual(entry["age_id"], "reformation")
            self.assertIn(entry["century"], (16, 17))
            self.assertIsInstance(entry.get("sha256"), str)
            self.assertEqual(len(entry["sha256"]), 64, f"{sid}: sha256 not pinned")
            self.assertGreater(int(entry.get("bytes", 0)), 0, f"{sid}: bytes not pinned")
            if entry.get("track") == "anabaptist":
                anabaptist_ids.add(sid)

        # Verify flagship Bunyan Part 1 + 2 metadata
        bunyan = next(s for s in sources if s["id"] == "bunyan-pilgrims-progress")
        self.assertEqual(bunyan["date_start"], 1678)
        self.assertEqual(bunyan["date_end"], 1684)
        self.assertEqual(bunyan["century"], 17)

        # Verify Anabaptist parallel shelf works carry track: "anabaptist"
        for required_ana in ("menno-simons-works", "dirk-philips-enchiridion", "martyrs-mirror", "schleitheim-confession"):
            self.assertIn(required_ana, anabaptist_ids)

    def test_committed_ocr_queue_has_valid_pd_metadata(self):
        queue_path = HERE / "ocr_queue_reformation.json"
        data = json.loads(queue_path.read_text("utf-8"))
        items = data.get("queue", [])
        self.assertGreaterEqual(len(items), 3)
        for item in items:
            self.assertEqual(item["age_id"], "reformation")
            self.assertIn(item["century"], (16, 17))
            self.assertLessEqual(item["pub_year"], 1930)
            self.assertLessEqual(item["death_year"], 1955)
            self.assertTrue(item["pdf_url"].startswith("https://archive.org/download/"))


class TestScriptureExtraction(unittest.TestCase):
    def test_arabic_and_roman_citations(self):
        text = "See Rom. 8:28, 1 Cor. 13:4-7, Song iv. 8, Matt. xii. 20, and Ps. xxiii. 1-3."
        refs = extract_scripture_refs(text)
        self.assertEqual(refs, ["Rom.8.28", "1Cor.13.4-1Cor.13.7", "Song.4.8", "Matt.12.20", "Ps.23.1-Ps.23.3"])

    def test_thml_osis_normalization(self):
        self.assertEqual(normalize_osis_attr("Bible:John.3.16-John.3.17"), ["John.3.16-John.3.17"])
        self.assertEqual(normalize_osis_attr("Rom.5.1-2"), ["Rom.5.1-Rom.5.2"])

    def test_avoids_lowercase_false_positives(self):
        refs = extract_scripture_refs("There is 1 reason in 1520 to mark 2 points and do a job 3 times.")
        self.assertEqual(refs, [])


class TestParsersAndNormalizers(unittest.TestCase):
    def test_gutenberg_strips_envelope_and_transcriber_notes(self):
        raw = (
            "The Project Gutenberg eBook of Sample Work\n"
            "*** START OF THE PROJECT GUTENBERG EBOOK SAMPLE WORK ***\n\n"
            "Produced by Volunteers at pgdp.net\n\n"
            "[Transcriber's Note: This is 'Part 1' of the work. Archaic spelling kept.]\n\n"
            "CHAPTER I\n\n"
            "Grace abounds to the chief of sinners (Rom. 5:20).\n\n"
            "PART II\n\n"
            "Christiana and Great-heart walked onward toward the Celestial City.\n\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK SAMPLE WORK ***\n"
            "Full Project Gutenberg-tm License...\n"
        )
        stripped = strip_gutenberg_envelope(raw)
        self.assertNotIn("START OF THE PROJECT GUTENBERG", stripped)
        self.assertNotIn("Transcriber's Note", stripped)
        self.assertNotIn("END OF THE PROJECT GUTENBERG", stripped)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.txt"
            p.write_text(raw, encoding="utf-8")
            entry = {
                "id": "bunyan-test",
                "work_id": "bunyan-test",
                "title": "Sample Pilgrim",
                "author": "John Bunyan",
                "author_short": "Bunyan",
                "age_id": "reformation",
                "date_start": 1678,
                "date_end": 1684,
                "century": 17,
                "language": "en",
                "is_original": True,
                "format": "gutenberg",
                "url": "https://example.org/pg.txt",
                "edition": "1678/1684",
                "pub_year": 1684,
                "death_year": 1688,
                "license": "pd-gutenberg",
                "parser_config": {},
            }
            blocks = parse_source(p, entry)
            joined = " ".join(b.text for b in blocks)
            self.assertIn("Christiana and Great-heart", joined)
            self.assertNotIn("Transcriber", joined)
            self.assertNotIn("Project Gutenberg", joined)
            self.assertEqual(scan_text_contamination(joined), [])

            points, stats = build_early_christian_points(entry, blocks)
            self.assertEqual(stats["age_id"], "reformation")
            self.assertEqual(stats["century"], 17)
            self.assertEqual(stats["scripture_refs"], 1)
            ids = [r["id"] for r in points]
            self.assertEqual(ids, sorted(ids))
            self.assertTrue(any(r["payload"].get("record") == "volume" for r in points))

            # Verify andcross-book/1 schema & canonical hash recomputation
            book_recs, meta = build_andcross_book_records(entry, blocks)
            self.assertEqual(meta["contract"], "andcross-book/1")
            self.assertEqual(len(book_recs), len(blocks))
            for r in book_recs:
                hc, h = compute_andcross_book_hashes(r)
                self.assertEqual(r["h_corrected"], hc)
                self.assertEqual(r["h"], h)
                self.assertEqual(r["id"], f"{r['volume']}:{r['ccel_id']}")

            gz_path = Path(td) / "out.points.jsonl.gz"
            nbytes, sha1 = write_jsonl_gz(gz_path, points)
            nbytes2, sha2 = write_jsonl_gz(gz_path, points)
            self.assertEqual((nbytes, sha1), (nbytes2, sha2))
            with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
                lines = [json.loads(line) for line in fh if line.strip()]
            self.assertEqual(len(lines), len(points))

    def test_thml_parallel_table_extraction_and_notes(self):
        xml_text = """<?xml version="1.0" encoding="UTF-8"?>
<ThML>
  <ThML.head><generalInfo><comments>Editorial note</comments></generalInfo></ThML.head>
  <ThML.body>
    <div1 id="iv" title="Reformed">
      <div2 id="iv.vi" title="Heidelberg Catechism">
        <table>
          <tr><td>Frage 1.</td><td>Question 1.</td></tr>
          <tr><td>Was ist dein einiger Trost?<note n="1">Röm. 14:8</note></td>
              <td>What is thy only comfort? (<scripRef osisRef="Bible:Rom.14.8">Rom. 14:8</scripRef>)</td></tr>
        </table>
      </div2>
    </div1>
  </ThML.body>
</ThML>"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "schaff.xml"
            p.write_text(xml_text, encoding="utf-8")
            en_blocks = parse_source(p, {"format": "thml", "language": "en", "parser_config": {"div_ids": ["iv.vi"], "table_col": 1}})
            de_blocks = parse_source(p, {"format": "thml", "language": "de", "parser_config": {"div_ids": ["iv.vi"], "table_col": 0}})
            self.assertTrue(any("only comfort" in b.text for b in en_blocks))
            self.assertTrue(any("Rom.14.8" in b.scripture_refs for b in en_blocks))
            self.assertTrue(any("einiger Trost" in b.text for b in de_blocks))
            self.assertTrue(any(b.block_type == "note" for b in de_blocks))

    def test_ia_ocr_slicing_and_hyphen_rejoin(self):
        raw = (
            "PREFACE TO IGNORE\n\n"
            "THE BRUISED REED\n\n"
            "48 THE BRUISED REED\n\n"
            "A bruised reed shall he not break (Matt. xii. 20), for his mer-\n"
            "ciful heart cherisheth the weak.\n\n"
            "THE SWORD OF THE WICKED\n\n"
            "Next treatise should be excluded.\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sibbes.txt"
            p.write_text(raw, encoding="utf-8")
            blocks = parse_source(
                p,
                {
                    "format": "ia_ocr",
                    "language": "en",
                    "parser_config": {
                        "start_regex": r"THE BRUISED REED",
                        "end_regex": r"THE SWORD OF THE WICKED",
                        "running_header_patterns": [r"^\d+\s+THE BRUISED REED$"],
                    },
                },
            )
            joined = " ".join(b.text for b in blocks)
            self.assertIn("merciful heart", joined)
            self.assertNotIn("PREFACE TO IGNORE", joined)
            self.assertNotIn("Next treatise", joined)
            self.assertNotIn("48 THE BRUISED REED", joined)
            self.assertTrue(any("Matt.12.20" in b.scripture_refs for b in blocks))

    def test_normalizer_rejects_contaminated_block(self):
        from parsers import ParsedBlock

        entry = {
            "id": "bad-test",
            "work_id": "bad-test",
            "title": "Bad",
            "author": "Author",
            "author_short": "Author",
            "age_id": "reformation",
            "date_start": 1650,
            "date_end": 1650,
            "century": 17,
            "language": "en",
            "is_original": False,
            "edition": "1850",
            "pub_year": 1850,
            "death_year": 1890,
            "license": "pd",
            "url": "https://example.org",
        }
        blocks = [ParsedBlock(block_id="p1", block_type="paragraph", text="Translated by E. Allison Peers.")]
        with self.assertRaises(LicensingError):
            build_early_christian_points(entry, blocks, strict_hygiene=True)


if __name__ == "__main__":
    unittest.main()
