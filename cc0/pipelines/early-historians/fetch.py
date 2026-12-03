#!/usr/bin/env python3
"""SHA-256 pinned fetcher for cc0/pipelines/early-historians/sources.json.

Downloads verified Worldwide Public Domain English/Latin sources and strictly
isolated CC BY-SA 4.0 Greek TEI originals into a local cache directory outside
git (via --sources-dir or $EARLY_HISTORIANS_SOURCES_DIR), verifying exact byte
length and SHA-256 on every file. Refuses and deletes any mismatched download.

Always sends `User-Agent: andcross-fetch/1.0`. Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "sources.json"
DEFAULT_SOURCES_DIR = Path(os.environ.get("EARLY_HISTORIANS_SOURCES_DIR", str(HERE / ".data" / "sources")))
USER_AGENT = "andcross-fetch/1.0"
VALID_LICENSES = ("pd-classical", "classical-cc-by-sa")
VALID_WAVES = ("A", "B")
VALID_LANGUAGES = ("en", "la", "grc")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path = DEFAULT_MANIFEST) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def check_manifest(manifest: Dict[str, Any]) -> List[str]:
    """Validate manifest schema, license isolation, and SHA-256 pin formatting (offline)."""
    errs: List[str] = []
    if manifest.get("format") != "andcross-early-historians-sources/1":
        errs.append(f"bad format: {manifest.get('format')!r}")
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        return errs + ["sources must be a non-empty list"]
    seen_ids = set()
    seen_files = set()
    for i, s in enumerate(sources):
        sid = s.get("id")
        if not isinstance(sid, str) or not sid.strip():
            errs.append(f"sources[{i}]: missing id")
            continue
        if sid in seen_ids:
            errs.append(f"{sid}: duplicate source id")
        seen_ids.add(sid)
        rel = s.get("file")
        if not isinstance(rel, str) or not rel.strip() or rel.startswith("/") or ".." in Path(rel).parts:
            errs.append(f"{sid}: invalid relative file path {rel!r}")
        elif rel in seen_files:
            errs.append(f"{sid}: duplicate file path {rel!r}")
        else:
            seen_files.add(rel)
        url = s.get("url")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            errs.append(f"{sid}: invalid url {url!r}")
        lic = s.get("license")
        if lic not in VALID_LICENSES:
            errs.append(f"{sid}: invalid license {lic!r}")
        lang = s.get("language")
        if lang not in VALID_LANGUAGES:
            errs.append(f"{sid}: invalid language {lang!r}")
        wave = s.get("wave")
        if wave not in VALID_WAVES:
            errs.append(f"{sid}: invalid wave {wave!r}")
        # Strict ShareAlike isolation: PerseusDL and First1KGreek MUST be classical-cc-by-sa,
        # and English translations MUST NEVER be classical-cc-by-sa.
        if isinstance(url, str) and ("PerseusDL/" in url or "OpenGreekAndLatin/" in url):
            if lic != "classical-cc-by-sa":
                errs.append(f"{sid}: PerseusDL/First1KGreek source must have license 'classical-cc-by-sa'")
        if lang == "en" and lic != "pd-classical":
            errs.append(f"{sid}: English source must be pure 'pd-classical', got {lic!r}")
        nbytes = s.get("bytes")
        if not isinstance(nbytes, int) or isinstance(nbytes, bool) or nbytes <= 0:
            errs.append(f"{sid}: bytes must be positive integer, got {nbytes!r}")
        digest = s.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            errs.append(f"{sid}: invalid sha256 {digest!r}")
    return errs


def download_bytes(url: str, timeout: int = 45, retries: int = 4) -> bytes:
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
            last_err = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 403, 404, 410):
                raise
            if attempt + 1 < retries:
                time.sleep(min(8.0, 0.8 * (2**attempt)))
    assert last_err is not None
    raise last_err


def fetch_one(
    entry: Dict[str, Any],
    sources_dir: Path,
    bootstrap_pins: bool = False,
    timeout: int = 45,
) -> Tuple[str, str, int, str]:
    """Fetch and verify a single source entry. Returns (id, status, bytes, sha256)."""
    sid = entry["id"]
    dest = sources_dir / entry["file"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    pinned_bytes = entry.get("bytes")
    pinned_sha = entry.get("sha256")

    if dest.is_file():
        cur_size = dest.stat().st_size
        cur_sha = sha256_file(dest)
        if bootstrap_pins and cur_size > 0:
            return sid, "cached", cur_size, cur_sha
        if cur_size == pinned_bytes and cur_sha == pinned_sha:
            return sid, "ok", cur_size, cur_sha

    data = download_bytes(entry["url"], timeout=timeout)
    got_size = len(data)
    got_sha = hashlib.sha256(data).hexdigest()

    if not bootstrap_pins:
        if got_size != pinned_bytes or got_sha != pinned_sha:
            raise ValueError(
                f"{sid}: pin mismatch for {entry['file']}: "
                f"got bytes={got_size} sha256={got_sha}, "
                f"pinned bytes={pinned_bytes} sha256={pinned_sha}"
            )

    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return sid, "fetched", got_size, got_sha


def filter_sources(
    entries: List[Dict[str, Any]],
    wave: Optional[str],
    groups: Optional[List[str]],
    ids: Optional[List[str]],
) -> List[Dict[str, Any]]:
    out = []
    group_set = set(groups) if groups else None
    id_set = set(ids) if ids else None
    for s in entries:
        if wave and wave != "all" and s.get("wave") != wave:
            continue
        if group_set and s.get("group") not in group_set:
            continue
        if id_set and s.get("id") not in id_set:
            continue
        out.append(s)
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch SHA-256 pinned early-historians sources.")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--sources-dir", type=Path, default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--wave", choices=["A", "B", "all"], default="all")
    ap.add_argument("--group", action="append", help="Filter by source group (repeatable)")
    ap.add_argument("--id", action="append", help="Filter by specific source id (repeatable)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--check", action="store_true", help="Validate manifest offline without network")
    ap.add_argument("--list", action="store_true", help="List manifest entries and cache status")
    ap.add_argument("--bootstrap-pins", action="store_true", help="Download unpinned/all entries and write exact bytes+sha256 back into manifest")
    args = ap.parse_args(argv)

    manifest = load_manifest(args.manifest)
    if args.check:
        errs = check_manifest(manifest)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"sources manifest ok: {len(manifest['sources'])} pinned sources")
        return 0

    selected = filter_sources(manifest["sources"], args.wave, args.group, args.id)
    if args.list:
        for s in selected:
            dest = args.sources_dir / s["file"]
            status = "present" if dest.is_file() else "missing"
            print(f"{s['id']:36s}  W{s['wave']}  {s['language']:3s}  {s['license']:18s}  {status:7s}  {s['file']}")
        return 0

    if not args.bootstrap_pins:
        errs = check_manifest(manifest)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1

    args.sources_dir.mkdir(parents=True, exist_ok=True)
    failures: List[str] = []
    updated: Dict[str, Tuple[int, str]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(fetch_one, s, args.sources_dir, args.bootstrap_pins): s
            for s in selected
        }
        for fut in concurrent.futures.as_completed(futs):
            s = futs[fut]
            try:
                sid, status, nbytes, digest = fut.result()
                updated[sid] = (nbytes, digest)
                print(f"{status:7s} {sid:36s} {nbytes:10d} bytes  {digest[:12]}")
            except Exception as exc:
                failures.append(f"{s['id']} ({s['url']}): {exc}")
                print(f"FAILED  {s['id']:36s} {exc}", file=sys.stderr)

    if args.bootstrap_pins and updated:
        for s in manifest["sources"]:
            if s["id"] in updated:
                s["bytes"], s["sha256"] = updated[s["id"]]
        args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Updated {len(updated)} pin(s) in {args.manifest}")

    if failures:
        print(f"\n{len(failures)} source(s) failed:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
