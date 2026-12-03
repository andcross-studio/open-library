#!/usr/bin/env python3
"""Offline unit & integration tests for cc0/pipelines/early-historians.

Runs with Python 3.9+ standard library only, zero network access.
Verifies:
  - sources.json SHA-256 manifest schema & strict CC BY-SA vs PD isolation
  - fetch.py pin verification, User-Agent header, and mismatch refusal
  - metadata.py standardized witness taxonomy (NEVER Church Fathers / proto-orthodox)
  - parsers.py TEI XML (<del> preserved for Testimonium Flavianum), UTF-16 BOM,
    Latin Library HTML anchors, EJW spam stripping, Pliny 10.96-97 alignment,
    and monotonic DP chapter alignment
  - export_historians.py deterministic gzip (mtime=0), andcross-book/1 output,
    landmark verification, and strict license bucket isolation
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import export_historians as eh  # noqa: E402
import fetch as eh_fetch  # noqa: E402
import metadata as eh_meta  # noqa: E402
import parsers as eh_parsers  # noqa: E402


class ManifestAndFetchTests(unittest.TestCase):
    def test_committed_manifest_passes_check(self) -> None:
        manifest = eh_fetch.load_manifest(HERE / "sources.json")
        errs = eh_fetch.check_manifest(manifest)
        self.assertEqual(errs, [], f"manifest check failed: {errs}")
        self.assertGreaterEqual(len(manifest["sources"]), 200)

    def test_manifest_refuses_cc_by_sa_on_english_or_pd_on_perseus(self) -> None:
        bad_en = {
            "format": "andcross-early-historians-sources/1",
            "sources": [
                {
                    "id": "bad-en",
                    "group": "josephus",
                    "wave": "A",
                    "language": "en",
                    "license": "classical-cc-by-sa",
                    "file": "en/x.txt",
                    "url": "https://example.org/x.txt",
                    "bytes": 10,
                    "sha256": "0" * 64,
                }
            ],
        }
        errs = eh_fetch.check_manifest(bad_en)
        self.assertTrue(any("pure 'pd-classical'" in e for e in errs))

        bad_perseus = {
            "format": "andcross-early-historians-sources/1",
            "sources": [
                {
                    "id": "bad-grc",
                    "group": "josephus",
                    "wave": "A",
                    "language": "grc",
                    "license": "pd-classical",
                    "file": "grc/x.xml",
                    "url": "https://raw.githubusercontent.com/PerseusDL/canonical-greekLit/main/x.xml",
                    "bytes": 10,
                    "sha256": "0" * 64,
                }
            ],
        }
        errs2 = eh_fetch.check_manifest(bad_perseus)
        self.assertTrue(any("classical-cc-by-sa" in e for e in errs2))

    def test_fetch_one_verifies_pin_and_refuses_mismatch(self) -> None:
        payload = b"hello josephus"
        digest = hashlib.sha256(payload).hexdigest()
        entry = {
            "id": "test-src",
            "file": "en/test.txt",
            "url": "https://example.org/test.txt",
            "bytes": len(payload),
            "sha256": digest,
        }
        with tempfile.TemporaryDirectory() as td:
            src_dir = Path(td)
            with mock.patch.object(eh_fetch, "download_bytes", return_value=payload):
                sid, status, nbytes, got_sha = eh_fetch.fetch_one(entry, src_dir)
                self.assertEqual((sid, status, nbytes, got_sha), ("test-src", "fetched", len(payload), digest))
            # Cached hit without network
            with mock.patch.object(eh_fetch, "download_bytes", side_effect=AssertionError("should not download")):
                sid, status, nbytes, got_sha = eh_fetch.fetch_one(entry, src_dir)
                self.assertEqual(status, "ok")
            # Tampered download refused
            bad_entry = dict(entry, file="en/bad.txt")
            with mock.patch.object(eh_fetch, "download_bytes", return_value=b"tampered"):
                with self.assertRaisesRegex(ValueError, "pin mismatch"):
                    eh_fetch.fetch_one(bad_entry, src_dir)
                self.assertFalse((src_dir / "en/bad.txt").exists())

    def test_user_agent_constant(self) -> None:
        self.assertEqual(eh_fetch.USER_AGENT, "andcross-fetch/1.0")


class MetadataTaxonomyTests(unittest.TestCase):
    def test_all_catalog_works_follow_witness_taxonomy(self) -> None:
        self.assertGreaterEqual(len(eh_meta.WORK_CATALOG), 70)
        for wid, w in eh_meta.WORK_CATALOG.items():
            w.validate()
            self.assertIn(w.category, eh_meta.VALID_CATEGORIES)
            self.assertIn(w.tradition, eh_meta.VALID_TRADITIONS)
            self.assertIn(w.age_id, eh_meta.VALID_AGE_IDS)
            self.assertFalse(w.resource_en.startswith("fathers:"), wid)
            if w.resource_orig:
                self.assertFalse(w.resource_orig.startswith("fathers:"), wid)
            label = eh_meta.format_witness_label(w, "1.1")
            self.assertLessEqual(len(label), 200)
            self.assertNotIn("Church Fathers", label)

    def test_refuses_church_fathers_or_mixed_license(self) -> None:
        bad = eh_meta.WorkMeta(
            work_id="bad/test",
            work_title="Test",
            author="Tacitus",
            author_short="Tacitus",
            category="Church Fathers",
            tradition="proto-orthodox",
            age_id="pre-nicaea",
            date_start=116,
            date_end=116,
            century=2,
            language_original="la",
            wave="A",
            resource_en="history:tacitus",
            resource_orig=None,
        )
        with self.assertRaises(ValueError):
            bad.validate()


class ParserUnitTests(unittest.TestCase):
    def test_josephus_tei_preserves_del_testimonium_and_sibling_milestones(self) -> None:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <TEI xmlns="http://www.tei-c.org/ns/1.0">
          <text><body>
            <div type="textpart" subtype="book" n="18">
              <milestone n="3" unit="Whiston_chapter"/>
              <milestone n="3" unit="Whiston_section"/>
              <div type="textpart" subtype="section" n="63">
                <p><del>Γίνεται δὲ κατὰ τοῦτον τὸν χρόνον Ἰησοῦς σοφὸς ἀνήρ.</del></p>
              </div>
              <div type="textpart" subtype="section" n="64">
                <p><del>καὶ αὐτὸν ἐνδείξει τῶν πρώτων ἀνδρῶν παρʼ ἡμῖν σταυρῷ ἐπιτετιμηκότος Πιλάτου.</del></p>
              </div>
            </div>
          </body></text>
        </TEI>"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ant.xml"
            p.write_text(xml, encoding="utf-8")
            passages, w2n = eh_parsers.parse_josephus_grc_with_map(p, "josephus/antiquities-of-the-jews", True, True)
            self.assertEqual(len(passages), 1)
            self.assertEqual(passages[0].section_ref, "18.63-64")
            self.assertIn("Ἰησοῦς", passages[0].text)
            self.assertIn("Πιλάτου", passages[0].text)
            self.assertEqual(w2n["18.3.3"], ("18.63-64", [63, 64]))

    def test_utf16_bom_and_latin_library_suetonius_anchors(self) -> None:
        html_src = (
            "<html><body>"
            '<p><a name="16"></a>XVI. Afflicti suppliciis Christiani, genus hominum superstitionis novae ac maleficae.</p>'
            '<p><a name="17"></a>XVII. Adversus falsarios tunc primum repertum.</p>'
            "Suetonius</a></body></html>"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "la/suetonius").mkdir(parents=True)
            for _slug, _disp, la_slug, _re in eh_parsers.SUETONIUS_LIVES:
                fp = root / f"la/suetonius/suet.{la_slug}.html"
                if la_slug == "nero":
                    # Write UTF-16 LE with BOM, matching real Latin Library suet.nero.html
                    fp.write_bytes(html_src.encode("utf-16"))
                else:
                    fp.write_text("<html><body></body></html>", encoding="utf-8")
            # Override min anchor threshold by having 8+ anchors in a full mock
            rich_html = "<html><body>" + "".join(
                f'<p><a name="{i}"></a>{i}. ' + ("Afflicti suppliciis Christiani." if i == 16 else f"Caput {i}.") + "</p>"
                for i in range(1, 18)
            ) + "</body></html>"
            (root / "la/suetonius/suet.nero.html").write_bytes(rich_html.encode("utf-16"))
            out = eh_parsers.parse_suetonius_la(root)
            by_ref = {p.section_ref: p.text for p in out}
            self.assertIn("nero.16", by_ref)
            self.assertIn("Christiani", by_ref["nero.16"])

    def test_ejw_philo_strips_injected_spam(self) -> None:
        html_src = """<html><head><style>.x{color:red;}</style></head><body>
        <p>Emil Schurer intro paragraph.</p>
        <p>I. (1) Of other lawgivers, some have set forth what they considered to be just.</p>
        <p>(2) But Moses, rejecting both of these methods, made the beginning beautiful.</p>
        <p>Cut down your exam stress with www.test-king.com braindumps and actualtests!</p>
        <p>Go to the Philo page.</p>
        </body></html>"""
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "book1.html"
            fp.write_text(html_src, encoding="utf-8")
            out = eh_parsers.parse_philo_en_book(fp, "philo/de-opificio-mundi")
            self.assertEqual([p.section_ref for p in out], ["1", "2"])
            joined = " ".join(p.text for p in out).lower()
            self.assertNotIn("test-king", joined)
            self.assertNotIn("braindumps", joined)
            self.assertIn("lawgivers", joined)

    def test_pliny_book10_melmoth_to_standard_10_96_97(self) -> None:
        en_txt = """*** START OF THE PROJECT GUTENBERG EBOOK LETTERS OF PLINY ***
I -- To SEPTITIUS

FREQUENTLY have you urged me to collect and publish the letters I have written.

XCVII To THE EMPEROR TRAJAN

IT is my invariable rule, Sir, to refer to you in all matters concerning those who profess Christianity and Christians.

XCVIII -- TRAJAN TO PLINY

You have adopted the right course, my dearest Secundus, in investigating the charges against the Christians.
*** END OF THE PROJECT GUTENBERG EBOOK LETTERS OF PLINY ***
"""
        la_passages = [
            eh_parsers.ParsedPassage("pliny/letters", "1.1", "Frequenter hortatus es.", "la", "Book 1"),
            eh_parsers.ParsedPassage("pliny/letters", "10.96", "Sollemne est mihi, domine, de Christianis.", "la", "Book 10"),
            eh_parsers.ParsedPassage("pliny/letters", "10.97", "Actum quem debuisti, mi Secunde.", "la", "Book 10"),
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "en/pliny").mkdir(parents=True)
            (root / "en/pliny/pg2811.txt").write_text(en_txt, encoding="utf-8")
            out = eh_parsers.parse_pliny_en(root, la_passages)
            by_ref = {p.section_ref: p.text for p in out}
            self.assertIn("10.96", by_ref)
            self.assertIn("10.97", by_ref)
            self.assertIn("invariable rule", by_ref["10.96"].lower())
            self.assertIn("right course", by_ref["10.97"].lower())

    def test_monotonic_dp_aligns_tacitus_chapters(self) -> None:
        orig = [
            ("15.43", "Ceterum urbis quae domui supererant non ut post Gallica incendia."),
            ("15.44", "Et haec quidem humanis consiliis providebantur. Christus Tiberio imperitante per procuratorem Pontium Pilatum supplicio adfectus erat."),
        ]
        en = [
            "However, the parts of the city left standing were rebuilt.",
            "Such indeed were the precautions of human wisdom.",
            "Christus suffered the extreme penalty under Tiberius at the hands of Pontius Pilatus.",
        ]
        aligned = eh_parsers.align_paragraphs_to_sections(en, orig)
        by_ref = dict(aligned)
        self.assertIn("Christus", by_ref["15.44"])
        self.assertIn("precautions", by_ref["15.44"])


class ExportAndContentReleaseIntegrationTests(unittest.TestCase):
    def test_deterministic_export_and_content_release_build_verify(self) -> None:
        en_sample = [
            eh_parsers.ParsedPassage("tacitus/annals", "15.44", "Christus suffered the extreme penalty under Pontius Pilatus.", "en", "Book 15"),
            eh_parsers.ParsedPassage("josephus/antiquities-of-the-jews", "18.63-64", "Now there was about this time Jesus, a wise man.", "en", "Book 18", {"whiston_ref": "18.3.3", "niese_sections": [63, 64]}),
        ]
        orig_sample = [
            eh_parsers.ParsedPassage("tacitus/annals", "15.44", "Auctor nominis eius Christus Tiberio imperitante per procuratorem Pontium Pilatum.", "la", "Book 15"),
            eh_parsers.ParsedPassage("josephus/antiquities-of-the-jews", "18.63-64", "Γίνεται δὲ κατὰ τοῦτον τὸν χρόνον Ἰησοῦς σοφὸς ἀνήρ.", "grc", "Book 18", {"whiston_ref": "18.3.3", "niese_sections": [63, 64]}),
        ]
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "out1"
            out2 = Path(td) / "out2"
            with mock.patch.object(eh, "parse_all_sources", return_value=(en_sample, orig_sample)):
                rep1 = eh.export_all(Path(td), out1, emit_books=True, verify=False)
                rep2 = eh.export_all(Path(td), out2, emit_books=True, verify=False)

            # Byte-identical deterministic gzip archives across runs
            self.assertEqual(rep1["outputs"]["early_historians"]["sha256"], rep2["outputs"]["early_historians"]["sha256"])
            self.assertEqual(rep1["outputs"]["early_historians_orig"]["sha256"], rep2["outputs"]["early_historians_orig"]["sha256"])
            self.assertEqual(rep1["totals"]["paired_en_orig"], 2)

            # Verify strict ShareAlike isolation in exported orig records
            with gzip.open(out1 / "early_historians_orig.points.jsonl.gz", "rt", encoding="utf-8") as f:
                orig_rows = [json.loads(line) for line in f]
            for row in orig_rows:
                p = row["payload"]
                if p["resource"] == "history:orig-latin-pd":
                    self.assertEqual(p["license"], "pd-classical")
                elif p["resource"] == "history:orig-greek-cc-by-sa":
                    self.assertEqual(p["license"], "classical-cc-by-sa")
                self.assertEqual(row["vectors"], {})

            # Verify andcross-book/1 export shape
            book_path = out1 / "books" / "history_tacitus.content.jsonl.gz"
            self.assertTrue(book_path.is_file())
            with gzip.open(book_path, "rt", encoding="utf-8") as f:
                b_row = json.loads(f.readline())
            self.assertEqual(b_row["contract"], "andcross-book/1")
            self.assertEqual(b_row["align_key"], "tacitus/annals|15.44")
            self.assertEqual(b_row["category"], "classical-witness")
            self.assertEqual(b_row["tradition"], "greco-roman-pagan")

            # Verify exported English JSONL.gz records are sorted by id and pure PD
            with gzip.open(out1 / "early_historians.points.jsonl.gz", "rt", encoding="utf-8") as f:
                en_rows = [json.loads(line) for line in f]
            en_ids = [r["id"] for r in en_rows]
            self.assertEqual(en_ids, sorted(en_ids))
            self.assertGreaterEqual(len(en_rows), 2)
            for row in en_rows:
                p = row["payload"]
                self.assertEqual(p["license"], "pd-classical")
                self.assertTrue(p["resource"].startswith("history:"))

    def test_spam_guard_refuses_dirty_text(self) -> None:
        w = eh_meta.WORK_CATALOG["philo/de-opificio-mundi"]
        dirty = eh_parsers.ParsedPassage("philo/de-opificio-mundi", "1", "Check out test-king.com now", "en")
        with self.assertRaisesRegex(eh.ExportError, "spam marker"):
            eh.build_point_record(dirty, w, 1, 1)


if __name__ == "__main__":
    unittest.main()
