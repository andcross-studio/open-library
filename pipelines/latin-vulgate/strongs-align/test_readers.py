"""Readers: references, Strong's tags, the tagged texts, the Vulgate, TVTMS, units.

Fixture lines quote a few words of STEPBible TAGNT / TAHOT / TVTMS (CC BY 4.0, Tyndale House and
STEPBible.org) and of the Clementine Vulgate (public domain), in the inputs' own layout.
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bible as B  # noqa: E402

TAHOT = [
    "Gen.1.1#01=L\tבְּ/רֵאשִׁ֖ית\tbe./re.Shit\tin/ beginning\tH9003/{H7225G}\tHR/Ncfsa\n",
    "Gen.1.1#02=L\tבָּרָ֣א\tba.Ra'\the created\t{H1254A}\tHVqp3ms\n",
    "Psa.3.0(3.1)#01=L\tמִזְמ֥וֹר\tmiz.Mor\ta psalm\t{H4210}\tHNcmsa\n",
    "Jos.2.13#09=Q(K)\tאַחְיוֹתַ֔/י\t'a.cho.ta/i\tsisters/ my\t{H0269}/H9020\tHNcfpc/Sp1bs\n",
    "Jos.2.13#10=X\tאֵת\t'et\t-\t{H0853}\tHTo\n",
]
TAGNT = [
    "Mat.1.1#01=NKO\tΒίβλος (Biblos)\t[The] book\tG0976=N-NSF\tβίβλος=book\tNA28+TR\t\t\tLibro\tbook\t#01\tG0976\t\n",
    "Mat.1.1#03=NKO\tἸησοῦ (Iēsou)\tof Jesus\tG2424G=N-GSM-P\tἸησοῦς=Jesus\tNA28+TR\t\t\tde Jesús\tJesus\t#03\tG2424\t\n",
    "Mat.5.11#14=NKO\tὑμῶν (humōn)\tyou\tG4771=P-2GP\tσύ=you\tNA28+TR\t\t\t(a) ustedes\tof you\t#14\tG4771_B\tG5216\n",
    "Mat.5.11#15=NKO\tαὐτοῦ (autou)\this\tG0846=P-GSM\tαὐτός=he\tNA28+TR\t\t\tsu\this\t#15\tG0846\tG3778\n",
]


class Refs(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(B.parse_ref("Gen.1.1"), ("GEN", 1, 1))
        self.assertEqual(B.parse_ref("Psa.3:Title"), ("PSA", 3, 0))
        self.assertEqual(B.parse_ref("Exo.28:22.1"), ("EXO", 28, 22))
        self.assertEqual(B.parse_ref("S3Y.1:1"), ("S3Y", 1, 1))  # a book code with a digit inside
        self.assertIsNone(B.parse_ref("Absent"))

    def test_strong_id(self):
        self.assertEqual(B.strong_id("G2424G"), "G2424")
        self.assertEqual(B.strong_id("{H7225G}"), "H7225")
        self.assertEqual(B.strong_id("H0001"), "H1")
        self.assertTrue(B.is_filler("H9003"))
        self.assertFalse(B.is_filler("H8674"))


class Tagged(unittest.TestCase):
    def _read(self, lines, kind):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.txt"
            p.write_text("".join(lines), encoding="utf-8")
            return B.read_tagged([p], kind)

    def test_tahot(self):
        vs = {v.ref: v.tokens for v in self._read(TAHOT, "tahot")}
        self.assertEqual(vs[("GEN", 1, 1)], ["H9003", "H7225", "H1254"])
        self.assertEqual(vs[("PSA", 3, 1)], ["H4210"])  # keyed by the Hebrew number (3:1), not the English (3:0)
        self.assertEqual(vs[("JOS", 2, 13)], ["H269", "H9020"])  # the qere; the X row is left out

    def test_tagnt_and_form_numbers(self):
        B.use_form_numbers({"G5216": "ὑμῶν", "G3778": "οὗτος"})
        try:
            vs = {v.ref: v.tokens for v in self._read(TAGNT, "tagnt")}
        finally:
            B.use_form_numbers({})
        # ὑμῶν takes Strong's own form number; αὐτοῦ keeps G846 (G3778 οὗτος is spelled otherwise)
        self.assertEqual(vs[("MAT", 1, 1)], ["G976", "G2424"])
        self.assertEqual(vs[("MAT", 5, 11)], ["G5216", "G846"])


class Vulgate(unittest.TestCase):
    def test_usfm(self):
        usfm = ("\\id GEN\n\\c 1\n\\p\n\\v 1 In principio creavit Deus cælum et terram.\\f + \\fr 1.1 \\fk In principio, "
                "\\ft etc. Glossa.\\f*\n\\v 2 Terra autem\n\\q1 erat inanis\n\\c 2\n\\v 1 Igitur perfecti sunt cæli\n")
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / "v.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("02-GENlatVUC.usfm", usfm)
            v = B.read_vulgate(z)
        self.assertEqual(v[("GEN", 1, 1)], "In principio creavit Deus cælum et terram.")
        self.assertEqual(v[("GEN", 1, 2)], "Terra autem erat inanis")
        self.assertEqual(B.latin_words(v[("GEN", 2, 1)]), ["Igitur", "perfecti", "sunt", "cæli"])


class Versification(unittest.TestCase):
    TVTMS = ("header\n#DataStart(Expanded)\n"
             "Hebrew+Latin+Greek\tPsa.3:1\tPsa.3:Title\tRenumber title\n"
             "Hebrew+Latin+Greek\tPsa.3:2\tPsa.3:1\tRenumber verse\n"
             "Latin+Greek\tPsa.9:22\tPsa.10:1\tRenumber verse\n"
             "Latin2\tPsa.9:23\tPsa.10:2\tRenumber verse\n"
             "Latin\tDan.3:24\tS3Y.1:1\tRenumber verse*\n"
             "Latin\tDan.3:91\tDan.3:24\tRenumber verse\n"
             "#DataEnd(Expanded)\n")

    def test_tvtms_and_units(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tvtms.txt"
            p.write_text(self.TVTMS, encoding="utf-8")
            tv = B.read_tvtms(p)
        self.assertEqual(tv["Latin"][("PSA", 9, 22)], {("PSA", 10, 1)})
        self.assertNotIn(("PSA", 9, 23), tv["Latin"])  # Latin2 is another tradition
        tagged = [B.Verse(("PSA", 3, 1), ["H4210"]), B.Verse(("PSA", 10, 1), ["H4100"]), B.Verse(("DAN", 3, 24), ["H116"])]
        vul = {("PSA", 3, 1): "Psalmus David", ("PSA", 9, 22): "Ut quid Domine", ("DAN", 3, 24): "Et ambulabant",
               ("DAN", 3, 91): "Tunc Nabuchodonosor"}
        us = {u.tagged[0]: u.latin for u in B.units(tagged, vul, tv, "OT")}
        self.assertEqual(us[("PSA", 3, 1)], [("PSA", 3, 1)])  # the title, via the standard Psa.3:Title
        self.assertEqual(us[("PSA", 10, 1)], [("PSA", 9, 22)])
        self.assertEqual(us[("DAN", 3, 24)], [("DAN", 3, 91)])  # not Latin 3:24 (the Song of the Three)

    def test_merge_short(self):
        a = B.Unit([("LEV", 5, 23)], [("LEV", 6, 4)], ["H1"] * 20, ["convicta", "delicti"])
        b = B.Unit([("LEV", 5, 24)], [("LEV", 6, 5)], ["H2"] * 10, ["w"] * 12)
        c = B.Unit([("LEV", 5, 25)], [("LEV", 6, 6)], ["H3"] * 10, ["w"] * 12)
        out = B.merge_short([a, b, c])
        self.assertEqual([u.tagged for u in out], [[("LEV", 5, 23), ("LEV", 5, 24)], [("LEV", 5, 25)]])


class Lexicon(unittest.TestCase):
    def test_morph_pos(self):
        self.assertEqual(B.morph_pos(["G:N-F"]), {"noun"})
        self.assertEqual(B.morph_pos(["H:Adv", "A:DemP"]), {"adverb", "pronoun"})
        self.assertEqual(B.morph_pos(["G:A / G:ADV"]), {"adjective", "adverb"})

    def test_greek_key(self):
        self.assertEqual(B.greek_key("ὑμῖν"), "υμιν")
        self.assertEqual(B.greek_key("Λόγος"), "λογοσ")


if __name__ == "__main__":
    unittest.main()
