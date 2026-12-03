#!/usr/bin/env python3
"""pipelines/crossrefs: de-duplication against OpenBible, the record shapes, stable ids, the aggregates, OpenBible read as the
pack reads it. The last test runs the producer on the pinned inputs when they have been fetched (else it is skipped).
Python 3.9, stdlib only. Temp files go under $TMPDIR.

  python3 -I pipelines/crossrefs/test_crossrefs_points.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crossrefs_points as C  # noqa: E402

GEN_1_1, GEN_1_2, GEN_1_3, GEN_1_5 = 1001001, 1001002, 1001003, 1001005
JOHN_1_1, JOHN_1_3, JOHN_1_4 = 43001001, 43001003, 43001004
MATT_2_15, HOS_11_1 = 40002015, 28011001


class SplitTest(unittest.TestCase):
    def test_same_range_contained_and_partial(self):
        ob = {(GEN_1_1, JOHN_1_1, JOHN_1_3): 12, (MATT_2_15, HOS_11_1, HOS_11_1): 86, (GEN_1_2, GEN_1_5, GEN_1_5): -3}
        tsk = {
            (MATT_2_15, HOS_11_1, HOS_11_1),  # the same range: OpenBible has it
            (GEN_1_1, JOHN_1_1, JOHN_1_1),  # inside OpenBible's John 1:1-3 from the same verse
            (GEN_1_1, JOHN_1_3, JOHN_1_4),  # reaches past it: new verses, kept
            (GEN_1_3, JOHN_1_1, JOHN_1_1),  # another verse's range does not cover it
            (GEN_1_2, GEN_1_5, GEN_1_5),  # the same as a down-voted OpenBible link: still OpenBible's
        }
        same, within = C.split_tsk(tsk, ob)
        self.assertEqual(same, {(MATT_2_15, HOS_11_1, HOS_11_1), (GEN_1_2, GEN_1_5, GEN_1_5)})
        self.assertEqual(within[(GEN_1_1, JOHN_1_1, JOHN_1_1)], [12])
        added = {k for k, v in within.items() if not v}
        self.assertEqual(added, {(GEN_1_1, JOHN_1_3, JOHN_1_4), (GEN_1_3, JOHN_1_1, JOHN_1_1)})


class PointsTest(unittest.TestCase):
    def test_tsk_record_shape_and_stable_id(self):
        pts = C.tsk_points({(GEN_1_1, JOHN_1_3, JOHN_1_4), (GEN_1_1, JOHN_1_1, JOHN_1_1), (GEN_1_3, JOHN_1_1, JOHN_1_1)})
        by_key = {p["payload"]["key"]: p for p in pts}
        p = by_key["crossref:tsk:Gen.1.1"]
        self.assertEqual(p["payload"], {
            "record": "crossref", "key": "crossref:tsk:Gen.1.1", "from_vk": GEN_1_1,
            "refs": [[JOHN_1_1, JOHN_1_1, 0, 1], [JOHN_1_3, JOHN_1_4, 0, 1]], "source": "tsk", "kind": "reference",
        })
        ns = uuid.uuid5(uuid.NAMESPACE_URL, "https://andcross.studio/content/crossrefs")
        self.assertEqual(p["id"], str(uuid.uuid5(ns, "crossref:tsk:Gen.1.1")))
        self.assertEqual(sorted(by_key), ["crossref:tsk:Gen.1.1", "crossref:tsk:Gen.1.3"])

    def test_aggregates_count_each_link_once_per_level(self):
        ob = {(GEN_1_1, JOHN_1_1, JOHN_1_3): 12, (GEN_1_2, GEN_1_5, GEN_1_5): -3, (MATT_2_15, HOS_11_1, HOS_11_1): 86}
        added = {(GEN_1_3, JOHN_1_4, JOHN_1_4)}
        pts = {p["payload"]["key"]: p["payload"] for p in C.aggregate_points(C.aggregate(ob, added))}
        gen = pts["crossref_aggregate:book:Gen"]
        self.assertEqual(gen["columns"], ["to", "links", "votes_sum", "openbible", "tsk"])
        self.assertEqual(gen["rows"], [["Gen", 1, -3, 1, 0], ["John", 2, 12, 1, 1]])  # canon order
        self.assertEqual((gen["links"], gen["votes_sum"], gen["sources"]), (3, 9, {"openbible": 2, "tsk": 1}))
        self.assertEqual(pts["crossref_aggregate:chapter:Matt.2"]["rows"], [["Hos.11", 1, 86, 1, 0]])
        self.assertEqual(pts["crossref_aggregate:chapter:Gen.1"]["level"], "chapter")
        self.assertEqual(len(pts), 4)  # Gen, Matt books; Gen.1, Matt.2 chapters

    def test_directions(self):
        self.assertEqual(C.by_direction([(MATT_2_15, HOS_11_1, HOS_11_1), (GEN_1_1, JOHN_1_1, JOHN_1_1), (GEN_1_1, GEN_1_2, GEN_1_2)]),
                         {"NT→OT": 1, "OT→OT": 1, "NT→NT": 0, "OT→NT": 1})


class OpenBibleReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crossrefs-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_reads_as_the_pack_does(self):
        path = Path(self.tmp) / "ob.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("cross_references.txt", "\n".join([
                "From Verse\tTo Verse\tVotes\t#www.openbible.info CC-BY 2026-01-01",
                "Gen.1.1\tJohn.1.1-John.1.3\t12",
                "Gen.1.1\tJohn.1.1-John.1.3\t15",  # a repeated pair keeps its highest votes
                "3John.1.15\tJohn.10.3\t2",  # not a KJV verse, but the pack keeps it
                "Gen.1.1-Gen.1.2\tJohn.1.1\t4",  # a From range: the pack skips it
                "Nope.1.1\tJohn.1.1\t1",
            ]) + "\n")
        rows, skipped = C.read_openbible(path)
        self.assertEqual(rows, {(GEN_1_1, JOHN_1_1, JOHN_1_3): 15, (64001015, 43010003, 43010003): 2})
        self.assertEqual(skipped, 2)


RAW = Path(os.environ.get("XR_RAW", str(C.XR / ".data" / "raw")))


@unittest.skipUnless((RAW / C.TSK_FILE).exists() and (RAW / C.OPENBIBLE_FILE).exists(), "pinned inputs not fetched (pipelines/crossrefs/intra_biblical/fetch.py)")
class PinnedInputsTest(unittest.TestCase):
    def test_counts_on_the_pinned_inputs(self):
        points, r = C.produce(RAW)
        self.assertEqual((r["tsk"]["raw"], r["tsk"]["parsed"], r["tsk"]["unreadable"]), (383086, 381859, 1227))
        self.assertEqual(r["openbible"]["links"], 344799)  # = crossrefs:openbible in the pack
        self.assertEqual(r["overlap"]["same_range"] + r["overlap"]["within_an_openbible_range"] + r["tsk_added"]["links"], r["tsk"]["links"])
        self.assertEqual(r["aggregate"]["book"]["links"], r["openbible"]["links"] + r["tsk_added"]["links"])
        self.assertEqual(r["aggregate"]["chapter"]["links"], r["aggregate"]["book"]["links"])
        self.assertEqual([p["id"] for p in points], sorted(p["id"] for p in points))
        luke = next(s for s in r["samples"] if s["verse"] == "Luke.23.46")
        self.assertIn("Matt.27.46-Matt.27.49", luke["tsk_inside_openbible_ranges"])


if __name__ == "__main__":
    unittest.main()
