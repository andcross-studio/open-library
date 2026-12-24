#!/usr/bin/env python3
"""Offline unit tests for `ocr_mosul.py` (Python 3.9+ stdlib only).

Run:
    python3 -I -m unittest discover -s pipelines/syriac-peshitta -p 'test_*.py' -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ocr_mosul as om  # noqa: E402


class TestOcrMosulHelpers(unittest.TestCase):
    def test_parse_page_list_and_sharding(self) -> None:
        cfg = om.VOLUMES["vol3"]
        self.assertEqual(om.parse_page_list(cfg, 13, 16, None), [13, 14, 15, 16])
        self.assertEqual(om.parse_page_list(cfg, None, None, "13,17,438-440"), [13, 17, 438, 439, 440])
        shards = om.shard_pages([13, 14, 15, 16, 17], 2)
        self.assertEqual(shards, [[13, 15, 17], [14, 16]])

    def test_atomic_checkpoint_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = om.checkpoint_path(Path(td), 17)
            self.assertFalse(om.is_valid_checkpoint(p))
            om.atomic_write_json(p, {"pdf_page": 17, "lines": [{"x": 1, "y": 2, "w": 3, "h": 4, "col": "right", "text": "ܐ"}]})
            self.assertTrue(om.is_valid_checkpoint(p))
            p.write_text("{broken json", encoding="utf-8")
            self.assertFalse(om.is_valid_checkpoint(p))

    def test_extract_ordered_alto_boxes(self) -> None:
        alto = """<?xml version="1.0" encoding="UTF-8"?>
        <alto xmlns="http://www.loc.gov/standards/alto/ns-v4#">
          <Layout><Page ID="p1" WIDTH="1000" HEIGHT="1500">
            <PrintSpace><TextBlock ID="b1">
              <TextLine HPOS="100" VPOS="250" WIDTH="350" HEIGHT="40"><String CONTENT="LEFT_1"/></TextLine>
              <TextLine HPOS="550" VPOS="250" WIDTH="350" HEIGHT="40"><String CONTENT="RIGHT_1"/></TextLine>
              <TextLine HPOS="550" VPOS="350" WIDTH="350" HEIGHT="40"><String CONTENT="RIGHT_2"/></TextLine>
              <TextLine HPOS="100" VPOS="350" WIDTH="350" HEIGHT="40"><String CONTENT="LEFT_2"/></TextLine>
            </TextBlock></PrintSpace>
          </Page></Layout>
        </alto>"""
        boxes = om.extract_ordered_alto_boxes(alto)
        self.assertEqual([b["text"] for b in boxes], ["RIGHT_1", "RIGHT_2", "LEFT_1", "LEFT_2"])
        self.assertEqual([b["col"] for b in boxes], ["right", "right", "left", "left"])


if __name__ == "__main__":
    unittest.main()
