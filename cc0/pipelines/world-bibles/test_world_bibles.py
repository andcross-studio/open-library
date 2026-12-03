#!/usr/bin/env python3
"""Offline unit tests for Wave 1 World-Language Bibles ingestion (cc0/pipelines/world-bibles/ingest_world_bibles.py).

    python3 -I cc0/pipelines/world-bibles/test_world_bibles.py -v

Zero network access, zero dependency on external USFM zips or host paths.
"""
from __future__ import annotations

import copy
import gzip
import json
import pathlib
import sqlite3
import sys
import tempfile
import unicodedata
import unittest
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ingest_world_bibles as wb  # noqa: E402
import project_poetry as poetry  # noqa: E402


def _make_usfm_zip(path: pathlib.Path, files: dict[str, str]) -> pathlib.Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content.encode("utf-8"))
    return path


class TestGovernanceGates(unittest.TestCase):
    def test_wave1_covers_all_16_clean_languages_and_zero_held(self):
        langs = {b["language"] for b in wb.WAVE1_BIBLES}
        self.assertEqual(langs, wb.CLEAN_WAVE1_LANGUAGES)
        self.assertEqual(len(langs), 16)
        self.assertTrue(langs.isdisjoint(wb.HELD_LANGUAGES))
        self.assertGreaterEqual(len(wb.WAVE1_BIBLES), 20)

    def test_every_wave1_bible_passes_spec_validation_and_license_gate(self):
        seen = set()
        for spec in wb.WAVE1_BIBLES:
            wb.validate_spec(spec)
            self.assertNotIn(spec["id"], seen)
            seen.add(spec["id"])
            self.assertIn(spec["license_kind"], wb.ALLOWED_LICENSES)
            self.assertEqual(spec["tier"], "on-demand")
            self.assertEqual(len(spec["sha256"]), 64)

    def test_rejects_held_languages(self):
        base = dict(wb.WAVE1_BIBLES[0])
        for held in ("ko", "ja", "id", "ro"):
            bad = dict(base, id=f"{held}-test", language=held)
            with self.assertRaises(wb.WorldBibleError):
                wb.validate_spec(bad)

    def test_rejects_nc_nd_gpl_and_bundled_tier(self):
        base = dict(wb.WAVE1_BIBLES[0])
        for bad_lic in ("cc-by-nc", "cc-by-nd", "cc-by-nc-sa", "gpl", "gfdl", "all-rights-reserved"):
            with self.assertRaises(wb.WorldBibleError):
                wb.validate_spec(dict(base, license_kind=bad_lic))
        with self.assertRaises(wb.WorldBibleError):
            wb.validate_spec(dict(base, license_spdx="CC-BY-NC-4.0"))
        with self.assertRaises(wb.WorldBibleError):
            wb.validate_spec(dict(base, license_spdx="CC-BY-ND-4.0"))
        with self.assertRaises(wb.WorldBibleError):
            wb.validate_spec(dict(base, tier="bundle"))

    def test_rejects_bare_slug_and_wrong_rtl_direction(self):
        base = dict(wb.WAVE1_BIBLES[0])
        with self.assertRaises(wb.WorldBibleError):
            wb.validate_spec(dict(base, id="rv1909"))
        ar = dict(wb.WAVE1_BY_ID["ar-vd"])
        with self.assertRaises(wb.WorldBibleError):
            wb.validate_spec(dict(ar, direction="ltr"))
        with self.assertRaises(wb.WorldBibleError):
            wb.validate_spec(dict(base, direction="rtl"))

    def test_catalog_cli_check_passes(self):
        self.assertEqual(wb.main(["--check"]), 0)


class TestNormalizationAndRTL(unittest.TestCase):
    def test_nfc_and_bidi_cleanup_preserves_rtl_tashkeel_and_zwnj(self):
        # NFD accented Latin + forbidden RLO/LRI/BOM + Arabic with tashkeel + Persian ZWNJ
        nfd_french = unicodedata.normalize("NFD", "Écoutez : « Dieu créa » !")
        self.assertEqual(wb.normalize_text(nfd_french), "Écoutez : « Dieu créa » !")

        arabic_dirty = "\ufeff\u202eفِي ٱلْبَدْءِ\u2066 خَلَقَ ٱللهُ\u202c\u200c"
        cleaned = wb.normalize_text(arabic_dirty, direction="rtl")
        self.assertEqual(cleaned, "فِي ٱلْبَدْءِ خَلَقَ ٱللهُ\u200c")
        self.assertEqual(unicodedata.normalize("NFC", cleaned), cleaned)
        self.assertIsNone(wb.FORBIDDEN_BIDI_RE.search(cleaned))

    def test_french_punctuation_spacing_preserved_through_usfm_parse(self):
        with tempfile.TemporaryDirectory() as td:
            zp = _make_usfm_zip(
                pathlib.Path(td) / "fr.zip",
                {
                    "01-GEN.usfm": (
                        "\\id GEN\n\\c 1\n\\p\n"
                        "\\v 1 Au commencement : Dieu dit « Que la lumière soit ! » ; et cela fut.\n"
                    )
                },
            )
            books = wb.parse_world_usfm_zip(zp, direction="ltr")
            self.assertEqual(len(books), 1)
            verse = books[0][2][0]["content"]
            self.assertIn("commencement : Dieu", verse)
            self.assertIn("soit ! » ;", verse)


class TestUSFMParsingAndOrdering(unittest.TestCase):
    def test_canonical_book_ordering_for_alphabetical_emendatio_zip(self):
        with tempfile.TemporaryDirectory() as td:
            zp = _make_usfm_zip(
                pathlib.Path(td) / "emendatio.zip",
                {
                    "REV.usfm": "\\id REV\n\\c 1\n\\p\n\\v 1 Apocalipsis.\n",
                    "1MA.usfm": "\\id 1MA\n\\c 1\n\\p\n\\v 1 Macabeos.\n",
                    "ESG.usfm": "\\id ESG\n\\c 1\n\\p\n\\v 1 Ester griego.\n",
                    "DAG.usfm": "\\id DAG\n\\c 1\n\\p\n\\v 1 Daniel griego.\n",
                    "MAT.usfm": "\\id MAT\n\\c 1\n\\p\n\\v 1 Mateo.\n",
                    "PSA.usfm": "\\id PSA\n\\c 56\n\\d Primera línea del título.\n\\d Segunda línea del título.\n\\p\n\\v 1 Ten misericordia.\n",
                    "GEN.usfm": "\\id GEN\n\\c 1\n\\p\n\\v 1 En el principio.\n",
                },
            )
            books = wb.parse_world_usfm_zip(zp, direction="ltr")
            osis_order = [b for _, b, _ in books]
            self.assertEqual(osis_order, ["Gen", "EsthGr", "Ps", "DanGr", "1Macc", "Matt", "Rev"])
            # Consecutive \d lines merged into one superscription
            ps_passages = next(ps for _, b, ps in books if b == "Ps")
            sups = [p for p in ps_passages if p["kind"] == "superscription"]
            self.assertEqual(len(sups), 1)
            self.assertEqual(sups[0]["ref"], "Ps.56.0")
            self.assertEqual(sups[0]["content"], "Primera línea del título. Segunda línea del título.")


class TestPoeticProjection(unittest.TestCase):
    def setUp(self):
        self.ref = poetry.load_reference()

    def test_preserves_genuine_multiline_upstream_poetry(self):
        # Ps 1:1 hk = 1900100100
        text = "Bienaventurado el varón que no anduvo en consejo de malos, ni estuvo en camino de pecadores."
        upstream_lines = [(0, "q1"), (59, "q2")]
        proj = wb.project_multilingual_verse(
            text, [1900100100], script="Latn", upstream_style="q1", upstream_lines=upstream_lines, reference=self.ref
        )
        self.assertIsNone(proj)

    def test_normalizes_stacked_same_offset_upstream_markers(self):
        content = "C’est pourquoi les poètes disent : Venez à Hésebon, qu’elle soit bâtie !"
        raw = [(0, "b"), (0, "p"), (0, "q1"), (35, "p"), (35, "q1"), (53, "q1"), (53, "q1"), (999, "q2")]
        self.assertEqual(wb._normalize_lines(raw, content), [(0, "b"), (0, "q1"), (35, "q1"), (53, "q1")])

    def test_projects_punctuation_splits_across_scripts_without_altering_content(self):
        # Ps 1:1 (multi-colon poetic entry in poetic-structure.tsv)
        ps1_1_hk = 1900100100
        self.assertIn(ps1_1_hk, self.ref)

        samples = [
            ("Latn", "Bienaventurado el varón que no anduvo en consejo de malos, ni estuvo en camino de pecadores, ni en silla de escarnecedores se ha sentado;"),
            ("Arab", "طُوبَى لِلرَّجُلِ ٱلَّذِي لَمْ يَسْلُكْ فِي مَشُورَةِ ٱلْأَشْرَارِ، وَفِي طَرِيقِ ٱلْخُطَاةِ لَمْ يَقِفْ، وَفِي مَجْلِسِ ٱلْمُسْتَهْزِئِينَ لَمْ يَجْلِسْ."),
            ("Hans", "不从恶人的计谋，不站罪人的道路，不坐亵慢人的座位，"),
            ("Deva", "धन्य है वह पुरुष जो दुष्टों की युक्ति पर नहीं चलता, और न पापियों के मार्ग में खड़ा होता है, और न ठट्ठा करनेवालों की मण्डली में बैठता है।"),
        ]
        for script, text in samples:
            proj = wb.project_multilingual_verse(text, [ps1_1_hk], script=script, reference=self.ref)
            self.assertIsNotNone(proj, f"expected projection for {script}")
            assert proj is not None
            poetry.validate_projection(text, proj)
            self.assertTrue(poetry.is_poetry_style(proj.style))
            self.assertTrue(len(proj.lines) >= 2, f"expected multi-line split for {script}: {proj}")
            # Verify no line offset lands on a combining mark
            u16_to_char = {0: 0}
            acc = 0
            for ci, ch in enumerate(text):
                acc += 2 if ord(ch) > 0xFFFF else 1
                u16_to_char[acc] = ci + 1
            for at, _st in proj.lines:
                self.assertIn(at, u16_to_char)
                self.assertFalse(wb._is_combining_or_control(text[u16_to_char[at]]))


class TestEndToEndPipeline(unittest.TestCase):
    def test_synthetic_ltr_rtl_cjk_ingest_verify_and_content_release_routing(self):
        ctx = wb.VerseHubContext.load(tvtms_path=None)
        poetry_ref = poetry.load_reference()

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            usfm_dir = root / "usfm"
            out_dir = root / "out"
            usfm_dir.mkdir()

            # Build 3 synthetic USFM zips: Spanish (es-rv1909), Arabic RTL (ar-vd), Chinese CJK (zh-hans-cuv)
            _make_usfm_zip(
                usfm_dir / "spaRV1909_usfm.zip",
                {
                    "01-GEN.usfm": "\\id GEN\n\\c 1\n\\s1 La Creación\n\\p\n\\v 1 En el principio creó Dios los cielos y la tierra.\n\\v 2 Y la tierra estaba desordenada y vacía.\n",
                    "19-PSA.usfm": "\\id PSA\n\\c 1\n\\p\n\\v 1 Bienaventurado el varón que no anduvo en consejo de malos, ni estuvo en camino de pecadores, ni en silla de escarnecedores se ha sentado;\n",
                    "43-JHN.usfm": "\\id JHN\n\\c 3\n\\p\n\\v 16 Porque de tal manera amó Dios al mundo, que ha dado á su Hijo unigénito.\n",
                },
            )
            _make_usfm_zip(
                usfm_dir / "arb-vd_usfm.zip",
                {
                    "01-GEN.usfm": "\\id GEN\n\\c 1\n\\p\n\\v 1 \u202eفِي ٱلْبَدْءِ خَلَقَ ٱللهُ ٱلسَّمَاوَاتِ وَٱلْأَرْضَ.\u202c\n",
                    "19-PSA.usfm": "\\id PSA\n\\c 56\n\\d لِإِمَامِ ٱلْمُغَنِّينَ.\n\\d مُذَهَّبَةٌ لِدَاوُدَ.\n\\p\n\\v 1 اِرْحَمْنِي يَا ٱللهُ لِأَنَّ ٱلْإِنْسَانَ يَتَهَمَّمُنِي.\n",
                    "43-JHN.usfm": "\\id JHN\n\\c 3\n\\p\n\\v 16 لِأَنَّهُ هَكَذَا أَحَبَّ ٱللهُ ٱلْعَالَمَ.\n",
                },
            )
            _make_usfm_zip(
                usfm_dir / "cmn-cu89s_usfm.zip",
                {
                    "01-GEN.usfm": "\\id GEN\n\\c 1\n\\p\n\\v 1 起初，神创造天地。\n",
                    "19-PSA.usfm": "\\id PSA\n\\c 1\n\\q1\n\\v 1 不从恶人的计谋，不站罪人的道路，不坐亵慢人的座位，\n",
                    "43-JHN.usfm": "\\id JHN\n\\c 3\n\\p\n\\v 16 神爱世人，甚至将他的独生子赐给他们。\n",
                },
            )

            all_points = []
            for ord_c, bid in enumerate(("es-rv1909", "ar-vd", "zh-hans-cuv")):
                spec = copy.deepcopy(wb.WAVE1_BY_ID[bid])
                bpts, vpts, summ = wb.ingest_one(
                    spec,
                    usfm_dir,
                    out_dir,
                    ctx,
                    poetry_ref,
                    ord_collection=ord_c,
                    skip_sha256=True,
                    require_full_canon=False,
                )
                all_points.extend(bpts)
                self.assertEqual(summ["integrity_check"], "ok")
                self.assertEqual(summ["books"], 3)
                self.assertGreaterEqual(summ["verses"], 3)
                self.assertGreater(summ["xz_bytes"], 0)
                self.assertTrue(len(vpts) >= 1)

                # Inspect SQLite pack directly
                db = sqlite3.connect(out_dir / "packs" / f"bible.{bid}" / "item.sqlite")
                try:
                    if bid == "ar-vd":
                        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
                        self.assertEqual(meta["direction"], "rtl")
                        self.assertEqual(meta["script"], "Arab")
                        gen1 = db.execute("SELECT content, vk FROM passages WHERE ref='Gen.1.1'").fetchone()
                        self.assertEqual(gen1[1], 1001001)
                        self.assertIsNone(wb.FORBIDDEN_BIDI_RE.search(gen1[0]))
                    if bid == "zh-hans-cuv":
                        # Verify trigram FTS5 search works on unspaced Chinese
                        hits = db.execute(
                            "SELECT p.ref FROM passages_fts f JOIN passages p ON p.id = f.rowid WHERE passages_fts MATCH '神爱世人'"
                        ).fetchall()
                        self.assertEqual([r[0] for r in hits], ["John.3.16"])
                finally:
                    db.close()

            # Verify combined deterministic gzipped JSONL points and strict license isolation
            all_points.sort(key=lambda p: p["id"])
            combined = out_dir / "world-bibles-test.points.jsonl.gz"
            wb.write_jsonl_gz(combined, all_points)
            with gzip.open(combined, "rt", encoding="utf-8") as fh:
                loaded = [json.loads(line) for line in fh]
            self.assertEqual(len(loaded), len(all_points))
            seen_cols = {p["payload"].get("collection_id") for p in loaded if p["payload"].get("collection_id")}
            self.assertEqual(seen_cols, {"bible:es-rv1909", "bible:ar-vd", "bible:zh-hans-cuv"})
            for pt in loaded:
                # Verify zero vector payload pollution on text-only world Bible points
                self.assertEqual(pt.get("vectors", {}), {})
                self.assertIn(pt["payload"].get("license_kind", "pd"), wb.ALLOWED_LICENSES)


if __name__ == "__main__":
    unittest.main()
