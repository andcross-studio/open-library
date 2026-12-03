#!/usr/bin/env python3
"""The council for items that cannot be matched cleanly (decisions maintainers, 2026-11-13).

Two members only: a Codex member (gpt-6.1-terra) and a Claude member (Claude Opus 5.5). Each gets
the same packets and answers alone; where both give the same answer, it becomes the resolution
(`data/overrides.tsv`, decided_by "council codex+opus"); where they differ, both answers are
recorded and the item stays unresolved. Nobody guesses beyond the evidence: "unsure" is an answer.

    python3 -I pipelines/latin-vulgate/lexicon/council.py pack     # packets → .data/council/packets/ (+ lila.tsv)
    python3 -I pipelines/latin-vulgate/lexicon/council.py merge    # answers → data/council.tsv, data/overrides.tsv

Items: every review.tsv row, every override, and the precision samples' `?` rows. A packet item
holds the entry (headword, grammar, first gloss, its own text), where it is printed (scan page,
image URL, OCR snippet), its numbered homographs with their current links, and up to eight LiLa
candidates (label, POS, inflection, gender, written forms, a hypolemma's lemma, and the base
family: other lemmas LiLa derives from the same base). Members may search lila.tsv for a record
that is not among the candidates.

An answer, one JSON object per line in .data/council/answers/<member>/<packet>.jsonl:

    {"item": "ls:caelum1", "answer": "lemma:92231" | "none" | "unsure",
     "typo": null | {"field": "orth" | "text", "old": "...", "new": "..."},
     "reason": "a short reason from the evidence"}

"none" means: no LiLa record is this entry's word. A typo is a suspected error in the entry as
Perseus has it, for the lead to check on the scan before it becomes a correction.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build as B  # noqa: E402
import match as M  # noqa: E402
import scans  # noqa: E402

OUT = Path(os.environ.get("LATLEX_OUT", HERE / ".data/out"))
COUNCIL = OUT.parent / "council"
PACKET_SIZE = 105
MEMBERS = {"codex": "Codex gpt-6.1-terra", "opus": "Claude Opus 5.5"}
DECIDED_BY = "council codex+opus"


def _item_json(bank, k, siblings, texts, why_here: str) -> dict:
    e = k.entry
    hit = scans.locate(e.source, e.headword)
    cands = {}
    for c in k.candidates:
        cands[c.item.id] = c
    # widen: every exact-form record, the variants, the fuzzy candidates (including soft edits)
    m = bank["matcher"]
    for c in [*m.exact_candidates(e), *m.variant_candidates(e), *m.fuzzy_candidates(e)[:12]]:
        cands.setdefault(c.item.id, c)
    for i in bank["bank"].lookup(e.norm):
        cands.setdefault(i.id, M.Candidate(i, M.fit(e, i), "form"))
    ordered = sorted(cands.values(), key=lambda c: (-c.fit.score, M._id_key(c.item.id)))[:8]
    family = bank["family"]
    out_c = []
    for c in ordered:
        i = c.item
        lemma = bank["bank"].lemma_of(i.id)
        fam = [l for l in family.get(i.base, []) if l != i.label][:5] if i.base else []
        out_c.append({
            "lila": i.id, "label": i.label, "pos": i.pos, "infl": i.infl, "gender": "".join(sorted(i.genders)),
            "forms": list(i.forms[:5]), "lemma": f"{lemma} {bank['bank'].items[lemma].label}" if lemma != i.id else None,
            "baseFamily": fam, "fit": round(c.fit.score, 2), "found": c.route,
        })
    return {
        "item": e.id,
        "why": why_here,
        "current": {"lila": k.item.id, "label": k.item.label, "stage": k.stage} if k.item else None,
        "entry": {
            "source": {"ls": "Lewis & Short 1879", "elem": "Lewis, Elementary Latin Dictionary 1890"}[e.source],
            "headword": e.headword, "homograph": e.homograph, "pos": e.pos, "class": e.cls,
            "gender": "".join(sorted(e.genders)), "alternatives": list(e.alts), "gloss": e.gloss,
            "text": texts.get(e.id, ""),
        },
        "printed": {"cite": hit.cite(), "confirmed": hit.confirmed, "image": hit.image, "ocr": hit.snippet[:300]} if hit else None,
        "homographs": [{"item": s.entry.id, "gloss": s.entry.gloss, "current": s.item.id if s.item else None} for s in siblings if s.entry.id != e.id],
        "candidates": out_c,
    }


ROUNDS = {1: ("packets", "answers"), 2: ("packets-r2", "answers-r2")}


def pack(round_no: int = 1) -> int:
    bank, entries = B.load(list(B.SOURCES))
    texts: dict[str, str] = {}
    import dictionary as D
    import fetch

    for s in B.SOURCES:  # once more, for the entries' own text
        D.read_entries(fetch.path_of(s), s, texts=texts)
    overrides = B.read_overrides()
    matcher = M.Matcher(bank, {})  # the council sees the automatic result, not the old overrides
    links = matcher.link_all(entries)
    by_id = {k.entry.id: k for k in links}
    family: dict[str, list[str]] = defaultdict(list)
    for i in bank.items.values():
        if i.base and i.kind == "lemma":
            family[i.base].append(i.label)
    groups = defaultdict(list)
    for k in links:
        if k.entry.homograph is not None:
            groups[(k.entry.source, k.entry.norm)].append(k)
    items: dict[str, str] = {}
    if round_no == 1:
        for k in links:
            if k.stage == "review":
                items[k.entry.id] = f"review: {k.reason}"
        for eid in overrides:
            items[eid] = "override to re-decide (it was model-reviewed, not council-decided)"
        for p in sorted((HERE / "labels").glob("*-*.tsv")):
            with open(p, encoding="utf-8") as f:
                for r in csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"):
                    if r["label"] in {"?", "n"}:
                        items.setdefault(r["entry"], f"dubious link from the precision sample ({r['label']}): {r['note']}")
    else:
        # round 2: links the first round showed to be dubious. Numbered homographs the matcher linked
        # while a sibling went to review (round-1 members found several linked to the other
        # sibling's lemma by LiLa's base families), and linked numbered homographs whose lemma has
        # a same-spelled rival of the same part of speech and class.
        first = set()
        for p in (COUNCIL / ROUNDS[1][0]).glob("*.jsonl"):
            first |= {json.loads(x)["item"] for x in open(p, encoding="utf-8")}
        for g in groups.values():
            if any(x.stage == "review" for x in g):
                for k in g:
                    if k.stage != "review" and k.entry.id not in first:
                        items[k.entry.id] = "dubious link: a numbered homograph linked while a sibling went to review"
        for k in links:
            if k.item and k.entry.homograph is not None and k.stage == "exact" and k.entry.id not in first:
                if any(i.kind == "lemma" and i.id != k.item.id and i.pos == k.item.pos and i.cls == k.item.cls for i in bank.lookup(k.entry.norm)):
                    items.setdefault(k.entry.id, "dubious link: a same-spelled LiLa lemma of the same part of speech and class")
    ctx = {"bank": bank, "matcher": matcher, "family": family}
    out = [_item_json(ctx, by_id[eid], groups.get((by_id[eid].entry.source, by_id[eid].entry.norm), []), texts, why) for eid, why in sorted(items.items())]
    pdir = COUNCIL / ROUNDS[round_no][0]
    (COUNCIL / ROUNDS[round_no][1] / "codex").mkdir(parents=True, exist_ok=True)
    (COUNCIL / ROUNDS[round_no][1] / "opus").mkdir(parents=True, exist_ok=True)
    pdir.mkdir(parents=True, exist_ok=True)
    for old in pdir.glob("*.jsonl"):
        old.unlink()
    for n in range(0, len(out), PACKET_SIZE):
        with open(pdir / f"p{n // PACKET_SIZE + 1:03d}.jsonl", "w", encoding="utf-8") as f:
            for it in out[n : n + PACKET_SIZE]:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    if round_no != 1:
        print(f"{len(out)} items in {(len(out) + PACKET_SIZE - 1) // PACKET_SIZE} packets → {pdir}")
        return 0
    with open(COUNCIL / "lila.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["lila", "label", "pos", "infl", "gender", "forms", "lemma", "base"])
        for i in bank.items.values():
            w.writerow([i.id, i.label, i.pos, i.infl or "", "".join(sorted(i.genders)), "|".join(i.forms), bank.lemma_of(i.id) if i.parent else "", i.base or ""])
    print(f"{len(out)} items in {(len(out) + PACKET_SIZE - 1) // PACKET_SIZE} packets → {pdir}")
    return 0


def read_answers(member: str) -> dict[str, dict]:
    out = {}
    for p in sorted(p for _, adir in ROUNDS.values() for p in (COUNCIL / adir / member).glob("*.jsonl")):
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if line:
                a = json.loads(line)
                out[a["item"]] = a
    return out


def decide(codex: str, opus: str, known: set[str]) -> str | None:
    """The resolution when both members give the same, valid answer; otherwise None.
    "none" from both resolves to "-" (decided: no LiLa lemma); "unsure" never resolves."""
    if codex != opus or codex in {"unsure", "missing", ""}:
        return None
    if codex == "none":
        return "-"
    return codex if codex in known else None


def merge() -> int:
    items = {}
    for p in sorted(p for pdir, _ in ROUNDS.values() for p in (COUNCIL / pdir).glob("*.jsonl")):
        for line in open(p, encoding="utf-8"):
            it = json.loads(line)
            items[it["item"]] = it
    ans = {m: read_answers(m) for m in MEMBERS}
    import lila as L
    import fetch

    known = {i.id for i in L.read_zip(fetch.path_of("lila"))}
    rows, resolved, problems = [], {}, []
    for eid, it in sorted(items.items()):
        a, b = ans["codex"].get(eid), ans["opus"].get(eid)
        ca = (a or {}).get("answer", "missing")
        cb = (b or {}).get("answer", "missing")
        for name, x in (("codex", ca), ("opus", cb)):
            if x not in {"none", "unsure", "missing"} and x not in known:
                problems.append(f"{eid}: {name} answered {x}, not a LiLa ID")
        res = decide(ca, cb, known)
        if res is not None:
            resolved[eid] = (res, a, b, it)
            status = "resolved"
        elif it.get("current") and it["why"].startswith("dubious link"):
            status = "disputed"  # the automatic link stays; the council did not agree on it
        else:
            status = "unresolved"
        rows.append([eid, it["entry"]["headword"], it["why"], ca, (a or {}).get("reason", ""), cb, (b or {}).get("reason", ""),
                     status, res or "",
                     json.dumps((a or {}).get("typo"), ensure_ascii=False) if (a or {}).get("typo") else "",
                     json.dumps((b or {}).get("typo"), ensure_ascii=False) if (b or {}).get("typo") else ""])
    with open(HERE / "data/council.tsv", "w", encoding="utf-8", newline="") as f:
        f.write(f"# The council (council.py): {MEMBERS['codex']} and {MEMBERS['opus']}, each alone on the same packets. resolution is set only where both agree.\n")
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["entry", "headword", "why", "codex", "codex_reason", "opus", "opus_reason", "status", "resolution", "codex_typo", "opus_typo"])
        w.writerows(rows)
    # overrides: council decisions replace everything that was not council-decided
    path = HERE / "data/overrides.tsv"
    head = [line for line in open(path, encoding="utf-8") if line.startswith("#")]
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.writelines(head)
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["entry", "lila", "decided_by", "note"])
        for eid, (res, a, b, it) in sorted(resolved.items()):
            w.writerow([eid, res, DECIDED_BY, f"codex: {a.get('reason', '')} | opus: {b.get('reason', '')}"])
    counts = defaultdict(int)
    for r in rows:
        counts[r[7]] += 1
    print(dict(counts), "problems:", len(problems))
    for p in problems[:20]:
        print("  ", p)
    return 0


def _md(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def report() -> int:
    """docs/data/latin-lexicon-council-2026-11-13.md: corrections, every council item, what is open."""
    import corrections as C

    with open(HERE / "data/council.tsv", encoding="utf-8") as f:
        rows = list(csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"))
    stats = json.loads((OUT / "stats.json").read_text(encoding="utf-8"))
    prs = json.loads((HERE / "data/report-prs.json").read_text(encoding="utf-8"))
    res = [r for r in rows if r["status"] == "resolved"]
    unres = [r for r in rows if r["status"] != "resolved"]

    def kind(r):
        a, b = r["codex"], r["opus"]
        if a == b == "unsure":
            return "both unsure"
        if "unsure" in (a, b):
            return "one unsure"
        if "missing" in (a, b):
            return "an answer missing"
        if r["status"] == "disputed":
            return "disputed links (current link kept)"
        return "different answers"

    by_kind: dict[str, int] = defaultdict(int)
    for r in unres:
        by_kind[kind(r)] += 1
    by_why: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        w = r["why"] if r["why"].startswith("review") else r["why"].split(" (")[0]
        by_why[w][0 if r["status"] == "resolved" else 1] += 1
    L = []
    L.append("# Latin lexicon: corrections and council report (2026-11-13)\n")
    L.append("Corrections policy: typos fixed only as overrides with provenance; a two-member")
    L.append(f"council ({MEMBERS['codex']} and {MEMBERS['opus']}; no other members) on every item that could not be matched")
    L.append("cleanly; agreement becomes the resolution (`decided_by: council codex+opus`), disagreement stays open. Built by")
    L.append("`pipelines/latin-vulgate/lexicon/council.py`; the full table with both members' reasons is `pipelines/latin-vulgate/lexicon/data/council.tsv`.\n")
    L.append("## (a) Corrections\n")
    L.append("All in `pipelines/latin-vulgate/lexicon/data/corrections.tsv` (applied at load time; the pinned sources are untouched).\n")
    L.append("| id | PR | source | record | old | new | evidence | decided by | note |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for c in C.load():
        pr = next((u for lo, hi, u in prs["pr_for"] if lo <= c.id <= hi), "")
        L.append(f"| {c.id} | {pr} | {c.source} | `{c.record}` | {_md(c.old)} | {_md(c.new)} | {_md(c.evidence)} | {_md(c.decided_by)} | {_md(c.note)} |")
    one = [r for r in rows if bool(r["codex_typo"]) != bool(r["opus_typo"]) or (r["codex_typo"] and r["opus_typo"] and r["codex_typo"] != r["opus_typo"])]
    L.append("")
    L.append(f"Typos flagged by only one member ({len(one)}), not corrected (no agreement; to check on the scan in a later round):\n")
    for r in one:
        t = json.loads(r["codex_typo"] or r["opus_typo"])
        L.append(f"- `{r['entry']}` ({'codex' if r['codex_typo'] else 'opus'}): {t['field']} {_md(t['old'])} → {_md(t['new'])}")
    L.append("")
    L.append("## Council summary\n")
    L.append(f"Items: **{len(rows)}**. Resolved (both agree): **{len(res)}** "
             f"({sum(1 for r in res if r['resolution'] != '-')} to a LiLa ID, {sum(1 for r in res if r['resolution'] == '-')} to \"no LiLa lemma\"). "
             f"Unresolved: **{len(unres)}** ({', '.join(f'{v} {k}' for k, v in sorted(by_kind.items()))}). PR: {prs['council']}.\n")
    L.append("Round 1 (4,149 items): every review row, the five earlier model-reviewed overrides, and the precision samples' `?` rows. "
             "Round 2 (863 items): links the matcher had made that round 1 showed to be doubtful (numbered homographs linked while a sibling "
             "went to review, and homographs with a same-spelled rival lemma); there agreement replaced or confirmed the link, and a "
             "`disputed` link keeps the matcher's answer. An unresolved item stays in review (`council unresolved`), never linked by elimination.\n")
    L.append("| why the item was there | resolved | unresolved |")
    L.append("|---|---:|---:|")
    for w, (a, b) in sorted(by_why.items(), key=lambda x: -sum(x[1])):
        L.append(f"| {_md(w)} | {a} | {b} |")
    L.append("")
    L.append("## (c) Still unresolved\n")
    for src, s in stats.items():
        L.append(f"- {src}: {s['stages']['review']['count']} entries in review after the council ({s['linkedPct']} % linked; review reasons {s['review']}).")
    n_held = sum(1 for r in unres if r["status"] == "unresolved")
    n_disp = sum(1 for r in unres if r["status"] == "disputed")
    L.append(f"- Council items left open: {len(unres)}: {n_held} unresolved (held in review, `council unresolved`) and {n_disp} disputed links (the matcher's link kept, or back in review when a sibling's decision took its lemma). By kind: {', '.join(f'{v} {k}' for k, v in sorted(by_kind.items()))}.")
    L.append(f"- Typos flagged by only one member: {len(one)} (listed under (a)); none corrected.")
    L.append("")
    L.append("## (b) Every council item\n")
    L.append("`resolution`: the LiLa ID both chose, `-` (both: no LiLa lemma), or empty (unresolved). Reasons: `data/council.tsv`.\n")
    L.append("| entry | headword | why | codex | opus | resolution |")
    L.append("|---|---|---|---|---|---|")
    for r in rows:
        L.append(f"| `{r['entry']}` | {_md(r['headword'])} | {_md(r['why'][:40])} | {r['codex']} | {r['opus']} | {r['resolution']} |")
    out = HERE.parent.parent / "docs/data/latin-lexicon-council-2026-11-13.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(rows)} items)")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "pack":
        sys.exit(pack(int(sys.argv[2]) if len(sys.argv) > 2 else 1))
    sys.exit({"merge": merge, "report": report}[cmd]())
