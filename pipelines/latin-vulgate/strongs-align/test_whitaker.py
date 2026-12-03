"""The WORDS lemmatizer on a handful of dictionary lines and endings in WORDS' own layout
(William Whitaker's WORDS data: free for any use)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import whitaker as W  # noqa: E402


def dict_line(stems, pos, codes, meaning, flags="X X X A O"):
    cols = "".join(s.ljust(19) for s in (list(stems) + ["", "", "", ""])[:4])
    return f"{cols}{pos.ljust(7)}{codes.ljust(17)}{flags} {meaning}\n"


DICTLINE = "".join([
    dict_line(["am", "am", "amav", "amat"], "V", "1 1 X", "love, like; fall in love with;"),
    dict_line(["dic", "dic", "dix", "dict"], "V", "3 1 X", "say, declare, state;"),
    dict_line(["loqu", "loqu", "zzz", "locut"], "V", "3 1 DEP", "speak, tell; talk;"),
    dict_line(["e", "i", "iv", "it"], "V", "6 1 X", "go, walk; march, advance;"),
    dict_line(["terr", "terr"], "N", "1 1 F T", "earth, land, ground;"),
    dict_line(["rex", "reg"], "N", "3 1 M P", "king;"),
    dict_line(["bon", "bon", "meli", "opti"], "ADJ", "1 1 X", "good, honest, brave;"),
    dict_line(["qu", "cu"], "PRON", "1 0 REL", "who; that; which, what;"),
    dict_line(["qu", "cu"], "PRON", "1 0 INTERR", "who/what/which?;"),
    dict_line(["qu", "cu"], "PACK", "1 0 INDEF", "(w/-dam) certain; a certain one;"),
    dict_line(["et"], "CONJ", "", "and, and even; also, even;"),
    dict_line(["que"], "CONJ", "", "and;"),
    dict_line(["tu", "t"], "PRON", "5 2 PERS", "you (sing.); thou/thine/thee/thy (PERS);"),
])
INFLECTS = """V      1 1 PRES  ACTIVE  IND  1 S  1 1 o             X A
V      1 1 PRES  ACTIVE  IND  3 S  2 2 at            X A
V      1 1 PERF  ACTIVE  IND  3 S  3 2 it            X A
V      1 1 PERF  ACTIVE  INF  0 X  3 4 isse          X A
V      3 1 PRES  ACTIVE  IND  1 S  1 1 o             X A
V      3 1 PERF  ACTIVE  IND  3 S  3 2 it            X A
V      3 1 PRES  PASSIVE IND  1 S  1 2 or            X A
V      3 1 PRES  PASSIVE IND  3 S  1 4 itur          X A
V      6 1 PRES  ACTIVE  IND  1 S  1 1 o             X A
V      6 1 PERF  ACTIVE  IND  3 S  3 2 it            X A
VPAR   3 1 NOM S X PRES ACTIVE  PPL 1 3 ens          X A
N      1 1 NOM S F  1 1 a          X A
N      1 1 ACC S F  1 2 am         X A
N      3 1 NOM S X  1 0            X A
N      3 1 GEN S X  2 2 is         X A
ADJ    1 1 NOM S M POS   1 2 us    X A
ADJ    1 1 NOM S F POS   2 1 a     X A
PRON   1 1 NOM S M   1 1 i         X A
PRON   1 2 NOM S C   1 2 is        X A
PRON   1 7 NOM S N   1 2 od        X A
PRON   5 2 NOM S C   1 0           X A
PRON   5 2 DAT S C   2 3 ibi       X A
V      5 0 PRES  ACTIVE  IND  1 S  1 2 um            X A
V      5 0 PRES  ACTIVE  IND  3 S  2 3 est           X A
CONJ   1 0           X A
"""
UNIQUES = ""


class Analyzer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        (d / "DICTLINE.GEN").write_text(DICTLINE, encoding="latin-1")
        (d / "INFLECTS.LAT").write_text(INFLECTS, encoding="latin-1")
        cls.A = W.Analyzer.load(d / "DICTLINE.GEN", d / "INFLECTS.LAT")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cites(self, word):
        return [sorted({e.citation for e in part}) for part in self.A.lemmas(word)]

    def test_citations(self):
        by = {e.citation for e in self.A.entries}
        for c in ("amo", "dico", "loquor", "eo", "terra", "rex", "bonus", "qui", "quis", "quidam", "tu", "sum"):
            self.assertIn(c, by)

    def test_forms(self):
        self.assertEqual(self.cites("amat"), [["amo"]])
        self.assertEqual(self.cites("dixit"), [["dico"]])
        self.assertEqual(self.cites("loquitur"), [["loquor"]])
        self.assertEqual(self.cites("terram"), [["terra"]])
        self.assertEqual(self.cites("regis"), [["rex"]])
        self.assertEqual(self.cites("tibi"), [["tu"]])
        self.assertEqual(self.cites("dicens"), [["dico"]])  # a participle is its verb's
        self.assertEqual(self.cites("est"), [["sum"]])  # esse: built in, as WORDS does

    def test_spelling(self):
        self.assertEqual(self.cites("Terram"), [["terra"]])
        self.assertEqual(self.cites("jvit"), [["eo"]])  # j → i, v → u

    def test_enclitic_syncope_tackon(self):
        self.assertEqual(self.cites("dixitque"), [["dico"], ["que"]])
        self.assertEqual(self.cites("amasse"), [["amo"]])  # amavisse
        self.assertEqual(self.cites("iit"), [["eo"]])  # ivit
        self.assertEqual(self.cites("quidam"), [["quidam"]])
        self.assertEqual(self.cites("qui"), [["qui", "quis"]])

    def test_unknown(self):
        self.assertEqual(self.A.lemmas("Abraham"), [()])


if __name__ == "__main__":
    unittest.main()
