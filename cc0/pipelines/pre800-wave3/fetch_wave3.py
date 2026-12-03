#!/usr/bin/env python3
"""SHA-256-pinned fetcher and manifest validator for Wave 3 pre-800s patristic sources.

Validates:
  - Worldwide Public Domain text thresholds (publication_year <= 1930 AND translator_death_year <= 1955)
  - Strict license isolation (`pd` -> `pd-patristic` resources; `cc-by-sa-4.0` -> `patristic-cc-by-sa` resources)
  - Exact SHA-256 and byte-length verification for every cached or downloaded file
  - Offline `--check` mode (zero network) for CI / scripts/check

Python 3.9+, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

HERE = Path(__file__).resolve().parent
DEFAULT_SOURCES = HERE / "sources.json"
DEFAULT_OCR_QUEUE = HERE / "ocr-queue.json"
MAX_PUB_YEAR = 1930
MAX_DEATH_YEAR = 1955
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

ALLOWED_LICENSES = {"pd", "cc-by-sa-4.0"}
LICENSE_TO_KEY = {
    "pd": "pd-patristic",
    "cc-by-sa-4.0": "patristic-cc-by-sa",
}
PD_RESOURCES = {"fathers:patristic-wave3-pd", "fathers:wave3-orig-latin-pd"}
CC_BY_SA_RESOURCES = {"fathers:patristic-wave3-cc-by-sa", "fathers:wave3-orig-greek-cc-by-sa"}


class FetchError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 16)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def validate_manifest(data: Dict[str, Any]) -> List[str]:
    """Validate sources.json schema, Worldwide-PD thresholds, license isolation, and SHA-256 pins."""
    errs: List[str] = []
    if data.get("format") != "andcross-pre800-wave3-sources/1":
        errs.append(f"unexpected format: {data.get('format')!r}")
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        return errs + ["sources must be a non-empty list"]

    seen_ids = set()
    seen_files = set()
    for idx, src in enumerate(sources):
        sid = src.get("id", f"<index {idx}>")
        if not isinstance(src.get("id"), str) or not src["id"].strip():
            errs.append(f"{sid}: missing id")
        elif sid in seen_ids:
            errs.append(f"{sid}: duplicate source id")
        else:
            seen_ids.add(sid)

        for req in ("resource_id", "collection", "work_id", "author", "work_title", "language", "edition", "translator", "format"):
            if not isinstance(src.get(req), str) or not src[req].strip():
                errs.append(f"{sid}: missing string field {req!r}")

        pub = src.get("publication_year")
        death = src.get("translator_death_year")
        if not isinstance(pub, int) or isinstance(pub, bool) or pub > MAX_PUB_YEAR:
            errs.append(f"{sid}: publication_year {pub!r} must be an int <= {MAX_PUB_YEAR} (US PD)")
        if not isinstance(death, int) or isinstance(death, bool) or death > MAX_DEATH_YEAR:
            errs.append(f"{sid}: translator_death_year {death!r} must be an int <= {MAX_DEATH_YEAR} (EU/UK life+70 PD)")

        ds = src.get("date_start")
        cent = src.get("century")
        if not isinstance(ds, int) or ds >= 800:
            errs.append(f"{sid}: date_start {ds!r} must be < 800")
        if not isinstance(cent, int) or not (1 <= cent <= 8):
            errs.append(f"{sid}: century {cent!r} must be in 1..8")

        lic = src.get("license")
        rid = src.get("resource_id")
        lkey = src.get("license_key")
        if lic not in ALLOWED_LICENSES:
            errs.append(f"{sid}: license {lic!r} must be one of {sorted(ALLOWED_LICENSES)} (zero NC/ND)")
        else:
            if lkey != LICENSE_TO_KEY[lic]:
                errs.append(f"{sid}: license_key {lkey!r} disagrees with license {lic!r}")
            if lic == "pd" and rid not in PD_RESOURCES:
                errs.append(f"{sid}: PD source routed to non-PD resource {rid!r}")
            if lic == "cc-by-sa-4.0" and rid not in CC_BY_SA_RESOURCES:
                errs.append(f"{sid}: CC BY-SA 4.0 source routed to non-isolated resource {rid!r}")

        files = src.get("files")
        if not isinstance(files, list) or not files:
            errs.append(f"{sid}: files must be a non-empty list")
            continue
        for fentry in files:
            fn = fentry.get("filename")
            url = fentry.get("url")
            sha = fentry.get("sha256")
            nbytes = fentry.get("bytes")
            if not isinstance(fn, str) or not fn.strip() or fn.startswith("/") or ".." in Path(fn).parts:
                errs.append(f"{sid}: invalid relative filename {fn!r}")
            elif fn in seen_files:
                errs.append(f"{sid}: duplicate filename {fn!r}")
            else:
                seen_files.add(fn)
            if not isinstance(url, str) or not url.startswith(("https://", "http://")):
                errs.append(f"{sid}/{fn}: invalid url {url!r}")
            if not isinstance(sha, str) or not SHA256_RE.match(sha):
                errs.append(f"{sid}/{fn}: invalid sha256 {sha!r}")
            if not isinstance(nbytes, int) or nbytes <= 0:
                errs.append(f"{sid}/{fn}: bytes must be positive int, got {nbytes!r}")

    return errs


def validate_ocr_queue(data: Dict[str, Any]) -> List[str]:
    """Validate ocr-queue.json schema, Worldwide-PD thresholds, IA URLs, and SHA-256 pins."""
    errs: List[str] = []
    if data.get("format") != "andcross-pre800-wave3-ocr-queue/1":
        errs.append(f"unexpected format: {data.get('format')!r}")
    items = data.get("items")
    if not isinstance(items, list) or not items:
        return errs + ["items must be a non-empty list"]

    seen_ids = set()
    for idx, item in enumerate(items):
        iid = item.get("id", f"<index {idx}>")
        if not isinstance(item.get("id"), str) or not item["id"].strip():
            errs.append(f"{iid}: missing id")
        elif iid in seen_ids:
            errs.append(f"{iid}: duplicate ocr item id")
        else:
            seen_ids.add(iid)

        for req in ("work_id", "author", "work_title", "language", "target_resource", "edition", "translator", "ia_identifier", "pdf_url", "reason"):
            if not isinstance(item.get(req), str) or not item[req].strip():
                errs.append(f"{iid}: missing string field {req!r}")

        pub = item.get("publication_year")
        death = item.get("translator_death_year")
        if not isinstance(pub, int) or isinstance(pub, bool) or pub > MAX_PUB_YEAR:
            errs.append(f"{iid}: publication_year {pub!r} must be <= {MAX_PUB_YEAR}")
        if not isinstance(death, int) or isinstance(death, bool) or death > MAX_DEATH_YEAR:
            errs.append(f"{iid}: translator_death_year {death!r} must be <= {MAX_DEATH_YEAR}")
        if item.get("license") != "pd":
            errs.append(f"{iid}: OCR queue items must be worldwide PD ('pd'), got {item.get('license')!r}")

        sha = item.get("sha256")
        if not isinstance(sha, str) or not SHA256_RE.match(sha):
            errs.append(f"{iid}: invalid sha256 {sha!r}")
        nbytes = item.get("bytes")
        if not isinstance(nbytes, int) or nbytes <= 0:
            errs.append(f"{iid}: bytes must be positive int")
        url = item.get("pdf_url", "")
        if not url.startswith("https://archive.org/download/"):
            errs.append(f"{iid}: pdf_url must point to https://archive.org/download/...")
    return errs


def fetch_sources(
    sources_path: Path,
    cache_dir: Path,
    verify_only: bool = False,
    only_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    data = json.loads(sources_path.read_text(encoding="utf-8"))
    errs = validate_manifest(data)
    if errs:
        raise FetchError("manifest invalid:\n  " + "\n  ".join(errs))

    wanted = set(only_ids) if only_ids else None
    headers = {"User-Agent": "Mozilla/5.0 (compatible; andcross-content-bot/1.0)"}
    verified = 0
    downloaded = 0
    total_bytes = 0

    for src in data["sources"]:
        if wanted is not None and src["id"] not in wanted:
            continue
        for fentry in src["files"]:
            dst = cache_dir / fentry["filename"]
            if dst.is_file():
                actual_sha = sha256_file(dst)
                actual_size = dst.stat().st_size
                if actual_sha != fentry["sha256"] or actual_size != fentry["bytes"]:
                    raise FetchError(
                        f"checksum/size mismatch on cached {dst}: "
                        f"got {actual_sha} ({actual_size}B), expected {fentry['sha256']} ({fentry['bytes']}B)"
                    )
                verified += 1
                total_bytes += actual_size
                continue

            if verify_only:
                raise FetchError(f"missing cached file (verify-only): {dst}")

            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(dst.suffix + ".part")
            for attempt in range(3):
                try:
                    req = urllib.request.Request(fentry["url"], headers=headers)
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        raw = resp.read()
                    break
                except Exception as exc:
                    if attempt == 2:
                        raise FetchError(f"download failed for {fentry['url']}: {exc}") from exc
                    time.sleep(1.5 * (attempt + 1))

            actual_sha = hashlib.sha256(raw).hexdigest()
            if actual_sha != fentry["sha256"] or len(raw) != fentry["bytes"]:
                raise FetchError(
                    f"downloaded file {fentry['url']} failed SHA-256 pin: "
                    f"got {actual_sha} ({len(raw)}B), expected {fentry['sha256']} ({fentry['bytes']}B)"
                )
            tmp.write_bytes(raw)
            os.replace(tmp, dst)
            downloaded += 1
            verified += 1
            total_bytes += len(raw)

    return {"verified": verified, "downloaded": downloaded, "bytes": total_bytes}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Validate and fetch SHA-256-pinned Wave 3 pre-800s patristic sources.")
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES, help="Path to sources.json")
    ap.add_argument("--ocr-queue", type=Path, default=DEFAULT_OCR_QUEUE, help="Path to ocr-queue.json")
    ap.add_argument("--cache-dir", type=Path, default=None, help="Local cache dir (or $ANDCROSS_WAVE3_SOURCES)")
    ap.add_argument("--check", action="store_true", help="Offline check of sources.json and ocr-queue.json only (no network)")
    ap.add_argument("--verify-only", action="store_true", help="Verify all cached files against SHA-256 without downloading")
    ap.add_argument("--id", action="append", dest="ids", help="Limit fetch to specific source id(s)")
    args = ap.parse_args(argv)

    try:
        src_data = json.loads(args.sources.read_text(encoding="utf-8"))
        errs = validate_manifest(src_data)
        if args.ocr_queue.is_file():
            ocr_data = json.loads(args.ocr_queue.read_text(encoding="utf-8"))
            errs.extend(validate_ocr_queue(ocr_data))
        if errs:
            raise FetchError("validation failed:\n  " + "\n  ".join(errs))

        if args.check:
            n_src = len(src_data["sources"])
            n_files = sum(len(s["files"]) for s in src_data["sources"])
            n_ocr = len(ocr_data["items"]) if args.ocr_queue.is_file() else 0
            print(f"wave3 manifest check: ok ({n_src} sources, {n_files} pinned files, {n_ocr} OCR queue PDFs)")
            return 0

        cache_dir = args.cache_dir or (Path(os.environ["ANDCROSS_WAVE3_SOURCES"]) if os.environ.get("ANDCROSS_WAVE3_SOURCES") else None)
        if cache_dir is None:
            raise FetchError("specify --cache-dir or set ANDCROSS_WAVE3_SOURCES")
        res = fetch_sources(args.sources, cache_dir, verify_only=args.verify_only, only_ids=args.ids)
        print(f"wave3 fetch: verified {res['verified']} file(s) ({res['downloaded']} downloaded, {res['bytes']:,} bytes)")
        return 0
    except FetchError as exc:
        print(f"fetch_wave3: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
