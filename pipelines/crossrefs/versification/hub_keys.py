#!/usr/bin/env python3
"""A Bible's verse-hub keys, for the producers that write `hk` beside `vk` (content contract §18).

Reads the verse hub's records from the hub producer's points file (`versification.points.jsonl`,
pipelines/crossrefs/versification/hub_points.py) or from release artifacts (`versification_hub@vN.points.tsv.gz` and
`versification_hub-<scheme>@vN.points.tsv.gz`), and answers, for one scheme's own reference, the hub units its verse
holds: `[(hk, part), …]` in reading order. A reference with no `scheme_map` row is the hub unit of the same reference.

    keys = HubKeys.load(["build/verse-hub/versification.points.jsonl"], "abp")
    keys.of("Ps.23.2")   # [(1902300100, None)]

Standard library only, Python 3.9.
"""
from __future__ import annotations

import gzip
import json
from typing import Dict, Iterable, Iterator, List, Optional, Tuple


class HubKeyError(Exception):
    pass


def _payloads(path: str) -> Iterator[dict]:
    if path.endswith(".tsv.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                yield json.loads(line.rstrip("\n").split("\t", 4)[3])
    else:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)["payload"]


class HubKeys:
    def __init__(self, scheme: str, units: Dict[str, int], rows: Dict[str, List[Tuple[int, int, Optional[str]]]],
                 meta: Optional[dict]):
        self.scheme, self.units, self.meta = scheme, units, meta
        self.rows = {ref: [(hk, part) for _, hk, part in sorted(rs)] for ref, rs in rows.items()}

    @classmethod
    def load(cls, paths: Iterable[str], scheme: str) -> "HubKeys":
        units: Dict[str, int] = {}
        rows: Dict[str, List[Tuple[int, int, Optional[str]]]] = {}
        meta = None
        for path in paths:
            for p in _payloads(path):
                rec = p.get("record")
                if rec == "hub_verse":
                    units[p["ref"]] = p["hk"]
                elif rec == "scheme_map" and p.get("scheme") == scheme and p.get("ref") is not None:
                    rows.setdefault(p["ref"], []).append((p["ord"], p["hk"], p.get("part")))
                elif rec == "scheme_meta" and p.get("scheme") == scheme:
                    meta = p
        if not units:
            raise HubKeyError("no hub_verse records in %s" % ", ".join(paths))
        if meta is None:
            raise HubKeyError("no table for the scheme %r in %s" % (scheme, ", ".join(paths)))
        return cls(scheme, units, rows, meta)

    def of(self, ref: str) -> Optional[List[Tuple[int, Optional[str]]]]:
        """The hub units the scheme's verse `ref` holds, or None when the hub doesn't know it."""
        if ref in self.rows:
            return self.rows[ref]
        hk = self.units.get(ref)
        return [(hk, None)] if hk is not None else None

    def fields(self, ref: str) -> Dict[str, object]:
        """The payload fields: `hk` (the hub units' ids, in reading order) and, only when the verse holds part of a
        hub unit, `part` (aligned with `hk`, null where whole)."""
        got = self.of(ref)
        if got is None:
            raise HubKeyError("%s %s: the hub table has no place for it (built from another version?)" % (self.scheme, ref))
        out: Dict[str, object] = {"hk": [hk for hk, _ in got]}
        if any(part for _, part in got):
            out["part"] = [part for _, part in got]
        return out
