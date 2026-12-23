#!/usr/bin/env python3
"""Automated OSS & Public-Domain hygiene gate for andcross-studio/open-library.

Verifies five invariants on every push & PR:
  1. Zero secrets, API keys, tokens, Tailscale hostnames, internal host paths,
     private infrastructure names, or copyrighted modern Bible abbreviations.
  2. Zero NC / ND / proprietary / restricted licenses in active JSON manifests.
  3. Zero binary files and zero files exceeding 5 MiB.
  4. Every JSON file in the repository parses cleanly as UTF-8 JSON.
  5. Every Python unittest suite across `pipelines/`, `cc0/`, and `scripts/` passes 100%.

Usage:
    python3 -I scripts/check_open.py [--verbose] [--skip-tests]

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB

SKIP_DIRS = {".git", "__pycache__", ".data", ".venv", "venv", "dist", "build", ".blood"}

BANNED_EXTENSIONS = {
    ".sqlite", ".sqlite3", ".db", ".xz", ".pdf", ".zip", ".safetensors",
    ".mlmodel", ".traineddata", ".tar", ".gz", ".tgz", ".bz2", ".zst",
    ".bin", ".pt", ".pth", ".onnx", ".jp2", ".tif", ".tiff", ".png",
    ".jpg", ".jpeg", ".webp", ".exe", ".dll", ".so", ".dylib", ".pyc",
}

# Build regexes without embedding literal trigger tokens that would self-match if misconfigured.
SECRET_AND_LEAK_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("private key material", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("OpenAI/Anthropic secret key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}\b")),
    ("internal home path", re.compile(r"/home/" + r"a7-b" + r"\b", re.I)),
    ("internal host name", re.compile(r"\b" + r"a7-[ab]" + r"\b", re.I)),
    ("Tailscale domain/host", re.compile(r"\.ts\.net\b|\b" + r"tailscale" + r"\b", re.I)),
    ("private vector DB / Cloudflare infra", re.compile(
        r"\b(?:" + r"qdrant" + r"|" + r"vectorize" + r"|wrangler\.toml|d1_databases)\b", re.I
    )),
    ("copyrighted Bible code", re.compile(
        r"\b(?:" + "|".join(["NIV", "ESV", "NLT", "CSB", "NASB", "NKJV"]) + r")\b"
    )),
]

BANNED_LICENSE_RE = re.compile(
    r"(?:\bCC\s*BY-(?:NC|ND)[^\s,;]*|\bBY-NC\b|\bBY-ND\b|\bNC-SA\b|\bNC-ND\b|OpenRAIL)",
    re.I,
)
BANNED_DOMAIN_RE = re.compile(r"(?:corpusthomisticum\.org|sedra\.bethmardutho\.org)", re.I)


def iter_repo_files(root: Path) -> List[Path]:
    files: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name == ".git":  # a linked worktree's pointer file (gitdir: <local path>), not repo content
                continue
            files.append(Path(dirpath) / name)
    return files


def check_root_license(errors: List[str]) -> None:
    lic = REPO_ROOT / "LICENSE"
    if not lic.exists():
        errors.append("Missing root LICENSE file")
        return
    text = lic.read_text(encoding="utf-8", errors="replace")
    if "CC0 1.0 Universal" not in text or "Statement of Purpose" not in text:
        errors.append("Root LICENSE does not contain verbatim CC0 1.0 Universal legal code")


def check_size_and_binary(files: Sequence[Path], errors: List[str]) -> None:
    for p in files:
        rel = p.relative_to(REPO_ROOT)
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            errors.append(f"File exceeds 5 MiB limit ({size:,} bytes): {rel}")
        ext = p.suffix.lower()
        if ext in BANNED_EXTENSIONS:
            errors.append(f"Banned binary/archive extension ({ext}): {rel}")
            continue
        # Detect NUL bytes in any tracked file
        with p.open("rb") as f:
            chunk = f.read(65536)
        if b"\x00" in chunk:
            errors.append(f"Binary content (NUL bytes) detected: {rel}")


def check_secrets_and_leaks(files: Sequence[Path], errors: List[str]) -> None:
    self_path = Path(__file__).resolve()
    for p in files:
        if p.resolve() == self_path:
            continue
        rel = p.relative_to(REPO_ROOT)
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"Non-UTF-8 file detected: {rel}")
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, pat in SECRET_AND_LEAK_RULES:
                m = pat.search(line)
                if m:
                    errors.append(f"Leak check ({label}) matched {m.group(0)!r} at {rel}:{lineno}")


def walk_manifest_licenses(obj: Any, path: str, rel: Path, errors: List[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{path}.{k}" if path else k
            lk = k.lower()
            if lk in {"license", "licence", "license_id", "license_kind"} and isinstance(v, str):
                if BANNED_LICENSE_RE.search(v):
                    errors.append(f"Prohibited NC/ND/OpenRAIL license {v!r} at {rel}:{sub}")
            elif lk in {"url", "pdf_url", "manifest_url", "source_url"} and isinstance(v, str):
                if BANNED_DOMAIN_RE.search(v):
                    errors.append(f"Prohibited source domain {v!r} at {rel}:{sub}")
            else:
                walk_manifest_licenses(v, sub, rel, errors)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            walk_manifest_licenses(item, f"{path}[{idx}]", rel, errors)


def check_json_and_manifests(files: Sequence[Path], errors: List[str]) -> int:
    json_count = 0
    for p in files:
        if p.suffix.lower() != ".json":
            continue
        json_count += 1
        rel = p.relative_to(REPO_ROOT)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"Invalid JSON in {rel}: {exc}")
            continue
        if p.name in {"manifest.json", "sources.json"} or rel.parts[0] in {"pipelines", "data", "cc0"}:
            walk_manifest_licenses(data, "", rel, errors)

    # Specifically validate cloud-ocr manifest dual-jurisdiction PD rules if present
    cloud_manifest = REPO_ROOT / "pipelines" / "cloud-ocr" / "manifest.json"
    if cloud_manifest.exists():
        m = json.loads(cloud_manifest.read_text(encoding="utf-8"))
        for w in m.get("works", []):
            wid = w.get("id", "<unknown>")
            pub = w.get("published") or w.get("publication_year")
            if isinstance(pub, int) and pub > 1930:
                errors.append(f"cloud-ocr work {wid} published {pub} > 1930")
            for field in ("author_death", "editor_death", "translator_death"):
                yr = w.get(field)
                if isinstance(yr, int) and yr > 1955:
                    errors.append(f"cloud-ocr work {wid} {field} {yr} > 1955")
    return json_count


def discover_test_dirs(roots: Sequence[Path]) -> List[Path]:
    found = set()
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("test_*.py"):
            # repository-relative parts: a checkout that itself lives under a "build" directory still runs its tests
            if any(part in SKIP_DIRS for part in p.relative_to(REPO_ROOT).parts):
                continue
            found.add(p.parent)
    return sorted(found)


def run_unit_tests(verbose: bool, errors: List[str]) -> List[Tuple[str, bool, str]]:
    search_roots = [REPO_ROOT / "pipelines", REPO_ROOT / "cc0", REPO_ROOT / "scripts"]
    if not (REPO_ROOT / "pipelines").exists():
        errors.append("Missing pipelines/ directory")
        return []
    results: List[Tuple[str, bool, str]] = []
    for test_dir in discover_test_dirs(search_roots):
        rel = str(test_dir.relative_to(REPO_ROOT))
        cmd = [sys.executable, "-I", "-m", "unittest", "discover", "-s", str(test_dir), "-p", "test_*.py"]
        if verbose:
            cmd.append("-v")
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
        summary_lines = [ln for ln in proc.stderr.splitlines() if ln.strip()]
        summary = " | ".join(summary_lines[-2:]) if summary_lines else "(no output)"
        ok = proc.returncode == 0
        results.append((rel, ok, summary))
        if not ok:
            errors.append(f"Unit test suite failed in {rel}:\n{proc.stdout}\n{proc.stderr}")
    return results


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run Open Library OSS/PD hygiene checks and unit tests.")
    ap.add_argument("--verbose", "-v", action="store_true", help="Print detailed output")
    ap.add_argument("--skip-tests", action="store_true", help="Skip unittest execution (hygiene checks only)")
    args = ap.parse_args(argv)

    errors: List[str] = []
    files = iter_repo_files(REPO_ROOT)

    check_root_license(errors)
    check_size_and_binary(files, errors)
    check_secrets_and_leaks(files, errors)
    json_count = check_json_and_manifests(files, errors)

    test_results: List[Tuple[str, bool, str]] = []
    if not args.skip_tests:
        test_results = run_unit_tests(args.verbose, errors)

    print(f"[check_open] Scanned {len(files)} files ({json_count} JSON files).")
    for rel, ok, summary in test_results:
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] {rel}: {summary}")

    if errors:
        print(f"\n[check_open] FAILED with {len(errors)} error(s):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"[check_open] PASSED: 0 leaks, 0 NC/ND manifests, 0 binaries/>5 MiB files, {len(test_results)}/{len(test_results)} test suites green!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
