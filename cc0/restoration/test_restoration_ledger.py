#!/usr/bin/env python3
"""Unit tests for the Classic Car Restoration Ledger (`restoration_ledger.py`).

Covers all 28 canonical op types, validation edge cases, exact-match text
application with zero silent misses, `listed` upstream transparency, `house`
rule summarization, `andcross-book/1` export, Markdown Corrections page
rendering, and CLI subcommands.

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import restoration_ledger as rl


def _all_28_valid_ops() -> list[dict]:
    """Return one valid sample dict for every one of the 28 canonical ops."""
    return [
        {
            "op": "text",
            "id": "v.i-p14",
            "wrong": "Dr. T. Smith (I709)",
            "right": "Dr. T. Smith (1709)",
            "why": "OCR: capital I for 1",
            "note": "the transcription read a capital I for the figure 1",
            "source": "1885 print",
            "page": 46,
        },
        {
            "op": "listed",
            "id": "ii.vi.xviii-p1",
            "was": "Book IV",
            "now": "Book VI",
            "words": "in Book VI",
            "note": "corrected upstream from the 1850 page scan",
            "source": "1850 scan",
            "page": "210",
        },
        {
            "op": "osis",
            "id": "ii.ii.iv-p8.1",
            "osis": "1Sam.18.8",
            "at": "ii.ii.iv-p7.2",
            "was": "1Kgs.18.8",
            "printed": "1 Kings xviii. 8",
            "note": "“1 Kings” is 1 Samuel by the Greek Bible’s count",
        },
        {
            "op": "not-scripture",
            "id": "viii.iv.lxii-p2.1",
            "at": "viii.iv.lxii-p1.2",
            "was": "Rev.1.23",
            "printed": "Ap. i. 23",
            "note": "“Ap.” is Justin’s First Apology, not the Apocalypse",
        },
        {
            "op": "note",
            "id": "ii.vi.xviii-p2",
            "after": "reign.”",
            "note_id": "ii.vi.xviii-p2.ed1",
            "markup": "[Irenæus, <i>Against Heresies</i> 5.30.3.]",
            "note": "this edition’s note naming the quotation’s source",
            "group": "scripture",
        },
        {
            "op": "retitle",
            "id": "iv.i-h1",
            "was": "Book VI.",
            "title": "The Refutation of All Heresies, Book VI",
            "note": "restored full work title from the printed running head",
        },
        {
            "op": "voice",
            "id": "x.i.i-p2",
            "opens": "Eusebius here adds",
            "who": "eusebius",
            "why": "Eusebius framing Papias fragment",
            "note": "Eusebius’s framing words set in reporter voice without brackets",
        },
        {
            "op": "merge",
            "ids": ["ii.i-p1", "ii.i-p2"],
            "into": "ii.i-p1",
            "sep": " ",
            "as": "verse",
            "why": "split across page break",
        },
        {
            "op": "retype",
            "id": "ii.i-p3",
            "block_type": "heading",
            "level": 3,
            "why": "printed as chapter heading",
        },
        {"op": "drop", "id": "ii.i-p99", "carry": True, "why": "duplicate running head"},
        {"op": "drop-div", "id": "xi.index", "why": "generated index div"},
        {"op": "rule", "id": "ii.i-p4", "why": "printer ornament rule"},
        {"op": "lift", "id": "ii.i-p5", "why": "mis-nested paragraph"},
        {"op": "front", "id": "i.i-p1", "why": "preface belongs to front matter"},
        {"op": "promote-div", "id": "iii.ii", "why": "work heading nested under intro"},
        {"op": "move", "id": "ii.i-p6", "after": "ii.i-p1", "why": "restore printed order"},
        {
            "op": "author",
            "id": "vii",
            "was": "ANONYMOUS FRAGMENTS",
            "author": "Papias of Hierapolis",
            "why": "part heading omits author name",
        },
        {
            "op": "lineate",
            "id": "ii.ii.xv-p1",
            "quote": "Ps.78.36-Ps.78.37",
            "why": "four-line poetic quotation",
            "lines": [
                [1, "“They loved Him with their mouth,"],
                [2, "and lied to Him with their tongue;"],
            ],
        },
        {
            "op": "list",
            "id": "viii.i-p15",
            "why": "numbered enumeration of works",
            "items": [
                ["1.", "An Address to the Greeks;"],
                ["2.", "A Hortatory Address to the Greeks;"],
                ["3.", "On the Sole Government of God;"],
            ],
        },
        {
            "op": "keep-untagged",
            "id": "ii.ii-p9",
            "printed": "as Moses saith",
            "note": "general allusion kept untagged as printed",
        },
        {
            "op": "keep-markup",
            "id": "ii.ii-p10",
            "printed": "Hist. * * Church",
            "note": "asterisks printed on the 1885 page",
        },
        {
            "op": "keep-greek",
            "id": "ii.ii-p11",
            "printed": "κύριος",
            "note": "kept exactly as printed in the source",
        },
        {
            "op": "keep-unreferenced",
            "id": "ii.ii-p12",
            "quote": "Blessed are the meek",
            "why": "passing rhetorical echo per written rule",
        },
        {
            "op": "keep-prose",
            "id": "ii.ii-p13",
            "quote": "Ps.23.1",
            "why": "Septuagint wording kept run in as prose",
        },
        {
            "op": "anchor",
            "id": "ii.ii-p1",
            "s1": "Martyrs",
            "s2": "constancy of",
            "before": "ancient examples",
            "page": "6",
        },
        {"op": "class", "id": "ii.ii-p1", "class": "Attribution"},
        {"op": "unresolved", "id": "ii.ii-p20", "why": "consult 1867 Edinburgh witness"},
        {"op": "normalize", "id": "*", "form": "NFC", "house": "unicode-nfc", "note": "Unicode normalised to NFC."},
    ]


class TestRestorationLedger(unittest.TestCase):
    def test_all_28_canonical_ops_count_and_validation(self) -> None:
        self.assertEqual(len(rl.CANONICAL_OPS), 28)
        ops = _all_28_valid_ops()
        self.assertEqual({o["op"] for o in ops}, set(rl.CANONICAL_OPS))
        jsonl = "# comment line\n\n" + "\n".join(json.dumps(o) for o in ops) + "\n"
        entries = rl.parse_ledger_text(jsonl, source_file="sample.corrections.jsonl")
        self.assertEqual(len(entries), 28)
        self.assertEqual([e.op for e in entries], [o["op"] for o in ops])

    def test_normalize_is_applied_where_it_stands_and_names_the_blocks_it_changed(self) -> None:
        ops = [
            {"op": "normalize", "id": "*", "form": "NFC", "house": "unicode-nfc"},
            {"op": "text", "id": "a", "wrong": "\u1f71", "right": "x"},
        ]
        with self.assertRaises(rl.MissedTargetError):   # U+1F71 is U+03AC once composed
            rl.apply_text_ops({"a": "\u1f71"}, rl.parse_ledger_text("\n".join(map(json.dumps, ops))))
        ops[1]["wrong"] = "\u03ac"
        entries = rl.parse_ledger_text("\n".join(map(json.dumps, ops)))
        self.assertEqual(rl.apply_text_ops({"a": "\u1f71", "b": "e\u0301"}, entries)[0], {"a": "x", "b": "\u00e9"})
        book = rl.export_andcross_book("v", [{"id": "a", "markup": "\u1f71"}, {"id": "c", "markup": "plain"}], entries)
        self.assertEqual([r["house_rules"] for r in book["records"]], [["unicode-nfc"], []])

    def test_validation_rejects_invalid_ops_and_constraints(self) -> None:
        bad_cases = [
            {"op": "made-up", "id": "a"},
            {"op": "normalize", "id": "*", "form": "nfc", "house": "unicode-nfc"},
            {"op": "normalize", "id": "*", "form": "NFC"},
            {"op": "text", "id": "a", "wrong": "", "right": "x"},
            {"op": "text", "id": "a", "wrong": "x", "right": "y", "group": "invalid"},
            {"op": "text", "id": "a", "wrong": "x", "right": "y", "shows": ["only-one"]},
            {"op": "text", "id": "a", "wrong": "x", "right": "y", "added": "yes"},
            {"op": "author", "id": "vii.ii", "was": "X", "author": "Y", "why": "dot disallowed"},
            {
                "op": "note",
                "id": "p1",
                "after": "end.",
                "note_id": "p2.ed1",
                "markup": "[Note.]",
            },
            {
                "op": "note",
                "id": "p1",
                "after": "end.",
                "note_id": "p1.ed1",
                "markup": "Missing brackets",
            },
            {"op": "merge", "ids": ["only-one"]},
            {"op": "merge", "ids": ["a", "b"], "as": "table"},
            {"op": "merge", "ids": ["a", "b"], "into": "c"},
            {"op": "retype", "id": "a", "block_type": "heading", "level": True},
            {"op": "voice", "id": "a", "opens": "[Bracketed", "who": "eusebius", "why": "bad"},
            {"op": "lineate", "id": "a", "quote": "Ps.1.1", "why": "w", "lines": [[1, "one"]]},
            {
                "op": "lineate",
                "id": "a",
                "quote": "Ps.1.1",
                "why": "w",
                "lines": [[4, "bad level"], [1, "ok"]],
            },
            {
                "op": "list",
                "id": "a",
                "why": "too short",
                "items": [["1.", "a"], ["2.", "b"]],
            },
            {"op": "listed", "id": "a", "now": "fixed", "note": ""},
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad):
                with self.assertRaises(rl.LedgerValidationError):
                    rl.validate_op(bad)

    def test_duplicate_state_constraints(self) -> None:
        dup_author = "\n".join(
            [
                json.dumps({"op": "author", "id": "vii", "was": "A", "author": "B", "why": "w"}),
                json.dumps({"op": "author", "id": "vii", "was": "A", "author": "C", "why": "w"}),
            ]
        )
        with self.assertRaises(rl.LedgerValidationError):
            rl.parse_ledger_text(dup_author)

        dup_retitle = "\n".join(
            [
                json.dumps({"op": "retitle", "id": "h1", "was": "Old", "title": "New", "note": "n"}),
                json.dumps({"op": "retitle", "id": "h1", "was": "Old", "title": "New2", "note": "n"}),
            ]
        )
        with self.assertRaises(rl.LedgerValidationError):
            rl.parse_ledger_text(dup_retitle)

        dup_note = "\n".join(
            [
                json.dumps({"op": "note", "id": "p1", "after": "x", "note_id": "p1.ed1", "markup": "[A]"}),
                json.dumps({"op": "note", "id": "p1", "after": "y", "note_id": "p1.ed1", "markup": "[B]"}),
            ]
        )
        with self.assertRaises(rl.LedgerValidationError):
            rl.parse_ledger_text(dup_note)

        dup_voice = "\n".join(
            [
                json.dumps({"op": "voice", "id": "p1", "opens": "He says", "who": "eu", "why": "w"}),
                json.dumps({"op": "voice", "id": "p1", "opens": "He says", "who": "eu", "why": "w"}),
            ]
        )
        with self.assertRaises(rl.LedgerValidationError):
            rl.parse_ledger_text(dup_voice)

    def test_exact_match_text_applier_and_missed_target_errors(self) -> None:
        blocks = {
            "p1": "Dr. T. Smith (I709) wrote reference will he made elsewhere.",
            "p2": "Unchanged paragraph.",
        }
        ledger = "\n".join(
            [
                json.dumps(
                    {
                        "op": "text",
                        "id": "p1",
                        "wrong": "(I709)",
                        "right": "(1709)",
                        "note": "OCR I -> 1",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p1",
                        "wrong": "will he made",
                        "right": "will be made",
                        "note": "OCR he -> be",
                    }
                ),
            ]
        )
        entries = rl.parse_ledger_text(ledger, source_file="vol.corrections.jsonl")
        updated, applied = rl.apply_text_ops(blocks, entries)
        # Input dict untouched
        self.assertIn("(I709)", blocks["p1"])
        self.assertEqual(
            updated["p1"], "Dr. T. Smith (1709) wrote reference will be made elsewhere."
        )
        self.assertEqual(updated["p2"], "Unchanged paragraph.")
        self.assertEqual(len(applied["p1"]), 2)

        # Missing block id fails loudly
        bad_block = rl.parse_ledger_text(
            json.dumps({"op": "text", "id": "missing", "wrong": "a", "right": "b"})
        )
        with self.assertRaises(rl.MissedTargetError) as ctx1:
            rl.apply_text_ops(blocks, bad_block)
        self.assertIn("missing", str(ctx1.exception))

        # Missing wrong substring fails loudly (zero silent misses)
        bad_target = rl.parse_ledger_text(
            json.dumps({"op": "text", "id": "p1", "wrong": "NOT PRESENT", "right": "x"})
        )
        with self.assertRaises(rl.MissedTargetError) as ctx2:
            rl.apply_text_ops(blocks, bad_target)
        self.assertIn("NOT PRESENT", str(ctx2.exception))

    def test_listed_upstream_transparency(self) -> None:
        rec = rl.build_listed_op(
            "ii.vi.xviii-p1",
            was="Book IV",
            now="Book VI",
            note="summary number repaired upstream from 1850 page",
            words="Book VI",
            source="1850 scan",
            page=210,
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "eusebius.corrections.jsonl"
            rl.append_listed_op(p, rec)
            entries = rl.load_ledger(p)

        self.assertEqual(len(entries), 1)
        # `listed` must NOT fail or mutate blocks during apply_text_ops
        updated, _ = rl.apply_text_ops({"ii.vi.xviii-p1": "In Book VI he writes."}, entries)
        self.assertEqual(updated["ii.vi.xviii-p1"], "In Book VI he writes.")

        fixes = rl.extract_fixes(entries)
        self.assertEqual(len(fixes), 1)
        self.assertEqual(fixes[0].was, "Book IV")
        self.assertEqual(fixes[0].now, "Book VI")
        self.assertEqual(fixes[0].group, "text")

    def test_house_rule_aggregation_excludes_from_row_by_row_table(self) -> None:
        ledger = "\n".join(
            [
                json.dumps(
                    {
                        "op": "text",
                        "id": "p1",
                        "wrong": "<grc>ομολογουμενοι</grc>",
                        "right": "<grc>ὁμολογούμενοι</grc>",
                        "house": "greek-accents",
                        "note": "accents supplied",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p2",
                        "wrong": "<grc>νοθοι</grc>",
                        "right": "<grc>νόθοι</grc>",
                        "house": "greek-accents",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p3",
                        "wrong": "PART I.",
                        "right": "Part I",
                        "rule": "data.part-name",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p4",
                        "wrong": "fiar colour",
                        "right": "fair colour",
                        "note": "transposed letters",
                    }
                ),
            ]
        )
        entries = rl.parse_ledger_text(ledger)
        house = rl.aggregate_house_rules(entries)
        self.assertIn("greek-accents", house)
        self.assertEqual(house["greek-accents"].count, 2)
        self.assertEqual(house["greek-accents"].block_ids, ["p1", "p2"])
        self.assertIn("part-name", house)
        self.assertEqual(house["part-name"].count, 1)

        # Only the non-house OCR fix appears in row-by-row fixes
        fixes = rl.extract_fixes(entries)
        self.assertEqual(len(fixes), 1)
        self.assertEqual(fixes[0].point, "p4")
        self.assertEqual(fixes[0].was, "fiar")
        self.assertEqual(fixes[0].now, "fair")

    def test_andcross_book_export_shape_and_hashes(self) -> None:
        blocks = [
            {"id": "p1", "type": "paragraph", "markup": "Dr. Smith (I709) and <grc>νοθοι</grc>."},
            {"id": "p2", "type": "paragraph", "markup": "Duplicate header line."},
            {"id": "p3", "type": "paragraph", "markup": "Quoted saying at end."},
        ]
        ledger = "\n".join(
            [
                json.dumps(
                    {
                        "op": "text",
                        "id": "p1",
                        "wrong": "(I709)",
                        "right": "(1709)",
                        "why": "OCR I for 1",
                        "note": "capital I read for 1",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p1",
                        "wrong": "<grc>νοθοι</grc>",
                        "right": "<grc>νόθοι</grc>",
                        "house": "greek-accents",
                    }
                ),
                json.dumps({"op": "anchor", "id": "p1", "s1": "Chronology"}),
                json.dumps({"op": "class", "id": "p1", "class": "Body"}),
                json.dumps({"op": "drop", "id": "p2", "why": "running head"}),
                json.dumps(
                    {
                        "op": "note",
                        "id": "p3",
                        "after": "end.",
                        "note_id": "p3.ed1",
                        "markup": "[Irenæus, <i>Haer.</i> 5.30.3.]",
                        "note": "source note added",
                    }
                ),
            ]
        )
        entries = rl.parse_ledger_text(ledger)
        exported = rl.export_andcross_book("anf01", blocks, entries)

        self.assertEqual(exported["contract"], "andcross-book/1")
        self.assertEqual(exported["volume"], "anf01")
        self.assertEqual(exported["counts"]["records"], 4)  # 3 blocks + 1 added note
        self.assertEqual(exported["counts"]["dropped"], 1)
        self.assertEqual(exported["house_rules"]["greek-accents"]["count"], 1)

        rec_p1, rec_p2, rec_p3, rec_note = exported["records"]
        self.assertEqual(rec_p1["id"], "anf01:p1")
        self.assertEqual(rec_p1["text"], "Dr. Smith (1709) and νόθοι.")
        self.assertEqual(rec_p1["original"]["text"], "Dr. Smith (I709) and νοθοι.")
        self.assertEqual(rec_p1["house_rules"], ["greek-accents"])
        self.assertEqual(rec_p1["ops_omitted"], {"anchor": 1, "class": 1})
        self.assertEqual(len(rec_p1["changes"]), 1)
        self.assertEqual(rec_p1["changes"][0]["n"], 1)
        self.assertEqual(len(rec_p1["h_corrected"]), 64)
        self.assertEqual(len(rec_p1["h"]), 64)
        self.assertNotEqual(rec_p1["h_corrected"], rec_p1["h"])

        # Tombstone keeps original intact, clears text/markup
        self.assertIsNotNone(rec_p2["dropped"])
        self.assertEqual(rec_p2["text"], "")
        self.assertEqual(rec_p2["original"]["text"], "Duplicate header line.")

        # Added editorial note has original: None and follows its calling block
        self.assertEqual(rec_p3["id"], "anf01:p3")
        self.assertEqual(rec_note["id"], "anf01:p3.ed1")
        self.assertIsNone(rec_note["original"])
        self.assertEqual(rec_note["note"]["anchor"], "anf01:p3")

        # Deterministic hashing on repeated export
        exported_again = rl.export_andcross_book("anf01", blocks, entries)
        self.assertEqual(exported, exported_again)

    def test_markdown_rendering_all_four_groups_and_note(self) -> None:
        note_md = """<!--
Editor instructions: comments should never render.
-->

We restore each historical print like a classic car.

Every visible repair appears below.
"""
        ledger = "\n".join(
            [
                json.dumps(
                    {
                        "op": "text",
                        "id": "p1",
                        "wrong": "will he made",
                        "right": "will be made",
                        "note": "OCR misread ‘be’ as ‘he’",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p2",
                        "wrong": "<grc>μαθητης</grc>",
                        "right": "<grc>μαθητής</grc>",
                        "note": "restored missing Greek accent",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p2",
                        "wrong": "<grc>νοθοι</grc>",
                        "right": "<grc>νόθοι</grc>",
                        "house": "greek-accents",
                    }
                ),
                json.dumps(
                    {
                        "op": "osis",
                        "id": "r1",
                        "at": "p3.1",
                        "osis": "John.17.3",
                        "was": "John.17.31",
                        "printed": "John xvii. 31",
                        "note": "chapter 17 has 26 verses; quote is v. 3",
                    }
                ),
                json.dumps(
                    {
                        "op": "not-scripture",
                        "id": "r2",
                        "at": "p4.1",
                        "was": "Rev.1.23",
                        "printed": "Ap. i. 23",
                        "note": "refers to Justin’s First Apology",
                    }
                ),
                json.dumps(
                    {
                        "op": "note",
                        "id": "p5",
                        "after": "Amen.”",
                        "note_id": "p5.ed1",
                        "markup": "[Martyrdom of Polycarp 14.]",
                        "note": "added source note",
                    }
                ),
                json.dumps(
                    {
                        "op": "text",
                        "id": "p6",
                        "wrong": " (<ref osis=\"Phil.4.3\">Phil. iv. 3</ref>)",
                        "right": "<mref osis=\"Phil.4.3\"/>",
                        "shows": ["(Phil. iv. 3) in the text", "Phil 4:3 in the margin"],
                        "note": "moved to margin",
                    }
                ),
            ]
        )
        entries = rl.parse_ledger_text(ledger)
        num_fix = rl.Fix(
            n=0,
            group="numbering",
            point="ch.4",
            was="Chapter V (1885)",
            now="Chapter IV (standard)",
            note="realigned to critical chapter numbering",
            src="sections",
            place="Against Heresies IV",
        )
        md = rl.render_corrections_markdown(
            "ANF Vol. I",
            entries,
            corrections_note=note_md,
            numbering_fixes=[num_fix],
            places={"p1": "Ignatius Intro", "p2": "Diognetus Intro"},
        )
        self.assertNotIn("comments should never render", md)
        self.assertIn("We restore each historical print like a classic car.", md)
        self.assertIn("## House Modernisations", md)
        self.assertIn("`greek-accents`", md)
        self.assertIn("## Text", md)
        self.assertIn("## Original Languages", md)
        self.assertIn("## Scripture", md)
        self.assertIn("## Numbering", md)
        self.assertIn("*no note*", md)
        self.assertIn("*(added)*", md)
        self.assertIn("*not Scripture*", md)
        self.assertIn("Phil 4:3 in the margin", md)

    def test_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ledger_p = root / "sample.corrections.jsonl"
            blocks_map_p = root / "blocks_map.json"
            blocks_list_p = root / "blocks_list.json"
            note_p = root / "corrections-note.md"
            out_apply = root / "applied.json"
            out_export = root / "export.json"
            out_md = root / "corrections.md"

            ledger_p.write_text(
                json.dumps(
                    {
                        "op": "text",
                        "id": "b1",
                        "wrong": "Ihe text",
                        "right": "The text",
                        "note": "OCR I -> T",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            blocks_map_p.write_text(json.dumps({"b1": "Ihe text here."}), encoding="utf-8")
            blocks_list_p.write_text(
                json.dumps([{"id": "b1", "type": "paragraph", "markup": "Ihe text here."}]),
                encoding="utf-8",
            )
            note_p.write_text("<!-- hidden -->\n\nIntro paragraph.\n", encoding="utf-8")

            self.assertEqual(rl.main(["validate", str(ledger_p)]), 0)
            self.assertEqual(
                rl.main(["apply", "--ledger", str(ledger_p), "--blocks", str(blocks_map_p), "--out", str(out_apply)]),
                0,
            )
            self.assertEqual(json.loads(out_apply.read_text(encoding="utf-8"))["b1"], "The text here.")
            self.assertEqual(
                rl.main(
                    [
                        "export",
                        "--volume",
                        "demo",
                        "--ledger",
                        str(ledger_p),
                        "--blocks",
                        str(blocks_list_p),
                        "--out",
                        str(out_export),
                    ]
                ),
                0,
            )
            self.assertEqual(json.loads(out_export.read_text(encoding="utf-8"))["contract"], "andcross-book/1")
            self.assertEqual(
                rl.main(
                    [
                        "render",
                        "--title",
                        "Demo",
                        "--ledger",
                        str(ledger_p),
                        "--note",
                        str(note_p),
                        "--out",
                        str(out_md),
                    ]
                ),
                0,
            )
            self.assertIn("Intro paragraph.", out_md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
