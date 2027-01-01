"""Offline checks of the Doré plate table, the release pins and the geometry maths (standard library only; the image
checks run only where NumPy and Pillow are installed)."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import edges  # noqa: E402
import rectify  # noqa: E402  (its image libraries load inside the functions that need them)

HEX = re.compile(r"^[0-9a-f]{64}$")
OSIS = re.compile(r"^[1-4]?[A-Z][A-Za-z]+\.\d+\.\d+$")


def load(name):
    with open(HERE / name, encoding="utf-8") as f:
        return json.load(f)


class PlateTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = load("plates.json")
        cls.rows = cls.doc["plates"]

    def test_count_and_ids(self):
        self.assertEqual(len(self.rows), 243)
        ids = [r["id"] for r in self.rows]
        self.assertEqual(len(set(ids)), 243)
        self.assertEqual([r["n"] for r in self.rows], list(range(1, 244)))
        for r in self.rows:
            self.assertEqual(r["id"], "dore-%03d" % r["n"])

    def test_licence_every_row(self):
        self.assertEqual(self.doc["license"]["edits"], "CC0-1.0")
        for r in self.rows:
            self.assertEqual(r["license"], {"plate": "Public Domain", "edits": "CC0-1.0"}, r["id"])

    def test_sources_pinned(self):
        for r in self.rows:
            s = r["source"]
            self.assertIn(s["kind"], ("commons", "ia-bnf"), r["id"])
            self.assertTrue(s["url"].startswith("https://"), r["id"])
            self.assertRegex(s["sha256"], HEX)
            self.assertGreater(s["bytes"], 0)
            self.assertTrue(s["page"].startswith("https://"), r["id"])
            self.assertTrue(s["bnf"] and s["bnf"]["ark"].startswith("ark:/12148/"), r["id"])

    def test_verses(self):
        for r in self.rows:
            v = r["verses"]
            for k in ("anchor", "start", "end"):
                self.assertRegex(v[k], OSIS, r["id"])
            lo, hi = v["vk"]
            self.assertLessEqual(lo, hi)
            self.assertEqual(v["hk"], [lo * 100, hi * 100])
            self.assertEqual(v["anchor"], v["start"], r["id"])

    def test_geometry_shape(self):
        for r in self.rows:
            g = r["geometry"]
            self.assertIn("override", g)
            if g.get("method") in ("quad", "bbox"):
                self.assertEqual(len(g["corners"]), 4)
                self.assertEqual(len(g["wh"]), 2)
                pads = g["pad"] if isinstance(g["pad"], list) else [g["pad"]] * 4
                self.assertTrue(all(p < 0 for p in pads), "crop rule A cuts inside the border")
                self.assertIn("pass", g["checks"])
                trim = g.get("trim", [0, 0, 0, 0])
                self.assertTrue(len(trim) == 4 and all(0 <= t <= edges.MAX_CUT for t in trim), r["id"])
                for side in g.get("signed_edges", []):
                    self.assertLessEqual(trim[edges.SIDES.index(side)], edges.SIGNED_CUT, "a name stands on this edge")
                pl, pt, pr, pb = rectify.pads4(g["pad"])
                l, t, right, b = trim
                self.assertEqual(g["size"], [g["wh"][0] + pl + pr - l - right, g["wh"][1] + pt + pb - t - b], r["id"])

    def test_files_pinned_when_packed(self):
        for r in self.rows:
            for f in r.get("files", {}).values():
                self.assertRegex(f["sha256"], HEX)
                self.assertGreater(f["bytes"], 0)

    def test_failing_plates_never_packed(self):
        for r in self.rows:
            if r["geometry"].get("checks", {}).get("pass") is False:
                for key in ("processed", "colourized"):
                    self.assertNotIn(key, r.get("files", {}), r["id"])


class ColourRepairs(unittest.TestCase):
    def test_repairs_recorded(self):
        rows = [r for r in load("plates.json")["plates"] if r["colour"].get("repair")]
        self.assertEqual(len(rows), 28)
        for r in rows:
            c, (W, H) = r["colour"], r["geometry"]["size"]
            l, t, right, b = r["geometry"].get("trim") or (0, 0, 0, 0)
            W, H = W + l + right, H + t + b  # the boxes are on the plate the model coloured, before the last cut
            self.assertEqual(c["repair"]["method"], "ground-ab-v1", r["id"])
            self.assertRegex(c["model_pixels_sha256"], HEX)
            self.assertNotEqual(c["model_pixels_sha256"], c["pixels_sha256"], r["id"])
            for x, y, w, h in c["repair"]["boxes"]:
                self.assertTrue(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= W and y + h <= H, r["id"])

    @unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("cv2"), "needs NumPy and OpenCV")
    def test_repair_takes_the_grounds_colour_and_keeps_the_lines(self):
        import cv2
        import numpy as np
        import repair
        lab = np.zeros((400, 1290, 3), np.float32)
        lab[..., 0] = 80
        lab[::4, :, 0] = 35  # the engraving's lines
        lab[..., 2] = 4
        lab[200:212, 500:660, 1:] = (-35, 60)  # the streak
        lab[200:212, 900:1000, 1:] = (-35, 60)  # a green that is meant to be there: no box
        im = (np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), 0, 1) * 255).round().astype(np.uint8)
        out = repair.repair(im, [[500, 200, 160, 12]])
        was, now = (cv2.cvtColor(i.astype(np.float32) / 255, cv2.COLOR_BGR2Lab) for i in (im, out))
        self.assertGreater(float(now[195:217, 480:680, 1].min()), -6)
        self.assertLess(float(now[195:217, 480:680, 2].max()), 12)
        self.assertLess(float(abs(now[190:222, 470:690, 0] - was[190:222, 470:690, 0]).mean()), 2.5)
        self.assertTrue((out[:, 760:] == im[:, 760:]).all() and (out[:150] == im[:150]).all())


class ReleasePins(unittest.TestCase):
    def test_release_json(self):
        p = HERE / "release.json"
        if not p.exists():
            self.skipTest("no release packed yet")
        rel = load("release.json")
        self.assertEqual(rel["repo"], "andcross-studio/open-library")
        for a in rel["assets"].values():
            self.assertRegex(a["sha256"], HEX)
            self.assertTrue(a["name"].endswith((".tar.gz", ".json")))


class GeometryMaths(unittest.TestCase):
    def test_homography_maps_corners(self):
        corners = [(10.0, 20.0), (1010.0, 30.0), (1000.0, 1520.0), (5.0, 1500.0)]
        H = rectify.canonical_h(corners, (1000, 1490))
        for (x, y), want in zip([(0, 0), (1000, 0), (1000, 1490), (0, 1490)], corners):
            got = rectify._apply_h(H, x, y)
            self.assertAlmostEqual(got[0], want[0], places=6)
            self.assertAlmostEqual(got[1], want[1], places=6)

    def test_polyval_highest_power_first(self):
        self.assertAlmostEqual(rectify._polyval([2.0, -3.0, 1.0], 4.0), 2 * 16 - 12 + 1)

    def test_pads_crop_rule_a(self):
        ins, outs = rectify.pads_for((2000, 3000))
        self.assertEqual(ins, -6)
        self.assertEqual(outs, 8)
        self.assertEqual(rectify.pads_for((500, 800))[0], -3)

    def test_pads_per_side(self):
        self.assertEqual(rectify.pads4(-6), (-6, -6, -6, -6))
        self.assertEqual(rectify.pads4([-6, -12, -6, -6]), (-6, -12, -6, -6))

    def test_level_lut(self):
        lut = rectify.level_lut(10, 250)
        self.assertEqual((lut[0], lut[10], lut[250], lut[255]), (0, 0, 255, 255))


@unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("PIL"), "needs NumPy and Pillow")
class ImageChecks(unittest.TestCase):
    def test_residue_pass_and_fail(self):
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(0)
        base = rng.integers(60, 200, (1200, 900)).astype(np.uint8)
        base[::4, :] = 30
        self.assertTrue(rectify.edge_residue(Image.fromarray(base, "L"), 245)["pass"])
        sliver = base.copy()
        sliver[:, -3:] = 250
        r = rectify.edge_residue(Image.fromarray(sliver, "L"), 245)
        self.assertFalse(r["edges"]["right"]["pass"])
        framed = base.copy()
        framed[:2, :] = 5
        self.assertFalse(rectify.edge_residue(Image.fromarray(framed, "L"), 245)["pass"])
        corner = base.copy()
        corner[-110:, -3:] = 235  # a 3 px sliver along the last tenth of one edge only
        r = rectify.edge_residue(Image.fromarray(corner, "L"), 245)
        self.assertFalse(r["pass"])
        self.assertEqual(r["edges"]["right"]["sliver_segments"], [9])
        light = base.copy()
        light[360:480, -200:] = rng.integers(170, 235, (120, 200)).astype(np.uint8)  # light picture at the edge
        light[360:480:4, -200:] = 120  # its hatching runs to the edge
        self.assertTrue(rectify.edge_residue(Image.fromarray(light, "L"), 245)["pass"])
        dark = rng.integers(10, 50, (1200, 900)).astype(np.uint8)  # a dark plate, white strokes reaching the edge
        strokes = dark.copy()
        strokes[-120:, -6:][rng.random((120, 6)) < 0.5] = 240
        self.assertEqual(rectify.edge_residue(Image.fromarray(strokes, "L"), 245)["edges"]["right"]["sliver_segments"], [])
        grey = base.copy()
        grey[:, -14:] = 165  # dore-008's flat grey scan strip, 14 px
        r = rectify.edge_residue(Image.fromarray(grey, "L"), 245)
        self.assertTrue(r["edges"]["right"]["flat"])
        self.assertFalse(r["pass"])
        col = np.stack([base] * 3, -1).copy()
        self.assertTrue(rectify.edge_residue(Image.fromarray(col, "RGB"), 245)["pass"])
        col[:, -14:, 0], col[:, -14:, 1], col[:, -14:, 2] = 230, 140, 40  # dore-008's orange strip, 14 px
        r = rectify.edge_residue(Image.fromarray(col, "RGB"), 245)
        self.assertFalse(r["pass"])

    def test_last_cut_takes_a_pale_line_and_leaves_the_engraving(self):
        import numpy as np
        from PIL import Image
        plate = np.full((900, 700), 70, np.uint8)
        plate[::6] = 200  # the engraving's own white lines, one of them at the very edge
        self.assertEqual(edges.plan([Image.fromarray(plate, "L")]), [0, 0, 0, 0])
        lined = plate.copy()
        lined[:300, :1] = 235  # one line of paper along a third of the left side: too thin for edge_residue
        im = Image.fromarray(lined, "L")
        self.assertEqual(rectify.edge_residue(im, 245)["edges"]["left"]["sliver_segments"], [])
        self.assertEqual(edges.plan([im]), [1, 0, 0, 0])
        self.assertEqual(edges.plan([Image.fromarray(plate, "L"), im]), [1, 0, 0, 0], "either version of the plate")
        lined[:, -4:] = 235
        im = Image.fromarray(lined, "L")
        self.assertEqual(edges.plan([im])[2], 4)
        self.assertEqual(edges.plan([im], ["right"])[2], edges.SIGNED_CUT)
        # a side that fails the other check at its best cut takes the next one; the rest stay
        self.assertEqual(edges.plan([im], (), lambda trim: ["right"] if trim[2] == 4 else []), [1, 0, 5, 0])
        self.assertEqual(len(edges.plan([im], (), lambda trim: ["right"])), 4, "ends when no cut passes")

    def test_trim_is_a_crop(self):
        import numpy as np
        from PIL import Image
        a = (np.arange(50 * 40) % 251).astype(np.uint8).reshape(50, 40)
        out = np.asarray(rectify.trimmed(Image.fromarray(a, "L"), [1, 2, 3, 4]))
        self.assertTrue((out == a[2:46, 1:37]).all())
        self.assertIs(rectify.trimmed(a, [0, 0, 0, 0]), a)

    def test_warp_identity(self):
        import numpy as np
        from PIL import Image
        a = (np.arange(200 * 300) % 251).astype(np.uint8).reshape(200, 300)
        im = Image.fromarray(a, "L")
        out = rectify.warp(im, [(0, 0), (300, 0), (300, 200), (0, 200)], (300, 200), 0)
        self.assertEqual(out.size, (300, 200))
        self.assertLessEqual(int(abs(np.asarray(out).astype(int) - a.astype(int)).max()), 1)


if __name__ == "__main__":
    unittest.main()
