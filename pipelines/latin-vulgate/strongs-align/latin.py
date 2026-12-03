"""The Latin side: a Vulgate word → candidate lexicon nodes → Lewis & Short / Lewis 1890 entries.

A *node* is what the alignment pairs with a Strong's number:
- `lemma:N` / `hypolemma:N`: a LiLa Lemma Bank record. A WORDS dictionary line becomes the LiLa
  records that have its dictionary form with a fitting part of speech (and, where both say,
  declension or conjugation and gender); ties are kept.
- `ls:<key>`: a Lewis & Short entry with that headword and part of speech that LiLa lacks.
- `ww:<form>|<pos>`: a WORDS line neither LiLa nor Lewis & Short has (no entry to point at).
- `form:<word>`: a word WORDS cannot analyze (mostly Hebrew names: Abraham, Isaac): the LiLa
  records or Lewis & Short entries spelled like it, if any, are its entries.

`Lexicon.entries(node)` gives the dictionary entries a node stands for, through the Latin lexicon's
own links (pipelines/latin-vulgate/lexicon, `links.tsv`): every Lewis & Short and Lewis 1890 entry linked to
the LiLa record (or, for a lemma, to one of its hypolemmas when none is linked to it directly).
"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "lexicon"))  # after this folder: its build.py, fetch.py are ours
import dictionary as D  # noqa: E402
import lila as L  # noqa: E402
from normalize import norm  # noqa: E402

import whitaker as W  # noqa: E402

# WORDS part of speech → the LiLa / Lewis & Short coarse parts of speech it may be
POS_OK = {
    "noun": {"noun", "proper_noun"},
    "proper_noun": {"proper_noun", "noun"},
    "adjective": {"adjective", "numeral", "pronoun"},  # tuus, noster: WORDS adjectives, LiLa pronouns
    "verb": {"verb"},
    "adverb": {"adverb", "conjunction", "particle"},
    "preposition": {"preposition", "adverb"},
    "conjunction": {"conjunction", "adverb", "particle"},
    "interjection": {"interjection"},
    "pronoun": {"pronoun", "adjective"},
    "numeral": {"numeral", "adjective"},
}
POS_PRIMARY = {"noun": "noun", "proper_noun": "proper_noun", "adjective": "adjective", "verb": "verb",
               "adverb": "adverb", "preposition": "preposition", "conjunction": "conjunction", "pronoun": "pronoun",
               "numeral": "numeral", "interjection": "interjection"}
_CLASS = {("N", 1): "n1", ("N", 2): "n2", ("N", 3): "n3", ("N", 4): "n4", ("N", 5): "n5",
          ("V", 1): "v1", ("V", 2): "v2", ("V", 3): "v3", ("V", 4): "v4", ("V", 5): "virr", ("V", 6): "virr",
          ("ADJ", 1): "a12", ("ADJ", 2): "a12", ("ADJ", 3): "a3"}


def _fit(e: W.Entry, item: L.Item, linked: bool) -> tuple:
    """How well a LiLa record fits a WORDS line whose form it has, compared as a tuple: no
    declension/conjugation or gender conflict first, then a record the Latin lexicon linked a
    dictionary entry to (over an unlinked duplicate: LiLa has two deus), then a name for a name and
    a common noun for a common noun, then the primary part of speech (et: the conjunction over
    the adverb)."""
    conflicts = 0
    cls = _CLASS.get((e.pos, e.which))
    if cls and item.cls and item.cls != "inv" and cls != item.cls:
        conflicts += 1
    if e.pos == "N" and e.gender in "MFN" and item.genders and e.gender.lower() not in item.genders:
        conflicts += 1
    same_kind = not (e.pos == "N" and (e.kind == "N") != (item.pos == "proper_noun"))
    primary = POS_PRIMARY.get(e.coarse_pos) in (None, item.pos)
    return (-conflicts, linked, same_kind, primary)


@dataclass
class Lexicon:
    bank: L.Bank
    links: dict[str, list[tuple[str, str]]]  # LiLa ID → [(entry ID, source)], from links.tsv
    ls: dict[str, D.Entry]  # Lewis & Short entries by ID
    ls_by_norm: dict[str, list[str]] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)  # entry ID → plain text (first 1,200 characters)
    entry_lila: dict[str, str] = field(default_factory=dict)  # entry ID → its LiLa ID (links.tsv)
    _node_cache: dict[int, tuple[str, ...]] = field(default_factory=dict)

    @classmethod
    def load(cls, lila_zip: Path, ls_xml: Path, elem_xml: Path, links_tsv: Path) -> Lexicon:
        bank = L.Bank.build(L.read_zip(lila_zip, strict=True))
        links: dict[str, list[tuple[str, str]]] = defaultdict(list)
        with open(links_tsv, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                if r["lila"]:
                    links[r["lila"]].append((r["entry"], r["source"]))
        texts: dict[str, str] = {}
        ls = {e.id: e for e in D.read_entries(ls_xml, "ls", strict=True, texts=texts)}
        for e in D.read_entries(elem_xml, "elem", strict=True, texts=texts):
            ls[e.id] = e
        by_norm: dict[str, list[str]] = defaultdict(list)
        for e in ls.values():
            if e.source == "ls" and e.kind != "spur":
                by_norm[e.norm].append(e.id)
        entry_lila = {e: lid for lid, es in links.items() for e, _ in es}
        return cls(bank, dict(links), ls, dict(by_norm), texts, entry_lila)

    # --- WORDS line → nodes ---------------------------------------------------------------------

    def nodes_of(self, e: W.Entry) -> tuple[str, ...]:
        if e.id in self._node_cache:
            return self._node_cache[e.id]
        pos = e.coarse_pos
        ok = POS_OK.get(pos, {pos})
        items = [i for i in self.bank.lookup(e.citation) if i.pos in ok]
        if items:
            fit = {i.id: _fit(e, i, i.id in self.links) for i in items}
            best = max(fit.values())
            out = tuple(i for i, f in fit.items() if f == best)
        else:
            ls = [x for x in self.ls_by_norm.get(e.citation, ()) if (self.ls[x].pos or pos) in ok]
            # no record with a fitting part of speech: a same-spelled record LiLa files under another
            # (WORDS' noun mille is LiLa's numeral) rather than a node with no entry at all
            other = [i.id for i in self.bank.lookup(e.citation) if i.id in self.links and i.pos != "proper_noun"]
            out = tuple(f"ls:{x[3:]}" for x in ls) or tuple(other) or (f"ww:{e.citation}|{pos}",)
        self._node_cache[e.id] = out
        return out

    def word_nodes(self, analyses: list[tuple[W.Entry, ...]], word: str) -> list[tuple[str, ...]]:
        """One tuple of candidate nodes per word part (host, enclitic). A compound WORDS splits
        (unusquisque = unus + quisque) stays one word when LiLa has it whole."""
        if len(analyses) == 2 and any(e.pos == "PACK" for e in analyses[1]):
            whole = [i.id for i in self.bank.lookup(norm(word)) if i.pos in ("pronoun", "adjective")]
            if whole:
                return [tuple(whole)]
        out = []
        for entries in analyses:
            if entries:
                out.append(tuple(dict.fromkeys(n for e in entries for n in self.nodes_of(e))))
            else:
                out.append(self.unknown_nodes(word))
        return out

    # a name's Latin endings back to the forms a dictionary prints (Jordanem → Jordanis, Iordanes)
    _NAME_ENDINGS = (("orum", ("us", "i")), ("ibus", ("is", "es", "")), ("ae", ("a", "e", "es", "am", "as")), ("am", ("a", "as")),
                     ("as", ("a",)), ("em", ("is", "es", "")), ("um", ("us", "um")), ("is", ("us", "es", "")),
                     ("os", ("us",)), ("i", ("us", "is")), ("o", ("us",)), ("e", ("es", "a")), ("en", ("es",)))

    def unknown_nodes(self, word: str) -> tuple[str, ...]:
        """A word WORDS cannot analyze: a LiLa noun or name with its spelling or, by a Latin
        ending, its dictionary form; else `form:<word>`."""
        w = norm(word)
        keys = [w]
        if word[:1].isupper():
            keys += [w[: -len(end)] + rep for end, reps in self._NAME_ENDINGS if w.endswith(end) and len(w) > len(end) + 2 for rep in reps]
        for key in keys:
            items = [i for i in self.bank.lookup(key) if i.pos in ("proper_noun", "noun")]
            if items:
                linked = [i.id for i in items if i.id in self.links]
                return tuple(linked or [i.id for i in items])
        return (f"form:{w}",)

    # --- node → dictionary entries --------------------------------------------------------------

    def entries(self, node: str) -> list[str]:
        """Lewis & Short and Lewis 1890 entry IDs for a node (L&S first), [] if there are none."""
        kind, _, rest = node.partition(":")
        if kind in ("lemma", "hypolemma"):
            got = list(self.links.get(node, ()))
            if not got and kind == "lemma":
                for h in self.bank.hypolemmas_of.get(node, ()):
                    got += self.links.get(h, ())
            label = norm(self.bank.items[node].label) if node in self.bank.items else ""
            if not any(src == "ls" for _, src in got) and node in self.bank.items:
                # Lewis & Short filed the word under a same-spelled LiLa record of a neighbouring part
                # of speech (ut: the conjunction's record has only Lewis 1890; L&S is on the adverb's)
                me = self.bank.items[node]
                ok = POS_OK.get(me.pos, {me.pos}) | {me.pos}
                for i in self.bank.lookup(label):
                    if i.id != node and i.pos in ok and norm(i.label) == label:
                        got += [t for t in self.links.get(i.id, ()) if t[1] == "ls"]
            out = [x for x, _ in sorted(set(got), key=lambda t: self._entry_rank(t[0], t[1], label))]
            return self._follow_see(node, out)
        if kind == "ls":
            lid = self.entry_lila.get(node)
            elem = [x for x, src in self.links.get(lid, ()) if src == "elem"] if lid else []
            return [node] + sorted(elem)
        if kind == "form":
            items = self.bank.lookup(rest)
            if items:
                return [x for i in items for x in self.entries(i.id)]
            return list(self.ls_by_norm.get(rest, ()))
        return []

    def _follow_see(self, node: str, out: list[str]) -> list[str]:
        """When the best Lewis & Short entry is only a cross-reference (caelus, "v. caelum"), put the
        entry it points to first, if that entry is linked to a variant of the same LiLa record (so
        caelum2 "heaven", not caelum1 "chisel")."""
        first = next((x for x in out if x.startswith("ls:")), None)
        e = self.ls.get(first) if first else None
        if not e or not e.see:
            return out
        group = self.bank.variant_group.get(node, frozenset({node}))
        for t in self.ls_by_norm.get(e.see, ()):
            if self.entry_lila.get(t) in group and t not in out[:1]:
                return [t] + [x for x in out if x != t]
        return out

    def _entry_rank(self, entry_id: str, source: str, label: str) -> tuple:
        """L&S before Lewis 1890; then the entry printed with the node's own spelling, a full
        entry before a cross-reference (deico "= dico"), the lower homograph number."""
        e = self.ls.get(entry_id)
        if e is None:
            return (source != "ls", 1, 1, entry_id)
        return (source != "ls", e.norm != label, bool(e.see) or e.kind not in ("main", "hapax", "greek"), e.homograph or 0, entry_id)

    def lila_of(self, node: str) -> list[str]:
        kind, _, rest = node.partition(":")
        if kind in ("lemma", "hypolemma"):
            return [node]
        if kind == "form":
            return [i.id for i in self.bank.lookup(rest)]
        if kind == "ls" and node in self.entry_lila:  # a council answer names the L&S entry; carry its LiLa link
            return [self.entry_lila[node]]
        return []

    def name_like(self, node: str) -> bool:
        if node in self.bank.items:
            return self.bank.items[node].pos == "proper_noun" or any(self.ls[e].proper for e in self.entries(node) if e in self.ls)
        if node.startswith("ls:") and node in self.ls:
            return self.ls[node].proper
        return node.startswith("form:") or node.endswith("|proper_noun")

    def pos_of(self, node: str) -> str | None:
        if node in self.bank.items:
            return self.bank.items[node].pos
        if node.startswith("ls:") and node in self.ls:
            return self.ls[node].pos
        if node.startswith("ww:"):
            return node.rsplit("|", 1)[-1]
        return None

    def label(self, node: str) -> str:
        if node in self.bank.items:
            return self.bank.items[node].label
        if node.startswith("ls:") and node in self.ls:
            return self.ls[node].headword
        return node.split(":", 1)[1].split("|")[0]
