"""The gloss check and the staged decision on synthetic evidence (no inputs needed)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bible as B  # noqa: E402
import decide as DC  # noqa: E402
import gloss as GL  # noqa: E402

VOCAB = GL.Vocabulary.from_meanings(
    ["love, affection, esteem", "word, speech, saying", "discourse, talk, speech", "be unwilling; wish not to",
     "who; that; which, what", "heaven, sky", "chisel; engraving tool", "without, apart from", "make, do, build"] * 3
    + [f"filler{i}" for i in range(300)],
    ["love affection charity", "word speech discourse saying talk", "who which what that", "heaven sky", "without"])


class Gloss(unittest.TestCase):
    def test_stem(self):
        self.assertEqual(GL.stem("loves"), GL.stem("loving"))
        self.assertEqual(GL.stem("quietness"), "quiet")

    def test_agree(self):
        a = GL.agree(VOCAB, "love, affection, charity", "affection, love, esteem")
        self.assertEqual(a.label, "strong")
        self.assertEqual(GL.agree(VOCAB, "heaven", "chisel; engraving tool").label, "none")

    def test_equally_rare_words_come_by_the_alphabet(self):
        # each run of Python orders a set anew, so an order left to it differs from run to run
        english = " ".join(["zeal", "yoke", "wine", "vine", "tomb", "salt", "rope", "oxen"])
        vocab = GL.Vocabulary.from_meanings([english] + [f"filler{i}" for i in range(50)], [english])
        self.assertEqual(GL.agree(vocab, english, english).shared, ("oxen", "rope", "salt", "tomb", "vine", "wine"))

    def test_function_words_only_for_function_words(self):
        self.assertEqual(GL.agree(VOCAB, "without partiality", "without, apart from").label, "none")
        self.assertNotEqual(GL.agree(VOCAB, "without", "without, apart from", function_word=True).label, "none")

    def test_metalanguage_and_latin_ignored(self):
        self.assertEqual(GL.agree(VOCAB, "est qui per; a word sometimes preceding", "id est, qui per sometimes").shared, ())


def cand(node, links, gloss, *, group=None, share=None, occ=100, soft=None, ls=True, pos_fit=2, name_sim=0.0, tb=0.5):
    shared = {"strong": ("love", "affection"), "weak": ("make",), "none": ()}[gloss]
    score = {"strong": 12.0, "weak": 1.0, "none": 0.0}[gloss]
    return DC.Candidate(
        strongs="G1", group=group or node, node=node, links=links, refs=["JHN.3.16"], n_units=links,
        soft_a=soft if soft is not None else links, soft_b=soft if soft is not None else links, occ=occ, node_occ=50,
        ta=0.5, tb=tb, agreement=GL.Agreement(score, shared, ()), name_sim=name_sim,
        entries=[f"ls:{node}"] if ls else [], lila=[f"lemma:{node}"], label=node, share=share if share is not None else 1.0,
        pos_fit=pos_fit)


NUM = B.Number("G1", "λόγος", pos=frozenset({"noun"}), english="word speech")


def decide(cands, occ=100, num=NUM, overrides=()):
    return DC.decide_one(num, cands, occ, list(overrides), lexicon=None)


class Decide(unittest.TestCase):
    def test_one_to_many_ranked(self):
        d = decide([cand("verbum", 60, "strong", share=0.6), cand("sermo", 30, "strong", share=0.3),
                    cand("ratio", 10, "none", share=0.1)])
        self.assertEqual((d.status, d.stage), ("mapped", "aligned"))
        self.assertEqual([c.node for c in d.accepted], ["verbum", "sermo"])  # ratio: no gloss match, dropped

    def test_secondary_needs_a_tenth(self):
        d = decide([cand("verbum", 95, "strong", share=0.95), cand("sermo", 5, "strong", share=0.05)])
        self.assertEqual([c.node for c in d.accepted], ["verbum"])

    def test_strong_alignment_without_gloss_goes_to_review(self):
        d = decide([cand("finis", 53, "none", share=0.98)])
        self.assertEqual(d.status, "review")
        self.assertIn("glosses do not agree", d.reason)

    def test_homographs_in_a_group_go_to_review(self):
        d = decide([cand("levo1", 10, "strong", group="g", share=1.0), cand("levo2", 10, "strong", group="g", share=1.0)])
        self.assertEqual(d.status, "review")
        self.assertIn("homographs", d.reason)

    def test_group_member_with_lewis_short_wins(self):
        d = decide([cand("crystallum", 4, "strong", group="g"), cand("crystallus", 4, "strong", group="g", ls=False)])
        self.assertEqual([c.node for c in d.accepted], ["crystallum"])

    def test_rare_soft_evidence(self):
        d = decide([cand("area", 0, "strong", soft=0.6)], occ=2)
        self.assertEqual((d.status, d.stage), ("mapped", "aligned-rare"))
        d = decide([cand("area", 0, "strong", soft=0.6, pos_fit=0)], occ=2)
        self.assertNotEqual(d.status, "mapped")  # a noun is not rendered by a verb

    def test_rare_unspecific_alignment_is_none(self):
        d = decide([cand("dico", 1, "none", soft=1.0, tb=0.01)], occ=1)
        self.assertEqual(d.status, "none")
        self.assertTrue(d.reason.startswith("rare"))

    def test_names(self):
        name = B.Number("G11", "Ἀβραάμ", name=True, translit="Abraam", english="Abraham")
        hit = cand("abraham", 40, "none", name_sim=0.9)
        self.assertEqual([c.node for c in decide([hit], num=name).accepted], ["abraham"])
        rare = cand("abraam", 0, "none", name_sim=0.9, soft=0.8)
        self.assertIn("namesake", decide([rare], occ=1, num=name).reason)  # spelling alone is not enough
        lord = cand("dominus", 6000, "strong")  # יְהוָה: a name rendered by a common noun
        far = cand("dionysus", 0, "strong", soft=0.6, name_sim=0.2)
        self.assertEqual([c.node for c in decide([lord, far], occ=6500, num=name).accepted], ["dominus"])
        no_ls = cand("abiud", 2, "none", name_sim=0.9, ls=False)
        d = decide([no_ls], num=name)
        self.assertEqual(d.status, "none")
        self.assertIn("Lewis & Short has no entry", d.reason)

    def test_not_used_and_absent(self):
        self.assertEqual(decide([], num=B.Number("G2717", "", used=False)).reason.split(" (")[0], "not used")
        self.assertTrue(decide([], occ=0).reason.startswith("not in the tagged text"))

    def test_override_wins(self):
        o = DC.Override("G1", "-", "council codex+opus", "no Latin equivalent")
        d = decide([cand("verbum", 60, "strong")], overrides=[o])
        self.assertEqual((d.status, d.stage), ("none", "override"))

    def test_name_similarity(self):
        self.assertGreater(DC.name_similarity("Iēsous", "iesus"), 0.75)
        self.assertLess(DC.name_similarity("Ioustos", "titius"), 0.75)


if __name__ == "__main__":
    unittest.main()
