#!/usr/bin/env python3
"""Download the pinned inputs (sources.json) into pipelines/crossrefs/intra_biblical/.data/raw/ (git-ignored;
or $XR_RAW), each checked against its sha256. A file already there with the right sha256 is kept.

When upstream is down or its bytes no longer hash to the pin (OpenBible regenerates cross-references.zip under
the same URL), the pinned bytes come from our blob mirror, $ANDCROSS_BLOBS_URL/<sha256>
(api.andcross.studio/v1/blobs), checked against the same pin. Neither matching is refused loudly. Pins never
change here: a new upstream file is a re-pin, after re-checking its licence.

    python3 -I pipelines/crossrefs/intra_biblical/fetch.py
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
RAW = Path(os.environ.get("XR_RAW", HERE / ".data/raw"))
BLOBS = os.environ.get("ANDCROSS_BLOBS_URL", "https://api.andcross.studio/v1/blobs").rstrip("/")


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def items():
    for s in json.loads((HERE / "sources.json").read_text())["sources"]:
        if "files" in s:
            for f, name, digest in zip(s["files"], s["names"], s["sha256"]):
                yield f, s["url"] + quote(name), digest
        else:
            yield s["file"], s["url"], s["sha256"]


def _curl(url: str, out: Path) -> bool:
    # eBible.org refuses Python's default user agent, so curl (which also reads file:// for the tests)
    out.unlink(missing_ok=True)
    return subprocess.run(["curl", "-sfL", "-A", "Mozilla/5.0", "-o", str(out), url]).returncode == 0 and out.exists()


def fetch_one(name: str, url: str, digest: str, raw: Path = RAW, blobs: str = BLOBS) -> tuple[bool, str]:
    """Put the pinned bytes of `name` in raw/; (ok, the line to print)."""
    dest = raw / name
    if dest.exists() and sha(dest) == digest:
        return True, f"ok      {name}"
    tmp = dest.with_suffix(dest.suffix + ".part")
    if _curl(url, tmp) and sha(tmp) == digest:
        tmp.rename(dest)
        return True, f"fetched {name}"
    seen = f"sha256 {sha(tmp)}" if tmp.exists() else "unavailable"
    print(f"drift   {name}: upstream {seen}, pinned {digest}; taking the pin from the mirror")
    if _curl(f"{blobs}/{digest}", tmp) and sha(tmp) == digest:
        tmp.rename(dest)
        return True, f"fetched {name} (mirror)"
    tmp.unlink(missing_ok=True)
    return False, (f"{name}: upstream {seen} and the mirror has no copy of the pin {digest} "
                   "(the source changed: re-check its licence, then re-pin)")


def main() -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    bad = []
    for name, url, digest in items():
        ok, line = fetch_one(name, url, digest)
        if ok:
            print(line)
        else:
            bad.append(line)
    for b in bad:
        print("REFUSED " + b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
