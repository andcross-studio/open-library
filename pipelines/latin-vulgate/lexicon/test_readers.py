#!/usr/bin/env python3
"""Golden examples for the readers: the LiLa Turtle (lila.py) and the Perseus TEI (dictionary.py).

    python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py'

The fixtures are short fragments of the pinned inputs (THIRD_PARTY.md). `PinnedInputTests` read
the real files from `.data/raw` (fetch.py) and skip when they are not there.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dictionary as D  # noqa: E402
import lila as L  # noqa: E402

RAW = Path(os.environ.get("LATLEX_RAW", HERE / ".data/raw"))

TTL = """@prefix lila:  <http://lila-erc.eu/ontologies/lila/> .
@prefix lilaIpoLemma: <http://lila-erc.eu/data/id/hypolemma/> .
@prefix lilaLemma: <http://lila-erc.eu/data/id/lemma/> .
@prefix lilaBase: <http://lila-erc.eu/data/id/base/> .

lilaLemma:88705  a              lila:Lemma ;
        rdfs:label              "amo" ;
        lila:hasBase            lilaBase:92 ;
        lila:hasInflectionType  lila:v1r ;
        lila:hasPOS             lila:verb ;
        dcterms:isPartOf        lilaLemma:LemmaBank ;
        ontolex:writtenRep      "amo" .

lilaLemma:29874  a              lila:Lemma ;
        rdfs:label              "amo" ;
        lila:hasGender          lila:masculine ;
        lila:hasInflectionType  lila:n3 ;
        lila:hasPOS             lila:noun ;
        ontolex:writtenRep      "amo" .

lilaLemma:86895  a              lila:Lemma ;
        rdfs:label              "abigo" ;
        lila:hasInflectionType  lila:v3r ;
        lila:hasPOS             lila:verb ;
        ontolex:writtenRep      "abigo" .

lilaIpoLemma:65  a              lila:Hypolemma ;
        rdfs:label              "abactus" ;
        lila:hasDegree          lila:positive ;
        lila:hasInflectionType  lila:n6 ;
        lila:hasPOS             lila:adjective ;
        lila:isHypolemma        lilaLemma:86895 ;
        ontolex:writtenRep      "abactus" .

lilaLemma:1  a                  lila:Lemma ;
        rdfs:label              "caelum" ;
        lila:hasGender          lila:neuter ;
        lila:hasInflectionType  lila:n2n ;
        lila:hasPOS             lila:noun ;
        lila:lemmaVariant       lilaLemma:2 ;
        ontolex:writtenRep      "caelum" , "coelum" .

lilaLemma:2  a                  lila:Lemma ;
        rdfs:label              "celum" ;
        lila:hasGender          lila:neuter , lila:masculine ;
        lila:hasInflectionType  lila:n2n ;
        lila:hasPOS             lila:noun ;
        ontolex:writtenRep      "celum" .

lilaBase:92  a                  lila:Base ;
        rdfs:label              "amo" .
"""


class TurtleTests(unittest.TestCase):
    def setUp(self):
        self.items = list(L.items_from(TTL.splitlines()))
        self.bank = L.Bank.build(self.items)

    def test_only_lemmas_and_hypolemmas(self):
        self.assertEqual([i.id for i in self.items], ["lemma:88705", "lemma:29874", "lemma:86895", "hypolemma:65", "lemma:1", "lemma:2"])

    def test_fields(self):
        caelum = self.bank.items["lemma:1"]
        self.assertEqual(caelum.forms, ("caelum", "coelum"))
        self.assertEqual(caelum.pos, "noun")
        self.assertEqual(caelum.cls, "n2")
        self.assertEqual(caelum.genders, frozenset("n"))
        self.assertEqual(self.bank.items["lemma:2"].genders, frozenset("nm"))
        abactus = self.bank.items["hypolemma:65"]
        self.assertEqual((abactus.kind, abactus.parent, abactus.cls), ("hypolemma", "lemma:86895", "a12"))

    def test_index(self):
        self.assertEqual([i.id for i in self.bank.lookup("amo")], ["lemma:29874", "lemma:88705"])
        self.assertEqual([i.id for i in self.bank.lookup("coelum")], ["lemma:1"])
        self.assertEqual(self.bank.hypolemmas_of["lemma:86895"], ["hypolemma:65"])
        self.assertEqual(self.bank.variant_group["lemma:2"], frozenset({"lemma:1", "lemma:2"}))
        self.assertEqual(self.bank.lemma_of("hypolemma:65"), "lemma:86895")

    def test_refuses_other_shapes(self):
        with self.assertRaises(ValueError):
            list(L.parse_turtle(['lilaLemma:1 a lila:Lemma ; rdfs:label "x" ']))
        with self.assertRaises(ValueError):
            list(L.parse_turtle(["lilaLemma:1 a ; ."]))

    def test_inflection_classes(self):
        cases = {"n1": "n1", "n1e": "n1", "n2ne": "n2", "n3": "n3", "n4": "n4", "n5": "n5", "n6": "a12",
                 "n6p3": "a12", "n7": "a3", "n71": "a3", "n7c": "a3", "v1r": "v1", "v1d": "v1", "v3e": "v3",
                 "v5r": "v3", "v6r": "virr", "i": "inv", "p": None, "n": None, None: None}
        for code, cls in cases.items():
            self.assertEqual(L.infl_class(code), cls, code)


def ls_entry(xml: str) -> D.Entry:
    el = ET.fromstring(D.resolve_entities(xml))
    key = el.get("key")
    return D.entry_from_element(el, "ls" if el.tag == "entryFree" else "elem", f"x:{key}")


class LewisShortTests(unittest.TestCase):
    def test_noun(self):
        e = ls_entry('<entryFree key="ustrina" type="main" id="n49949"><orth lang="la" extent="full">ustrīna</orth>, <itype>ae</itype>, <gen>f.</gen> <etym>uro</etym>. * <sense level="1" n="I"> <hi rend="ital">A burning</hi>, <hi rend="ital">burn</hi>.</sense></entryFree>')
        self.assertEqual((e.headword, e.pos, e.cls, e.genders, e.gloss), ("ustrīna", "noun", "n1", frozenset("f"), "A burning"))

    def test_homograph_participle(self):
        e = ls_entry('<entryFree n="1" key="abactus1" type="main" id="n8"><orth lang="la" extent="full">ăbactus</orth>, <itype>a, um</itype>, <mood>Part.</mood> of abigo, q. v.</entryFree>')
        self.assertEqual((e.norm, e.homograph, e.pos, e.cls, e.of), ("abactus", 1, "participle", "a12", "abigo"))

    def test_fourth_declension_homograph(self):
        e = ls_entry('<entryFree n="2" key="abactus2" type="hapax" id="n9"><orth lang="la" extent="full">ăbactus</orth>, <itype>ūs</itype>, <gen>m.</gen> <etym>abigo</etym>, <sense level="1" n="I"><hi rend="ital">a driving away, robbing</hi></sense></entryFree>')
        self.assertEqual((e.homograph, e.pos, e.cls, e.kind), (2, "noun", "n4", "hapax"))

    def test_verb_first_conjugation(self):
        e = ls_entry('<entryFree key="abalieno" type="main" id="x"><orth lang="la" extent="full">ab-ălĭēno</orth>, <itype>āvi, ātum, 1</itype>, <pos>v. a.</pos>, <sense level="1" n="I"><hi rend="ital">to make strange</hi></sense></entryFree>')
        self.assertEqual((e.norm, e.pos, e.cls, e.deponent), ("abalieno", "verb", "v1", False))

    def test_deponent(self):
        e = ls_entry('<entryFree key="hortor" type="main" id="x"><orth lang="la" extent="full">hortor</orth>, <itype>ātus, 1</itype>, <pos>v. dep. a.</pos> <sense level="1" n="I"><hi rend="ital">to urge</hi></sense></entryFree>')
        self.assertEqual((e.pos, e.cls, e.deponent), ("verb", "v1", True))

    def test_adjectives(self):
        a12 = ls_entry('<entryFree key="axitiosus" type="main" id="x"><orth lang="la" extent="full">axĭtĭōsus</orth>, <itype>a, um</itype>, <pos>adj.</pos> <sense level="1" n="I"><hi rend="ital">acting together</hi></sense></entryFree>')
        a3 = ls_entry('<entryFree key="connubialis" type="main" id="x"><orth lang="la" extent="full">cōnūbĭālis</orth>, <itype>e</itype>, <pos>adj.</pos> <sense level="1" n="I"><hi rend="ital">of wedlock</hi></sense></entryFree>')
        self.assertEqual((a12.pos, a12.cls), ("adjective", "a12"))
        self.assertEqual((a3.pos, a3.cls), ("adjective", "a3"))

    def test_third_declension_without_gender(self):
        e = ls_entry('<entryFree n="1" key="anas1" type="main" id="n2455"><orth lang="la" extent="full">ănăs</orth>, <itype>ănătis</itype> (<sense level="1" n="I"><hi rend="ital">gen. plur.</hi> anatum)</sense></entryFree>')
        self.assertEqual((e.pos, e.cls), (None, "x3"))

    def test_proper_noun_and_alternative_beginning(self):
        e = ls_entry('<entryFree key="Appiolae" type="main" id="n3162"><orth lang="la" extent="full">Appĭŏlae</orth> (better <orth lang="la" extent="full">Apĭ-</orth>), <itype>ae</itype>, <gen>f.</gen>, <sense level="1" n="I"><hi rend="ital">a city of Latium</hi></sense></entryFree>')
        self.assertEqual((e.pos, e.cls, e.alts), ("proper_noun", "n1", ("apiolae",)))

    def test_alternative_ending(self):
        e = ls_entry('<entryFree key="quaestoricius" type="gloss" id="n39956"><orth lang="la" extent="full">quaestōrīcĭus</orth> or <orth lang="la" extent="full">-tĭus</orth>, <itype>a, um</itype>, <pos>adj.</pos> <sense level="1" n="I"><hi rend="ital">of</hi> or <hi rend="ital">belonging to a quæstor</hi></sense></entryFree>')
        self.assertEqual(e.alts, ("quaestoritius",))

    def test_cross_reference_only(self):
        e = ls_entry('<entryFree n="2" key="a2" type="main" id="n1"><orth lang="la" extent="full">a</orth>, <pos>prep.</pos>=ab, v. ab.</entryFree>')
        self.assertEqual((e.pos, e.homograph, e.see), ("preposition", 2, "ab"))
        e = ls_entry('<entryFree key="Aba" type="main" id="n5"><orth lang="la" extent="full">Aba</orth>. (or Abas), <itype>ae</itype>, <gen>m.</gen>, v. Aga.</entryFree>')
        self.assertEqual(e.see, "aga")

    def test_grammar_label_is_not_the_gloss(self):
        e = ls_entry('<entryFree key="sarculum" type="main" id="x"><orth lang="la" extent="full">sarcŭlum</orth>, <itype>i</itype>, <gen>n.</gen> (<sense level="1" n="I"><hi rend="ital">masc.</hi> sarculus) <hi rend="ital">a light hoe</hi></sense></entryFree>')
        self.assertEqual(e.gloss, "a light hoe")


class ElementaryTests(unittest.TestCase):
    def test_entities_and_verb(self):
        e = ls_entry('<entry id="n4943" type="main" key="dormio"><form><orth extent="full" lang="la">dormi&omacr;</orth></form><gramGrp><itype> &imacr;v&imacr;, &imacr;tum, &imacr;re, </itype></gramGrp><sense id="n4943.0" level="0" n="0"><trans><tr>to sleep</tr></trans></sense></entry>')
        self.assertEqual((e.headword, e.pos, e.cls, e.gloss), ("dormiō", "verb", "v4", "to sleep"))

    def test_second_against_third_conjugation(self):
        v2 = ls_entry('<entry id="x" type="main" key="moneo"><form><orth extent="full" lang="la">mone&omacr;</orth></form><gramGrp><itype> u&imacr;, itus, &emacr;re, </itype></gramGrp><sense id="x.0" level="0" n="0"><trans><tr>to remind</tr></trans></sense></entry>')
        v3 = ls_entry('<entry id="x" type="main" key="procudo"><form><orth extent="full" lang="la">pr&omacr;-c&umacr;d&omacr;</orth></form><gramGrp><itype> d&imacr;, sus, ere, </itype></gramGrp><sense id="x.0" level="0" n="0"><trans><tr>to forge</tr></trans></sense></entry>')
        self.assertEqual((v2.cls, v3.cls, v3.norm), ("v2", "v3", "procudo"))

    def test_inline_alternative(self):
        e = ls_entry('<entry id="n1228" type="main" key="approbatio"><form><orth extent="full" lang="la">approb&amacr;ti&omacr; (adp-)</orth></form><gramGrp><itype> &omacr;nis, </itype><gen>f</gen> </gramGrp><sense id="n1228.0" level="0" n="0"><trans><tr>an approval</tr></trans></sense></entry>')
        self.assertEqual((e.headword, e.pos, e.cls, e.genders, e.alts), ("approbātiō", "noun", "n3", frozenset("f"), ("adprobatio",)))

    def test_unknown_entity_is_an_error(self):
        with self.assertRaises(ValueError):
            D.resolve_entities("&nosuchentity;")
        self.assertEqual(D.resolve_entities("&lt;&ymacr;&amacr;"), "&lt;ȳā")


class ReadEntriesTests(unittest.TestCase):
    def test_duplicate_keys_get_a_suffix(self):
        xml = ('<?xml version="1.0"?>\n<!DOCTYPE TEI.2 PUBLIC "x" "y" [\n<!ENTITY % a "b">\n]>\n<TEI.2><text><body>'
               '<entry id="a" type="main" key="rosa"><form><orth>rosa</orth></form></entry>'
               '<entry id="b" type="main" key="rosa"><form><orth>rosa</orth></form></entry>'
               '</body></text></TEI.2>')
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.xml"
            p.write_text(xml, encoding="utf-8")
            self.assertEqual([e.id for e in D.read_entries(p, "elem")], ["elem:rosa", "elem:rosa~2"])


@unittest.skipUnless((RAW / "LiLa_Lemma-Bank-V1.2.zip").exists(), "pinned inputs not fetched (fetch.py)")
class PinnedInputTests(unittest.TestCase):
    def test_lila_counts(self):
        items = L.read_zip(RAW / "LiLa_Lemma-Bank-V1.2.zip")
        self.assertEqual(len(items), 215102)  # the Lemma Bank's canonical forms
        self.assertEqual(sum(1 for i in items if i.kind == "hypolemma"), 60834)

    def test_dictionary_counts(self):
        self.assertEqual(len(D.read_entries(RAW / "lat.ls.perseus-eng2.xml", "ls")), 51645)
        self.assertEqual(len(D.read_entries(RAW / "viaf2845558.viaf001.xml", "elem")), 17582)


if __name__ == "__main__":
    unittest.main()
