"""Link dictionary entries to LiLa Lemma Bank IDs, in stages (README.md, "Method").

    exact    norm(headword) is a LiLa lemma's written form and the grammar agrees
    variant  a hypolemma's form (participles and the like), an alternative spelling of the entry,
             a LiLa lemmaVariant of a matched form, or the entry's own "= X" cross-reference
    fuzzy    same skeleton or one edit away, a clear winner over a threshold
    review   the rest: ambiguous ties, no candidate, or a low score, with their candidates

Every decision is a pure function of the entry and the Bank, so a rebuild gives the same links.
Overrides (data/overrides.tsv) win over every stage.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import permutations

from dictionary import Entry
from lila import Bank, Item
from math import perm as n_perms

from normalize import norm, skeleton

# --- compatibility --------------------------------------------------------------------------------

# Entry POS → LiLa POS it may be, with a weight (1 = the same part of speech).
_POS_OK: dict[str, dict[str, float]] = {
    "noun": {"noun": 1.0, "proper_noun": 0.6, "adjective": 0.3},
    "proper_noun": {"proper_noun": 1.0, "noun": 0.6, "adjective": 0.5},  # gentile names are adjectives in LiLa
    "adjective": {"adjective": 1.0, "numeral": 0.6, "pronoun": 0.5, "noun": 0.3, "proper_noun": 0.4},
    "participle": {"adjective": 1.0, "verb": 0.4},
    "verb": {"verb": 1.0},
    "adverb": {"adverb": 1.0, "conjunction": 0.6, "preposition": 0.5, "particle": 0.5, "other": 0.4},
    "numeral": {"numeral": 1.0, "adjective": 0.8, "adverb": 0.5},
    "pronoun": {"pronoun": 1.0, "adjective": 0.5},
    "preposition": {"preposition": 1.0, "adverb": 0.6},
    "conjunction": {"conjunction": 1.0, "adverb": 0.6, "particle": 0.5},
    "interjection": {"interjection": 1.0, "other": 0.5},
    "particle": {"particle": 1.0, "adverb": 0.6, "conjunction": 0.5},
}
# Class pairs that agree although they are spelled differently.
_CLS_OK = {("x3", "n3"), ("x3", "a3"), ("a12", "a12"), ("n1", "n1")}


@dataclass(frozen=True)
class Fit:
    score: float  # higher is better; below 0 means incompatible
    why: str


def fit(e: Entry, i: Item) -> Fit:
    """How well a LiLa item fits an entry's grammar. Negative means incompatible."""
    reasons: list[str] = []
    if e.pos is None:
        s = 0.5
    else:
        w = _POS_OK.get(e.pos, {}).get(i.pos)
        if w is None:
            return Fit(-1.0, f"pos {e.pos}≠{i.pos}")
        s = w
        reasons.append("pos" if w == 1.0 else f"pos~{i.pos}")
    ic = i.cls
    if e.cls and ic:
        if e.cls == ic or (e.cls, ic) in _CLS_OK:
            s += 0.3
            reasons.append("cls")
        elif e.proper and i.pos == "adjective" and {e.cls[:1], ic[:1]} == {"n", "a"} and e.cls[1:2] in "12" and ic == "a12":
            # gentile and family names (Sulpicius, Siculi) are first/second-declension adjectives in LiLa
            reasons.append("cls~name")
        elif e.proper and i.pos == "adjective" and e.cls == "n3" and ic == "a3":
            reasons.append("cls~name")
        elif e.cls == "inv" or ic == "inv":
            s -= 0.1
        else:
            s -= 0.4
            reasons.append(f"cls {e.cls}≠{ic}")
    if e.genders and i.genders:
        if e.genders & i.genders:
            s += 0.15 if e.genders == i.genders else 0.1
            reasons.append("gender")
        else:
            s -= 0.3
            reasons.append("gender≠")
    if e.pos == "verb" and i.pos == "verb" and i.infl:
        lila_dep = i.infl.endswith("d")
        if lila_dep == e.deponent:
            s += 0.05
        else:
            s -= 0.1
    # Nouns, verbs and adjectives print a genitive or principal parts; an entry with no grammar
    # at all is more likely the invariable word (ego the pronoun, not ego the rare noun).
    if e.bare and i.pos in {"noun", "verb", "adjective", "proper_noun"} and ic not in (None, "inv"):
        s -= 0.2
        reasons.append("bare")
    # Capitalized headwords are names; LiLa marks names proper_noun.
    if e.proper and i.pos == "proper_noun":
        s += 0.2
    elif not e.proper and i.pos == "proper_noun" and e.pos != "proper_noun":
        s -= 0.3
    elif e.proper and i.pos in {"noun"} and e.pos in {"proper_noun", None}:
        s -= 0.1
    return Fit(round(s, 6), "+".join(reasons) or "form")  # rounded: 0.3 - 0.4 + 0.1 is not below 0


# --- links ----------------------------------------------------------------------------------------


@dataclass
class Candidate:
    item: Item
    fit: Fit
    route: str  # how the candidate was found ("form", "hypolemma", "alt", "variant", "see", "skeleton", "edit1")


@dataclass
class Link:
    entry: Entry
    stage: str  # exact, variant, fuzzy, override, review, none
    item: Item | None = None
    score: float = 0.0
    why: str = ""
    reason: str = ""  # for review: ambiguous, no candidate, low score, spurious
    candidates: list[Candidate] = field(default_factory=list)


def _conf(fit_score: float, base: float, span: float) -> float:
    """Map a fit (about -1 … 1.7) onto the stage's confidence band [base, base + span]."""
    x = max(0.0, min(1.0, fit_score / 1.6))
    return round(base + span * x, 3)


# How far ahead the best candidate must be for a link without review.
MARGIN = 0.15
FUZZY_MIN = 0.85  # fit + route bonus a fuzzy candidate needs


class Matcher:
    def __init__(self, bank: Bank, overrides: dict[str, str] | None = None, held: set[str] | None = None):
        self.bank = bank
        self.overrides = overrides or {}
        # entries the council left unresolved (data/council.tsv): they stay in review, never linked
        # by elimination once a sibling's decision takes a lemma
        self.held = held or set()
        self.by_skeleton: dict[str, list[str]] = defaultdict(list)
        self.by_delete: dict[str, list[str]] = defaultdict(list)
        self._long_forms: list[tuple[str, str]] = []
        for iid, item in bank.items.items():
            keys = set()
            for f in (*item.forms, item.label):
                n = norm(f)
                if not n:
                    continue
                keys.add(n)
            for n in keys:
                self.by_skeleton[skeleton(n)].append(iid)
                if len(n) >= 6:  # the soft edit is tried only on headwords of 7 letters or more
                    self._long_forms.append((iid, n))
        self._prepared: set[str] = set()

    def prepare_edits(self, norms: Iterable[str]) -> None:
        """Index the one-deletion keys that these headwords can ask for (and only those): one
        pass over LiLa's longer forms, so the index stays small."""
        want: set[str] = set()
        new = [n for n in set(norms) if len(n) >= 7 and n not in self._prepared]
        for n in new:
            want.add(n)
            want |= _deletes(n)
        if not want:
            return
        for iid, f in self._long_forms:
            for d in (f, *_deletes(f)):
                if d in want:
                    self.by_delete[d].append(iid)
        self._prepared |= set(new)

    # stage helpers -------------------------------------------------------------------------------

    def _scored(self, e: Entry, items: Iterable[Item], route: str) -> list[Candidate]:
        out = []
        seen = set()
        for i in items:
            if i.id in seen:
                continue
            seen.add(i.id)
            out.append(Candidate(i, fit(e, i), route))
        out.sort(key=lambda c: (-c.fit.score, _id_key(c.item.id)))
        return out

    def exact_candidates(self, e: Entry) -> list[Candidate]:
        cands = self._scored(e, (i for i in self.bank.lookup(e.norm) if i.kind == "lemma"), "form")
        for c in cands:  # LiLa's label (its citation form) beats a secondary written form
            if norm(c.item.label) == e.norm:
                c.fit = Fit(c.fit.score + 0.1, c.fit.why)
        cands.sort(key=lambda c: (-c.fit.score, _id_key(c.item.id)))
        return cands

    def variant_candidates(self, e: Entry) -> list[Candidate]:
        cands: list[Candidate] = []
        # a hypolemma with the headword's form (participles, comparatives, …)
        hypo = [i for i in self.bank.lookup(e.norm) if i.kind == "hypolemma"]
        for c in self._scored(e, hypo, "hypolemma"):
            if e.of and self.bank.items[self.bank.lemma_of(c.item.id)].label and _norm_label(self.bank, self.bank.lemma_of(c.item.id)) == e.of:
                c.fit = Fit(c.fit.score + 0.3, c.fit.why + "+of")
            cands.append(c)
        # the entry's alternative spellings, as lemmas or hypolemmas
        for alt in e.alts:
            for c in self._scored(e, self.bank.lookup(alt), "alt"):
                c.fit = Fit(c.fit.score - 0.05, c.fit.why + f"+alt {alt}")
                cands.append(c)
        # LiLa's own variants of any lemma with the headword's form
        for i in self.bank.lookup(e.norm):
            for v in sorted(self.bank.variant_group.get(i.id, ()), key=_id_key):
                if v != i.id:
                    vi = self.bank.items[v]
                    f = fit(e, vi)
                    cands.append(Candidate(vi, Fit(f.score - 0.1, f.why + f"+variant of {i.id}"), "variant"))
        # "= X" / "v. X": a spelling that the dictionary itself sends to another headword
        if e.see:
            for c in self._scored(e, (i for i in self.bank.lookup(e.see) if i.kind == "lemma"), "see"):
                if _similar(e.norm, e.see):
                    c.fit = Fit(c.fit.score - 0.15, c.fit.why + f"+see {e.see}")
                    cands.append(c)
        return _best_per_item(cands)

    def fuzzy_candidates(self, e: Entry) -> list[Candidate]:
        """Candidates by spelling rules (`respellings`), by skeleton, and by one soft edit.

        Only a candidate whose grammar does not conflict (no class or gender mismatch, and the
        same part of speech when the entry has one) can win; the rest are shown in review."""
        n = e.norm
        if len(n) < 4:  # one- to three-letter skeletons match noise ("HS." → s)
            return []
        found: dict[str, str] = {}
        for form, rule in respellings(n, e):
            for i in self.bank.lookup(form):
                found.setdefault(i.id, f"rule {rule}")
        for iid in self.by_skeleton.get(skeleton(n), ()):
            found.setdefault(iid, "skeleton")
        for form, rule in respellings(n, e):
            if rule.startswith(("plural", "greek")):  # endings only: medial rules plus skeleton overreach
                for iid in self.by_skeleton.get(skeleton(form), ()):
                    found.setdefault(iid, f"skeleton+{rule}")
        if len(n) >= 7:
            self.prepare_edits([n])
            for d in (n, *_deletes(n)):
                for iid in self.by_delete.get(d, ()):
                    if iid not in found and _soft_edit1(n, self.bank.items[iid]):
                        found[iid] = "edit1"
        cands = []
        for iid, route in found.items():
            i = self.bank.items[iid]
            f = fit(e, i)
            conflict = "≠" in f.why or (e.pos is not None and f.why.startswith("pos~") and not e.proper)
            # a name respelled is still a name (Succi, a Thracian people, is not sucus "juice")
            conflict = conflict or (e.proper and i.pos not in {"proper_noun", "adjective"})
            bonus = {"rule": 0.3, "skeleton": 0.25, "edit1": 0.0}[route.split(" ")[0].split("+")[0]]
            if conflict:
                bonus -= 1.0
            cands.append(Candidate(i, Fit(f.score + bonus, f.why + f"+{route}"), route))
        cands.sort(key=lambda c: (-c.fit.score, _id_key(c.item.id)))
        return cands

    # one entry -------------------------------------------------------------------------------------

    def link(self, e: Entry, exclude: set[str] | None = None) -> Link:
        if e.id in self.overrides:
            target = self.overrides[e.id]
            if target == "-":
                return Link(e, "none", why="override: no LiLa lemma")
            return Link(e, "override", self.bank.items[target], 1.0, "override")
        if e.id in self.held:
            cands = _best_per_item([*self.exact_candidates(e), *self.variant_candidates(e), *self.fuzzy_candidates(e)[:5]])
            return Link(e, "review", reason="council unresolved", candidates=cands[:5])
        exclude = exclude or set()
        ex = [c for c in self.exact_candidates(e) if c.fit.score >= 0]
        pick = _decide(ex, exclude)
        if pick:
            return self.exact_or_variant(e, pick, ex)
        va = [c for c in self.variant_candidates(e) if c.fit.score >= 0]
        if not ex:
            pick = _decide(va, exclude)
            if pick:
                return Link(e, "variant", pick.item, _conf(pick.fit.score, 0.7, 0.25), f"{pick.route}:{pick.fit.why}", candidates=va)
        allc = ex + va
        # Fuzzy only for a headword LiLa has no record of at all: when LiLa has the very form
        # with other grammar (victrix, an adjective there), a near spelling (uectrix) is not
        # the answer; the reviewer sees the real records instead.
        if not allc and self.bank.lookup(e.norm):
            allc = self._scored(e, self.bank.lookup(e.norm), "form")[:5]
            return Link(e, "review", reason="spurious" if e.kind == "spur" else "low score", candidates=allc)
        if not allc:
            fz = [c for c in self.fuzzy_candidates(e) if c.fit.score >= 0]
            pick = _decide(fz, exclude)
            # one soft edit is shown to the reviewer, never linked: too many real words differ
            # by one letter (lanipes / linipes, omnimodo / omnimode)
            if pick and pick.fit.score >= FUZZY_MIN and pick.route != "edit1":
                return Link(e, "fuzzy", pick.item, _conf(pick.fit.score - 0.3, 0.5, 0.35), pick.fit.why, candidates=fz)
            allc = fz
            reason = "low score" if fz else "no candidate"
        else:
            reason = "ambiguous"
        if e.kind == "spur":
            reason = "spurious"
        return Link(e, "review", reason=reason, candidates=allc[:5])

    def exact_or_variant(self, e: Entry, pick: Candidate, ex: list[Candidate]) -> Link:
        """The exact link, unless a variant fits clearly better: a participle whose form LiLa
        has both as a noun lemma and as the verb's hypolemma (effūsus, adj. → the hypolemma of
        effundo, not effusus "a pouring out")."""
        va = [c for c in self.variant_candidates(e) if c.fit.score >= 0]
        better = [c for c in va if c.fit.score >= pick.fit.score + MARGIN]
        if better:
            vpick = _decide(better, set())
            if vpick:
                return Link(e, "variant", vpick.item, _conf(vpick.fit.score, 0.7, 0.25), f"{vpick.route}:{vpick.fit.why}+over {pick.item.id}", candidates=va)
        return Link(e, "exact", pick.item, _conf(pick.fit.score, 0.8, 0.2), pick.fit.why, candidates=ex)

    # every entry -----------------------------------------------------------------------------------

    def link_all(self, entries: list[Entry]) -> list[Link]:
        """Link every entry. Numbered homographs (malus 1, 2, 3) are decided together, so they
        spread over LiLa's lemmas instead of all taking the first."""
        self.prepare_edits(e.norm for e in entries)
        # Only numbered homographs (malus 1, 2, 3) are distinct words to spread over distinct
        # lemmas. Un-numbered entries that normalize alike are one word printed twice (Jēsus and
        # Ĭēsus): each is decided alone and they may share a lemma.
        groups: dict[tuple[str, str], list[Entry]] = defaultdict(list)
        for e in entries:
            # an entry with a decision (data/overrides.tsv) is decided alone: the decision wins
            grouped = e.homograph is not None and e.id not in self.overrides and e.id not in self.held
            groups[(e.source, e.norm) if grouped else (e.source, e.id)].append(e)
        out: dict[str, Link] = {}
        for group in groups.values():
            if len(group) == 1 or len(group) > 7:
                for e in group:
                    out[e.id] = self.link(e)
                continue
            for e, link in zip(group, self._link_group(group)):
                out[e.id] = link
        return [out[e.id] for e in entries]

    def _link_group(self, group: list[Entry]) -> list[Link]:
        cands = [[c for c in self.exact_candidates(e) if c.fit.score >= 0] for e in group]
        # only plausible lemmas take part in the assignment: a homograph is not pushed onto a
        # poor fit just because its sibling took the good one (acceptor 1 "receiver" must not
        # become LiLa's proper noun Acceptor)
        plausible = [[c for c in cs if c.fit.score >= cs[0].fit.score - 0.3] if cs else [] for cs in cands]
        ids = sorted({c.item.id for cs in plausible for c in cs}, key=_id_key)
        if not ids:
            return [self.link(e) for e in group]
        # the assignment of distinct lemmas (or none) that fits the group best
        table = [{c.item.id: c for c in cs} for cs in plausible]
        slots = ids + [None] * len(group)
        if n_perms(len(slots), len(group)) > 50_000:  # too many to try: decide one by one
            return [self.link(e) for e in group]
        best, best_total = None, float("-inf")
        for perm in permutations(slots, len(group)):
            total = 0.0
            ok = True
            for k, iid in enumerate(perm):
                if iid is None:
                    continue
                c = table[k].get(iid)
                if c is None:
                    ok = False
                    break
                total += c.fit.score + 1.0  # +1: linking beats leaving an entry out
            if ok and total > best_total + 1e-9:
                best, best_total = perm, total
        links = []
        for k, e in enumerate(group):
            iid = best[k] if best else None
            if iid is None:
                # Every plausible lemma went to a sibling (sum 2 "= eum" next to sum the verb;
                # acceptor 2 "hawk" next to acceptor 1): review, never the leftovers. With no
                # lemma of this form at all, the later stages decide.
                links.append(Link(e, "review", reason="ambiguous", candidates=cands[k][:5]) if plausible[k] else self.link(e))
                continue
            c = table[k][iid]
            # a sibling that wants this lemma as much, and fits its own assignment no better,
            # makes the choice arbitrary (liber 2 "child" and liber 4 "book" both print "liber,
            # bri, m."): both go to review
            arbitrary = False
            for j, other in enumerate(group):
                if j == k or iid not in table[j]:
                    continue
                theirs = table[j][iid].fit.score
                own = table[j][best[j]].fit.score if best[j] else float("-inf")
                if theirs >= c.fit.score - MARGIN and own < theirs + MARGIN:
                    arbitrary = True
            if arbitrary:
                links.append(Link(e, "review", reason="ambiguous", candidates=cands[k][:5]))
                continue
            rivals = [x for x in cands[k] if x.item.id != iid]
            # a homograph's own grammar must still prefer this lemma clearly, or it is a tie
            taken = {p for p in best if p}
            close = [x for x in rivals if x.fit.score > c.fit.score - MARGIN and x.item.id not in taken]
            if close and not all(_same_lemma(c.item, x.item) for x in close):
                links.append(Link(e, "review", reason="ambiguous", candidates=cands[k][:5]))
                continue
            k_link = self.exact_or_variant(e, c, cands[k])
            if k_link.stage == "exact":
                k_link.why += "+homograph"
            links.append(k_link)
        return links


def _same_lemma(a: Item, b: Item) -> bool:
    """Two LiLa records that describe one lemma (the Bank has some duplicates: tiara, sucus,
    Prometheus): the same citation form, part of speech and inflection class."""
    return norm(a.label) == norm(b.label) and a.pos == b.pos and a.cls == b.cls and a.kind == b.kind


def _decide(cands: list[Candidate], exclude: set[str]) -> Candidate | None:
    """The clear winner, or None when there is none or two are too close to call. Rivals that
    are LiLa duplicates of the leader do not make a tie: the leader (the better fit, else the
    lower ID) is taken and the duplicates are named in `why`."""
    cands = [c for c in cands if c.item.id not in exclude]
    if not cands:
        return None
    lead = cands[0]
    close = [c for c in cands[1:] if lead.fit.score - c.fit.score < MARGIN]
    if not close:
        return lead
    if all(_same_lemma(lead.item, c.item) for c in close):
        return Candidate(lead.item, Fit(lead.fit.score - 0.05, lead.fit.why + "+lila-dup " + ",".join(c.item.id for c in close)), lead.route)
    return None


def _best_per_item(cands: list[Candidate]) -> list[Candidate]:
    best: dict[str, Candidate] = {}
    for c in cands:
        if c.item.id not in best or c.fit.score > best[c.item.id].fit.score:
            best[c.item.id] = c
    return sorted(best.values(), key=lambda c: (-c.fit.score, _id_key(c.item.id)))


def _id_key(i: str) -> tuple[int, int]:
    kind, _, n = i.partition(":")
    return (0 if kind == "lemma" else 1, int(n))


def _norm_label(bank: Bank, iid: str) -> str:
    return norm(bank.items[iid].label)


def _deletes(s: str) -> set[str]:
    return {s[:k] + s[k + 1:] for k in range(len(s))}


_SOFT_PAIRS = {frozenset(p) for p in ("ae", "ai", "ao", "au", "ei", "eo", "eu", "io", "iu", "ou", "ct", "bp", "dt", "cg", "mn", "sx", "bu", "fp", "cq")}


def _soft_edit1(n: str, item: Item) -> bool:
    """One edit that is a common Latin spelling change: a vowel for a vowel, or c/t, b/p, d/t,
    c/g, m/n, s/x, b/u, f/p, c/q; or one vowel, h, n, m or s more or less."""
    return any(_soft(n, norm(f)) for f in (*item.forms, item.label))


def _soft(a: str, b: str) -> bool:
    """Never at the first letter; a deletion only of h, or of a vowel beside another vowel."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [(k, x, y) for k, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 and diff[0][0] > 0 and frozenset(diff[0][1:]) in _SOFT_PAIRS
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if i == 0 or a[i:] != b[i + 1:]:
        return False
    extra = b[i]
    beside = b[i - 1] + (b[i + 1] if i + 1 < len(b) else "")
    return extra == "h" or (extra in "aeiou" and any(c in "aeiou" for c in beside))


# Spelling and morphology rules for the fuzzy stage: (name, regex on the normalized headword,
# replacement, the entry parts of speech it applies to or None for any).
_RESPELL = [
    ("plural-ae", r"ae$", "a", {"noun", "proper_noun", None}),
    ("plural-i", r"i$", "us", {"noun", "proper_noun", None}),
    ("plural-i", r"i$", "um", {"noun", "proper_noun", None}),
    ("plural-a", r"ia$", "ium", {"noun", "proper_noun", None}),
    ("plural-a", r"a$", "um", {"noun", "proper_noun", None}),
    ("plural-es", r"es$", "is", {"noun", "proper_noun", None}),
    ("greek-os", r"os$", "us", None),
    ("greek-on", r"on$", "um", None),
    ("greek-e", r"e$", "a", {"noun", "proper_noun", None}),
    ("greek-es", r"es$", "a", {"noun", "proper_noun", None}),
    ("greek-as", r"as$", "a", {"noun", "proper_noun", None}),
    ("greek-us", r"us$", "os", None),
    ("greek-um", r"um$", "on", None),
    ("greek-a", r"a$", "e", {"noun", "proper_noun", None}),
    ("e-i", r"(?<=[a-z])e(?=[a-z]{2})", "i", None),
    ("uo-uu", r"uo", "uu", None),
    ("uu-uo", r"uu", "uo", None),
    ("cumque", r"cumque$", "cunque", None),
    ("cunque", r"cunque$", "cumque", None),
    ("quu-cu", r"quu", "cu", None),
    ("cu-quu", r"(?<!q)cu", "quu", None),
    ("ii-i", r"ii", "i", None),
    ("i-ii", r"(?<=[aeou])i(?=[aeiou])", "ii", None),
    ("b-u", r"(?<=[aeiou])b(?=[aeiou])", "u", None),
    ("ci-ti", r"ci(?=[aeiou])", "ti", None),
    ("ti-ci", r"ti(?=[aeiou])", "ci", None),
    ("mn-m", r"mpn|mn", "m", None),
    ("x-cs", r"x", "cs", None),
    ("p-ph", r"p(?!h)", "ph", None),
]


def respellings(n: str, e: Entry) -> list[tuple[str, str]]:
    """Each rule applied once, at each place it matches (one change per respelling)."""
    out: dict[str, str] = {}
    for name, pat, rep, poses in _RESPELL:
        if poses is not None and e.pos not in poses:
            continue
        for m in re.finditer(pat, n):
            t = n[: m.start()] + rep + n[m.end():]
            if t != n and len(t) >= 3:
                out.setdefault(t, name)
    return sorted(out.items())


def _similar(a: str, b: str) -> bool:
    """Two spellings close enough that "= b" names the same word spelled differently (Aba = Aga),
    rather than a different word (duriter, v. durus): same skeleton, or at most two edits apart
    on words of five letters or more."""
    if skeleton(a) == skeleton(b):
        return True
    if min(len(a), len(b)) < 4:
        return False
    return _lev(a, b) <= (1 if min(len(a), len(b)) < 6 else 2)


def _lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
