#!/usr/bin/env python3
"""Tests for corrections (corrections.py, data/corrections.tsv) and the scan locator (scans.py).

    python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py'
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import corrections as C  # noqa: E402
import dictionary as D  # noqa: E402
import lila as L  # noqa: E402

RAW = Path(os.environ.get("LATLEX_RAW", HERE / ".data/raw"))


def fix(field, old, new, record="ls:x", source="ls", cid="T1"):
    return C.Correction(cid, source, record, field, old, new, "scan p. 1", "test")


class ElementTests(unittest.TestCase):
    XML = '<entryFree key="x"><orth>hoslis</orth>, <itype>is</itype>, <gen>m.</gen> <sense><hi rend="ital">a hoslile man</hi></sense></entryFree>'

    def test_text_correction_changes_what_is_read(self):
        el = ET.fromstring(self.XML)
        C.apply_to_element(el, [fix("text", "hoslile", "hostile")])
        self.assertEqual(D.entry_from_element(el, "ls", "ls:x").gloss, "a hostile man")

    def test_orth_correction_changes_the_headword_and_its_grammar_still_reads(self):
        el = ET.fromstring(self.XML)
        C.apply_to_element(el, [fix("orth", "hoslis", "hostis")])
        e = D.entry_from_element(el, "ls", "ls:x")
        self.assertEqual((e.headword, e.cls, e.genders), ("hostis", "n3", frozenset("m")))

    def test_stale_corrections_stop(self):
        for f in (fix("text", "nowhere", "x"), fix("orth", "hostis", "x")):
            with self.assertRaises(C.StaleCorrection):
                C.apply_to_element(ET.fromstring(self.XML), [f])

    def test_text_must_occur_once(self):
        el = ET.fromstring('<entryFree key="x"><orth>a</orth> teh one, teh other</entryFree>')
        with self.assertRaises(C.StaleCorrection):
            C.apply_to_element(el, [fix("text", "teh", "the")])


class LilaTests(unittest.TestCase):
    def test_item_corrections(self):
        i = L.Item(id="lemma:1", label="pallium", forms=("pallium", "palleum"), pos="noun", infl="n2n")
        i2 = C.apply_to_item(i, [fix("form", "palleum", "pallium2", "lemma:1", "lila"), fix("infl", "n2n", "n2", "lemma:1", "lila", "T2")])
        self.assertEqual((i2.forms, i2.infl), (("pallium", "pallium2"), "n2"))
        with self.assertRaises(C.StaleCorrection):
            C.apply_to_item(i, [fix("label", "palla", "x", "lemma:1", "lila")])


class FileTests(unittest.TestCase):
    def test_load_validates(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.tsv"
            head = "\t".join(C.COLUMNS) + "\n"
            p.write_text(head + "C1\tls\tls:x\tgloss\ta\tb\tscan\tme\t\n", encoding="utf-8")
            with self.assertRaises(ValueError):  # unknown field
                C.load(p)
            p.write_text(head + "C1\tls\tls:x\ttext\ta\tb\t\tme\t\n", encoding="utf-8")
            with self.assertRaises(ValueError):  # no evidence
                C.load(p)

    def test_committed_file_is_well_formed(self):
        rows = C.load()
        self.assertGreater(len(rows), 0)
        for c in rows:
            self.assertRegex(c.id, r"^LC\d{4}$")
            self.assertTrue(c.evidence.startswith("scan "), c.id)


@unittest.skipUnless((RAW / "ls1879_hocr_searchtext.txt.gz").exists() and (RAW / "lat.ls.perseus-eng2.xml").exists(), "pinned inputs not fetched (fetch.py)")
class PinnedInputTests(unittest.TestCase):
    def test_locator_golden(self):
        import scans

        for src, word, page in [("ls", "inter-lĭdo", "981"), ("ls", "ăbactus", "4"), ("ls", "jējūnus", "1013"), ("elem", "dormiō", "261")]:
            hit = scans.locate(src, word)
            self.assertEqual((hit.page.printed, hit.confirmed), (page, True), word)

    def test_every_committed_correction_applies(self):
        for src, f in (("ls", "lat.ls.perseus-eng2.xml"), ("elem", "viaf2845558.viaf001.xml")):
            entries = D.read_entries(RAW / f, src, strict=True)
            done = {c for e in entries for c in e.corrected}
            self.assertEqual(done, {c.id for c in C.load() if c.source == src})


if __name__ == "__main__":
    unittest.main()
