#!/usr/bin/env python3
"""Tests for fetch.py's pinned fetch, on file:// sources: upstream when it matches the pin, the mirror's copy of
the pin when upstream drifted or is gone, and a refusal when neither has the pinned bytes. The pin never changes.

    python3 -I -m unittest discover -s pipelines/crossrefs/intra_biblical -p 'test_*.py'
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch  # noqa: E402

PINNED, DRIFTED = b"the pinned bytes", b"OpenBible regenerated this zip"
PIN = hashlib.sha256(PINNED).hexdigest()


class FetchPinned(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for d in ("up", "mirror", "raw"):
            (root / d).mkdir()
        self.up, self.mirror, self.raw = root / "up" / "x.zip", root / "mirror", root / "raw"

    def tearDown(self):
        self.tmp.cleanup()

    def fetch(self):
        return fetch.fetch_one("x.zip", self.up.as_uri(), PIN, raw=self.raw, blobs=self.mirror.as_uri())

    def got(self):
        return (self.raw / "x.zip").read_bytes()

    def test_upstream_matching_the_pin_is_used(self):
        self.up.write_bytes(PINNED)
        self.assertEqual(self.fetch(), (True, "fetched x.zip"))
        self.assertEqual(self.got(), PINNED)

    def test_a_file_already_pinned_is_kept(self):
        (self.raw / "x.zip").write_bytes(PINNED)
        self.assertEqual(self.fetch(), (True, "ok      x.zip"))

    def test_drifted_upstream_takes_the_pin_from_the_mirror(self):
        self.up.write_bytes(DRIFTED)
        (self.mirror / PIN).write_bytes(PINNED)
        self.assertEqual(self.fetch(), (True, "fetched x.zip (mirror)"))
        self.assertEqual(self.got(), PINNED)

    def test_missing_upstream_takes_the_pin_from_the_mirror(self):
        (self.mirror / PIN).write_bytes(PINNED)
        self.assertTrue(self.fetch()[0])
        self.assertEqual(self.got(), PINNED)

    def test_a_drifted_file_on_disk_is_replaced_by_the_pin(self):
        (self.raw / "x.zip").write_bytes(DRIFTED)
        self.up.write_bytes(DRIFTED)
        (self.mirror / PIN).write_bytes(PINNED)
        self.assertTrue(self.fetch()[0])
        self.assertEqual(self.got(), PINNED)

    def test_neither_having_the_pin_is_refused_and_writes_nothing(self):
        self.up.write_bytes(DRIFTED)
        self.assertFalse(self.fetch()[0])                                 # no mirror copy
        (self.mirror / PIN).write_bytes(b"a wrong mirror copy")
        ok, why = self.fetch()
        self.assertFalse(ok)
        self.assertIn("re-pin", why)
        self.assertEqual(sorted(p.name for p in self.raw.iterdir()), [])  # no .part or bad bytes left


if __name__ == "__main__":
    unittest.main()
