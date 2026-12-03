#!/usr/bin/env python3
"""Tests for crossref_echo.py, on a small original pack, bundle and Berean table written here in their shapes. The last
test runs on the real inputs when ECHO_ORIGINAL, ECHO_BUNDLE and ECHO_BSB_TABLES name them.

    python3 -I pipelines/crossrefs/test_crossref_echo.py
"""
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("crossref_echo", HERE / "crossref_echo.py")
ce = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ce)
spec2 = importlib.util.spec_from_file_location("test_berean_tables", ce.BT_DIR / "test_berean_tables.py")
tbt = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(tbt)

# lexicon: id -> (lang, strongs, pos, count_ot, count_nt, count_lxx, lemma)
LEX = {
    1: ("hbo", "H1121", "H:N-M", 4000, 0, 0, "בֵּן"), 2: ("hbo", "H4714", "N:N--L", 573, 0, 0, "מִצְרַיִם"),
    3: ("hbo", "H7121", "H:V", 700, 0, 0, "קָרָא"), 4: ("hbo", "H3588", "H:Conj", 4000, 0, 0, "כִּי"),
    5: ("hbo", "H4442", "N:N-M-P", 1, 0, 0, "מַלְכִּי־צֶדֶק"), 6: ("hbo", "H0430G", "H:N-M", 2000, 0, 0, "אֱלֹהִים"),
    7: ("hbo", "H7225", "H:N-F", 50, 0, 0, "רֵאשִׁית"),
    10: ("grc", "G125", "N:N-F-L", 0, 23, 559, "Αἴγυπτος"), 11: ("grc", "G5207", "G:N-M", 0, 300, 900, "υἱός"),
    12: ("grc", "G2564", "G:V", 0, 139, 421, "καλέω"), 13: ("grc", "G2532", "G:CONJ", 0, 7000, 9000, "καί"),
    14: ("grc", "G3198", "N:N-M-P", 0, 1, 2, "Μελχισεδέκ"), 15: ("grc", "G2316", "G:N-M", 0, 1000, 3000, "θεός"),
    16: ("grc", "G746", "G:N-F", 0, 50, 200, "ἀρχή"), 17: ("grc", "G1510", "G:V", 0, 2000, 3000, "εἰμί"),
    18: ("grc", None, None, 0, 0, 56, "Ναβουχοδονοσορ"), 19: ("grc", None, "", 0, 0, 80, "δή"),
    20: ("grc", "G5043", "G:N-N", 0, 99, 300, "τέκνον"), 21: ("grc", "G3333", "G:V", 0, 4, 3, "μετακαλέω"),
}
# the fixture's stop-list: εἰμί
STOP = "id\tlang\tstrongs\tlemma\tgloss\n17\tgrc\tG1510\tεἰμί\tto be\n"
MORPH = {1: "N-NSM", 2: "CONJ", 3: "V-AAI-3S", 4: "HNcmsa"}


def words(*ws):
    """(lexicon id, morph id, flags) -> a verse's DEFLATE words."""
    lines = "\n".join("w\t\t%d\t%d\t0\t%s" % (lid, m, fl) for lid, m, fl in ws)
    c = zlib.compressobj(wbits=-15)
    return c.compress(lines.encode()) + c.flush()


def tagged(*ws):
    c = zlib.compressobj(wbits=-15)
    return c.compress("\n".join("%s\t%s" % w for w in ws).encode()) + c.flush()


H, G = (lambda *ids: [(i, 4, "") for i in ids]), (lambda *ids: [(i, 1, "") for i in ids])
# key ref -> {layer: words}
VERSES = {
    "Gen.1.1": {"hb": H(7, 6), "lxx": G(16, 15, 17)},
    "Gen.2.1": {"hb": H(1, 3, 6), "lxx": G(11, 12, 15)},
    "Gen.14.18": {"hb": H(5, 6), "lxx": G(14, 15)},
    "Gen.14.19": {"hb": H(6, 1), "lxx": G(15, 11) + [(18, 1, ""), (19, 2, "")]},
    "Hos.11.1": {"hb": H(4, 1, 2, 3), "lxx": G(10, 11, 12) + [(13, 2, "")]},
    # the Septuagint renders this verse otherwise (τέκνον, μετακαλέω): the Hebrew-side pass's case
    "Hos.11.2": {"hb": H(1, 2, 3), "lxx": G(10, 20, 21)},
    # more verses for the lexicon link (υἱός ↔ בֵּן, Αἴγυπτος ↔ מִצְרַיִם, καλέω ↔ קָרָא)
    "Exod.1.1": {"hb": H(2, 1), "lxx": G(10, 11)},
    "Exod.1.2": {"hb": H(2, 3), "lxx": G(10, 12)},
    "Exod.1.3": {"hb": H(2, 1, 3), "lxx": G(10, 11, 12)},
    "Matt.2.15": {"gnt": G(10, 11, 12) + [(13, 2, ""), (15, 1, "K")]},
    "John.1.1": {"gnt": G(16, 15, 17)},
    "John.1.2": {"gnt": G(16, 15)},
    "John.1.3": {"gnt": G(17, 15)},
    "Heb.7.1": {"gnt": G(14, 15)},
}
VK = {"Gen.1.1": 1001001, "Gen.2.1": 1002001, "Gen.14.18": 1014018, "Gen.14.19": 1014019, "Hos.11.1": 28011001, "Hos.11.2": 28011002,
      "Matt.2.15": 40002015, "John.1.1": 43001001, "John.1.2": 43001002, "John.1.3": 43001003, "Heb.7.1": 58007001}
KJV = {
    "Gen.1.1": ("In the beginning God created.", [("beginning", "H7225"), ("God", "H430")]),
    "Gen.2.1": ("God called his son.", [("God", "H430"), ("called", "H7121"), ("son", "H1121")]),
    "Gen.14.18": ("And Melchizedek was the priest of God.", [("Melchizedek", "H4442"), ("God", "H430")]),
    "Gen.14.19": ("And God blessed his son.", [("God", "H430"), ("son", "H1121")]),
    "Hos.11.1": ("When Israel was a child, then I called my son out of Egypt.",
                 [("called", "H7121"), ("my son", "H1121"), ("Egypt", "H4714")]),
    "Hos.11.2": ("I called my son out of Egypt.", [("called", "H7121"), ("my son", "H1121"), ("Egypt", "H4714")]),
    "John.1.3": ("God was.", [("God", "G2316"), ("was", "G2258")]),
    "Matt.2.15": ("Out of Egypt have I called my son.", [("Egypt", "G125"), ("called", "G2564"), ("my son", "G5207")]),
    "John.1.1": ("𐤀 In the beginning was the Word, and the Word was God.",
                 [("beginning", "G746"), ("was", "G2258"), ("the", "G2316"), ("God", "G2316")]),
    "John.1.2": ("The same was in the beginning with God.", [("beginning", "G746"), ("God", "G2316")]),
    "Heb.7.1": ("For this Melchisedec, priest of the most high God.", [("Melchisedec", "G3198"), ("God", "G2316")]),
}
# the BSB: (text, table rows (orig sort, english sort, strongs, english, pnc)); Hos 11:1's text corrected by the pack
BSB = {
    "Gen.1.1": ("In the beginning God created.", "Hebrew", [(1, 1, "7225", "In the beginning", ""),
                                                          (2, 2, "430", "God", ""), (3, 3, "1254", "created", ".")]),
    "Gen.2.1": ("God called His son.", "Hebrew", [(1, 1, "430", "God", ""), (2, 2, "7121", "called", ""),
                                                 (3, 3, "1121", "His son", ".")]),
    "Gen.14.18": ("Then Melchizedek was priest of God.", "Hebrew", [(1, 1, "4442", "Then Melchizedek", ""),
                                                                   (2, 2, "3548", "was priest", ""), (3, 3, "430", "of God", ".")]),
    "Gen.14.19": ("And God blessed his son.", "Hebrew", [(1, 1, "430", "And God", ""), (2, 2, "1288", "blessed", ""),
                                                        (3, 3, "1121", "his son", ".")]),
    "Hos.11.1": ("Out of Egypt I called My Son.", "Hebrew", [(1, 1, "4714", "Out of Egypt", ""),
                                                            (2, 2, "7121", "I called", ""), (3, 3, "1121", "my son", ".")]),
    "Hos.11.2": ("I called My son out of Egypt.", "Hebrew", [(1, 1, "7121", "I called", ""), (2, 2, "1121", "My son", ""),
                                                            (3, 3, "4714", "out of Egypt", ".")]),
    "John.1.3": ("God was.", "Greek", [(1, 1, "2316", "God", ""), (2, 2, "1510", "was", ".")]),
    "Matt.2.15": ("Out of Egypt I called My Son.", "Greek", [(1, 1, "125", "Out of Egypt", ""),
                                                            (2, 2, "2564", "I called", ""), (3, 3, "5207", "My Son", ".")]),
    "John.1.1": ("In the beginning was the Word.", "Greek", [(1, 1, "746", "In the beginning", ""),
                                                            (2, 2, "1510", "was", ""), (3, 3, "3056", "the Word", ".")]),
    "John.1.2": ("He was with God in the beginning.", "Greek", [(1, 1, "2316", "He was with God", ""),
                                                               (2, 2, "746", "in the beginning", ".")]),
    "Heb.7.1": ("This Melchizedek was priest of God.", "Greek", [(1, 1, "3198", "This Melchizedek", ""),
                                                                (2, 2, "2409", "was priest", ""), (3, 3, "2316", "of God", ".")]),
}
LABEL = {"Gen": "Genesis", "Exod": "Exodus", "Hos": "Hosea", "Matt": "Matthew", "John": "John", "Heb": "Hebrews"}
PAIRS = [  # (from, to start, to end)
    ("Matt.2.15", "Hos.11.1", "Hos.11.1"),      # OT↔NT, three shared Greek lemmas
    ("Heb.7.1", "Gen.14.18", "Gen.14.18"),      # Melchizedek: rare
    ("John.1.1", "Gen.1.1", "Gen.1.1"),         # ἀρχή, θεός, εἰμί
    ("John.1.1", "John.1.2", "John.1.2"),       # within the NT
    ("Gen.1.1", "Gen.14.18", "Gen.14.18"),      # one common lemma: fails
    ("Gen.2.1", "Gen.14.18", "Gen.14.19"),      # a range: אֱלֹהִים in both, בֵּן in 14:19
    ("Matt.2.15", "Hos.11.2", "Hos.11.2"),      # fails through the Septuagint, passes on the Hebrew side
    ("John.1.1", "John.1.3", "John.1.3"),       # θεός and εἰμί: εἰμί is stop-listed, so it fails
    ("Gen.2.1", "Gen.1.1", "Gen.14.19"),        # wider than a chapter: only Gen 2:1 and 14:19 pass alone
]


def build(root: Path):
    orig, bundle, tables = root / "original.sqlite", root / "bundle-app.sqlite", root / "bsb_tables.tsv"
    stop = root / "stoplist.tsv"
    stop.write_text(STOP, encoding="utf-8")
    db = sqlite3.connect(orig)
    db.executescript("""CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE lexicon (id INTEGER PRIMARY KEY, lang TEXT, strongs TEXT, pos TEXT, count_ot INT, count_nt INT,
      count_lxx INT, lemma TEXT, gloss TEXT);
    CREATE TABLE morph (id INTEGER PRIMARY KEY, code TEXT);
    CREATE TABLE verse (id INTEGER PRIMARY KEY, layer TEXT, ref TEXT, words BLOB);
    CREATE TABLE verse_key (key_ref TEXT, verse_id INT, ord INT);
    CREATE TABLE lxx_gap (key_ref TEXT);
    CREATE TABLE tagged_english (translation TEXT, key_ref TEXT, words BLOB);""")
    db.executemany("INSERT INTO meta VALUES (?,?)", [("packId", "andcross-original"), ("packVersion", "test"),
                                                     ("lexiconVersion", "lex"), ("schemaVersion", "8")])
    db.executemany("INSERT INTO lexicon VALUES (?,?,?,?,?,?,?,?,?)", [(i,) + v + ("",) for i, v in LEX.items()])
    db.executemany("INSERT INTO morph VALUES (?,?)", MORPH.items())
    vid = 0
    for ref, layers in VERSES.items():
        for layer, ws in layers.items():
            vid += 1
            db.execute("INSERT INTO verse VALUES (?,?,?,?)", (vid, layer, ref, words(*ws)))
            db.execute("INSERT INTO verse_key VALUES (?,?,0)", (ref, vid))
    db.executemany("INSERT INTO tagged_english VALUES ('kjv',?,?)", [(r, tagged(*t)) for r, (_, t) in KJV.items()])
    db.commit()
    db.close()
    db = sqlite3.connect(bundle)
    db.executescript("""CREATE TABLE texts (id TEXT, collection_id TEXT);
    CREATE TABLE passages (text_id TEXT, kind TEXT, ref TEXT, vk INT, content TEXT);
    CREATE TABLE crossrefs (from_vk INT, to_start INT, to_end INT, votes INT, source INT, kind INT);""")
    db.executemany("INSERT INTO texts VALUES (?,?)", [("t-kjv", "bible:kjv"), ("t-bsb", "bible:bsb")])
    db.executemany("INSERT INTO passages VALUES ('t-kjv','verse',?,?,?)", [(r, VK[r], t) for r, (t, _) in KJV.items()])
    db.executemany("INSERT INTO passages VALUES ('t-bsb','verse',?,?,?)", [(r, VK[r], t) for r, (t, _, _) in BSB.items()])
    db.executemany("INSERT INTO crossrefs VALUES (?,?,?,10,0,0)", [(VK[f], VK[s], VK[e]) for f, s, e in PAIRS])
    db.executemany("INSERT INTO crossrefs VALUES (?,?,?,0,2,2)", [(VK[f], VK[s], VK[e]) for f, s, e in PAIRS[:1]])
    db.commit()
    db.close()
    rows = []
    for ref, (_, lang, ws) in BSB.items():
        b, c, v = ref.split(".")
        for k, (o, e, s, eng, pnc) in enumerate(ws):
            rows.append(tbt.row(o if lang == "Hebrew" else 999999, o if lang == "Greek" else 0, e, lang, "w",
                                english=eng, strongs=s, pnc=pnc,
                                verse_id="%s %s:%s" % (LABEL[b], c, v) if k == 0 else ""))
    tables.write_text("\t".join(tbt.HEAD) + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return orig, bundle, tables, stop


class Helpers(unittest.TestCase):
    def test_content_tags(self):
        yes = ["G:V", "H:N-M", "N:N-M-P", "N:N--L", "G:A", "G:A-NUI", "A:N-F", "H:N-M / H:A", "G:A / G:ADV", "G:N-PRI"]
        no = ["G:ADV", "H:Adv", "G:PREP", "H:Prep", "G:CONJ", "G:PRT-N", "G:P-1", "G:D", "G:R", "H:Neg", "H:Intg",
              "H:DemP", "Prefix", "Punct.", "G:PRT-N+G:CONJ"]
        self.assertEqual([t for t in yes if ce.pos_content(t) is not True], [])
        self.assertEqual([t for t in no if ce.pos_content(t) is not False], [])
        self.assertIsNone(ce.pos_content(""))
        self.assertIsNone(ce.pos_content(None))

    def test_strongs_base(self):
        self.assertEqual(ce.strongs_base("H0430G"), "H430")
        self.assertEqual(ce.strongs_base("G2316"), "G2316")
        self.assertIsNone(ce.strongs_base("XG01016"))

    def test_trim(self):
        s = "“Then Melchizedek was priest of God.”"
        a, b = ce._trim(s, 0, len(s))
        self.assertEqual(s[a:b], "Melchizedek was priest of God")
        t = "will give birth to a son"
        a, b = ce._trim(t, 0, 18)
        self.assertEqual(t[a:b], "give birth")
        self.assertIsNone(ce._trim("the God", 0, 3))
        self.assertEqual(ce._trim("was", 0, 3), (0, 3))

    def test_na_words(self):
        self.assertTrue(ce.gnt_in_na(""))
        self.assertTrue(ce.gnt_in_na("N(k)O"))
        self.assertFalse(ce.gnt_in_na("K"))
        self.assertFalse(ce.gnt_in_na("ko"))


class Echo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        cls.inputs = build(Path(cls.tmp.name))
        cls.saved = ce.RARE_SHARE, ce.DICT_MIN_COUNT
        ce.RARE_SHARE = 0.25   # the fixture's few verses: rare is a count of at most 1
        ce.DICT_MIN_COUNT = 1.0  # and the lexicon link learns from a handful of verses
        cls.points, cls.report = ce.produce(*cls.inputs)
        cls.echo = {}
        cls.words = {}
        for p in cls.points:
            pl = p["payload"]
            if pl["record"] == "crossref_echo":
                for sh, eh, via, rows in pl["pairs"]:
                    cls.echo[(pl["ref"], sh, eh)] = (via, rows)
            elif pl["record"] == "echo_words":
                cls.words[(pl["translation"], pl["ref"])] = dict((l, r) for l, r in pl["words"])

    @classmethod
    def tearDownClass(cls):
        ce.RARE_SHARE, ce.DICT_MIN_COUNT = cls.saved
        cls.tmp.cleanup()

    def pair(self, f, s, e=None):
        return self.echo.get((f, VK[s] * 100, VK[e or s] * 100))

    def text(self, tr, ref, lemma):
        content = (KJV if tr == "kjv" else BSB)[ref][0].encode("utf-16-le")
        return [content[2 * a:2 * b].decode("utf-16-le") for a, b in self.words[(tr, ref)].get(lemma, [])]

    def test_across_the_testaments_through_the_septuagint_bridged_to_the_hebrew(self):
        via, rows = self.pair("Matt.2.15", "Hos.11.1")
        self.assertEqual(via, "lxx")
        # [to_hk, lemma_from, lemma_to, rare, lemma_lxx]: the NT side Greek, the OT side its Hebrew
        got = sorted((r[1], r[2], r[4]) for r in rows)
        self.assertEqual(got, [(10, 2, 10), (11, 1, 11), (12, 3, 12)])
        self.assertTrue(all(r[0] == VK["Hos.11.1"] * 100 for r in rows))

    def test_a_rare_name_and_the_rare_flag(self):
        via, rows = self.pair("Heb.7.1", "Gen.14.18")
        self.assertEqual({r[1]: r[3] for r in rows}, {14: 1, 15: 0})
        self.assertEqual({r[1]: r[2] for r in rows}, {14: 5, 15: 6})

    def test_within_a_testament_and_skipped_words(self):
        via, rows = self.pair("John.1.1", "John.1.2")
        self.assertEqual(via, "gnt")
        self.assertEqual(sorted(r[1] for r in rows), [15, 16])   # εἰμί is not in 1:2
        # θεός marked K (outside NA27/28) in Matt 2:15 is not a lemma of the verse; καί is no content lemma
        via, rows = self.pair("Matt.2.15", "Hos.11.1")
        self.assertNotIn(15, [r[1] for r in rows])
        self.assertNotIn(13, [r[1] for r in rows])

    def test_one_common_lemma_fails(self):
        self.assertIsNone(self.pair("Gen.1.1", "Gen.14.18"))

    def test_a_range_target_unions_its_verses_and_has_a_row_per_verse(self):
        via, rows = self.pair("Gen.2.1", "Gen.14.18", "Gen.14.19")
        self.assertEqual(via, "hb")
        self.assertEqual(sorted((r[0] // 100, r[1]) for r in rows),
                         [(VK["Gen.14.18"], 6), (VK["Gen.14.19"], 1), (VK["Gen.14.19"], 6)])

    def test_morph_decides_an_untagged_entry(self):
        # Ναβουχοδονοσορ (no pos, N-NSM) is content; δή (no pos, CONJ) is not: Gen 14:19's lxx lemmas
        orig = ce.Original(self.inputs[0])
        self.assertEqual(orig.lemmas("Gen.14.19", "lxx"), [15, 11, 18])

    def test_kjv_words_utf16_and_trimmed(self):
        self.assertEqual(self.text("kjv", "John.1.1", 16), ["beginning"])
        self.assertEqual(self.text("kjv", "John.1.1", 15), ["God"])         # the article tagged as θεός is not marked
        self.assertEqual(self.text("kjv", "John.1.1", 17), ["was"])  # εἰμί through the KJV's G2258
        self.assertEqual(self.text("kjv", "Hos.11.1", 1), ["son"])           # "my son" trimmed
        self.assertEqual(self.text("kjv", "Matt.2.15", 11), ["son"])

    def test_bsb_words_from_the_tables_and_from_a_corrected_text(self):
        self.assertEqual(self.text("bsb", "Heb.7.1", 14), ["Melchizedek"])
        self.assertEqual(self.text("bsb", "Gen.14.18", 5), ["Melchizedek"])
        self.assertEqual(self.text("bsb", "Gen.14.18", 6), ["God"])
        self.assertEqual(self.text("bsb", "Hos.11.1", 1), ["Son"])           # "My Son": the pack's text, not the table's
        self.assertEqual(self.text("bsb", "Matt.2.15", 10), ["Egypt"])
        counts = self.report["alignment"]["counts"]
        self.assertEqual(counts["bsb verses exact"], counts["bsb verses"] - 1)

    def test_the_hebrew_side_pass(self):
        # through the Septuagint only Αἴγυπτος is shared; on the Hebrew side son, Egypt and call
        via, rows = self.pair("Matt.2.15", "Hos.11.2")
        self.assertEqual(via, "hebrew")
        self.assertEqual(sorted((r[1], r[2]) for r in rows), [(10, 2), (11, 1), (12, 3)])
        self.assertTrue(all(len(r) == 4 and r[0] == VK["Hos.11.2"] * 100 for r in rows))   # no lemma_lxx
        self.assertEqual(self.text("kjv", "Hos.11.2", 1), ["son"])
        self.assertEqual(self.text("bsb", "Matt.2.15", 12), ["called"])
        self.assertEqual(self.text("bsb", "Hos.11.2", 3), ["called"])

    def test_the_stop_list_counts_for_the_two_only(self):
        self.assertIsNone(self.pair("John.1.1", "John.1.3"))      # θεός + εἰμί
        via, rows = self.pair("John.1.1", "Gen.1.1")               # ἀρχή + θεός pass, and εἰμί keeps its row
        self.assertIn(17, [r[1] for r in rows])

    def test_a_range_wider_than_a_chapter_is_judged_verse_by_verse(self):
        via, rows = self.pair("Gen.2.1", "Gen.1.1", "Gen.14.19")
        self.assertEqual(sorted((r[0] // 100, r[1]) for r in rows),
                         [(VK["Gen.2.1"], 1), (VK["Gen.2.1"], 3), (VK["Gen.2.1"], 6),
                          (VK["Gen.14.19"], 1), (VK["Gen.14.19"], 6)])

    def test_the_stop_list_must_match_the_pack(self):
        bad = Path(self.tmp.name) / "bad.tsv"
        bad.write_text("id\tlang\tstrongs\tlemma\tgloss\n17\tgrc\tG2316\tθεός\tGod\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            ce.produce(*self.inputs[:3], bad)

    def test_meta_and_counts(self):
        meta = next(p["payload"] for p in self.points if p["payload"]["record"] == "crossref_echo_meta")
        self.assertEqual(meta["format"], ce.FORMAT)
        c = meta["counts"]
        self.assertEqual(c["pairs"], len(PAIRS))
        self.assertEqual(c["crossref rows"], len(PAIRS) + 1)
        self.assertEqual(c["ranges wider than one chapter"]["verses passing"], 2)
        self.assertEqual(c["pairs passing"]["all"], len(PAIRS) - 2)
        self.assertEqual(c["pairs passing"]["OT↔NT through the Hebrew"], 1)
        self.assertEqual(c["pairs the stop-list fails"]["all"], 1)
        self.assertEqual(meta["rule"]["stoplist"], [17])
        self.assertEqual(meta["inputs"]["original"]["packVersion"], "test")

    def test_points_sorted_keyed_and_deterministic(self):
        ids = [p["id"] for p in self.points]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))
        again, _ = ce.produce(*self.inputs)
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps(self.points, sort_keys=True))


@unittest.skipUnless(all(os.environ.get(k) for k in ("ECHO_ORIGINAL", "ECHO_BUNDLE", "ECHO_BSB_TABLES")),
                     "set ECHO_ORIGINAL, ECHO_BUNDLE and ECHO_BSB_TABLES to run on the real inputs")
class RealInputs(unittest.TestCase):
    def test_samples(self):
        _, report = ce.produce(Path(os.environ["ECHO_ORIGINAL"]), Path(os.environ["ECHO_BUNDLE"]),
                               Path(os.environ["ECHO_BSB_TABLES"]))
        s = {(x["from"], x["to"]): x for x in report["samples"] if not x.get("missing")}
        self.assertTrue(s[("Heb.7.1", "Gen.14.18")]["passes"])
        self.assertTrue(any("(G3198," in r for r in s[("Heb.7.1", "Gen.14.18")]["rare"]))  # Melchizedek
        self.assertTrue(s[("John.1.1", "Gen.1.1")]["passes"])
        self.assertTrue(s[("Matt.2.15", "Hos.11.1")]["passes"])  # Matthew follows the Hebrew: the Hebrew-side pass
        self.assertEqual(s[("Matt.2.15", "Hos.11.1")]["via"], "hebrew")
        self.assertEqual(len(report["hebrew_sample"]), 20)
        self.assertGreater(report["alignment"]["bsb"]["lemmas placed"], 0.98)
        self.assertGreater(report["alignment"]["kjv"]["lemmas placed"], 0.93)


if __name__ == "__main__":
    unittest.main()
