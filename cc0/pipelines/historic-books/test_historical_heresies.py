#!/usr/bin/env python3
"""Offline unit tests for the Historical Heresies Primary Sources & Ecumenical Refutation Cross-Links Wave.

Verifies:
  - Strict dual-jurisdiction Worldwide PD gate (US pub <= 1930 AND EU/UK author/translator/editor death <= 1955)
  - Hard blocks rejecting Nag Hammadi post-1945 modern translations (Robinson, Meyer, Layton, Lambdin, Patterson)
  - Hard blocks rejecting Driver (d. 1975) & Hodgson (d. 1969) Bazaar of Heracleides (1925)
  - Hard blocks rejecting modern heresiology translations (Grant, Quispel, Frank Williams, B. R. Rees, Heine, etc.)
  - Mandatory explicit badging (`stream_id == "historical-heresy"`, `category == "historical-heresy"`)
  - Non-empty `condemned_by` and `orthodox_refutations` pointing to real ANF/NPNF resources in `ledger.json`
  - All 11 canonical heresy families covered in pinned `sources_historical_heresies.json`
  - Clean offline parsing for Sacred-Texts bundles, Tertullian bundles, First1KGreek TEI haeresis, and IA multi-slices
  - End-to-end routing against `series-data/content/resources.json` (`Registry.route`) with zero unmatched points
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CONTENT_RELEASE_DIR = REPO / "tools" / "content-release"
for p in (str(HERE), str(CONTENT_RELEASE_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    import content_release as cr  # noqa: E402
except ImportError:
    cr = None  # standalone open-library checkout without content_release
from ingest_historical_heresies import (  # noqa: E402
    build_aggregated_volume_points,
    load_known_ledger_resources,
)
from licensing import (  # noqa: E402
    CANONICAL_HERESY_FAMILIES,
    LicensingError,
    assert_clean_heresy_manifest,
    scan_text_contamination,
    validate_heresy_source_entry,
)
from normalize import (  # noqa: E402
    build_andcross_book_records,
    build_early_christian_points,
    compute_andcross_book_hashes,
)
from parsers import parse_source  # noqa: E402


class TestHistoricalHeresiesCopyrightAndBadging(unittest.TestCase):
    def _valid_entry(self, **overrides):
        e = {
            "id": "sample-heresy-work",
            "work_id": "sample-heresy-work",
            "resource_id": "heresy:arianism",
            "title": "Sample Surviving Letter of Arius",
            "author": "Arius of Alexandria",
            "author_short": "Arius",
            "author_death_year": 336,
            "stream_id": "historical-heresy",
            "streams": ["historical-heresy"],
            "category": "historical-heresy",
            "heresy_family": "arianism",
            "age_id": "pre-nicaea",
            "date_start": 321,
            "date_end": 321,
            "century": 4,
            "language": "en",
            "is_original": False,
            "format": "thml",
            "url": "https://www.ccel.org/ccel/schaff/npnf203.xml",
            "local_file": "ccel/npnf203.xml",
            "edition": "NPNF II/3 (1892)",
            "translator": "Blomfield Jackson (1839–1905)",
            "editor": "Philip Schaff (1819–1893) & Henry Wace (1836–1924)",
            "pub_year": 1892,
            "death_year": 1924,
            "contributor_death_years": {
                "Blomfield Jackson": 1905,
                "Philip Schaff": 1893,
                "Henry Wace": 1924,
            },
            "witness_source": "Preserved in Theodoret HE I.4 (NPNF II/3)",
            "license": "pd-ccel-verified",
            "condemned_by": [
                {
                    "authority": "First Council of Nicaea",
                    "year": 325,
                    "summary": "Condemned Arianism.",
                    "resource": "fathers:npnf214",
                }
            ],
            "orthodox_refutations": [
                {
                    "resource": "fathers:npnf204",
                    "author": "Athanasius of Alexandria",
                    "title": "Four Discourses Against the Arians",
                    "section": "Discourses I–IV",
                    "relationship": "patristic_refutation",
                }
            ],
        }
        e.update(overrides)
        return e

    def test_valid_worldwide_pd_heresy_entry_passes(self):
        known = load_known_ledger_resources() or frozenset({"fathers:anf01", "fathers:npnf204"})
        self.assertEqual(validate_heresy_source_entry(self._valid_entry(), known_resources=known), [])

    def test_rejects_us_post_1930_and_eu_post_1955(self):
        errs_pub = validate_heresy_source_entry(self._valid_entry(pub_year=1931))
        self.assertTrue(any("1931" in e for e in errs_pub))

        errs_death = validate_heresy_source_entry(self._valid_entry(death_year=1956))
        self.assertTrue(any("1956" in e for e in errs_death))

        errs_missing_death = validate_heresy_source_entry(self._valid_entry(death_year=None))
        self.assertTrue(any("death_year" in e for e in errs_missing_death))

        errs_contrib = validate_heresy_source_entry(
            self._valid_entry(contributor_death_years={"Editor A": 1920, "Modern Co-Translator": 1969})
        )
        self.assertTrue(any("1969" in e for e in errs_contrib))

    def test_hard_blocks_nag_hammadi_modern_translations(self):
        nag_hammadi_cases = [
            {"title": "The Nag Hammadi Library in English", "translator": "James M. Robinson", "pub_year": 1977, "death_year": 2016},
            {"title": "The Nag Hammadi Scriptures", "editor": "Marvin Meyer", "pub_year": 2007, "death_year": 2012},
            {"title": "The Gnostic Scriptures", "translator": "Bentley Layton", "pub_year": 1987, "death_year": 2025},
            {"title": "Gospel of Thomas (Nag Hammadi Codex II)", "translator": "Thomas O. Lambdin", "pub_year": 1977, "death_year": 2020},
            # Even if someone forged old dates, the hard denylist STILL blocks Nag Hammadi!
            {"title": "Gospel of Truth (Nag Hammadi)", "pub_year": 1920, "death_year": 1940},
            {"translator": "James M. Robinson", "pub_year": 1920, "death_year": 1940},
            {"translator": "Marvin Meyer", "pub_year": 1920, "death_year": 1940},
            {"translator": "Bentley Layton", "pub_year": 1920, "death_year": 1940},
        ]
        for case in nag_hammadi_cases:
            with self.subTest(case=case):
                errs = validate_heresy_source_entry(self._valid_entry(**case))
                self.assertTrue(
                    any("deny/nag-hammadi-modern" in e for e in errs),
                    f"Expected deny/nag-hammadi-modern for {case}, got {errs}",
                )

    def test_hard_blocks_driver_hodgson_1925_bazaar_of_heracleides(self):
        # Even though pub_year=1925 passes US PD, Driver (d. 1975) & Hodgson (d. 1969) FAIL EU/UK PD AND hard block!
        driver_hodgson = self._valid_entry(
            id="nestorius-bazaar-driver-hodgson",
            title="Nestorius: The Bazaar of Heracleides",
            heresy_family="nestorianism",
            edition="Oxford: Clarendon Press, 1925",
            translator="G. R. Driver & Leonard Hodgson",
            pub_year=1925,
            death_year=1975,
            contributor_death_years={"G. R. Driver": 1975, "Leonard Hodgson": 1969},
        )
        errs = validate_heresy_source_entry(driver_hodgson)
        self.assertTrue(any("deny/driver-hodgson-nestorius" in e for e in errs), errs)
        self.assertTrue(any("1975" in e for e in errs), errs)
        self.assertTrue(any("1969" in e for e in errs), errs)

        # Even if dates were omitted/forged, the explicit Bazaar / Driver-Hodgson rule STILL blocks it!
        forged = self._valid_entry(
            title="The Bazaar of Heracleides",
            translator="Driver and Hodgson",
            pub_year=1925,
            death_year=1950,
            contributor_death_years={"Anonymous": 1950},
        )
        errs2 = validate_heresy_source_entry(forged)
        self.assertTrue(any("deny/driver-hodgson-nestorius" in e for e in errs2), errs2)

    def test_hard_blocks_modern_heresiology_translations(self):
        modern_cases = [
            {"translator": "Robert M. Grant", "edition": "Gnosticism: A Source Book (1961)"},
            {"editor": "Gilles Quispel", "edition": "Sources Chrétiennes 24"},
            {"translator": "Frank Williams", "title": "The Panarion of Epiphanius"},
            {"translator": "B. R. Rees", "title": "The Letters of Pelagius and His Followers"},
            {"editor": "Ronald E. Heine", "title": "The Montanist Oracles and Testimonia"},
            {"translator": "Violet MacDermot", "edition": "Carl Schmidt 1978"},
            {"editor": "Iain Gardner & Samuel N. C. Lieu", "title": "Manichaean Texts from the Roman Empire"},
            {"translator": "Maureen A. Tilley", "title": "Donatist Martyr Stories"},
            {"translator": "Richard P. Vaggione", "title": "Eunomius: The Extant Works"},
            {"translator": "John E. Steely & Lyle D. Bierma", "title": "Marcion: The Gospel of the Alien God"},
        ]
        for case in modern_cases:
            with self.subTest(case=case):
                errs = validate_heresy_source_entry(self._valid_entry(**case))
                self.assertTrue(len(errs) > 0, f"Expected hard rejection for {case}")

    def test_rejects_missing_heresy_badge_or_orthodox_refutations(self):
        self.assertTrue(validate_heresy_source_entry(self._valid_entry(stream_id="orthodox")))
        self.assertTrue(validate_heresy_source_entry(self._valid_entry(streams=["patristic"])))
        self.assertTrue(validate_heresy_source_entry(self._valid_entry(category="fathers")))
        self.assertTrue(validate_heresy_source_entry(self._valid_entry(heresy_family="unknown-sect")))
        self.assertTrue(validate_heresy_source_entry(self._valid_entry(condemned_by=[])))
        self.assertTrue(validate_heresy_source_entry(self._valid_entry(orthodox_refutations=[])))
        known = load_known_ledger_resources() or frozenset({"fathers:anf01", "fathers:npnf204"})
        errs_bad_ref = validate_heresy_source_entry(
            self._valid_entry(
                orthodox_refutations=[
                    {
                        "resource": "fathers:nonexistent999",
                        "author": "Unknown",
                        "title": "Missing",
                        "section": "Ch. 1",
                        "relationship": "patristic_refutation",
                    }
                ]
            ),
            known_resources=known,
        )
        self.assertTrue(any("not found in library ledger" in e for e in errs_bad_ref))

    def test_text_scanner_catches_forbidden_heresy_editions(self):
        for bad in (
            "Translated by G. R. Driver and Leonard Hodgson, Bazaar of Heracleides.",
            "From The Nag Hammadi Library in English, edited by James M. Robinson.",
            "Translated by Marvin Meyer and Bentley Layton.",
            "From Frank Williams, The Panarion of Epiphanius of Salamis.",
        ):
            hits = scan_text_contamination(bad)
            self.assertTrue(len(hits) > 0, f"Expected contamination hit for {bad!r}")

    def test_committed_historical_heresies_manifest_is_100_percent_clean_pinned_and_complete(self):
        manifest_path = HERE / "sources_historical_heresies.json"
        manifest = json.loads(manifest_path.read_text("utf-8"))
        known = load_known_ledger_resources()
        assert_clean_heresy_manifest(manifest, known_resources=known)

        sources = manifest["sources"]
        self.assertGreaterEqual(len(sources), 30)

        seen_ids = set()
        families = set()
        for entry in sources:
            sid = entry["id"]
            self.assertNotIn(sid, seen_ids, f"Duplicate source id {sid}")
            seen_ids.add(sid)

            # Strict Worldwide PD
            self.assertLessEqual(entry["pub_year"], 1930, f"{sid}: pub_year > 1930")
            self.assertLessEqual(entry["death_year"], 1955, f"{sid}: death_year > 1955")
            for cname, dy in entry.get("contributor_death_years", {}).items():
                self.assertLessEqual(dy, 1955, f"{sid}: contributor {cname} died {dy} > 1955")

            # Strict explicit badging & cross-links
            self.assertEqual(entry["stream_id"], "historical-heresy")
            self.assertIn("historical-heresy", entry["streams"])
            self.assertEqual(entry["category"], "historical-heresy")
            self.assertGreater(len(entry["condemned_by"]), 0)
            self.assertGreater(len(entry["orthodox_refutations"]), 0)
            families.add(entry["heresy_family"])

            # Strict SHA-256 & byte pinning
            self.assertIsInstance(entry.get("sha256"), str)
            self.assertEqual(len(entry["sha256"]), 64, f"{sid}: sha256 not pinned")
            self.assertGreater(int(entry.get("bytes", 0)), 0, f"{sid}: bytes not pinned")

            # License isolation: CC BY-SA only in heresy:orig-greek-cc-by-sa
            if str(entry["license"]).startswith("cc-by-sa"):
                self.assertEqual(entry["resource_id"], "heresy:orig-greek-cc-by-sa")
            else:
                self.assertEqual(entry["resource_id"], f"heresy:{entry['heresy_family']}")

        # All 11 canonical heresy families covered
        self.assertEqual(families, set(CANONICAL_HERESY_FAMILIES))

        # Verify key landmark works exist with verified PD translators/death years
        by_id = {s["id"]: s for s in sources}
        self.assertEqual(by_id["pistis-sophia-mead-1921"]["pub_year"], 1921)
        self.assertEqual(by_id["pistis-sophia-mead-1921"]["death_year"], 1933)
        self.assertEqual(by_id["donatist-primary-documents-optatus"]["pub_year"], 1917)
        self.assertEqual(by_id["donatist-primary-documents-optatus"]["death_year"], 1932)
        self.assertEqual(by_id["racovian-catechism-1605"]["pub_year"], 1818)
        self.assertEqual(by_id["racovian-catechism-1605"]["death_year"], 1864)
        self.assertEqual(by_id["nestorius-nestoriana-loofs-1905"]["pub_year"], 1905)
        self.assertEqual(by_id["nestorius-nestoriana-loofs-1905"]["death_year"], 1928)
        self.assertEqual(by_id["ptolemy-letter-to-flora-grc"]["pub_year"], 1915)
        self.assertEqual(by_id["ptolemy-letter-to-flora-grc"]["death_year"], 1926)


class TestHistoricalHeresiesParsersAndRouting(unittest.TestCase):
    def _sample_entry(self, fmt: str, resource_id: str = "heresy:gnosticism", lang: str = "en", lic: str = "pd-sacred-texts"):
        return {
            "id": "test-heresy",
            "work_id": "test-heresy",
            "resource_id": resource_id,
            "title": "Test Heresy Source",
            "author": "Test Author",
            "author_short": "Test",
            "author_death_year": 300,
            "stream_id": "historical-heresy",
            "streams": ["historical-heresy"],
            "category": "historical-heresy",
            "heresy_family": "gnosticism",
            "age_id": "pre-nicaea",
            "date_start": 250,
            "date_end": 300,
            "century": 3,
            "language": lang,
            "is_original": lang != "en",
            "format": fmt,
            "url": "https://example.org/source",
            "edition": "London: 1921",
            "translator": "G. R. S. Mead (1863–1933)",
            "pub_year": 1921,
            "death_year": 1933,
            "witness_source": "Askew Codex",
            "license": lic,
            "condemned_by": [{"authority": "Irenaeus", "year": 180, "summary": "Refuted."}],
            "orthodox_refutations": [
                {
                    "resource": "fathers:anf01",
                    "author": "Irenaeus",
                    "title": "Against Heresies",
                    "section": "Book I",
                    "relationship": "patristic_refutation",
                }
            ],
            "parser_config": {},
        }

    def test_sacred_texts_bundle_strips_nav_and_preserves_badging(self):
        bundle = {
            "bundle_type": "sacred_texts_html",
            "pages": [
                {
                    "title": "Chapter 1",
                    "html": (
                        "<html><body>"
                        "<p>Pistis Sophia, by G.R.S. Mead, [1921], at sacred-texts.com</p>"
                        "<h3>CHAPTER 1</h3>"
                        "<p>It came to pass, when Jesus had risen from the dead (Matt. 28:18) | 5 . that he spake.</p>"
                        "<p>p. 4</p>"
                        "<p>Next: Chapter 2</p>"
                        "</body></html>"
                    ),
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ps.json"
            p.write_text(json.dumps(bundle), encoding="utf-8")
            entry = self._sample_entry("sacred_texts_bundle")
            blocks = parse_source(p, entry)
            joined = " ".join(b.text for b in blocks)
            self.assertIn("when Jesus had risen from the dead", joined)
            self.assertNotIn("sacred-texts.com", joined)
            self.assertNotIn("Next: Chapter 2", joined)
            self.assertNotIn("| 5 .", joined)
            self.assertTrue(any("Matt.28.18" in b.scripture_refs for b in blocks))

            points, stats = build_early_christian_points(entry, blocks)
            self.assertEqual(stats["stream_id"], "historical-heresy")
            self.assertEqual(stats["category"], "historical-heresy")
            self.assertEqual(stats["heresy_family"], "gnosticism")
            for pt in points:
                pl = pt["payload"]
                self.assertEqual(pl["stream_id"], "historical-heresy")
                self.assertEqual(pl["category"], "historical-heresy")
                self.assertEqual(pl["heresy_family"], "gnosticism")
                self.assertTrue(len(pl["orthodox_refutations"]) >= 1)

            # Verify andcross-book/1 schema hashes and meta badging
            book_recs, meta = build_andcross_book_records(entry, blocks)
            self.assertEqual(meta["stream_id"], "historical-heresy")
            self.assertEqual(meta["category"], "historical-heresy")
            self.assertEqual(len(meta["orthodox_refutations"]), 1)
            for rec in book_recs:
                hc, h = compute_andcross_book_hashes(rec)
                self.assertEqual(rec["h_corrected"], hc)
                self.assertEqual(rec["h"], h)

            # Verify content_release Registry routes every emitted point cleanly when present
            resources_path = REPO / "series-data" / "content" / "resources.json"
            if cr is not None and resources_path.exists():
                reg = cr.Registry(cr.read_json(str(resources_path)))
                for pt in points:
                    routed = reg.route("historical_heresies", pt["payload"])
                    self.assertIsNotNone(routed, f"Unmatched point {pt['id']}")
                    self.assertEqual(routed[0], "heresy:gnosticism")

    def test_tertullian_bundle_strips_transcriber_boilerplate(self):
        bundle = {
            "bundle_type": "tertullian_project_html",
            "pages": [
                {
                    "title": "Appendix I — Acta Purgationis Felicis",
                    "html": (
                        "<html><body>"
                        "<p>Early Church Fathers - Additional Texts</p>"
                        "<p>Aelianus the Proconsul said: Read the record of Felix of Aptunga |327 concerning the Scriptures.</p>"
                        "<p>This text was transcribed by Roger Pearse, 2006. All material on this page is in the public domain.</p>"
                        "</body></html>"
                    ),
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "optatus.json"
            p.write_text(json.dumps(bundle), encoding="utf-8")
            entry = self._sample_entry("tertullian_bundle", resource_id="heresy:donatism", lic="pd-tertullian")
            blocks = parse_source(p, entry)
            joined = " ".join(b.text for b in blocks)
            self.assertIn("Aelianus the Proconsul", joined)
            self.assertNotIn("Roger Pearse", joined)
            self.assertNotIn("|327", joined)

    def test_tei_haeresis_parses_greek_and_strips_apparatus_notes(self):
        tei = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body>
    <div type="textpart" subtype="haeresis" n="33">
      <div type="textpart" subtype="chapter" n="3">
        <div type="textpart" subtype="section" n="1">
          <p>Τὸν διὰ Μωσέως τεθέντα νόμον, ἀδελφή μου καλὴ Φλώρα.<note type="footnote">Apparatus note to drop</note></p>
        </div>
      </div>
    </div>
  </body></text>
</TEI>"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "epiph.xml"
            p.write_text(tei, encoding="utf-8")
            entry = self._sample_entry(
                "tei_haeresis",
                resource_id="heresy:orig-greek-cc-by-sa",
                lang="grc",
                lic="cc-by-sa-4.0-first1k",
            )
            entry["parser_config"] = {"haeresis_n": "33", "chapters": ["3"], "section_prefix": "Panarion 33"}
            blocks = parse_source(p, entry)
            joined = " ".join(b.text for b in blocks)
            self.assertIn("ἀδελφή μου καλὴ Φλώρα", joined)
            self.assertNotIn("Apparatus note to drop", joined)

            points, stats = build_early_christian_points(entry, blocks)
            resources_path = REPO / "series-data" / "content" / "resources.json"
            if cr is not None and resources_path.exists():
                reg = cr.Registry(cr.read_json(str(resources_path)))
                for pt in points:
                    routed = reg.route("historical_heresies_orig", pt["payload"])
                    self.assertIsNotNone(routed)
                    self.assertEqual(routed[0], "heresy:orig-greek-cc-by-sa")

            vols = build_aggregated_volume_points({"heresy:orig-greek-cc-by-sa": [(entry, stats)]})
            self.assertEqual(len(vols), 1)
            self.assertEqual(vols[0]["id"], "meta:heresy:orig-greek-cc-by-sa")
            self.assertEqual(vols[0]["payload"]["stream_id"], "historical-heresy")

    def test_ia_ocr_multi_slices_extracts_discrete_documents(self):
        raw = (
            "No. 126. — Unrelated Document\n\nShould not appear.\n\n"
            "No. 127. — The Letter of Pelagius to Demetrias, 414\n\n"
            "We must examine the good of human nature (Rom. 2:15).\n\n"
            "No. 128. — Another Unrelated Document\n\nAlso excluded.\n\n"
            "No. 208. — The Admissions of Eutyches, November 22, 448\n\n"
            "Archbishop Flavian asked Eutyches concerning the two natures.\n\n"
            "No. 209. — Tome of Leo\n\nExcluded.\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "kidd.txt"
            p.write_text(raw, encoding="utf-8")
            entry = self._sample_entry("ia_ocr", resource_id="heresy:pelagianism", lic="pd-archive")
            entry["parser_config"] = {
                "multi_slices": [
                    {"title": "Pelagius to Demetrias", "start_regex": r"^No\.\s*127\.", "end_regex": r"^No\.\s*128\."},
                    {"title": "Admissions of Eutyches", "start_regex": r"^No\.\s*208\.", "end_regex": r"^No\.\s*209\."},
                ]
            }
            blocks = parse_source(p, entry)
            joined = " ".join(b.text for b in blocks)
            self.assertIn("good of human nature", joined)
            self.assertIn("Archbishop Flavian asked Eutyches", joined)
            self.assertNotIn("Should not appear", joined)
            self.assertNotIn("Also excluded", joined)
            self.assertTrue(any("Rom.2.15" in b.scripture_refs for b in blocks))


if __name__ == "__main__":
    unittest.main()
