"""QA gates on the built map (skipped when pipelines/latin-vulgate/strongs-align/.data/out has no build) and on the pins.

    nice -n 19 python3 -I pipelines/latin-vulgate/strongs-align/build.py && python3 -I -m unittest discover -s pipelines/latin-vulgate/strongs-align -p 'test_qa.py'
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
import unittest
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
OUT = Path(os.environ.get("STRLAT_OUT", HERE / ".data/out"))
LATLEX_OUT = Path(os.environ.get("LATLEX_OUT", HERE.parent / "latin-lexicon/.data/out"))
STAGES = {"aligned", "aligned-rare", "aligned-rare-gloss", "override"}
# fingerprints: numbers whose rank-1 Lewis & Short entry is beyond doubt
FINGERPRINTS = {"G2316": "ls:deus", "G26": "ls:caritas", "G2532": "ls:et", "G2424": "ls:Iesus", "G4151": "ls:spiritus",
                "G1680": "ls:spes", "G3056": "ls:verbum", "G1722": "ls:in1", "G2962": "ls:dominus",
                "H776": "ls:terra", "H1254": "ls:creo1", "H8064": "ls:caelum2", "H3068": "ls:dominus", "H1697": "ls:verbum"}


def rows(name: str) -> list[dict]:
    with open(OUT / name, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


class Pins(unittest.TestCase):
    def test_no_nc_or_excluded_sources(self):
        for s in json.loads((HERE / "sources.json").read_text())["sources"]:
            lic = s["licence"]
            self.assertNotRegex(lic, r"\bNC\b|NonCommercial|NC-SA", s["id"])
            self.assertNotRegex((s["url"] + s["id"]).lower(), r"proiel|berean", s["id"])
            self.assertRegex(s["sha256"], r"^[0-9a-f]{64}$")

    def test_tbesh_definitions_never_read(self):
        src = (HERE / "build.py").read_text() + (HERE / "bible.py").read_text()
        self.assertIn('read_stepbible_lexicon(tbesh, definitions=False)', src)


@unittest.skipUnless((OUT / "map.tsv").exists(), "no build in .data/out")
class Built(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map, cls.review, cls.none = rows("map.tsv"), rows("review.tsv"), rows("none.tsv")
        cls.manifest = json.loads((OUT / "manifest.json").read_text())

    def test_every_number_exactly_once(self):
        seen: dict[str, str] = {}
        for name, rs in (("map", self.map), ("review", self.review), ("none", self.none)):
            for r in rs:
                if name == "map" and r["rank"] != "1":
                    continue
                self.assertNotIn(r["strongs"], seen, f"{r['strongs']} in {seen.get(r['strongs'])} and {name}")
                seen[r["strongs"]] = name
        prefixes = {k[0] for k in seen}
        expect = set()
        if "G" in prefixes:
            expect |= {f"G{n}" for n in range(1, 5625)}
        if "H" in prefixes:
            expect |= {f"H{n}" for n in range(1, 8675)}
        self.assertEqual(expect - set(seen), set())

    def test_map_rows(self):
        ranks: dict[str, list[int]] = defaultdict(list)
        for r in self.map:
            ranks[r["strongs"]].append(int(r["rank"]))
            self.assertIn(r["stage"], STAGES, r)
            if r["stage"] != "override":
                self.assertNotEqual(r["gloss"], "none", f"{r['strongs']} mapped without a gloss match")
                self.assertTrue(r["examples"] or r["stage"].startswith("aligned-rare"), r)
            self.assertTrue(r["ls"] or r["lila"], r)
        for s, rk in ranks.items():
            self.assertEqual(rk, list(range(1, len(rk) + 1)), s)

    def test_entries_exist_in_the_latin_lexicon(self):
        with open(LATLEX_OUT / "links.tsv", encoding="utf-8") as f:
            known = {r["entry"] for r in csv.DictReader(f, delimiter="\t")}
        for r in self.map:
            for e in [r["ls"], *r["ls_also"].split(), *r["elem"].split()]:
                if e:
                    self.assertIn(e, known, r["strongs"])

    def test_reasons(self):
        for r in self.none:
            self.assertTrue(r["reason"], r)
        for r in self.review:
            self.assertTrue(r["reason"] and r["c1"], r)

    def test_fingerprints(self):
        first = {r["strongs"]: r["ls"] for r in self.map if r["rank"] == "1"}
        for s, ls in FINGERPRINTS.items():
            if s in first or any(r["strongs"] == s for r in self.review + self.none):
                self.assertEqual(first.get(s), ls, s)

    def test_article_and_object_marker_not_mapped(self):
        first = {r["strongs"] for r in self.map}
        self.assertNotIn("G3588", first)
        self.assertNotIn("H853", first)

    def test_manifest_matches_pins(self):
        pins = {s["id"]: s["sha256"] for s in json.loads((HERE / "sources.json").read_text())["sources"]}
        self.assertEqual(self.manifest["inputs"], pins)
        self.assertEqual(self.manifest["outputs"]["map.tsv"]["rows"], len(self.map))


class Overrides(unittest.TestCase):
    def test_overrides_file(self):
        p = HERE / "data/overrides.tsv"
        if not p.exists():
            self.skipTest("no overrides yet")
        with open(p, encoding="utf-8") as f:
            for r in csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"):
                self.assertRegex(r["strongs"], r"^[GH]\d+$")
                self.assertRegex(r["node"], r"^(-|lemma:\d+|hypolemma:\d+|ls:\S+)$")
                self.assertTrue(r["decided_by"])


if __name__ == "__main__":
    unittest.main()
