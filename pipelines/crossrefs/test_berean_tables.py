#!/usr/bin/env python3
"""Unit tests for berean_tables.py (stdlib only): every cell the Berean translation tables use, on small tables
written here in their layout, then (when fetch.py has put them in data/raw) the whole BSB and MSB tables against
the publisher's text.

    python3 -I scripts/test_berean_tables.py
"""
import importlib.util
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("berean_tables", HERE / "berean_tables.py")
bt = importlib.util.module_from_spec(spec)
sys.modules["berean_tables"] = bt
spec.loader.exec_module(bt)

HEAD = ["Heb Sort", "Greek Sort", "BSB Sort", "Verse", "Language", "WLC / Nestle Base TR RP WH NE NA SBL",
        "WLC / Nestle Base {TR} ⧼RP⧽ (WH) 〈NE〉 [NA] ‹SBL› [[ECM]]", "Translit", "Parsing", "Parsing", "Str Heb", "Str Grk",
        "VerseId", "Hdg", "Crossref", "Par", "Space", "begQ", " BSB version ", "pnc", "endQ", "footnotes", "End text"]


def row(heb, grk, eng_sort, lang, word="", marked=None, english="", verse_id="", strongs="", begq="", pnc="", endq="",
        footnote="", hdg="", par="", end=""):
    r = [""] * 23
    r[0], r[1], r[2], r[3], r[4] = str(heb), str(grk), str(eng_sort), "1", lang
    r[5], r[6] = word, word if marked is None else marked
    r[8] = r[9] = "X" if word else ""
    r[10 if lang != "Greek" else 11] = strongs
    r[12], r[13], r[15], r[17], r[18], r[19], r[20], r[21], r[22] = (verse_id, hdg, par, begq, f" {english} ", pnc, endq,
                                                                     footnote, end)
    return "\t".join(r)


# Genesis 1:3-4 and 1:29 as the BSB's table has them (abridged), a psalm title, and a Greek verse with edition marks
ROWS = [
    row(42, 0, 1, "Hebrew", "וַיֹּ֥אמֶר", english="And God", verse_id="Genesis 1:3", strongs="559",
        hdg="<p class=|hdg|>The First Day", par="<p class=|reg|>"),
    row(43, 0, 0, "Hebrew", "אֱלֹהִ֖ים", english="said", strongs="430", pnc=","),
    row(44, 0, 2, "Hebrew", "יְהִ֣י", english="Let there be", strongs="1961", begq="“"),
    row(45, 0, 3, "Hebrew", "א֑וֹר", english="light", strongs="216", pnc=",", endq="” "),
    row(46, 0, 4, "Hebrew", "וַֽיְהִי־", english="and there was", strongs="1961"),
    row(47, 0, 5, "Hebrew", "אֽוֹר׃", english="light", strongs="216", pnc="."),
    row(0, 0, 6, "Hebrew"),                                      # padding
    row(60, 0, 10, "Hebrew", "אֶת־", english="-", verse_id="Genesis 1:4", strongs="853"),
    row(61, 0, 11, "Hebrew", "הָא֖וֹר", english="the light", strongs="216"),
    row(63, 0, 12, "Hebrew", "ט֑וֹב", english="[was] good", strongs="2896", pnc=","),
    row(68, 0, 13, "Hebrew", "וּבֵ֥ין", english="from", strongs="996"),
    row(66, 0, 14, "Hebrew", "בֵּ֥ין", english=". . .", strongs="996"),
    row(69, 0, 15, "Hebrew", "הַחֹֽשֶׁךְ׃", english="the darkness", strongs="2822", pnc=".",
        footnote="Literally <i>between the light and between the darkness</i>"),
    row(665, 0, 20, "Hebrew", "זֹרֵ֣עַ", english="vvv", verse_id="Genesis 1:29", strongs="2232"),
    row(666, 0, 21, "Hebrew", "זֶ֗רַע", english="seed-bearing", strongs="2233"),
    row(664, 0, 22, "Hebrew", "עֵ֣שֶׂב׀", english="plant {as well} {}", strongs="6212", pnc="."),
    row(900, 0, 30, "Hebrew", "מִזְמ֥וֹר", english="A Psalm", verse_id="Psalm 3:1", strongs="4210"),
    row(901, 0, 31, "Hebrew", "לְדָוִ֑ד", english="of David", strongs="1732", pnc="."),
    row(902, 0, 32, "Hebrew", "יְ֭הוָה", english="O LORD", strongs="3068", pnc="!",
        begq="<span class=|reftext|><a href=|#|><b>1</b></a></span>"),
    row(999999, 5, 40, "Greek", "καὶ", marked="‹καὶ›", english="and", verse_id="Matthew 3:2", strongs="2532"),
    row(999999, 7, 41, "Greek", "τὸ", marked="[τὸ", english="the", strongs="3588"),
    row(999999, 8, 42, "Greek", "ὄνομα", marked="ὄνομα]", english="name", strongs="3686", pnc=".", end="”</span>"),
    row(999999, 6, 43, "Greek", "δὲ", english="-", strongs="1161"),
]


class BereanTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        path = pathlib.Path(cls.tmp.name) / "tables.tsv"
        path.write_text("\t".join(HEAD) + "\n" + "\n".join(ROWS) + "\n", encoding="utf-8")
        cls.verses = {v.key: v for v in bt.read(str(path))}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_verses_keys_and_padding(self):
        self.assertEqual(list(self.verses), ["Gen.1.3", "Gen.1.4", "Gen.1.29", "Ps.3.0", "Ps.3.1", "Matt.3.2"])
        self.assertEqual(len(self.verses["Gen.1.3"].words), 6)   # the padding row is dropped

    def test_both_orders_and_links(self):
        a = bt.align(self.verses["Gen.1.3"])
        self.assertEqual([w["surface"] for w in a["original"]][:2], ["וַיֹּ֥אמֶר", "אֱלֹהִ֖ים"])   # Hebrew order
        self.assertEqual(["".join(t for t, _ in e["parts"]) for e in a["english"]][:2], ["said", "And God"])
        self.assertEqual(a["original"][0]["english"], [1])
        self.assertEqual(a["english"][0]["original"], [1])
        self.assertEqual(a["original"][0]["strongs"], "H559")
        self.assertEqual(bt.english_text(a), "said, And God “Let there be light,” and there was light.")

    def test_untranslated_joined_and_supplied(self):
        a = bt.align(self.verses["Gen.1.4"])
        marker = a["original"][0]
        self.assertEqual((marker["surface"], marker["rendering"], marker["english"]), ("אֶת־", "untranslated", []))
        good = next(e for e in a["english"] if "good" in "".join(t for t, _ in e["parts"]))
        self.assertEqual(good["parts"], [("was", "supplied"), (" good", "rendered")])
        between = next(w for w in a["original"] if w["surface"] == "בֵּ֥ין")
        from_ = next(i for i, e in enumerate(a["english"]) if e["parts"] == [("from", "rendered")])
        self.assertEqual((between["rendering"], between["english"]), ("joined", [from_]))
        self.assertEqual(sorted(a["english"][from_]["original"]), [3, 4])
        self.assertEqual(bt.english_text(a), "the light was good, from the darkness.")

    def test_footnote_plain_with_italics(self):
        last = bt.align(self.verses["Gen.1.4"])["english"][-1]
        self.assertEqual(last["footnote"], "Literally between the light and between the darkness")
        self.assertEqual(last["footnote_italics"], [[10, 52]])

    def test_joined_forward_and_idiom_braces(self):
        a = bt.align(self.verses["Gen.1.29"])
        sowing = a["original"][1]                       # זֹרֵעַ (Heb sort 665) after עֵשֶׂב (664)
        self.assertEqual((sowing["surface"], sowing["rendering"]), ("זֹרֵ֣עַ", "joined"))
        seed_bearing = a["english"][sowing["english"][0]]
        self.assertEqual(seed_bearing["parts"], [("seed-bearing", "rendered")])
        self.assertEqual(sorted(seed_bearing["original"]), [1, 2])
        self.assertEqual(a["english"][-1]["parts"], [("plant ", "rendered"), ("as well", "idiom")])

    def test_psalm_title_is_verse_zero(self):
        title, one = bt.align(self.verses["Ps.3.0"]), bt.align(self.verses["Ps.3.1"])
        self.assertEqual(bt.english_text(title), "A Psalm of David.")
        self.assertEqual(bt.english_text(one), "O LORD!")       # the inline verse number is dropped

    def test_greek_edition_marks_and_closing_span(self):
        a = bt.align(self.verses["Matt.3.2"])
        self.assertEqual([w["surface"] for w in a["original"]], ["καὶ", "δὲ", "τὸ", "ὄνομα"])
        self.assertEqual([w["variant"] for w in a["original"]], [["SBL"], [], ["NA"], ["NA"]])
        self.assertEqual(a["original"][0]["strongs"], "G2532")
        self.assertEqual(bt.english_text(a), "and the name.”")

    def test_quote_marks_in_brackets(self):
        self.assertEqual(bt.quote_marks("[“]"), "“")
        self.assertEqual(bt.quote_marks("[’’]"), "")
        self.assertEqual(bt.quote_marks(" [of silver] "), "of silver")

    def test_each_row_kept_as_published_and_the_rules_named(self):
        v = self.verses["Gen.1.4"]
        self.assertTrue(all(w.raw.count("\t") == 22 for w in v.words))           # the 23 cells, as in the file
        self.assertEqual(v.words[0].raw.split("\t")[18], " - ")
        rules = bt.house_rules(v)
        for r in ("whitespace", "strongs-prefix", "supplied-brackets", "marker-untranslated", "marker-join-back"):
            self.assertIn(r, rules)
        self.assertNotIn("marker-join-on", rules)
        self.assertIn("marker-join-on", bt.house_rules(self.verses["Gen.1.29"]))
        self.assertIn("idiom-braces", bt.house_rules(self.verses["Gen.1.29"]))
        self.assertEqual({"psalm-title-split", "inline-verse-number", "html-stripped"} - set(bt.house_rules(self.verses["Ps.3.1"])), set())
        self.assertIn("edition-marks", bt.house_rules(self.verses["Matt.3.2"]))
        self.assertIn("padding-rows-dropped", bt.house_rules(self.verses["Gen.1.3"], self.verses["Gen.1.3"].padding))
        self.assertEqual(self.verses["Gen.1.3"].padding, 1)
        self.assertTrue(set(bt.house_rules(self.verses["Gen.1.4"])) <= set(bt.HOUSE_RULES))

    def test_unknown_book_is_an_error(self):
        with self.assertRaises(ValueError):
            bt.osis("Hezekiah 1:1")


RAW = HERE.parent / "data" / "raw"


@unittest.skipUnless((RAW / "bsb_tables.tsv").exists() and (RAW / "bsb.txt").exists(), "data/raw has no BSB tables (fetch.py)")
class WholeTables(unittest.TestCase):
    def test_bsb_tables_give_the_publishers_text(self):
        verses = bt.read(str(RAW / "bsb_tables.tsv"))
        same, diff = bt.check(verses, bt.read_text(str(RAW / "bsb.txt")))
        self.assertEqual((same, diff[:3]), (31102, []))

    @unittest.skipUnless((RAW / "msb_nt_tables.tsv").exists() and (RAW / "msb.txt").exists(), "no MSB tables")
    def test_msb_tables_give_the_publishers_text_but_two_typographic_slips(self):
        verses = bt.read(str(RAW / "msb_nt_tables.tsv"))
        same, diff = bt.check(verses, bt.read_text(str(RAW / "msb.txt"), "cp1252"))
        # msb.txt's straight apostrophe (Matt 15:30) and space before an ellipsis (Luke 5:24); the tables have them right
        self.assertEqual((same, sorted(k for k, *_ in diff)), (7955, ["Luke.5.24", "Matt.15.30"]))


if __name__ == "__main__":
    unittest.main()
