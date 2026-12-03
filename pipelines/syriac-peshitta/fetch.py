#!/usr/bin/env python3
"""Download pinned Syriac Peshitta scans and Apache-2.0 OCR models (sources.json) into
git-ignored pipelines/syriac-peshitta/.data/{raw,tessdata,models}/ (or $SYRPESHITTA_DATA),
verifying both exact byte length and sha256. Refuses and deletes any mismatched download.

Usage:
    python3 -I pipelines/syriac-peshitta/fetch.py             # required small files only (tessdata_best syr + helper)
    python3 -I pipelines/syriac-peshitta/fetch.py --pilot     # required + pilot benchmark scans & Kraken model
    python3 -I pipelines/syriac-peshitta/fetch.py --all       # every pinned scan, model, and Step 2 lexicon
    python3 -I pipelines/syriac-peshitta/fetch.py <id> ...    # specific source ids
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SYRPESHITTA_DATA", HERE / ".data"))


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest() -> Dict:
    return json.loads((HERE / "sources.json").read_text(encoding="utf-8"))


def sources() -> List[Dict]:
    return load_manifest()["sources"]


def source(source_id: str) -> Dict:
    for s in sources():
        if s["id"] == source_id:
            return s
    raise KeyError(source_id)


def dest_of(s: Dict) -> Path:
    subdir = s.get("dir", "raw")
    return DATA / subdir / s["file"]


def path_of(source_id: str) -> Path:
    """Return local path of a pinned input, or exit with the fetch command if missing."""
    s = source(source_id)
    p = dest_of(s)
    if not p.exists():
        sys.exit(f"missing input {p}: run python3 -I pipelines/syriac-peshitta/fetch.py {source_id}")
    return p


def main(argv: List[str]) -> int:
    everything = "--all" in argv
    pilot_only = "--pilot" in argv
    list_only = "--list" in argv
    wanted = {a for a in argv if not a.startswith("--")}
    all_sources = sources()
    known = {s["id"] for s in all_sources}
    if wanted - known:
        print(f"unknown ids: {', '.join(sorted(wanted - known))}", file=sys.stderr)
        return 2

    if list_only:
        for s in all_sources:
            dest = dest_of(s)
            status = "present" if dest.exists() else "missing"
            mb = s["bytes"] / 1_048_576
            print(f"{s['id']:28s}  {status:7s}  {mb:6.1f} MiB  {s['role']:14s}  {s['file']}")
        return 0

    bad: List[str] = []
    for s in all_sources:
        if wanted and s["id"] not in wanted:
            continue
        if not wanted:
            if everything:
                pass
            elif pilot_only:
                if not s.get("pilot") and s.get("optional"):
                    continue
            elif s.get("optional"):
                continue

        dest = dest_of(s)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size == s["bytes"] and sha256(dest) == s["sha256"]:
            print(f"ok      {s['id']:28s}  {dest.relative_to(DATA)}")
            continue

        tmp = dest.with_name(dest.name + ".part")
        print(f"fetch   {s['id']:28s}  ({s['bytes'] / 1_048_576:.1f} MiB) ...")
        subprocess.run(
            ["curl", "-fL", "--retry", "3", "-o", str(tmp), s["url"]],
            check=True,
        )
        got_size = tmp.stat().st_size
        got_hash = sha256(tmp)
        if got_size != s["bytes"] or got_hash != s["sha256"]:
            tmp.unlink()
            bad.append(
                f"{s['file']}: got bytes={got_size} sha256={got_hash}, "
                f"pinned bytes={s['bytes']} sha256={s['sha256']} "
                "(re-check licence before re-pinning)"
            )
            continue
        tmp.rename(dest)
        print(f"fetched {s['id']:28s}  {dest.relative_to(DATA)}")

    for b in bad:
        print("REFUSED " + b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
