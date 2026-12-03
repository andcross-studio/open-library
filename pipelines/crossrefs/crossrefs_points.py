#!/usr/bin/env python3
"""The cross-reference producer: TSK beyond OpenBible, and the book and chapter link counts, as a points file.

Writes one JSONL points file for the registry's file collection `crossrefs` (content registry), which
release tooling releases with `build --from-file crossrefs=PATH`: no database is read or written.

  crossref            one point per `from` verse that TSK links beyond OpenBible: resource crossrefs:tsk
  crossref_aggregate  one point per (level, from book or chapter), its link counts to every other book or chapter, over
                      OpenBible ∪ TSK: resource crossrefs:aggregate

Inputs, from pipelines/crossrefs/intra_biblical/fetch.py (pinned by sha256 in its sources.json, checked here again):
  crosswire-TSK.zip               the Treasury of Scripture Knowledge, CrossWire SWORD module TSK 1.4 (public domain)
  openbible-cross-references.zip  OpenBible.info cross references (CC BY 4.0)

TSK is read with intra-biblical-refs' own parser (sources.parse_tsk_refs: book and chapter carried forward), in every
direction (OT→OT, OT→NT, NT→OT, NT→NT), as verse ranges in the KJV versification. A TSK link that OpenBible already
has is left out: the same (from verse, to range), or a range every verse of which lies inside one OpenBible range from
the same verse. OpenBible was built from TSK and merged its neighbouring references into ranges (TSK's Matt 27:46-49 and
27:50-56 under Luke 23:46 are OpenBible's Matt 27:46-56), so an exact match alone would repeat ~91,000 of its links in
pieces. OpenBible is read as the content pack reads it (build_corpus.py build_crossrefs), so its counts agree with
crossrefs:openbible.

  python3 -I pipelines/crossrefs/crossrefs_points.py --out build/crossrefs [--raw DIR]

Writes <out>/crossrefs.points.jsonl (ascending point id) and <out>/crossrefs.report.json (the counts and samples).
Standard library only, Python 3.9.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

HERE = Path(__file__).resolve().parent
XR = HERE / "intra_biblical"
sys.path.insert(0, str(XR))  # -I leaves the script's own directory off sys.path
import sources as S  # noqa: E402

FORMAT = "andcross-crossrefs-points/1"
# Point ids: uuid5 of the record's key, in this namespace (content contract §13: a key names what a record is).
POINT_NS = uuid.uuid5(uuid.NAMESPACE_URL, "https://andcross.studio/content/crossrefs")
TSK_FILE = "crosswire-TSK.zip"
OPENBIBLE_FILE = "openbible-cross-references.zip"
# The pack's crossrefs table numbers its sources (build_corpus.py): 0 = OpenBible.info, 1 = TSK.
SOURCE_OPENBIBLE, SOURCE_TSK = 0, 1
AGG_COLUMNS = ["to", "links", "votes_sum", "openbible", "tsk"]
SAMPLES = ["Luke.23.46", "John.1.19", "Matt.2.15"]

Link = Tuple[int, int, int]  # (from vk, to first vk, to last vk)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pins() -> Dict[str, str]:
    return {s["file"]: s["sha256"] for s in json.loads((XR / "sources.json").read_text())["sources"] if "file" in s}


def check_inputs(raw: Path) -> Dict[str, str]:
    want = pins()
    got = {}
    for name in (TSK_FILE, OPENBIBLE_FILE):
        p = raw / name
        if not p.exists():
            raise SystemExit("%s is missing: run python3 -I pipelines/crossrefs/intra_biblical/fetch.py (or set XR_RAW)" % p)
        digest = sha256_file(p)
        if digest != want[name]:
            raise SystemExit("%s: sha256 %s, pinned %s (pipelines/crossrefs/intra_biblical/sources.json)" % (p, digest, want[name]))
        got[name] = digest
    return got


# --------------------------------------------------------------------------------------------- reading


def read_openbible(path: Path) -> Tuple[Dict[Link, int], int]:
    """OpenBible as the content pack reads it (build_corpus.py build_crossrefs): from = the From verse, to = the first and
    last verse of To, votes = the highest for a repeated pair. No versification check, so the five rows that name
    3 John 1:15 (not a KJV verse) are kept, as in crossrefs:openbible. Returns the links and the rows skipped."""
    book_no = {b.osis: b.n for b in S.CANON}

    def vk(ref: str) -> int:
        b, c, v = ref.split(".")
        return book_no[b] * 1_000_000 + int(c) * 1000 + int(v)

    rows: Dict[Link, int] = {}
    skipped = 0
    with zipfile.ZipFile(path) as zf:
        data = zf.read("cross_references.txt").decode("utf-8")
    for line in data.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 3:
            continue
        to = f[1].split("-")
        try:
            k = (vk(f[0]), vk(to[0]), vk(to[-1]))
        except (KeyError, ValueError):
            skipped += 1
            continue
        rows[k] = max(rows.get(k, -10 ** 9), int(f[2]))
    return rows, skipped


def read_tsk(path: Path) -> Tuple[Set[Link], Dict[str, int]]:
    """Every TSK link, de-duplicated (the same range listed under two keywords of one verse is one link). A reference
    to the verse itself is not a link."""
    links: Set[Link] = set()
    stats = {"entries": 0, "parsed": 0, "unreadable": 0, "self": 0, "repeated": 0}
    for here, text in S.tsk_entries(path):
        if not text:
            continue
        stats["entries"] += 1
        refs, bad = S.parse_tsk_refs(text, here)
        stats["parsed"] += len(refs)
        stats["unreadable"] += bad
        for r in refs:
            if r.first == r.last == here:
                stats["self"] += 1
                continue
            k = (here, r.first, r.last)
            if k in links:
                stats["repeated"] += 1
            links.add(k)
    stats["raw"] = stats["parsed"] + stats["unreadable"]
    stats["links"] = len(links)
    return links, stats


# --------------------------------------------------------------------------------------------- points


def book_of(k: int) -> int:
    return k // 1_000_000


def chapter_of(k: int) -> int:
    return k // 1_000  # book * 1000 + chapter


def osis_book(b: int) -> str:
    return S.BY_N[b].osis


def osis_chapter(bc: int) -> str:
    return "%s.%d" % (S.BY_N[bc // 1000].osis, bc % 1000)


def osis_verse(k: int) -> str:
    b, c, v = S.split_vk(k)
    return "%s.%d.%d" % (S.BY_N[b].osis, c, v)


def point(key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": str(uuid.uuid5(POINT_NS, key)), "payload": dict(payload, key=key)}


def tsk_points(added: Set[Link]) -> List[Dict[str, Any]]:
    by_from: Dict[int, List[List[int]]] = {}
    for a, s, e in added:
        by_from.setdefault(a, []).append([s, e, 0, SOURCE_TSK])
    out = []
    for a, refs in by_from.items():
        refs.sort()
        out.append(point("crossref:tsk:" + osis_verse(a), {"record": "crossref", "from_vk": a, "refs": refs, "source": "tsk", "kind": "reference"}))
    return out


def aggregate(openbible: Dict[Link, int], tsk_added: Set[Link]) -> Dict[str, Dict[int, Dict[int, List[int]]]]:
    """level → from → to → [links, votes_sum, openbible, tsk]. A link counts once, at the book or chapter of its `from`
    verse and of the first verse of its `to` range."""
    levels: Dict[str, Dict[int, Dict[int, List[int]]]] = {"book": {}, "chapter": {}}
    unit = {"book": book_of, "chapter": chapter_of}

    def add(link: Link, votes: int, src: int) -> None:
        a, s, _ = link
        for level, f in unit.items():
            cell = levels[level].setdefault(f(a), {}).setdefault(f(s), [0, 0, 0, 0])
            cell[0] += 1
            cell[1] += votes
            cell[2 + src] += 1

    for link, votes in openbible.items():
        add(link, votes, SOURCE_OPENBIBLE)
    for link in tsk_added:
        add(link, 0, SOURCE_TSK)
    return levels


def aggregate_points(levels: Dict[str, Dict[int, Dict[int, List[int]]]]) -> List[Dict[str, Any]]:
    name = {"book": osis_book, "chapter": osis_chapter}
    out = []
    for level, froms in levels.items():
        for f, tos in froms.items():
            rows = [[name[level](t)] + tos[t] for t in sorted(tos)]
            links = sum(r[1] for r in rows)
            out.append(point("crossref_aggregate:%s:%s" % (level, name[level](f)), {
                "record": "crossref_aggregate",
                "level": level,
                "from": name[level](f),
                "columns": AGG_COLUMNS,
                "rows": rows,
                "links": links,
                "votes_sum": sum(r[2] for r in rows),
                "sources": {"openbible": sum(r[3] for r in rows), "tsk": sum(r[4] for r in rows)},
            }))
    return out


def direction(link: Link) -> str:
    a, s, _ = link
    return "%s→%s" % ("NT" if S.BY_N[book_of(a)].nt else "OT", "NT" if S.BY_N[book_of(s)].nt else "OT")


def by_direction(links) -> Dict[str, int]:
    out = {"NT→OT": 0, "OT→OT": 0, "NT→NT": 0, "OT→NT": 0}
    for link in links:
        out[direction(link)] += 1
    return out


def show(link: Link) -> str:
    _, s, e = link
    return osis_verse(s) if s == e else "%s-%s" % (osis_verse(s), osis_verse(e))


def sample(verse: str, openbible: Dict[Link, int], tsk_all: Set[Link], covered: Set[Link], tsk_added: Set[Link]) -> Dict[str, Any]:
    k = S.parse_osis(verse)
    ob = sorted((x for x in openbible if x[0] == k), key=lambda x: (-openbible[x], x))
    return {
        "verse": verse,
        "openbible": [[show(x), openbible[x]] for x in ob],
        "tsk": [show(x) for x in sorted(x for x in tsk_all if x[0] == k)],
        "tsk_inside_openbible_ranges": [show(x) for x in sorted(x for x in covered if x[0] == k)],
        "tsk_added": [show(x) for x in sorted(x for x in tsk_added if x[0] == k)],
    }


def examples(added: Set[Link], n: int = 12) -> List[str]:
    """n of the added links, evenly through the canon (deterministic)."""
    xs = sorted(added)
    return ["%s → %s" % (osis_verse(x[0]), show(x)) for x in xs[:: max(1, len(xs) // n)][:n]]


def split_tsk(tsk_all: Set[Link], openbible: Dict[Link, int]) -> Tuple[Set[Link], Dict[Link, List[int]]]:
    """TSK against OpenBible: the links OpenBible has with the same range, and for every other TSK link the votes of
    the OpenBible ranges from the same verse that contain it (empty: OpenBible lacks it, so TSK adds it)."""
    ob_ranges: Dict[int, List[Tuple[int, int, int]]] = {}
    for (a, s, e), votes in openbible.items():
        ob_ranges.setdefault(a, []).append((s, e, votes))
    same = tsk_all & set(openbible)
    within = {}
    for link in tsk_all - same:
        a, s, e = link
        within[link] = [v for os_, oe, v in ob_ranges.get(a, ()) if os_ <= s and e <= oe]
    return same, within


# --------------------------------------------------------------------------------------------- main


def produce(raw: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    inputs = check_inputs(raw)
    openbible, ob_skipped = read_openbible(raw / OPENBIBLE_FILE)
    tsk_all, tsk_stats = read_tsk(raw / TSK_FILE)
    overlap, within = split_tsk(tsk_all, openbible)
    covered = {link for link, votes in within.items() if votes}
    added = {link for link, votes in within.items() if not votes}
    tsk_pts = tsk_points(added)
    levels = aggregate(openbible, added)
    agg_pts = aggregate_points(levels)
    points = sorted(tsk_pts + agg_pts, key=lambda p: p["id"])
    ids = [p["id"] for p in points]
    if len(set(ids)) != len(ids):
        raise SystemExit("two records share a point id")
    report = {
        "format": FORMAT,
        "inputs": inputs,
        "tsk": dict(tsk_stats, by_direction=by_direction(tsk_all)),
        "openbible": {"links": len(openbible), "from_verses": len({x[0] for x in openbible}), "skipped_rows": ob_skipped},
        "overlap": {
            "same_range": len(overlap),
            "within_an_openbible_range": len(covered),
            "within_only_downvoted_ranges": sum(1 for link in covered if max(within[link]) < 0),
            "total": len(overlap) + len(covered),
            "share_of_tsk": round((len(overlap) + len(covered)) / len(tsk_all), 4),
            "by_direction": by_direction(overlap | covered),
        },
        "tsk_added": {
            "links": len(added),
            "from_verses": len(tsk_pts),
            "by_direction": by_direction(added),
            "examples": examples(added),
        },
        "aggregate": {
            level: {"points": len(froms), "cells": sum(len(t) for t in froms.values()), "links": sum(c[0] for t in froms.values() for c in t.values())}
            for level, froms in levels.items()
        },
        "points": {"crossref": len(tsk_pts), "crossref_aggregate": len(agg_pts), "total": len(points)},
        "samples": [sample(v, openbible, tsk_all, covered, added) for v in SAMPLES],
    }
    return points, report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default=os.environ.get("XR_RAW", str(XR / ".data" / "raw")), help="the fetched inputs (env XR_RAW)")
    ap.add_argument("--out", required=True, help="output directory")
    a = ap.parse_args(argv)
    points, report = produce(Path(a.raw))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pts = out / "crossrefs.points.jsonl"
    tmp = pts.with_suffix(".jsonl.part")
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for p in points:
            f.write(json.dumps(p, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    os.replace(tmp, pts)
    report["output"] = {"file": pts.name, "bytes": pts.stat().st_size, "sha256": sha256_file(pts)}
    (out / "crossrefs.report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("TSK: %(raw)d refs, %(parsed)d parsed, %(unreadable)d unreadable, %(links)d links" % report["tsk"])
    print("OpenBible: %(links)d links from %(from_verses)d verses" % report["openbible"])
    print("overlap: %d same range + %d inside an OpenBible range; TSK added: %d links from %d verses"
          % (report["overlap"]["same_range"], report["overlap"]["within_an_openbible_range"], report["tsk_added"]["links"], report["tsk_added"]["from_verses"]))
    print("points: %(crossref)d crossref + %(crossref_aggregate)d crossref_aggregate" % report["points"])
    print(pts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
