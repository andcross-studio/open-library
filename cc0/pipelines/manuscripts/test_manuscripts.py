#!/usr/bin/env python3
"""Comprehensive unit tests & strict legal-isolation guards for cc0/pipelines/manuscripts/.

Verifies:
  1. Strict CC0-1.0 / PD / CC-BY-4.0 isolation in `manuscripts.sqlite` (ZERO CC-BY-SA bleed).
  2. Strict Tier A vs Tier B IIIF split (ZERO NC/ARR/held URLs in `iiif_manifest_url`,
     including Henry Arthur Sanders 1912 `facsimileofwashi01sand` held until 2027-01-01).
  3. Zero blocked NC/ND/ARR sources (`OpenGNT`, `ETCBC/dss`, `codexsinaiticus.org`, `THGNT`).
  4. All 150+ curated NT textual variants & 66+ Canon Journey books validate cleanly.
  5. Automated 5-family Greek NT variant classifier (orthographic vs meaningful vs transposition vs omission).
  6. STEPBible TAHOT Hebrew OT apparatus parser.
  7. CNTR MES diplomatic parser (nomina sacra, correction layers, lacunae, macrons, ligatures).
  8. Built SQLite packs + `.xz` artifacts (when present on disk).
"""
from __future__ import annotations

import json
import lzma
import pathlib
import sqlite3
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from common import (
    BLOCKED_IIIF_SUBSTRINGS,
    BLOCKED_SOURCE_SUBSTRINGS,
    DATA_DIR,
    DEFAULT_OUTPUT_DIR,
    NT_OSIS,
    OT_OSIS,
    assert_manuscripts_pack_license,
    assert_no_blocked_source,
    assert_safe_tier_a_iiif,
    bbcccvvv_to_osis,
    canon_index,
    load_pack_schema,
    transliterate_greek,
)
from build_manuscripts_pack import (
    MANUSCRIPTS_CATALOG,
    SOURCES,
    audit_manuscripts_db,
    compute_nt5_variants,
    parse_cbl_label_range,
    parse_tahot_variants,
)
from build_cntr_witnesses import (
    CNTR_SOURCE,
    audit_cntr_db,
    parse_mes_text,
    witness_meta_for_stem,
)


class LegalIsolationGuardTests(unittest.TestCase):
    def test_manuscripts_schema_blocks_sharealike_and_nc(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(load_pack_schema("manuscripts"))

        for bad_lic in ("CC-BY-SA-4.0", "CC-BY-NC-4.0", "CC-BY-ND-4.0", "ARR", "proprietary"):
            with self.assertRaises(sqlite3.IntegrityError, msg=f"Should block source license {bad_lic}"):
                conn.execute(
                    "INSERT INTO source(id, title, url, license, license_url, license_statement, credit) "
                    "VALUES (?, 'Bad', 'https://example.org', ?, 'https://example.org', 'Bad', 'Bad')",
                    (f"bad-{bad_lic}", bad_lic),
                )

        # Valid source succeeds
        conn.execute(
            "INSERT INTO source(id, title, url, license, license_url, license_statement, credit) "
            "VALUES ('ok', 'OK', 'https://andcross.studio/', 'CC0-1.0', 'https://creativecommons.org/publicdomain/zero/1.0/', 'CC0', 'andcross')"
        )

        # variant_units must reject CC-BY-SA-4.0 at SQLite level
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO variant_units(id, vk, canon, layer, significance, category, scribal_cause, "
                "title, educational_note, source, license) "
                "VALUES ('bad:1', 'John.1.18', 1, 'gnt', 'major', 'substitution', 'nomina-sacra', 't', 'n', 'ok', 'CC-BY-SA-4.0')"
            )

        # LINK-ONLY folio must reject any iiif_manifest_url or iiif_image_service
        conn.execute(
            "INSERT INTO manuscripts(id, siglum, name, language, script, date_min, date_max, century_label, text_family, summary) "
            "VALUES ('ga-03', 'B', 'Vaticanus', 'grc', 'Greek Uncial', 300, 350, '4th c.', 'Alexandrian', 'summary')"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO manuscript_folios(manuscript_id, folio_label, vk_from, vk_to, canon_from, canon_to, "
                "iiif_manifest_url, license) VALUES ('ga-03', 'p1', 'John.1.1', 'John.1.18', 1, 2, 'https://digi.vatlib.it/iiif/x', 'LINK-ONLY')"
            )
        conn.close()

    def test_tier_a_guard_blocks_all_tier_b_and_sanders_1912(self) -> None:
        blocked_urls = [
            "https://digi.vatlib.it/iiif/MSS_Vat.gr.1209/manifest.json",
            "https://digi.vatlib.it/iiif/MSS_Pap.Hanna.1(Mater.Verbi)/manifest.json",
            "https://cudl.lib.cam.ac.uk/iiif/MS-NN-00002-00041",
            "https://www.digitalcollections.manchester.ac.uk/iiif/MS-GREEK-P-00457",
            "https://bodmerlab.unige.ch/iiif/p66/manifest.json",
            "https://codexsinaiticus.org/en/manuscript.aspx",
            "https://cdm21059.contentdm.oclc.org/iiif/amiatino:2059/manifest.json",
            "https://dss.collections.imj.org.il/isaiah",
            "https://iiif.archive.org/iiif/facsimileofwashi01sand/manifest.json",  # Sanders 1912 hold until 2027-01-01!
            "https://iiif.archive.org/iiif/Leningrad_Codex_Color_Images/manifest.json",
            "https://iiif.archive.org/iiif/Aleppo_Codex_direct_scan/manifest.json",
        ]
        for u in blocked_urls:
            with self.assertRaises(ValueError, msg=f"Must reject blocked IIIF URL: {u}"):
                assert_safe_tier_a_iiif(u, "test")

        # Commercial-safe Tier A URLs must pass
        for ok_u in (
            "https://viewer.cbl.ie/viewer/api/v1/records/BP_I_f_24/manifest/",
            "https://viewer.cbl.ie/viewer/api/v1/records/BP_II_f_57/manifest/",
            "https://viewer.cbl.ie/viewer/api/v1/records/BP_III_f_8/manifest/",
            "https://iiif.archive.org/iiif/codexalexandrinu01unse/manifest.json",
            "https://iiif.archive.org/iiif/codexbezaecantab01univ/manifest.json",
            "https://iiif.archive.org/iiif/bibliasacrajuxta03unse/manifest.json",
        ):
            assert_safe_tier_a_iiif(ok_u, "test")

    def test_blocked_sources_guard(self) -> None:
        for bad in ("eliranwong/OpenGNT", "ETCBC/dss", "codexsinaiticus.org", "standalone THGNT", "facsimileofwashi01sand"):
            with self.assertRaises(ValueError):
                assert_no_blocked_source(bad, "test")

    def test_catalog_and_sources_pass_strict_guards(self) -> None:
        for s in SOURCES:
            assert_manuscripts_pack_license(s["license"], s["id"])
            assert_no_blocked_source(json.dumps(s), s["id"])
            self.assertNotIn("by-sa", s["license"].lower())

        tier_b_ids = {"ga-03", "P75", "P52", "P66", "vulg-amiat", "1QIsaa"}
        by_id = {m["id"]: m for m in MANUSCRIPTS_CATALOG}
        for mid in tier_b_ids:
            self.assertIn(mid, by_id)
            self.assertIsNone(by_id[mid]["iiif_manifest_url"], f"Tier B {mid} MUST have iiif_manifest_url = NULL")
            self.assertIsNone(by_id[mid]["iiif_license"], f"Tier B {mid} MUST have iiif_license = NULL")
            self.assertTrue(by_id[mid]["external_viewer_url"], f"Tier B {mid} must have external_viewer_url")

        # Codex W (ga-032) MUST NOT reference Sanders 1912 facsimileofwashi01sand!
        w = by_id["ga-032"]
        self.assertEqual(w["ga_or_catalog_id"], "F1906.274")
        self.assertEqual(w["iiif_license"], "CC0-1.0")
        self.assertNotIn("facsimileofwashi01sand", json.dumps(w).lower())


class CuratedDatasetsTests(unittest.TestCase):
    def test_curated_nt_variants_richness_and_validity(self) -> None:
        path = DATA_DIR / "curated_nt_variants.jsonl"
        self.assertTrue(path.exists())
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertGreaterEqual(len(rows), 150, f"Expected >= 150 curated variants, got {len(rows)}")

        seen_ids = set()
        vks = set()
        books = set()
        valid_sig = {"major", "meaning", "minor", "orthographic"}
        valid_cat = {"omission", "addition", "substitution", "transposition", "pericope", "harmonization", "ketiv", "punctuation", "spelling"}

        for r in rows:
            self.assertNotIn(r["id"], seen_ids, f"Duplicate variant id {r['id']}")
            seen_ids.add(r["id"])
            vks.add(r["vk"])
            books.add(r["vk"].split(".")[0])
            self.assertEqual(r["canon"], canon_index(r["vk"]))
            if r.get("vk_end"):
                self.assertGreaterEqual(canon_index(r["vk_end"]), r["canon"])
            self.assertIn(r["significance"], valid_sig)
            self.assertIn(r["category"], valid_cat)
            self.assertTrue(r["title"].strip())
            self.assertTrue(len(r["educational_note"].strip()) >= 40)
            self.assertGreaterEqual(len(r["readings"]), 2)
            for rd in r["readings"]:
                self.assertTrue(rd["reading_gloss"].strip())
                self.assertTrue(rd["witness_summary"].strip())
                self.assertIsInstance(rd["witnesses"], list)
                self.assertIsInstance(rd["editions"], dict)
            assert_no_blocked_source(json.dumps(r), r["id"])

        # All 27 NT books represented
        self.assertEqual(books, set(NT_OSIS))

        # Every explicitly requested landmark passage must be present
        required_vks = {
            "John.1.18", "Mark.16.9", "John.7.53", "1John.5.7", "Rom.5.1", "1Tim.3.16",
            "Rev.13.18", "Matt.6.13", "Luke.22.43", "Luke.23.34", "Acts.8.37", "Mark.1.1",
            "Mark.1.41", "John.5.3", "Heb.2.9", "Jude.1.5", "Matt.17.21", "Matt.18.11",
            "Matt.23.14", "Mark.9.44", "Luke.9.55", "Luke.11.2", "Acts.15.34", "Acts.20.28",
            "Rom.8.1", "Rom.16.25", "1Cor.11.24", "1Cor.13.3", "Eph.1.1", "Col.1.14",
            "1Thess.2.7", "2Pet.3.10", "Rev.1.5", "Rev.22.14",
        }
        missing = required_vks - vks
        self.assertFalse(missing, f"Missing required curated NT variants: {sorted(missing)}")

    def test_canon_journey_66_plus_books_and_valid_fks(self) -> None:
        path = DATA_DIR / "canon_journey.jsonl"
        self.assertTrue(path.exists())
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertGreaterEqual(len(rows), 75)

        ms_ids = {m["id"] for m in MANUSCRIPTS_CATALOG}
        books = set()
        for c in rows:
            books.add(c["book_osis"])
            self.assertIn(c["testament"], ("OT", "DC", "NT"))
            self.assertIn(c["earliest_ms_id"], ms_ids, f"Unknown earliest_ms_id {c['earliest_ms_id']} for {c['book_osis']}")
            self.assertTrue(c["composed_range"].strip())
            self.assertTrue(c["earliest_ms_note"].strip())
            self.assertGreaterEqual(len(c["canon_attestations"]), 4)
            self.assertGreaterEqual(len(c["transmission_chain"]), 4)

        # All 66 Protestant canonical books present
        missing_66 = (set(OT_OSIS) | set(NT_OSIS)) - books
        self.assertFalse(missing_66, f"Missing canonical books in canon_journey: {sorted(missing_66)}")


class ParsersAndDiffEngineTests(unittest.TestCase):
    def test_nt5_classifier_orthographic_vs_meaningful_vs_omission(self) -> None:
        editions = {
            "SR": {
                "John.1.1": "Ἐν ἀρχῇ ἦν ὁ λόγος",
                "John.1.2": "εἶπεν Δαυείδ",
                "John.1.18": "μονογενὴς θεὸς ὁ ὢν εἰς τὸν κόλπον",
                "1Cor.1.1": "Παῦλος ἀπόστολος Χριστοῦ Ἰησοῦ",
                "Acts.8.37": "",
            },
            "SBLGNT": {
                "John.1.1": "Ἐν ἀρχῇ ἦν ὁ λόγος",
                "John.1.2": "εἶπε Δαυίδ",
                "John.1.18": "μονογενὴς θεὸς ὁ ὢν εἰς τὸν κόλπον",
                "1Cor.1.1": "Παῦλος ἀπόστολος Χριστοῦ Ἰησοῦ",
                "Acts.8.37": "",
            },
            "Tischendorf": {
                "John.1.1": "Ἐν ἀρχῇ ἦν ὁ λόγος",
                "John.1.2": "εἶπεν Δαυείδ",
                "John.1.18": "μονογενὴς θεὸς ὁ ὢν εἰς τὸν κόλπον",
                "1Cor.1.1": "Παῦλος ἀπόστολος Χριστοῦ Ἰησοῦ",
                "Acts.8.37": "",
            },
            "RP": {
                "John.1.1": "Ἐν ἀρχῇ ἦν ὁ λόγος",
                "John.1.2": "εἶπε Δαβίδ",
                "John.1.18": "ὁ μονογενὴς υἱός, ὁ ὢν εἰς τὸν κόλπον",
                "1Cor.1.1": "Παῦλος ἀπόστολος Ἰησοῦ Χριστοῦ",
                "Acts.8.37": "",
            },
            "KJTR": {
                "John.1.1": "Ἐν ἀρχῇ ἦν ὁ λόγος",
                "John.1.2": "εἶπεν Δαβίδ",
                "John.1.18": "ὁ μονογενὴς υἱός, ὁ ὢν εἰς τὸν κόλπον",
                "1Cor.1.1": "Παῦλος ἀπόστολος Ἰησοῦ Χριστοῦ",
                "Acts.8.37": "εἶπεν δὲ ὁ Φίλιππος εἰ πιστεύεις",
            },
        }
        units, readings, stats = compute_nt5_variants(editions)
        by_vk = {u["vk"]: u for u in units}
        self.assertEqual(stats["unanimous"], 1)  # John.1.1
        self.assertNotIn("John.1.1", by_vk)
        self.assertEqual(by_vk["John.1.2"]["significance"], "orthographic")
        self.assertEqual(by_vk["John.1.18"]["significance"], "meaning")
        self.assertEqual(by_vk["1Cor.1.1"]["category"], "transposition")
        self.assertEqual(by_vk["Acts.8.37"]["significance"], "major")
        self.assertEqual(by_vk["Acts.8.37"]["category"], "omission")
        self.assertGreaterEqual(len(readings), 8)

    def test_cbl_label_range_parser(self) -> None:
        self.assertEqual(parse_cbl_label_range("Luke 9.26-41; 9.45-10.1"), ("Luke.9.26", "Luke.10.1"))
        self.assertEqual(parse_cbl_label_range("Acts 10.31-41; 11.2-14"), ("Acts.10.31", "Acts.11.14"))
        self.assertEqual(parse_cbl_label_range("Revelation 13.8-18"), ("Rev.13.8", "Rev.13.18"))
        self.assertEqual(parse_cbl_label_range("1 Corinthians 13.1-13"), ("1Cor.13.1", "1Cor.13.13"))

    def test_tahot_parser(self) -> None:
        sample = "\n".join([
            'Isa.27.2#04=LB(AH)\tחֶ֖מֶד\tche.med\tdelight\t{H2531}\tHNcmsa\tAH= Che.mer (חֶ֖מֶר) "wine" (H2561=HNcmsa)\t\tH2531',
            'Gen.27.3#11=Q(K)\tצָֽיִד\ttza.yid\twild game\t{H6718}\tHNcmsa\tK= tzei.dah (צֵידָה\\׃) "food" (H6720=HNcbsa)\tL= צָֽיִדה\\׃\tH6718',
            'Gen.4.8#0501=X\tנֵלְכָה\tne.le.Khah\tlet us go\t{H1980G}\tHVqi1cp\t\t\tH1980G',
        ])
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "TAHOT_sample.txt"
            p.write_text(sample, encoding="utf-8")
            units, readings, stats = parse_tahot_variants(pathlib.Path(td))
            self.assertEqual(len(units), 3)
            self.assertEqual(stats["ketiv"], 1)
            self.assertEqual(stats["lxx_retro"], 1)
            self.assertEqual(stats["meaning"], 1)
            self.assertTrue(all(u["license"] == "CC-BY-4.0" and u["layer"] == "hb" for u in units))
            self.assertGreaterEqual(len(readings), 6)

    def test_cntr_mes_parser(self) -> None:
        clean, ns, corrs, lac = parse_mes_text(r"\εν αρχη ην ο λογοσ και ο λογοσ ην προσ τον^ +=θν /και =θσ ην ο λογοσ")
        self.assertEqual(clean, "εν αρχη ην ο λογος και ο λογος ην προς τον θν και θς ην ο λογος")
        self.assertEqual(ns, ["θν", "θς"])
        self.assertEqual(corrs, [])
        self.assertEqual(lac, 1)

        clean2, ns2, corrs2, lac2 = parse_mes_text("ην το φωσ το αληθινον ο φω/τιζει x{πανταν} {παντα} ανθρωπον ερχομενο¯ /εισ τον κοσμον ϗ αβρααμ")
        self.assertIn("φωτιζει παντα ανθρωπον ερχομενον εις τον κοσμον και αβρααμ", clean2)
        self.assertEqual(corrs2, [{"hand": "x", "text": "πανταν"}, {"hand": "corr", "text": "παντα"}])
        self.assertEqual(lac2, 0)

        self.assertEqual(bbcccvvv_to_osis("43001018")[0], "John.1.18")
        self.assertEqual(bbcccvvv_to_osis("66013018")[0], "Rev.13.18")
        self.assertEqual(witness_meta_for_stem("01")["id"], "ga-01")
        self.assertEqual(witness_meta_for_stem("01")["siglum"], "א")
        self.assertEqual(witness_meta_for_stem("P66")["siglum"], "𝔓66")
        self.assertTrue(transliterate_greek("μονογενὴς θεός").startswith("monogen"))


class BuiltPacksVerificationTests(unittest.TestCase):
    """Run deep checks against built SQLite packs if present in DEFAULT_OUTPUT_DIR."""

    def test_built_manuscripts_pack_integrity_and_legal_isolation(self) -> None:
        db_path = DEFAULT_OUTPUT_DIR / "manuscripts.sqlite"
        if not db_path.exists():
            self.skipTest(f"{db_path} not built yet")
        conn = sqlite3.connect(str(db_path))
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        audit_manuscripts_db(conn)

        # Assert ZERO CC-BY-SA anywhere in manuscripts.sqlite
        for tbl in ("source", "variant_units"):
            n_sa = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE LOWER(license) LIKE '%sa%'").fetchone()[0]
            self.assertEqual(n_sa, 0, f"Found ShareAlike rows in manuscripts.sqlite.{tbl}!")

        # Assert ZERO Sanders 1912 (`facsimileofwashi01sand`) anywhere in DB
        for tbl, col in [("manuscripts", "iiif_manifest_url"), ("manuscript_folios", "iiif_manifest_url"), ("manuscript_folios", "external_page_url")]:
            n_sand = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE LOWER(COALESCE({col}, '')) LIKE '%facsimileofwashi01sand%'").fetchone()[0]
            self.assertEqual(n_sand, 0, f"Sanders 1912 URL must NOT appear in {tbl}.{col}!")

        # Verify expected rich counts
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM manuscripts").fetchone()[0], 40)
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM manuscript_folios").fetchone()[0], 100)
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM variant_units WHERE source='andcross-tc-curated'").fetchone()[0], 150)
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM variant_units WHERE source='andcross-nt5-matrix'").fetchone()[0], 3000)
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM variant_units WHERE source='stepbible-tahot'").fetchone()[0], 1500)
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM canon_journey").fetchone()[0], 76)
        conn.close()

        # Verify .xz exists & decompresses to exact sqlite bytes
        xz_path = DEFAULT_OUTPUT_DIR / "manuscripts.sqlite.xz"
        self.assertTrue(xz_path.exists())
        self.assertEqual(lzma.decompress(xz_path.read_bytes()), db_path.read_bytes())

    def test_built_cntr_witnesses_pack_integrity_and_isolation(self) -> None:
        db_path = DEFAULT_OUTPUT_DIR / "cntr-witnesses.sqlite"
        if not db_path.exists():
            self.skipTest(f"{db_path} not built yet")
        conn = sqlite3.connect(str(db_path))
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        audit_cntr_db(conn)

        self.assertEqual(conn.execute("SELECT COUNT(*) FROM witness_meta").fetchone()[0], 130)
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM witness_verses").fetchone()[0], 40000)

        # Spot-check John 1:18 in P66, P75, Sinaiticus (ga-01), Vaticanus (ga-03)
        j118 = conn.execute(
            "SELECT witness_id, clean_text, nomina_sacra_json FROM witness_verses WHERE vk = 'John.1.18' ORDER BY witness_id"
        ).fetchall()
        wids = {r[0] for r in j118}
        for must_have in ("P66", "P75", "ga-01", "ga-03"):
            self.assertIn(must_have, wids, f"Missing {must_have} at John.1.18")
        conn.close()

        xz_path = DEFAULT_OUTPUT_DIR / "cntr-witnesses.sqlite.xz"
        self.assertTrue(xz_path.exists())
        self.assertEqual(lzma.decompress(xz_path.read_bytes()), db_path.read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
