#!/usr/bin/env python3
"""The intra-biblical references as an acbundle `crossrefs.tsv` (lane IM, decisions maintainers 42;
docs/formats/acbundle.md §5.2, PR #150): the transport shape for import; the dataset and its
contract stay docs/data/intra-biblical-refs.md.

    python3 -I pipelines/crossrefs/intra_biblical/export_crossrefs_tsv.py [out.tsv]   # default: beside the export

Columns: the five fixed ones (`from to votes type source`), then XR's named columns (`confidence
mark parallel textForm fromSpan toSpan lxxRef`). `eng` versification (KJV/English: the app's keys,
OL's `key`). Spans `wA-wB`, 0-based inclusive, counted in `bible-bsb`. UTF-8, LF, no quoting.

The bundle's manifest (written when #150 merges and its manifest shape is final) carries
`crossrefTable.spanText: "bible-bsb"`, `crossrefTable.contract:
"urn:andcross-studio:schema:intra-biblical-refs:1"`, and `componentLicenses` for
`crossrefs:tsk` (public domain) and `crossrefs:openbible` (CC BY, with the export's attribution).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build as B  # noqa: E402

COLUMNS = ["from", "to", "votes", "type", "source", "confidence", "mark", "parallel", "textForm", "fromSpan", "toSpan", "lxxRef"]
SPAN_TEXT = "bible-bsb"
CONTRACT = f"urn:andcross-studio:schema:intra-biblical-refs:{B.SCHEMA_VERSION}"


def span(s: dict | None) -> str:
    return f"w{s['words'][0]}-w{s['words'][1]}" if s else ""


def row(l: dict) -> list[str]:
    ev, sp = l["evidence"], l["spans"]
    return [
        l["from"], l["to"], "" if l["votes"] is None else str(l["votes"]), l["type"], ";".join(l["sources"]),
        f"{l['confidence']:.2f}", "1" if l["mark"] else "0", "1" if l["parallel"] else "0", ev.get("textForm") or "",
        span(sp.get("citingEnglish")), span(sp.get("citedEnglish")), ((ev.get("lxx") or {}).get("ref") or "").removeprefix("LXX "),
    ]


def main() -> int:
    data = json.loads((B.OUT / "intra-biblical-refs.json").read_text())
    if data["schemaVersion"] != B.SCHEMA_VERSION:
        sys.exit(f"export schemaVersion {data['schemaVersion']}, this exporter writes {B.SCHEMA_VERSION}")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else B.OUT / "crossrefs.tsv"
    lines = ["\t".join(COLUMNS)]
    for l in data["links"]:
        cells = row(l)
        if any("\t" in c or "\n" in c for c in cells):
            sys.exit(f"a tab or newline in {l['from']} → {l['to']}")
        lines.append("\t".join(cells))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(lines) - 1} rows; spanText {SPAN_TEXT}; contract {CONTRACT})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
