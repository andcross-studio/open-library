#!/usr/bin/env python3
"""Track 3B: 18th–19th Century Awakenings, Reference Classics & Pre-1931 Worldwide-PD Wave.

Dedicated ingestion CLI built on `cc0/pipelines/historic-books/` shared modules.
Enforces strict dual-jurisdiction Worldwide Public Domain rules with zero exceptions:
  - US publication <= 1930 (both orig_pub_year and edition pub_year <= 1930)
  - EU/UK 70 years p.m.a.: author_death_year <= 1955 AND translator/editor death_year <= 1955
  - Zero copyright traps (Chambers estate, Lewis, Bonhoeffer, Nee, Taylor 1912 Thérèse,
    post-1930 Kierkegaard/Barth/Bavinck, R. M. French, Stewart Schleiermacher, etc.)
  - Canonical `age_id` from `data/chronology/ages.ts` (`reformation`, `awakenings`, `pentecostal`)
  - Canonical `stream_id` and `streams` tags on every work and emitted passage
  - Verifies Matthew Henry's Commentary on the Whole Bible covers ALL 66 Bible books (fixing legacy partial SWORD ingests!)

Subcommands:
  verify         Verify manifest Worldwide-PD & metadata rules offline.
  fetch          Download raw sources & verify pinned SHA-256 / byte lengths.
  pin            Download raw sources & pin exact SHA-256 / byte lengths into manifest.
  build          Parse, hygiene-check, verify Matthew Henry 66/66 books, and emit
                 normalized JSONL.gz (`early_christian` points + `andcross-book/1`),
                 SQLite catalog index, `matthew_henry_66_verification.json`, and `ingest_report.json`.
  verify-mhc66   Standalone verification of Matthew Henry 66-book completeness on built points.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ingest import (  # noqa: E402
    download_entry,
    git_head_info,
    load_manifest,
    sha256_file,
    source_local_path,
)
from licensing import LicensingError, assert_clean_manifest  # noqa: E402
from normalize import (  # noqa: E402
    build_andcross_book_records,
    build_early_christian_points,
    write_jsonl_gz,
)
from parsers import parse_source  # noqa: E402

DEFAULT_MANIFEST = HERE / "sources_awakenings_c18_c19.json"
DEFAULT_OCR_QUEUE = HERE / "ocr_queue_awakenings_c18_c19.json"
DEFAULT_SOURCES_DIR = Path(
    os.environ.get(
        "ANDCROSS_AWAKENINGS_SOURCES",
        str(HERE / ".data" / "sources-awakenings-c18-c19"),
    )
)
DEFAULT_OUT_DIR = Path(
    os.environ.get(
        "ANDCROSS_AWAKENINGS_OUT",
        str(HERE / ".data" / "inputs-awakenings-c18-c19"),
    )
)

# Canonical 66 Protestant Bible books mapped from CCEL Matthew Henry ThML div1 IDs / titles -> OSIS book code.
# Specifically includes ALL 16 numbered books that were missing in legacy SWORD MHC ingests:
#   2Sa, 1Ki, 2Ki, 1Ch, 2Ch, 1Co, 2Co, 1Th, 2Th, 1Ti, 2Ti, 1Pe, 2Pe, 1Jn, 2Jn, 3Jn.
CANONICAL_66_BOOKS: Tuple[Tuple[str, str], ...] = (
    # Old Testament (39)
    ("Gen", "Genesis"),
    ("Exod", "Exodus"),
    ("Lev", "Leviticus"),
    ("Num", "Numbers"),
    ("Deut", "Deuteronomy"),
    ("Josh", "Joshua"),
    ("Judg", "Judges"),
    ("Ruth", "Ruth"),
    ("1Sam", "1 Samuel"),
    ("2Sam", "2 Samuel"),
    ("1Kgs", "1 Kings"),
    ("2Kgs", "2 Kings"),
    ("1Chr", "1 Chronicles"),
    ("2Chr", "2 Chronicles"),
    ("Ezra", "Ezra"),
    ("Neh", "Nehemiah"),
    ("Esth", "Esther"),
    ("Job", "Job"),
    ("Ps", "Psalms"),
    ("Prov", "Proverbs"),
    ("Eccl", "Ecclesiastes"),
    ("Song", "Song of Solomon"),
    ("Isa", "Isaiah"),
    ("Jer", "Jeremiah"),
    ("Lam", "Lamentations"),
    ("Ezek", "Ezekiel"),
    ("Dan", "Daniel"),
    ("Hos", "Hosea"),
    ("Joel", "Joel"),
    ("Amos", "Amos"),
    ("Obad", "Obadiah"),
    ("Jonah", "Jonah"),
    ("Mic", "Micah"),
    ("Nah", "Nahum"),
    ("Hab", "Habakkuk"),
    ("Zeph", "Zephaniah"),
    ("Hag", "Haggai"),
    ("Zech", "Zechariah"),
    ("Mal", "Malachi"),
    # New Testament (27)
    ("Matt", "Matthew"),
    ("Mark", "Mark"),
    ("Luke", "Luke"),
    ("John", "John"),
    ("Acts", "Acts"),
    ("Rom", "Romans"),
    ("1Cor", "1 Corinthians"),
    ("2Cor", "2 Corinthians"),
    ("Gal", "Galatians"),
    ("Eph", "Ephesians"),
    ("Phil", "Philippians"),
    ("Col", "Colossians"),
    ("1Thess", "1 Thessalonians"),
    ("2Thess", "2 Thessalonians"),
    ("1Tim", "1 Timothy"),
    ("2Tim", "2 Timothy"),
    ("Titus", "Titus"),
    ("Phlm", "Philemon"),
    ("Heb", "Hebrews"),
    ("Jas", "James"),
    ("1Pet", "1 Peter"),
    ("2Pet", "2 Peter"),
    ("1John", "1 John"),
    ("2John", "2 John"),
    ("3John", "3 John"),
    ("Jude", "Jude"),
    ("Rev", "Revelation"),
)

# Map CCEL mhc1..mhc6 (volume_index, div1_id) -> canonical OSIS book code
# Note: CCEL uses id="Ez" for BOTH Ezra (in mhc2) and Ezekiel (in mhc4), so disambiguate by work_id/title!
MHC_TITLE_TO_OSIS: Dict[str, str] = {
    "genesis": "Gen",
    "exodus": "Exod",
    "leviticus": "Lev",
    "numbers": "Num",
    "deuteronomy": "Deut",
    "joshua": "Josh",
    "judges": "Judg",
    "ruth": "Ruth",
    "first samuel": "1Sam",
    "1 samuel": "1Sam",
    "second samuel": "2Sam",
    "2 samuel": "2Sam",
    "first kings": "1Kgs",
    "1 kings": "1Kgs",
    "second kings": "2Kgs",
    "2 kings": "2Kgs",
    "first chronicles": "1Chr",
    "1 chronicles": "1Chr",
    "second chronicles": "2Chr",
    "2 chronicles": "2Chr",
    "ezra": "Ezra",
    "nehemiah": "Neh",
    "esther": "Esth",
    "job": "Job",
    "psalms": "Ps",
    "proverbs": "Prov",
    "ecclesiastes": "Eccl",
    "song of solomon": "Song",
    "isaiah": "Isa",
    "jeremiah": "Jer",
    "lamentations": "Lam",
    "ezekiel": "Ezek",
    "daniel": "Dan",
    "hosea": "Hos",
    "joel": "Joel",
    "amos": "Amos",
    "obadiah": "Obad",
    "jonah": "Jonah",
    "micah": "Mic",
    "nahum": "Nah",
    "habakkuk": "Hab",
    "zephaniah": "Zeph",
    "haggai": "Hag",
    "zechariah": "Zech",
    "malachi": "Mal",
    "matthew": "Matt",
    "mark": "Mark",
    "luke": "Luke",
    "john": "John",
    "acts": "Acts",
    "romans": "Rom",
    "first corinthians": "1Cor",
    "1 corinthians": "1Cor",
    "second corinthians": "2Cor",
    "2 corinthians": "2Cor",
    "galatians": "Gal",
    "ephesians": "Eph",
    "philippians": "Phil",
    "colossians": "Col",
    "first thessalonians": "1Thess",
    "1 thessalonians": "1Thess",
    "second thessalonians": "2Thess",
    "2 thessalonians": "2Thess",
    "first timothy": "1Tim",
    "1 timothy": "1Tim",
    "second timothy": "2Tim",
    "2 timothy": "2Tim",
    "titus": "Titus",
    "philemon": "Phlm",
    "hebrews": "Heb",
    "james": "Jas",
    "first peter": "1Pet",
    "1 peter": "1Pet",
    "second peter": "2Pet",
    "2 peter": "2Pet",
    "first john": "1John",
    "1 john": "1John",
    "second john": "2John",
    "2 john": "2John",
    "third john": "3John",
    "3 john": "3John",
    "jude": "Jude",
    "revelation": "Rev",
}

LEGACY_PREVIOUSLY_MISSING_16: Tuple[str, ...] = (
    "2Sam", "1Kgs", "2Kgs", "1Chr", "2Chr",
    "1Cor", "2Cor", "1Thess", "2Thess", "1Tim", "2Tim",
    "1Pet", "2Pet", "1John", "2John", "3John",
)


def verify_matthew_henry_66_books(points_dir: Path) -> Dict[str, Any]:
    """Inspect built Matthew Henry commentary points (vol1-vol6) and verify all 66 Bible books have passages."""
    book_counts: Dict[str, int] = {osis: 0 for osis, _ in CANONICAL_66_BOOKS}
    book_chars: Dict[str, int] = {osis: 0 for osis, _ in CANONICAL_66_BOOKS}
    vol_files = [points_dir / f"henry-mhc-vol{i}.points.jsonl.gz" for i in range(1, 7)]
    missing_files = [str(p) for p in vol_files if not p.exists()]
    if missing_files:
        raise FileNotFoundError(f"Missing Matthew Henry points files: {missing_files}")

    total_passages = 0
    for vf in vol_files:
        with gzip.open(vf, "rt", encoding="utf-8") as fh:
            for line in fh:
                rec = json.loads(line)
                pl = rec.get("payload", {})
                if pl.get("kind") != "passage":
                    continue
                total_passages += 1
                div_titles = pl.get("div_titles") or []
                if not div_titles:
                    continue
                top_title = str(div_titles[0]).strip().lower()
                osis = MHC_TITLE_TO_OSIS.get(top_title)
                if osis:
                    book_counts[osis] += 1
                    book_chars[osis] += len(pl.get("text", ""))

    present = [osis for osis, _ in CANONICAL_66_BOOKS if book_counts[osis] > 0]
    missing = [osis for osis, _ in CANONICAL_66_BOOKS if book_counts[osis] == 0]
    previously_missing_fixed = {b: book_counts[b] for b in LEGACY_PREVIOUSLY_MISSING_16}

    return {
        "total_canonical_books": len(CANONICAL_66_BOOKS),
        "books_present": len(present),
        "books_missing": missing,
        "complete_66_of_66": len(present) == 66 and not missing,
        "total_mhc_passages": total_passages,
        "previously_missing_16_repaired": all(c > 0 for c in previously_missing_fixed.values()),
        "previously_missing_16_counts": previously_missing_fixed,
        "per_book_passages": book_counts,
        "per_book_chars": book_chars,
    }


def write_catalog_sqlite(
    db_path: Path,
    report_works: List[Dict[str, Any]],
    mhc_verification: Optional[Dict[str, Any]] = None,
) -> None:
    """Emit a deterministic SQLite catalog database summarizing every built work and its PD metadata."""
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE works (
                work_id TEXT PRIMARY KEY,
                resource_id TEXT NOT NULL,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                author_short TEXT NOT NULL,
                age_id TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                streams_json TEXT NOT NULL,
                date_start INTEGER NOT NULL,
                date_end INTEGER NOT NULL,
                century INTEGER NOT NULL,
                language TEXT NOT NULL,
                is_original INTEGER NOT NULL,
                orig_pub_year INTEGER NOT NULL,
                pub_year INTEGER NOT NULL,
                author_death_year INTEGER NOT NULL,
                translator_death_year INTEGER,
                editor_death_year INTEGER,
                license TEXT NOT NULL,
                edition TEXT NOT NULL,
                passages INTEGER NOT NULL,
                notes INTEGER NOT NULL,
                scripture_refs INTEGER NOT NULL,
                points_file TEXT NOT NULL,
                points_sha256 TEXT NOT NULL,
                book_file TEXT NOT NULL,
                book_sha256 TEXT NOT NULL
            );
            CREATE TABLE matthew_henry_books (
                osis TEXT PRIMARY KEY,
                book_name TEXT NOT NULL,
                passages INTEGER NOT NULL,
                chars INTEGER NOT NULL
            );
            CREATE INDEX idx_works_age ON works(age_id);
            CREATE INDEX idx_works_stream ON works(stream_id);
            CREATE INDEX idx_works_author ON works(author_short);
            """
        )
        for w in sorted(report_works, key=lambda x: x["work_id"]):
            conn.execute(
                """
                INSERT INTO works VALUES (
                    ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
                )
                """,
                (
                    w["work_id"],
                    w["resource_id"],
                    w["title"],
                    w["author"],
                    w["author_short"],
                    w["age_id"],
                    w["stream_id"] or "",
                    json.dumps(w.get("streams") or [], ensure_ascii=False),
                    int(w["date_start"]),
                    int(w["date_end"]),
                    int(w["century"]),
                    w["language"],
                    1 if w["is_original"] else 0,
                    int(w["orig_pub_year"]),
                    int(w["pub_year"]),
                    int(w["author_death_year"]),
                    w.get("translator_death_year"),
                    w.get("editor_death_year"),
                    w["license"],
                    w["edition"],
                    int(w["passages"]),
                    int(w["notes"]),
                    int(w["scripture_refs"]),
                    w["points_file"],
                    w["points_sha256"],
                    w["book_file"],
                    w["book_sha256"],
                ),
            )
        if mhc_verification:
            name_map = dict(CANONICAL_66_BOOKS)
            for osis, count in mhc_verification["per_book_passages"].items():
                conn.execute(
                    "INSERT INTO matthew_henry_books VALUES (?,?,?,?)",
                    (osis, name_map[osis], int(count), int(mhc_verification["per_book_chars"][osis])),
                )
        conn.commit()
    finally:
        conn.close()


def cmd_verify(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    assert_clean_manifest(manifest, require_explicit_pd_fields=True)
    sources = manifest.get("sources", [])
    missing_hashes = [s["id"] for s in sources if not s.get("sha256") or not s.get("bytes")]
    if args.require_pinned and missing_hashes:
        print(f"ERROR: unpinned sources without sha256/bytes: {missing_hashes}", file=sys.stderr)
        return 1
    print(f"OK: {len(sources)} Track 3B sources verified against strict Worldwide-PD gate (pub<=1930, death<=1955)")
    return 0


def cmd_fetch(args: argparse.Namespace, *, pin: bool = False) -> int:
    manifest_path = Path(args.manifest)
    manifest = load_manifest(manifest_path)
    assert_clean_manifest(manifest, require_explicit_pd_fields=True)
    sources_dir = Path(args.sources_dir)
    only = set(args.only or [])

    fetched_files: Dict[str, Tuple[int, str]] = {}
    for entry in manifest["sources"]:
        if only and entry["id"] not in only and entry["work_id"] not in only:
            continue
        lf = entry["local_file"]
        if lf not in fetched_files:
            dest = download_entry(sources_dir, entry, force=bool(getattr(args, "force", False)))
            sz = dest.stat().st_size
            digest = sha256_file(dest)
            fetched_files[lf] = (sz, digest)
            print(f"  [{entry['id']:38s}] {sz:>10,d} B  sha256={digest[:16]}...  ({lf})")
        else:
            sz, digest = fetched_files[lf]

        if pin:
            entry["bytes"] = sz
            entry["sha256"] = digest
        else:
            exp_hash = entry.get("sha256")
            exp_bytes = entry.get("bytes")
            if exp_hash and exp_hash != digest:
                raise SystemExit(f"SHA-256 mismatch for {entry['id']} ({lf}): expected {exp_hash}, got {digest}")
            if exp_bytes and exp_bytes != sz:
                raise SystemExit(f"Byte-length mismatch for {entry['id']} ({lf}): expected {exp_bytes}, got {sz}")

    if pin:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Pinned {len(fetched_files)} unique raw source files into {manifest_path}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    assert_clean_manifest(manifest, require_explicit_pd_fields=True)
    sources_dir = Path(args.sources_dir)
    out_dir = Path(args.out_dir)
    only = set(args.only or [])
    commit, dirty = git_head_info()

    points_dir = out_dir / "points"
    books_dir = out_dir / "andcross-book"
    points_dir.mkdir(parents=True, exist_ok=True)
    books_dir.mkdir(parents=True, exist_ok=True)

    all_points: List[Dict[str, Any]] = []
    report_works: List[Dict[str, Any]] = []
    total_passages = 0
    total_notes = 0
    total_refs = 0

    for entry in manifest["sources"]:
        if only and entry["id"] not in only and entry["work_id"] not in only:
            continue
        raw_path = source_local_path(sources_dir, entry)
        if not raw_path.exists():
            raise SystemExit(f"Missing cached source {raw_path}; run fetch first.")

        if entry.get("sha256"):
            got_hash = sha256_file(raw_path)
            if got_hash != entry["sha256"]:
                raise SystemExit(f"SHA-256 mismatch on {raw_path}: expected {entry['sha256']}, got {got_hash}")

        blocks = parse_source(raw_path, entry)
        if not blocks:
            raise SystemExit(f"Parser returned 0 blocks for {entry['id']} ({raw_path})")

        points, stats = build_early_christian_points(entry, blocks, strict_hygiene=True)
        book_records, book_meta = build_andcross_book_records(entry, blocks, commit=commit, dirty=dirty)

        p_out = points_dir / f"{entry['work_id']}.points.jsonl.gz"
        p_bytes, p_sha = write_jsonl_gz(p_out, points)

        b_out = books_dir / f"{entry['work_id']}.content.jsonl.gz"
        b_bytes, b_sha = write_jsonl_gz(b_out, book_records)
        (books_dir / f"{entry['work_id']}.meta.json").write_text(
            json.dumps(book_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        stats["points_file"] = str(p_out.name)
        stats["points_bytes"] = p_bytes
        stats["points_sha256"] = p_sha
        stats["book_file"] = str(b_out.name)
        stats["book_bytes"] = b_bytes
        stats["book_sha256"] = b_sha
        report_works.append(stats)

        all_points.extend(points)
        total_passages += stats["passages"]
        total_notes += stats["notes"]
        total_refs += stats["scripture_refs"]
        print(
            f"  OK {entry['work_id']:38s} age={stats['age_id']:11s} stream={stats['stream_id']:17s} "
            f"passages={stats['passages']:6,d} notes={stats['notes']:5,d} refs={stats['scripture_refs']:6,d}"
        )

    mhc_verification: Optional[Dict[str, Any]] = None
    if not only:
        all_points.sort(key=lambda r: r["id"])
        wave_slug = manifest.get("wave", "awakenings-c18-c19")
        combined_path = out_dir / f"{wave_slug}.points.jsonl.gz"
        c_bytes, c_sha = write_jsonl_gz(combined_path, all_points)

        mhc_verification = verify_matthew_henry_66_books(points_dir)
        mhc_path = out_dir / "matthew_henry_66_verification.json"
        mhc_path.write_text(json.dumps(mhc_verification, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not mhc_verification["complete_66_of_66"]:
            raise SystemExit(
                f"Matthew Henry 66-book verification FAILED! Missing books: {mhc_verification['books_missing']}"
            )
        print(
            f"\nVERIFIED Matthew Henry Commentary: {mhc_verification['books_present']}/66 books complete "
            f"({mhc_verification['total_mhc_passages']:,d} passages; all 16 previously missing numbered books repaired!)"
        )

        sqlite_path = out_dir / "awakenings_c18_c19_catalog.sqlite"
        write_catalog_sqlite(sqlite_path, report_works, mhc_verification)
    else:
        combined_path, c_bytes, c_sha = None, 0, ""

    # Include unavailable/OCR-queue summary if present
    unavailable_items: List[Dict[str, Any]] = []
    if DEFAULT_OCR_QUEUE.exists():
        unavailable_items = json.loads(DEFAULT_OCR_QUEUE.read_text("utf-8")).get("queue", [])

    by_age: Dict[str, int] = {}
    by_stream: Dict[str, int] = {}
    for w in report_works:
        by_age[w["age_id"]] = by_age.get(w["age_id"], 0) + 1
        sid = w.get("stream_id") or "unspecified"
        by_stream[sid] = by_stream.get(sid, 0) + 1

    report = {
        "wave": manifest.get("wave", "awakenings-c18-c19"),
        "works_count": len(report_works),
        "total_passages": total_passages,
        "total_notes": total_notes,
        "total_blocks": total_passages + total_notes,
        "total_scripture_refs": total_refs,
        "works_by_age": by_age,
        "works_by_stream": by_stream,
        "matthew_henry_66_complete": bool(mhc_verification and mhc_verification["complete_66_of_66"]),
        "combined_file": combined_path.name if combined_path else None,
        "combined_bytes": c_bytes,
        "combined_sha256": c_sha,
        "unavailable_logged_count": len(unavailable_items),
        "unavailable_logged_ids": [item["id"] for item in unavailable_items],
        "works": report_works,
    }
    report_path = out_dir / "ingest_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nBUILT {len(report_works)} Track 3B works: {total_passages:,d} passages, {total_notes:,d} notes, "
        f"{total_refs:,d} Scripture refs -> {report_path}"
    )
    return 0


def cmd_verify_mhc66(args: argparse.Namespace) -> int:
    points_dir = Path(args.out_dir) / "points"
    res = verify_matthew_henry_66_books(points_dir)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["complete_66_of_66"] else 1


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Track 3B: 18th–19th c. Awakenings & Pre-1931 Worldwide-PD ingestion")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ver = sub.add_parser("verify", help="Verify manifest Worldwide-PD & metadata offline")
    p_ver.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_ver.add_argument("--require-pinned", action="store_true")

    p_fetch = sub.add_parser("fetch", help="Download raw sources and verify SHA-256")
    p_fetch.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_fetch.add_argument("--sources-dir", default=str(DEFAULT_SOURCES_DIR))
    p_fetch.add_argument("--only", nargs="*")
    p_fetch.add_argument("--force", action="store_true")

    p_pin = sub.add_parser("pin", help="Download raw sources and pin SHA-256/bytes into manifest")
    p_pin.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_pin.add_argument("--sources-dir", default=str(DEFAULT_SOURCES_DIR))
    p_pin.add_argument("--only", nargs="*")
    p_pin.add_argument("--force", action="store_true")

    p_build = sub.add_parser("build", help="Build normalized JSONL.gz, SQLite catalog, and verify MHC 66/66")
    p_build.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_build.add_argument("--sources-dir", default=str(DEFAULT_SOURCES_DIR))
    p_build.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_build.add_argument("--only", nargs="*")

    p_mhc = sub.add_parser("verify-mhc66", help="Verify Matthew Henry 66-book completeness on built points")
    p_mhc.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))

    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return cmd_verify(args)
    if args.cmd == "fetch":
        return cmd_fetch(args, pin=False)
    if args.cmd == "pin":
        return cmd_fetch(args, pin=True)
    if args.cmd == "build":
        return cmd_build(args)
    if args.cmd == "verify-mhc66":
        return cmd_verify_mhc66(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
