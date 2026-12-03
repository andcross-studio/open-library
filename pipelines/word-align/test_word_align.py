#!/usr/bin/env python3
"""Offline unit tests for pipelines/word-align (UTF-16 spans, universal hk hub, gold & clean-room aligners).

    python3 -I pipelines/word-align/test_word_align.py
"""
from __future__ import annotations

import pathlib
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zlib
import json

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from align_bible import PivotBank, align_bible_universal
from build_word_align import (
    evaluate_against_gold,
    highlight_verse,
    inject_word_align_into_sqlite,
    write_bible_artifacts,
)
from gold_align import align_abp_gold, align_berean_gold, align_kjv_gold
from hub_loader import OriginalCorpus, VerseHub
from text_spans import (
    WORD_ALIGN_DDL,
    WORD_ALIGN_FORMAT,
    build_rendering_summary,
    english_skeleton,
    greek_coarse_pos,
    greek_skeleton,
    hebrew_coarse_pos,
    hebrew_skeleton,
    norm_en,
    role_for_pos,
    skeleton_sim,
    tokenize_english,
    u16_offsets,
    u16_slice,
    u16len,
    validate_word_align,
)


def _deflate(text: str) -> bytes:
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    return c.compress(text.encode("utf-8")) + c.flush()


class TestUTF16AndInvariants(unittest.TestCase):
    def test_utf16_curly_quotes_emdash_and_astral(self):
        # Curly apostrophe ’ (U+2019, 1 u16), curly quotes “ ” (1 u16), em-dash — (1 u16),
        # and astral musical symbol 𝄞 (U+1D11E, 2 UTF-16 code units!)
        text = "𝄞 “Blow the ram’s horn—in Zion!”"
        self.assertEqual(u16len(text), len(text) + 1)  # +1 for the single astral char
        toks = tokenize_english(text)
        words = [t.text for t in toks]
        self.assertEqual(words, ["Blow", "the", "ram’s", "horn", "in", "Zion"])
        # Because 𝄞 (U+1D11E) takes 2 UTF-16 code units, every token after it has start_u16 == cp_start + 1!
        self.assertEqual(toks[0].start_u16, toks[0].cp_start + 1)
        for t in toks:
            self.assertEqual(u16_slice(text, t.start_u16, t.end_u16), t.text)
        # "ram’s horn" combined span
        ram = toks[2]
        horn = toks[3]
        self.assertEqual(u16_slice(text, ram.start_u16, horn.end_u16), "ram’s horn")
        # Mid-surrogate offset 1 must fail u16_slice and validate_word_align
        with self.assertRaises(ValueError):
            u16_slice(text, 1, 4)
        bad_surrogate = [(1, 2900200100, 1, ram.end_u16, "hb", 1, "H7782", "content", 1000)]
        errs = validate_word_align(bad_surrogate, {1: text})
        self.assertTrue(any("mid-surrogate" in e for e in errs), errs)

    def test_validate_word_align_hard_invariants(self):
        content = {10: "In the beginning God created the heavens and the earth."}
        toks = tokenize_english(content[10])
        beg = toks[2]  # beginning
        god = toks[3]  # God
        good = [
            (10, 100100100, beg.start_u16, beg.end_u16, "hb", 0, "H7225", "content", 1000),
            (10, 100100100, god.start_u16, god.end_u16, "hb", 2, "H430", "content", 1000),
        ]
        self.assertEqual(validate_word_align(good, content), [])

        # Mid-word slice ("eginning")
        mid = [(10, 100100100, beg.start_u16 + 1, beg.end_u16, "hb", 0, "H7225", "content", 900)]
        self.assertTrue(any("mid-word" in e for e in validate_word_align(mid, content)))

        # Trailing punctuation included ("earth.")
        earth = toks[-1]
        punct = [(10, 100100100, earth.start_u16, earth.end_u16 + 1, "hb", 6, "H776", "content", 900)]
        self.assertTrue(any("unclean span edge" in e for e in validate_word_align(punct, content)))

        # Duplicate PK
        dup = [good[0], good[0]]
        self.assertTrue(any("duplicate PK" in e for e in validate_word_align(dup, content)))

        # Bad layer / role / confidence / out of bounds
        bad_meta = [
            (10, 100100100, beg.start_u16, beg.end_u16, "vul", 0, "H7225", "content", 1000),
            (10, 100100100, god.start_u16, god.end_u16, "hb", 2, "H430", "other", 1000),
            (10, 100100100, beg.start_u16, beg.end_u16, "hb", 1, "H1254", "content", 1500),
            (10, 100100100, 0, 999, "hb", 3, "H853", "function", 500),
        ]
        errs = validate_word_align(bad_meta, content)
        self.assertGreaterEqual(len(errs), 4)

    def test_roles_and_phonetic_skeletons(self):
        self.assertEqual(role_for_pos(hebrew_coarse_pos("HR/Ncfsa", "H:N-F", "H7225"), "H7225"), "content")
        self.assertEqual(role_for_pos(hebrew_coarse_pos("HTo", "H:DirObj", "H853"), "H853"), "function")
        self.assertEqual(role_for_pos(greek_coarse_pos("T-NSM", "G:T", "G3588"), "G3588"), "function")
        self.assertEqual(role_for_pos(greek_coarse_pos("N-NSM", "G:N-M", "G3056"), "G3056"), "content")

        # Proper-name phonetic matching across Hebrew / Greek / English variants
        self.assertGreaterEqual(skeleton_sim(hebrew_skeleton("צִיּוֹן"), english_skeleton("Zion")), 0.9)
        self.assertGreaterEqual(skeleton_sim(greek_skeleton("Σειών"), english_skeleton("Sion")), 0.9)
        self.assertGreaterEqual(skeleton_sim(hebrew_skeleton("יַעֲקֹב"), english_skeleton("Jacob")), 0.9)
        self.assertGreaterEqual(skeleton_sim(greek_skeleton("Ἐμμανουήλ"), english_skeleton("Immanuel")), 0.9)
        self.assertEqual(norm_en("Jehovah"), "lord")
        self.assertEqual(norm_en("sheweth"), "shows")

    def test_rendering_summary_normalization(self):
        content = {
            1: "The LORD is my shepherd.",
            2: "The Lord is good.",
            3: "Praise the LORD!",
            4: "For the LORD reigns.",
        }
        rows = []
        for pid, txt in content.items():
            toks = tokenize_english(txt)
            lord = next(t for t in toks if t.lower == "lord")
            rows.append((pid, 1902300100 + pid, lord.start_u16, lord.end_u16, "hb", 0, "H3068", "content", 1000))
        # Add one stray function-word tag "the" (< 10% when >= 11 total)
        summ = build_rendering_summary(rows, content)
        # Most frequent casing is 'LORD' (3 vs 1), summed count = 4
        self.assertEqual(summ, [("H3068", "LORD", 4)])

    def test_pivot_bank_refuses_abp(self):
        pb = PivotBank()
        with self.assertRaises(ValueError):
            pb.add_gold_bible("abp", [], [])


class TestSyntheticEndToEnd(unittest.TestCase):
    """End-to-end synthetic hub + original.sqlite + study.sqlite + abp-words.tsv + clean-room aligner."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="test-word-align-"))
        self.vers_db = self.tmp / "versification.sqlite"
        self.orig_db = self.tmp / "original.sqlite"
        self.study_db = self.tmp / "study.sqlite"
        self.abp_tsv = self.tmp / "abp-words.tsv"
        self._build_fixtures()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build_fixtures(self):
        # 1. Synthetic versification.sqlite covering Gen 1:1, Ps 23:0+1 (with Brenton Ps 22:1 & ABP Ps 23:2!), John 1:1
        vdb = sqlite3.connect(self.vers_db)
        vdb.executescript("""
            CREATE TABLE hub_verse (hk INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE, book TEXT, chapter INT, verse INT, sub INT, kind TEXT);
            CREATE TABLE key_moved (vk INT, ord INT, key TEXT, hub TEXT, hk INT, part TEXT);
            CREATE TABLE scheme_map (scheme TEXT, ref TEXT, hub TEXT, hk INT, part TEXT, relation TEXT, ord INT);
        """)
        vdb.executemany("INSERT INTO hub_verse VALUES (?,?,?,?,?,?,?)", [
            (100100100, "Gen.1.1", "Gen", 1, 1, 0, "verse"),
            (1902300000, "Ps.23.0", "Ps", 23, 0, 0, "title"),
            (1902300100, "Ps.23.1", "Ps", 23, 1, 0, "verse"),
            (4300100100, "John.1.1", "John", 1, 1, 0, "verse"),
        ])
        vdb.executemany("INSERT INTO scheme_map VALUES (?,?,?,?,?,?,?)", [
            # Swete & Brenton merge Ps 23:0 + Ps 23:1 into Ps.22.1
            ("swete", "Ps.22.1", "Ps.23.0", 1902300000, None, "merged", 0),
            ("swete", "Ps.22.1", "Ps.23.1", 1902300100, None, "merged", 1),
            ("brenton", "Ps.22.1", "Ps.23.0", 1902300000, None, "merged", 0),
            ("brenton", "Ps.22.1", "Ps.23.1", 1902300100, None, "merged", 1),
            # ABP numbers Ps 23 title as Ps.23.1 and v.1 as Ps.23.2
            ("abp", "Ps.23.1", "Ps.23.0", 1902300000, None, "renumbered", 0),
            ("abp", "Ps.23.2", "Ps.23.1", 1902300100, None, "renumbered", 0),
            # YLT merges Ps 23:0 + Ps 23:1 into Ps.23.1
            ("ylt", "Ps.23.1", "Ps.23.0", 1902300000, None, "merged", 0),
            ("ylt", "Ps.23.1", "Ps.23.1", 1902300100, None, "merged", 1),
        ])
        vdb.commit()
        vdb.close()

        # 2. Synthetic original.sqlite
        odb = sqlite3.connect(self.orig_db)
        odb.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE lexicon (id INTEGER PRIMARY KEY, lang TEXT, strongs TEXT, lemma TEXT, pos TEXT, gloss TEXT, definition TEXT);
            CREATE TABLE morph (id INTEGER PRIMARY KEY, code TEXT, description TEXT);
            CREATE TABLE gloss (id INTEGER PRIMARY KEY, text TEXT);
            CREATE TABLE verse (id INTEGER PRIMARY KEY, layer TEXT, ref TEXT, edition TEXT, words BLOB);
            CREATE TABLE verse_key (key_ref TEXT, verse_id INT, relation TEXT, ord INT);
            CREATE TABLE tagged_english (translation TEXT, key_ref TEXT, words BLOB);
        """)
        odb.execute("INSERT INTO meta VALUES ('packVersion', 'test-v1')")
        odb.executemany("INSERT INTO morph VALUES (?,?,?)", [
            (1, "HR/Ncfsa", "prep+noun"),
            (2, "HVqp3ms", "verb"),
            (3, "HNcmpa", "noun"),
            (4, "HTo", "dir obj"),
            (5, "HNp", "proper noun"),
            (6, "HVqrmsc/Sp1cs", "participle"),
            (7, "HTn", "neg"),
            (8, "HVqi1cs", "verb"),
            (10, "PREP", "prep"),
            (11, "N-DSF", "noun"),
            (12, "V-IAI-3S", "verb"),
            (13, "T-NSM", "art"),
            (14, "N-NSM", "noun"),
            (15, "CONJ", "conj"),
            (16, "V-AAI-3S", "verb"),
            (17, "V-PAI-3S", "verb"),
            (18, "P-1AS", "pron"),
            (19, "A-ASN", "adj"),
            (20, "V-FAI-3S", "verb"),
        ])
        odb.executemany("INSERT INTO lexicon VALUES (?,?,?,?,?,?,?)", [
            # Hebrew
            (101, "hbo", "H7225", "רֵאשִׁית", "H:N-F", "beginning", "beginning, first"),
            (102, "hbo", "H1254", "בָּרָא", "H:V", "to create", "create, shape"),
            (103, "hbo", "H430", "אֱלֹהִים", "H:N-M", "God", "God, gods"),
            (104, "hbo", "H853", "אֵת", "H:DirObj", "direct object marker", ""),
            (105, "hbo", "H8064", "שָׁמַיִם", "H:N-M", "heaven, heavens", "heavens, sky"),
            (106, "hbo", "H776", "אֶרֶץ", "H:N-F", "earth, land", "earth"),
            (107, "hbo", "H4210", "מִזְמוֹר", "H:N-M", "psalm, melody", "psalm"),
            (108, "hbo", "H1732", "דָּוִד", "N:N-M-P", "David", "David"),
            (109, "hbo", "H3068", "יְהוָה", "N:N-M-T", "LORD", "Yahweh, Jehovah"),
            (110, "hbo", "H7462", "רָעָה", "H:V", "shepherd, tend, feed", "shepherd"),
            (111, "hbo", "H3808", "לֹא", "H:Neg", "not", "not"),
            (112, "hbo", "H2637", "חָסֵר", "H:V", "lack, want", "lack, need"),
            # Greek
            (201, "grc", "G1722", "ἐν", "G:PREP", "in", "in"),
            (202, "grc", "G746", "ἀρχή", "G:N-F", "beginning", "beginning"),
            (203, "grc", "G1510", "εἰμί", "G:V", "be, was", "to be"),
            (204, "grc", "G3588", "ὁ", "G:T", "the", "the"),
            (205, "grc", "G3056", "λόγος", "G:N-M", "word", "word, speech"),
            (206, "grc", "G2532", "καί", "G:CONJ", "and", "and"),
            (207, "grc", "G4314", "πρός", "G:PREP", "with, toward", "with"),
            (208, "grc", "G2316", "θεός", "G:N-M", "God", "God"),
            (209, "grc", "G4160", "ποιέω", "G:V", "make, do", "make"),
            (210, "grc", "G3772", "οὐρανός", "G:N-M", "heaven", "heaven"),
            (211, "grc", "G1093", "γῆ", "G:N-F", "earth", "earth"),
            (212, "grc", "G5568", "ψαλμός", "G:N-M", "psalm", "psalm"),
            (213, "grc", "G1138", "Δαυείδ", "N:N-M-P", "David", "David"),
            (214, "grc", "G2962", "κύριος", "G:N-M", "Lord", "Lord"),
            (215, "grc", "G4165", "ποιμαίνω", "G:V", "shepherd, tend", "tend, shepherd"),
            (216, "grc", "G1473", "ἐγώ", "G:P", "I, me", "me"),
            (217, "grc", "G3762", "οὐδείς", "G:A", "nothing, none", "nothing"),
            (218, "grc", "G5302", "ὑστερέω", "G:V", "lack, want", "want, lack"),
        ])
        odb.executemany("INSERT INTO verse VALUES (?,?,?,?,?)", [
            # hb Gen 1:1
            (1, "hb", "Gen.1.1", "WLC", _deflate("\n".join([
                "בְּרֵאשִׁית\t\t101\t1\t\t",
                "בָּרָא\t\t102\t2\t\t",
                "אֱלֹהִים\t\t103\t3\t\t",
                "אֵת\t\t104\t4\t\t",
                "הַשָּׁמַיִם\t\t105\t3\t\t",
                "וְאֵת\t\t104\t4\t\t",
                "הָאָרֶץ\t\t106\t3\t\t",
            ]))),
            # hb Ps 23:0 & Ps 23:1 (both ref='Ps.23.1' like real TAHOT!)
            (2, "hb", "Ps.23.1", "WLC", _deflate("מִזְמוֹר\t\t107\t3\t\t\nלְדָוִד\t\t108\t5\t\t")),
            (3, "hb", "Ps.23.1", "WLC", _deflate(
                "יְהוָה\t\t109\t5\t\t\nרֹעִי\t\t110\t6\t\t\nלֹא\t\t111\t7\t\t\nאֶחְסָר\t\t112\t8\t\t"
            )),
            # gnt John 1:1 (17 words, G3056 repeated 3 times at pos 4, 7, 14)
            (4, "gnt", "John.1.1", "TAGNT", _deflate("\n".join([
                "Ἐν\t\t201\t10\t\t",
                "ἀρχῇ\t\t202\t11\t\t",
                "ἦν\t\t203\t12\t\t",
                "ὁ\t\t204\t13\t\t",
                "λόγος\t\t205\t14\t\t",
                "καὶ\t\t206\t15\t\t",
                "ὁ\t\t204\t13\t\t",
                "λόγος\t\t205\t14\t\t",
                "ἦν\t\t203\t12\t\t",
                "πρὸς\t\t207\t10\t\t",
                "τὸν\t\t204\t13\t\t",
                "θεόν\t\t208\t14\t\t",
                "καὶ\t\t206\t15\t\t",
                "θεὸς\t\t208\t14\t\t",
                "ἦν\t\t203\t12\t\t",
                "ὁ\t\t204\t13\t\t",
                "λόγος\t\t205\t14\t\t",
            ]))),
            # lxx Gen 1:1
            (5, "lxx", "Gen.1.1", "Swete", _deflate("\n".join([
                "Ἐν\t\t201\t10\t\t",
                "ἀρχῇ\t\t202\t11\t\t",
                "ἐποίησεν\t\t209\t16\t\t",
                "ὁ\t\t204\t13\t\t",
                "θεὸς\t\t208\t14\t\t",
                "τὸν\t\t204\t13\t\t",
                "οὐρανὸν\t\t210\t14\t\t",
                "καὶ\t\t206\t15\t\t",
                "τὴν\t\t204\t13\t\t",
                "γῆν\t\t211\t14\t\t",
            ]))),
            # lxx Ps 22:1 (merged Ps.23.0 + Ps.23.1!)
            (6, "lxx", "Ps.22.1", "Swete", _deflate("\n".join([
                "Ψαλμὸς\t\t212\t14\t\t",
                "τῷ\t\t204\t13\t\t",
                "Δαυείδ\t\t213\t14\t\t",
                "Κύριος\t\t214\t14\t\t",
                "ποιμαίνει\t\t215\t17\t\t",
                "με\t\t216\t18\t\t",
                "καὶ\t\t206\t15\t\t",
                "οὐδέν\t\t217\t19\t\t",
                "με\t\t216\t18\t\t",
                "ὑστερήσει\t\t218\t20\t\t",
            ]))),
        ])
        odb.executemany("INSERT INTO verse_key VALUES (?,?,?,?)", [
            ("Gen.1.1", 1, "same", 0),
            ("Ps.23.0", 2, "renumbered", 0),
            ("Ps.23.1", 3, "same", 0),
            ("John.1.1", 4, "same", 0),
            ("Gen.1.1", 5, "same", 0),
            ("Ps.23.0", 6, "merged", 0),
            ("Ps.23.1", 6, "merged", 1),
        ])
        odb.executemany("INSERT INTO tagged_english VALUES (?,?,?)", [
            ("kjv", "Gen.1.1", _deflate("In the beginning\tH7225\nGod\tH430\ncreated\tH1254\nthe heaven\tH8064\nand\tH853\nthe earth\tH776")),
            ("kjv", "Ps.23.1", _deflate("The LORD\tH3068\nis my shepherd\tH7462\nI shall not\tH3808\nwant\tH2637")),
            ("kjv", "John.1.1", _deflate(
                "In\tG1722\nthe beginning\tG746\nwas\tG1510\nthe Word\tG3056\nand\tG2532\nthe Word\tG3056\n"
                "was\tG1510\nwith\tG4314\nGod\tG2316\nand\tG2532\nthe Word\tG3056\nwas\tG1510\nGod\tG2316"
            )),
        ])
        odb.commit()
        odb.close()

        # 3. Synthetic study.sqlite (BSB alignment)
        sdb = sqlite3.connect(self.study_db)
        sdb.execute("CREATE TABLE alignment (id INTEGER PRIMARY KEY, translation TEXT, chapter TEXT, data BLOB)")
        bsb_gen1 = {
            "Gen.1.1": {
                "o": [
                    ["בְּרֵאשִׁית", "", "H7225", "", "t", [0], []],
                    ["בָּרָא", "", "H1254", "", "t", [2], []],
                    ["אֱלֹהִים", "", "H430", "", "t", [1], []],
                    ["אֵת", "", "H853", "", "u", [], []],
                    ["הַשָּׁמַיִם", "", "H8064", "", "t", [3], []],
                    ["וְאֵת", "", "H853", "", "u", [], []],
                    ["הָאָרֶץ", "", "H776", "", "t", [4], []],
                ],
                "p": [
                    ["In the beginning", "", "", [0], None],
                    ["God", "", "", [2], None],
                    ["created", "", "", [1], None],
                    ["the heavens", "", "", [4], None],
                    ["and the earth", "", ".", [6], None],
                ],
            }
        }
        bsb_ps23 = {
            "Ps.23.1": {
                "o": [
                    ["יְהוָה", "", "H3068", "", "t", [0], []],
                    ["רֹעִי", "", "H7462", "", "t", [1], []],
                    ["לֹא", "", "H3808", "", "t", [2], []],
                    ["אֶחְסָר", "", "H2637", "", "t", [3], []],
                ],
                "p": [
                    ["The LORD", "", "", [0], None],
                    ["is my shepherd", "", ";", [1], None],
                    ["I shall not", "", "", [2], None],
                    ["want", "", ".", [3], None],
                ],
            }
        }
        bsb_john1 = {
            "John.1.1": {
                "o": [
                    ["Ἐν", "", "G1722", "", "t", [0], []],
                    ["ἀρχῇ", "", "G746", "", "t", [1], []],
                    ["ἦν", "", "G1510", "", "t", [2], []],
                    ["ὁ", "", "G3588", "", "u", [], []],
                    ["λόγος", "", "G3056", "", "t", [3], []],
                    ["καὶ", "", "G2532", "", "t", [4], []],
                    ["ὁ", "", "G3588", "", "u", [], []],
                    ["λόγος", "", "G3056", "", "t", [5], []],
                    ["ἦν", "", "G1510", "", "t", [6], []],
                    ["πρὸς", "", "G4314", "", "t", [7], []],
                    ["τὸν", "", "G3588", "", "u", [], []],
                    ["θεόν", "", "G2316", "", "t", [8], []],
                    ["καὶ", "", "G2532", "", "t", [9], []],
                    ["θεὸς", "", "G2316", "", "t", [12], []],
                    ["ἦν", "", "G1510", "", "t", [11], []],
                    ["ὁ", "", "G3588", "", "u", [], []],
                    ["λόγος", "", "G3056", "", "t", [10], []],
                ],
                "p": [
                    ["In", "", "", [0], None],
                    [[["the", "s"], [" beginning", "r"]], "", "", [1], None],
                    ["was", "", "", [2], None],
                    ["the Word", "", ",", [4], None],
                    ["and", "", "", [5], None],
                    ["the Word", "", "", [7], None],
                    ["was", "", "", [8], None],
                    ["with", "", "", [9], None],
                    ["God", "", ",", [11], None],
                    ["and", "", "", [12], None],
                    ["the Word", "", "", [16], None],
                    ["was", "", "", [14], None],
                    ["God", "", ".", [13], None],
                ],
            }
        }
        sdb.executemany("INSERT INTO alignment (translation, chapter, data) VALUES (?,?,?)", [
            ("bsb", "Gen.1", _deflate(json.dumps(bsb_gen1))),
            ("bsb", "Ps.23", _deflate(json.dumps(bsb_ps23))),
            ("bsb", "John.1", _deflate(json.dumps(bsb_john1))),
        ])
        sdb.commit()
        sdb.close()

        # 4. Synthetic abp-words.tsv (including Gen 1:1 multi-word unit "God made" and Ps 23:2!)
        self.abp_tsv.write_text(
            "ref\tunit\tword\tgreek\tab\tstrongs\tenglish\tsupplied\n"
            "Gen.1.1\t0\t0\tεν\t1722\tG1722\tIn\t0\n"
            "Gen.1.1\t1\t0\tαρχη\t746\tG746\tthe beginning\t1\n"
            "Gen.1.1\t2\t0\tεποιησεν\t4160\tG4160\tGod made\t0\n"
            "Gen.1.1\t2\t1\tο\t3588\tG3588\tGod made\t0\n"
            "Gen.1.1\t2\t2\tθεος\t2316\tG2316\tGod made\t0\n"
            "Gen.1.1\t3\t0\tτον\t3588\tG3588\tthe\t0\n"
            "Gen.1.1\t4\t0\tουρανον\t3772\tG3772\theaven\t0\n"
            "Gen.1.1\t5\t0\tκαι\t2532\tG2532\tand\t0\n"
            "Gen.1.1\t6\t0\tτην\t3588\tG3588\tthe\t0\n"
            "Gen.1.1\t7\t0\tγην\t1093\tG1093\tearth.\t0\n"
            "Ps.23.2\t0\t0\tκυριος\t2962\tG2962\tThe LORD\t1\n"
            "Ps.23.2\t1\t0\tποιμαινει\t4165\tG4165\ttends\t0\n"
            "Ps.23.2\t2\t0\tμε\t1473\tG1473\tme,\t0\n"
            "Ps.23.2\t3\t0\tκαι\t2532\tG2532\tand\t0\n"
            "Ps.23.2\t4\t0\tουδεν\t3762\tG3762\tnot one thing\t1\n"
            "Ps.23.2\t5\t0\tμε\t1473\tG1473\tlacks for me.\t0\n"
            "Ps.23.2\t5\t1\tυστερησει\t5302\tG5302\tlacks for me.\t0\n",
            encoding="utf-8",
        )

    def test_all_tiers_and_sqlite_injection(self):
        hub = VerseHub.from_sqlite(self.vers_db)
        orig = OriginalCorpus(self.orig_db, hub)

        # Verify Swete Ps.22.1 split assigns Ps.23.0 to Ψαλμὸς τῷ Δαυείδ (0..2) and Ps.23.1 to Κύριος..ὑστερήσει (3..9)
        brenton_ps_words = orig.words_for_hks("brenton", hub.resolve_ref("brenton", "Ps.22.1"))
        by_pos = {w.orig_pos: w.hk for w in brenton_ps_words}
        self.assertEqual(by_pos[0], 1902300000)  # Ψαλμὸς -> Ps.23.0
        self.assertEqual(by_pos[3], 1902300100)  # Κύριος -> Ps.23.1
        self.assertEqual(by_pos[4], 1902300100)  # ποιμαίνει -> Ps.23.1

        # 1. Gold BSB
        bsb_p = [
            (1, "verse", "Gen.1.1", "In the beginning God created the heavens and the earth."),
            (2, "verse", "Ps.23.1", "The LORD is my shepherd; I shall not want."),
            (3, "verse", "John.1.1", "In the beginning was the Word, and the Word was with God, and the Word was God."),
        ]
        bsb_rows, bsb_cov = align_berean_gold("bsb", bsb_p, self.study_db, orig, hub)
        self.assertEqual(bsb_cov, {1, 2, 3})
        self.assertEqual(validate_word_align(bsb_rows, {p[0]: p[3] for p in bsb_p}), [])
        gen_map = {r[6]: u16_slice(bsb_p[0][3], r[2], r[3]) for r in bsb_rows if r[0] == 1}
        self.assertEqual(gen_map["H7225"], "beginning")
        self.assertEqual(gen_map["H430"], "God")
        self.assertEqual(gen_map["H1254"], "created")
        self.assertEqual(gen_map["H8064"], "heavens")
        self.assertEqual(gen_map["H776"], "earth")

        # 2. Gold KJV (verify G3056 'Word' x3 in John 1:1 maps monotonically to distinct orig_pos 4, 7, 16)
        kjv_p = [
            (11, "verse", "Gen.1.1", "In the beginning God created the heaven and the earth."),
            (12, "verse", "Ps.23.1", "The LORD is my shepherd; I shall not want."),
            (13, "verse", "John.1.1", "In the beginning was the Word, and the Word was with God, and the Word was God."),
        ]
        kjv_rows, kjv_cov = align_kjv_gold(kjv_p, orig, hub)
        self.assertEqual(kjv_cov, {11, 12, 13})
        self.assertEqual(validate_word_align(kjv_rows, {p[0]: p[3] for p in kjv_p}), [])
        john_word_rows = [r for r in kjv_rows if r[0] == 13 and r[6] == "G3056"]
        self.assertEqual(len(john_word_rows), 3)
        self.assertEqual([r[5] for r in john_word_rows], [4, 7, 16])

        # 3. Gold ABP (verify multi-word unit "God made" splits G2316 -> 'God' and G4160 -> 'made', and Ps 23:2 -> hk Ps.23.1)
        abp_p = [
            (21, "verse", "Gen.1.1", "In the beginning God made the heaven and the earth."),
            (22, "verse", "Ps.23.2", "The LORD tends me, and not one thing lacks for me."),
        ]
        abp_rows, abp_cov = align_abp_gold(abp_p, self.abp_tsv, orig, hub)
        self.assertEqual(abp_cov, {21, 22})
        self.assertEqual(validate_word_align(abp_rows, {p[0]: p[3] for p in abp_p}), [])
        abp_gen = {r[6]: u16_slice(abp_p[0][3], r[2], r[3]) for r in abp_rows if r[0] == 21}
        self.assertEqual(abp_gen["G2316"], "God")
        self.assertEqual(abp_gen["G4160"], "made")
        abp_ps = {r[6]: (r[1], r[4], r[5], u16_slice(abp_p[1][3], r[2], r[3])) for r in abp_rows if r[0] == 22}
        self.assertEqual(abp_ps["G2962"][:3], (1902300100, "lxx", 3))
        self.assertEqual(abp_ps["G4165"][:3], (1902300100, "lxx", 4))
        self.assertEqual(abp_ps["G4165"][3], "tends")

        # 4. Clean-room universal aligner on WEB, Brenton (LXX!), and YLT (merged Ps 23:0+1 with "Jehovah")
        pb = PivotBank()
        pb.add_gold_bible("bsb", bsb_p, bsb_rows)
        pb.add_gold_bible("kjv", kjv_p, kjv_rows)

        brenton_p = [
            (31, "verse", "Gen.1.1", "In the beginning God made the heaven and the earth."),
            (32, "verse", "Ps.22.1", "A Psalm of David. The Lord tends me as a shepherd, and I shall want nothing."),
        ]
        br_rows = align_bible_universal("brenton", brenton_p, orig, hub, pb, use_pivot=True)
        self.assertEqual(validate_word_align(br_rows, {p[0]: p[3] for p in brenton_p}), [])
        br_ps = {r[6]: (r[1], r[4], u16_slice(brenton_p[1][3], r[2], r[3])) for r in br_rows if r[0] == 32}
        self.assertEqual(br_ps["G2962"], (1902300100, "lxx", "Lord"))
        self.assertIn(br_ps["G4165"][2], ("shepherd", "tends"))
        self.assertEqual(br_ps["G4165"][0], 1902300100)
        self.assertEqual(br_ps["G5302"], (1902300100, "lxx", "want"))

        ylt_p = [
            (41, "verse", "Ps.23.1", "A Psalm of David. Jehovah [is] my shepherd, I do not lack,"),
        ]
        ylt_rows = align_bible_universal("ylt", ylt_p, orig, hub, pb, use_pivot=True)
        self.assertEqual(validate_word_align(ylt_rows, {p[0]: p[3] for p in ylt_p}), [])
        ylt_map = {r[6]: (r[1], u16_slice(ylt_p[0][3], r[2], r[3])) for r in ylt_rows}
        self.assertEqual(ylt_map["H3068"], (1902300100, "Jehovah"))
        self.assertEqual(ylt_map["H7462"], (1902300100, "shepherd"))
        self.assertEqual(ylt_map["H2637"], (1902300100, "lack"))

        # 5. Artifact write + SQLite injection round-trip
        art_dir = self.tmp / "artifacts"
        pid_to_key = {p[0]: f"bible:brenton:v:{p[2]}" for p in brenton_p}
        summ = build_rendering_summary(br_rows, {p[0]: p[3] for p in brenton_p})
        write_bible_artifacts(art_dir, "brenton", "clean-room", br_rows, summ, pid_to_key, {"packVersion": "test-v1"})

        item_db = sqlite3.connect(self.tmp / "item.sqlite")
        item_db.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
            CREATE TABLE passages (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, content TEXT NOT NULL);
        """)
        # Renumber passage IDs (100, 101) to prove key-based remapping works cleanly!
        item_db.executemany("INSERT INTO passages VALUES (?,?,?)", [
            (100, pid_to_key[31], brenton_p[0][3]),
            (101, pid_to_key[32], brenton_p[1][3]),
        ])
        counts = inject_word_align_into_sqlite(item_db, art_dir, "brenton", validate=True)
        self.assertEqual(counts["word_align"], len(br_rows))
        self.assertGreater(counts["rendering_summary"], 0)
        # Verify indexes exist and query by (strongs, hk) returns remapped passage_id=101
        got = item_db.execute(
            "SELECT passage_id, start_u16, end_u16 FROM word_align WHERE strongs = 'G2962' AND hk = 1902300100"
        ).fetchall()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], 101)
        self.assertEqual(u16_slice(brenton_p[1][3], got[0][1], got[0][2]), "Lord")
        self.assertEqual(
            item_db.execute("SELECT value FROM meta WHERE key = 'wordAlign.format'").fetchone()[0],
            WORD_ALIGN_FORMAT,
        )
        item_db.close()

        # 6. Highlight & evaluation helpers
        hl = highlight_verse(brenton_p[1][3], [(got[0][1], got[0][2], "G2962")])
        self.assertIn("[Lord](G2962)", hl)
        ev = evaluate_against_gold(bsb_rows, bsb_rows, role_filter="content")
        self.assertEqual(ev["exact_f1"], 1.0)
        self.assertEqual(ev["overlap_f1"], 1.0)


if __name__ == "__main__":
    unittest.main()
