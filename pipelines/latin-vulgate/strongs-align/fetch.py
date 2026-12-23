#!/usr/bin/env python3
"""Download the pinned inputs (sources.json) into pipelines/latin-vulgate/strongs-align/.data/raw/ (git-ignored; or
$STRLAT_RAW), each checked against its sha256 (or, for a zip its
source rebuilds, against its text and licence: `text` in sources.json). A file already there with the right sha256 is kept;
a download with another sha256 is refused and deleted.

    python3 -I pipelines/latin-vulgate/strongs-align/fetch.py            # every input
    python3 -I pipelines/latin-vulgate/strongs-align/fetch.py vulgate tvtms  # only these ids
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = Path(os.environ.get("STRLAT_RAW", HERE / ".data/raw"))


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def same_text(p: Path, text: dict | None) -> bool:
    """Whether a rebuilt zip still holds the pinned text and the pinned licence. `text` (sources.json): the `ending` of
    the files that hold the text, the `sha256` over their names and bytes in order, and what the `licencePage` `says`."""
    if not text or not zipfile.is_zipfile(p):
        return False
    h = hashlib.sha256()
    with zipfile.ZipFile(p) as z:
        names = sorted(z.namelist())
        for n in names:
            if n.endswith(text["ending"]):
                h.update(n.encode() + b"\0" + z.read(n) + b"\0")
        licensed = text["licencePage"] in names and text["says"].encode() in z.read(text["licencePage"])
    return licensed and h.hexdigest() == text["sha256"]


def pinned(p: Path, source: dict) -> bool:
    return sha256(p) == source["sha256"] or same_text(p, source.get("text"))


def sources() -> list[dict]:
    return json.loads((HERE / "sources.json").read_text())["sources"]


def path_of(source_id: str) -> Path:
    """The local path of a pinned input; stops with the command that fetches it when it is missing."""
    for s in sources():
        if s["id"] == source_id:
            p = RAW / s["file"]
            if not p.exists():
                sys.exit(f"missing input {p}: run python3 -I pipelines/latin-vulgate/strongs-align/fetch.py {source_id}")
            return p
    raise KeyError(source_id)


def main(argv: list[str]) -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    wanted = set(argv)
    bad = []
    for s in sources():
        if wanted and s["id"] not in wanted:
            continue
        dest = RAW / s["file"]
        if dest.exists() and pinned(dest, s):
            print(f"ok      {s['file']}")
            continue
        tmp = dest.with_name(dest.name + ".part")
        subprocess.run(["curl", "-sfL", "--retry", "3", "-o", str(tmp), s["url"]], check=True)
        if not pinned(tmp, s):
            got = sha256(tmp)
            tmp.unlink()
            bad.append(f"{s['file']}: sha256 {got}, pinned {s['sha256']} (the source changed: re-check its licence, then re-pin)")
            continue
        tmp.rename(dest)
        print(f"fetched {s['file']}")
    for b in bad:
        print("REFUSED " + b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
