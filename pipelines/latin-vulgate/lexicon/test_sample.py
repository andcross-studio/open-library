#!/usr/bin/env python3
"""Tests for the precision sampler (sample.py) and the committed labels.

    python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py'
"""

from __future__ import annotations

import csv
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sample as S  # noqa: E402


class SamplerTests(unittest.TestCase):
    def test_wilson(self):
        self.assertAlmostEqual(S.wilson_low(50, 50), 0.9287, places=3)
        self.assertAlmostEqual(S.wilson_low(43, 44), 0.8822, places=3)
        self.assertEqual(S.wilson_low(0, 0), 0.0)

    def test_rank_is_fixed_and_independent_of_the_pool(self):
        self.assertEqual(S.rank("ls", "exact", "ls:amo"), S.rank("ls", "exact", "ls:amo"))
        self.assertNotEqual(S.rank("ls", "exact", "ls:amo"), S.rank("ls", "variant", "ls:amo"))


class LabelFileTests(unittest.TestCase):
    def test_every_committed_label_is_complete(self):
        files = sorted((HERE / "labels").glob("*-*.tsv"))
        self.assertEqual(len(files), 6)
        for p in files:
            with open(p, encoding="utf-8") as f:
                first = f.readline()
                self.assertIn("model-labelled", first, p.name)
                rows = list(csv.DictReader(f, delimiter="\t"))
            self.assertGreaterEqual(len(rows), 40, p.name)
            for r in rows:
                self.assertIn(r["label"], {"y", "n", "?"}, f"{p.name} {r['entry']}")
                if r["label"] != "y":
                    self.assertTrue(r["note"], f"{p.name} {r['entry']}: a non-y label needs a note")

    def test_overrides_are_well_formed(self):
        with open(HERE / "data/overrides.tsv", encoding="utf-8") as f:
            rows = list(csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"))
        for r in rows:
            self.assertRegex(r["entry"], r"^(ls|elem):")
            self.assertRegex(r["lila"], r"^(-|lemma:\d+|hypolemma:\d+)$")
            self.assertEqual(r["decided_by"], "council codex+opus")
            self.assertTrue(r["note"])


if __name__ == "__main__":
    unittest.main()
