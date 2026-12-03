#!/usr/bin/env python3
"""Unit tests for a note's Scripture references (note_refs.py; stdlib only).

    python3 -I scripts/test_note_refs.py
"""
import pathlib
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import note_refs as nr  # noqa: E402

BOOKS = {"GEN": "Gen", "2CO": "2Cor", "MAT": "Matt", "PSA": "Ps", "JUD": "Jude", "1CH": "1Chr"}


def found(text):
    return [f"{text.encode('utf-16-le')[2 * a:2 * b].decode('utf-16-le')}={o}" for a, b, o in nr.read_printed(text)]


class ReadPrinted(unittest.TestCase):
    """The cases the app's interim ScriptureMentions was tested on: the same links, now made in the pack."""

    def test_reads_the_bibles_and_the_editors_references(self):
        self.assertEqual(found("See Isaiah 40:3."), ["Isaiah 40:3=Isa.40.3"])
        self.assertEqual(found("Ps. xxxiv. 12; comp. 1 Cor. 13:4–7."),
                         ["Ps. xxxiv. 12=Ps.34.12", "1 Cor. 13:4–7=1Cor.13.4-1Cor.13.7"])
        self.assertEqual(found("Cited in Matthew 3:3 and Song of Songs 2:1"), ["Matthew 3:3=Matt.3.3", "Song of Songs 2:1=Song.2.1"])
        self.assertEqual(found("I John 4:8"), ["I John 4:8=1John.4.8"])
        self.assertEqual(found("Gen. i. 26"), ["Gen. i. 26=Gen.1.26"])

    def test_leaves_prose_alone(self):
        self.assertEqual(found("Or which is 3:4 cubits"), [])
        self.assertEqual(found("Hebrew; LXX and Vulgate read"), [])
        self.assertEqual(found("Literally, those who have been athletes."), [])

    def test_offsets_are_utf16(self):
        # an astral character before the reference counts two units
        self.assertEqual(nr.read_printed("\U0001D11E See Isaiah 40:3"), [(7, 18, "Isa.40.3")])


class UsfmTargets(unittest.TestCase):
    def test_forms(self):
        t = lambda s: nr.usfm_target(s, BOOKS)
        self.assertEqual(t("2CO 4:6"), "2Cor.4.6")
        self.assertEqual(t("PSA 22:1-3"), "Ps.22.1-Ps.22.3")
        self.assertEqual(t("GEN 1:1-2:3"), "Gen.1.1-Gen.2.3")
        self.assertEqual(t("GEN 1-2"), "Gen.1-Gen.2")
        self.assertEqual(t("JUD 3-4"), "Jude.1.3-Jude.1.4")
        self.assertIsNone(t("XYZ 1:1"))


class Bsb(unittest.TestCase):
    """The BSB's own tags, and the rest of a list the publisher left untagged."""

    def setUp(self):
        usfm = ("\\id GEN\n\\c 1\n\\v 3 And God said, “Let there be light,”\\f + \\fr 1:3 \\ft Cited in "
                "\\ref 2 Corinthians 4:6|2CO 4:6\\ref*\\f* and there was light.\n"
                "\\v 4 Light.\\f + \\fr 1:4 \\ft Cited in \\ref Matthew 5:43|MAT 5:43\\ref*, Matthew 19:19\\f*\n")
        self.dir = tempfile.TemporaryDirectory()
        path = pathlib.Path(self.dir.name) / "bsb.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("01-GENBSB.usfm", usfm)
        strip = lambda body: body.split("\\ft ", 1)[1].replace("\\ref ", "").split("|")[0] + (
            ", Matthew 19:19" if "19:19" in body else "")
        self.refs = nr.BsbRefs(path, strip, BOOKS)

    def tearDown(self):
        self.dir.cleanup()

    def test_a_tagged_note(self):
        self.assertEqual(self.refs.refs("Cited in 2 Corinthians 4:6"), [(9, 26, "2Cor.4.6", "tag")])

    def test_the_rest_of_a_list_is_read(self):
        self.assertEqual(self.refs.refs("Cited in Matthew 5:43, Matthew 19:19"),
                         [(9, 21, "Matt.5.43", "tag"), (23, 36, "Matt.19.19", "read")])

    def test_another_bibles_identical_note_takes_the_tags(self):
        # the MSB's and BLB's notes are mostly the BSB's, word for word
        self.assertEqual(self.refs.refs("Cited in 2 Corinthians 4:6")[0][2], "2Cor.4.6")


if __name__ == "__main__":
    unittest.main()
