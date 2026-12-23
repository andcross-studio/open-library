#!/usr/bin/env python3
"""Every ledger here has the shape it is listed with, and which may have an older one is a closed list."""
import json
import tempfile
import unittest
from pathlib import Path

import ledger_shapes as ls

ODES = "data/ocr/december-2026/odes-solomon-harris-1911.corrections.jsonl"


class LedgerShapes(unittest.TestCase):
    def test_every_ledger_in_the_repository_passes(self) -> None:
        self.assertEqual(ls.check(), [])

    def test_the_older_shapes_are_a_closed_list(self) -> None:
        index = json.loads((ls.ROOT / ls.INDEX).read_text(encoding="utf-8"))
        self.assertEqual({p: s for p, s in index["ledgers"].items() if s != "standard"}, ls.CLOSED)
        self.assertEqual(len(ls.CLOSED), 6)
        self.assertEqual(set(index["shapes"]), set(ls.CLOSED.values()))

    def judged(self, change) -> list:
        """The findings on a small copy: the index, one line of each ledger, and `change(root, index)`."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = json.loads((ls.ROOT / ls.INDEX).read_text(encoding="utf-8"))
            for p in index["ledgers"]:
                (root / p).parent.mkdir(parents=True, exist_ok=True)
                with open(ls.ROOT / p, encoding="utf-8") as f:
                    (root / p).write_text(f.readline(), encoding="utf-8")
            (root / ls.INDEX).parent.mkdir(parents=True, exist_ok=True)
            change(root, index)
            (root / ls.INDEX).write_text(json.dumps(index), encoding="utf-8")
            return ls.check(root)

    def test_what_is_refused(self) -> None:
        self.assertEqual(self.judged(lambda root, index: None), [])
        new = "data/new.corrections.jsonl"
        text = '{"op":"text","id":"a","wrong":"b","right":"c"}\n'

        def unlisted(root, index):
            (root / new).write_text(text)

        def fifth(root, index):
            (root / new).write_text(text)
            index["ledgers"][new] = "verses"

        self.assertIn("isn't listed", self.judged(unlisted)[0])
        self.assertIn("isn't listed", self.judged(lambda root, index: (root / "corrections.jsonl").write_text(text))[0])
        self.assertEqual(self.judged(fifth), [f"{ls.INDEX}: {new} is listed as verses and must be standard"])
        self.assertIn("isn't there", self.judged(lambda root, index: (root / ODES).unlink())[0])
        self.assertIn("must be scan-words", self.judged(lambda root, index: index["ledgers"].update({ODES: "standard"}))[0])

        def line(**fields):
            def change(root, index):
                op = {**json.loads((root / ODES).read_text(encoding="utf-8")), **fields}
                (root / ODES).write_text(json.dumps({k: v for k, v in op.items() if v is not None}), encoding="utf-8")
            return self.judged(change)
        name = f"{ODES}: {ODES.rsplit('/', 1)[1]}:1: "
        self.assertEqual(line(op="set"), [name + "unknown op 'set'"])
        self.assertEqual(line(box=None), [name + "op 'text': missing field 'box'"])
        self.assertEqual(line(box=[1, 2, 3]), [name + "op 'text': field 'box' must be box"])
        self.assertEqual(line(pdf_page=True), [name + "op 'text': field 'pdf_page' must be whole"])
        self.assertEqual(line(role=1), [name + "op 'text': field 'role' must be words"])
        self.assertEqual(line(extra=1), [name + "op 'text': unknown field 'extra'"])


if __name__ == "__main__":
    unittest.main()
