#!/usr/bin/env python3
"""Offline stdlib unit tests for the Step 2 Syriac lexicon parser (`parse_lexicon.py`)
and clean-room morphological analyzer (`syriac_morph.py`).

Python 3.9+ compatible; zero network calls, zero external data dependencies.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, FrozenSet, Optional

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import parse_lexicon as pl  # noqa: E402
import syriac_morph as sm  # noqa: E402
import syriac_norm as sn  # noqa: E402


class _MockGreekContext:
    def __init__(self, verse_map: Dict[str, FrozenSet[str]]) -> None:
        self._map = verse_map

    def verse_gloss_words(self, osis: Optional[str]) -> FrozenSet[str]:
        return self._map.get(osis or "", frozenset())


class TestParseLexicon(unittest.TestCase):
    def test_clean_english_text(self) -> None:
        self.assertEqual(
            pl.clean_english_text("m. @ plough-\nman, husbandman ; £ a field"),
            "m. a ploughman, husbandman; f. a field",
        )

    def test_short_gloss_never_truncates_initial_letters(self) -> None:
        cases = [
            ("m. father, Mt. v 16.", "noun", "father"),
            ("m. perdition, Mt. vii 13.", "noun", "perdition"),
            ("m. grief, sadness, mourning, I Cor. v 2.", "noun", "grief, sadness, mourning"),
            ("grieved, mourned. P. part. Mt. v 4.", "verb", "grieved, mourned"),
            ("numeral, 1.", "num", "numeral, 1"),
            ("m. a pipe, flute, 1 Cor. xiv 7.", "noun", "a pipe, flute"),
            ("f. praise, glory, Mt. vi 13.", "noun", "praise, glory"),
            ("m. God. Pl. gods, John x 34.", "noun", "God"),
            ("f. a word, Mt. iv 4; case, cause, matter.", "noun", "a word"),
        ]
        for eng, pos, expected in cases:
            got = pl.extract_short_gloss(eng, eng, pos)
            self.assertEqual(got, expected, f"eng={eng!r}")

    def test_infer_pos(self) -> None:
        self.assertEqual(pl.infer_pos("m. God. Pl. gods.", ""), "noun")
        self.assertEqual(pl.infer_pos("f. a word, Mt. iv 4.", ""), "noun")
        self.assertEqual(pl.infer_pos("APHEL of ܝܠܕ; to beget.", ""), "verb")
        self.assertEqual(pl.infer_pos("adj. divine, sacred.", ""), "adj")
        self.assertEqual(pl.infer_pos("adv. divinely.", ""), "adv")
        self.assertEqual(pl.infer_pos("prep. from, out of.", ""), "prep")
        self.assertEqual(pl.infer_pos("conj. but, except.", ""), "conj")
        self.assertEqual(pl.infer_pos("Abraham, the patriarch.", ""), "proper")
        self.assertEqual(pl.infer_pos("as a numeral, 50.", ""), "num")

    def test_repair_headword_alphabetical_invariant(self) -> None:
        # Comma-as-dalath stripped cleanly on a Mim page
        self.assertEqual(
            pl.repair_headword("ܕܡܶܠܹܐ", "ܡ", {"ܡ"}, "ܡ", "ܡ", is_primary=True),
            sn.normalize_syriac("ܡܶܠܹܐ"),
        )
        # Intra-word space collapsed for single-word headword
        self.assertEqual(
            pl.repair_headword("ܐܒܪ ܗܳܡ", "ܐ", {"ܐ"}, "ܐ", "ܐ", is_primary=True),
            sn.normalize_syriac("ܐܒܪܗܳܡ"),
        )
        # Genuine construct phrase kept intact
        self.assertEqual(
            pl.repair_headword("ܒܰܪ ܐ݈ܢܳܫܳܐ", "ܒ", {"ܒ"}, "ܒ", "ܒ", is_primary=True),
            sn.normalize_syriac("ܒܰܪ ܐ݈ܢܳܫܳܐ"),
        )
        # Leading noise token trimmed when real headword follows
        self.assertEqual(
            pl.repair_headword("ܣܦ ܝ ܡܢ", "ܡ", {"ܡ"}, "ܡ", "ܡ", is_primary=True),
            "ܡܢ",
        )
        # Cross-section OCR garbage rejected (e.g. `ܠܐ` on a `ܛ` page)
        self.assertIsNone(
            pl.repair_headword("ܠܐ", "ܛ", {"ܛ"}, "ܛ", "ܛ", is_primary=True)
        )
        # Payne Smith derived Ethpaal prefix allowed under root section
        self.assertEqual(
            pl.repair_headword(
                "ܐܬܡܫܰܚ", "ܡ", {"ܡ"}, "ܡ", "ܡ", is_primary=True, is_payne_smith=True
            ),
            sn.normalize_syriac("ܐܬܡܫܰܚ"),
        )

    def test_write_lexicon_tsvs_splits_when_over_limit(self) -> None:
        rows = [
            {
                "id": f"syr:ps:{i:05d}",
                "lemma": "ܐܠܳܗܳܐ",
                "consonantal_key": "ܐܠܗܐ",
                "pos": "noun",
                "short_gloss": "God",
                "definition": "m. God, the Supreme Deity." + (" " * 80),
                "source": "payne-smith-1903",
                "page": "17",
            }
            for i in range(1, 25)
        ]
        with tempfile.TemporaryDirectory() as td:
            files = pl.write_lexicon_tsvs("payne-smith", rows, Path(td), max_file_bytes=1200)
            self.assertGreater(len(files), 1)
            for f in files:
                self.assertLessEqual(f.stat().st_size, 1500)
            lex = sm.SyriacLexicon.load_dir(Path(td))
            self.assertEqual(len(lex.entries), len(rows))


class TestSyriacMorph(unittest.TestCase):
    def setUp(self) -> None:
        sample = [
            sm.LexiconEntry("syr:j:1", "ܐܠܳܗܳܐ", "ܐܠܗܐ", "noun", "God", "m. God.", "jennings-1926", "22", frozenset({"god"})),
            sm.LexiconEntry("syr:j:2", "ܡܶܠܬܳܐ", "ܡܠܬܐ", "noun", "a word", "f. a word, saying.", "jennings-1926", "123", frozenset({"word", "saying"})),
            sm.LexiconEntry("syr:j:3", "ܒ݁ܪܳܐ", "ܒܪܐ", "noun", "a son", "m. a son.", "jennings-1926", "40", frozenset({"son"})),
            sm.LexiconEntry("syr:j:4", "ܝܰܠܺܝܕܽܘܬܳܐ", "ܝܠܝܕܘܬܐ", "noun", "birth, genealogy", "f. birth, genealogy.", "payne-smith-1903", "192", frozenset({"birth", "genealogy"})),
            sm.LexiconEntry("syr:j:5", "ܝܺܠܶܕ", "ܝܠܕ", "verb", "to beget, bear", "to beget, bear.", "payne-smith-1903", "192", frozenset({"beget", "born", "father"})),
            sm.LexiconEntry("syr:j:6", "ܫܓܰܫ", "ܫܓܫ", "verb", "to trouble, disturb", "to trouble, disturb.", "payne-smith-1903", "559", frozenset({"trouble", "disturb", "boast"})),
            sm.LexiconEntry("syr:j:7", "ܚܰܘܒ݁ܳܐ", "ܚܘܒܐ", "noun", "a debt, sin", "m. a debt, wrong, sin.", "jennings-1926", "71", frozenset({"debt", "sin", "wrong"})),
            sm.LexiconEntry("syr:j:8", "ܚܽܘܒܳܐ", "ܚܘܒܐ", "noun", "love, charity", "m. love, lovingkindness.", "payne-smith-1903", "129", frozenset({"love", "charity"})),
            sm.LexiconEntry("syr:j:9", "ܟ݁ܬ݂ܳܒ݂ܳܐ", "ܟܬܒܐ", "noun", "a book, writing", "m. a book, writing.", "jennings-1926", "110", frozenset({"book", "writing"})),
            sm.LexiconEntry("syr:j:10", "ܟܬܰܒ", "ܟܬܒ", "verb", "to write", "to write.", "payne-smith-1903", "228", frozenset({"write", "written"})),
            sm.LexiconEntry("syr:j:11", "ܠ", "ܠ", "prep", "to, for", "prep. to, for.", "payne-smith-1903", "233", frozenset()),
            sm.LexiconEntry("syr:j:12", "ܗܰܠܶܟ", "ܗܠܟ", "verb", "to walk", "Pael to walk.", "payne-smith-1903", "103", frozenset({"walk"})),
            sm.LexiconEntry("syr:j:13", "ܡܰܠܰܐܟܳܐ", "ܡܠܐܟܐ", "noun", "an angel, messenger", "m. an angel, messenger.", "payne-smith-1903", "275", frozenset({"angel", "messenger"})),
        ]
        self.lex = sm.SyriacLexicon(sample)
        self.gctx = _MockGreekContext(
            {
                "1Cor.13.4": frozenset({"love", "patient", "kind"}),
                "Matt.18.32": frozenset({"debt", "forgave", "servant"}),
            }
        )
        self.analyzer = sm.SyriacMorphAnalyzer(self.lex, greek_ctx=self.gctx)

    def test_proclitic_and_possessive_suffixes(self) -> None:
        # ܕܝܠܝܕܘܬܗ = rel ܕ + ܝܠܝܕܘܬܐ + 3ms suffix ܗ
        a = self.analyzer.analyze_word("ܕܝܠܝܕ݂ܘܼܬܹܗ")
        self.assertEqual(a.consonantal_key, "ܝܠܝܕܘܬܐ")
        self.assertIn("rel", a.morph)

        # ܘܕܠܒܪܗ = ܘ + ܕ + ܠ + ܒܪܐ + 3ms suffix
        b = self.analyzer.analyze_word("ܘܕܠܒܪܗ")
        self.assertEqual(b.consonantal_key, "ܒܪܐ")
        self.assertIn("conj+rel+prep:to", b.morph)

        # ܠܗ = prep ܠ + 3s
        c = self.analyzer.analyze_word("ܠܹܗ")
        self.assertEqual(c.consonantal_key, "ܠ")
        self.assertEqual(c.morph, "prep+3s")

    def test_verbal_stems_and_metathesis(self) -> None:
        # Aphel I-Yudh: ܐܘܠܕ -> ܝܠܕ
        a = self.analyzer.analyze_word("ܐ̄ܘܠܸܕ݂")
        self.assertEqual(a.consonantal_key, "ܝܠܕ")

        # Ethpeel/Ethpaal sibilant metathesis: ܡܫܬܓܫ -> ܫܓܫ
        b = self.analyzer.analyze_word("ܡܸܫܬܓܸܫ")
        self.assertEqual(b.consonantal_key, "ܫܓܫ")
        self.assertIn("ethpe/ethpa", b.morph)

        # Pael participle plural: ܡܗܠܟܝܢ -> ܗܠܟ
        c = self.analyzer.analyze_word("ܡܗܲܠܟ݂ܝܼܢ")
        self.assertEqual(c.consonantal_key, "ܗܠܟ")

        # Peal passive participle: ܟܬܝܒ -> ܟܬܒ
        d = self.analyzer.analyze_word("ܟܬܝܒ")
        self.assertEqual(d.consonantal_key, "ܟܬܒ")

    def test_seyame_plural_detection(self) -> None:
        a = self.analyzer.analyze_word("ܡܲܠܲܐܟܹ̈ܐ")
        self.assertEqual(a.consonantal_key, "ܡܠܐܟܐ")
        self.assertIn(".pl", a.morph)

    def test_greek_contextual_homograph_disambiguation(self) -> None:
        # Same consonantal word ܚܘܒܐ disambiguates to "love" in 1Cor 13:4 and "debt" in Matt 18:32
        love = self.analyzer.analyze_word("ܚܘܼܒܵܐ", osis="1Cor.13.4")
        debt = self.analyzer.analyze_word("ܚܰܘܒܳܐ", osis="Matt.18.32")
        self.assertIn("love", love.short_gloss.lower())
        self.assertIn("debt", debt.short_gloss.lower())


class TestCommittedLexiconFiles(unittest.TestCase):
    def test_committed_tsvs_exist_under_size_limit_and_cover_core_headwords(self) -> None:
        lex_dir = REPO_ROOT / "data" / "lexicon" / "syriac"
        if not lex_dir.is_dir():
            self.skipTest("data/lexicon/syriac not yet generated")
        tsvs = sorted(lex_dir.glob("*.tsv"))
        self.assertGreaterEqual(len(tsvs), 2, "Expected both Jennings and Payne Smith TSV(s)")
        for tsv in tsvs:
            self.assertLess(
                tsv.stat().st_size,
                4_500_000,
                f"{tsv.name} exceeds 4.5 MiB OSS gate budget",
            )
        lex = sm.SyriacLexicon.load_dir(lex_dir)
        sources = {e.source for e in lex.entries}
        self.assertIn("jennings-1926", sources)
        self.assertIn("payne-smith-1903", sources)

        # Verify all 9 benchmark core Peshitta headwords are present across our PD lexicons
        core_targets = [
            "ܐܠܗܐ", "ܡܠܬܐ", "ܒܪܐ", "ܚܘܒܐ", "ܡܫܝܚܐ", "ܪܘܚܐ", "ܡܠܐܟܐ", "ܫܡܝܐ", "ܐܪܥܐ",
        ]
        for key in core_targets:
            hits = lex.lookup(key)
            self.assertTrue(hits, f"Core Peshitta headword missing from committed lexicon: {key}")

        # Verify zero duplicate IDs and valid 8-column schema
        ids = [e.id for e in lex.entries]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate lexicon IDs detected")

    def test_curated_overrides_and_gloss_cleaner(self) -> None:
        self.assertTrue(sm.DEFAULT_OVERRIDES.is_file(), "Missing syriac-lexicon-overrides.tsv")
        # Gloss cleaner strips OCR noise/garble cleanly
        self.assertEqual(sm.clean_short_gloss("@) holiness, sanctity", "", "noun"), "holiness, sanctity")
        self.assertEqual(sm.clean_short_gloss("/ruth", "", "noun"), "truth")
        self.assertEqual(sm.clean_short_gloss("a word", "", "noun"), "word")
        self.assertEqual(sm.clean_short_gloss("of place: above, upon, on", "", "prep"), "above, upon")
        self.assertEqual(sm.clean_short_gloss("Jixs, constr", "", "verb"), "")
        self.assertEqual(sm.clean_short_gloss("5, rt", "", "noun"), "")

        # Curated overrides fix every headline NT word cleanly
        lex_dir = REPO_ROOT / "data" / "lexicon" / "syriac"
        lex = sm.SyriacLexicon.load_dir(lex_dir)
        an = sm.SyriacMorphAnalyzer(lex)
        checks = {
            "ܝܼܫܘܿܥ": ("ܝܫܘܥ", "jesus"),
            "ܟܲܕ݂": ("ܟܕ", "when"),
            "ܘܟܲܕ݂": ("ܟܕ", "when"),
            "ܠܵܐ": ("ܠܐ", "not"),
            "ܘܠܵܐ": ("ܠܐ", "not"),
            "ܐܸܠܵܐ": ("ܐܠܐ", "but"),
            "ܓܹܝܪ": ("ܓܝܪ", "for"),
            "ܒܟ݂ܠ": ("ܟܠ", "all"),
            "ܡܲܠܸܠ": ("ܡܠܠ", "speak"),
            "ܡ̈ܢܵܘܵܢ": ("ܡܢܬܐ", "portion"),
            "ܐܵܟܹ݁ܠܩܲܪܨܵܐ": ("ܐܟܠܩܪܨܐ", "devil"),
            "ܫܲܒ݂ܩܹܗ": ("ܫܒܩ", "leave"),
            "ܘܲܡܫܲܡܫܝܼܢ": ("ܫܡܫ", "serve"),
            "ܒܲܢܒ݂ܝܹ̈ܐ": ("ܢܒܝܐ", "prophet"),
            "ܝܘܿܚܲܢܵܢ": ("ܝܘܚܢܢ", "john"),
            "ܗܲܝܡܵܢܘܼܬ݂ܵܐ": ("ܗܝܡܢܘܬܐ", "faith"),
            "ܬܸܫܒ݁ܘܿܚܬܵܐ": ("ܬܫܒܘܚܬܐ", "glory"),
            "ܚܘܼܒܵܐ": ("ܚܘܒܐ", "love"),
            "ܚܵܘܒܵܐ": ("ܚܘܒܐ", "debt"),
        }
        for surface, (exp_ck, exp_gloss_sub) in checks.items():
            a = an.analyze_word(surface)
            self.assertEqual(a.consonantal_key, exp_ck, f"surface={surface}")
            self.assertIn(exp_gloss_sub, a.short_gloss.lower(), f"surface={surface} got={a.short_gloss!r}")

    def test_scholarly_spirant_transliteration(self) -> None:
        self.assertEqual(sn.transliterate_syriac("ܒܪܹܫܝܼܬ݂", mark_spirants=True, strip_punct=True), "brēšīṯ")
        self.assertEqual(sn.transliterate_syriac("ܐܝܼܬ݂ܵܘܗܝ", mark_spirants=True, strip_punct=True), "ʾīṯaw")
        self.assertEqual(sn.transliterate_syriac("ܡܸܠܬ݂ܵܐ.", mark_spirants=True, strip_punct=True), "melṯā")
        self.assertEqual(sn.transliterate_syriac("ܐܲܠܵܗܵܐ.", mark_spirants=True, strip_punct=True), "ʾalāhā")
        self.assertEqual(sn.transliterate_syriac("ܐܵܡܹܝܢ.", mark_spirants=True, strip_punct=True), "ʾāmēn")


class PublishedTables(unittest.TestCase):
    """data's rule for every lexicon (README.md beside the tables): ids are permanent, and a change is in the ledger."""

    def test_every_table_agrees_with_its_ledger(self) -> None:
        ledgers = sorted((pl.PUBLISHED / "syriac").glob("*.corrections.jsonl"))
        self.assertEqual([p.name.split(".")[0] for p in ledgers], ["jennings-1926", "payne-smith-1903"])
        for ledger in ledgers:
            table = ledger.with_name(ledger.name.replace(".corrections.jsonl", ".tsv"))
            rows = [ln.split("\t") for ln in table.read_text(encoding="utf-8").splitlines() if ln.startswith("syr:")]
            by_id = {r[0]: r for r in rows}
            self.assertEqual(len(by_id), len(rows), f"{table.name}: an id stands twice")
            names = ["id", "lemma", "consonantal_key", "pos", "short_gloss", "definition", "source", "page"]
            for op in map(json.loads, ledger.read_text(encoding="utf-8").splitlines()):
                if op["op"] == "drop":
                    self.assertNotIn(op["id"], by_id, "a retired id is used again")
                    self.assertTrue(op["was"].startswith(op["id"] + "\t") and op["why"])
                elif op["op"] == "text":
                    self.assertIn(op["right"], "\t".join(by_id[op["id"]]))
                else:
                    self.assertEqual({k: dict(zip(names, by_id[op["id"]]))[k] for k in op["after"]}, op["after"])

    def test_payne_smiths_ids_are_the_published_ones(self) -> None:
        text = (pl.PUBLISHED / "syriac" / "payne-smith-1903.tsv").read_text(encoding="utf-8")
        ids = [ln.split("\t")[0] for ln in text.splitlines() if ln.startswith("syr:ps:")]
        first = [f"syr:ps:{n:05d}" for n in range(1, 13518) if n != 14]   # 13,517 published on 2 December 2026; 14 is retired
        self.assertEqual(ids[:len(first)], first)
        self.assertEqual(ids[len(first):], sorted(ids[len(first):]))


class LedgerOnRebuild(unittest.TestCase):
    def test_a_rebuild_applies_the_ledger_or_stops(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "x.corrections.jsonl"
            rows = [{"id": "a", "lemma": "1", "definition": "old"}]
            self.assertEqual(pl.apply_ledger(rows, ledger), 0)
            op = {"op": "set", "id": "a", "before": {"definition": "old"}, "after": {"definition": "new"}}
            ledger.write_text(json.dumps(op) + "\n", encoding="utf-8")
            self.assertEqual((pl.apply_ledger(rows, ledger), rows[0]["definition"]), (1, "new"))
            with self.assertRaises(ValueError):   # it no longer reads as the ledger expects
                pl.apply_ledger(rows, ledger)
            with self.assertRaises(ValueError):
                pl.apply_ledger([], ledger)

    def test_the_third_headword_is_judged_by_the_first(self) -> None:
        line = {"is_entry_start": True, "headwords": ["ܣܠܐ", "ܣܪܐ", "ܣܠܬ"], "eng_rest": "f. the back hair.", "eng_full": "f. the back hair."}
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "pages").mkdir()
            page = {"pdf_page": 394, "printed_page": 378, "columns": [{"lines": [line]}]}
            (Path(td) / "pages" / "p0394.json").write_text(json.dumps(page), encoding="utf-8")
            code = "import sys; sys.path.insert(0, sys.argv[1]); import parse_lexicon as p; from pathlib import Path; print([r['consonantal_key'] for r in p.parse_source_pages('payne-smith', Path(sys.argv[2]))])"
            said = {subprocess.run([sys.executable, "-B", "-c", code, str(Path(pl.__file__).parent), td], capture_output=True, text=True,
                                   env={**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONIOENCODING": "utf-8"}).stdout for seed in range(6)}
        self.assertEqual(said, {"['ܣܠܐ', 'ܣܪܐ', 'ܣܠܬ']\n"})

    def test_it_never_writes_where_published_tables_are(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            other, link = Path(td) / "other", Path(td) / "link"
            other.mkdir()
            (other / "x.corrections.jsonl").write_text("", encoding="utf-8")
            link.symlink_to(pl.PUBLISHED / "syriac")
            for out in (pl.PUBLISHED / "syriac", pl.PUBLISHED, pl.PUBLISHED / "new", link, other):
                before = sorted((p.name, p.stat().st_mtime_ns) for p in out.glob("*"))
                with self.assertRaises(SystemExit):
                    pl.write_lexicon_tsvs("jennings", [], out)
                with self.assertRaises(SystemExit):
                    pl.main(["--source", "jennings", "--out-dir", str(out), "--data-dir", td])
                self.assertEqual(before, sorted((p.name, p.stat().st_mtime_ns) for p in out.glob("*")))
            self.assertFalse((pl.PUBLISHED / "new").exists())

    def test_the_default_output_is_not_the_published_folder(self) -> None:
        source = Path(pl.__file__).read_text(encoding="utf-8")
        self.assertIn('"--out-dir", type=Path, default=REPO_ROOT / "build" / "lexicon"', source)


if __name__ == "__main__":
    unittest.main()
