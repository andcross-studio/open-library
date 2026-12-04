#!/usr/bin/env python3
"""Tests for tools/hymns (content contract §22). Synthetic fixtures only: no network, no downloaded sources."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hymns  # noqa: E402
from hymnlib import first_line_key, house, meter, number_spoken, verse_ends  # noqa: E402

CCEL = """<?xml version="1.0" encoding="UTF-8"?>
<ThML><ThML.head><DC><DC.Rights>Public Domain</DC.Rights></DC>
<printSourceInfo><published>London: W. Oliver, 1779; facsimile 1979</published></printSourceInfo></ThML.head>
<ThML.body>
<div1 type="Preface" title="Preface"><hymn n="99"><verse n="1"><l>Not a hymn of the book</l></verse></hymn></div1>
<div1 type="Book" n="1" title="On Select Passages of Scripture">
 <div2 type="section" title="I CHRONICLES">
  <div3 type="Hymn" n="41"><pb n="53"/><hymn n="41">
   <h3>Hymn 41</h3><author>John Newton</author><meter>8,6,8,6</meter><argument>Faith's Review and Expectation</argument>
   <scripRef passage="1Chr 17:16,17" osisRef="Bible:1Chr.17.16-1Chr.17.17">1Chr 17:16,17</scripRef>
   <verse n="1"><l>Amazing grace! (how sweet the sound)</l><l class="t1">That saved a wretch like me!</l></verse>
   <verse n="2"><l>'Twas grace that taught my heart to fear,</l><l class="t1">And grace my fears relieved;</l></verse>
  </hymn></div3>
 </div2>
 <div2 type="section" title="PSALMS">
  <div3 type="Hymn" n="42"><hymn n="42"><h3>Hymn 42</h3><author>tr., John Brownlie</author><meter>L. M. with refrain</meter>
   <argument>Sung with these two lines added to every stanza:</argument>
   <verse n="1"><l>First stanza line</l></verse>
   <verse n="2"><l>Second stanza line</l></verse>
   <verse n="3" type="Refrain"><l>Alleluia, alleluia</l></verse>
  </hymn></div3>
  <div3 type="Hymn" n="43"><hymn n="43"><h3>Hymn 43</h3><meter>C.M.</meter>
   <verse n="1"><l>Amazing grace, how sweet the sound</l></verse>
  </hymn></div3>
 </div2>
</div1>
</ThML.body></ThML>
"""

TCP = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader><fileDesc><publicationStmt><availability>
<licence target="https://creativecommons.org/publicdomain/zero/1.0/">CC0</licence></availability></publicationStmt></fileDesc></teiHeader>
<text><body>
<div type="title_page"><p>The Psalms</p></div>
<div n="23" type="Psalm"><head>PSAL. XXIII.</head><pb n="33"/>
 <lg><l><seg rend="decorInit">T</seg>He Lord's my shepherd, I'le not want.</l><l>He makes me down to ly</l></lg>
 <lg><l>My ſoul he doth reſtore again;</l><l>and me to walk doth make</l></lg>
</div>
<div n="6" type="Psalm"><head>PSAL. VI.</head>
 <div n="1" type="version"><lg><l>Lord in thy wrath rebuke me not</l></lg></div>
 <div n="2" type="version"><head>Another of the same.</head><lg><l>In thy great indignation</l></lg></div>
</div>
<div n="1" type="Psalm"><head>PSALME I</head>
 <l>O Blessed man, that in th'advice</l><l>of wicked doeth not walk:</l>
 <l><label type="milestone"><seg type="milestoneunit">verse </seg>2</label>But in the law of Iehovah,</l>
 <l>is his longing delight:</l>
</div>
<div type="song"><head>Veni Creator.</head><lg><l>Come holy ghost, eternall God</l></lg></div>
</body></text></TEI>
"""


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Helpers(unittest.TestCase):
    def test_meters(self):
        cm = meter("C. M.")
        self.assertEqual((cm["normal"], cm["syllables"], cm["named"], cm["spoken"]), ("8.6.8.6", [8, 6, 8, 6], "C.M.", "common meter"))
        d = meter("8.7.8.7 D")
        self.assertEqual((d["normal"], d["doubled"], d["spoken"]), ("8.7.8.7.8.7.8.7", True, "eight seven eight seven, doubled"))
        self.assertEqual(meter("87 87 D")["normal"], d["normal"])
        self.assertEqual(meter("8s & 7s")["syllables"], [8, 7, 8, 7])
        self.assertEqual(meter("8s, 7s & 4s")["normal"], "8.7.8.7.4.7")
        pm = meter("P. M.")
        self.assertEqual((pm["normal"], pm["named"], pm["spoken"]), (None, "P.M.", "peculiar meter"))
        self.assertTrue(meter("9.10.9.9 with refrain")["refrain"])
        self.assertIsNone(meter(""))

    def test_first_line_key(self):
        self.assertEqual(first_line_key("Amazing grace! (how sweet the sound)"), first_line_key("Amazing grace, how sweet the sound"))
        self.assertEqual(first_line_key("'Tis folly all"), "it is folly all")
        self.assertEqual(first_line_key("Haue mercy vpon me, O God"), "have mercy upon me o god")
        self.assertEqual(first_line_key("Ioy to the world"), "joy to the world")
        self.assertEqual(first_line_key("My ſoul he doth reſtore"), "my soul he doth restore")
        self.assertTrue(first_line_key("Νημερτης τε και"))   # Greek keeps its letters

    def test_spoken_numbers(self):
        self.assertEqual(number_spoken("41", "hymn"), "hymn forty-one")
        self.assertEqual(number_spoken("I.41", "hymn"), "Book one, hymn forty-one")
        self.assertEqual(number_spoken("6.2", "psalm"), "Psalm six, second version")
        self.assertEqual(number_spoken("119", "psalm"), "Psalm one hundred nineteen")

    def test_scripture_forms(self):
        self.assertEqual(verse_ends("Ps.46"), ("Ps.46.1", "Ps.46.11"))
        self.assertIsNone(verse_ends("Ps.160"))
        self.assertEqual(house("1Chr.17.16-1Chr.17.17"), "1 Chronicles 17:16–17")
        self.assertEqual(house("Ps.23"), "Psalm 23")

    def test_authors(self):
        self.assertEqual(hymns.parse_author("tr., John Brownlie")[0]["role"], "translator")
        a = hymns.parse_author("Paul Gerhard. 1606-1676.")[0]
        self.assertEqual((a["name"], a["years"]), ("Paul Gerhard", "1606–1676"))
        self.assertEqual(hymns.parse_author("John Keble, 1822")[0]["name"], "John Keble")
        self.assertEqual(hymns.parse_author("Anon."), [])


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.src = os.path.join(d, "src")
        os.makedirs(self.src)
        write(os.path.join(self.src, "olney.xml"), CCEL)
        write(os.path.join(self.src, "psalter.xml"), TCP)
        self.sources = {
            "license_keys": {"ccel": "hymns-pd", "eebo-tcp": "hymns-tcp-cc0"},
            "hymnals": [
                {"slug": "olney-1779", "batch": 1, "provider": "ccel", "id": "newton/olneyhymns", "parser": "ccel",
                 "file": "olney.xml", "url": "https://example.org/olney.xml", "sha256": sha(CCEL), "title": "Olney Hymns",
                 "short_title": "Olney Hymns", "abbrev": "Olney", "year": 1779, "language": "en", "book_prefix": True,
                 "tier": "quote", "numbering": "by-book", "rights": {"status": "cleared"},
                 "compilers": [{"name": "John Newton", "role": "author", "years": "1725–1807"}]},
                {"slug": "test-psalter-1650", "batch": 1, "provider": "eebo-tcp", "id": "A00000", "parser": "tcp-psalter",
                 "file": "psalter.xml", "url": "https://example.org/psalter.xml", "sha256": sha(TCP), "title": "Psalms",
                 "short_title": "Psalter", "abbrev": "Ps.", "year": 1650, "language": "en", "kind": "psalm",
                 "tier": "paraphrase", "numbering": "psalm", "compilers": [], "rights": {"status": "cleared"}},
            ],
        }
        self.out = os.path.join(d, "out")
        self._corr = hymns.CORRECTIONS
        hymns.CORRECTIONS = os.path.join(d, "corrections")      # the fixture has none of the real ledgers
        os.makedirs(hymns.CORRECTIONS)
        self.summary = hymns.build(self.sources, self.src, self.out, None, 1, None)
        with open(os.path.join(self.out, "hymns.points.jsonl"), encoding="utf-8") as f:
            self.points = [json.loads(l) for l in f]
        self.by = {p["id"]: p["payload"] for p in self.points}

    def tearDown(self):
        hymns.CORRECTIONS = self._corr
        self.tmp.cleanup()

    def test_corrections_ledger(self):
        op = {"hymn": "hymn:olney-1779:I.41", "op": "retitle", "field": "title", "kind": "source", "note": "1779 heading",
              "before": "Faith's Review and Expectation", "after": "Faith's review and expectation", "aka": ["Amazing Grace"]}
        write(os.path.join(hymns.CORRECTIONS, "olney-1779.corrections.jsonl"), json.dumps(op) + "\n")
        hymns.build(self.sources, self.src, self.out, None, 1, None)
        with open(os.path.join(self.out, "hymns.points.jsonl"), encoding="utf-8") as f:
            by = {p["id"]: p["payload"] for p in map(json.loads, f)}
        h = by["hymn:olney-1779:I.41"]
        self.assertEqual((h["title"], h["aka"]), ("Faith's review and expectation", ["Amazing Grace"]))
        self.assertEqual(h["changes"][0]["before"], "Faith's Review and Expectation")
        op["before"] = "Something else"
        write(os.path.join(hymns.CORRECTIONS, "olney-1779.corrections.jsonl"), json.dumps(op) + "\n")
        with self.assertRaises(hymns.HymnError):                 # a stale op fails loudly
            hymns.build(self.sources, self.src, self.out, None, 1, None)

    def test_ids_sorted_unique_and_routed(self):
        ids = [p["id"] for p in self.points]
        self.assertEqual(ids, sorted(set(ids)))
        for p in self.points:
            self.assertIn(p["payload"]["record"], ("hymnal", "hymn", "hymntext", "hymn_ref"))
            self.assertTrue(p["payload"]["resource"].split(":")[0] in ("hymnal", "hymntexts", "crossrefs"))

    def test_ccel_printing(self):
        self.assertNotIn("hymn:olney-1779:99", self.by)          # the preface's verse is not a hymn
        h = self.by["hymn:olney-1779:I.41"]
        self.assertEqual((h["title"], h["first_line"], h["page"], h["seq"]), ("Faith's Review and Expectation", "Amazing grace! (how sweet the sound)", "53", 1))
        self.assertEqual(h["number_spoken"], "Book one, hymn forty-one")
        self.assertEqual(h["authors"], [{"name": "John Newton", "role": "author", "years": "1725–1807"}])
        self.assertEqual(h["stanzas"][0]["lines"][1], {"text": "That saved a wretch like me!", "indent": 1})
        self.assertEqual(h["meter"]["normal"], "8.6.8.6")
        s = h["scripture"][0]
        self.assertEqual((s["osis"], s["range"], s["tier"], s["source"], s["printed"]),
                         ("1Chr.17.16-1Chr.17.17", ["1Chr.17.16", "1Chr.17.17"], "quote", "hymnal", "1Chr 17:16,17"))
        self.assertEqual((h["words_available"], h["copyright"], h["use"]["tts_allowed"], h["license"]), (True, None, True, "hymns-pd"))
        header = self.by["hymnal:olney-1779"]
        self.assertEqual([x["title"] for x in header["numbering"]["sections"]], ["I CHRONICLES", "PSALMS"])
        self.assertEqual(header["numbering"]["sections"][1]["from"], "I.42")
        self.assertEqual(header["hymn_count"], 3)
        self.assertEqual(header["cover"]["shelf"], "hymnals")

    def test_refrain_once_with_markers(self):
        h = self.by["hymn:olney-1779:I.42"]
        refrains = [s for s in h["stanzas"] if s["kind"] == "refrain"]
        self.assertEqual(len(refrains), 1)
        self.assertEqual((refrains[0]["id"], refrains[0]["printed"]), ("r1", "once"))
        self.assertEqual(h["refrain_after"], [{"after": "1", "of": "r1"}, {"after": "2", "of": "r1"}])
        self.assertEqual(h["refrain_first_line"], "Alleluia, alleluia")
        self.assertTrue(h["meter"]["refrain"])
        self.assertEqual(h["authors"][0]["role"], "translator")

    def test_texts_dedupe_within_and_across(self):
        a, b = self.by["hymn:olney-1779:I.41"], self.by["hymn:olney-1779:I.43"]
        self.assertEqual(a["text_id"], b["text_id"])           # same first line, no author conflict
        t = self.by[a["text_id"]]
        self.assertEqual([m["hymn"] for m in t["members"]], ["hymn:olney-1779:I.41", "hymn:olney-1779:I.43"])

    def test_tcp_psalter(self):
        p = self.by["hymn:test-psalter-1650:23"]
        self.assertEqual(p["first_line"], "THe Lord's my shepherd, I'le not want")
        self.assertEqual(p["stanzas"][1]["lines"][0]["text"], "My soul he doth restore again;")
        self.assertEqual(p["page"], "33")
        self.assertEqual((p["scripture"][0]["osis"], p["scripture"][0]["tier"]), ("Ps.23", "paraphrase"))
        self.assertTrue(p["text_id"].endswith("~ps23"))
        self.assertIn("hymn:test-psalter-1650:6.2", self.by)
        self.assertEqual(self.by["hymn:test-psalter-1650:6.2"]["number_spoken"], "Psalm six, second version")
        bay = self.by["hymn:test-psalter-1650:1"]
        self.assertEqual([s["n"] for s in bay["stanzas"]], ["1", "2"])   # split at the verse milestones
        self.assertEqual(self.by["hymn:test-psalter-1650:song.1"]["title"], "Veni Creator.")

    def test_crossrefs(self):
        refs = [p["payload"] for p in self.points if p["payload"]["record"] == "hymn_ref"]
        self.assertEqual(len(refs), self.summary["hymn_refs"])
        r = next(x for x in refs if x["hymn"] == "hymn:test-psalter-1650:23")
        self.assertEqual((r["tier"], r["tier_order"], r["range"]), ("paraphrase", 0, ["Ps.23", "Ps.23"]))

    def test_rights_gate(self):
        bad = CCEL.replace("1779; facsimile 1979", "1975")
        write(os.path.join(self.src, "olney.xml"), bad)
        self.sources["hymnals"][0]["sha256"] = sha(bad)
        with self.assertRaises(hymns.HymnError):
            hymns.build(self.sources, self.src, self.out, None, 1, ["olney-1779"])

    def test_pending_hymnal_is_left_out_everywhere(self):
        self.sources["hymnals"][1]["rights"] = {"status": "pending", "reason": "translator unproven"}
        hymns.build(self.sources, self.src, self.out, None, 1, None)
        with open(os.path.join(self.out, "hymns.points.jsonl"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("test-psalter-1650", text)       # no hymnal, no index member, no verse ref

    def test_rights_status_required(self):
        del self.sources["hymnals"][0]["rights"]
        with self.assertRaises(hymns.HymnError):
            hymns.build(self.sources, self.src, self.out, None, 1, None)

    def test_credit_per_source_family(self):
        self.assertEqual(self.by["hymnal:olney-1779"]["credit"], hymns.CREDITS["ccel"])
        self.assertIn("Text Creation Partnership", self.by["hymnal:test-psalter-1650"]["credit"])
        self.assertIn("Project Gutenberg", hymns.CREDITS["gutenberg"])
        self.assertNotIn("Text Creation Partnership", hymns.CREDITS["gutenberg"])

    def test_pin_gate(self):
        self.sources["hymnals"][1]["sha256"] = "0" * 64
        with self.assertRaises(hymns.HymnError):
            hymns.build(self.sources, self.src, self.out, None, 1, ["test-psalter-1650"])


PG = """<?xml version="1.0" encoding="utf-8"?>
<html><body><h2>THE TEST HYMNAL.</h2><h2>MORNING.</h2>
<div class="hymn" id="h1"><h3><span class="num">1</span> Old Hundred. L.M.</h3>
<p class="argument"><span class="xnum">(1)</span> <i>Psalm 100.</i></p>
<div class="verse"><p class="l">Before Jehovah's awful throne,</p><p class="t">Ye nations, bow with sacred joy;</p></div>
<div class="verse"><p class="l">CHO.--Glory, glory, hallelujah,</p></div>
<div class="verse"><p class="l">2 His sovereign power, without our aid,</p></div>
<p class="author">Isaac Watts, 1719; John Wesley, alt.</p></div>
</body></html>
"""


class Batch2(unittest.TestCase):
    def test_multi_author_and_alt(self):
        a = hymns.parse_author("T. Clausnitzer, 1663; C. Winkworth, tr., 1858.")
        self.assertEqual([(x["name"], x["role"]) for x in a], [("T. Clausnitzer", "author"), ("C. Winkworth", "translator")])
        self.assertEqual(hymns.parse_author("Charles Wesley, 1740;")[0]["name"], "Charles Wesley")
        self.assertEqual(hymns.parse_author("Reginald Heber--alt")[0]["name"], "Reginald Heber")

    def test_three_part_meters(self):
        self.assertEqual(meter("8s, 7s & 4s")["normal"], "8.7.8.7.4.7")
        self.assertIsNone(meter("11s, 12s, & 10s.")["normal"])

    def test_gutenberg_hymn_div(self):
        from hymn_parsers import parse_pg_html
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "pg.html")
            write(path, PG)
            _, raws = parse_pg_html(path, {"layout": "hymn-div", "skip_sections": ["THE TEST HYMNAL"]})
        r = raws[0]
        self.assertEqual((r["number"], r["meter"], r["tunes"], r["section"]), ("1", "L.M.", ["Old Hundred"], "MORNING"))
        self.assertEqual([x[0] for x in r["refs"]], ["Ps.100"])
        self.assertEqual([(s["n"], s["kind"]) for s in r["stanzas"]], [("1", "stanza"), ("C1", "chorus"), ("2", "stanza")])
        self.assertEqual(r["stanzas"][1]["lines"][0]["text"], "Glory, glory, hallelujah,")
        self.assertEqual(r["stanzas"][2]["lines"][0]["text"], "His sovereign power, without our aid,")
        out, markers = hymns._refrain(r["stanzas"], "", True)
        self.assertEqual(markers, [{"after": "1", "of": "r1"}, {"after": "2", "of": "r1"}])

    def test_music_gaps_dropped(self):
        from hymn_parsers import tei_inline
        import xml.etree.ElementTree as ET
        el = ET.fromstring('<l xmlns="http://www.tei-c.org/ns/1.0">THE Lord is my support, <gap reason="music"><desc>x</desc></gap></l>')
        self.assertEqual(tei_inline(el, []).strip(), "THE Lord is my support,")

    def test_previous_text_ids_kept(self):
        a = {"id": "hymn:a:1", "number": "1", "ref": "come thou fount", "title": "", "seq": 1, "first_line": "Come thou fount",
             "authors": [{"name": "Robert Robinson", "role": "author"}], "scripture": [], "stanzas": []}
        b = dict(a, id="hymn:b:1", authors=[{"name": "Someone Else", "role": "author"}])
        hd_a = {"id": "hymnal:a", "year": 1800, "language": "en"}
        hd_b = {"id": "hymnal:b", "year": 1700, "language": "en"}
        texts = hymns.cluster([(hd_a, [a]), (hd_b, [b])], {"hymn:a:1": "hymntext:come-thou-fount"})
        self.assertEqual(a["text_id"], "hymntext:come-thou-fount")   # released id kept though an earlier text now shares the line
        self.assertNotEqual(b["text_id"], a["text_id"])
        self.assertEqual(len({t["id"] for t in texts}), 2)


class Pron(unittest.TestCase):
    def test_pilot_forms(self):
        from hymnlib import pron_spans
        line = "That sav\u2019d a wretch like me! \u2019Twas grace, o\u2019er all, so blest; he cry\u2019d"
        got = {line[s["at"]:s["at"] + s["len"]]: s for s in pron_spans(line)}
        self.assertEqual(got["sav\u2019d"]["spoken"], "saved")
        self.assertEqual(got["\u2019Twas"]["ipa"], "twʌz")
        self.assertEqual(got["o\u2019er"]["spoken"], "ore")
        self.assertEqual(got["blest"]["ipa"], "blɛst")
        self.assertEqual(got["cry\u2019d"]["spoken"], "cried")
        self.assertNotIn("wretch", got)

    def test_utf16_offsets(self):
        from hymnlib import pron_spans
        line = "\U0001d11e e\u2019en"            # a symbol outside the BMP counts two UTF-16 units
        s = pron_spans(line)[0]
        self.assertEqual((s["at"], s["len"]), (3, 4))


class SourcesFile(unittest.TestCase):
    def test_pinned_and_unique(self):
        s = hymns.load_sources()
        slugs = [h["slug"] for h in s["hymnals"]]
        self.assertEqual(len(slugs), len(set(slugs)))
        for h in s["hymnals"]:
            self.assertRegex(h["sha256"], r"^[0-9a-f]{64}$", h["slug"])
            self.assertTrue(h["url"].startswith("https://"), h["slug"])
            self.assertNotIn("hymnary.org", h["url"], h["slug"])
            self.assertIn(h["provider"], s["license_keys"], h["slug"])
            self.assertIn(h["provider"], hymns.CREDITS, h["slug"])
            r = h.get("rights") or {}
            self.assertIn(r.get("status"), ("cleared", "pending"), h["slug"])
            if r["status"] == "pending":
                self.assertTrue(r.get("reason"), h["slug"])
            else:
                self.assertTrue(r.get("basis") or r.get("persons"), h["slug"])   # every clearance says why


if __name__ == "__main__":
    unittest.main()
