#!/usr/bin/env python3
"""Tests for the council's decision rule (council.py).

    python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py'
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import council  # noqa: E402

KNOWN = {"lemma:1", "lemma:2", "hypolemma:3"}


class DecideTests(unittest.TestCase):
    def test_agreement_resolves(self):
        self.assertEqual(council.decide("lemma:1", "lemma:1", KNOWN), "lemma:1")
        self.assertEqual(council.decide("hypolemma:3", "hypolemma:3", KNOWN), "hypolemma:3")

    def test_both_none_is_no_lila_lemma(self):
        self.assertEqual(council.decide("none", "none", KNOWN), "-")

    def test_anything_else_stays_open(self):
        for a, b in [("lemma:1", "lemma:2"), ("unsure", "unsure"), ("lemma:1", "unsure"), ("none", "lemma:1"), ("missing", "missing"), ("lemma:9", "lemma:9")]:
            with self.subTest(a=a, b=b):
                self.assertIsNone(council.decide(a, b, KNOWN))

    def test_only_two_members(self):
        self.assertEqual(set(council.MEMBERS), {"codex", "opus"})


if __name__ == "__main__":
    unittest.main()
