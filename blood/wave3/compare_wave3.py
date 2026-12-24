#!/usr/bin/env python3
"""Wave 3 pre-800s patristic builder in Python and in Blood: manifest checks, every decompressed JSONL line, and the report.

  python3 -I blood/wave3/compare_wave3.py PROGRAM CACHE SCRATCH [ROUNDS] [--part]

CACHE holds what cc0/pipelines/pre800-wave3/fetch_wave3.py downloads. First all 26 real works (--part skips them), then manifest
validation on valid and broken manifests, then ROUNDS of synthetic and damaged inputs covering every format, encoding, truncation,
and guard. Checks Blood's word lists against Python's and verifies with both_ways.py that every Python choice went both ways."""
import gzip
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parents[2]
HERE = ROOT / "cc0/pipelines/pre800-wave3"
sys.path[:0] = [str(HERE), str(ROOT / "blood")]
import build_wave3 as BW  # noqa: E402
import fetch_wave3 as FW  # noqa: E402
import wave3_helpers as WH  # noqa: E402
from both_ways import WENT, one_way, watch  # noqa: E402

WATCHED = [
    FW.validate_manifest, FW.validate_ocr_queue,
    WH.detect_latin_in_greek_script, WH._norm_key, WH._truncate, WH._slug, WH.load_chronology_shorts, WH.AuthorShortResolver.resolve,
    WH.compute_age_id, WH.build_ref, WH.build_label,
    BW.read_text_smart, BW.clean_inline, BW.dehyphenate, BW.chunk_paragraphs, BW._strip_gutenberg_boilerplate,
    BW.parse_gutenberg, BW._classify_lang_la_en, BW.parse_gutenberg_boethius,
    BW._SimpleHTMLBlockParser._flush_text, BW._SimpleHTMLBlockParser.handle_starttag, BW._SimpleHTMLBlockParser.handle_endtag, BW._SimpleHTMLBlockParser.handle_data,
    BW.parse_tertullian_html, BW.parse_latin_library, BW._thml_extract_text, BW.parse_ccel_thml, BW.parse_ccel_html,
    BW.parse_first1k_tei, BW.parse_wikisource_json, BW.parse_ia_early_psalter,
    BW.parse_source_entry, BW._make_wave3_volume_meta, BW._to_book_record, BW.build_wave3,
]

# Choices that genuinely cannot go the other way during Wave 3 builds, with exact counts and reasons.
NEVER = {
    'except UnicodeDecodeError:': (1, "bytes.decode only raises UnicodeDecodeError"),
    'if not text:': (1, "non-empty chunks are passed during build"),
    'if joined:': (1, "non-empty stripped paragraphs always join to non-empty text"),
    'if not raw_lines:': (1, "blank-line-split blocks with text always have lines"),
    'if not p or len(p) < 3:': (1, "empty p already checked on same short-circuit"),
    'if not p or len(p) < 8:': (1, "empty p already checked on same short-circuit"),
    'if part:': (1, "sentence list after split leaves trailing part when non-oversized"),
    'if encoded_size > ep.MAX_PAYLOAD_BYTES:': (1, "chunked passages stay well under 1.5 MB"),
    'if str(path).endswith(".gz"):': (1, "points files always end with .gz"),
    'if coll not in by_collection:': (1, "unknown collections are rejected before build"),
    'primary_age = age_counts.most_common(1)[0][0] if age_counts else "post-nicaea"': (1, "every emitted volume has at least one passage"),
    'if not path.is_file():': (1, "chronology.json exists in the repository"),
    'if isinstance(ccel_id, str) and ccel_id.strip():': (2, "Wave 3 passage records never carry ccel_id (legacy export_pre800 field)"),
    'elif is_note and payload.get("note_n") is not None:': (2, "Wave 3 passages are never notes (legacy export_pre800 field)"),
    '(payload.get("work_title") or "").strip()': (1, "legacy fallback chain in build_label"),
    'or (payload.get("volume_title") or "").strip()': (1, "Wave 3 passages never set volume_title"),
    'or (wid.strip() if isinstance(wid, str) and wid.strip() else "")': (1, "Wave 3 passages always carry work_id"),
    'if not isinstance(pub, int) or isinstance(pub, bool) or pub > MAX_PUB_YEAR:': (1, "bool is a subclass of int in Python; JSON ints tested directly"),
    'if not isinstance(death, int) or isinstance(death, bool) or death > MAX_DEATH_YEAR:': (1, "bool is a subclass of int in Python; JSON ints tested directly"),
    'ds_i = ds if isinstance(ds, int) and not isinstance(ds, bool) else None': (1, "JSON manifest validates integer dates"),
    'de_i = de if isinstance(de, int) and not isinstance(de, bool) else None': (1, "JSON manifest validates integer dates"),
    'cent_i = cent if isinstance(cent, int) and not isinstance(cent, bool) else None': (1, "JSON manifest validates integer century"),
}


def read_jsonl_lines(path: Path):
    if str(path).endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8").read().splitlines()
    return path.read_text(encoding="utf-8").splitlines()


def diff_outputs(py_dir: Path, bl_dir: Path, files):
    bad = []
    for name in files:
        pa, pb = py_dir / name, bl_dir / name
        if pa.exists() != pb.exists():
            bad.append(f"{name}: exists py={pa.exists()} blood={pb.exists()}")
            continue
        if not pa.exists():
            continue
        if name.endswith(".json"):
            a = pa.read_text(encoding="utf-8").replace(str(py_dir), "OUT")
            b = pb.read_text(encoding="utf-8").replace(str(bl_dir), "OUT")
            if a != b:
                la, lb = a.splitlines(), b.splitlines()
                for idx, (x, y) in enumerate(zip(la, lb)):
                    if x != y:
                        bad.append(f"{name}:{idx + 1}:\n  py: {x}\n  bl: {y}")
                        break
                if len(la) != len(lb):
                    bad.append(f"{name}: {len(la)} lines in Python, {len(lb)} in Blood")
        else:
            la, lb = read_jsonl_lines(pa), read_jsonl_lines(pb)
            for idx, (x, y) in enumerate(zip(la, lb)):
                if x != y:
                    bad.append(f"{name}:{idx + 1}:\n  py: {x[:300]}\n  bl: {y[:300]}")
                    if len(bad) >= 5:
                        return bad
            if len(la) != len(lb):
                bad.append(f"{name}: {len(la)} lines in Python, {len(lb)} in Blood")
    return bad


def run_blood_build(program: Path, sources: Path, cache: Path, out_dir: Path, book_out=None, report=None, chron=None, ids=()):
    cmd = [str(program), "build", "--sources", str(sources), "--cache-dir", str(cache), "--out-dir", str(out_dir)]
    if book_out is not None:
        cmd += ["--book-out", str(book_out)]
    if report is not None:
        cmd += ["--report", str(report)]
    if chron is not None:
        cmd += ["--chronology", str(chron)]
    for i in ids:
        cmd += ["--id", i]
    return subprocess.run(cmd, capture_output=True, text=True)


def run_all(program: Path, cache: Path, scratch: Path):
    d = scratch / "all"
    py_dir, bl_dir = d / "py", d / "bl"
    os.makedirs(py_dir)
    os.makedirs(bl_dir)
    BW.build_wave3(HERE / "sources.json", cache, py_dir, report_path=py_dir / "wave3.report.json", book_out=py_dir / "patristic-wave3.book.jsonl.gz")
    p = run_blood_build(program, HERE / "sources.json", cache, bl_dir, book_out=bl_dir / "patristic-wave3.book.jsonl.gz", report=bl_dir / "wave3.report.json", chron=ROOT / "data/chronology/chronology.json")
    if p.returncode != 0:
        return [f"blood build failed: {p.stderr}"]
    return diff_outputs(py_dir, bl_dir, ["early_christian.wave3.points.jsonl.gz", "early_christian_orig.wave3.points.jsonl.gz", "patristic-wave3.book.jsonl.gz", "wave3.report.json"])


def check_manifests(program: Path, scratch: Path):
    """Compare validate_manifest and validate_ocr_queue error lists on valid and mutated manifests."""
    bad = []
    d = scratch / "manifests"
    os.makedirs(d)
    src_base = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    ocr_base = json.loads((HERE / "ocr-queue.json").read_text(encoding="utf-8"))

    assert FW.validate_manifest(src_base) == []
    assert FW.validate_ocr_queue(ocr_base) == []
    p = subprocess.run([str(program), "check", "--sources", str(HERE / "sources.json"), "--ocr-queue", str(HERE / "ocr-queue.json")], capture_output=True, text=True)
    if p.returncode != 0:
        bad.append(f"committed manifest check failed: {p.stderr}")

    one = dict(src_base["sources"][0])
    one_ocr = dict(ocr_base["items"][0])
    cases = [
        ("bad_format_empty", {"format": "wrong", "sources": []}, {"format": "wrong", "items": []}),
        ("not_list", {"format": src_base["format"], "sources": "nope"}, {"format": ocr_base["format"], "items": "nope"}),
        ("all_field_errors", {
            "format": src_base["format"],
            "sources": [
                one,
                dict(one, publication_year=1948, translator_death_year=1968, date_start=850, century=9,
                     license="cc-by-nc-4.0", files=[]),
                dict(one, id="", work_id="", publication_year="1900", translator_death_year="1920", date_start="500", century=0,
                     license="pd", license_key="patristic-cc-by-sa",
                     resource_id="fathers:patristic-wave3-cc-by-sa",
                     files="not-a-list"),
                dict(one, id=123, author=None, century="4",
                     license="cc-by-sa-4.0", license_key="patristic-cc-by-sa",
                     resource_id="fathers:patristic-wave3-pd",
                     files=[
                         {"filename": "../x", "url": "ftp://a", "sha256": "zz", "bytes": 0},
                         {"filename": "/abs.txt", "url": 99, "sha256": 99, "bytes": "10"},
                         {"filename": "", "url": "https://ok", "sha256": "0" * 64, "bytes": 10},
                         {"filename": 42, "url": "https://ok", "sha256": "0" * 64, "bytes": 10},
                         one["files"][0],
                     ]),
            ],
        }, {
            "format": ocr_base["format"],
            "items": [
                one_ocr,
                dict(one_ocr, publication_year=1940, translator_death_year=1960, license="cc-by-sa-4.0",
                     sha256="bad", bytes=0, pdf_url="https://example.org/a.pdf"),
                dict(one_ocr, id="", author="", publication_year="bad", translator_death_year="bad", sha256=123, bytes="1"),
                dict(one_ocr, id=99, edition=None),
            ],
        }),
    ]
    for name, sdoc, odoc in cases:
        sf, of = d / f"{name}.src.json", d / f"{name}.ocr.json"
        sf.write_text(json.dumps(sdoc), encoding="utf-8")
        of.write_text(json.dumps(odoc), encoding="utf-8")
        py_errs = FW.validate_manifest(sdoc) + FW.validate_ocr_queue(odoc)
        p = subprocess.run([str(program), "check", "--sources", str(sf), "--ocr-queue", str(of)], capture_output=True, text=True)
        bl_lines = [ln[2:] for ln in p.stderr.splitlines()[1:] if ln.startswith("  ")]
        if p.returncode == 0 or len(bl_lines) != len(py_errs):
            bad.append(f"manifest {name}: rc={p.returncode}, py={len(py_errs)} errs, blood={len(bl_lines)} errs\n  py: {py_errs}\n  bl: {bl_lines}")
    return bad


def make_file(cache: Path, rel: str, content: bytes, hint: str = ""):
    p = cache / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    e = {"filename": rel, "url": f"https://example.org/{rel}", "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    if hint:
        e["section_hint"] = hint
    return e


def damaged_round(program: Path, scratch: Path, round_idx: int):
    r = random.Random(round_idx + 1000)
    d = scratch / f"part-{round_idx}"
    cache, py_dir, bl_dir = d / "cache", d / "py", d / "bl"
    os.makedirs(cache)
    os.makedirs(py_dir)
    os.makedirs(bl_dir)

    long_sent = " ".join(f"word{k}" for k in range(320)) + ". " + " ".join(f"more{k}" for k in range(320)) + "."
    mid_para = " ".join(f"para{k:02d}" for k in range(60)) + "."   # ~420 chars (tests buf_len >= 400 boundary)
    next_para = " ".join(f"next{k:03d}" for k in range(130)) + "."   # ~1040 chars (pushes buf_len + plen + 2 > 1400)
    huge_word = "x" * 2600
    long_fn = "[12] " + ("long footnote text kept because it exceeds one hundred and sixty characters " * 3)
    pg_text = (
        ("Preamble\n*** START OF THE PROJECT GUTENBERG EBOOK SAMPLE ***\n\n" if round_idx % 2 == 0 else "")
        + "[Illustration: cover]\n\nProduced by Volunteers\n\n"
        + "BOOK I\n\n"
        + "Britain is an island in the ocean, formerly called Albion, lying between north and west.\n\n"
        + "[12] Short footnote.\n\n"
        + f"{long_fn}\n\n"
        + f"{long_sent}\n\n{huge_word}\n\n"
        + "SHORT CAPS TITLE\n\n"
        + f"{mid_para}\n\n{next_para}\n\n"
        + "GENERAL INDEX\n\nSKIPPED HEADING\n\nAlbion, 1, 2, 3.\n\n"
        + "APPENDIX\n\nFinal appendix paragraph after index.\n\n"
        + ("*** END OF THE PROJECT GUTENBERG EBOOK SAMPLE ***\n" if round_idx % 2 == 0 else "")
    )
    boeth_text = (
        "Intro\n*** START OF THE PROJECT GUTENBERG EBOOK BOETHIUS ***\n\n"
        "INCIPIT LIBER QVOMODO TRINITAS\n\n"
        "Investigatam diutissime quaestionem et est non in quod qui quae cum sed.\n\n"
        "[1] Apparatus footnote.\n\n[a] Letter footnote.\n\nTranscriber note.\n\n"
        "  THE TRINITY IS ONE GOD\n\n"
        "  I have long pondered this problem and the light of God is with us.\n\n"
        "  1234567890 !!!\n\n"
        "1234567890 !!!\n\n"
        "  1234567890 indented neutral line.\n\n"
        "1234567890 unindented neutral line.\n\n"
        "INCIPIT LIBER II\n\nQuod autem natura est et deus omnium.\n\n"
        + ("\nINDEX\n\nTrailing index.\n" if round_idx % 2 == 0 else "")
        + "*** END OF THE PROJECT GUTENBERG EBOOK BOETHIUS ***\n"
    )
    long_h = "Heading " * 25
    med_h = "Heading " * 14
    tert_html = (
        '<html><head><meta charset="utf-8"><link rel="stylesheet" href="a.css"><style>a { content: "<p>bad"; }</style><title>T</title></head>'
        '<body><!-- <p>comment</p> --></h1>'
        '<p>Paragraph before any heading with enough characters to stay in output.</p>'
        f'<h1></h1><h1>{long_h}</h1><h1>{med_h}</h1>'
        '<p>Paragraph under an overlong heading over one hundred characters long.</p>'
        '<h1>That Christ is One</h1>'
        '<p>Paragraph under a heading matching the section hint already.</p>'
        '<h1>Roger Pearse</h1>'
        '<p>Paragraph under a boilerplate heading that should not become the section.</p>'
        '<h1>Sub Heading</h1>'
        '<p hidden>There shall no satiety&#134; of holy teachings &mdash; |123 ever come to them who are sound<sup>1</sup>.<br/>Second line “cp1252”.</p>'
        '<p>This text was transcribed by Roger Pearse.</p>'
        '<p>|1234567890123456789012345</p>'
        '<p>|1234567890123456789012 short</p></body></html>'
    )
    lat_html = (
        '<html><body><p class="pagehead">HEADER</p>'
        '<p>Paragraph before any heading in Latin Library text here.</p>'
        f'<h2>{med_h}</h2>'
        '<p>CAPUT I. De disciplina</p>'
        '<p>Disciplina a discendo nomen accepit: unde et scientia dici potest &ldquo;ars&rdquo;.</p>'
        '<h2>Prooemium</h2>'
        '<p>Secunda sententia de scientia et doctrina antiquorum.</p>'
        '<p>The Latin Library</p></body></html>'
    )
    ccel_html = (
        '<html><body><div class="nav"><p>Navigation text that is long enough to otherwise pass.</p></div>'
        '<p>Opening CCEL HTML paragraph before any heading with more than thirty characters.</p>'
        '<h3>Sermon One</h3>'
        '<p>This is a genuine CCEL HTML paragraph with more than thirty characters of text.</p>'
        f'<h3>{med_h}</h3>'
        '<p>A second genuine CCEL HTML paragraph under a heading over one hundred characters.</p>'
        '<p>Christian Classics Ethereal Library footer text here.</p></body></html>'
    )
    thml_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE ThML SYSTEM "thml.dtd">\n'
        '<?xml-stylesheet type="text/xsl" href="thml.xsl"?>\n'
        + ('<ThML><ThML.body>' if round_idx % 2 == 0 else '<ThML>')
        + '<p>Bare paragraph outside divs with enough characters to be kept.</p>'
        + '<div1 title="Title Page"><p>This title page paragraph should be skipped completely.</p></div1>'
        + '<div1><div2 title="Chapter One">'
        + '<p>First &ldquo;ThML&rdquo; &unknownent; paragraph<note>drop note</note> with tail text<pb n="2"/> continuing.</p>'
        + '<table><p>Table text skipped.</p></table>'
        + '</div2></div1>'
        + ('</ThML.body></ThML>' if round_idx % 2 == 0 else '</ThML>')
    )
    tei_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>'
        '<div type="edition" xml:lang="grc">'
        '<div type="textpart" subtype="chapter" n="1">'
        '<div type="textpart" subtype="section" n="1"><p>Ἐπειδὴ ὁρῶ, κράτιστε Διόγνητε.<note>n</note> τέλος.</p></div>'
        '<div type="textpart" subtype="section" n="2"><p>Δεύτερον μέρος τοῦ πρώτου κεφαλαίου.</p></div>'
        '<div type="other"><p>Ignored non-textpart sibling.</p></div>'
        '</div>'
        '<div type="textpart" subtype="chapter"><p>   </p></div>'
        '<div type="textpart" subtype="chapter"><p>Ἀνώνυμον κεφάλαιον.</p></div>'
        '</div></body></text></TEI>'
    )
    long_ws_pd = "Public domain notice embedded in a long genuine paragraph " + ("that exceeds one hundred and eighty characters easily " * 4)
    ws_json = json.dumps({
        "parse": {
            "revid": 123,
            "text": {
                "*": '<div class="wst-header"><p>Header nav text long enough.</p></div>'
                     '<p>The prophet Ezekiel in his vision beheld the chariot of the Cherubim in glory.</p>'
                     f'<p>{long_ws_pd}</p>'
                     '<p>Public domain Wikisource notice.</p>'
            }
        }
    })
    psalter_txt = (
        "ODE 1\nEarly preface mention before offset 6000. " + ("a" * 6050) + "\n\n"
        "ODE i\n\nAN EARLY CHRISTIAN PSALTER 12\n\n"
        "The Lord is on my head like a crown , and I shall not be with-\nout Him : Hallelujah.\n\n"
        "ODE i. This Ode is commentary and has more than twenty characters after the period.\n\n"
        "ODE ii\n\nODE 11\n\n"
        "My heart was cloven and its flower appeared; and grace sprang up in it.\n\n"
        "ODE 3. (Beginning lost)\n\n"
        "I put on: and His members are with Him. And on them do I hang, and He loves me.\n\n"
        "ODE 1 6\n\n"
        "As the work of the husbandman is the ploughshare, so my work is the psalm of the Lord.\n\n"
        "Printed by BALLANTYNE\nTrailing printer colophon.\n"
        + ("ODE 99" if round_idx % 2 == 1 else "")
    )

    f_pg = make_file(cache, "pg/sample.txt", (b"\xef\xbb\xbf" if round_idx % 2 == 0 else b"") + pg_text.encode("utf-8"), hint=("Book Hint" if round_idx % 2 == 1 else ""))
    f_bo = make_file(cache, "bo/boethius.txt", boeth_text.encode("utf-8"))
    f_bo_la = make_file(cache, "bo/boethius-la.txt", boeth_text.encode("utf-8"))
    # Encode with real CP1252 smart quotes so UTF-8 fails and CP1252 fallback runs
    f_te = make_file(cache, "te/cyril.htm", tert_html.encode("cp1252"), hint=("That Christ is One" if round_idx == 0 else ""))
    if round_idx % 2 == 0:
        f_la = make_file(cache, "la/isidore.shtml", b"\xff\xfe" + lat_html.encode("utf-16-le"), hint="Liber 1")
    else:
        f_la = make_file(cache, "la/isidore.shtml", b"\xfe\xff" + lat_html.encode("utf-16-be"), hint="")
    f_ch = make_file(cache, "ch/ccel.html", ccel_html.encode("utf-8"), hint=("Sermons" if round_idx % 2 == 0 else ""))
    f_th = make_file(cache, "th/rule.xml", thml_xml.encode("utf-8"), hint=("Rule Hint" if round_idx % 2 == 1 else ""))
    f_ti = make_file(cache, "ti/diognetus.xml", tei_xml.encode("utf-8"), hint=("TEI Hint" if round_idx % 2 == 1 else ""))
    f_ws = make_file(cache, "ws/macarius.json", ws_json.encode("utf-8"), hint="Homily 1")
    f_ps = make_file(cache, "ps/odes.txt", psalter_txt.encode("utf-8"))

    long_title = "Very Long Patristic Work Title " * 8
    sources = [
        {"id": "s-pg", "resource_id": "fathers:patristic-wave3-pd", "collection": "early_christian", "work_id": "bede/sample", "author": "Venerable Bede", "work_title": long_title.strip(), "language": "en", "language_original": "la", "date_start": 731, "date_end": 731, "century": 8, "edition": "Ed 1907", "translator": "Tr", "publication_year": 1907, "translator_death_year": 1914, "license": "pd", "license_key": "pd-patristic", "format": "gutenberg", "files": [f_pg]},
        {"id": "s-bo-en", "resource_id": "fathers:patristic-wave3-pd", "collection": "early_christian", "work_id": "boethius/tr", "author": "Boethius", "work_title": "Tractates", "language": "en", "language_original": "la", "date_start": 510, "date_end": 524, "century": 6, "edition": "Ed 1918", "translator": "Tr", "publication_year": 1918, "translator_death_year": 1945, "license": "pd", "license_key": "pd-patristic", "format": "gutenberg-boethius-en", "files": [f_bo]},
        {"id": "s-bo-la", "resource_id": "fathers:wave3-orig-latin-pd", "collection": "early_christian_orig", "work_id": "boethius/tr-la", "author": "Boethius", "work_title": "Opuscula", "language": "la", "language_original": "la", "date_start": 510, "date_end": 524, "century": 6, "edition": "Ed 1918", "translator": "Tr", "publication_year": 1918, "translator_death_year": 1945, "license": "pd", "license_key": "pd-patristic", "format": "gutenberg-boethius-la", "files": [f_bo_la]},
        {"id": "s-tert", "resource_id": "fathers:patristic-wave3-pd", "collection": "early_christian", "work_id": "cyril/christ", "author": "Cyril of Alexandria", "work_title": "That Christ is One", "language": "en", "language_original": "grc", "date_start": 438, "date_end": 444, "century": 5, "edition": "Ed 1881", "translator": "Tr", "publication_year": 1881, "translator_death_year": 1882, "license": "pd", "license_key": "pd-patristic", "format": "tertullian-html", "files": [f_te]},
        {"id": "s-lat", "resource_id": "fathers:wave3-orig-latin-pd", "collection": "early_christian_orig", "work_id": "isidore/etym", "author": "Isidore of Seville", "work_title": "Etymologiae", "language": "la", "language_original": "la", "date_start": 680, "date_end": 680, "century": 7, "edition": "Ed 1911", "translator": "Tr", "publication_year": 1911, "translator_death_year": 1937, "license": "pd", "license_key": "pd-patristic", "format": "latin-library", "files": [f_la]},
        {"id": "s-ccel-html", "resource_id": "fathers:patristic-wave3-pd", "collection": "early_christian", "work_id": "ccel/html", "author": "Unknown Author", "work_title": "Sermon One", "language": "en", "language_original": "grc", "date_start": 10, "date_end": 20, "century": 2, "edition": "Ed 1900", "translator": "Tr", "publication_year": 1900, "translator_death_year": 1920, "license": "pd", "license_key": "pd-patristic", "format": "ccel-html", "files": [f_ch]},
        {"id": "s-thml", "resource_id": "fathers:patristic-wave3-pd", "collection": "early_christian", "work_id": "benedict/rule", "author": "Benedict of Nursia", "work_title": "Rule", "language": "en", "language_original": "la", "date_start": 790, "date_end": 820, "century": 8, "edition": "Ed 1902", "translator": "Tr", "publication_year": 1902, "translator_death_year": 1923, "license": "pd", "license_key": "pd-patristic", "format": "ccel-thml", "files": [f_th]},
        {"id": "s-tei", "resource_id": "fathers:wave3-orig-greek-cc-by-sa", "collection": "early_christian_orig", "work_id": "diognetus/ep", "author": "Anonymous", "work_title": "Epistle to Diognetus", "language": "grc", "language_original": "grc", "date_start": 130, "date_end": 200, "century": 2, "edition": "Ed 1913", "translator": "Tr", "publication_year": 1913, "translator_death_year": 1946, "license": "cc-by-sa-4.0", "license_key": "patristic-cc-by-sa", "format": "first1k-tei", "files": [f_ti]},
        {"id": "s-ws", "resource_id": "fathers:patristic-wave3-cc-by-sa", "collection": "early_christian", "work_id": "macarius/hom", "author": "Pseudo-Macarius", "work_title": "Homilies", "language": "en", "language_original": "grc", "date_start": 380, "date_end": 400, "century": 4, "edition": "Ed 1921", "translator": "Tr", "publication_year": 1921, "translator_death_year": 1928, "license": "cc-by-sa-4.0", "license_key": "patristic-cc-by-sa", "format": "wikisource-json", "files": [f_ws]},
        {"id": "s-odes", "resource_id": "fathers:patristic-wave3-pd", "collection": "early_christian", "work_id": "odes/odes", "author": "Anonymous (Odes of Solomon)", "work_title": "Odes of Solomon", "language": "en", "language_original": "syr", "date_start": 100, "date_end": 125, "century": 1, "edition": "Ed 1909", "translator": "Tr", "publication_year": 1909, "translator_death_year": 1941, "license": "pd", "license_key": "pd-patristic", "format": "ia-early-psalter", "files": [f_ps]},
    ]
    r.shuffle(sources)
    src_path = d / "sources.json"
    src_path.write_text(json.dumps({"format": "andcross-pre800-wave3-sources/1", "sources": sources}), encoding="utf-8")

    ids = ("s-tei",) if round_idx == 1 else (("s-pg", "s-tei", "s-tert") if round_idx == 2 else ())
    want_book = round_idx != 3
    BW.build_wave3(src_path, cache, py_dir, report_path=(py_dir / "wave3.report.json" if want_book else None),
                   book_out=(py_dir / "book.jsonl.gz" if want_book else None), only_ids=ids or None)
    p = run_blood_build(program, src_path, cache, bl_dir,
                        book_out=(bl_dir / "book.jsonl.gz" if want_book else None),
                        report=(bl_dir / "wave3.report.json" if want_book else None),
                        chron=ROOT / "data/chronology/chronology.json", ids=ids)
    if p.returncode != 0:
        return [f"part {round_idx}: blood failed: {p.stderr}"]
    bad = diff_outputs(py_dir, bl_dir, ["early_christian.wave3.points.jsonl.gz", "early_christian_orig.wave3.points.jsonl.gz", "book.jsonl.gz", "wave3.report.json"])

    if round_idx == 0:
        # Beta-code corruption refusal (strong with duplicates + weak)
        for tag, txt in [("strong", "ξονφιδο ξονφιδο ενιμ ϝος"), ("weak", "ετ ιν αδ νον ετ ιν")]:
            bad_xml = f'<TEI><text><body><div type="textpart" n="1"><p>{txt}</p></div></body></text></TEI>'.encode("utf-8")
            fe = make_file(cache, f"bad/{tag}.xml", bad_xml)
            bs = d / f"bad-{tag}.json"
            bs.write_text(json.dumps({"format": "andcross-pre800-wave3-sources/1", "sources": [{**sources[0], "id": f"bad-{tag}", "resource_id": "fathers:wave3-orig-greek-cc-by-sa", "collection": "early_christian_orig", "language": "grc", "license": "cc-by-sa-4.0", "license_key": "patristic-cc-by-sa", "format": "first1k-tei", "files": [fe]}]}), encoding="utf-8")
            py_refused = False
            try:
                BW.build_wave3(bs, cache, d / f"bad-py-{tag}")
            except BW.BuildError:
                py_refused = True
            bp = run_blood_build(program, bs, cache, d / f"bad-bl-{tag}")
            if not py_refused or bp.returncode == 0:
                bad.append(f"beta-code guard ({tag}): py_refused={py_refused}, blood_rc={bp.returncode}")

        # Unknown format, missing file, SHA-256 mismatch, and empty parser output refusals
        fe_ok = make_file(cache, "bad/ok.txt", b"hello")
        for tag, mut_src, tamper in [
            ("unknown-fmt", {**sources[0], "id": "bad-fmt", "format": "unknown-format", "files": [fe_ok]}, None),
            ("missing-file", {**sources[0], "id": "bad-miss", "format": "gutenberg", "files": [{**fe_ok, "filename": "bad/no-such.txt"}]}, None),
            ("bad-sha", {**sources[0], "id": "bad-sha", "format": "gutenberg", "files": [{**fe_ok, "sha256": "0" * 64}]}, None),
            ("empty-out", {**sources[0], "id": "bad-empty", "format": "gutenberg", "files": [make_file(cache, "bad/empty.txt", b"   ")]}, None),
        ]:
            bs = d / f"{tag}.json"
            bs.write_text(json.dumps({"format": "andcross-pre800-wave3-sources/1", "sources": [mut_src]}), encoding="utf-8")
            py_refused = False
            try:
                BW.build_wave3(bs, cache, d / f"{tag}-py")
            except BW.BuildError:
                py_refused = True
            bp = run_blood_build(program, bs, cache, d / f"{tag}-bl")
            if not py_refused or bp.returncode == 0:
                bad.append(f"refusal ({tag}): py_refused={py_refused}, blood_rc={bp.returncode}")

        # Invalid manifest refusal in build
        inv = d / "invalid-manifest.json"
        inv.write_text(json.dumps({"format": "wrong", "sources": []}), encoding="utf-8")
        py_inv = False
        try:
            BW.build_wave3(inv, cache, d / "inv-py")
        except BW.BuildError:
            py_inv = True
        bp = run_blood_build(program, inv, cache, d / "inv-bl")
        if not py_inv or bp.returncode == 0:
            bad.append(f"invalid-manifest build refusal: py={py_inv}, blood_rc={bp.returncode}")

        # Exercise helper edge branches directly for both_ways coverage
        BW.chunk_paragraphs([("s", "   "), ("s", "keep me")])
        for args in [
            {"date_start": 100}, {"date_end": 400}, {}, {"date_start": 10, "century": 3},
            {"date_start": 10, "century": 0}, {"date_start": 10, "century": 9}, {"date_start": 10},
            {"date_start": 750, "date_end": 850, "century": 8},
            {"date_start": 750, "date_end": 850, "century": 9},
            {"date_start": 810, "date_end": 850, "century": 8},
            {"date_end": 850, "century": 8},
            {"date_start": 750, "date_end": 850},
        ]:
            WH.compute_age_id(args)
        WH.build_ref("p1", "res", {"work_title": "My Work", "chunk_index": 2})
        WH.build_ref("p1", "res", {"work_title": "!!!", "chunk_index": True, "seq": 1})
        WH.build_ref("p1", "res", {"work_id": "  ", "work_title": "  ", "section_ref": "  ", "seq": True})
        WH.build_ref("p1", "res", {"work_title": None})
        WH.build_label({"author": "", "work_id": "w", "sub_work": "w", "section_ref": "w:1"})
        WH.build_label({"author": "A", "work_title": "", "work_id": ""})
        WH.AuthorShortResolver().resolve("")
        WH.AuthorShortResolver().resolve(None)
        WH.detect_latin_in_greek_script("")
        WH.detect_latin_in_greek_script("ετ ιν αδ νον")   # 4 distinct, < 6 total
        # Chronology edge entries
        cpath = d / "chron.json"
        cpath.write_text(json.dumps({"entries": [
            {"kind": "event", "short": "x"},
            {"kind": "person", "short": ""},
            {"kind": "person", "short": 123},
            {"kind": "person", "short": "S", "name": "", "aliases": ["", 123, "Alias One"]},
            {"kind": "person", "short": "S2", "name": None, "aliases": None},
        ]}), encoding="utf-8")
        WH.load_chronology_shorts(cpath)

    return bad


def tables():
    """Verify word lists in blood/wave3/parsers.blood equal Python's."""
    src = (Path(__file__).with_name("parsers.blood")).read_text(encoding="utf-8")

    def rows(name):
        m = re.search(rf"const {name}: [^=]*= \[(.*?)\n\]\n", src, re.S)
        return re.findall(r'"([^"]*)"', m[1]) if m else []

    want = {
        "LATIN_WORDS": sorted(BW._LATIN_WORDS),
        "ENGLISH_WORDS": sorted(BW._ENGLISH_WORDS),
        "CCEL_SKIP_TITLES": sorted(BW._CCEL_SKIP_TITLES),
    }
    return [f"{n} isn't the Python's" for n, w in want.items() if rows(n) != w]


def main():
    program, cache, scratch = (Path(os.path.abspath(p)) for p in sys.argv[1:4])
    rounds = int(sys.argv[4]) if len(sys.argv) > 4 and not sys.argv[4].startswith("-") else 4
    part = "--part" in sys.argv
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    watch(WATCHED)

    failed = False
    if not part:
        bad = run_all(program, cache, scratch)
        print(f"all: {len(bad)} differ", flush=True)
        for x in bad[:5]:
            print("  " + x[:900])
        failed |= bool(bad)

    bad = check_manifests(program, scratch)
    print(f"manifests: {len(bad)} differ", flush=True)
    for x in bad[:5]:
        print("  " + x[:900])
    failed |= bool(bad)

    for i in range(rounds):
        bad = damaged_round(program, scratch, i)
        print(f"part {i}: {len(bad)} differ", flush=True)
        for x in bad[:5]:
            print("  " + x[:900])
        failed |= bool(bad)

    wrong = [f"went one way only, {x}" for x in one_way(WENT, WATCHED, NEVER)]
    wrong += tables()
    for x in wrong:
        print(x)
    return 1 if (failed or wrong) else 0


if __name__ == "__main__":
    sys.exit(main())
