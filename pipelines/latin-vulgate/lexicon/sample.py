#!/usr/bin/env python3
"""Precision samples: draw links per stage for hand-checking, and score the labels.

    python3 -I pipelines/latin-vulgate/lexicon/sample.py draw     # labels/<source>-<stage>.tsv (keeps existing labels)
    python3 -I pipelines/latin-vulgate/lexicon/sample.py score    # the precision table, from the labels and the build

A sample is 50 links per stage and source from `.data/out/links.tsv` (build.py): those whose
sha256(seed, source, stage, entry) is smallest, so it is fixed and moves little when rules change. Each row shows what a checker needs: the entry's headword, grammar and first gloss,
and the LiLa record it was linked to (label, POS, inflection, gender, and a hypolemma's lemma).
The checker fills `label`:

    y   the LiLa record is this entry's word (a hypolemma counts when the entry is that form:
        a participle, an adverb)
    n   it is another word
    ?   LiLa's record cannot tell (a duplicate, a record with no grammar to compare)

Precision is y / (y + n). `score` joins the labels to the current build by entry; a label whose
entry now links elsewhere is reported as stale and left out, so a rule change shows up.
"""

from __future__ import annotations

import csv
import os
import hashlib
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dictionary as D  # noqa: E402
import fetch  # noqa: E402
import lila as L  # noqa: E402

OUT = Path(os.environ.get("LATLEX_OUT", HERE / ".data/out"))
LABELS = HERE / "labels"
SEED = 20261113
SIZE = 50
STAGES = ["exact", "variant", "fuzzy"]
COLUMNS = ["entry", "headword", "pos", "cls", "gender", "gloss", "lila", "lila_label", "lila_pos", "lila_infl", "lila_gender", "lila_lemma", "why", "label", "note"]


def links() -> list[dict]:
    with open(OUT / "links.tsv", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_labels(p: Path) -> dict[str, dict]:
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        return {r["entry"]: r for r in csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t")}


def rank(src: str, stage: str, entry: str) -> str:
    """A fixed pseudo-random rank: the sample is the SIZE entries with the smallest. A rule change
    that moves a few entries in or out of a stage swaps only those rows, so labels survive."""
    return hashlib.sha256(f"{SEED}:{src}:{stage}:{entry}".encode()).hexdigest()


def draw() -> int:
    rows = links()
    bank = L.Bank.build(L.read_zip(fetch.path_of("lila")))
    entries: dict[str, D.Entry] = {}
    for src in sorted({r["source"] for r in rows}):
        for e in D.read_entries(fetch.path_of(src), src):
            entries[e.id] = e
    LABELS.mkdir(exist_ok=True)
    for src in sorted({r["source"] for r in rows}):
        for stage in STAGES:
            pool = [r for r in rows if r["source"] == src and r["stage"] == stage]
            pick = sorted(pool, key=lambda r: rank(src, stage, r["entry"]))[:SIZE]
            path = LABELS / f"{src}-{stage}.tsv"
            old = read_labels(path)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(f"# Precision sample: {src}, stage {stage}, seed {SEED} (sample.py). Labels y / n / ? are model-labelled (an AI model, Claude Opus 5.5), not by people.\n")
                w = csv.DictWriter(f, COLUMNS, delimiter="\t", lineterminator="\n")
                w.writeheader()
                for r in sorted(pick, key=lambda r: r["entry"]):
                    e = entries[r["entry"]]
                    i = bank.items[r["lila"]]
                    lemma = bank.lemma_of(i.id)
                    keep = old.get(r["entry"], {})
                    w.writerow({
                        "entry": e.id, "headword": e.headword, "pos": e.pos or "", "cls": e.cls or "",
                        "gender": "".join(sorted(e.genders)), "gloss": e.gloss,
                        "lila": i.id, "lila_label": i.label, "lila_pos": i.pos, "lila_infl": i.infl or "",
                        "lila_gender": "".join(sorted(i.genders)),
                        "lila_lemma": f"{lemma} {bank.items[lemma].label}" if lemma != i.id else "",
                        "why": r["why"],
                        "label": keep.get("label", "") if keep.get("lila") == i.id else "",
                        "note": keep.get("note", "") if keep.get("lila") == i.id else "",
                    })
            print(f"wrote {path.relative_to(HERE)} ({len(pick)} rows)")
    return 0


def wilson_low(k: int, n: int, z: float = 1.96) -> float:
    """The lower end of the Wilson score interval for k successes in n (95 % by default)."""
    if n == 0:
        return 0.0
    p = k / n
    centre = p + z * z / (2 * n)
    spread = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return (centre - spread) / (1 + z * z / n)


def score() -> int:
    current = {r["entry"]: r for r in links()}
    print("| Source | Stage | Sample | y | n | ? | Precision | 95 % lower bound |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    problems = 0
    for path in sorted(LABELS.glob("*-*.tsv")):
        src, stage = path.stem.split("-", 1)
        c: Counter[str] = Counter()
        stale = unlabelled = overridden = 0
        for eid, r in read_labels(path).items():
            now = current.get(eid)
            if now is not None and now["stage"] in {"override", "none", "review"}:
                overridden += 1  # decided or held by the council later; the label still measures the matcher
            elif now is None or now["lila"] != r["lila"]:
                stale += 1
                continue
            lab = r["label"].strip()
            if lab not in {"y", "n", "?"}:
                unlabelled += 1
                continue
            c[lab] += 1
        judged = c["y"] + c["n"]
        prec = f"{100 * c['y'] / judged:.1f} %" if judged else "—"
        low = f"{100 * wilson_low(c['y'], judged):.1f} %" if judged else "—"
        extra = "".join([f" ({stale} stale)" if stale else "", f" ({unlabelled} unlabelled)" if unlabelled else "", f" ({overridden} since decided or held by the council)" if overridden else ""])
        problems += stale + unlabelled
        print(f"| {src} | {stage} | {sum(c.values())} | {c['y']} | {c['n']} | {c['?']} | {prec}{extra} | {low} |")
    return 1 if problems else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "score"
    sys.exit({"draw": draw, "score": score}[cmd]())
