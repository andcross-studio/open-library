#!/usr/bin/env python3
"""Link the dictionaries' entries to LiLa Lemma Bank IDs and write the export
(docs/data/latin-lexicon.md) into pipelines/latin-vulgate/lexicon/.data/out/ (git-ignored; or $LATLEX_OUT).

    nice -n 19 python3 -I pipelines/latin-vulgate/lexicon/build.py              # Lewis & Short and Lewis 1890
    nice -n 19 python3 -I pipelines/latin-vulgate/lexicon/build.py --source ls  # one source
    python3 -I pipelines/latin-vulgate/lexicon/build.py --probe ls:malus2       # one entry's candidates

Standard library only; about a minute.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dictionary as D  # noqa: E402
import fetch  # noqa: E402
import corrections  # noqa: E402
import lila as L  # noqa: E402
from match import Link, Matcher  # noqa: E402

OUT = Path(os.environ.get("LATLEX_OUT", HERE / ".data/out"))
SCHEMA_VERSION = 1
STAGES = ["exact", "variant", "fuzzy", "override", "review", "none"]
SOURCES = {"ls": "lat.ls.perseus-eng2.xml", "elem": "viaf2845558.viaf001.xml"}
ATTRIBUTION = [
    "LiLa Lemma Bank V1.2 (CIRCSE, Università Cattolica del Sacro Cuore), CC BY-SA 4.0, doi:10.5281/zenodo.8300851; Mambrini & Passarotti 2023, JOHD, doi:10.5334/johd.145",
    "Lewis & Short, A Latin Dictionary (1879), Perseus Digital Library (http://www.perseus.tufts.edu/; https://github.com/PerseusDL/lexica), CC BY-SA 4.0",
    "Charlton T. Lewis, An Elementary Latin Dictionary (1890), Perseus Digital Library (http://www.perseus.tufts.edu/; https://github.com/PerseusDL/lexica), CC BY-SA 4.0",
    "Links to LiLa IDs: andcross.studio, by its own matching (pipelines/latin-vulgate/lexicon), CC BY-SA 4.0",
]
LICENSE = "CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/)"


def read_overrides() -> dict[str, str]:
    p = HERE / "data/overrides.tsv"
    if not p.exists():
        return {}
    out = {}
    with open(p, encoding="utf-8") as f:
        for row in csv.DictReader((line for line in f if not line.startswith("#")), delimiter="\t"):
            out[row["entry"]] = row["lila"]
    return out


def read_held() -> set[str]:
    """Entries the council left unresolved (data/council.tsv, status "unresolved")."""
    p = HERE / "data/council.tsv"
    if not p.exists():
        return set()
    with open(p, encoding="utf-8") as f:
        return {r["entry"] for r in csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t") if r["status"] == "unresolved"}


def load(sources: list[str]) -> tuple[L.Bank, list[D.Entry]]:
    bank = L.Bank.build(L.read_zip(fetch.path_of("lila"), strict=True))
    entries: list[D.Entry] = []
    for s in sources:
        entries += D.read_entries(fetch.path_of(s), s, strict=True)
    return bank, entries


def _cand_cell(c) -> str:
    return f"{c.item.id}|{c.item.label}|{c.item.pos}|{round(c.fit.score, 2)}"


def write_links(path: Path, links: list[Link]) -> int:
    rows = sorted(links, key=lambda k: k.entry.id)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        w.writerow(["entry", "source", "headword", "homograph", "pos", "lila", "lila_label", "stage", "score", "why"])
        for k in rows:
            e = k.entry
            why = k.why + ("".join(f"+corrected {c}" for c in e.corrected) if e.corrected else "")
            w.writerow([e.id, e.source, e.headword, e.homograph or "", e.pos or "", k.item.id if k.item else "", k.item.label if k.item else "", k.stage, f"{k.score:.3f}" if k.item else "", why])
    return len(rows)


def write_review(path: Path, links: list[Link]) -> int:
    rows = sorted((k for k in links if k.stage == "review"), key=lambda k: k.entry.id)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        w.writerow(["entry", "headword", "pos", "cls", "gender", "gloss", "reason", "c1", "c2", "c3", "c4", "c5"])
        for k in rows:
            e = k.entry
            cells = [_cand_cell(c) for c in k.candidates[:5]]
            w.writerow([e.id, e.headword, e.pos or "", e.cls or "", "".join(sorted(e.genders)), e.gloss, k.reason, *cells, *[""] * (5 - len(cells))])
    return len(rows)


def stats(links: list[Link]) -> dict:
    out: dict = {}
    for src in sorted({k.entry.source for k in links}):
        ls = [k for k in links if k.entry.source == src]
        n = len(ls)
        by = Counter(k.stage for k in ls)
        reasons = Counter(k.reason for k in ls if k.stage == "review")
        real = [k for k in ls if k.entry.kind != "spur"]
        linked = sum(1 for k in ls if k.item)
        cumulative, run = {}, 0
        for st in ["override", "exact", "variant", "fuzzy"]:
            run += by.get(st, 0)
            cumulative[st] = {"linked": run, "pct": round(100 * run / n, 2)}
        out[src] = {
            "entries": n,
            "stages": {st: {"count": by.get(st, 0), "pct": round(100 * by.get(st, 0) / n, 2)} for st in STAGES},
            "cumulative": cumulative,
            "linked": linked,
            "linkedPct": round(100 * linked / n, 2),
            "linkedPctExcludingSpurious": round(100 * sum(1 for k in real if k.item) / max(1, len(real)), 2),
            "review": dict(sorted(reasons.items())),
            "distinctLila": len({k.item.id for k in ls if k.item}),
        }
    return out


def sha256(p: Path) -> str:
    return fetch.sha256(p)


def git_sha() -> str:
    try:
        return subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def probe(matcher: Matcher, entries: list[D.Entry], entry_id: str) -> None:
    e = next((x for x in entries if x.id == entry_id), None)
    if e is None:
        sys.exit(f"no entry {entry_id}")
    print(e)
    for name, cs in (("exact", matcher.exact_candidates(e)), ("variant", matcher.variant_candidates(e)), ("fuzzy", matcher.fuzzy_candidates(e)[:10])):
        print(f"-- {name}")
        for c in cs:
            print(f"   {c.item.id:18} {c.item.label:20} {c.item.pos:12} {c.item.infl or '':6} {''.join(sorted(c.item.genders)):3} {c.fit.score:+.2f} {c.route} {c.fit.why}")
    print("-- decision", matcher.link_all([x for x in entries if x.norm == e.norm and x.source == e.source])[[x.id for x in entries if x.norm == e.norm and x.source == e.source].index(e.id)].__dict__ | {"entry": e.id, "candidates": "…"})


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=[*SOURCES, "all"], default="all")
    ap.add_argument("--probe")
    args = ap.parse_args(argv)
    sources = list(SOURCES) if args.source == "all" else [args.source]
    if args.probe:
        sources = [args.probe.split(":", 1)[0]]
    t0 = time.time()
    bank, entries = load(sources)
    matcher = Matcher(bank, read_overrides(), read_held())
    if args.probe:
        probe(matcher, entries, args.probe)
        return 0
    print(f"read {len(bank.items)} LiLa items, {len(entries)} entries ({time.time() - t0:.0f} s)")
    links = matcher.link_all(entries)
    OUT.mkdir(parents=True, exist_ok=True)
    files = {"links.tsv": write_links(OUT / "links.tsv", links), "review.tsv": write_review(OUT / "review.tsv", links)}
    st = stats(links)
    (OUT / "stats.json").write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    files["stats.json"] = None
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "gitSha": git_sha(),
        "license": LICENSE,
        "attribution": ATTRIBUTION,
        "inputs": {s["id"]: s["sha256"] for s in fetch.sources()},
        "corrections": [{"id": c.id, "source": c.source, "record": c.record, "field": c.field, "old": c.old, "new": c.new, "evidence": c.evidence, "decidedBy": c.decided_by} for c in corrections.load()],
        "outputs": {name: {"bytes": (OUT / name).stat().st_size, "sha256": sha256(OUT / name), "rows": rows} for name, rows in files.items()},
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for src, s in st.items():
        print(f"{src}: {s['entries']} entries, linked {s['linked']} ({s['linkedPct']} %)")
        for stg in STAGES:
            print(f"   {stg:9} {s['stages'][stg]['count']:6}  {s['stages'][stg]['pct']:6.2f} %")
        print(f"   review reasons: {s['review']}")
    print(f"wrote {OUT} ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
