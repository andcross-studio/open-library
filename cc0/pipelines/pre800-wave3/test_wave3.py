#!/usr/bin/env python3
"""Offline unit and integration tests for cc0/pipelines/pre800-wave3 (fetcher, parsers, license guards, determinism).

Python 3.9+, standard library only. Zero network calls.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import build_wave3 as bw  # noqa: E402
import fetch_wave3 as fw  # noqa: E402


class ManifestAndLicenseGuardTests(unittest.TestCase):
    def test_committed_manifests_are_valid(self) -> None:
        src = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
        ocr = json.loads((HERE / "ocr-queue.json").read_text(encoding="utf-8"))
        self.assertEqual(fw.validate_manifest(src), [])
        self.assertEqual(fw.validate_ocr_queue(ocr), [])
        self.assertGreaterEqual(len(src["sources"]), 26)
        self.assertGreaterEqual(len(ocr["items"]), 6)

    def test_rejects_post_1930_or_post_1955_or_mixed_license(self) -> None:
        base = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
        one = dict(base["sources"][0])

        # Post-1930 US copyright trap (e.g. Doyle 1948)
        bad_pub = dict(one, publication_year=1948, translator_death_year=1950)
        errs = fw.validate_manifest({"format": base["format"], "sources": [bad_pub]})
        self.assertTrue(any("publication_year" in e for e in errs), errs)

        # Post-1955 EU life+70 trap (e.g. W. K. Lowther Clarke d. 1968)
        bad_death = dict(one, publication_year=1925, translator_death_year=1968)
        errs = fw.validate_manifest({"format": base["format"], "sources": [bad_death]})
        self.assertTrue(any("translator_death_year" in e for e in errs), errs)

        # CC BY-SA 4.0 leaked into a PD resource
        bad_mix = dict(one, license="cc-by-sa-4.0", license_key="patristic-cc-by-sa", resource_id="fathers:patristic-wave3-pd")
        errs = fw.validate_manifest({"format": base["format"], "sources": [bad_mix]})
        self.assertTrue(any("non-isolated" in e for e in errs), errs)

        # NC/ND license rejected
        bad_nc = dict(one, license="cc-by-nc-4.0")
        errs = fw.validate_manifest({"format": base["format"], "sources": [bad_nc]})
        self.assertTrue(any("zero NC/ND" in e for e in errs), errs)


class ParserAndIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="wave3-test-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def test_parsers_and_utf16_and_beta_code_guard(self) -> None:
        # 1. Gutenberg + INDEX trimming
        pg = (
            "Header\n*** START OF THE PROJECT GUTENBERG EBOOK TEST ***\n\n"
            "BOOK I\n\n"
            "Britain is an island in the ocean, formerly called Albion, lying between the north and west.\n\n"
            "INDEX\n\n"
            "Albion, 1, 2, 3.\n\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK TEST ***\n"
        )
        rows = bw.parse_gutenberg(pg)
        self.assertEqual(len(rows), 1)
        self.assertIn("Albion", rows[0][2])
        self.assertNotIn("Albion, 1, 2, 3", rows[0][2])

        # 2. Boethius bilingual LA/EN splitter
        boeth = (
            "*** START OF THE PROJECT GUTENBERG EBOOK BOETHIUS ***\n\n"
            "INCIPIT LIBER QVOMODO TRINITAS VNVS DEVS\n\n"
            "Investigatam diutissime quaestionem, quantum nostrae mentis igniculum lux divina dignata est.\n\n"
            "  THE TRINITY IS ONE GOD NOT THREE GODS\n\n"
            "  I have long pondered this problem with such mind as I have and all the light that God has lent me.\n\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK BOETHIUS ***\n"
        )
        en_rows = bw.parse_gutenberg_boethius(boeth, "en")
        la_rows = bw.parse_gutenberg_boethius(boeth, "la")
        self.assertEqual(len(en_rows), 1)
        self.assertEqual(len(la_rows), 1)
        self.assertIn("pondered", en_rows[0][2])
        self.assertIn("Investigatam", la_rows[0][2])

        # 3. HTML with void <meta>/<link> inside <head> (Tertullian regression test!)
        html = (
            '<html><head><meta charset="utf-8"><link rel="stylesheet" href="a.css"><title>T</title></head>'
            "<body><h1>THAT CHRIST IS ONE</h1>"
            "<p>There shall no satiety of holy teachings ever come to them who are truly sound in mind.</p>"
            "<p>This text was transcribed by Roger Pearse 2005.</p></body></html>"
        )
        t_rows = bw.parse_tertullian_html(html, "That Christ is One")
        self.assertEqual(len(t_rows), 1)
        self.assertIn("satiety of holy teachings", t_rows[0][2])
        self.assertNotIn("Roger Pearse", t_rows[0][2])

        # 4. UTF-16LE BOM Latin Library file (Isidore regression test!)
        la_html = (
            "<html><head><title>Isidore</title></head><body>"
            '<p class="pagehead">ISIDORI ETYMOLOGIAE</p>'
            "<p>Disciplina a discendo nomen accepit: unde et scientia dici potest.</p>"
            "<p>The Latin Library</p></body></html>"
        )
        u16_path = self.tmp / "isidore.shtml"
        u16_path.write_bytes(la_html.encode("utf-16"))
        decoded = bw.read_text_smart(u16_path)
        l_rows = bw.parse_latin_library(decoded, "Liber 1")
        self.assertEqual(len(l_rows), 1)
        self.assertIn("Disciplina a discendo", l_rows[0][2])

        # 5. Harris 1909 Early Christian Psalter (Odes 1 & 3 incl. '(Beginning lost)')
        psalter = (
            "Preface text " + ("x" * 6100) + "\n\n"
            "ODE i\n\n"
            "The Lord is on my head like a crown, and I shall not be without Him.\n\n"
            "ODE i. This Ode is not in our Syriac MS., but in the Pistis Sophia.\n\n"
            "ODE 3. (Beginning lost)\n\n"
            "I put on: and His members are with Him. And on them do I hang, and He loves me. Hallelujah.\n\n"
            "ODE 3. This Psalm, of which the first verses have disappeared, is Christian.\n"
        )
        o_rows = bw.parse_ia_early_psalter(psalter)
        self.assertEqual([r[1] for r in o_rows], ["Ode 1", "Ode 3"])
        self.assertNotIn("Pistis Sophia", o_rows[0][2])
        self.assertIn("I put on", o_rows[1][2])

        # 6. First1KGreek TEI parser
        tei = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>'
            '<div type="edition" xml:lang="grc">'
            '<div type="textpart" subtype="chapter" n="1">'
            '<div type="textpart" subtype="section" n="1">'
            "<p>Ἐπειδὴ ὁρῶ, κράτιστε Διόγνητε, ὑπερεσπουδακότα σε τὴν θεοσέβειαν τῶν Χριστιανῶν μαθεῖν.</p>"
            "</div></div></div></body></text></TEI>"
        )
        g_rows = bw.parse_first1k_tei(tei)
        self.assertEqual(len(g_rows), 1)
        self.assertEqual(g_rows[0][1], "1.1")
        self.assertIn("Διόγνητε", g_rows[0][2])

        # 7. Wikisource JSON parser (strips .wst-header & boilerplate)
        ws_json = json.dumps(
            {
                "parse": {
                    "revid": 12345,
                    "text": {
                        "*": (
                            '<div class="wst-header">Header nav</div>'
                            "<p>The prophet Ezekiel in his vision beheld the chariot of the Cherubim in glory.</p>"
                        )
                    },
                }
            }
        )
        w_rows = bw.parse_wikisource_json(ws_json, "Homily 1")
        self.assertEqual(len(w_rows), 1)
        self.assertIn("Ezekiel", w_rows[0][2])

    def test_end_to_end_build_determinism_and_content_release_verify(self) -> None:
        cache = self.tmp / "cache"
        cache.mkdir()

        def write_file(rel: str, content: bytes) -> Dict[str, Any]:
            p = cache / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
            return {
                "filename": rel,
                "url": f"https://example.org/{rel}",
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content),
            }

        f_en = write_file(
            "en/bede.txt",
            (
                "*** START OF THE PROJECT GUTENBERG EBOOK BEDE ***\n\n"
                "BOOK I\n\n"
                "Britain, an island in the Atlantic, formerly called Albion, lies to the north-west.\n\n"
                "*** END OF THE PROJECT GUTENBERG EBOOK BEDE ***\n"
            ).encode("utf-8"),
        )
        f_ws = write_file(
            "ws/macarius.json",
            json.dumps(
                {"parse": {"revid": 99, "text": {"*": "<p>The soul that truly seeks the Lord receives heavenly fire.</p>"}}}
            ).encode("utf-8"),
        )
        f_la = write_file(
            "la/isidore.shtml",
            "<html><body><p>Disciplina a discendo nomen accepit, unde et scientia dici potest.</p></body></html>".encode("utf-16"),
        )
        f_grc = write_file(
            "grc/diognetus.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>'
                '<div type="edition" xml:lang="grc"><div type="textpart" subtype="chapter" n="1">'
                "<p>Ἐπειδὴ ὁρῶ, κράτιστε Διόγνητε, ὑπερεσπουδακότα σε μαθεῖν.</p>"
                "</div></div></body></text></TEI>"
            ).encode("utf-8"),
        )

        manifest = {
            "format": "andcross-pre800-wave3-sources/1",
            "sources": [
                {
                    "id": "syn-bede-en",
                    "resource_id": "fathers:patristic-wave3-pd",
                    "collection": "early_christian",
                    "work_id": "bede/ecclesiastical-history",
                    "author": "Venerable Bede",
                    "work_title": "Ecclesiastical History",
                    "language": "en",
                    "language_original": "la",
                    "date_start": 731,
                    "date_end": 731,
                    "century": 8,
                    "edition": "Sellar 1907",
                    "translator": "A. M. Sellar",
                    "publication_year": 1907,
                    "translator_death_year": 1914,
                    "license": "pd",
                    "license_key": "pd-patristic",
                    "format": "gutenberg",
                    "files": [f_en],
                },
                {
                    "id": "syn-macarius-en",
                    "resource_id": "fathers:patristic-wave3-cc-by-sa",
                    "collection": "early_christian",
                    "work_id": "pseudo-macarius/fifty-spiritual-homilies",
                    "author": "Pseudo-Macarius",
                    "work_title": "Fifty Spiritual Homilies",
                    "language": "en",
                    "language_original": "grc",
                    "date_start": 380,
                    "date_end": 400,
                    "century": 4,
                    "edition": "Mason 1921",
                    "translator": "A. J. Mason",
                    "publication_year": 1921,
                    "translator_death_year": 1928,
                    "license": "cc-by-sa-4.0",
                    "license_key": "patristic-cc-by-sa",
                    "format": "wikisource-json",
                    "files": [{**f_ws, "section_hint": "Homily 1"}],
                },
                {
                    "id": "syn-isidore-la",
                    "resource_id": "fathers:wave3-orig-latin-pd",
                    "collection": "early_christian_orig",
                    "work_id": "isidore/etymologiae",
                    "author": "Isidore of Seville",
                    "work_title": "Etymologiae",
                    "language": "la",
                    "language_original": "la",
                    "date_start": 615,
                    "date_end": 636,
                    "century": 7,
                    "edition": "Lindsay 1911",
                    "translator": "W. M. Lindsay",
                    "publication_year": 1911,
                    "translator_death_year": 1937,
                    "license": "pd",
                    "license_key": "pd-patristic",
                    "format": "latin-library",
                    "files": [{**f_la, "section_hint": "Liber 1"}],
                },
                {
                    "id": "syn-diognetus-grc",
                    "resource_id": "fathers:wave3-orig-greek-cc-by-sa",
                    "collection": "early_christian_orig",
                    "work_id": "diognetus/epistle-to-diognetus",
                    "author": "Anonymous (Epistle to Diognetus)",
                    "work_title": "Epistle to Diognetus",
                    "language": "grc",
                    "language_original": "grc",
                    "date_start": 130,
                    "date_end": 200,
                    "century": 2,
                    "edition": "Lake 1913",
                    "translator": "Kirsopp Lake",
                    "publication_year": 1913,
                    "translator_death_year": 1946,
                    "license": "cc-by-sa-4.0",
                    "license_key": "patristic-cc-by-sa",
                    "format": "first1k-tei",
                    "files": [f_grc],
                },
            ],
        }
        src_path = self.tmp / "sources.json"
        src_path.write_text(json.dumps(manifest), encoding="utf-8")

        out1 = self.tmp / "out1"
        out2 = self.tmp / "out2"
        book1 = self.tmp / "book.jsonl.gz"
        r1 = bw.build_wave3(src_path, cache, out1, book_out=book1)
        r2 = bw.build_wave3(src_path, cache, out2)
        self.assertEqual(r1["total_passages"], 4)
        self.assertEqual(r2["total_passages"], 4)

        # Byte-identical deterministic gzip archives
        for name in ("early_christian.wave3.points.jsonl.gz", "early_christian_orig.wave3.points.jsonl.gz"):
            self.assertEqual((out1 / name).read_bytes(), (out2 / name).read_bytes())

        # Verify andcross-book/1 record carries all required schema fields
        with gzip.open(book1, "rt", encoding="utf-8") as fh:
            brec = json.loads(fh.readline())
        self.assertEqual(brec["contract"], "andcross-book/1")
        for req in ("id", "volume", "ccel_id", "seq", "type", "text", "c", "original", "h_corrected", "h", "work"):
            self.assertIn(req, brec)

        # Tampered cached file must fail SHA-256 verification
        (cache / "en/bede.txt").write_bytes(b"tampered")
        with self.assertRaisesRegex(bw.BuildError, "SHA-256 mismatch"):
            bw.build_wave3(src_path, cache, self.tmp / "out_bad")

        # Verify exported gzipped JSONL records enforce strict PD vs CC BY-SA bucket isolation
        with gzip.open(out1 / "early_christian.wave3.points.jsonl.gz", "rt", encoding="utf-8") as fh:
            en_rows = [json.loads(line) for line in fh]
        with gzip.open(out1 / "early_christian_orig.wave3.points.jsonl.gz", "rt", encoding="utf-8") as fh:
            orig_rows = [json.loads(line) for line in fh]
        self.assertGreaterEqual(len(en_rows), 2)
        self.assertGreaterEqual(len(orig_rows), 2)
        for row in en_rows + orig_rows:
            p = row["payload"]
            res = p["resource"]
            if res.endswith("-pd"):
                self.assertEqual(p["license"], "pd-patristic")
            elif res.endswith("-cc-by-sa"):
                self.assertEqual(p["license"], "patristic-cc-by-sa")

    def test_greek_beta_code_regression_guard_in_wave3_builder(self) -> None:
        cache = self.tmp / "cache_bad_grc"
        cache.mkdir()
        bad_tei = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>'
            '<div type="edition" xml:lang="grc"><div type="textpart" subtype="chapter" n="1">'
            "<p>ξονφιδο ενιμ ϝος βενε εχερξιτατος εσσε ιν σαξρις λιτερις</p>"
            "</div></div></body></text></TEI>"
        ).encode("utf-8")
        p = cache / "bad.xml"
        p.write_bytes(bad_tei)
        manifest = {
            "format": "andcross-pre800-wave3-sources/1",
            "sources": [
                {
                    "id": "bad-grc",
                    "resource_id": "fathers:wave3-orig-greek-cc-by-sa",
                    "collection": "early_christian_orig",
                    "work_id": "test/bad",
                    "author": "Anonymous",
                    "work_title": "Bad Greek",
                    "language": "grc",
                    "language_original": "grc",
                    "date_start": 150,
                    "date_end": 150,
                    "century": 2,
                    "edition": "Test 1900",
                    "translator": "Test",
                    "publication_year": 1900,
                    "translator_death_year": 1920,
                    "license": "cc-by-sa-4.0",
                    "license_key": "patristic-cc-by-sa",
                    "format": "first1k-tei",
                    "files": [
                        {
                            "filename": "bad.xml",
                            "url": "https://example.org/bad.xml",
                            "sha256": hashlib.sha256(bad_tei).hexdigest(),
                            "bytes": len(bad_tei),
                        }
                    ],
                }
            ],
        }
        src_path = self.tmp / "bad_sources.json"
        src_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(bw.BuildError, "Greek beta-code Latin corruption"):
            bw.build_wave3(src_path, cache, self.tmp / "out")


if __name__ == "__main__":
    unittest.main()
