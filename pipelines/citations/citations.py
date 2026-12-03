"""Where the Fathers cite Scripture, from the books' exports (`andcross_book`): the pack's `cited_passages` and
`citations` tables, which the study's Fathers tab reads (stdlib only).

The record is `andcross-citations/1` (canonical citations export format, as the citations-only export record; the
interim CCEL feed for the volumes with no export takes the same shape): a passage (the paragraph that cites, its text
whole) and its citations (each a verse range, the reference as printed, where it stands in the paragraph).

What counts (extraction rules):
- a work of `work.kind` `editorial`, `introduction` or `front` gives none (the editors' matter, not the Fathers);
- a note flagged `note.remark` (the American editor's remark) gives none; `note.editorial` is ignored (the export sets
  it on every note until the book side fixes it);
- counted: inline `ref`s (origin `text`), margin references (`mref`, origin `margin`) and a note's `refs` at its call
  (origin `note`);
- tier: a reference with `cf` alludes (`allusion`); every other quotes or cites (`quote`).
Only the series volumes (a meta `series`: ANF, NPNF) are the Fathers; Tozer, Bosworth and Foxe are left out.

Offsets are UTF-16 code units into the passage's `text` (the export's), as every offset in the pack. Verse keys are
build_corpus.py's (book * 1e6 + chapter * 1e3 + verse); a whole chapter spans verses 0–999.
"""
from __future__ import annotations

import json
import pathlib
import re

CONTRACT = "andcross-citations/1"
SKIP_KINDS = {"editorial", "introduction", "front"}
TEXT_TYPES = {"paragraph", "verse", "list"}
NO_TEXT = {"fn", "mref", "mnote", "pb", "ix", "pix", "sec", "qs", "qe", "es", "ee"}
OSIS = re.compile(r"^([1-4]?[A-Za-z]+)\.(\d+)(?:\.(\d+))?$")


def u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def verse_keys(osis: str, book_no: dict) -> list[tuple[int, int]]:
    """An OSIS reference ("John.1.1", "Ps.23", "Gen.1.1-Gen.2.3", "Matt.5.3 Luke.6.20") as (from, to) verse keys; a
    reference across books, or to a book the pack doesn't know, gives none."""
    out = []
    for one in osis.split():
        a, _, b = one.partition("-")
        ma, mb = OSIS.match(a), OSIS.match(b) if b else None
        if not ma or (b and not mb) or ma.group(1) not in book_no or (mb and mb.group(1) != ma.group(1)):
            continue
        base = book_no[ma.group(1)] * 1_000_000
        c1, v1 = int(ma.group(2)), int(ma.group(3)) if ma.group(3) else None
        if mb:
            c2, v2 = int(mb.group(2)), int(mb.group(3)) if mb.group(3) else None
        else:
            c2, v2 = c1, v1
        lo = base + c1 * 1000 + (v1 if v1 is not None else 0)
        hi = base + c2 * 1000 + (v2 if v2 is not None else 999)
        if lo <= hi:
            out.append((lo, hi))
    return out


def places(c, out: list, at: list | None = None) -> list:
    """`c` walked as the export's `text` is: [(UTF-16 offset, origin, payload)] for each note call (`fn`: its id), margin
    reference (`mref`: the node) and inline reference (`ref`: (osis, its printed words))."""
    at = [0] if at is None else at
    if isinstance(c, str):
        at[0] += u16(c)
    elif isinstance(c, list):
        for x in c:
            places(x, out, at)
    elif isinstance(c, dict):
        t = c.get("t")
        if t == "fn":
            out.append((at[0], "note", c.get("id") if isinstance(c.get("id"), str) else c.get("source_ccel")))
        elif t == "mref":
            out.append((at[0], "margin", c))
        elif t == "ref":
            start, words = at[0], []

            def flat(n):
                if isinstance(n, str):
                    words.append(n)
                elif isinstance(n, list):
                    for x in n:
                        flat(x)
                elif isinstance(n, dict) and n.get("t") not in NO_TEXT:
                    flat(n.get("c", []))
            flat(c.get("c", []))
            places(c.get("c", []), out, at)
            out.append((start, "text", (c.get("osis") or "", "".join(words), bool(c.get("cf")))))
        elif t not in NO_TEXT:
            places(c.get("c", []), out, at)
    return out


def from_export(records: list[dict], meta: dict, book_no: dict, ord_base: int = 0) -> tuple[list, list]:
    """A volume's `cited_passages` rows and `citations` rows (the record above), in reading order."""
    volume = records[0]["volume"]
    status = meta.get("status") or "draft"
    notes = {r["ccel_id"]: r for r in records if r.get("type") == "note" and not r.get("dropped")}
    labels = {}   # a division head's short label, by its div
    for r in records:
        if r.get("type") == "heading" and r.get("division") and r.get("div_path") and not r.get("dropped"):
            labels.setdefault(r["div_path"][-1], r["division"].get("label") or "")
    passages, cites = [], []
    for r in records:
        w = r.get("work")
        if r.get("type") not in TEXT_TYPES or r.get("dropped") or not w or w.get("kind") in SKIP_KINDS:
            continue
        found = []   # (at, osis, label, tier, origin)
        for at, origin, x in places(r.get("c", []), []):
            if origin == "note":
                note = notes.get(x)
                if not note or (note.get("note") or {}).get("remark"):
                    continue
                text = note.get("text") or ""
                for ref in note.get("refs") or []:
                    label = text.encode("utf-16-le")[2 * ref["start"]:2 * ref["end"]].decode("utf-16-le")
                    found.append((at, ref["osis"], label, "quote", "note"))
            elif origin == "margin":
                osis = x.get("osis") or []
                osis = " ".join(osis) if isinstance(osis, list) else osis
                if osis:
                    found.append((at, osis, x.get("house") or osis, "allusion" if x.get("cf") else "quote", "margin"))
            elif x[0]:
                found.append((at, x[0], x[1], "allusion" if x[2] else "quote", "text"))
        rows = [(at, osis, " ".join(label.split()), tier, origin, keys)
                for at, osis, label, tier, origin in found if (keys := verse_keys(osis, book_no))]
        if not rows:
            continue
        pid = f"{volume}:{r['ccel_id']}"
        author = w.get("author")
        div = (r.get("div_path") or [""])[-1]
        passages.append({
            "id": pid, "ord": ord_base + r["seq"], "volume": volume,
            "work_key": w.get("key") or f"{volume}:{w.get('div')}", "ccel_id": r["ccel_id"],
            "locator": div, "author": author.get("name") if isinstance(author, dict) else author,
            "work": w.get("running") or w.get("title") or "", "place": labels.get(div) or None,
            "text": r.get("text") or "", "source": "andcross_book", "status": status})
        n = 0
        for at, osis, label, tier, origin, keys in rows:
            for lo, hi in keys:
                cites.append({"passage_id": pid, "n": n, "osis": osis, "from_vk": lo, "to_vk": hi, "label": label,
                              "at": at, "tier": tier, "origin": origin})
                n += 1
    return passages, cites


def from_dir(d: pathlib.Path, book_no: dict, read) -> tuple[list, list, dict]:
    """Every series volume's export in `d` (fetch_andcross_book.py): (passages, citations, per-volume counts).
    `read(path)` reads an export's records (andcross_book.read)."""
    passages, cites, counts = [], [], {}
    for k, f in enumerate(sorted(d.glob("*.content.jsonl"))):
        meta_path = f.with_name(f.name.replace(".content.jsonl", ".content.meta.json"))
        meta = json.loads(meta_path.read_text("utf-8")) if meta_path.exists() else {}
        if not meta.get("series"):
            continue   # not the Fathers (Tozer, Bosworth, Foxe)
        p, c = from_export(read(f), meta, book_no, ord_base=(k + 1) * 10_000_000)
        passages += p
        cites += c
        counts[f.name.removesuffix(".content.jsonl")] = {
            "passages": len(p), "quote": sum(x["tier"] == "quote" for x in c),
            "allusion": sum(x["tier"] == "allusion" for x in c), "status": meta.get("status")}
    return passages, cites, counts
