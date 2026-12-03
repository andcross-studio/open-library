#!/usr/bin/env python3
"""Reusable historic Christian books ingestion pipeline (cc0/pipelines/historic-books/ingest.py).

Subcommands:
  verify   --manifest FILE                          Verify manifest licensing & metadata offline.
  fetch    --manifest FILE --sources-dir DIR        Download pinned raw sources & verify SHA-256.
  pin      --manifest FILE --sources-dir DIR        Download raw sources & update sha256/bytes in manifest.
  build    --manifest FILE --sources-dir DIR --out-dir DIR [--only ID ...]
                                                    Parse, hygiene-check, and emit normalized JSONL.gz
                                                    in both `early_christian` points and `andcross-book/1`.

Python 3.9+, standard library only. Never commits raw sources or built outputs into git.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from licensing import LicensingError, assert_clean_manifest, validate_source_entry  # noqa: E402
from normalize import build_andcross_book_records, build_early_christian_points, write_jsonl_gz  # noqa: E402
from parsers import parse_source  # noqa: E402

USER_AGENT = "andcross-historic-books/1.0 (https://andcross.studio)"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_head_info() -> Tuple[str, bool]:
    try:
        commit = subprocess.check_output(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"], stderr=subprocess.DEVNULL
        ).decode().strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "-C", str(REPO), "status", "--porcelain"], stderr=subprocess.DEVNULL
            ).decode().strip()
        )
        return commit, dirty
    except Exception:
        return "0" * 40, True


def http_get_bytes(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_boc_bundle(index_url: str, slug: str, exclude_patterns: Optional[List[str]] = None) -> bytes:
    """Fetch a deterministic JSON bundle of all subpages of one BookOfConcord.org 1921 Triglot section."""
    index_html = http_get_bytes(index_url).decode("utf-8", "replace")
    # Preserve link order as presented on the BookOfConcord TOC while deduplicating
    raw_links = re.findall(rf'href="(/{re.escape(slug)}/[^"#?]+)"', index_html)
    seen = set()
    subpaths: List[str] = []
    for lp in raw_links:
        if lp not in seen and lp != f"/{slug}/":
            if exclude_patterns and any(re.search(pat, lp, re.I) for pat in exclude_patterns):
                continue
            seen.add(lp)
            subpaths.append(lp)

    def fetch_one(subpath: str) -> Dict[str, str]:
        full_url = "https://bookofconcord.org" + subpath
        page_html = http_get_bytes(full_url, timeout=30).decode("utf-8", "replace")
        m_title = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, re.S | re.I)
        title = re.sub(r"<[^>]+>|\s+", " ", m_title.group(1)).strip() if m_title else subpath.strip("/").split("/")[-1].replace("-", " ").title()
        return {"url": full_url, "title": title, "html": page_html}

    pages: List[Dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for item in ex.map(fetch_one, subpaths):
            pages.append(item)

    bundle = {
        "bundle_type": "bookofconcord_1921_triglot",
        "index_url": index_url,
        "slug": slug,
        "pages": pages,
    }
    return (json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode("utf-8")


def fetch_html_bundle(pages_spec: List[Dict[str, str]], encoding: str = "utf-8") -> bytes:
    """Fetch a deterministic JSON bundle of one or more clean HTML pages (e.g., The Latin Library)."""
    pages: List[Dict[str, str]] = []
    for item in pages_spec:
        url = item["url"]
        raw = http_get_bytes(url, timeout=45)
        try:
            page_html = raw.decode(encoding)
        except UnicodeDecodeError:
            page_html = raw.decode("latin-1", "replace")
        pages.append({
            "url": url,
            "title": item.get("title", ""),
            "html": page_html,
        })
    bundle = {
        "bundle_type": "html_pages",
        "pages": pages,
    }
    return (json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode("utf-8")


def fetch_wikisource_bundle(
    lang: str,
    prefix: str,
    exclude_patterns: Optional[List[str]] = None,
    include_patterns: Optional[List[str]] = None,
    *,
    include_root: bool = False,
) -> bytes:
    """Fetch a deterministic JSON bundle of rendered HTML pages from Wikisource via MediaWiki API."""
    api = f"https://{lang}.wikisource.org/w/api.php"
    titles: List[str] = []
    if include_root:
        titles.append(prefix)
    apcontinue: Optional[str] = None
    while True:
        params: Dict[str, Any] = {
            "action": "query",
            "list": "allpages",
            "apprefix": prefix,
            "aplimit": 100,
            "format": "json",
        }
        if apcontinue:
            params["apcontinue"] = apcontinue
        url = api + "?" + urllib.parse.urlencode(params)
        data = json.loads(http_get_bytes(url, timeout=30).decode("utf-8"))
        for item in data.get("query", {}).get("allpages", []):
            t = item["title"]
            if t == prefix:
                continue
            if include_patterns and not any(re.search(pat, t, re.I) for pat in include_patterns):
                continue
            if exclude_patterns and any(re.search(pat, t, re.I) for pat in exclude_patterns):
                continue
            titles.append(t)
        apcontinue = data.get("continue", {}).get("apcontinue")
        if not apcontinue:
            break

    # Natural sort so Section I, II, ..., XIV stay in order
    def nat_key(s: str) -> List[Any]:
        return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", s)]

    titles = sorted(set(titles), key=nat_key)

    def fetch_page(title: str) -> Dict[str, str]:
        url = api + "?" + urllib.parse.urlencode({
            "action": "parse",
            "page": title,
            "prop": "text",
            "disableeditsection": "1",
            "format": "json",
        })
        res = json.loads(http_get_bytes(url, timeout=30).decode("utf-8"))
        page_html = res.get("parse", {}).get("text", {}).get("*", "")
        short_title = title.split("/", 1)[1] if "/" in title else title
        return {
            "url": f"https://{lang}.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
            "title": short_title,
            "html": page_html,
        }

    pages: List[Dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for item in ex.map(fetch_page, titles):
            if item["html"]:
                pages.append(item)

    bundle = {
        "bundle_type": "wikisource_api",
        "lang": lang,
        "prefix": prefix,
        "pages": pages,
    }
    return (json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode("utf-8")


def source_local_path(sources_dir: Path, entry: Dict[str, Any]) -> Path:
    return sources_dir / entry["local_file"]


def download_entry(sources_dir: Path, entry: Dict[str, Any], *, force: bool = False) -> Path:
    dest = source_local_path(sources_dir, entry)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 100 and not force:
        return dest
    fmt = entry["format"]
    if fmt == "boc_bundle":
        fc = entry["fetch_config"]
        data = fetch_boc_bundle(entry["url"], fc["slug"], fc.get("exclude_patterns"))
        dest.write_bytes(data)
    elif fmt == "wikisource_bundle":
        fc = entry["fetch_config"]
        data = fetch_wikisource_bundle(
            fc["lang"],
            fc["prefix"],
            fc.get("exclude_patterns"),
            fc.get("include_patterns"),
            include_root=bool(fc.get("include_root", False)),
        )
        dest.write_bytes(data)
    elif fmt == "html_bundle":
        fc = entry["fetch_config"]
        data = fetch_html_bundle(fc["pages"], encoding=fc.get("encoding", "utf-8"))
        dest.write_bytes(data)
    else:
        data = http_get_bytes(entry["url"], timeout=90)
        dest.write_bytes(data)
    return dest


def load_manifest(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def cmd_verify(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    assert_clean_manifest(manifest)
    sources = manifest.get("sources", [])
    missing_hashes = [s["id"] for s in sources if not s.get("sha256") or not s.get("bytes")]
    if args.require_pinned and missing_hashes:
        print(f"ERROR: unpinned sources without sha256/bytes: {missing_hashes}", file=sys.stderr)
        return 1
    print(f"OK: {len(sources)} sources verified against dual-jurisdiction PD & hygiene rules")
    return 0


def cmd_fetch(args: argparse.Namespace, *, pin: bool = False) -> int:
    manifest_path = Path(args.manifest)
    manifest = load_manifest(manifest_path)
    assert_clean_manifest(manifest)
    sources_dir = Path(args.sources_dir)
    only = set(args.only or [])

    # Deduplicate by local_file so shared archives (e.g. Schaff Vol. 3, Luther first_prin, Tyndale Parker) download once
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
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    assert_clean_manifest(manifest)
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

        # Verify pinned hash before parsing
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
        track_lbl = f" [{stats['track']}]" if stats.get("track") else ""
        print(
            f"  OK {entry['work_id']:36s} lang={stats['language']:3s} c.{stats['century']} "
            f"passages={stats['passages']:6,d} notes={stats['notes']:5,d} refs={stats['scripture_refs']:5,d}{track_lbl}"
        )

    # Combined deterministic wave bundle (sorted by id)
    if not only:
        all_points.sort(key=lambda r: r["id"])
        wave_slug = manifest.get("wave", "reformation-puritans-wave1")
        combined_path = out_dir / f"{wave_slug}.points.jsonl.gz"
        c_bytes, c_sha = write_jsonl_gz(combined_path, all_points)
    else:
        combined_path, c_bytes, c_sha = None, 0, ""

    report = {
        "wave": manifest.get("wave", "reformation-puritans-wave1"),
        "works_count": len(report_works),
        "total_passages": total_passages,
        "total_notes": total_notes,
        "total_blocks": total_passages + total_notes,
        "total_scripture_refs": total_refs,
        "combined_file": combined_path.name if combined_path else None,
        "combined_bytes": c_bytes,
        "combined_sha256": c_sha,
        "works": report_works,
    }
    report_path = out_dir / "ingest_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nBUILT {len(report_works)} works: {total_passages:,d} passages, {total_notes:,d} notes, "
        f"{total_refs:,d} Scripture refs -> {report_path}"
    )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Historic Christian books ingestion pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)

    default_manifest = str(HERE / "sources_reformation.json")
    default_sources = os.environ.get("ANDCROSS_HISTORIC_SOURCES", str(HERE / ".data" / "sources"))
    default_out = os.environ.get("ANDCROSS_HISTORIC_OUT", str(HERE / ".data" / "inputs"))

    p_ver = sub.add_parser("verify", help="Verify manifest licensing and metadata offline")
    p_ver.add_argument("--manifest", default=default_manifest)
    p_ver.add_argument("--require-pinned", action="store_true")

    p_fetch = sub.add_parser("fetch", help="Download raw sources and verify SHA-256")
    p_fetch.add_argument("--manifest", default=default_manifest)
    p_fetch.add_argument("--sources-dir", default=default_sources)
    p_fetch.add_argument("--only", nargs="*")
    p_fetch.add_argument("--force", action="store_true")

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

    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return cmd_verify(args)
    if args.cmd == "fetch":
        return cmd_fetch(args, pin=False)
    if args.cmd == "pin":
        return cmd_fetch(args, pin=True)
    if args.cmd == "build":
        return cmd_build(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
