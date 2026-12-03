#!/usr/bin/env python3
"""Golden examples for matching (match.py).

    python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py'

`SyntheticTests` build a small Bank by hand (the shapes are LiLa's; the IDs are LiLa's where the
lemma is real). `PinnedInputTests` run the real matcher on the pinned inputs and skip when
`fetch.py` has not run.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dictionary as D  # noqa: E402
import lila as L  # noqa: E402
import match as M  # noqa: E402

RAW = Path(os.environ.get("LATLEX_RAW", HERE / ".data/raw"))


def item(iid, label, pos, infl=None, genders="", forms=None, parent=None, variants=()):
    return L.Item(id=iid, label=label, forms=tuple(forms or [label]), pos=pos, infl=infl, genders=frozenset(genders), parent=parent, variants=tuple(variants))


def entry(key, headword, pos=None, cls=None, genders="", homograph=None, alts=(), of=None, see=None, bare=False, kind="main", deponent=False):
    return D.Entry(id=f"ls:{key}", source="ls", key=key, headword=headword, homograph=homograph, pos=pos, cls=cls, genders=frozenset(genders), alts=tuple(alts), of=of, see=see, bare=bare, kind=kind, deponent=deponent)


BANK = L.Bank.build([
    item("lemma:88705", "amo", "verb", "v1r"),
    item("lemma:29874", "amo", "noun", "n3", "m"),
    item("lemma:111418", "malus", "adjective", "n6"),
    item("lemma:111421", "malus", "noun", "n2", "m"),
    item("lemma:111423", "malus", "noun", "n2", "f"),
    item("lemma:13171", "malus", "proper_noun", "n2", "m"),
    item("lemma:86895", "abigo", "verb", "v3r"),
    item("hypolemma:65", "abactus", "adjective", "n6", parent="lemma:86895"),
    item("lemma:91165", "abactus", "noun", "n4", "m"),
    item("lemma:128230", "tiara", "noun", "n1", "f"),
    item("lemma:133332", "tiara", "noun", "n1", "fm"),
    item("lemma:92231", "caelum", "noun", "n2ne", "n", forms=["caelum", "coelum"]),
    item("lemma:97622", "caelum", "noun", "n2n", "n"),
    item("lemma:22485", "sulpicius", "adjective", "n6"),
    item("lemma:89951", "argutia", "noun", "n1", "f"),
    item("lemma:105604", "holoschoenus", "noun", "n2", "m"),
    item("lemma:94823", "collecticius", "adjective", "n6"),
    item("lemma:62380", "linipes", "noun", "n3", "m"),
    item("lemma:100712", "ego", "pronoun", "p"),
    item("lemma:48789", "ego", "noun", "n3", "m"),
    item("lemma:2357", "auella", "proper_noun", "n1", "f"),
    item("lemma:126689", "sum", "verb", "v6r"),
    item("lemma:48763", "effusus", "noun", "n4", "m"),
    item("lemma:100687", "effundo", "verb", "v3r"),
    item("hypolemma:13758", "effusus", "adjective", "n6", parent="lemma:100687"),
    item("lemma:130156", "uictrix", "adjective", "n71"),
    item("lemma:129671", "uectrix", "noun", "n3", "f"),
    item("lemma:126766", "sucus", "noun", "n2", "m", forms=["sucus", "succus"]),
])


class FitTests(unittest.TestCase):
    def test_incompatible_pos_is_negative(self):
        self.assertLess(M.fit(entry("amo", "ămo", "verb", "v1"), BANK.items["lemma:29874"]).score, 0)

    def test_grammar_raises_the_fit(self):
        good = M.fit(entry("amo", "ămo", "verb", "v1"), BANK.items["lemma:88705"]).score
        bare = M.fit(entry("amo", "ămo"), BANK.items["lemma:88705"]).score
        self.assertGreater(good, bare)

    def test_names_fit_lila_name_adjectives(self):
        f = M.fit(entry("Sulpicius", "Sulpĭcĭus", "proper_noun", "n2", "m"), BANK.items["lemma:22485"])
        self.assertGreater(f.score, 0)
        self.assertNotIn("≠", f.why)


class StageTests(unittest.TestCase):
    def setUp(self):
        self.m = M.Matcher(BANK)

    def one(self, e):
        return self.m.link_all([e])[0]

    def test_exact_by_pos(self):
        k = self.one(entry("amo", "ămo", "verb", "v1"))
        self.assertEqual((k.stage, k.item.id), ("exact", "lemma:88705"))

    def test_homographs_spread_over_lila(self):
        ls = self.m.link_all([
            entry("malus1", "mălus", "adjective", "a12", homograph=1),
            entry("malus2", "mālus", "noun", "n2", "f", homograph=2),
            entry("malus3", "mālus", "noun", "n2", "m", homograph=3),
        ])
        self.assertEqual([k.item.id for k in ls], ["lemma:111418", "lemma:111423", "lemma:111421"])
        self.assertTrue(all(k.stage == "exact" for k in ls))

    def test_identical_homographs_go_to_review(self):
        ls = self.m.link_all([entry("caelum1", "caelum", "noun", "n2", "n", homograph=1), entry("caelum2", "caelum", "noun", "n2", "n", homograph=2)])
        self.assertEqual([k.stage for k in ls], ["review", "review"])
        self.assertEqual({k.reason for k in ls}, {"ambiguous"})

    def test_homograph_is_not_pushed_onto_a_poor_fit(self):
        # LiLa: acceptor the noun and Acceptor the name; both Lewis & Short homographs print
        # "acceptor, ōris, m.", so neither may take the name just because the other took the noun
        bank = L.Bank.build([item("lemma:87103", "acceptor", "noun", "n3", "m"), item("lemma:22529", "acceptor", "proper_noun", "n3", "m")])
        ls = M.Matcher(bank).link_all([entry("acceptor1", "acceptor", "noun", "n3", "m", homograph=1), entry("acceptor2", "acceptor", "noun", "n3", "m", homograph=2)])
        self.assertEqual([k.stage for k in ls], ["review", "review"])

    def test_unnumbered_spellings_share_a_lemma(self):
        bank = L.Bank.build([item("lemma:10856", "iesus", "proper_noun", "n4", "m")])
        ls = M.Matcher(bank).link_all([entry("Jesus", "Jēsus", "proper_noun", None, "m"), entry("Iesus", "Ĭēsus", "proper_noun", None, "m")])
        self.assertEqual([k.item.id for k in ls], ["lemma:10856", "lemma:10856"])

    def test_participle_links_the_hypolemma(self):
        ls = self.m.link_all([entry("abactus1", "ăbactus", "participle", "a12", homograph=1, of="abigo"), entry("abactus2", "ăbactus", "noun", "n4", "m", homograph=2)])
        self.assertEqual([(k.stage, k.item.id) for k in ls], [("variant", "hypolemma:65"), ("exact", "lemma:91165")])

    def test_lila_duplicates_are_not_a_tie(self):
        k = self.one(entry("tiara", "tĭāra", "noun", "n1", "f"))
        self.assertEqual((k.stage, k.item.id), ("exact", "lemma:128230"))
        self.assertIn("lila-dup lemma:133332", k.why)

    def test_bare_entry_prefers_the_invariable_word(self):
        k = self.one(entry("ego", "ĕgō", bare=True))
        self.assertEqual(k.item.id, "lemma:100712")

    def test_variant_by_lila_written_form(self):
        k = self.one(entry("coelum", "coelum", "noun", "n2", "n"))
        self.assertEqual((k.stage, k.item.id), ("exact", "lemma:92231"))

    def test_variant_by_cross_reference(self):
        k = self.one(entry("Abella", "Ăbella", "proper_noun", "n1", "f", see="auella"))  # "v. Avella"
        self.assertEqual((k.stage, k.item.id), ("variant", "lemma:2357"))

    def test_fuzzy_rules(self):
        cases = [
            (entry("argutiae", "argūtiae", "noun", "n1", "f"), "lemma:89951"),  # plural headword
            (entry("holoschoenos", "hŏloschoenos", "noun", "n2", "m"), "lemma:105604"),  # Greek -os
            (entry("conlecticius", "conlēctīcius", "adjective", "a12"), "lemma:94823"),  # assimilation (skeleton)
        ]
        for e, want in cases:
            with self.subTest(e=e.key):
                k = self.one(e)
                self.assertEqual((k.stage, k.item.id if k.item else None), ("fuzzy", want))

    def test_a_better_hypolemma_beats_a_weak_exact_link(self):
        k = self.one(entry("effusus", "effūsus", "adjective", "a12", of="effundo"))
        self.assertEqual((k.stage, k.item.id), ("variant", "hypolemma:13758"))

    def test_fuzzy_never_replaces_a_form_lila_has(self):
        k = self.one(entry("victrix", "victrix", "noun", "n3", "f"))
        self.assertNotEqual(k.item.id if k.item else None, "lemma:129671")  # not uectrix

    def test_a_name_is_not_respelled_into_a_common_noun(self):
        k = self.one(entry("Succi", "Succi", "proper_noun", "n2", "m"))
        self.assertEqual(k.stage, "review")

    def test_one_soft_edit_is_only_a_review_candidate(self):
        k = self.one(entry("lanipes", "lānĭpēs", "noun", "n3", "m"))  # wool-footed, not linen-footed
        self.assertEqual(k.stage, "review")
        self.assertEqual(k.candidates[0].item.id, "lemma:62380")

    def test_no_candidate(self):
        k = self.one(entry("euethes", "euēthes", "adjective", "a3"))
        self.assertEqual((k.stage, k.reason), ("review", "no candidate"))

    def test_spurious_is_flagged(self):
        k = self.one(entry("Ababus", "Ababus", kind="spur"))
        self.assertEqual((k.stage, k.reason), ("review", "spurious"))

    def test_override_wins_for_numbered_homographs_too(self):
        m = M.Matcher(BANK, {"ls:malus2": "lemma:13171"})
        ls = m.link_all([entry("malus1", "mălus", "adjective", "a12", homograph=1), entry("malus2", "mālus", "noun", "n2", "f", homograph=2)])
        self.assertEqual([(k.stage, k.item.id) for k in ls], [("exact", "lemma:111418"), ("override", "lemma:13171")])

    def test_held_entries_stay_in_review(self):
        m = M.Matcher(BANK, {"ls:malus1": "lemma:111418"}, held={"ls:malus2"})
        ls = m.link_all([entry("malus1", "mălus", "adjective", "a12", homograph=1), entry("malus2", "mālus", "noun", "n2", "f", homograph=2)])
        self.assertEqual([k.stage for k in ls], ["override", "review"])
        self.assertEqual(ls[1].reason, "council unresolved")

    def test_override_wins(self):
        m = M.Matcher(BANK, {"ls:amo": "lemma:29874", "ls:ego": "-"})
        self.assertEqual(m.link(entry("amo", "ămo", "verb", "v1")).item.id, "lemma:29874")
        self.assertEqual(m.link(entry("ego", "ĕgō")).stage, "none")


class HelperTests(unittest.TestCase):
    def test_soft_edits(self):
        self.assertTrue(M._soft("intellegenter", "intelligenter"))
        self.assertTrue(M._soft("mutuaticius", "mutuaticus"))  # a vowel beside a vowel
        self.assertFalse(M._soft("solearius", "olearius"))  # never the first letter
        self.assertFalse(M._soft("vermiculate", "vericulate"))  # no consonant deletions

    def test_similar(self):
        self.assertFalse(M._similar("aba", "aga"))  # under four letters: the skeleton only
        self.assertTrue(M._similar("conlega", "collega"))
        self.assertFalse(M._similar("duriter", "durus"))

    def test_respellings(self):
        forms = dict(M.respellings("argutiae", entry("x", "x", "noun")))
        self.assertIn("argutia", forms)
        self.assertNotIn("argutia", dict(M.respellings("argutiae", entry("x", "x", "verb"))))


@unittest.skipUnless((RAW / "LiLa_Lemma-Bank-V1.2.zip").exists() and (RAW / "lat.ls.perseus-eng2.xml").exists(), "pinned inputs not fetched (fetch.py)")
class PinnedInputTests(unittest.TestCase):
    GOLDEN = {
        "ls:amo": "lemma:88705", "ls:malus1": "lemma:111418", "ls:malus2": "lemma:111423", "ls:malus3": "lemma:111421",
        "ls:abactus1": "hypolemma:65", "ls:abactus2": "lemma:91165", "ls:deus": "lemma:99132", "ls:Jesus": "lemma:10856",
        "ls:Christus": "lemma:3086", "ls:gratia": "lemma:104869", "ls:ecclesia": "lemma:100517", "ls:baptizo": "lemma:91313",
        "ls:evangelium": "lemma:101579", "ls:peccatum": "lemma:120856", "ls:dominus": "lemma:98084", "ls:sum1": "lemma:126689",
        "ls:et": "lemma:101542", "ls:is": "lemma:109083", "ls:ego": "lemma:100712", "ls:fides1": "lemma:103260",
        "ls:fides2": "lemma:103261", "ls:liber1": "lemma:110381", "ls:Liber3": "lemma:11900", "ls:verbum": "lemma:131057",
    }
    REVIEW = {"ls:liber2", "ls:liber4", "ls:caelum1", "ls:caelum2", "ls:sum2", "ls:acceptor1", "ls:acceptor2", "ls:qui2"}

    @classmethod
    def setUpClass(cls):
        bank = L.Bank.build(L.read_zip(RAW / "LiLa_Lemma-Bank-V1.2.zip"))
        entries = D.read_entries(RAW / "lat.ls.perseus-eng2.xml", "ls")
        cls.links = {k.entry.id: k for k in M.Matcher(bank).link_all(entries)}

    def test_golden_links(self):
        for eid, want in self.GOLDEN.items():
            with self.subTest(entry=eid):
                self.assertEqual(self.links[eid].item.id if self.links[eid].item else None, want)

    def test_golden_reviews(self):
        for eid in self.REVIEW:
            self.assertEqual(self.links[eid].stage, "review", eid)

    def test_rates_do_not_fall(self):
        linked = sum(1 for k in self.links.values() if k.item)
        self.assertGreater(linked / len(self.links), 0.93)


if __name__ == "__main__":
    unittest.main()
