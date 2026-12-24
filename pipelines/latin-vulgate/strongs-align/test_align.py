"""The aligner on toy corpora: it learns pairs, picks the lemma of an ambiguous word, and the
emission prior breaks a tie no alignment can."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import align as AL  # noqa: E402


def corpus(units):
    c = AL.Corpus()
    for k, (src, tgt) in enumerate(units):
        forms = [p[0] for p in tgt]
        c.add(f"U.{k}", src, [p[1] for p in tgt], forms)
    return c


def best(res, src):
    c = res.corpus
    s = c._src_ids[src]
    pairs = [(p.links, c.node_names[n]) for (a, n), p in res.pairs.items() if a == s and p.links]
    return max(pairs)[1] if pairs else None


class Align(unittest.TestCase):
    def test_learns_pairs_and_lemmas(self):
        # "est" may be sum or edo; εἰμί always meets it, and "edit" (only edo) meets ἐσθίω
        units = [
            (["G1510", "G2316"], [("est", ("sum", "edo")), ("deus", ("deus",))]),
            (["G1510", "G26"], [("est", ("sum", "edo")), ("caritas", ("caritas",))]),
            (["G2068", "G740"], [("edit", ("edo",)), ("panem", ("panis",))]),
            (["G2068", "G2316"], [("edit", ("edo",)), ("deus", ("deus",))]),
            (["G1510", "G740"], [("est", ("sum", "edo")), ("panis", ("panis",))]),
            (["G26", "G2316"], [("caritas", ("caritas",)), ("deus", ("deus",))]),
        ]
        res = AL.align(corpus(units))
        self.assertEqual(best(res, "G2316"), "deus")
        self.assertEqual(best(res, "G26"), "caritas")
        self.assertEqual(best(res, "G2068"), "edo")
        self.assertEqual(best(res, "G1510"), "sum")

    def test_emission_breaks_ties(self):
        # "ut" is the conjunction's only form but one of utor's three: ἵνα gets the conjunction
        units = [(["G2443", "G1"], [("ut", ("ut", "utor")), ("a", ("a",))]) for _ in range(5)]
        units += [(["G5530"], [("utitur", ("utor",))]), (["G5530"], [("uti", ("utor",))])]
        res = AL.align(corpus(units))
        self.assertEqual(best(res, "G2443"), "ut")

    def test_equal_weights_take_the_first_on_every_machine(self):
        w = 0.1 + 0.2  # 0.30000000000000004, which another machine's arithmetic may make 0.3
        self.assertEqual(AL._best([(0, 0, 0.1), (1, 1, 0.3), (2, 2, w)]), (1, 1, 0.3))
        self.assertEqual(AL._best([(0, 0, 0.3), (1, 1, 0.300001)]), (1, 1, 0.300001))

    def test_counts(self):
        res = AL.align(corpus([(["G1"], [("a", ("a",))]), (["G1"], [("a", ("a",))])]))
        c = res.corpus
        p = res.pairs[(c._src_ids["G1"], c._node_ids["a"])]
        self.assertEqual((p.links, p.units), (2, [0, 1]))
        self.assertEqual(res.src_count[c._src_ids["G1"]], 2)


if __name__ == "__main__":
    unittest.main()
