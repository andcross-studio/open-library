#!/usr/bin/env python3
"""Offline unit tests for Track 3B (18th–19th c. Awakenings, Reference Classics & Pre-1931 Worldwide-PD Wave).

Enforces:
  - Strict Dual-Jurisdiction Worldwide Public Domain Gate:
      US publication <= 1930 (orig_pub_year & pub_year)
      AND EU/UK 70 years p.m.a. (author_death_year, translator_death_year, editor_death_year <= 1955)
  - Hard copyright-trap denylist (Oswald Chambers estate, C.S. Lewis, Dietrich Bonhoeffer,
    Watchman Nee, Kierkegaard Lowrie/Hong/Hollander, Barth/Bavinck EN, Thérèse T. N. Taylor 1912,
    R. M. French Way of a Pilgrim, Stewart Schleiermacher, Yale Edwards, Outler Wesley, etc.)
  - Canonical age_id alignment with packages/andcross-ages/src/ages.ts + stream_id/streams tags
  - DocSouth TEI.2 parser, CCEL image-stub rejection, and Matthew Henry 66/66 Bible book verification
  - Pinned integrity of sources_awakenings_c18_c19.json & ocr_queue_awakenings_c18_c19.json
  - Resource registry routing and CC BY-SA license isolation in series-data/content/resources.json
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ingest_awakenings_c18_c19 import (  # noqa: E402
    CANONICAL_66_BOOKS,
    LEGACY_PREVIOUSLY_MISSING_16,
    verify_matthew_henry_66_books,
    write_catalog_sqlite,
)
from licensing import (  # noqa: E402
    MAX_EU_DEATH_YEAR,
    MAX_US_PUB_YEAR,
    assert_clean_manifest,
    scan_text_contamination,
    validate_source_entry,
)
from normalize import build_early_christian_points, write_jsonl_gz  # noqa: E402
from parsers import parse_source  # noqa: E402


class TestTrack3BWorldwidePDGate(unittest.TestCase):
    def _base_entry(self, **overrides):
        e = {
            "id": "sample-awakening",
            "work_id": "sample-awakening",
            "resource_id": "book:sample-awakening",
            "title": "Sample Revival Treatise",
            "author": "Jane Sample",
            "author_short": "Sample",
            "age_id": "awakenings",
            "stream_id": "wesleyan-holiness",
            "streams": ["wesleyan-holiness", "revivalism"],
            "date_start": 1843,
            "date_end": 1843,
            "century": 19,
            "language": "en",
            "is_original": True,
            "format": "gutenberg",
            "url": "https://example.org/sample.txt",
            "local_file": "pg/sample.txt",
            "edition": "New York: 1843",
            "translator": None,
            "editor": None,
            "orig_pub_year": 1843,
            "pub_year": 1843,
            "author_death_year": 1874,
            "translator_death_year": None,
            "editor_death_year": None,
            "death_year": 1874,
            "license": "pd-gutenberg",
        }
        e.update(overrides)
        return e

    def test_strict_worldwide_pd_passes_valid_entry(self):
        self.assertEqual(validate_source_entry(self._base_entry(), require_explicit_pd_fields=True), [])

    def test_enforces_us_pub_year_cutoff_1930(self):
        for field in ("pub_year", "orig_pub_year"):
            with self.subTest(field=field):
                errs = validate_source_entry(
                    self._base_entry(**{field: MAX_US_PUB_YEAR + 1}),
                    require_explicit_pd_fields=True,
                )
                self.assertTrue(any("1931" in e for e in errs), f"Expected rejection for {field}=1931")

    def test_enforces_eu_death_year_cutoff_1955_across_all_roles(self):
        for field in ("death_year", "author_death_year", "translator_death_year", "editor_death_year"):
            with self.subTest(field=field):
                errs = validate_source_entry(
                    self._base_entry(**{field: MAX_EU_DEATH_YEAR + 1}),
                    require_explicit_pd_fields=True,
                )
                self.assertTrue(any("1956" in e for e in errs), f"Expected rejection for {field}=1956")

    def test_requires_explicit_author_translator_and_stream_metadata(self):
        errs_no_author_death = validate_source_entry(
            self._base_entry(author_death_year=None), require_explicit_pd_fields=True
        )
        self.assertTrue(any("author_death_year" in e for e in errs_no_author_death))

        errs_no_trans_death = validate_source_entry(
            self._base_entry(translator="Some Translator", translator_death_year=None),
            require_explicit_pd_fields=True,
        )
        self.assertTrue(any("translator_death_year" in e for e in errs_no_trans_death))

        errs_no_stream = validate_source_entry(
            self._base_entry(stream_id="", streams=[]), require_explicit_pd_fields=True
        )
        self.assertTrue(any("stream_id" in e for e in errs_no_stream))
        self.assertTrue(any("streams" in e for e in errs_no_stream))

    def test_enforces_canonical_age_boundaries(self):
        # 1706 belongs to reformation [1453, 1730), not awakenings
        errs = validate_source_entry(
            self._base_entry(age_id="awakenings", date_start=1706, date_end=1721, orig_pub_year=1706, pub_year=1721),
            require_explicit_pd_fields=True,
        )
        self.assertTrue(any("outside canonical" in e for e in errs))

        # 1875 belongs to pentecostal [1867, present), not awakenings
        errs2 = validate_source_entry(
            self._base_entry(age_id="awakenings", date_start=1875, date_end=1875, orig_pub_year=1875, pub_year=1875),
            require_explicit_pd_fields=True,
        )
        self.assertTrue(any("outside canonical" in e for e in errs2))

    def test_rejects_all_track3b_copyright_traps(self):
        traps = [
            {"title": "My Utmost for His Highest", "author": "Oswald Chambers", "editor": "Biddy Chambers"},
            {"author": "C. S. Lewis", "title": "Spirits in Bondage", "pub_year": 1919, "author_death_year": 1963, "death_year": 1963},
            {"author": "Dietrich Bonhoeffer", "title": "The Cost of Discipleship"},
            {"author": "Watchman Nee", "title": "The Spiritual Man"},
            {"author": "Søren Kierkegaard", "translator": "Walter Lowrie"},
            {"author": "Søren Kierkegaard", "translator": "Howard V. Hong & Edna H. Hong"},
            {"author": "Søren Kierkegaard", "translator": "Lee M. Hollander", "pub_year": 1923, "translator_death_year": 1972, "death_year": 1972},
            {"author": "Karl Barth", "title": "Church Dogmatics"},
            {"author": "Herman Bavinck", "translator": "John Vriend", "editor": "John Bolt"},
            {"author": "Thérèse of Lisieux", "translator": "T. N. Taylor", "pub_year": 1912, "translator_death_year": 1963, "death_year": 1963},
            {"title": "The Way of a Pilgrim", "translator": "R. M. French", "pub_year": 1930, "translator_death_year": 1969, "death_year": 1969},
            {"author": "Friedrich Schleiermacher", "editor": "James S. Stewart", "pub_year": 1928, "editor_death_year": 1990, "death_year": 1990},
            {"author": "Jonathan Edwards", "edition": "Yale University Press Works of Jonathan Edwards"},
            {"author": "John Wesley", "editor": "Albert C. Outler"},
            {"title": "The Philokalia", "translator": "Kallistos Ware & Philip Sherrard"},
            {"author": "George Whitefield", "editor": "Iain H. Murray", "edition": "Banner of Truth 1960"},
            {"author": "Louis Berkhof", "title": "Systematic Theology", "author_death_year": 1957, "death_year": 1957},
        ]
        for trap in traps:
            with self.subTest(trap=trap):
                errs = validate_source_entry(self._base_entry(**trap), require_explicit_pd_fields=True)
                self.assertTrue(len(errs) > 0, f"Copyright trap MUST be rejected: {trap}")

    def test_committed_awakenings_manifest_passes_strict_worldwide_pd_gate(self):
        manifest_path = HERE / "sources_awakenings_c18_c19.json"
        manifest = json.loads(manifest_path.read_text("utf-8"))
        assert_clean_manifest(manifest, require_explicit_pd_fields=True)

        sources = manifest["sources"]
        self.assertGreaterEqual(len(sources), 70)

        seen_ids = set()
        for entry in sources:
            sid = entry["id"]
            self.assertNotIn(sid, seen_ids, f"Duplicate id {sid}")
            seen_ids.add(sid)
            # Every entry must be SHA-256 pinned
            self.assertEqual(len(entry.get("sha256", "")), 64, f"{sid}: missing 64-hex sha256")
            self.assertGreater(int(entry.get("bytes", 0)), 0, f"{sid}: missing positive byte count")
            # Explicit Worldwide PD numeric bounds
            self.assertLessEqual(entry["orig_pub_year"], MAX_US_PUB_YEAR)
            self.assertLessEqual(entry["pub_year"], MAX_US_PUB_YEAR)
            self.assertLessEqual(entry["author_death_year"], MAX_EU_DEATH_YEAR)
            self.assertLessEqual(entry["death_year"], MAX_EU_DEATH_YEAR)
            if entry.get("translator_death_year") is not None:
                self.assertLessEqual(entry["translator_death_year"], MAX_EU_DEATH_YEAR)
            if entry.get("editor_death_year") is not None:
                self.assertLessEqual(entry["editor_death_year"], MAX_EU_DEATH_YEAR)
            self.assertIn(entry["age_id"], ("reformation", "awakenings", "pentecostal"))
            self.assertTrue(entry["stream_id"])
            self.assertTrue(entry["streams"])

        # Flagship required works check
        required_ids = (
            "henry-mhc-vol1", "henry-mhc-vol2", "henry-mhc-vol3",
            "henry-mhc-vol4", "henry-mhc-vol5", "henry-mhc-vol6",
            "schaff-hcc-vol1", "schaff-hcc-vol8",
            "schaff-creeds-vol1", "schaff-creeds-vol3",
            "edwards-religious-affections", "edwards-freedom-of-the-will", "edwards-sinners", "brainerd-life-and-diary",
            "wesley-sermons", "wesley-journal", "wesley-christian-perfection", "wesley-nt-notes",
            "whitefield-sermons", "wilberforce-practical-view", "allen-life-and-gospel-labours",
            "spurgeon-treasury-of-david-vol1", "spurgeon-treasury-of-david-vol7",
            "spurgeon-lectures-to-my-students-s1", "spurgeon-morning-and-evening", "spurgeon-all-of-grace",
            "finney-lectures-on-revivals", "finney-memoirs",
            "palmer-way-of-holiness", "simpson-fourfold-gospel",
            "moody-secret-power", "moody-prevailing-prayer", "moody-way-to-god",
            "torrey-how-to-pray", "torrey-person-work-holy-spirit",
            "hodge-systematic-theology-vol1", "hodge-systematic-theology-vol3", "hodge-way-of-life",
            "ryle-holiness", "muller-narrative-part1", "taylor-retrospect", "paton-autobiography-vol1",
            "therese-histoire-dune-ame-fr",
            "newman-apologia-pro-vita-sua", "newman-development-of-doctrine",
            "murray-abide-in-christ", "murray-humility", "murray-absolute-surrender", "murray-school-of-prayer",
            "chesterton-orthodoxy", "chesterton-heretics",
            "machen-christianity-and-liberalism", "vos-teaching-of-jesus-kingdom",
        )
        for req in required_ids:
            self.assertIn(req, seen_ids, f"Missing required Track 3B work {req}")

    def test_ocr_queue_unavailable_items_are_valid_pd(self):
        queue_path = HERE / "ocr_queue_awakenings_c18_c19.json"
        data = json.loads(queue_path.read_text("utf-8"))
        items = data.get("queue", [])
        self.assertGreaterEqual(len(items), 3)
        for item in items:
            self.assertLessEqual(item["pub_year"], MAX_US_PUB_YEAR)
            self.assertLessEqual(item["death_year"], MAX_EU_DEATH_YEAR)
            self.assertTrue(item.get("reason"))


class TestTrack3BParsersAndMHC66(unittest.TestCase):
    def test_docsouth_tei_parser_strips_doctype_and_extracts_refs(self):
        xml = """<!DOCTYPE TEI.2 SYSTEM "http://docsouth.unc.edu/dtds/teixlite.dtd" [
<!ENTITY allentp SYSTEM "allentp.jpg" NDATA jpeg>
]>
<TEI.2>
  <teiHeader><fileDesc><titleStmt><title>Life of Richard Allen</title></titleStmt></fileDesc></teiHeader>
  <text>
    <body>
      <div1 type="text" id="main">
        <head>LIFE AND GOSPEL LABOURS</head>
        <p><pb id="p1" n="1"/>I was born in the year of our Lord 1760, and trusted in Rom. 8:28.</p>
        <p>The Lord blessed our preaching of Matt. 28:19&mdash;20.</p>
      </div1>
    </body>
  </text>
</TEI.2>"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "allen.xml"
            p.write_text(xml, encoding="utf-8")
            blocks = parse_source(p, {"format": "tei_docsouth", "language": "en"})
            self.assertEqual(len(blocks), 3)
            self.assertEqual(blocks[0].block_type, "heading")
            self.assertIn("Rom.8.28", blocks[1].scripture_refs)
            self.assertEqual(scan_text_contamination(" ".join(b.text for b in blocks)), [])

    def test_thml_parser_rejects_ccel_page_image_stub(self):
        stub = """<?xml version="1.0" encoding="UTF-8"?>
<ThML>
  <ThML.body>
    <div1 id="i" title="Psalm I">
      <p id="i-p1"><img alt="Image of page 1" src="/png/001.png"/></p>
      <p id="i-p2"><img alt="Image of page 2" src="/png/002.png"/></p>
    </div1>
  </ThML.body>
</ThML>"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "stub.xml"
            p.write_text(stub, encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_source(p, {"format": "thml", "language": "en"})

    def test_matthew_henry_66_book_verifier_passes_complete_and_fails_partial(self):
        with tempfile.TemporaryDirectory() as td:
            pts_dir = Path(td) / "points"
            pts_dir.mkdir()
            # Split all 66 books cleanly across 6 volumes
            chunks = [
                CANONICAL_66_BOOKS[0:5],
                CANONICAL_66_BOOKS[5:17],
                CANONICAL_66_BOOKS[17:22],
                CANONICAL_66_BOOKS[22:39],
                CANONICAL_66_BOOKS[39:43],
                CANONICAL_66_BOOKS[43:66],
            ]
            for vol_idx, books in enumerate(chunks, start=1):
                recs = []
                for osis, name in books:
                    recs.append({
                        "id": f"henry-mhc-vol{vol_idx}:{osis}.p1",
                        "payload": {
                            "kind": "passage",
                            "div_titles": [name, "Chapter 1"],
                            "text": f"Commentary on {name} chapter 1.",
                        },
                        "vectors": {},
                    })
                write_jsonl_gz(pts_dir / f"henry-mhc-vol{vol_idx}.points.jsonl.gz", recs)

            res = verify_matthew_henry_66_books(pts_dir)
            self.assertTrue(res["complete_66_of_66"])
            self.assertEqual(res["books_present"], 66)
            self.assertEqual(res["books_missing"], [])
            self.assertTrue(res["previously_missing_16_repaired"])
            for b in LEGACY_PREVIOUSLY_MISSING_16:
                self.assertEqual(res["previously_missing_16_counts"][b], 1)

            # Now drop 2Sam from vol 2 and confirm verifier flags it
            vol2_partial = [
                {
                    "id": f"henry-mhc-vol2:{osis}.p1",
                    "payload": {"kind": "passage", "div_titles": [name], "text": "Text"},
                    "vectors": {},
                }
                for osis, name in chunks[1]
                if osis != "2Sam"
            ]
            write_jsonl_gz(pts_dir / "henry-mhc-vol2.points.jsonl.gz", vol2_partial)
            res2 = verify_matthew_henry_66_books(pts_dir)
            self.assertFalse(res2["complete_66_of_66"])
            self.assertEqual(res2["books_missing"], ["2Sam"])
            self.assertFalse(res2["previously_missing_16_repaired"])

    def test_sqlite_catalog_and_resources_json_registration(self):
        manifest = json.loads((HERE / "sources_awakenings_c18_c19.json").read_text("utf-8"))
        # Verify CC BY-SA 4.0 license isolation directly in manifest
        therese = next(s for s in manifest["sources"] if s["work_id"] == "therese-histoire-dune-ame-fr")
        self.assertIn("cc-by-sa", therese["license"])
        for s in manifest["sources"]:
            if s["work_id"] != "therese-histoire-dune-ame-fr":
                self.assertNotIn("cc-by-sa", s["license"])

        resources_path = REPO / "series-data" / "content" / "resources.json"
        if resources_path.exists():
            resources = json.loads(resources_path.read_text("utf-8"))
            self.assertIn("awakenings_c18_c19", resources["collections"])
            self.assertIn("pd-awakenings", resources["licenses"])
            self.assertIn("awakenings-cc-by-sa", resources["licenses"])

            # Verify CC BY-SA 4.0 rule isolates therese-histoire-dune-ame-fr specifically
            rules = [r for r in resources["rules"] if r["collection"] == "awakenings_c18_c19"]
            therese_rule = next(r for r in rules if r.get("id") == "book:therese-histoire-dune-ame-fr")
            self.assertEqual(therese_rule["license"], "awakenings-cc-by-sa")

        # Verify SQLite catalog emission
        sample_work = {
            "work_id": manifest["sources"][0]["work_id"],
            "resource_id": manifest["sources"][0]["resource_id"],
            "title": manifest["sources"][0]["title"],
            "author": manifest["sources"][0]["author"],
            "author_short": manifest["sources"][0]["author_short"],
            "age_id": manifest["sources"][0]["age_id"],
            "stream_id": manifest["sources"][0]["stream_id"],
            "streams": manifest["sources"][0]["streams"],
            "date_start": manifest["sources"][0]["date_start"],
            "date_end": manifest["sources"][0]["date_end"],
            "century": manifest["sources"][0]["century"],
            "language": manifest["sources"][0]["language"],
            "is_original": True,
            "orig_pub_year": manifest["sources"][0]["orig_pub_year"],
            "pub_year": manifest["sources"][0]["pub_year"],
            "author_death_year": manifest["sources"][0]["author_death_year"],
            "translator_death_year": None,
            "editor_death_year": None,
            "license": manifest["sources"][0]["license"],
            "edition": manifest["sources"][0]["edition"],
            "passages": 100,
            "notes": 0,
            "scripture_refs": 50,
            "points_file": "henry-mhc-vol1.points.jsonl.gz",
            "points_sha256": "0" * 64,
            "book_file": "henry-mhc-vol1.content.jsonl.gz",
            "book_sha256": "1" * 64,
        }
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "catalog.sqlite"
            write_catalog_sqlite(db, [sample_work], None)
            conn = sqlite3.connect(str(db))
            rows = conn.execute("SELECT work_id, age_id, stream_id, author_death_year FROM works").fetchall()
            conn.close()
            self.assertEqual(rows, [("henry-mhc-vol1", "reformation", "reformed", 1714)])


if __name__ == "__main__":
    unittest.main()
