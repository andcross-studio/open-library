"""A rebuilt zip is taken when its text and its licence are the pinned ones, and refused otherwise."""

import hashlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch  # noqa: E402

TEXT = {"02-GEN.usfm": b"in principio", "03-EXO.usfm": b"haec sunt nomina"}


def made(d: str, files: dict[str, bytes]) -> Path:
    p = Path(d) / "x.zip"
    with zipfile.ZipFile(p, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return p


class Rebuilt(unittest.TestCase):
    def setUp(self):
        whole = b"".join(n.encode() + b"\0" + TEXT[n] + b"\0" for n in sorted(TEXT))
        self.source = {"sha256": "0" * 64, "text": {"ending": ".usfm", "sha256": hashlib.sha256(whole).hexdigest(), "licencePage": "copr.htm", "says": "Public Domain"}}

    def taken(self, files, source=None):
        with tempfile.TemporaryDirectory() as d:
            return fetch.pinned(made(d, files), source or self.source)

    def test_the_same_text_in_another_zip(self):
        self.assertTrue(self.taken({"copr.htm": b"8 Dec: Public Domain", "new.css": b"x", **dict(reversed(TEXT.items()))}))

    def test_other_text_or_licence_is_refused(self):
        page = {"copr.htm": b"Public Domain"}
        self.assertFalse(self.taken({**page, **TEXT, "02-GEN.usfm": b"in principi"}))
        self.assertFalse(self.taken({**page, **TEXT, "04-LEV.usfm": b"vocavit"}))
        self.assertFalse(self.taken({**page, "02-GEN.usfm": TEXT["02-GEN.usfm"]}))
        self.assertFalse(self.taken({"copr.htm": b"All rights reserved", **TEXT}))
        self.assertFalse(self.taken(TEXT))

    def test_a_source_without_a_text_pin_is_held_to_its_own_hash(self):
        self.assertFalse(self.taken({"copr.htm": b"Public Domain", **TEXT}, {"sha256": "0" * 64}))


if __name__ == "__main__":
    unittest.main()
