#!/usr/bin/env python3
"""Offline unit tests for Track 3C: 9th-15th Century Medieval Core Wave.

Strictly verifies:
  - Dual-jurisdiction Worldwide PD copyright gate:
      US pub_year <= 1930 AND EU/UK author_death_year <= 1955 AND translator_death_year <= 1955
  - Zero copyrighted medieval editions or NC repositories (Corpus Thomisticum, Salter 1904/d.1967,
    Sherbowitz-Wetzor 1953, Boas 1953, Blackfriars/Pegis/aquinas.cc, Schmitt d. 1972, Ward,
    Cistercian/Paulist, Noffke/Wolters/Colledge/Shewring, Thomson/Spinka, Tanner, Meyendorff,
    Fordham IMSB, Corpus Corporum NC)
  - Canonical @andcross/ages `age_id` ('dark-ages') and Tradition/Stream Lens (`stream_id`, `streams[]`)
  - Complete SHA-256 pinning and century coverage (c09-c15) of `sources_medieval_c09_c15.json`
  - Clean HTML bundle & IA OCR watermark stripping (zero Google Books / Benziger 1947 leaks)
  - Deterministic point & `andcross-book/1` emission with `stream_id`/`streams` and death years
  - `series-data/content/resources.json` routing & license isolation for every medieval resource
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
CONTENT_RELEASE_DIR = REPO / "tools" / "content-release"
if str(CONTENT_RELEASE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTENT_RELEASE_DIR))

from ingest_medieval_c09_c15 import DEFAULT_MANIFEST, assert_medieval_manifest  # noqa: E402
from licensing import (  # noqa: E402
    CANONICAL_STREAMS,
    MAX_EU_DEATH_YEAR,
    MAX_US_PUB_YEAR,
    LicensingError,
    scan_text_contamination,
    validate_medieval_entry,
)
from normalize import (  # noqa: E402
    build_andcross_book_records,
    build_early_christian_points,
    compute_andcross_book_hashes,
)
from parsers import parse_source  # noqa: E402


class TestMedievalWorldwidePDGate(unittest.TestCase):
    def _base_entry(self, **overrides):
        e = {
            "id": "sample-medieval",
            "work_id": "sample-medieval",
            "resource_id": "medieval:sample-medieval",
            "title": "Sample Medieval Treatise",
            "author": "Anselm of Canterbury",
            "author_short": "Anselm",
            "author_death_year": 1109,
            "age_id": "dark-ages",
            "stream_id": "catholic",
            "streams": ["catholic", "reformed"],
            "date_start": 1078,
            "date_end": 1078,
            "century": 11,
            "language": "en",
            "is_original": False,
            "format": "ia_ocr",
            "url": "https://archive.org/download/sample/sample_djvu.txt",
            "local_file": "ia/sample.txt",
            "edition": "Chicago: Open Court, 1903",
            "translator": "Sidney Norton Deane",
            "translator_death_year": 1943,
            "editor": None,
            "pub_year": 1903,
            "death_year": 1943,
            "license": "pd-archive",
        }
        e.update(overrides)
        return e

    def test_valid_medieval_worldwide_pd_passes(self):
        self.assertEqual(validate_medieval_entry(self._base_entry()), [])

    def test_rejects_pub_year_after_1930(self):
        errs = validate_medieval_entry(self._base_entry(pub_year=1931))
        self.assertTrue(any("1931" in e for e in errs))

    def test_rejects_author_death_year_after_1955(self):
        errs = validate_medieval_entry(self._base_entry(author_death_year=1956))
        self.assertTrue(any("author_death_year" in e and "1956" in e for e in errs))

    def test_rejects_translator_death_year_after_1955(self):
        errs = validate_medieval_entry(
            self._base_entry(translator="Some Translator", translator_death_year=1956, death_year=1956)
        )
        self.assertTrue(any("translator_death_year" in e and "1956" in e for e in errs))

    def test_rejects_missing_author_or_translator_death_year(self):
        e1 = self._base_entry()
        del e1["author_death_year"]
        self.assertTrue(any("author_death_year" in e for e in validate_medieval_entry(e1)))

        e2 = self._base_entry(translator_death_year=None)
        self.assertTrue(any("translator_death_year" in e for e in validate_medieval_entry(e2)))

    def test_allows_null_translator_death_year_only_for_originals(self):
        e = self._base_entry(
            language="la",
            is_original=True,
            translator=None,
            translator_death_year=None,
            pub_year=1441,
            author_death_year=1471,
            death_year=1471,
            date_start=1418,
            date_end=1427,
            century=15,
            license="pd",
        )
        self.assertEqual(validate_medieval_entry(e), [])

    def test_rejects_medieval_copyright_and_nc_traps(self):
        traps = [
            {"url": "https://www.corpusthomisticum.org/sth1001.html"},
            {"edition": "Corpus Thomisticum, Fundación Tomás de Aquino"},
            {"translator": "Emma Gurney Salter", "pub_year": 1904, "translator_death_year": 1967, "death_year": 1967},
            {"translator": "E. Gurney Salter", "pub_year": 1928},
            {"translator": "Samuel Hazzard Cross & Olgerd P. Sherbowitz-Wetzor", "pub_year": 1953},
            {"translator": "George Boas", "edition": "Bobbs-Merrill 1953"},
            {"edition": "Blackfriars Summa Theologiae, Thomas Gilby"},
            {"translator": "Anton C. Pegis", "edition": "Random House 1945"},
            {"url": "https://aquinas.cc/la/en/~ST.I"},
            {"editor": "F. S. Schmitt", "edition": "Opera Omnia 1938"},
            {"translator": "Benedicta Ward"},
            {"edition": "Cistercian Publications"},
            {"edition": "Paulist Press Classics of Western Spirituality"},
            {"translator": "Suzanne Noffke"},
            {"translator": "Clifton Wolters"},
            {"translator": "Edmund Colledge & James Walsh"},
            {"translator": "Walter Shewring", "pub_year": 1930},
            {"translator": "Ephraim Emerton", "edition": "Columbia UP 1932"},
            {"editor": "S. Harrison Thomson", "edition": "Boulder 1956"},
            {"translator": "Matthew Spinka"},
            {"editor": "Norman P. Tanner"},
            {"editor": "John Meyendorff"},
            {"translator": "Nicholas Gendle"},
            {"translator": "Christopher Stade", "edition": "Chrysostom Press"},
            {"url": "https://sourcebooks.fordham.edu/halsall/source/einhard1.html"},
            {"url": "https://mlat.uzh.ch/browser?path=12345"},
            {"license": "cc-by-nc-sa-4.0"},
        ]
        for case in traps:
            with self.subTest(case=case):
                errs = validate_medieval_entry(self._base_entry(**case))
                self.assertTrue(len(errs) > 0, f"Expected copyright trap rejection for {case}")

    def test_rejects_invalid_stream_or_age_slugs(self):
        errs_age = validate_medieval_entry(self._base_entry(age_id="medieval"))
        self.assertTrue(any("age_id" in e for e in errs_age))

        errs_stream = validate_medieval_entry(self._base_entry(stream_id="unknown-stream", streams=["unknown-stream"]))
        self.assertTrue(any("stream" in e for e in errs_stream))

        errs_mismatch = validate_medieval_entry(self._base_entry(stream_id="catholic", streams=["eastern-orthodox"]))
        self.assertTrue(any("must appear in streams" in e for e in errs_mismatch))

    def test_committed_medieval_manifest_is_100_percent_clean_pinned_and_complete(self):
        manifest = json.loads(DEFAULT_MANIFEST.read_text("utf-8"))
        assert_medieval_manifest(manifest)

        sources = manifest["sources"]
        self.assertGreaterEqual(len(sources), 25)

        centuries = set()
        streams_seen = set()
        work_ids = set()
        for entry in sources:
            sid = entry["id"]
            work_ids.add(entry["work_id"])
            centuries.add(entry["century"])
            self.assertEqual(entry["age_id"], "dark-ages", f"{sid}: expected canonical age_id 'dark-ages'")
            self.assertLessEqual(entry["pub_year"], MAX_US_PUB_YEAR, f"{sid}: US PD pub_year violation")
            self.assertLessEqual(entry["author_death_year"], MAX_EU_DEATH_YEAR, f"{sid}: author death > 1955")
            if entry.get("translator_death_year") is not None:
                self.assertLessEqual(entry["translator_death_year"], MAX_EU_DEATH_YEAR, f"{sid}: translator death > 1955")
            if entry.get("death_year") is not None:
                self.assertLessEqual(entry["death_year"], MAX_EU_DEATH_YEAR, f"{sid}: death_year > 1955")
            self.assertIn(entry["stream_id"], CANONICAL_STREAMS)
            self.assertIn(entry["stream_id"], entry["streams"])
            streams_seen.update(entry["streams"])
            self.assertIsInstance(entry.get("sha256"), str)
            self.assertEqual(len(entry["sha256"]), 64, f"{sid}: sha256 not pinned")
            self.assertGreater(int(entry.get("bytes", 0)), 0, f"{sid}: bytes not pinned")

        # Must cover every century from 9th through 15th
        self.assertEqual(centuries, {9, 10, 11, 12, 13, 14, 15})

        # Must cover core multi-heritage streams
        for req_stream in ("catholic", "eastern-orthodox", "reformed"):
            self.assertIn(req_stream, streams_seen)

        # Must include core high-impact medieval landmarks
        required_works = {
            "einhard-life-of-charlemagne",
            "ratramnus-body-and-blood",
            "aelfric-catholic-homilies-1",
            "russian-primary-chronicle",
            "anselm-proslogion",
            "anselm-monologion",
            "anselm-cur-deus-homo",
            "bernard-on-loving-god",
            "bernard-song-of-songs",
            "abelard-historia-calamitatum",
            "aquinas-summa-theologiae",
            "aquinas-summa-contra-gentiles",
            "francis-writings",
            "francis-little-flowers",
            "bonaventure-life-of-st-francis",
            "julian-revelations-of-divine-love",
            "cloud-of-unknowing",
            "catherine-of-siena-dialogue",
            "wycliffe-tracts-and-treatises",
            "hus-de-ecclesia",
            "hus-letters",
            "theologia-germanica",
            "kempis-imitatione-christi-la",
        }
        missing = required_works - work_ids
        self.assertEqual(missing, set(), f"Missing core medieval works: {missing}")

        # Verify Thomas a Kempis Latin is paired with existing EN corpus:pg1653
        kempis = next(s for s in sources if s["work_id"] == "kempis-imitatione-christi-la")
        self.assertEqual(kempis["language"], "la")
        self.assertTrue(kempis["is_original"])
        self.assertEqual(kempis["parallel_of"], "corpus:pg1653")


class TestMedievalParsersNormalizerAndRegistry(unittest.TestCase):
    def test_ia_ocr_strips_split_google_watermark(self):
        raw = (
            "CHAPTER I.\n\n"
            "Blessed is the servant who loves the Lord (Rom. 8:28).\n\n"
            "Digitized by\n\n"
            "Google\n\n"
            "Humility guards every virtue.\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "francis.txt"
            p.write_text(raw, encoding="utf-8")
            blocks = parse_source(p, {"format": "ia_ocr", "language": "en", "parser_config": {"merge_short_below": 120}})
            joined = " ".join(b.text for b in blocks)
            self.assertIn("Blessed is the servant", joined)
            self.assertIn("Humility guards", joined)
            self.assertEqual(scan_text_contamination(joined), [])

    def test_html_bundle_parses_latin_library_and_propagates_streams(self):
        bundle = {
            "bundle_type": "html_pages",
            "pages": [
                {
                    "title": "Liber I",
                    "url": "https://www.thelatinlibrary.com/kempis/kempis1.shtml",
                    "html": (
                        "<html><body>"
                        "<h2>CAPUT I</h2>"
                        "<p>Qui sequitur me non ambulat in tenebris, dicit Dominus (Ioan. 8:12).</p>"
                        "<p>Christian Latin</p>"
                        "<p>The Latin Library</p>"
                        "</body></html>"
                    ),
                }
            ],
        }
        entry = {
            "id": "kempis-test-la",
            "work_id": "kempis-test-la",
            "resource_id": "medieval-orig:kempis-test-la",
            "parallel_of": "corpus:pg1653",
            "title": "De Imitatione Christi",
            "author": "Thomas à Kempis",
            "author_short": "Thomas à Kempis",
            "author_death_year": 1471,
            "age_id": "dark-ages",
            "stream_id": "catholic",
            "streams": ["catholic", "reformed", "lutheran", "anglican"],
            "date_start": 1418,
            "date_end": 1427,
            "century": 15,
            "language": "la",
            "is_original": True,
            "format": "html_bundle",
            "url": "https://www.thelatinlibrary.com/kempis.html",
            "edition": "Vulgate Latin",
            "translator": None,
            "translator_death_year": None,
            "pub_year": 1441,
            "death_year": 1471,
            "license": "pd",
            "parser_config": {},
        }
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "kempis.json"
            p.write_text(json.dumps(bundle), encoding="utf-8")
            blocks = parse_source(p, entry)
            joined = " ".join(b.text for b in blocks)
            self.assertIn("Qui sequitur me", joined)
            self.assertNotIn("The Latin Library", joined)

            points, stats = build_early_christian_points(entry, blocks, strict_hygiene=True)
            self.assertEqual(stats["age_id"], "dark-ages")
            self.assertEqual(stats["stream_id"], "catholic")
            self.assertEqual(stats["streams"], ["catholic", "reformed", "lutheran", "anglican"])
            self.assertEqual(stats["author_death_year"], 1471)
            meta_pt = next(r for r in points if r["payload"].get("record") == "volume")
            self.assertEqual(meta_pt["payload"]["stream_id"], "catholic")
            self.assertEqual(meta_pt["payload"]["parallel_of"], "corpus:pg1653")

            book_recs, meta = build_andcross_book_records(entry, blocks)
            self.assertEqual(meta["stream_id"], "catholic")
            self.assertEqual(meta["author_death_year"], 1471)
            for rec in book_recs:
                hc, h = compute_andcross_book_hashes(rec)
                self.assertEqual(rec["h_corrected"], hc)
                self.assertEqual(rec["h"], h)

    def test_resources_json_routes_every_medieval_work_with_strict_license_isolation(self):
        manifest = json.loads(DEFAULT_MANIFEST.read_text("utf-8"))
        # Always verify strict PD vs scoped CC BY-SA 4.0 license isolation directly in manifest
        for entry in manifest["sources"]:
            lic = entry["license"]
            if lic == "cc-by-sa-4.0-wikisource":
                self.assertIn(
                    "wikisource.org",
                    entry["url"],
                    f"{entry['resource_id']}: CC BY-SA is scoped strictly to Wikisource transcriptions",
                )
            else:
                self.assertNotIn("cc-by-sa", lic.lower(), f"{entry['resource_id']}: unexpected ShareAlike")
                self.assertLessEqual(int(entry["pub_year"]), MAX_US_PUB_YEAR)

        resources_path = REPO / "series-data" / "content" / "resources.json"
        if resources_path.exists():
            import content_release  # noqa: E402

            reg_data = json.loads(resources_path.read_text("utf-8"))
            reg = content_release.Registry(reg_data, repo=str(REPO))
            self.assertEqual(reg.about_problems(), [])

            for entry in manifest["sources"]:
                res_id = entry["resource_id"]
                coll = "medieval_christian_orig" if res_id.startswith("medieval-orig:") else "medieval_christian"
                routed = reg.route(coll, {"resource": res_id})
                self.assertIsNotNone(routed, f"No resources.json rule matched {coll} / {res_id}")
                rid, rule = routed
                self.assertEqual(rid, res_id)
                desc = reg.describe(rid, rule, entry["title"])
                if entry["license"] == "cc-by-sa-4.0-wikisource":
                    self.assertEqual(desc["license"]["kind"], "cc-by-sa", f"{res_id}: CC BY-SA must stay isolated")
                else:
                    self.assertEqual(desc["license"]["kind"], "pd", f"{res_id}: PD work must route to pd license")


if __name__ == "__main__":
    unittest.main()
