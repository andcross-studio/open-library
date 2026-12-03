#!/usr/bin/env python3
"""Unit tests for the Fathers' citations from the books' exports (citations.py; stdlib only).

    python3 -I scripts/test_citations.py
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import citations as ct  # noqa: E402

BOOKS = {"Gen": 1, "Ps": 19, "John": 43, "Rom": 45}
WORK = {"key": "anf01:ii.ii", "div": "ii.ii", "kind": "work", "title": "The First Epistle of Clement", "running": "1 Clement",
        "author": {"name": "Clement of Rome"}}


def para(ccel, c, text, work=WORK, seq=10):
    return {"id": f"anf01:{ccel}", "volume": "anf01", "ccel_id": ccel, "seq": seq, "type": "paragraph", "work": work,
            "div_path": ["ii", "ii.ii", "ii.ii.v"], "text": text, "c": c}


def note(ccel, text, refs, **flags):
    return {"id": f"anf01:{ccel}", "volume": "anf01", "ccel_id": ccel, "seq": 99, "type": "note", "text": text,
            "c": [text], "note": {"n": 1, "anchor": "anf01:x", **flags}, "refs": refs}


HEAD = {"id": "anf01:ii.ii.v-p0.1", "volume": "anf01", "ccel_id": "ii.ii.v-p0.1", "seq": 1, "type": "heading",
        "role": "chapter", "work": WORK, "div_path": ["ii", "ii.ii", "ii.ii.v"], "text": "Chapter V.",
        "c": ["Chapter V."], "division": {"title": "Chapter V.—No less evils.", "label": "Chapter V"}}


class VerseKeys(unittest.TestCase):
    def test_forms(self):
        k = lambda o: ct.verse_keys(o, BOOKS)
        self.assertEqual(k("John.1.1"), [(43001001, 43001001)])
        self.assertEqual(k("Ps.23"), [(19023000, 19023999)])                 # a whole chapter
        self.assertEqual(k("Gen.1.1-Gen.2.3"), [(1001001, 1002003)])
        self.assertEqual(k("John.1.1 Rom.3.23"), [(43001001, 43001001), (45003023, 45003023)])
        self.assertEqual(k("Wis.8.21"), [])                                  # a book the pack doesn't know
        self.assertEqual(k("Gen.1.1-John.1.1"), [])                          # across books


class FromExport(unittest.TestCase):
    def build(self, records):
        return ct.from_export(records, {"status": "draft"}, BOOKS)

    def test_margin_note_and_inline_references_and_their_tiers(self):
        text = "In the beginning. As it is written. The Word."
        c = ["In the beginning.", {"t": "mref", "osis": ["Gen.1.1"], "house": "Gen 1:1", "cf": False},
             " As it is written.", {"t": "fn", "id": "ii.ii.v-p1.1"},
             " The Word.", {"t": "mref", "osis": ["John.1.1"], "house": "John 1:1", "cf": True}]
        recs = [HEAD, para("ii.ii.v-p1", c, text), note("ii.ii.v-p1.1", "Comp. Rom. iii. 23.",
                                                         [{"osis": "Rom.3.23", "start": 6, "end": 18}])]
        passages, cites = self.build(recs)
        self.assertEqual(len(passages), 1)
        p = passages[0]
        self.assertEqual((p["id"], p["work_key"], p["locator"], p["author"], p["work"], p["place"], p["status"]),
                         ("anf01:ii.ii.v-p1", "anf01:ii.ii", "ii.ii.v", "Clement of Rome", "1 Clement", "Chapter V", "draft"))
        self.assertEqual(p["text"], text)
        self.assertEqual([(x["osis"], x["label"], x["at"], x["tier"], x["origin"]) for x in cites], [
            ("Gen.1.1", "Gen 1:1", 17, "quote", "margin"),
            ("Rom.3.23", "Rom. iii. 23", 35, "quote", "note"),       # at the note's call, its label as the note prints it
            ("John.1.1", "John 1:1", 45, "allusion", "margin"),      # cf: the second tier
        ])

    def test_what_the_books_lead_rules_out(self):
        call = lambda nid: ["Words.", {"t": "fn", "id": nid}]
        remark = note("r.1", "Ps. xxiii. 1.", [{"osis": "Ps.23.1", "start": 0, "end": 12}], remark=True)
        editorial = note("e.1", "Ps. xxiii. 1.", [{"osis": "Ps.23.1", "start": 0, "end": 12}], editorial=True)
        recs = [para("r", call("r.1"), "Words."), remark,
                para("e", call("e.1"), "Words."), editorial,   # note.editorial is ignored (set on every note today)
                para("x", ["W.", {"t": "mref", "osis": ["Ps.23.1"], "house": "Ps 23:1"}], "W.",
                     work={**WORK, "key": "anf01:ix.v", "kind": "editorial"}),
                para("i", ["W.", {"t": "mref", "osis": ["Ps.23.1"], "house": "Ps 23:1"}], "W.",
                     work={**WORK, "key": "anf01:ii.i", "kind": "introduction"})]
        passages, cites = self.build(recs)
        self.assertEqual([p["ccel_id"] for p in passages], ["e"])
        self.assertEqual([x["origin"] for x in cites], ["note"])

    def test_a_dropped_paragraph_and_one_with_no_reference_give_nothing(self):
        recs = [para("d", ["W.", {"t": "mref", "osis": ["Gen.1.1"]}], "", ) | {"dropped": {"op": "drop"}},
                para("n", ["Nothing cited."], "Nothing cited.")]
        self.assertEqual(self.build(recs), ([], []))


if __name__ == "__main__":
    unittest.main()
