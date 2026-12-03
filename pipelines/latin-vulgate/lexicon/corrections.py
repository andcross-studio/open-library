"""Corrections to the reference data, kept as overrides with provenance (data/corrections.tsv).

The pinned inputs are never edited. A correction names the source (`ls`, `elem`, `lila`), the
record (an entry ID such as `ls:circumsessio`, or a LiLa ID such as `lemma:88705`), the field, the
value as the source has it (`old`) and the value it should have (`new`), the evidence (for the
dictionaries, the leaf and page of the printed 1879 or 1890 book: `scans.py`), and who decided.

Fields:

    orth    a dictionary entry's headword as printed (its first <orth>)
    text    any other text of a dictionary entry: `old` must occur exactly once in the entry
    label   a LiLa record's label
    form    one of a LiLa record's written forms (ontolex:writtenRep)
    pos     a LiLa record's part of speech; infl: its inflection type

A correction applies before anything is read from the record, so what is derived from it (the
grammar, the gloss, the matching keys) follows. A correction whose `old` value is no longer in the
source stops the build: the source changed, so the correction must be looked at again.
"""

from __future__ import annotations

import csv
import dataclasses
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATH = HERE / "data/corrections.tsv"
COLUMNS = ["id", "source", "record", "field", "old", "new", "evidence", "decided_by", "note"]
DICTIONARY_FIELDS = {"orth", "text"}
LILA_FIELDS = {"label", "form", "pos", "infl"}


class StaleCorrection(ValueError):
    pass


@dataclass(frozen=True)
class Correction:
    id: str
    source: str
    record: str
    field: str
    old: str
    new: str
    evidence: str
    decided_by: str
    note: str = ""


def load(path: Path = PATH) -> list[Correction]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"))
    out = []
    seen = set()
    for r in rows:
        c = Correction(**{k: r.get(k, "") or "" for k in COLUMNS})
        allowed = LILA_FIELDS if c.source == "lila" else DICTIONARY_FIELDS
        if c.source not in {"ls", "elem", "lila"} or c.field not in allowed:
            raise ValueError(f"correction {c.id}: unknown source or field ({c.source}, {c.field})")
        if not (c.id and c.record and c.old and c.evidence and c.decided_by) or c.old == c.new:
            raise ValueError(f"correction {c.id}: id, record, old, evidence and decided_by are required, and new must differ")
        if c.id in seen:
            raise ValueError(f"correction {c.id}: duplicate id")
        seen.add(c.id)
        out.append(c)
    return out


def by_record(corrections: list[Correction], source: str) -> dict[str, list[Correction]]:
    out: dict[str, list[Correction]] = defaultdict(list)
    for c in corrections:
        if c.source == source:
            out[c.record].append(c)
    return out


def apply_to_element(el: ET.Element, fixes: list[Correction]) -> None:
    """Apply dictionary corrections to an entry element, in place."""
    for c in fixes:
        if c.field == "orth":
            orth = next(el.iter("orth"), None)
            if orth is None or " ".join("".join(orth.itertext()).split()) != c.old:
                raise StaleCorrection(f"correction {c.id}: {c.record} has no headword {c.old!r}")
            for child in list(orth):
                orth.remove(child)
            orth.text = c.new
            continue
        slots = []
        for node in el.iter():
            if node.text and c.old in node.text:
                slots.append((node, "text", node.text.count(c.old)))
            if node is not el and node.tail and c.old in node.tail:
                slots.append((node, "tail", node.tail.count(c.old)))
        if sum(n for _, _, n in slots) != 1:
            raise StaleCorrection(f"correction {c.id}: {c.old!r} occurs {sum(n for _, _, n in slots)} times in {c.record}, not once")
        node, attr, _ = slots[0]
        setattr(node, attr, getattr(node, attr).replace(c.old, c.new))


def apply_to_item(item, fixes: list[Correction]):
    """A LiLa item with the corrections applied (items are immutable)."""
    for c in fixes:
        if c.field == "label":
            if item.label != c.old:
                raise StaleCorrection(f"correction {c.id}: {c.record} is labelled {item.label!r}, not {c.old!r}")
            item = dataclasses.replace(item, label=c.new)
        elif c.field == "form":
            if c.old not in item.forms:
                raise StaleCorrection(f"correction {c.id}: {c.record} has no written form {c.old!r}")
            item = dataclasses.replace(item, forms=tuple(c.new if f == c.old else f for f in item.forms))
        elif c.field == "pos":
            if item.pos != c.old:
                raise StaleCorrection(f"correction {c.id}: {c.record} has POS {item.pos!r}, not {c.old!r}")
            item = dataclasses.replace(item, pos=c.new)
        elif c.field == "infl":
            if item.infl != c.old:
                raise StaleCorrection(f"correction {c.id}: {c.record} has inflection {item.infl!r}, not {c.old!r}")
            item = dataclasses.replace(item, infl=c.new)
    return item
