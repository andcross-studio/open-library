#!/usr/bin/env python3
"""Tests for the intra-biblical references builder (decisions maintainers 33).

    python3 -I -m unittest discover -s pipelines/crossrefs/intra_biblical -p 'test_*.py'

The unit tests (OSIS mapping, TSK parsing, orientation and scope, the LXX chapter map, the formula
rules, the mark rule and the threshold) need nothing but this folder. `BuiltDataTests` read the built
export (`pipelines/crossrefs/intra_biblical/.data/out`, `build.py`) and skip when it isn't there.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build as B  # noqa: E402
import sources as S  # noqa: E402
import spans as SP  # noqa: E402
from verify import greek_formula, hebrew_formula, phrase  # noqa: E402


class OsisTests(unittest.TestCase):
    def test_canon_is_the_66_books_in_kjv_versification(self):
        self.assertEqual(len(S.CANON), 66)
        self.assertEqual(sum(sum(b.verses) for b in S.CANON), 31102)
        self.assertEqual(S.BY_OSIS["Matt"].n, 40)
        self.assertTrue(S.BY_OSIS["Matt"].nt and not S.BY_OSIS["Mal"].nt)

    def test_round_trip(self):
        for ref in ("Gen.1.1", "Matt.2.15", "Hos.11.1", "Ps.119.176", "3John.1.14", "Rev.22.21"):
            self.assertEqual(S.osis(S.parse_osis(ref)), ref)

    def test_keys_match_the_content_pack(self):
        # the pack's verse keys (PM 26 keyRef): book * 1e6 + chapter * 1e3 + verse
        self.assertEqual(S.parse_osis("Matt.2.15"), 40002015)
        self.assertEqual(S.parse_osis("Hos.11.1"), 28011001)

    def test_invalid_verses_are_refused(self):
        for ref in ("Gen.1.32", "Gen.51.1", "Ps.151.1", "Mal.4.7", "Matt.2", "Tob.1.1", "Gen.0.1"):
            self.assertIsNone(S.parse_osis(ref), ref)

    def test_ranges(self):
        self.assertEqual(S.parse_osis_range("Isa.40.3-Isa.40.5"), (23040003, 23040005))
        self.assertIsNone(S.parse_osis_range("Isa.40.5-Isa.40.3"))
        # a range over a chapter end walks into the next chapter, in order
        self.assertEqual([S.osis(k) for k in S.verses_between(S.parse_osis("Gen.1.30"), S.parse_osis("Gen.2.2"))],
                         ["Gen.1.30", "Gen.1.31", "Gen.2.1", "Gen.2.2"])

    def test_kjv_versification_edges(self):
        # Malachi has four chapters in English Bibles (the Hebrew ends at 3:24), Joel three (the
        # Hebrew has four), and Psalm 51's title is unnumbered in English (verse 1 is "Have mercy")
        self.assertEqual(len(S.BY_OSIS["Mal"].verses), 4)
        self.assertEqual(len(S.BY_OSIS["Joel"].verses), 3)
        self.assertEqual(S.BY_OSIS["Ps"].verses[50], 19)
        self.assertEqual(S.BY_OSIS["3John"].verses, (14,))


class LxxChapterTests(unittest.TestCase):
    def ch(self, ref):
        b, c, v = S.split_vk(S.parse_osis(ref))
        return S.lxx_chapters(S.BY_N[b], c, v)

    def test_psalms(self):
        self.assertEqual(self.ch("Ps.2.7"), [2])
        self.assertEqual(self.ch("Ps.10.1"), [9])          # Pss 9 and 10 are one psalm in the LXX
        self.assertEqual(self.ch("Ps.110.1"), [109])
        self.assertEqual(self.ch("Ps.116.10"), [115])      # Ps 116 is LXX 114 and 115
        self.assertEqual(self.ch("Ps.147.12"), [147])      # Ps 147 is LXX 146 and 147
        self.assertEqual(self.ch("Ps.150.1"), [150])

    def test_jeremiah_and_the_rest(self):
        self.assertEqual(self.ch("Jer.31.15"), [38])
        self.assertEqual(self.ch("Jer.46.1"), [26])
        self.assertEqual(self.ch("Mal.4.1"), [3, 4])       # LXX Mal 3:19-24
        self.assertEqual(self.ch("Joel.2.28"), [3])        # LXX Joel 3:1
        self.assertEqual(self.ch("Neh.1.1"), [11])         # 2 Esdras 11


class TskTests(unittest.TestCase):
    def test_book_and_chapter_carry_forward(self):
        here = S.parse_osis("Gen.1.2")
        refs, bad = S.parse_tsk_refs("<br />Spirit.<br /><scripRef>Job 26:14; Ps 33:6; 104:30; Isa 40:12-14</scripRef>", here)
        self.assertEqual(bad, 0)
        self.assertEqual([S.osis_range(r.first, r.last) for r in refs],
                         ["Job.26.14", "Ps.33.6", "Ps.104.30", "Isa.40.12-Isa.40.14"])
        self.assertEqual(refs[0].keyword, "Spirit")

    def test_bare_verses_are_in_the_source_chapter(self):
        refs, _ = S.parse_tsk_refs("<br />that.<br /><scripRef>10,12,18; Ec 2:13</scripRef>", S.parse_osis("Gen.1.4"))
        self.assertEqual([S.osis(r.first) for r in refs], ["Gen.1.10", "Gen.1.12", "Gen.1.18", "Eccl.2.13"])

    def test_summary_links_are_skipped(self):
        refs, _ = S.parse_tsk_refs('<scripRef passage="Ge 1:1">1</scripRef> God creates', S.parse_osis("Gen.1.1"))
        self.assertEqual(refs, [])


class OrientationTests(unittest.TestCase):
    def o(self, a, b):
        r = B.oriented(S.parse_osis(a), S.parse_osis(b))
        return r and (S.osis(r[0]), S.osis(r[1]))

    def test_new_testament_cites_old(self):
        self.assertEqual(self.o("Hos.11.1", "Matt.2.15"), ("Matt.2.15", "Hos.11.1"))
        self.assertEqual(self.o("Matt.2.15", "Hos.11.1"), ("Matt.2.15", "Hos.11.1"))

    def test_later_old_testament_books_cite_earlier(self):
        self.assertEqual(self.o("Deut.24.16", "2Kgs.14.6"), ("2Kgs.14.6", "Deut.24.16"))
        self.assertEqual(self.o("Mic.3.12", "Jer.26.18"), ("Jer.26.18", "Mic.3.12"))
        self.assertEqual(self.o("2Sam.7.14", "1Chr.17.13"), ("1Chr.17.13", "2Sam.7.14"))
        # within the Psalter the later psalm cites the earlier (Ps 108 takes up Ps 57 and 60)
        self.assertEqual(self.o("Ps.57.7", "Ps.108.1"), ("Ps.108.1", "Ps.57.7"))

    def test_scope(self):
        self.assertIsNone(self.o("John.1.1", "Rom.1.1"))           # NT↔NT
        self.assertIsNone(self.o("Exod.25.10", "Exod.37.1"))        # a book repeating itself
        self.assertIsNone(self.o("2Sam.7.12", "1Sam.2.35"))         # one work in two books
        self.assertIsNone(self.o("Lev.11.2", "Exod.12.5"))          # inside the Pentateuch
        self.assertEqual(self.o("Exod.20.12", "Deut.5.16"), ("Deut.5.16", "Exod.20.12"))  # Deuteronomy restates
        self.assertIsNone(self.o("Ps.23.1", "Ps.23.4"))             # the same chapter

    def test_parallels(self):
        self.assertTrue(B.is_parallel("1Chr", "2Sam"))
        self.assertTrue(B.is_parallel("Ps", "Ps"))
        self.assertFalse(B.is_parallel("Jer", "Deut"))


class FormulaTests(unittest.TestCase):
    def g(self, s):
        return [S.greek_plain(w) for w in s.split()]

    def test_greek(self):
        self.assertTrue(greek_formula(self.g("ἵνα πληρωθῇ τὸ ῥηθὲν ὑπὸ κυρίου"), []))
        self.assertTrue(greek_formula(self.g("καθὼς γέγραπται"), []))
        self.assertTrue(greek_formula(self.g("λέγει γὰρ ἡ γραφή"), []))
        # "fulfilled" without what was spoken or written is not one (Luke 21:24)
        self.assertIsNone(greek_formula(self.g("ἄχρι οὗ πληρωθῶσιν καιροὶ ἐθνῶν"), []))
        # Revelation's "written" is a scroll or a name
        self.assertIsNone(greek_formula(self.g("βιβλίον γεγραμμένον ἔσωθεν"), [], "Rev"))
        # the verse before counts only when it ends by introducing this one (Matt 2:17-18)
        before = self.g("τότε ἐπληρώθη τὸ ῥηθὲν διὰ Ἰερεμίου τοῦ προφήτου λέγοντος")
        self.assertTrue(greek_formula(self.g("φωνὴ ἐν Ῥαμὰ ἠκούσθη"), before))
        self.assertIsNone(greek_formula(self.g("φωνὴ ἐν Ῥαμὰ ἠκούσθη"), self.g("καθὼς γέγραπται ἄρτον ἔδωκεν αὐτοῖς φαγεῖν")))

    def test_hebrew(self):
        self.assertTrue(hebrew_formula(["H3789", "H8451", "H4872"], []))
        self.assertIsNone(hebrew_formula(["H3789", "H5612"], []))   # "written in the book" of a chronicle


class PhraseTests(unittest.TestCase):
    def test_a_rare_verbatim_run_counts_and_a_common_one_does_not(self):
        df = {("a", "b", "c", "d"): 2, ("b", "c", "d", "e"): 2, ("x", "y", "z", "w"): 900}
        n, a, b = phrase(list("qabcdeq"), list("abcde"), df)
        self.assertEqual((n, a, b), (5, (1, 5), (0, 4)))
        self.assertEqual(phrase(list("xyzw"), list("xyzw"), df)[0], 0)


class MarkRuleTests(unittest.TestCase):
    def link(self, typ, conf, both=False, strong=False, pair=False):
        ev = {"bothWays": both, "strong": strong, "originalPair": pair}
        return B.Link(1, (1, 1), typ, conf, False, False, ["tsk"], None, ev)

    def test_threshold(self):
        self.assertTrue(B.is_mark(self.link("quotation", B.MARK_THRESHOLD, strong=True), 10, 10))
        self.assertFalse(B.is_mark(self.link("quotation", B.MARK_THRESHOLD - 0.01, strong=True), 10, 10))
        self.assertTrue(B.is_mark(self.link("quotation-formula", 0.9), 10, 10))

    def test_quotations_need_a_strong_run_or_both_ways(self):
        self.assertFalse(B.is_mark(self.link("quotation", 0.9), 10, 10))
        self.assertTrue(B.is_mark(self.link("quotation", 0.9, both=True), 10, 10))

    def test_allusions_need_both_ways_and_the_original(self):
        self.assertFalse(B.is_mark(self.link("allusion", 0.9, both=True), 10, 10))
        self.assertTrue(B.is_mark(self.link("allusion", 0.9, both=True, pair=True), 10, 10))

    def test_echoes_and_weaker_links_of_a_verse_are_never_marks(self):
        self.assertFalse(B.is_mark(self.link("echo", 0.99, both=True, strong=True, pair=True), 10, 10))
        self.assertFalse(B.is_mark(self.link("quotation-formula", 0.99), 5.9, 10))
        self.assertTrue(B.is_mark(self.link("quotation-formula", 0.99), 6, 10))


class SpanTests(unittest.TestCase):
    def t(self, text, span):
        w = SP.words(text)
        return text[w[span[0]][0]:w[span[1]][1]]

    def test_a_quotation_takes_its_quotation_marks(self):
        m = "where he stayed until the death of Herod. This fulfilled what the Lord had spoken through the prophet: “Out of Egypt I called My Son.”"
        self.assertEqual(self.t(m, SP.widen(m, (20, 24), True, True)), "Out of Egypt I called My Son")

    def test_the_quotation_holding_most_of_the_run(self):
        h = "For to which of the angels did God ever say: “You are My Son; today I have become Your Father”? Or again: “I will be His Father, and He will be My Son”?"
        w = [h[a:b] for a, b in SP.words(h)]
        run = (w.index("Father"), len(w) - 1)   # a run straddling the two quotations
        self.assertEqual(self.t(h, SP.widen(h, run, True, True)), "I will be His Father, and He will be My Son")

    def test_otherwise_its_clause(self):
        hos = "When Israel was a child, I loved him, and out of Egypt I called My son."
        self.assertEqual(self.t(hos, SP.widen(hos, (11, 15), True, False)), "and out of Egypt I called My son")
        ps = "Sacrifice and offering You did not desire, but my ears You have opened; burnt offerings and sin offerings You did not require."
        self.assertEqual(self.t(ps, SP.widen(ps, (0, 5), True, False)), "Sacrifice and offering You did not desire")

    def test_an_allusion_keeps_its_words(self):
        hos = "When Israel was a child, I loved him, and out of Egypt I called My son."
        self.assertEqual(SP.widen(hos, (11, 13), False, False), (11, 13))


OUT = B.OUT / "intra-biblical-refs.json"


@unittest.skipUnless(OUT.exists(), "build.py has not been run")
class BuiltDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(OUT.read_text())
        cls.by = {(l["from"], l["to"]): l for l in cls.data["links"]}

    def test_contract(self):
        d = self.data
        self.assertEqual(d["schemaVersion"], B.SCHEMA_VERSION)
        self.assertEqual(d["markThreshold"], B.MARK_THRESHOLD)
        self.assertTrue(any("OpenBible.info" in a and "CC BY" in a for a in d["attribution"]))
        for l in d["links"]:
            self.assertTrue(S.parse_osis(l["from"]) and S.parse_osis_range(l["to"]), l)
            self.assertIn(l["type"], B.TYPES)
            if l["mark"]:
                self.assertGreaterEqual(l["confidence"], d["markThreshold"], l)
                self.assertNotEqual(l["type"], "echo")
            self.assertTrue(l["sources"])

    def test_one_direction_stored_and_no_duplicates(self):
        seen = set()
        for l in self.data["links"]:
            a, b = S.parse_osis(l["from"]), S.parse_osis(l["to"].split("-")[0])
            self.assertEqual(B.oriented(a, b), (a, b), l)
            self.assertNotIn((a, b), seen)
            seen.add((a, b))

    def test_reverse_is_derived(self):
        cited_by = [l["from"] for l in self.data["links"] if l["to"] == "Hos.11.1" and l["mark"]]
        self.assertIn("Matt.2.15", cited_by)

    def test_proof_cases(self):
        def mark(a, b, *types):
            l = self.by.get((a, b))
            self.assertIsNotNone(l, f"{a} → {b}")
            self.assertTrue(l["mark"], l)
            self.assertIn(l["type"], types, l)
        q = ("quotation", "quotation-formula")
        mark("Matt.2.15", "Hos.11.1", "quotation-formula")
        # the Hebrews 1 catena
        for a, b in (("Heb.1.5", "Ps.2.7"), ("Heb.1.5", "2Sam.7.14"), ("Heb.1.6", "Deut.32.43"),
                     ("Heb.1.7", "Ps.104.4"), ("Heb.1.8", "Ps.45.6"), ("Heb.1.10", "Ps.102.25"), ("Heb.1.13", "Ps.110.1")):
            mark(a, b, *q)
        # Deuteronomy in the Prophets
        mark("Jer.7.33", "Deut.28.26", *q)
        mark("Jer.34.14", "Deut.15.12", *q)
        # the law cited in the histories
        mark("2Kgs.14.6", "Deut.24.16", "quotation-formula")

    def test_which_text_a_quotation_follows(self):
        # Heb 10:5 follows the LXX (Ps 39:7, "a body you prepared for me"), not the Hebrew ("ears")
        heb = self.by[("Heb.10.5", "Ps.40.6")]
        self.assertTrue(heb["mark"])
        self.assertEqual(heb["evidence"]["textForm"], "lxx")
        # Matt 2:15 follows the Hebrew ("my son") against the LXX ("his children")
        self.assertEqual(self.by[("Matt.2.15", "Hos.11.1")]["evidence"]["textForm"], "mt")

    @unittest.skipUnless(B.OL.exists(), "lane OL's pack is not built")
    def test_the_septuagint_twin_is_lane_ols(self):
        # one mapping for every lane (decisions maintainers 34): XR reads OL's table
        ol = S.OriginalPack(B.OL)
        self.assertEqual(ol.lxx_refs["Ps.40.6"], ["Ps.39.7"])
        self.assertEqual(ol.brenton_key("Jer.31.15"), (S.BY_OSIS["Jer"].n, 38, 15))
        self.assertEqual(self.by[("Heb.10.5", "Ps.40.6")]["evidence"]["swete"]["ref"], "LXX Ps.39.7")

    def test_marks_carry_highlight_spans(self):
        marks = [l for l in self.data["links"] if l["mark"]]
        both = sum(1 for l in marks if "citingEnglish" in l["spans"] and "citedEnglish" in l["spans"])
        self.assertGreater(both / len(marks), 0.98)
        heb = self.by[("Heb.10.5", "Ps.40.6")]["spans"]
        self.assertIn("citingEnglish", heb)
        self.assertIn("citedEnglish", heb)

    def test_the_acbundle_tsv(self):
        # lane IM's crossrefs.tsv (acbundle.md §5.2): the five fixed columns first, then XR's
        import export_crossrefs_tsv as T
        self.assertEqual(T.COLUMNS[:5], ["from", "to", "votes", "type", "source"])
        r = dict(zip(T.COLUMNS, T.row(self.by[("Heb.10.5", "Ps.40.6")])))
        self.assertEqual((r["type"], r["mark"], r["textForm"], r["lxxRef"]), ("quotation", "1", "lxx", "Ps.39.7"))
        self.assertRegex(r["fromSpan"], r"^w[0-9]+-w[0-9]+$")
        self.assertIn(r["source"], ("tsk", "openbible", "tsk;openbible"))

    def test_lxx_versification(self):
        self.assertEqual(self.by[("Heb.1.13", "Ps.110.1")]["evidence"]["lxx"]["ref"], "LXX Ps.109.1")
        self.assertEqual(self.by[("Matt.2.18", "Jer.31.15")]["evidence"]["lxx"]["ref"], "LXX Jer.38.15")


if __name__ == "__main__":
    unittest.main()
