"""Read the LiLa Lemma Bank (V1.2 Turtle, `rdf/lemmaBank.ttl`) straight from the pinned zip.

Only `lila:Lemma` and `lila:Hypolemma` subjects are kept (bases, prefixes and suffixes are not
needed for linking). The dump is D2RQ output in a narrow Turtle subset: prefixed names, plain
string literals with no escapes, `;` between predicates, `,` between objects, ` .` at the end of a
statement. `parse_turtle` reads exactly that and refuses anything else, so a future dump in another
shape stops the build instead of being half read.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from normalize import norm

_TOKEN = re.compile(r'"[^"]*"|[;,.]|[^\s;,"]+')

# LiLa POS (lila:hasPOS) → our coarse part of speech, shared with the dictionary readers.
POS = {
    "noun": "noun",
    "proper_noun": "proper_noun",
    "adjective": "adjective",
    "adverb": "adverb",
    "verb": "verb",
    "numeral": "numeral",
    "pronoun": "pronoun",
    "determiner": "pronoun",
    "adposition": "preposition",
    "coordinating_conjunction": "conjunction",
    "subordinating_conjunction": "conjunction",
    "interjection": "interjection",
    "particle": "particle",
    "other": "other",
}


def infl_class(code: str | None) -> str | None:
    """LiLa's inflection type (`n1`, `n2ne`, `v3r`, `v1d`, …) → our coarse class.

    Nouns n1–n5 by declension (Greek `e` forms with their declension); adjectives `a12` (n6*:
    first and second declension) and `a3` (n7*: third); verbs v1–v4 by conjugation, with v5
    (capio, iacio: third -io) as v3 and v6 (sum, fio, eo compounds) as `virr`; `inv` for
    invariable. `p` (pronominal) and bare `n` give None: no class to compare.
    """
    if not code:
        return None
    if code == "i":
        return "inv"
    m = re.fullmatch(r"n([1-7])(.*)", code)
    if m:
        d = m.group(1)
        return {"6": "a12", "7": "a3"}.get(d, "n" + d)
    m = re.fullmatch(r"v([1-6])[a-z]*", code)
    if m:
        d = m.group(1)
        return {"5": "v3", "6": "virr"}.get(d, "v" + d)
    return None


@dataclass(frozen=True)
class Item:
    """One LiLa lemma or hypolemma."""

    id: str  # "lemma:88705" or "hypolemma:97523"
    label: str
    forms: tuple[str, ...]  # ontolex:writtenRep, as LiLa writes them (lower case, u/v as LiLa has it)
    pos: str
    infl: str | None  # LiLa's code (n1, v3r, …)
    genders: frozenset[str] = frozenset()  # subset of {"m", "f", "n"}
    degree: str | None = None
    parent: str | None = None  # a hypolemma's lemma (lila:isHypolemma)
    variants: tuple[str, ...] = ()  # lila:lemmaVariant
    prosody: tuple[str, ...] = ()  # lila:prosodicRepresentation (few)
    base: str | None = None  # lila:hasBase, the word-formation family ("base:25")

    @property
    def kind(self) -> str:
        return self.id.split(":", 1)[0]

    @property
    def cls(self) -> str | None:
        return infl_class(self.infl)


_CURIE = {"lilaLemma": "lemma", "lilaIpoLemma": "hypolemma"}
_GENDER = {"masculine": "m", "feminine": "f", "neuter": "n"}


def _curie(name: str) -> str | None:
    prefix, _, local = name.partition(":")
    kind = _CURIE.get(prefix)
    return f"{kind}:{local}" if kind and local.isdigit() else None


def parse_turtle(lines: Iterable[str]) -> Iterator[tuple[str, dict[str, list[str]]]]:
    """(subject, {predicate: [objects]}) for every statement; literals keep their quotes."""
    subject: str | None = None
    preds: dict[str, list[str]] = {}
    pred: str | None = None
    expect = "subject"  # subject → predicate → object → (; , .)
    for lineno, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("@prefix"):
            if expect != "subject":
                raise ValueError(f"line {lineno}: @prefix inside a statement")
            continue
        for tok in _TOKEN.findall(s):
            if expect == "subject":
                subject, preds, expect = tok, {}, "predicate"
            elif expect == "predicate":
                pred, expect = tok, "object"
                preds.setdefault(pred, [])
            elif expect == "object":
                if tok in ";,.":
                    raise ValueError(f"line {lineno}: expected an object, got {tok!r}")
                preds[pred].append(tok)
                expect = "sep"
            else:  # sep
                if tok == ";":
                    expect = "predicate"
                elif tok == ",":
                    expect = "object"
                elif tok == ".":
                    yield subject, preds
                    expect = "subject"
                else:
                    raise ValueError(f"line {lineno}: expected ; , or ., got {tok!r}")
    if expect != "subject":
        raise ValueError("the Turtle ends inside a statement")


def _lit(tok: str) -> str:
    if not (tok.startswith('"') and tok.endswith('"')):
        raise ValueError(f"expected a string literal, got {tok!r}")
    return tok[1:-1]


def _local(tok: str) -> str:
    return tok.split(":", 1)[1]


def items_from(lines: Iterable[str]) -> Iterator[Item]:
    for subject, p in parse_turtle(lines):
        types = p.get("a", [])
        if "lila:Lemma" not in types and "lila:Hypolemma" not in types:
            continue
        iid = _curie(subject)
        if iid is None:
            raise ValueError(f"unexpected subject {subject}")
        pos = [_local(t) for t in p.get("lila:hasPOS", [])]
        infl = [_local(t) for t in p.get("lila:hasInflectionType", [])]
        parents = [c for c in map(_curie, p.get("lila:isHypolemma", [])) if c]
        yield Item(
            id=iid,
            label=_lit(p["rdfs:label"][0]) if p.get("rdfs:label") else "",
            forms=tuple(dict.fromkeys(_lit(t) for t in p.get("ontolex:writtenRep", []))),
            pos=POS.get(pos[0], "other") if pos else "other",
            infl=infl[0] if infl else None,
            genders=frozenset(_GENDER[_local(t)] for t in p.get("lila:hasGender", []) if _local(t) in _GENDER),
            degree=_local(p["lila:hasDegree"][0]) if p.get("lila:hasDegree") else None,
            parent=parents[0] if parents else None,
            variants=tuple(c for c in map(_curie, p.get("lila:lemmaVariant", [])) if c),
            prosody=tuple(_lit(t) for t in p.get("lila:prosodicRepresentation", [])),
            base=("base:" + _local(p["lila:hasBase"][0])) if p.get("lila:hasBase") else None,
        )


def read_zip(path: Path, member: str = "rdf/lemmaBank.ttl", fixes=None, strict: bool = False) -> list[Item]:
    """Every lemma and hypolemma in the pinned zip (the member sits under one top folder), with
    the LiLa corrections of data/corrections.tsv (or `fixes`) applied."""
    import corrections as C

    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.endswith("/" + member) or n == member]
        if len(names) != 1:
            raise ValueError(f"{path}: expected one {member}, found {names}")
        with z.open(names[0]) as f:
            items = list(items_from(io.TextIOWrapper(f, encoding="utf-8")))
    todo = C.by_record(C.load() if fixes is None else fixes, "lila")
    if todo:
        known = {i.id for i in items}
        missing = sorted(set(todo) - known)
        if strict and missing:
            raise C.StaleCorrection(f"corrections name LiLa records that do not exist: {', '.join(missing)}")
        items = [C.apply_to_item(i, todo[i.id]) if i.id in todo else i for i in items]
    return items


@dataclass
class Bank:
    """The Lemma Bank, indexed for matching."""

    items: dict[str, Item]
    by_form: dict[str, list[str]] = field(default_factory=dict)  # norm(form) → ids
    hypolemmas_of: dict[str, list[str]] = field(default_factory=dict)  # lemma → its hypolemmas
    variant_group: dict[str, frozenset[str]] = field(default_factory=dict)  # lemma → its variant group

    @classmethod
    def build(cls, items: Iterable[Item]) -> Bank:
        bank = cls(items={i.id: i for i in items})
        by_form: dict[str, list[str]] = defaultdict(list)
        hypo: dict[str, list[str]] = defaultdict(list)
        links: dict[str, set[str]] = defaultdict(set)
        for i in bank.items.values():
            for key in dict.fromkeys(norm(f) for f in (*i.forms, i.label) if f):
                if key:
                    by_form[key].append(i.id)
            if i.parent:
                hypo[i.parent].append(i.id)
            for v in i.variants:
                if v in bank.items:
                    links[i.id].add(v)
                    links[v].add(i.id)
        bank.by_form = {k: sorted(v, key=_id_order) for k, v in by_form.items()}
        bank.hypolemmas_of = {k: sorted(v, key=_id_order) for k, v in hypo.items()}
        # variant groups: the connected components of lila:lemmaVariant
        seen: set[str] = set()
        for start in sorted(links, key=_id_order):
            if start in seen:
                continue
            group, stack = set(), [start]
            while stack:
                x = stack.pop()
                if x in group:
                    continue
                group.add(x)
                stack.extend(links[x] - group)
            seen |= group
            frozen = frozenset(group)
            for x in group:
                bank.variant_group[x] = frozen
        return bank

    def lookup(self, key: str) -> list[Item]:
        return [self.items[i] for i in self.by_form.get(key, [])]

    def lemma_of(self, item_id: str) -> str:
        """A hypolemma's lemma (through hypolemmas of hypolemmas); a lemma is its own."""
        seen = set()
        while item_id.startswith("hypolemma:") and item_id not in seen:
            seen.add(item_id)
            parent = self.items[item_id].parent
            if not parent:
                break
            item_id = parent
        return item_id


def _id_order(i: str) -> tuple[int, int]:
    kind, _, n = i.partition(":")
    return (0 if kind == "lemma" else 1, int(n))
