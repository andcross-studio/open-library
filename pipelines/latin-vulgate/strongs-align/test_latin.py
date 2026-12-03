"""The Latin side on a toy Lemma Bank: WORDS line → LiLa record, node → dictionary entries.

Fixture records and entries are a few words of the LiLa Lemma Bank and Lewis & Short (CC BY-SA 4.0).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import latin as LT  # noqa: E402
import whitaker as W  # noqa: E402

L, D = LT.L, LT.D  # the Latin lexicon's LiLa and dictionary readers


def item(i, label, pos, infl=None, genders=(), parent=None):
    return L.Item(id=i, label=label, forms=(label,), pos=pos, infl=infl, genders=frozenset(genders), parent=parent)


def entry(i, head, pos=None, see=None, homograph=None):
    return D.Entry(id=i, source=i.split(":")[0], key=i.split(":")[1], headword=head, homograph=homograph, pos=pos, cls=None, see=see)


_ids = iter(range(1, 1000))


def wline(cit, pos, which=0, var=0, gender="", kind=""):
    return W.Entry(next(_ids), (cit, "", "", ""), pos, which, var, gender, kind, "A", "", cit)


class Nodes(unittest.TestCase):
    def setUp(self):
        bank = L.Bank.build([
            item("lemma:4810", "deus", "proper_noun", "n2", "m"),
            item("lemma:99132", "deus", "noun", "n2e", "m"),
            item("lemma:130905", "ut", "adverb", "i"),
            item("lemma:130906", "ut", "conjunction", "i"),
            item("lemma:92897", "caro", "noun", "n3", "f"),
            item("lemma:92896", "caro", "verb", "v1r"),
            item("lemma:10892", "iordanes", "proper_noun", "n3", "m"),
        ])
        links = {"lemma:99132": [("ls:deus", "ls"), ("elem:deus", "elem")], "lemma:130905": [("ls:ut", "ls")],
                 "lemma:130906": [("elem:ut", "elem")], "lemma:92897": [("ls:caro2", "ls"), ("ls:carnis", "ls")],
                 "lemma:92896": [("ls:caro1", "ls")], "lemma:10892": [("ls:Jordanes", "ls")]}
        ls = {e.id: e for e in [entry("ls:deus", "dĕus", "noun"), entry("ls:ut", "ut", "adverb"),
                                entry("ls:caro2", "căro", "noun", homograph=2), entry("ls:carnis", "carnis", see="caro"),
                                entry("ls:caro1", "cāro", "verb", homograph=1), entry("ls:Jordanes", "Jordanes", "proper_noun")]}
        self.X = LT.Lexicon(bank, links, ls, {"deus": ["ls:deus"], "ut": ["ls:ut"]})

    def test_linked_record_beats_unlinked_duplicate(self):
        self.assertEqual(self.X.nodes_of(wline("deus", "N", 2, 1, "M", "T")), ("lemma:99132",))

    def test_class_separates_homographs(self):
        self.assertEqual(self.X.nodes_of(wline("caro", "N", 3, 1, "F", "T")), ("lemma:92897",))
        self.assertEqual(self.X.nodes_of(wline("caro", "V", 1, 1)), ("lemma:92896",))

    def test_entries_rank_and_sibling(self):
        self.assertEqual(self.X.entries("lemma:92897"), ["ls:caro2", "ls:carnis"])  # the full entry before "= caro"
        self.assertEqual(self.X.entries("lemma:99132"), ["ls:deus", "elem:deus"])
        # the conjunction's record has only Lewis 1890; Lewis & Short filed ut under the adverb's
        self.assertEqual(self.X.entries("lemma:130906"), ["ls:ut", "elem:ut"])

    def test_unknown_names(self):
        self.assertEqual(self.X.unknown_nodes("Jordanem"), ("lemma:10892",))
        self.assertEqual(self.X.unknown_nodes("Philisthiim"), ("form:philisthiim",))
        self.assertEqual(self.X.unknown_nodes("iordanem"), ("form:iordanem",))  # endings only for capitalized words


if __name__ == "__main__":
    unittest.main()
