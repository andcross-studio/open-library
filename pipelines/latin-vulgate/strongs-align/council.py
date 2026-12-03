#!/usr/bin/env python3
"""The council for Strong's numbers the map cannot settle (review.tsv).

Two members only: Codex gpt-6.1-terra and Claude Opus 5.5 (no other model, no substitute). Each gets
the same packets and answers alone. Where both give the same answer it becomes an override
(`data/overrides.tsv`, decided_by "council codex+opus"); where they differ both answers are recorded
in `data/council.tsv` and the number stays in review as "council unresolved". "unsure" is an answer.

    python3 -I pipelines/latin-vulgate/strongs-align/council.py pack             # .data/council/packets/*.jsonl (+ ls.tsv)
    python3 -I pipelines/latin-vulgate/strongs-align/council.py merge            # answers → data/council.tsv, data/overrides.tsv
    python3 -I pipelines/latin-vulgate/strongs-align/council.py report           # → docs/data/strongs-latin-report.md

A packet item: the number (lemma, transliteration, part of speech, STEPBible gloss, Strong's own
definition and KJV renderings, Abbott-Smith or BDB, occurrences), why it is in review, and up to six
Latin candidates with their evidence (aligned links, share, the gloss check, the Lewis & Short
entry's opening text) and up to two aligned verses each, Vulgate text included. Members may answer
with any Lewis & Short entry (`ls.tsv` lists them all), not only the candidates.

An answer, one JSON object per line in .data/council/answers/<member>/<packet>.jsonl:

    {"item": "G1205", "answer": ["ls:venio"] | "none" | "unsure", "reason": "short, from the evidence"}

A list is the Lewis & Short entries that render the number, best first (several for one-to-many);
"none" means no Latin word corresponds (a name Lewis & Short lacks, a particle the Vulgate leaves
untranslated).
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bible as B  # noqa: E402

OUT = Path(os.environ.get("STRLAT_OUT", HERE / ".data/out"))
COUNCIL = OUT.parent / "council"
PACKET_SIZE = 100
MEMBERS = {"codex": "Codex gpt-6.1-terra", "opus": "Claude Opus 5.5"}
DECIDED_BY = "council codex+opus"
REPORT = HERE.parent.parent / "docs/data/strongs-latin-report.md"


def _rows(name: str) -> list[dict]:
    with open(OUT / name, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


# --- pack ---------------------------------------------------------------------------------------


def pack() -> int:
    import build as BD
    import fetch

    analyzer, lexicon = BD.load_latin()
    numbers = BD.load_numbers()
    vul = B.read_vulgate(fetch.path_of("vulgate"))
    tv = B.read_tvtms(fetch.path_of("tvtms"))
    latin_of: dict[str, str] = {}  # tagged ref → Vulgate text of its unit
    for t in ("NT", "OT"):
        for u in BD.build_units(t, numbers):
            text = " ".join(vul[r] for r in u.latin)
            for r in u.tagged:
                latin_of[B.fmt_ref(r)] = text
    ev: dict[str, list[dict]] = defaultdict(list)
    for r in _rows("evidence.tsv"):
        ev[r["strongs"]].append(r)
    current: dict[str, list[dict]] = defaultdict(list)
    for r in _rows("map.tsv"):
        current[r["strongs"]].append(r)
    todo = [(r["strongs"], r["reason"], "review") for r in _rows("review.tsv")]
    for sid, why in sample(current):
        todo.append((sid, why, "sample"))
    items = []
    for sid, why, kind in todo:
        num = numbers[sid]
        cands, seen = [], set()
        for c in sorted(ev[sid], key=lambda c: (-int(c["links"]), -float(c["soft_a"]) - float(c["soft_b"]))):
            if c["node"] in seen:
                continue
            seen.add(c["node"])
            ls = c["ls"].split()
            cands.append({
                "node": c["node"], "label": c["label"], "ls": ls[:3],
                "ls_headword": lexicon.ls[ls[0]].headword if ls and ls[0] in lexicon.ls else "",
                "ls_text": lexicon.texts.get(ls[0], "")[:400] if ls else "",
                "aligned_links": int(c["links"]), "share": float(c["share"]), "soft": round(float(c["soft_a"]) + float(c["soft_b"]), 2),
                "gloss": c["gloss"], "gloss_shared": c["gloss_shared"],
                "verses": [{"ref": x, "latin": latin_of.get(x, "")[:300]} for x in c["examples"].split()[:2]],
            })
            if len(cands) == 6:
                break
        occ = int(ev[sid][0]["occurrences"]) if ev[sid] else 0
        item = {"item": sid, "kind": kind, "lemma": num.lemma, "translit": num.translit, "pos": sorted(num.pos), "name": num.name,
                "gloss": num.gloss, "strongs_english": " ".join(num.english.split())[:600],
                "occurrences": occ, "why": why, "candidates": cands}
        if kind == "sample":
            item["current"] = [x["ls"] or x["lila"] for x in current[sid]]
        items.append(item)
    pk = COUNCIL / "packets"
    pk.mkdir(parents=True, exist_ok=True)
    for old in pk.glob("*.jsonl"):
        old.unlink()
    for k in range(0, len(items), PACKET_SIZE):
        with open(pk / f"{k // PACKET_SIZE + 1:02}.jsonl", "w", encoding="utf-8") as f:
            for it in items[k:k + PACKET_SIZE]:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    with open(COUNCIL / "ls.tsv", "w", encoding="utf-8") as f:
        f.write("entry\theadword\tpos\tgloss\n")
        for e in lexicon.ls.values():
            if e.source == "ls":
                f.write(f"{e.id}\t{e.headword}\t{e.pos or ''}\t{e.gloss}\n")
    print(f"{len(items)} items in {(len(items) + PACKET_SIZE - 1) // PACKET_SIZE} packets → {pk}")
    return 0


SAMPLE_PER_STAGE = 40


def sample(current: dict[str, list[dict]]) -> list[tuple[str, str]]:
    """A precision sample of accepted mappings: SAMPLE_PER_STAGE numbers per testament and stage, in a
    fixed sha256 order (so a rebuild draws the same numbers while they keep their stage)."""
    import hashlib

    by: dict[tuple[str, str], list[str]] = defaultdict(list)
    for sid, rs in current.items():
        if rs[0]["stage"] != "override":
            by[(sid[0], rs[0]["stage"])].append(sid)
    out = []
    for (_, stage), sids in sorted(by.items()):
        for sid in sorted(sids, key=lambda x: hashlib.sha256(x.encode()).hexdigest())[:SAMPLE_PER_STAGE]:
            rs = current[sid]
            out.append((sid, f"precision sample: mapped ({stage}) to " + ", ".join(f"{r['ls'] or r['lila']} {r['ls_headword'] or r['lila_label']}" for r in rs)))
    return out


# --- merge --------------------------------------------------------------------------------------


def _answers(member: str) -> dict[str, dict]:
    out = {}
    for p in sorted((COUNCIL / "answers" / member).glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                a = json.loads(line)
                out[a["item"]] = a
    return out


def _norm_answer(a) -> tuple[str, ...] | str:
    if a is None:
        return "missing"
    v = a.get("answer")
    if isinstance(v, list):
        return tuple(x.strip() for x in v if x.strip()) or "unsure"
    v = (v or "").strip().lower()
    return v if v in ("none", "unsure") else "unsure"


def _cell(v) -> str:
    return " ".join(v) if isinstance(v, tuple) else v


def merge() -> int:
    items = {}
    for p in sorted((COUNCIL / "packets").glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            it = json.loads(line)
            items[it["item"]] = it
    review = {sid: {"reason": it["why"], "kind": it["kind"], "current": tuple(it.get("current", ()))} for sid, it in items.items()}
    known = {e for e in (l.split("\t")[0] for l in (COUNCIL / "ls.tsv").read_text(encoding="utf-8").splitlines()[1:])}
    ans = {m: _answers(m) for m in MEMBERS}
    council_rows, overrides = [], []
    for sid in sorted(review, key=lambda s: (s[0], int(s[1:]))):
        a, b = _norm_answer(ans["codex"].get(sid)), _norm_answer(ans["opus"].get(sid))
        for v in (a, b):
            if isinstance(v, tuple):
                bad = [x for x in v if x not in known]
                if bad:
                    print(f"{sid}: unknown entries {bad} (answer treated as unsure)", file=sys.stderr)
        a = a if not isinstance(a, tuple) or all(x in known for x in a) else "unsure"
        b = b if not isinstance(b, tuple) or all(x in known for x in b) else "unsure"
        agree = a == b or (isinstance(a, tuple) and isinstance(b, tuple) and set(a) == set(b))
        resolved = agree and a not in ("unsure", "missing")
        ra = (ans["codex"].get(sid) or {}).get("reason", "")
        rb = (ans["opus"].get(sid) or {}).get("reason", "")
        kind, cur = review[sid]["kind"], review[sid]["current"]
        if kind == "sample":
            # a sample item keeps its mapping unless both members agree on another answer
            confirmed = resolved and isinstance(a, tuple) and set(a) == set(cur)
            status = "confirmed" if confirmed else ("corrected" if resolved else "disputed")
            council_rows.append([sid, kind, review[sid]["reason"], _cell(a), ra, _cell(b), rb, status, _cell(a) if resolved else "",
                                 "y" if isinstance(a, tuple) and set(a) == set(cur) else "", "y" if isinstance(b, tuple) and set(b) == set(cur) else ""])
            if status != "corrected":
                continue
        else:
            council_rows.append([sid, kind, review[sid]["reason"], _cell(a), ra, _cell(b), rb, "resolved" if resolved else "unresolved",
                                 _cell(a) if resolved else "", "", ""])
        if resolved:
            note = f"codex: {ra} | opus: {rb}".replace("\t", " ").replace("\n", " ")
            for node in (a if isinstance(a, tuple) else ("-",)):
                overrides.append([sid, node, DECIDED_BY, note])
    with open(HERE / "data/council.tsv", "w", encoding="utf-8", newline="") as f:
        f.write("# The council (council.py): Codex gpt-6.1-terra and Claude Opus 5.5, each alone on the same packets; resolved only where both agree.\n")
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["strongs", "kind", "why", "codex", "codex_reason", "opus", "opus_reason", "status", "resolution",
                    "codex_confirms", "opus_confirms"])
        w.writerows(council_rows)
    with open(HERE / "data/overrides.tsv", "w", encoding="utf-8", newline="") as f:
        f.write("# Council decisions for numbers the map could not settle (docs/data/strongs-latin.md). All rows of a number replace the\n"
                "# automatic decision, in order: a Lewis & Short entry (ls:<key>), a LiLa ID, or - for no Latin equivalent.\n")
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["strongs", "node", "decided_by", "note"])
        w.writerows(overrides)
    st = Counter((r[1], r[7]) for r in council_rows)
    print(f"{len(council_rows)} items: {dict(st)}; {len(overrides)} override rows")
    return 0


# --- report -------------------------------------------------------------------------------------


def report(prs: list[str]) -> int:
    st = json.loads((OUT / "stats.json").read_text())
    mp, rv, nn = _rows("map.tsv"), _rows("review.tsv"), _rows("none.tsv")
    council = []
    p = HERE / "data/council.tsv"
    if p.exists():
        with open(p, encoding="utf-8") as f:
            council = list(csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"))
    L = ["# Strong's → Latin: coverage, ranking, numbers with no mapping, disputes", "",
         "Generated by `pipelines/latin-vulgate/strongs-align/council.py report` from a build of `pipelines/latin-vulgate/strongs-align` (method in its README,",
         "file contract in `docs/data/strongs-latin.md`). Data CC BY-SA 4.0; not published without maintainers's yes. Quotes Strong's",
         "lemmas and STEPBible glosses (Tyndale House / STEPBible.org, CC BY 4.0) and Lewis & Short headwords (Perseus, CC BY-SA 4.0).",
         "", "## 1. Coverage", "",
         "| | numbers | used by Strong's | mapped | of which with a Lewis & Short entry | one-to-many | review | none |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k, name in (("G", "Greek (G)"), ("H", "Hebrew/Aramaic (H)")):
        s = st[k]
        L.append(f"| {name} | {s['numbers']:,} | {s['used']:,} | {s['mapped']:,} | {s['mappedWithLewisShort']:,} | {s['oneToMany']:,} | {s['review']:,} | {s['none']:,} |")
    L += ["", "Mapped numbers by stage:", ""]
    for k in ("G", "H"):
        L.append(f"- {k}: " + ", ".join(f"{n} {v:,}" for n, v in sorted(st[k]["stages"].items(), key=lambda x: -x[1])))
    per: dict[str, int] = Counter(r["strongs"] for r in mp)
    L += ["", "Latin words per mapped number:", "", "| | 1 | 2 | 3 | 4+ |", "|---|---:|---:|---:|---:|"]
    for k in ("G", "H"):
        c = Counter(min(v, 4) for s, v in per.items() if s[0] == k)
        L.append(f"| {k} | {c[1]:,} | {c[2]:,} | {c[3]:,} | {c[4]:,} |")
    L += ["", "## 2. One-to-many: ranking and representation", "",
          "A number maps to every Latin word that passes. Rank 1 needs enough aligned links (both alignment directions agree:",
          "2, or 1 for a number used at most three times) and a gloss match. Each further word needs at least a tenth of the",
          "number's aligned links and a gloss match too (a weak, one-stem match needs a fifth). Words are ranked by aligned links;",
          "`share` in `map.tsv` is each word's fraction of the number's aligned links, so consumers can weight or cut. A word that",
          "aligns but fails the gloss check is dropped and kept in `evidence.tsv` as `rejected`. One row per Latin word: `ls` is",
          "the best Lewis & Short entry for its LiLa record (the entry spelled like the record, a full entry before a",
          "cross-reference), `ls_also` and `elem` the record's other Lewis & Short and Lewis 1890 entries, `lila` the LiLa ID.", "",
          "Examples (rank: Lewis & Short entry, share):", ""]
    for sid in ("G3056", "G26", "G846", "G3754", "G5100", "H1697", "H7307", "H2617"):
        rs = [r for r in mp if r["strongs"] == sid]
        if rs:
            L.append(f"- {sid} {rs[0]['lemma']}: " + "; ".join(f"{r['rank']}: {r['ls_headword'] or r['lila_label']} ({r['ls'] or r['lila']}) {r['share']}" for r in rs))
    smp = [r for r in council if r.get("kind") == "sample"]
    if smp:
        L += ["", "Precision sample (40 accepted numbers per testament and stage, or all of a smaller stage; fixed hash order;",
              "judged by both council members alone; model-labelled, not by people). *Rank 1 right*: the member's answer",
              "includes the mapping's rank-1 Lewis & Short entry. *Same set*: both members give exactly the mapped entries",
              "(stricter: a member listing one more or one fewer rendering counts against it). Where both agreed on another",
              "answer it became an override. After this sample the `aligned-name` stage was withdrawn: a rare name spelled",
              "like a Lewis & Short name is mostly a classical namesake, so such names are now `none`.", "",
              "| testament | stage | n | rank 1 right: Codex | Opus | both | same set: both |", "|---|---|---:|---:|---:|---:|---:|"]
        groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for r in smp:
            stage = re.search(r"mapped \(([^)]+)\)", r["why"]).group(1)
            groups[(r["strongs"][0], stage)].append(r)

        def r1(r: dict, who: str) -> bool:
            cur = re.findall(r"(ls:\S+|lemma:\d+|hypolemma:\d+)", r["why"].split(" to ", 1)[1])
            return bool(cur) and cur[0] in r[who].split()

        for (t, stage), rs in sorted(groups.items()):
            n = len(rs)
            a, b = sum(r1(r, "codex") for r in rs), sum(r1(r, "opus") for r in rs)
            both = sum(r1(r, "codex") and r1(r, "opus") for r in rs)
            same = sum(r["codex_confirms"] == "y" and r["opus_confirms"] == "y" for r in rs)
            L.append(f"| {t} | {stage} | {n} | {a / n:.0%} | {b / n:.0%} | {both / n:.0%} | {same / n:.0%} |")
    L += ["", "## 3. Numbers with no Latin mapping", ""]
    by_reason: dict[str, list[dict]] = defaultdict(list)
    for r in nn:
        by_reason[re.sub(r" \(.*\)$", "", r["reason"])].append(r)
    L += ["| reason | G | H |", "|---|---:|---:|"]
    for reason, rs in sorted(by_reason.items(), key=lambda x: -len(x[1])):
        L.append(f"| {reason} | {sum(1 for r in rs if r['strongs'][0] == 'G'):,} | {sum(1 for r in rs if r['strongs'][0] == 'H'):,} |")
    for reason, rs in sorted(by_reason.items(), key=lambda x: -len(x[1])):
        L += ["", f"### {reason} ({len(rs):,})", ""]
        L.append("; ".join(f"{r['strongs']} {r['lemma']}" + (f" “{r['gloss']}”" if r["gloss"] and not reason.startswith("proper") else "")
                           + (f" → {m.group(1)}" if (m := re.search(r"\((?:Latin |best )(.+)\)$", r["reason"])) else "") for r in rs))
    L += ["", "## 4. Disputed mappings flagged for review", ""]
    rev_c = [r for r in council if r.get("kind", "review") == "review"]
    smp = [r for r in council if r.get("kind") == "sample"]
    if rev_c:
        cs = Counter(r["status"] for r in rev_c)
        L += [f"Council (Codex gpt-6.1-terra and Claude Opus 5.5, each alone on the same evidence; agreement → override): "
              f"{len(rev_c):,} review items, {cs['resolved']:,} resolved, {cs['unresolved']:,} unresolved. Both answers and reasons "
              "are in `pipelines/latin-vulgate/strongs-align/data/council.tsv`.", ""]
    L += [f"Still in review after the council: {len(rv):,} numbers (G {sum(1 for r in rv if r['strongs'][0] == 'G'):,}, "
          f"H {sum(1 for r in rv if r['strongs'][0] == 'H'):,}).", "",
          "| number | lemma | gloss | why | Codex | Opus | top candidates |", "|---|---|---|---|---|---|---|"]
    cmap = {r["strongs"]: r for r in rev_c}
    for r in rv:
        c = cmap.get(r["strongs"], {})
        cands = ", ".join(x.split("|")[1] + (f" ({x.split('|')[2]})" if x.split("|")[2] else "") for x in (r["c1"], r["c2"], r["c3"]) if x)
        L.append(f"| {r['strongs']} | {r['lemma']} | {r['gloss']} | {r['reason'][:90]} | {c.get('codex', '')} | {c.get('opus', '')} | {cands} |".replace("\n", " "))
    if prs:
        L += ["", "## PRs", ""] + [f"- {p}" for p in prs]
    REPORT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {REPORT} ({len(L)} lines)")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "pack":
        sys.exit(pack())
    if cmd == "merge":
        sys.exit(merge())
    if cmd == "report":
        sys.exit(report(sys.argv[2:]))
    sys.exit(__doc__)
