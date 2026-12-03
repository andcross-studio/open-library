#!/usr/bin/env python3
"""Golden examples for headword normalization (normalize.py).

    python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py'
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from normalize import expand_alt, norm, skeleton, split_homograph, strip_marks  # noqa: E402

# (as printed in a source, the exact key)
NORM_GOLDEN = [
    ("Ăărōn", "aaron"),            # breves and macrons, capital
    ("abăcŭlus", "abaculus"),
    ("ab-aliēnō", "abalieno"),     # Lewis Elementary's hyphenated compounds
    ("Jūpĭter", "iupiter"),        # j → i
    ("Vergilius", "uergilius"),    # v → u
    ("vŏlvo", "uoluo"),
    ("bărўpī^cron", "barypicron"), # Perseus: Cyrillic ў for y-breve, ^ after a letter
    ("Æneas", "aeneas"),           # ligatures
    ("cœlum", "coelum"),
    ("quæstor", "quaestor"),
    ("aër", "aer"),                # diaeresis
    ("ā", "a"),
    ("sēmĭ-vĭr", "semiuir"),
    ("Jēsūs", "iesus"),
    ("A. a.", "aa"),               # punctuation and spaces go
    ("ĕgo", "ego"),
    ("ūnus", "unus"),
]

# (as printed, the fuzzy-stage skeleton)
SKELETON_GOLDEN = [
    ("inlustris", "ilustris"), ("illustris", "ilustris"),      # in- assimilation
    ("adfero", "afero"), ("affero", "afero"),                  # ad-
    ("conlēga", "colega"), ("collēga", "colega"),              # con-
    ("obpōno", "opono"), ("oppōno", "opono"),                  # ob-
    ("philosophia", "filosofia"),                              # Greek spellings
    ("Hierosolyma", "ierosolima"),
    ("caelum", "celum"), ("coelum", "celum"), ("cēlum", "celum"),
    ("nuntius", "nuntius"), ("nuncius", "nuncius"),            # -ci-/-ti- is a fuzzy rule, not the skeleton
    ("Tityos", "titios"), ("tichius", "ticius"),               # …so these stay apart
    ("aër", "aer"), ("ăēr", "aer"), ("coëmo", "coemo"),        # a marked e is not a diphthong
    ("praemĭum", "premium"),
    ("Hĕbraeus", "ebreus"),
]


class NormTests(unittest.TestCase):
    def test_golden(self):
        for printed, key in NORM_GOLDEN:
            with self.subTest(printed=printed):
                self.assertEqual(norm(printed), key)

    def test_idempotent(self):
        for printed, key in NORM_GOLDEN:
            self.assertEqual(norm(key), key)

    def test_strip_marks_keeps_case_and_punctuation(self):
        self.assertEqual(strip_marks("Ăărōn,"), "Aaron,")
        self.assertEqual(strip_marks("ab-aliēnō"), "ab-alieno")


class SkeletonTests(unittest.TestCase):
    def test_golden(self):
        for printed, key in SKELETON_GOLDEN:
            with self.subTest(printed=printed):
                self.assertEqual(skeleton(printed), key)

    def test_assimilation_only_at_the_start(self):
        # "-adf-" inside a word is not a prefix
        self.assertEqual(skeleton("quadfidus"), "quadfidus")

    def test_skeleton_of_a_skeleton_is_stable_for_plain_words(self):
        for w in ("rosa", "dominus", "uerbum", "deus"):
            self.assertEqual(skeleton(skeleton(w)), skeleton(w))


class HomographTests(unittest.TestCase):
    def test_split(self):
        self.assertEqual(split_homograph("abactus2"), ("abactus", 2))
        self.assertEqual(split_homograph("A1"), ("A", 1))
        self.assertEqual(split_homograph("malus"), ("malus", None))
        self.assertEqual(split_homograph("12"), ("12", None))  # a number alone is not a homograph


class ExpandAltTests(unittest.TestCase):
    def test_alternative_ending(self):
        self.assertEqual(expand_alt("quaestōrīcĭus", "-tĭus"), "quaestoritius")
        self.assertEqual(expand_alt("contio", "-cio"), "concio")

    def test_alternative_beginning(self):
        self.assertEqual(expand_alt("irrĭgātĭo", "inr-"), "inrigatio")
        self.assertEqual(expand_alt("illustris", "inl-"), "inlustris")

    def test_whole_word(self):
        self.assertEqual(expand_alt("ăbăcus", "ăbax"), "abax")

    def test_unplaceable(self):
        self.assertIsNone(expand_alt("x", "-abc"))
        self.assertIsNone(expand_alt("ab", "abc-"))
        self.assertIsNone(expand_alt("rosa", "-"))


if __name__ == "__main__":
    unittest.main()
