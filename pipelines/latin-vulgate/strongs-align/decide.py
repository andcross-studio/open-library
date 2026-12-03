"""From alignment evidence to the map: candidates, the staged decision, review, none, the files.

A *candidate* is one (Strong's number, LiLa record or other Latin node) pair with its evidence:
aligned links (the intersection of both directions) and the units they fall in, soft counts, the
model's probabilities, and the gloss check. Candidates of one alignment *group* (nodes no
alignment can tell apart) share the alignment numbers and differ only in the gloss check.

Stages, in order (the first that applies decides the number):
1. `override`: data/overrides.tsv (council decisions) wins.
2. `none` for numbers with nothing to align: Strong's "Not Used" numbers; numbers the tagged text
   never uses (STEPBible tags those words with another number).
3. `aligned`: candidates ranked by aligned links. The first (primary) is accepted when it is
   aligned often enough (`MIN_LINKS`) and the gloss check agrees (`strong`, or `weak` with at least
   a quarter of the number's aligned links), or, for a proper name, when the Latin name is spelled
   like Strong's transliteration. Further candidates (one-to-many) need a tenth of the links and the
   gloss check too; without it they are dropped (kept in evidence.tsv as `rejected`).
4. `review`: a primary candidate aligned often but with no gloss agreement, a group whose members
   the gloss check cannot separate, or a rare number whose only evidence is weak.
5. `none` with a reason: a name Lewis & Short lacks, a function word the Vulgate does not render
   consistently, or no aligned Latin word at all.
"""

from __future__ import annotations

import csv
import difflib
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import bible as B
import gloss as GL

MIN_SHARE_PRIMARY_WEAK = 0.25
MIN_SHARE_SECONDARY = 0.10
MIN_SHARE_SECONDARY_WEAK = 0.20
NAME_SIMILARITY = 0.75
EXAMPLES = 3


def min_links(occ: int) -> int:
    """Aligned links a candidate needs: 1 for a number used at most 3 times, else 2."""
    return 1 if occ <= 3 else 2


@dataclass
class Candidate:
    strongs: str
    group: str
    node: str
    links: int
    refs: list[str]  # the first aligned units (references)
    n_units: int
    soft_a: float
    soft_b: float
    occ: int  # tokens of the Strong's number in the tagged text
    node_occ: int  # Latin word parts with the group among their candidates
    ta: float  # P(group | number)
    tb: float  # P(number | group)
    agreement: GL.Agreement
    name_sim: float = 0.0
    entries: list[str] = field(default_factory=list)  # L&S then Lewis 1890 entry IDs
    lila: list[str] = field(default_factory=list)
    label: str = ""
    share: float = 0.0  # links / all aligned links of the number
    pos_fit: int = 1  # 2: the same part of speech; 1: one that can render it (or unknown); 0: neither
    status: str = ""  # accepted / rejected / review (set by decide)

    @property
    def target(self) -> bool:
        """It points at a Lewis & Short / Lewis 1890 entry or a LiLa record (a bare WORDS form does not)."""
        return bool(self.entries or self.lila)

    @property
    def gloss(self) -> str:
        if self.name_sim >= NAME_SIMILARITY and self.agreement.label != "strong":
            return "name"
        return self.agreement.label

    name_like: bool = True  # a LiLa proper noun, a capitalized Lewis & Short headword, or an unknown word

    @property
    def ls(self) -> list[str]:
        return [e for e in self.entries if e.startswith("ls:")]

    @property
    def elem(self) -> list[str]:
        return [e for e in self.entries if e.startswith("elem:")]


# --- names --------------------------------------------------------------------------------------

_NAME_FOLD = (("ph", "f"), ("th", "t"), ("ch", "c"), ("kh", "c"), ("sh", "s"), ("ts", "s"), ("k", "c"), ("q", "c"),
              ("y", "i"), ("j", "i"), ("v", "u"), ("w", "u"), ("z", "s"), ("x", "cs"), ("h", ""))


def name_key(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if c.isascii() and c.isalpha())
    for a, b in _NAME_FOLD:
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)
    return s


def name_similarity(translit: str, label: str) -> float:
    a, b = name_key(translit), name_key(label)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


# Strong's part of speech → the Latin ones that can render it
RENDER = {"noun": {"noun", "proper_noun", "adjective", "pronoun"}, "verb": {"verb", "adjective"},
          "adjective": {"adjective", "numeral", "pronoun", "adverb"}, "adverb": {"adverb", "conjunction", "particle", "adjective", "preposition"},
          "preposition": {"preposition", "adverb"}, "conjunction": {"conjunction", "adverb", "particle"},
          "particle": {"adverb", "particle", "conjunction", "interjection"}, "interjection": {"interjection", "adverb"},
          "pronoun": {"pronoun", "adjective", "adverb", "numeral"}}


FUNCTION_POS = {"pronoun", "conjunction", "preposition", "particle", "adverb", "interjection"}


def is_function(num: B.Number) -> bool:
    return bool(num.pos & FUNCTION_POS) or not num.pos


SAME = {"noun": {"noun", "proper_noun"}, "particle": {"particle", "adverb"}}


def pos_fit(strongs_pos: frozenset, latin_pos: str | None) -> int:
    if not strongs_pos or not latin_pos:
        return 1
    if any(latin_pos in SAME.get(p, {p}) for p in strongs_pos):
        return 2
    return 1 if any(latin_pos in RENDER.get(p, {p}) for p in strongs_pos) else 0


# --- candidates ---------------------------------------------------------------------------------


def candidates(res, groups, numbers: dict[str, B.Number], lexicon, vocab: GL.Vocabulary, english) -> list[Candidate]:
    c = res.corpus
    total: dict[int, int] = Counter()
    for (s, g), p in res.pairs.items():
        total[s] += p.links
    eng_cache: dict[str, str] = {}
    out: list[Candidate] = []
    for (s, g), p in res.pairs.items():
        sid = c.src_names[s]
        num = numbers.get(sid)
        if num is None or B.is_filler(sid):
            continue
        if not p.links and p.soft_a + p.soft_b < 0.5:
            continue
        gname = c.node_names[g]
        for node in groups[gname]:
            if node not in eng_cache:
                eng_cache[node] = english(node)
            label = lexicon.label(node)
            out.append(Candidate(
                strongs=sid, group=gname, node=node, links=p.links, refs=[c.refs[u] for u in p.units[:EXAMPLES]],
                n_units=len(p.units), soft_a=round(p.soft_a, 2), soft_b=round(p.soft_b, 2), occ=res.src_count[s],
                node_occ=res.node_count.get(g, 0), ta=round(res.t_a[s].get(g, 0.0), 4), tb=round(res.t_b[g].get(s, 0.0), 4),
                agreement=GL.agree(vocab, num.english, eng_cache[node], function_word=is_function(num)),
                name_sim=round(name_similarity(num.translit, label), 3) if num.name else 0.0,
                entries=lexicon.entries(node), lila=lexicon.lila_of(node), label=label,
                share=round(p.links / total[s], 3) if total[s] else 0.0,
                pos_fit=pos_fit(num.pos, lexicon.pos_of(node)),
                name_like=lexicon.name_like(node),
            ))
    return out


# --- overrides ----------------------------------------------------------------------------------


@dataclass
class Override:
    strongs: str
    node: str  # a LiLa ID, `ls:<key>`, or `-` (no Latin equivalent)
    decided_by: str
    note: str


def load_overrides(path: Path) -> dict[str, list[Override]]:
    out: dict[str, list[Override]] = defaultdict(list)
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"):
            out[r["strongs"]].append(Override(r["strongs"], r["node"], r["decided_by"], r.get("note", "")))
    return dict(out)


# --- the decision -------------------------------------------------------------------------------


@dataclass
class Decision:
    strongs: str
    status: str  # mapped / review / none
    stage: str  # override / aligned / review / none
    reason: str = ""
    accepted: list[Candidate] = field(default_factory=list)  # ranked
    considered: list[Candidate] = field(default_factory=list)  # every candidate, best first
    override: list[Override] = field(default_factory=list)


_GLOSS_ORDER = {"strong": 0, "name": 1, "weak": 2, "none": 3}
_FUNCTION = re.compile(r"\b(particle|article|conjunction|interjection|preposition|prefix|suffix|sign of|mark of|"
                       r"untranslat|demonstrative|pronoun|affix|definite)\b", re.I)


def _member_key(c: Candidate) -> tuple:
    """Members of a group, best first: the gloss check, then a fitting part of speech, then the
    grammatical labels and gloss score; the first four places decide a tie."""
    return (_GLOSS_ORDER[c.gloss], not c.ls, -c.pos_fit, -len(c.agreement.features), -c.agreement.score, not c.entries, c.node)


def _tied(a: Candidate, b: Candidate) -> bool:
    """Two members the evidence cannot order, pointing at different Lewis & Short entries."""
    return _member_key(a)[:5] == _member_key(b)[:5] and bool(a.ls) and bool(b.ls) and a.ls[0] != b.ls[0]


def decide_one(num: B.Number, cands: list[Candidate], occ: int, overrides: list[Override], lexicon) -> Decision:
    sid = num.id
    cands = sorted(cands, key=lambda c: (-c.links, -(c.soft_a + c.soft_b), _member_key(c)))
    if overrides:
        acc = []
        for o in overrides:
            if o.node == "-":
                continue
            hit = next((c for c in cands if c.node == o.node), None)
            if hit is None:  # a council decision for a node the alignment did not propose
                hit = Candidate(sid, o.node, o.node, 0, [], 0, 0.0, 0.0, occ, 0, 0.0, 0.0, GL.Agreement(0.0, (), ()),
                                entries=lexicon.entries(o.node), lila=lexicon.lila_of(o.node), label=lexicon.label(o.node))
            hit.status = "accepted"
            acc.append(hit)
        if acc:
            return Decision(sid, "mapped", "override", overrides[0].note, acc, cands, overrides)
        return Decision(sid, "none", "override", f"council ({overrides[0].decided_by}): no Latin equivalent", [], cands, overrides)
    if not num.used:
        return Decision(sid, "none", "none", "not used (Strong's numbers this one out)")
    if occ == 0:
        return Decision(sid, "none", "none", "not in the tagged text (STEPBible tags these words with another number)")

    by_group: dict[str, list[Candidate]] = defaultdict(list)
    for c in cands:
        by_group[c.group].append(c)
    order = sorted(by_group, key=lambda g: (-by_group[g][0].links, -(by_group[g][0].soft_a + by_group[g][0].soft_b)))
    need = min_links(occ)
    accepted: list[Candidate] = []
    review_reason = ""
    for rank, g in enumerate(order):
        members = sorted(by_group[g], key=_member_key)
        top = members[0]
        if top.links < need:
            break
        best = [top] + [m for m in members[1:] if m.gloss != "none" and _tied(m, top)]
        primary = not accepted and rank == 0
        if primary:
            ok = top.gloss in ("strong", "name") or (top.gloss == "weak" and top.share >= MIN_SHARE_PRIMARY_WEAK)
        else:
            ok = top.share >= MIN_SHARE_SECONDARY and (top.gloss in ("strong", "name") or (top.gloss == "weak" and top.share >= MIN_SHARE_SECONDARY_WEAK))
        ok = ok and top.target
        if ok and len({m.node for m in best}) > 1 and len({tuple(m.entries[:1]) for m in best}) > 1:
            if primary:
                review_reason = f"homographs the evidence cannot separate: {', '.join(m.label + ' ' + m.node for m in best)}"
                for m in best:
                    m.status = "review"
                break
            ok = False
        if ok:
            top.status = "accepted"
            accepted.append(top)
        else:
            for m in members:
                m.status = m.status or "rejected"
            if primary and top.share >= 0.5 and top.links >= max(need, 3):
                review_reason = f"aligned to {top.label} ({top.links} links, {round(100 * top.share)} %) but the glosses do not agree"
                top.status = "review"
                break
            if primary and not review_reason:
                # the leading candidate failed; the next may still be the real equivalent
                continue
    if num.name:
        # a name: a common-noun rendering that passed (יְהוָה → Dominus) stands; else the Latin name
        # a name maps only to a Lewis & Short entry, and to a common word (Dominus for יְהוָה) only on a real
        # English gloss match, never on spelling alone (Ater is not ater "black")
        accepted = [c for c in accepted if c.ls and (c.name_like or c.agreement.label == "strong")]
        if accepted and not review_reason:
            return Decision(sid, "mapped", "aligned", "", accepted, cands)
        for c in cands:
            c.status = "" if c.status != "accepted" else c.status
        return _name(num, cands, occ)
    if review_reason:
        return Decision(sid, "review", "review", review_reason, [], cands)
    if accepted:
        return Decision(sid, "mapped", "aligned", "", accepted, cands)
    if occ <= RARE:
        rare = _rare(num, cands)
        if rare:
            return rare
    return _none_or_review(num, cands, occ, need)


RARE = 10  # a number used this often or less gets the soft-evidence stage


def _name(num: B.Number, cands: list[Candidate], occ: int) -> Decision:
    """A proper name: the Latin name aligned with it (a link, or posterior mass) and spelled like
    Strong's transliteration, if Lewis & Short has it; else `none`, naming the Latin form."""
    need = min_links(occ)
    named = sorted([c for c in cands if c.gloss in ("name", "strong") and c.name_like
                    and (c.links >= need or (occ <= RARE and _soft(c) >= MIN_SOFT))],
                   key=lambda c: (-c.links, -_soft(c), _member_key(c)))
    with_ls = [c for c in named if c.ls]
    if with_ls:
        # a rare name spelled like a Lewis & Short name is mostly a classical namesake (Annas is not Dido's
        # sister Anna): the council's precision sample found 36–48 % right, so it is not mapped
        return Decision(num.id, "none", "none", f"proper name: Lewis & Short has only a namesake (Latin {with_ls[0].label}, {with_ls[0].ls[0]})", [], cands)
    if named:
        lila = f", {named[0].lila[0]}" if named[0].lila else ""
        return Decision(num.id, "none", "none", f"proper name: Lewis & Short has no entry (Latin {named[0].label}{lila})", [], cands)
    return Decision(num.id, "none", "none", "proper name: no aligned Latin name with a Lewis & Short entry", [], cands)
MIN_SOFT = 0.5


def _soft(c: Candidate) -> float:
    return c.soft_a + c.soft_b


def _rare(num: B.Number, cands: list[Candidate]) -> Decision | None:
    """A rare number seldom gets an intersection link, but its posteriors still point somewhere:
    accept the candidate with the most posterior mass when it has at least MIN_SOFT and its gloss
    agrees strongly (stage `aligned-rare`); send rivals with the gloss but less mass, and aligned
    candidates without the gloss, to review."""
    if not cands:
        return None
    top = max(cands, key=lambda c: (_soft(c), -_member_key(c)[0]))
    tied = [c for c in cands if c.group == top.group]
    best = sorted(tied, key=_member_key)
    lead = best[0]
    if _soft(lead) >= MIN_SOFT and lead.gloss in ("strong", "name") and lead.pos_fit and lead.target:
        rivals = [m for m in best[1:] if _tied(m, lead)]
        if rivals:
            for m in [lead, *rivals]:
                m.status = "review"
            return Decision(num.id, "review", "review", f"homographs the evidence cannot separate: {', '.join(m.label + ' ' + m.node for m in [lead, *rivals])}", [], cands)
        lead.status = "accepted"
        return Decision(num.id, "mapped", "aligned-rare", "", [lead], cands)
    glossed = sorted([c for c in cands if c.gloss in ("strong", "name") and _soft(c) >= MIN_SOFT / 2 and c.pos_fit and c.target],
                     key=lambda c: (-len(c.agreement.shared), -c.agreement.score))
    if glossed and lead.gloss == "none" and (len(glossed[0].agreement.shared) >= 2 or glossed[0].agreement.score >= 7) \
            and not (len(glossed) > 1 and _tied(glossed[0], glossed[1])):
        # a hapax's alignment is noise-prone; a word of the same verse whose gloss agrees on two
        # stems (or one very rare one) is the better evidence
        glossed[0].status = "accepted"
        return Decision(num.id, "mapped", "aligned-rare-gloss", "", [glossed[0]], cands)
    if glossed:
        return Decision(num.id, "review", "review", f"rare: the gloss agrees with {glossed[0].label}, the alignment prefers {lead.label}", [], cands)
    if lead.gloss != "none" or (lead.links >= 1 and lead.tb >= SPECIFIC):
        # aligned, and the Latin word is mostly this number's (P(number | Latin) ≥ SPECIFIC): worth a reviewer
        return Decision(num.id, "review", "review", f"rare: aligned to {lead.label}, the glosses do not agree", [], cands)
    if lead.links >= 1 or _soft(lead) >= 0.8:
        return Decision(num.id, "none", "none", f"rare: aligned only to common Latin words whose meaning differs (best {lead.label})", [], cands)
    return None


SPECIFIC = 0.1


def _none_or_review(num: B.Number, cands: list[Candidate], occ: int, need: int) -> Decision:
    sid = num.id
    lead = cands[0] if cands else None
    weak_evidence = [c for c in cands if c.links >= 1 and c.gloss != "none"]
    function = bool(_FUNCTION.search(num.english[:300])) or sid in ("G3588", "H853")
    coverage = (lead.links / occ) if lead else 0.0
    if function and coverage < 0.1:
        return Decision(sid, "none", "none", "function word the Vulgate does not render consistently", [], cands)
    if weak_evidence:
        return Decision(sid, "review", "review", "weak evidence (few links or a weak gloss match)", [], cands)
    if occ <= 3:
        return Decision(sid, "none", "none", "too rare to align, and no candidate's gloss agrees", [], cands)
    return Decision(sid, "none", "none", "no consistent Latin rendering", [], cands)


def decide_all(numbers: dict[str, B.Number], evidence: list[Candidate], occ: dict[str, int], overrides, lexicon, prefixes) -> dict[str, Decision]:
    by_s: dict[str, list[Candidate]] = defaultdict(list)
    for c in evidence:
        by_s[c.strongs].append(c)
    out = {}
    for sid, num in numbers.items():
        if sid[0] not in prefixes:
            continue
        out[sid] = decide_one(num, by_s.get(sid, []), occ.get(sid, 0), overrides.get(sid, []), lexicon)
    return out


def mark_unresolved(decisions: dict[str, Decision], council_tsv: Path) -> None:
    """Numbers the council left unresolved stay in review, with both members' answers as the reason."""
    if not council_tsv.exists():
        return
    with open(council_tsv, encoding="utf-8") as f:
        for r in csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"):
            d = decisions.get(r["strongs"])
            if r.get("kind", "review") == "review" and r["status"] == "unresolved" and d is not None and d.stage != "override":
                d.status, d.stage, d.accepted = "review", "review", []
                d.reason = f"council unresolved (codex: {r['codex']}; opus: {r['opus']})"


# --- output -------------------------------------------------------------------------------------


def _num_key(sid: str) -> tuple:
    return (sid[0], int(sid[1:]))


MAP_COLUMNS = ["strongs", "lemma", "rank", "ls", "ls_headword", "ls_also", "elem", "lila", "lila_label", "stage",
               "links", "units", "share", "occurrences", "p_latin_given_strongs", "p_strongs_given_latin", "gloss",
               "gloss_shared", "examples"]


def _map_row(num: B.Number, rank: int, c: Candidate, stage: str, lexicon) -> list:
    ls = c.ls
    return [num.id, num.lemma, rank, ls[0] if ls else "", lexicon.ls[ls[0]].headword if ls and ls[0] in lexicon.ls else "",
            " ".join(ls[1:]), " ".join(c.elem), " ".join(c.lila),
            " ".join(lexicon.bank.items[x].label for x in c.lila if x in lexicon.bank.items), stage, c.links, c.n_units,
            c.share, c.occ, c.ta, c.tb, c.gloss, " ".join(c.agreement.shared), " ".join(c.refs)]


def _cand_cell(c: Candidate) -> str:
    return f"{c.node}|{c.label}|{(c.ls or [''])[0]}|{c.links}|{c.share}|{c.gloss}:{','.join(c.agreement.shared[:3])}"


def write_all(out: Path, numbers, evidence, decisions: dict[str, Decision], lexicon) -> dict[str, int]:
    rows = {"map.tsv": 0, "review.tsv": 0, "none.tsv": 0, "evidence.tsv": 0}
    with open(out / "map.tsv", "w", encoding="utf-8", newline="") as fm, \
         open(out / "review.tsv", "w", encoding="utf-8", newline="") as fr, \
         open(out / "none.tsv", "w", encoding="utf-8", newline="") as fn, \
         open(out / "evidence.tsv", "w", encoding="utf-8", newline="") as fe:
        wm, wr, wn, we = (csv.writer(f, delimiter="\t", lineterminator="\n") for f in (fm, fr, fn, fe))
        wm.writerow(MAP_COLUMNS)
        wr.writerow(["strongs", "lemma", "gloss", "occurrences", "reason", "c1", "c2", "c3", "c4", "c5"])
        wn.writerow(["strongs", "lemma", "gloss", "name", "occurrences", "reason", "best_candidate"])
        we.writerow(["strongs", "node", "label", "group", "ls", "elem", "links", "units", "share", "occurrences",
                     "latin_occurrences", "soft_a", "soft_b", "p_latin_given_strongs", "p_strongs_given_latin",
                     "gloss", "gloss_score", "gloss_shared", "features", "name_similarity", "status", "examples"])
        for sid in sorted(decisions, key=_num_key):
            d, num = decisions[sid], numbers[sid]
            if d.status == "mapped":
                for k, c in enumerate(d.accepted, 1):
                    wm.writerow(_map_row(num, k, c, d.stage, lexicon))
                    rows["map.tsv"] += 1
            elif d.status == "review":
                cs = _dedupe(d.considered)[:5]
                wr.writerow([sid, num.lemma, num.gloss, cs[0].occ if cs else 0, d.reason, *[_cand_cell(c) for c in cs]])
                rows["review.tsv"] += 1
            else:
                best = d.considered[0] if d.considered else None
                wn.writerow([sid, num.lemma, num.gloss, "y" if num.name else "", best.occ if best else "", d.reason, _cand_cell(best) if best else ""])
                rows["none.tsv"] += 1
            for c in d.considered:
                we.writerow([sid, c.node, c.label, c.group, " ".join(c.ls), " ".join(c.elem), c.links, c.n_units, c.share,
                             c.occ, c.node_occ, c.soft_a, c.soft_b, c.ta, c.tb, c.gloss, c.agreement.score,
                             " ".join(c.agreement.shared), " ".join(c.agreement.features), c.name_sim, c.status or "", " ".join(c.refs)])
                rows["evidence.tsv"] += 1
    return rows


def _dedupe(cs: list[Candidate]) -> list[Candidate]:
    seen, out = set(), []
    for c in cs:
        if c.node not in seen:
            seen.add(c.node)
            out.append(c)
    return out


def stats(numbers, decisions: dict[str, Decision]) -> dict:
    out = {}
    for p in sorted({s[0] for s in decisions}):
        ds = [d for s, d in decisions.items() if s[0] == p]
        mapped = [d for d in ds if d.status == "mapped"]
        with_ls = [d for d in mapped if any(c.ls for c in d.accepted)]
        out[p] = {
            "numbers": len(ds),
            "used": sum(1 for d in ds if numbers[d.strongs].used),
            "mapped": len(mapped),
            "mappedWithLewisShort": len(with_ls),
            "mappedLatinOnly": len(mapped) - len(with_ls),
            "oneToMany": sum(1 for d in mapped if len(d.accepted) > 1),
            "stages": dict(Counter(d.stage for d in mapped)),
            "review": sum(1 for d in ds if d.status == "review"),
            "none": sum(1 for d in ds if d.status == "none"),
            "noneReasons": dict(Counter(_reason_class(d.reason) for d in ds if d.status == "none").most_common()),
            "reviewReasons": dict(Counter(_reason_class(d.reason) for d in ds if d.status == "review").most_common()),
        }
    return out


def _reason_class(r: str) -> str:
    if r.startswith("proper name"):
        return r.split(" (")[0]
    if r.startswith("aligned to"):
        return "aligned often, the glosses do not agree"
    return re.sub(r"\s*\(.*$|:.*$", "", r)


def probe(sid: str, numbers, evidence, decisions) -> None:
    num, d = numbers[sid], decisions.get(sid)
    print(num)
    print(f"decision: {d.status} / {d.stage} {d.reason}")
    for c in sorted([c for c in evidence if c.strongs == sid], key=lambda c: (-c.links, c.node))[:25]:
        print(f"  {c.links:5} {c.share:6} {c.gloss:6} {c.agreement.score:6} {c.node:22} {c.label:16} {(c.ls or ['-'])[0]:18} "
              f"{','.join(c.agreement.shared[:4]):30} {c.status} {' '.join(c.refs)}")
