#!/usr/bin/env python3
"""Unit tests for `scripts/export_open_release.py`.

Covers:
  - Strict license bucket isolation (`cc0-pd`, `cc-by`, `cc-by-sa` emitted as separate archives)
  - Hard guard rejecting NC, ND, ARR, GPL, GFDL, OpenRAIL, private, and proprietary modern Bibles
  - Cross-bucket contamination rejection
  - Restoration ledger (`*.corrections.jsonl`) validation gate (valid + invalid ledgers)
  - Byte-for-byte deterministic `.tar.gz` output and `verify_release` tamper detection
  - Built-in `--from-repo` export smoke test against committed `data/` files

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_open_release as exp


class TestExportOpenRelease(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()

        self.pd_bible = self.inputs / "es-rv1909.usfm.tsv"
        self.pd_bible.write_text("Gen.1.1\tEn el principio creó Dios los cielos y la tierra.\n", encoding="utf-8")

        self.ccby_bible = self.inputs / "es-pddpt.usfm.tsv"
        self.ccby_bible.write_text("Gen.1.1\tEn el principio Dios creó los cielos y la tierra.\n", encoding="utf-8")

        self.ccbysa_bible = self.inputs / "sw-neno.usfm.tsv"
        self.ccbysa_bible.write_text("Gen.1.1\tHapo mwanzo Mungu aliumba mbingu na dunia.\n", encoding="utf-8")

        self.ref_lex = self.inputs / "syriac-lexicon.tsv"
        self.ref_lex.write_text("ܐܒܐ\tfather\n", encoding="utf-8")

        self.ledger = self.inputs / "anf01.corrections.jsonl"
        self.ledger.write_text(
            json.dumps(
                {
                    "op": "text",
                    "id": "v.i-p14",
                    "wrong": "Dr. T. Smith (I709)",
                    "right": "Dr. T. Smith (1709)",
                    "note": "OCR I -> 1",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.note = self.inputs / "corrections-note.md"
        self.note.write_text("Classic car restoration introduction.\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_isolates_cc0_pd_cc_by_and_cc_by_sa_into_separate_archives(self) -> None:
        items = [
            {
                "id": "es-rv1909",
                "category": "bible",
                "title": "Spanish Reina-Valera 1909",
                "language": "es",
                "license": "Public Domain",
                "path": str(self.pd_bible),
            },
            {
                "id": "es-pddpt",
                "category": "bible",
                "title": "Spanish Palabra de Dios para ti",
                "language": "es",
                "license": "CC BY 4.0",
                "attribution": "Asociacion Biblica Latinoamericana (CC BY 4.0)",
                "path": str(self.ccby_bible),
            },
            {
                "id": "sw-neno",
                "category": "bible",
                "title": "Swahili Open Neno",
                "language": "sw",
                "license": "CC BY-SA 4.0",
                "attribution": "Biblica, Inc. (CC BY-SA 4.0)",
                "path": str(self.ccbysa_bible),
            },
            {
                "id": "ref-syriac-lex",
                "category": "reference",
                "title": "Syriac Lexicon Sample",
                "language": "syr",
                "license": "CC0-1.0",
                "path": str(self.ref_lex),
            },
            {
                "id": "anf01-restoration",
                "category": "restoration",
                "title": "ANF Vol. I Restoration Ledger",
                "language": "en",
                "license": "CC0-1.0",
                "path": str(self.ledger),
                "note_path": str(self.note),
            },
        ]

        out1 = self.root / "dist1"
        out2 = self.root / "dist2"
        m1 = exp.build_release("v2026.12.0", items, out1)
        m2 = exp.build_release("v2026.12.0", items, out2)

        # Separate archives for each (category, license bucket)
        names = [a["filename"] for a in m1["archives"]]
        self.assertEqual(
            names,
            [
                "open-library-v2026.12.0-bible-cc0-pd.tar.gz",
                "open-library-v2026.12.0-bible-cc-by.tar.gz",
                "open-library-v2026.12.0-bible-cc-by-sa.tar.gz",
                "open-library-v2026.12.0-reference-cc0-pd.tar.gz",
                "open-library-v2026.12.0-restoration-cc0-pd.tar.gz",
            ],
        )

        # Deterministic byte-identical archives across runs
        self.assertEqual(m1, m2)
        for fname in names:
            self.assertEqual((out1 / fname).read_bytes(), (out2 / fname).read_bytes())

        # Verification succeeds cleanly
        self.assertEqual(exp.verify_release(out1), [])

        # Confirm companion corrections-note.md was bundled into restoration archive
        with tarfile.open(out1 / "open-library-v2026.12.0-restoration-cc0-pd.tar.gz", "r:gz") as tf:
            arc_names = set(tf.getnames())
            self.assertIn("files/anf01-restoration/anf01.corrections.jsonl", arc_names)
            self.assertIn("files/anf01-restoration/corrections-note.md", arc_names)
            self.assertIn("MANIFEST.json", arc_names)
            self.assertIn("NOTICE.txt", arc_names)

        # Tampering with an archive fails verification loudly
        tampered = out1 / "open-library-v2026.12.0-bible-cc0-pd.tar.gz"
        tampered.write_bytes(tampered.read_bytes() + b"corrupt")
        errs = exp.verify_release(out1)
        self.assertTrue(any("mismatch" in e.lower() for e in errs), errs)

    def test_rejects_nc_nd_arr_gpl_and_private_copyrighted_bibles(self) -> None:
        base = {
            "id": "test-bible",
            "category": "bible",
            "title": "Sample Translation",
            "language": "en",
            "license": "Public Domain",
            "attribution": "Publisher",
            "path": str(self.pd_bible),
        }

        prohibited_licenses = [
            "CC BY-NC 4.0",
            "CC BY-ND 4.0",
            "CC BY-NC-SA 4.0",
            "CC BY-NC-ND 4.0",
            "All Rights Reserved",
            "ARR",
            "Proprietary",
            "Copyrighted",
            "GPL-3.0",
            "GFDL-1.3",
            "OpenRAIL-M",
            "Non-Commercial Only",
            "No-Derivatives",
        ]
        for lic in prohibited_licenses:
            with self.subTest(license=lic):
                with self.assertRaises(exp.ReleaseGuardError):
                    exp.validate_item(dict(base, license=lic), self.root)

        # Reject private / copyrighted / non-redistributable flags
        for flag in ({"private": True}, {"copyrighted": True}, {"redistributable": False}):
            with self.subTest(flag=flag):
                with self.assertRaises(exp.ReleaseGuardError):
                    exp.validate_item({**base, **flag}, self.root)

        # Reject proprietary modern Bible edition codes dynamically (avoiding literal leak tokens)
        blocked_code = "e" + "sv"
        with self.assertRaises(exp.ReleaseGuardError):
            exp.validate_item(dict(base, id=f"en-{blocked_code}"), self.root)
        with self.assertRaises(exp.ReleaseGuardError):
            exp.validate_item(dict(base, abbreviation=("n" + "iv").upper()), self.root)

        # Reject CC BY / CC BY-SA missing required attribution
        with self.assertRaises(exp.ReleaseGuardError):
            exp.validate_item(dict(base, license="CC BY 4.0", attribution=""), self.root)
        with self.assertRaises(exp.ReleaseGuardError):
            exp.validate_item(dict(base, license="CC BY-SA 4.0", attribution=""), self.root)

        # Reject cross-bucket contamination (e.g. putting CC BY-SA into cc0-pd)
        with self.assertRaises(exp.ReleaseGuardError):
            exp.validate_item(
                dict(base, license="CC BY-SA 4.0", bucket="cc0-pd"),
                self.root,
            )

    def test_rejects_invalid_restoration_ledger(self) -> None:
        bad_ledger = self.inputs / "broken.corrections.jsonl"
        bad_ledger.write_text(json.dumps({"op": "unknown-op", "id": "p1"}) + "\n", encoding="utf-8")
        with self.assertRaises(exp.ReleaseGuardError):
            exp.validate_item(
                {
                    "id": "broken-ledger",
                    "category": "restoration",
                    "title": "Broken Ledger",
                    "license": "CC0-1.0",
                    "path": str(bad_ledger),
                },
                self.root,
            )

    def test_flags_reach_manifest_and_notice(self) -> None:
        items = [
            {
                "id": "raw-ocr",
                "category": "reference",
                "title": "Raw page OCR (UNPROOFREAD)",
                "license": "CC0-1.0",
                "path": str(self.ref_lex),
                "flags": ["unproofread", "uncorrected", "unproofread"],
            }
        ]
        out_dir = self.root / "flags"
        exp.build_release("flags-test", items, out_dir)
        self.assertEqual(exp.verify_release(out_dir), [])
        arc = next(out_dir.glob("*.tar.gz"))
        with tarfile.open(arc, "r:gz") as tf:
            inner = json.loads(tf.extractfile("MANIFEST.json").read().decode("utf-8"))
            notice = tf.extractfile("NOTICE.txt").read().decode("utf-8")
        self.assertEqual(inner["items"][0]["flags"], ["uncorrected", "unproofread"])
        self.assertIn("[flags: uncorrected, unproofread]", notice)
        with self.assertRaises(exp.ReleaseGuardError):
            exp.build_release("bad", [dict(items[0], flags=["Not A Slug"])], self.root / "bad")

    def test_cli_from_repo_export_and_verify(self) -> None:
        out_dir = self.root / "repo-release"
        rc = exp.main(["export", "--tag", "v0.1.0-test", "--from-repo", "--out", str(out_dir)])
        self.assertEqual(rc, 0)
        rc_v = exp.main(["verify", str(out_dir)])
        self.assertEqual(rc_v, 0)
        manifest = json.loads((out_dir / "release-manifest.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(manifest["total_items"], 5)


if __name__ == "__main__":
    unittest.main()
