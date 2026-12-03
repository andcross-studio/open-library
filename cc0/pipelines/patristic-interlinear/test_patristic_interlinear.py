#!/usr/bin/env python3
"""Offline unit tests for `cc0/pipelines/patristic-interlinear/`.

Verifies:
  1. Canonical patristic section-ref parsing & EN <-> Original passage alignment (1:1, 1:N, N:1, sequential)
  2. 6-field raw-DEFLATE wire format roundtrip matching `original.sqlite` `verse.words`
  3. Greek (`grc`), Latin (`la`), and Syriac (`syr`) morphological tagger bridges against `original.sqlite`
  4. English <-> Original UTF-16 word-span alignment, surrogate safety, and hard-invariant validation
  5. Additive SQLite schema compatibility and zero lexicon duplication

Run:
    python3 -I cc0/pipelines/patristic-interlinear/test_patristic_interlinear.py -v
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys
import tempfile
import unittest
import zlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from align_sections import (  # noqa: E402
    AlignedPassagePair,
    CanonicalRef,
    TextPassage,
    align_work_passages,
    parse_canonical_ref,
    parse_roman,
    split_text_proportionally,
)
from align_words import (  # noqa: E402
    align_work_words,
    u16_slice,
    validate_patristic_word_align,
    write_interlinear_sqlite,
)
from tag_original import (  # noqa: E402
    GreekOriginalTagger,
    LatinOriginalTagger,
    OriginalLexiconIndex,
    SyriacOriginalTagger,
    TaggedToken,
    decode_tokens_blob,
    encode_tokens_blob,
    summarize_tagging,
    translit_greek,
)


def _deflate(text: str) -> bytes:
    comp = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-15)
    return comp.compress(text.encode("utf-8")) + comp.flush()


def _make_mini_original_sqlite(path: pathlib.Path) -> pathlib.Path:
    """Create a tiny self-contained `original.sqlite` fixture with grc, la, and syr entries."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE lexicon (
          id INTEGER PRIMARY KEY, lang TEXT NOT NULL, strongs TEXT, strongs_ext TEXT,
          lemma TEXT NOT NULL, lemma_key TEXT NOT NULL, translit TEXT, pos TEXT,
          gloss TEXT, definition TEXT, source TEXT NOT NULL,
          count_ot INTEGER NOT NULL DEFAULT 0, count_nt INTEGER NOT NULL DEFAULT 0, count_lxx INTEGER NOT NULL DEFAULT 0,
          words_ot INTEGER NOT NULL DEFAULT 0, words_nt INTEGER NOT NULL DEFAULT 0, words_lxx INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE morph (id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, description TEXT NOT NULL);
        CREATE TABLE gloss (id INTEGER PRIMARY KEY, text TEXT NOT NULL);
        CREATE TABLE verse (
          id INTEGER PRIMARY KEY, layer TEXT NOT NULL, ref TEXT NOT NULL, label TEXT NOT NULL,
          edition TEXT, source TEXT NOT NULL, word_count INTEGER NOT NULL, words BLOB NOT NULL
        );
        """
    )
    con.executemany(
        "INSERT INTO morph (id, code, description) VALUES (?, ?, ?)",
        [
            (1, "T-NSF", "Article, Nom, Sing, Fem"),
            (2, "N-NSF", "Noun, Nom, Sing, Fem"),
            (3, "N-GSM", "Noun, Gen, Sing, Masc"),
            (4, "CONJ", "Conjunction"),
            (5, "V-AAI-3S", "Verb, Aorist, Active, Indicative, 3S"),
            (6, "L-N-ASF", "Latin Noun, Acc, Sing, Fem"),
            (7, "L-N-GSM", "Latin Noun, Gen, Sing, Masc"),
            (8, "L-A-ASF", "Latin Adj, Acc, Sing, Fem"),
            (9, "L-CONJ", "Latin Conjunction"),
            (10, "L-V-PAI-2S", "Latin Verb, Pres, Act, Ind, 2S"),
        ],
    )
    con.executemany(
        "INSERT INTO gloss (id, text) VALUES (?, ?)",
        [
            (1, "the"),
            (2, "church"),
            (3, "God"),
            (4, "and"),
            (5, "but"),
            (6, "sent"),
            (7, "city"),
            (8, "glorious"),
            (9, "great"),
            (10, "Lord"),
            (11, "I"),
        ],
    )
    con.executemany(
        """INSERT INTO lexicon
           (id, lang, strongs, lemma, lemma_key, translit, pos, gloss, source, count_nt, words_nt)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (100, "grc", "G3588", "ὁ", "ο", "ho", "T", "the", "stepbible-tbesg", 5000, 19000),
            (101, "grc", "G1577", "ἐκκλησία", "εκκλησια", "ekklēsia", "N-F", "church, assembly", "stepbible-tbesg", 110, 114),
            (102, "grc", "G2316", "θεός", "θεοσ", "theos", "N-M", "God", "stepbible-tbesg", 1200, 1317),
            (103, "grc", "G2532", "καί", "και", "kai", "CONJ", "and", "stepbible-tbesg", 5000, 9000),
            (104, "grc", "G1161", "δέ", "δε", "de", "CONJ", "but, and", "stepbible-tbesg", 2000, 2800),
            (105, "grc", "G649", "ἀποστέλλω", "αποστελλω", "apostellō", "V", "send", "stepbible-tbesg", 130, 132),
            (106, "grc", "G1473", "ἐγώ", "εγω", "egō", "P", "I", "stepbible-tbesg", 1500, 2500),
            (107, "grc", "G3056", "λόγος", "λογοσ", "logos", "N-M", "word, speech", "stepbible-tbesg", 300, 330),
            (108, "grc", "XG00042", "παροικέω", "παροικεω", "paroikeō", "V", "sojourn", "andcross-supplemental", 2, 12),
            (200, "la", "lemma:1001", "civitas", "ciuitas", "", "L:N-F", "city", "lewis-elem", 0, 0),
            (201, "la", "lemma:1002", "Deus", "deus", "", "L:N-M", "God", "lewis-elem", 0, 0),
            (202, "la", "lemma:1003", "gloriosus", "gloriosus", "", "L:A", "glorious", "lewis-elem", 0, 0),
            (203, "la", "lemma:1004", "magnus", "magnus", "", "L:A", "great", "lewis-elem", 0, 0),
            (204, "la", "lemma:1005", "Dominus", "dominus", "", "L:N-M", "Lord", "lewis-elem", 0, 0),
            (205, "la", "lemma:1006", "et", "et", "", "L:CONJ", "and", "lewis-elem", 0, 0),
            (206, "la", "lemma:1007", "sum", "sum", "", "L:V", "be", "lewis-elem", 0, 0),
            (207, "la", "lemma:1008", "laudo", "laudo", "", "L:V", "praise", "lewis-elem", 0, 0),
            (300, "syr", "XS00004", "ܐܲܒ݂ܵܐ", "ܐܒܐ", "ʾaḇā", "N:m", "father", "jennings-1926", 0, 0),
            (301, "syr", "XS00005", "ܐܲܠܵܗܵܐ", "ܐܠܗܐ", "ʾalāhā", "N:m", "God", "jennings-1926", 0, 0),
        ],
    )
    gnt_words = "\n".join([
        "ἡ\thē\t100\t1\t1\t",
        "ἐκκλησία\tekklēsia\t101\t2\t2\t",
        "τοῦ\ttou\t100\t3\t1\t",
        "θεοῦ\ttheou\t102\t3\t3\t",
        "καὶ\tkai\t103\t4\t4\t",
        "δὲ\tde\t104\t4\t5\t",
        "ἀπέστειλεν\tapesteilen\t105\t5\t6\t",
    ])
    vul_words = "\n".join([
        "civitatem\t\t200\t6\t7\t",
        "Dei\t\t201\t7\t3\t",
        "magnus\t\t203\t8\t9\t",
        "es\t\t206\t10\t\t",
        "Domine\t\t204\t7\t10\t",
        "et\t\t205\t9\t4\t",
    ])
    con.execute(
        "INSERT INTO verse (id, layer, ref, label, edition, source, word_count, words) VALUES (1, 'gnt', '1Cor.1.2', '1 Cor 1:2', 'TAGNT', 'stepbible', 7, ?)",
        (_deflate(gnt_words),),
    )
    con.execute(
        "INSERT INTO verse (id, layer, ref, label, edition, source, word_count, words) VALUES (2, 'vul', 'Ps.48.1', 'Ps 48:1', 'Vulgate', 'ebible', 6, ?)",
        (_deflate(vul_words),),
    )
    con.commit()
    con.close()
    return path


class TestCanonicalRefAndSectionAlign(unittest.TestCase):
    def test_roman_parsing(self) -> None:
        self.assertEqual(parse_roman("I"), 1)
        self.assertEqual(parse_roman("iv"), 4)
        self.assertEqual(parse_roman("XXII"), 22)
        self.assertEqual(parse_roman("I_1"), 1)
        self.assertEqual(parse_roman("II_1"), 2)
        self.assertIsNone(parse_roman("notroman"))

    def test_parse_canonical_refs(self) -> None:
        r1 = parse_canonical_ref("preface.1–1.3", has_books=False)
        self.assertEqual(r1, CanonicalRef(None, 0, 1, 1, 3, True))
        self.assertEqual(r1.chapter_range, (0, 1))

        r2 = parse_canonical_ref("3.1–4.12", has_books=False)
        self.assertEqual(r2, CanonicalRef(None, 3, 1, 4, 12, False))

        r3 = parse_canonical_ref("Did. 9", has_books=False)
        self.assertEqual(r3, CanonicalRef(None, 9, None, 9, None, False))

        # Ignatius epistle prefix & trailing cross-epistle clipping
        r4 = parse_canonical_ref("1.2.1–1.3.2", epistle_prefix=1)
        self.assertEqual(r4, CanonicalRef(None, 2, 1, 3, 2, False))
        r5 = parse_canonical_ref("2.14.1–3.praef.1", epistle_prefix=2)
        self.assertEqual(r5, CanonicalRef(None, 14, 1, 14, 1, False))

        # Multi-book works
        r6 = parse_canonical_ref("Life of Constantine 2.9.1", has_books=True)
        self.assertEqual(r6, CanonicalRef(2, 9, 1, 9, 1, False))
        self.assertIsNone(parse_canonical_ref("Life of Constantine 1.TOC.1", has_books=True))

        r7 = parse_canonical_ref("Confessions 1.5.5–6", has_books=True)
        self.assertEqual(r7, CanonicalRef(1, 5, 5, 5, 6, False))

        r8 = parse_canonical_ref("City of God 1.praef.1", has_books=True)
        self.assertEqual(r8, CanonicalRef(1, 0, 1, 0, 1, True))

        r9 = parse_canonical_ref("Pliny Ep. 10.96", has_books=True)
        self.assertEqual(r9, CanonicalRef(10, 96, None, 96, None, False))

    def test_align_work_passages_cardinalities(self) -> None:
        # N:1 multi-chapter chunk split + 1:1 exact + 1:N merged
        en = [
            TextPassage(1, "en:1", "1clement", "en", "fathers:anf01", "First chapter text here.", CanonicalRef(None, 1), "1"),
            TextPassage(2, "en:2", "1clement", "en", "fathers:anf01", "Second chapter text here.", CanonicalRef(None, 2), "2"),
            TextPassage(3, "en:3", "1clement", "en", "fathers:anf01", "Third chapter exact match.", CanonicalRef(None, 3), "3"),
            TextPassage(4, "en:4", "1clement", "en", "fathers:anf01", "Fourth chapter merged from two Greek chunks.", CanonicalRef(None, 4), "4"),
        ]
        orig = [
            TextPassage(1, "gr:1", "1clement", "grc", "fathers:orig-greek-cc-by-sa", "Πρῶτον κεφάλαιον. Δεύτερον κεφάλαιον.", CanonicalRef(None, 1, 1, 2, 8), "1.1–2.8"),
            TextPassage(2, "gr:2", "1clement", "grc", "fathers:orig-greek-cc-by-sa", "Τρίτον κεφάλαιον.", CanonicalRef(None, 3, 1, 3, 4), "3.1–3.4"),
            TextPassage(3, "gr:3", "1clement", "grc", "fathers:orig-greek-cc-by-sa", "Τέταρτον α.", CanonicalRef(None, 4, 1, 4, 3), "4.1–4.3"),
            TextPassage(4, "gr:4", "1clement", "grc", "fathers:orig-greek-cc-by-sa", "Τέταρτον β.", CanonicalRef(None, 4, 4, 4, 6), "4.4–4.6"),
        ]
        aligned, stats = align_work_passages(en, orig, work_label="1 Clem")
        self.assertEqual(len(aligned), 4)
        self.assertEqual(stats["section_pct"], 100.0)
        self.assertEqual(aligned[0].relation, "subspan")
        self.assertEqual(aligned[1].relation, "subspan")
        self.assertEqual(aligned[0].orig_text, "Πρῶτον κεφάλαιον.")
        self.assertEqual(aligned[1].orig_text, "Δεύτερον κεφάλαιον.")
        self.assertEqual(aligned[2].relation, "exact")
        self.assertEqual(aligned[3].relation, "merged")
        self.assertIn("Τέταρτον α.", aligned[3].orig_text)
        self.assertIn("Τέταρτον β.", aligned[3].orig_text)

    def test_split_text_proportionally(self) -> None:
        slices = split_text_proportionally("Alpha one. Beta two. Gamma three.", [1.0, 1.0, 1.0])
        self.assertEqual(slices, ["Alpha one.", "Beta two.", "Gamma three."])


class TestTaggersAndWireFormat(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = _make_mini_original_sqlite(pathlib.Path(self._tmp.name) / "original.sqlite")
        self.index = OriginalLexiconIndex(self.db_path, load_grc_forms=True, load_la_forms=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_six_field_wire_roundtrip(self) -> None:
        toks = [
            TaggedToken("ἐκκλησία", "G1577", "ἐκκλησία", "N-NSF", "church", "ekklēsia", True, 101),
            TaggedToken("θεοῦ,", "G2316", "θεός", "N-GSM", "God", "theou", True, 102),
        ]
        blob = encode_tokens_blob(toks)
        # Verify raw DEFLATE (wbits=-15) matches original.sqlite verse.words codec
        raw = zlib.decompress(blob, -15).decode("utf-8")
        lines = raw.split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(lines[0].split("\t")), 6)
        decoded = decode_tokens_blob(blob)
        self.assertEqual([t.lemma_id for t in decoded], ["G1577", "G2316"])
        self.assertEqual([t.translit for t in decoded], ["ekklēsia", "theou"])

    def test_greek_tagger_and_translit(self) -> None:
        self.assertEqual(translit_greek("θεός"), "theos")
        self.assertEqual(translit_greek("ἄγγελος"), "angelos")
        self.assertEqual(translit_greek("Ῥώμην"), "Rhōmēn")
        self.assertEqual(translit_greek("εὐαγγέλιον"), "euangelion")

        tg = GreekOriginalTagger(self.index)
        toks = tg.tag_passage("Ἡ ἐκκλησία τοῦ θεοῦ δ’ ἀπέστειλεν κἀγὼ λόγον")
        ids = [t.lemma_id for t in toks]
        self.assertEqual(ids[0], "G3588")  # Ἡ
        self.assertEqual(ids[1], "G1577")  # ἐκκλησία
        self.assertEqual(ids[2], "G3588")  # τοῦ
        self.assertEqual(ids[3], "G2316")  # θεοῦ
        self.assertEqual(ids[4], "G1161")  # δ’ (elision -> δέ)
        self.assertEqual(ids[5], "G649")   # ἀπέστειλεν
        self.assertEqual(ids[6], "G1473")  # κἀγὼ (crasis -> ἐγώ)
        self.assertEqual(ids[7], "G3056")  # λόγον (declension -> λόγος)
        stats = summarize_tagging([toks])
        self.assertEqual(stats["linked_sqlite_pct"], 100.0)

    def test_latin_offline_tagger(self) -> None:
        tg = LatinOriginalTagger(self.index, latin_sources_dir=None)
        toks = tg.tag_passage("Gloriosam ciuitatem Dei et Domineque")
        self.assertEqual(toks[0].lemma_id, "lemma:1003")  # gloriosus via suffix rule
        self.assertEqual(toks[1].lemma_id, "lemma:1001")  # ciuitatem via vul table (v->u normalized)
        self.assertEqual(toks[2].lemma_id, "lemma:1002")  # Dei
        self.assertEqual(toks[3].lemma_id, "lemma:1006")  # et
        self.assertEqual(toks[4].lemma_id, "lemma:1005")  # Domineque via -que enclitic stripping
        self.assertTrue(toks[4].morph.endswith("+Q"))

    def test_syriac_tagger_bridge(self) -> None:
        tg = SyriacOriginalTagger(self.index)
        toks = tg.tag_passage("ܐܲܒ݂ܵܐ ܐܲܠܵܗܵܐ")
        self.assertEqual(len(toks), 2)
        self.assertEqual(toks[0].lemma_id, "XS00004")
        self.assertEqual(toks[1].lemma_id, "XS00005")
        self.assertTrue(toks[0].morph.startswith("S-"))
        self.assertTrue(bool(toks[0].translit))


class TestWordAlignAndAdditiveSQLite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = pathlib.Path(self._tmp.name)
        self.orig_db = _make_mini_original_sqlite(self.tmp_dir / "original.sqlite")
        self.index = OriginalLexiconIndex(self.orig_db, load_grc_forms=True, load_la_forms=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_word_align_and_additive_sqlite(self) -> None:
        en_text = "The Church of God sent the word"
        pair = AlignedPassagePair(
            en=TextPassage(1, "anf01:ii.ii.i-p1", "1clement", "en", "fathers:anf01", en_text, CanonicalRef(None, 1), "1"),
            orig_lang="grc",
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_ref="1.1",
            orig_text="Ἡ ἐκκλησία τοῦ θεοῦ ἀπέστειλεν λόγον",
            canonical_ref="1 Clem 1",
            relation="exact",
            confidence=980,
        )
        tg = GreekOriginalTagger(self.index)
        orig_toks = tg.tag_passage(pair.orig_text)
        rows, stats = align_work_words([pair], [orig_toks], index=self.index)
        self.assertGreaterEqual(stats["en_content_aligned_pct"], 75.0)

        # Check key lexical alignments directly on UTF-16 slices
        aligned_pairs = {(u16_slice(en_text, r[1], r[2]).lower(), r[5]) for r in rows}
        self.assertIn(("church", "G1577"), aligned_pairs)
        self.assertIn(("god", "G2316"), aligned_pairs)
        self.assertIn(("word", "G3056"), aligned_pairs)

        # Embed into a simulated existing item.sqlite (min_app_pack_schema: 1) and verify zero lexicon duplication
        item_db = self.tmp_dir / "item.sqlite"
        con = sqlite3.connect(item_db)
        con.execute("CREATE TABLE passages (id INTEGER PRIMARY KEY, content TEXT NOT NULL)")
        con.execute("INSERT INTO passages VALUES (1, ?)", (en_text,))
        con.commit()
        con.close()

        counts = write_interlinear_sqlite(item_db, [pair], [orig_toks], rows, validate=True)
        self.assertEqual(counts["passage_section_align"], 1)
        self.assertEqual(counts["passage_orig_tokens"], 1)
        self.assertGreater(counts["passage_word_align"], 0)

        con = sqlite3.connect(item_db)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # Zero lexicon duplication!
        self.assertNotIn("lexicon", tables)
        self.assertNotIn("study_article", tables)
        # Original passages untouched
        self.assertEqual(con.execute("SELECT content FROM passages WHERE id=1").fetchone()[0], en_text)
        # 6-field blob decodes cleanly
        blob = con.execute("SELECT tokens FROM passage_orig_tokens WHERE passage_id=1 AND orig_lang='grc'").fetchone()[0]
        self.assertEqual(len(decode_tokens_blob(blob)), len(orig_toks))
        con.close()

    def test_utf16_surrogate_validation_catches_bad_spans(self) -> None:
        # Emoji '✝️' / non-BMP '𐀀' uses 2 UTF-16 code units!
        txt = "𐀀 God"
        # '𐀀' is u16 [0..2), space is [2..3), 'God' is [3..6)
        self.assertEqual(u16_slice(txt, 3, 6), "God")
        validate_patristic_word_align({1: txt}, {(1, "grc"): 1}, [(1, 3, 6, "grc", 0, "G2316", "content", 900)])
        # Mid-surrogate offset 1 must fail!
        with self.assertRaises(ValueError):
            validate_patristic_word_align({1: txt}, {(1, "grc"): 1}, [(1, 1, 6, "grc", 0, "G2316", "content", 900)])
        # Out-of-bounds orig_pos must fail!
        with self.assertRaises(ValueError):
            validate_patristic_word_align({1: txt}, {(1, "grc"): 1}, [(1, 3, 6, "grc", 2, "G2316", "content", 900)])


if __name__ == "__main__":
    unittest.main()
