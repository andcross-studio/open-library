#!/usr/bin/env python3
"""The precision sample (README.md, "Precision").

    python3 -I pipelines/crossrefs/intra_biblical/sample.py sheet     # draw the sample, print the review sheet
    python3 -I pipelines/crossrefs/intra_biblical/sample.py score     # precision from labels/precision-sample.tsv

The sample is drawn once, after the rules were frozen, with a fixed seed, stratified by testament
(NT→OT, OT→OT) and class (formula quotation, quotation, allusion drawn as a mark, allusion in the
sheet only, echo). Each link was then read by hand in the BSB beside the Greek or Hebrew evidence
and labelled in `labels/precision-sample.tsv`:

- `link`: 1 if the citing verse really draws on the cited verse (a quotation, allusion or echo of
  it, not just a shared word or topic), else 0;
- `type`: 1 if, beyond that, the type is right (quotation: it reproduces the cited wording;
  allusion: it evokes the specific passage without quoting it at length; echo: a faint but real
  verbal or thematic tie), else 0;
- a note.
"""

from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build as B  # noqa: E402
import sources as S  # noqa: E402

# Round 1 (seed 20261112, 115 links) measured the first rules and became the development set for
# round 2 together with the seed-33 calibration sample; round 2's evaluation sample was drawn once,
# after its rules were frozen, with the seed below (README.md, "Hill climb").
ROUND1_SEED = 20261112
SEED = 3311

# (testament, class, n): the marks by type, then the links shown only in the source sheet
STRATA = [
    ("nt", "formula mark", 12), ("nt", "quotation mark", 14), ("nt", "allusion mark", 12),
    ("nt", "sheet only", 8), ("nt", "echo", 5),
    ("ot", "formula mark", 8), ("ot", "quotation mark", 16), ("ot", "allusion mark", 14),
    ("ot", "sheet only", 8), ("ot", "echo", 5),
]
LABELS = HERE / "labels" / "precision-sample.tsv"


def stratum(link: dict) -> tuple[str, str]:
    nt = S.BY_OSIS[link["from"].split(".")[0]].nt
    t = "nt" if nt else "ot"
    if link["type"] == "echo":
        return t, "echo"
    if not link["mark"]:
        return t, "sheet only"
    return t, {"quotation-formula": "formula mark", "quotation": "quotation mark", "allusion": "allusion mark"}[link["type"]]


def draw(links: list[dict]) -> list[tuple[tuple, dict]]:
    by: dict[tuple, list[dict]] = defaultdict(list)
    for l in links:
        by[stratum(l)].append(l)
    rng = random.Random(SEED)
    out = []
    for t, cls, n in STRATA:
        pool = by[(t, cls)]
        for l in rng.sample(pool, min(n, len(pool))):
            out.append(((t, cls), l))
    return out


def sheet():
    data = json.loads((B.OUT / "intra-biblical-refs.json").read_text())
    bsb = S.english(B.PACK, "bible:bsb")
    for i, (st, l) in enumerate(draw(data["links"]), 1):
        a, b = S.parse_osis(l["from"]), S.parse_osis(l["to"].split("-")[0])
        print(f"## {i}. {l['from']} → {l['to']}  [{st[0]} {st[1]} | {l['type']}] conf {l['confidence']}"
              f"{' parallel' if l['parallel'] else ''}")
        print(f"   A: {bsb.get(a, '')}")
        print(f"   B: {bsb.get(b, '')}")
        ev = dict(l["evidence"])
        print(f"   ev: {json.dumps(ev, ensure_ascii=False)}")


def score():
    """Precision per stratum, for the marks (by type and testament) and for the sheet-only links.
    Type precision checks the drawn class: quotation (a formula or not: the solid rule) against
    allusion (the dotted mark) against echo. Each labelled link is looked up in the current build by
    (from, to): one that is gone or whose class changed since it was drawn is listed and left out,
    so a later fix never silently reuses a label for something it wasn't."""
    data = json.loads((B.OUT / "intra-biblical-refs.json").read_text())
    by = {(l["from"], l["to"]): l for l in data["links"]}
    groups: dict[str, list[tuple[int, int]]] = defaultdict(list)
    changed = []
    for line in LABELS.read_text().splitlines():
        if not line.strip() or line.startswith("#") or line.startswith("n\t"):
            continue
        n, drawn, frm, to, link_ok, type_ok, *note = line.split("\t")
        lk, ty = int(link_ok), int(type_ok)
        l = by.get((frm, to))
        now = " ".join(stratum(l)) if l else "gone"
        if now != drawn:
            changed.append(f"{n} {frm}→{to}: drawn as {drawn}, now {now}")
            continue
        t, cls = drawn.split(" ", 1)
        t = "NT→OT" if t == "nt" else "OT→OT"
        groups[f"{t} {cls}"].append((lk, ty))
        groups[f"{t} all marks" if l["mark"] else f"{t} not marks"].append((lk, ty))
        groups["all marks" if l["mark"] else "all not marks"].append((lk, ty))
        groups["all"].append((lk, ty))
    print("| stratum | n | link precision | type precision |")
    print("|---|---:|---:|---:|")
    order = [f"{t} {c}" for t in ("NT→OT", "OT→OT") for _, c, _ in STRATA[:5]]
    order += ["NT→OT all marks", "OT→OT all marks", "all marks", "all not marks", "all"]
    for k in order:
        g = groups.get(k)
        if not g:
            continue
        n = len(g)
        lk, ty = sum(x for x, _ in g), sum(y for _, y in g)
        bold = "**" if "all marks" in k else ""
        print(f"| {bold}{k}{bold} | {n} | {bold}{lk / n:.0%}{bold} ({lk}/{n}) | {ty / n:.0%} ({ty}/{n}) |")
    for c in changed:
        print(f"\nleft out (changed since drawn): {c}")


if __name__ == "__main__":
    {"sheet": sheet, "score": score}[sys.argv[1] if len(sys.argv) > 1 else "sheet"]()
