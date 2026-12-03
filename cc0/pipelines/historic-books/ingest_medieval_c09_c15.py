#!/usr/bin/env python3
"""Track 3C: 9th-15th Century Medieval Core Wave ingestion pipeline.

Reuses the shared `cc0/pipelines/historic-books/` parsers, OSIS Scripture tagger,
strict dual-jurisdiction Worldwide Public Domain guard, and deterministic
JSONL.gz emitters (`early_christian` points + `andcross-book/1` contract).

Subcommands:
  verify   [--manifest FILE] [--require-pinned]
  fetch    [--manifest FILE] [--sources-dir DIR] [--only ID ...] [--allow-skip]
  pin      [--manifest FILE] [--sources-dir DIR] [--only ID ...]
  build    [--manifest FILE] [--sources-dir DIR] [--out-dir DIR] [--only ID ...] [--allow-skip]
  run      [--manifest FILE] [--sources-dir DIR] [--out-dir DIR] [--only ID ...] [--allow-skip]

Outputs built artifacts strictly outside git (via --sources-dir / --out-dir or
ANDCROSS_MEDIEVAL_SOURCES / ANDCROSS_MEDIEVAL_OUT env vars).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ingest import (  # noqa: E402
    download_entry,
    git_head_info,
    load_manifest,
    sha256_file,
    source_local_path,
)
from licensing import (  # noqa: E402
    LicensingError,
    assert_clean_manifest,
    validate_medieval_entry,
)
from normalize import (  # noqa: E402
    build_andcross_book_records,
    build_early_christian_points,
    write_jsonl_gz,
)
from parsers import parse_source  # noqa: E402

DEFAULT_MANIFEST = HERE / "sources_medieval_c09_c15.json"


def assert_medieval_manifest(manifest: Dict[str, Any]) -> None:
    """Enforce strict Track 3C Worldwide-PD & medieval metadata rules across every entry."""
    assert_clean_manifest(manifest)
    errs: List[str] = []
    seen_ids = set()
    for entry in manifest.get("sources", []):
        sid = str(entry.get("id", "<unknown>"))
        if sid in seen_ids:
            errs.append(f"{sid}: duplicate source id")
        seen_ids.add(sid)
        errs.extend(validate_medieval_entry(entry))
    if errs:
        raise LicensingError("Medieval manifest validation failed:\n  " + "\n  ".join(errs))


def cmd_verify(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    assert_medieval_manifest(manifest)
    sources = manifest.get("sources", [])
    missing_hashes = [s["id"] for s in sources if not s.get("sha256") or not s.get("bytes")]
    if args.require_pinned and missing_hashes:
        print(f"ERROR: unpinned sources without sha256/bytes: {missing_hashes}", file=sys.stderr)
        return 1
    centuries = sorted({s["century"] for s in sources})
    streams = sorted({st for s in sources for st in s.get("streams", [])})
    print(
        f"OK: {len(sources)} medieval sources verified against strict dual-jurisdiction Worldwide PD "
        f"(US pub <= 1930, EU/UK author & translator death <= 1955); "
        f"centuries={centuries}, streams={streams}"
    )
    return 0


def cmd_fetch(args: argparse.Namespace, *, pin: bool = False) -> int:
    manifest_path = Path(args.manifest)
    manifest = load_manifest(manifest_path)
    assert_medieval_manifest(manifest)
    sources_dir = Path(args.sources_dir)
    only = set(args.only or [])
    allow_skip = bool(getattr(args, "allow_skip", False))

    fetched_files: Dict[str, Tuple[int, str]] = {}
    skipped: List[Dict[str, str]] = []
    for entry in manifest["sources"]:
        if only and entry["id"] not in only and entry["work_id"] not in only:
            continue
        lf = entry["local_file"]
        if lf not in fetched_files:
            try:
                dest = download_entry(sources_dir, entry, force=bool(getattr(args, "force", False)))
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if allow_skip:
                    print(f"  SKIP [{entry['id']:34s}] upstream unavailable: {exc}", file=sys.stderr)
                    skipped.append({"id": entry["id"], "url": entry["url"], "reason": str(exc)})
                    continue
                raise
            sz = dest.stat().st_size
            digest = sha256_file(dest)
            fetched_files[lf] = (sz, digest)
            print(f"  [{entry['id']:34s}] {sz:>10,} B  sha256={digest[:16]}...  ({lf})")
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
    if skipped:
        print(f"Skipped {len(skipped)} unreachable source(s).", file=sys.stderr)
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    assert_medieval_manifest(manifest)
    sources_dir = Path(args.sources_dir)
    out_dir = Path(args.out_dir)
    only = set(args.only or [])
    allow_skip = bool(getattr(args, "allow_skip", False))
    commit, dirty = git_head_info()

    points_dir = out_dir / "points"
    books_dir = out_dir / "andcross-book"
    points_dir.mkdir(parents=True, exist_ok=True)
    books_dir.mkdir(parents=True, exist_ok=True)

    all_points: List[Dict[str, Any]] = []
    en_points: List[Dict[str, Any]] = []
    orig_points: List[Dict[str, Any]] = []
    report_works: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    total_passages = 0
    total_notes = 0
    total_refs = 0

    for entry in manifest["sources"]:
        if only and entry["id"] not in only and entry["work_id"] not in only:
            continue
        raw_path = source_local_path(sources_dir, entry)
        if not raw_path.exists():
            if allow_skip:
                print(f"  SKIP {entry['work_id']:36s} (missing raw file {raw_path})", file=sys.stderr)
                skipped.append({"id": entry["id"], "reason": f"missing {raw_path.name}"})
                continue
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
        res_id = str(entry.get("resource_id", ""))
        if res_id.startswith("medieval-orig:"):
            orig_points.extend(points)
        else:
            en_points.extend(points)

        total_passages += stats["passages"]
        total_notes += stats["notes"]
        total_refs += stats["scripture_refs"]
        stream_lbl = ",".join(stats.get("streams", []))
        print(
            f"  OK {entry['work_id']:36s} lang={stats['language']:3s} c.{stats['century']:02d} "
            f"passages={stats['passages']:6,d} notes={stats['notes']:5,d} refs={stats['scripture_refs']:5,d} "
            f"[{stream_lbl}]"
        )

    wave_slug = manifest.get("wave", "medieval-c09-c15")
    bundles: Dict[str, Any] = {}
    if not only:
        for bname, recs in (
            (f"{wave_slug}.points.jsonl.gz", all_points),
            ("medieval_christian.points.jsonl.gz", en_points),
            ("medieval_christian_orig.points.jsonl.gz", orig_points),
        ):
            if recs:
                recs_sorted = sorted(recs, key=lambda r: r["id"])
                b_bytes, b_sha = write_jsonl_gz(out_dir / bname, recs_sorted)
                bundles[bname] = {"points": len(recs_sorted), "bytes": b_bytes, "sha256": b_sha}

    by_century: Dict[str, int] = {}
    by_stream: Dict[str, int] = {}
    for w in report_works:
        ck = f"c{w['century']:02d}"
        by_century[ck] = by_century.get(ck, 0) + 1
        for st in w.get("streams", []):
            by_stream[st] = by_stream.get(st, 0) + 1

    report = {
        "wave": wave_slug,
        "works_count": len(report_works),
        "skipped_count": len(skipped),
        "skipped": skipped,
        "total_passages": total_passages,
        "total_notes": total_notes,
        "total_blocks": total_passages + total_notes,
        "total_scripture_refs": total_refs,
        "works_by_century": dict(sorted(by_century.items())),
        "works_by_stream": dict(sorted(by_stream.items())),
        "bundles": bundles,
        "works": report_works,
    }
    report_path = out_dir / "ingest_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nBUILT {len(report_works)} medieval works: {total_passages:,d} passages, {total_notes:,d} notes, "
        f"{total_refs:,d} Scripture refs -> {report_path}"
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    rc = cmd_fetch(args, pin=False)
    if rc != 0:
        return rc
    return cmd_build(args)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Track 3C: 9th-15th Century Medieval Core Wave ingestion pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)

    default_manifest = str(DEFAULT_MANIFEST)
    default_sources = os.environ.get(
        "ANDCROSS_MEDIEVAL_SOURCES",
        os.environ.get("ANDCROSS_HISTORIC_SOURCES", str(HERE / ".data" / "sources-medieval")),
    )
    default_out = os.environ.get(
        "ANDCROSS_MEDIEVAL_OUT",
        os.environ.get("ANDCROSS_HISTORIC_OUT", str(HERE / ".data" / "inputs-medieval")),
    )

    p_ver = sub.add_parser("verify", help="Verify manifest dual-jurisdiction Worldwide PD & metadata offline")
    p_ver.add_argument("--manifest", default=default_manifest)
    p_ver.add_argument("--require-pinned", action="store_true")

    p_fetch = sub.add_parser("fetch", help="Download raw sources and verify SHA-256")
    p_fetch.add_argument("--manifest", default=default_manifest)
    p_fetch.add_argument("--sources-dir", default=default_sources)
    p_fetch.add_argument("--only", nargs="*")
    p_fetch.add_argument("--force", action="store_true")
    p_fetch.add_argument("--allow-skip", action="store_true")

    p_pin = sub.add_parser("pin", help="Download raw sources and write exact bytes/sha256 to manifest")
    p_pin.add_argument("--manifest", default=default_manifest)
    p_pin.add_argument("--sources-dir", default=default_sources)
    p_pin.add_argument("--only", nargs="*")
    p_pin.add_argument("--force", action="store_true")

    p_build = sub.add_parser("build", help="Parse and emit normalized JSONL.gz outputs")
    p_build.add_argument("--manifest", default=default_manifest)
    p_build.add_argument("--sources-dir", default=default_sources)
    p_build.add_argument("--out-dir", default=default_out)
    p_build.add_argument("--only", nargs="*")
    p_build.add_argument("--allow-skip", action="store_true")

    p_run = sub.add_parser("run", help="Fetch and build the full medieval wave")
    p_run.add_argument("--manifest", default=default_manifest)
    p_run.add_argument("--sources-dir", default=default_sources)
    p_run.add_argument("--out-dir", default=default_out)
    p_run.add_argument("--only", nargs="*")
    p_run.add_argument("--force", action="store_true")
    p_run.add_argument("--allow-skip", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return cmd_verify(args)
    if args.cmd == "fetch":
        return cmd_fetch(args, pin=False)
    if args.cmd == "pin":
        return cmd_fetch(args, pin=True)
    if args.cmd == "build":
        return cmd_build(args)
    if args.cmd == "run":
        return cmd_run(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
