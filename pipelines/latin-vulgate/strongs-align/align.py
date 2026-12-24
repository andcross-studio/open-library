"""Word alignment of Strong's-tagged verses with the Vulgate: our own EM, standard library only.

The model is IBM Model 1 with fast_align's diagonal prior (Dyer, Chahuneau & Smith 2013), run in
both directions, with one change for Latin: a Latin word is not one symbol but a small set of
candidate lexicon nodes (`latin.Lexicon.word_nodes`: est → sum or edo), and the alignment chooses
the node as it chooses the source word. So the lemma ambiguity is settled by the Greek or Hebrew
it translates, not by a guess beforehand.

- Direction A, P(node | Strong's): every Latin word part picks (source word or NULL, node).
- Direction B, P(Strong's | node): every source word picks (Latin word part or NULL, node).
- Diagonal prior: p(i | j) ∝ exp(-λ |i/I − j/J|); NULL has a fixed share `p_null`.
- A link (i, j, node) is *aligned* when it is the best choice of word part j in A and of source
  word i in B (the intersection, the precise one of the usual symmetrizations).

`align()` returns, per (Strong's, node) pair: the aligned units, the soft counts in both
directions, and the totals the scores need.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Corpus:
    """Units as integer arrays: `src[u]` source symbols; `tgt[u]` per Latin word part, its node IDs."""

    src_names: list[str] = field(default_factory=list)
    node_names: list[str] = field(default_factory=list)
    src: list[list[int]] = field(default_factory=list)
    tgt: list[list[tuple[int, ...]]] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    node_forms: list[set] = field(default_factory=list)  # per node, the distinct word forms it is a candidate of
    _src_ids: dict[str, int] = field(default_factory=dict)
    _node_ids: dict[str, int] = field(default_factory=dict)

    def sid(self, s: str) -> int:
        if s not in self._src_ids:
            self._src_ids[s] = len(self.src_names)
            self.src_names.append(s)
        return self._src_ids[s]

    def nid(self, n: str) -> int:
        if n not in self._node_ids:
            self._node_ids[n] = len(self.node_names)
            self.node_names.append(n)
            self.node_forms.append(set())
        return self._node_ids[n]

    def add(self, ref: str, src: list[str], tgt: list[tuple[str, ...]], forms: list[str] | None = None) -> None:
        """`forms`: the word form of each Latin part (for the emission prior); defaults to the parts' index."""
        self.refs.append(ref)
        self.src.append([self.sid(s) for s in src])
        parts = [tuple(self.nid(n) for n in p) for p in tgt]
        self.tgt.append(parts)
        for k, p in enumerate(parts):
            for n in p:
                self.node_forms[n].add(forms[k] if forms else k)

    def emission(self, beta: float = 0.5) -> list[float]:
        """A tempered P(form | node): (1 / the number of forms the node has in the corpus) ** beta.
        It breaks ties no alignment can: "ut" is the conjunction's only form but one of utor's
        many, so the conjunction explains it better. Tempered, because a lemma with a rich
        paradigm (qui) must not lose its commonest forms to a rare verb that shares them (queo)."""
        return [(1.0 / max(1, len(f))) ** beta for f in self.node_forms]


@dataclass
class PairStats:
    links: int = 0  # aligned (intersection) links
    units: list[int] = field(default_factory=list)  # units with at least one aligned link, in order
    soft_a: float = 0.0  # expected count, direction A
    soft_b: float = 0.0  # expected count, direction B


@dataclass
class Result:
    corpus: Corpus
    pairs: dict[tuple[int, int], PairStats]  # (source symbol, node) → stats
    src_count: dict[int, int]  # tokens per source symbol
    node_count: dict[int, int]  # Latin word parts that have the node among their candidates
    t_a: list[dict[int, float]]  # P(node | source), per source symbol
    t_b: list[dict[int, float]]  # P(source | node), per node


NULL = -1


def _prior(I: int, J: int, lam: float) -> list[list[float]]:
    """p[j][i] ∝ exp(-λ |i/I − j/J|) over source positions i (each row sums to 1)."""
    out = []
    for j in range(J):
        row = [math.exp(-lam * abs((i + 0.5) / I - (j + 0.5) / J)) for i in range(I)]
        z = sum(row)
        out.append([x / z for x in row])
    return out


def _prior_rev(I: int, J: int, lam: float) -> list[list[float]]:
    out = []
    for i in range(I):
        row = [math.exp(-lam * abs((i + 0.5) / I - (j + 0.5) / J)) for j in range(J)]
        z = sum(row)
        out.append([x / z for x in row])
    return out


KEEP = 1e-3  # posteriors below this are not counted (keeps the tables to the plausible pairs)


def train(c: Corpus, iterations: int = 5, lam: float = 4.0, p_null: float = 0.08, floor: float = 1e-7):
    """EM in both directions. Returns (t_a, t_b, null_a, null_b)."""
    t_a: list[dict[int, float]] = [defaultdict(lambda: 1.0) for _ in c.src_names]  # source → node → p
    t_b: list[dict[int, float]] = [defaultdict(lambda: 1.0) for _ in c.node_names]  # node → source → p
    null_a: dict[int, float] = defaultdict(lambda: 1.0)  # P(node | NULL)
    null_b: dict[int, float] = defaultdict(lambda: 1.0)  # P(source | NULL)
    emit = c.emission()
    for it in range(iterations):
        ca: list[dict[int, float]] = [defaultdict(float) for _ in c.src_names]
        cb: list[dict[int, float]] = [defaultdict(float) for _ in c.node_names]
        cna: dict[int, float] = defaultdict(float)
        cnb: dict[int, float] = defaultdict(float)
        use_prior = it > 0  # the first round is plain Model 1
        for src, tgt in zip(c.src, c.tgt):
            I, J = len(src), len(tgt)
            if not I or not J:
                continue
            pa = _prior(I, J, lam) if use_prior else None
            pb = _prior_rev(I, J, lam) if use_prior else None
            # A: each Latin part j picks (i, node) or (NULL, node)
            for j, cands in enumerate(tgt):
                row = pa[j] if pa else None
                ws = []
                z = 0.0
                for n in cands:
                    e = emit[n]
                    w0 = p_null * null_a[n] * e
                    ws.append((NULL, n, w0))
                    z += w0
                    for i, s in enumerate(src):
                        w = (1 - p_null) * (row[i] if row else 1.0 / I) * t_a[s][n] * e
                        ws.append((i, n, w))
                        z += w
                if z <= 0:
                    continue
                for i, n, w in ws:
                    q = w / z
                    if q < KEEP:
                        continue
                    if i == NULL:
                        cna[n] += q
                    else:
                        ca[src[i]][n] += q
            # B: each source word i picks (j, node) or NULL
            for i, s in enumerate(src):
                row = pb[i] if pb else None
                w0 = p_null * null_b[s]
                ws = [(NULL, NULL, w0)]
                z = w0
                for j, cands in enumerate(tgt):
                    pj = (1 - p_null) * (row[j] if row else 1.0 / J) / sum(emit[n] for n in cands)
                    for n in cands:
                        w = pj * emit[n] * t_b[n][s]
                        ws.append((j, n, w))
                        z += w
                if z <= 0:
                    continue
                for j, n, w in ws:
                    q = w / z
                    if q < KEEP:
                        continue
                    if j == NULL:
                        cnb[s] += q
                    else:
                        cb[n][s] += q
        t_a = [_normalize(d, floor) for d in ca]
        t_b = [_normalize(d, floor) for d in cb]
        null_a = _normalize(cna, floor)
        null_b = _normalize(cnb, floor)
    return t_a, t_b, null_a, null_b


def _normalize(d: dict[int, float], floor: float) -> dict[int, float]:
    z = sum(d.values())
    out: dict[int, float] = defaultdict(lambda: floor)
    if z > 0:
        for k, v in d.items():
            out[k] = max(v / z, floor)
    return out


TIE = 1e-9  # weights this near to each other are equal: what is left between them is rounding, which differs by machine


def _best(ws: list[tuple[int, int, float]]) -> tuple[int, int, float]:
    """The heaviest choice; of equals, the first."""
    least = max(w for _, _, w in ws) * (1 - TIE)
    return next(x for x in ws if x[2] >= least)


def align(c: Corpus, iterations: int = 5, lam: float = 4.0, p_null: float = 0.08) -> Result:
    t_a, t_b, null_a, null_b = train(c, iterations, lam, p_null)
    emit = c.emission()
    pairs: dict[tuple[int, int], PairStats] = defaultdict(PairStats)
    src_count: dict[int, int] = defaultdict(int)
    node_count: dict[int, int] = defaultdict(int)
    for u, (src, tgt) in enumerate(zip(c.src, c.tgt)):
        I, J = len(src), len(tgt)
        for s in src:
            src_count[s] += 1
        for cands in tgt:
            for n in cands:
                node_count[n] += 1
        if not I or not J:
            continue
        pa, pb = _prior(I, J, lam), _prior_rev(I, J, lam)
        best_a: dict[int, tuple[int, int]] = {}  # j → (i, node)
        for j, cands in enumerate(tgt):
            ws = [(NULL, n, p_null * null_a[n] * emit[n]) for n in cands]
            ws += [(i, n, (1 - p_null) * pa[j][i] * t_a[s][n] * emit[n]) for n in cands for i, s in enumerate(src)]
            z = sum(w for _, _, w in ws)
            for i, n, w in ws:
                if i != NULL and z > 0 and w / z >= KEEP * 10:
                    pairs[(src[i], n)].soft_a += w / z
            i, n, _ = _best(ws)
            if i != NULL:
                best_a[j] = (i, n)
        best_b: dict[int, tuple[int, int]] = {}  # i → (j, node)
        for i, s in enumerate(src):
            ws = [(NULL, NULL, p_null * null_b[s])]
            ws += [(j, n, (1 - p_null) * pb[i][j] * emit[n] / sum(emit[m] for m in cands) * t_b[n][s]) for j, cands in enumerate(tgt) for n in cands]
            z = sum(w for _, _, w in ws)
            for j, n, w in ws:
                if j != NULL and z > 0 and w / z >= KEEP * 10:
                    pairs[(s, n)].soft_b += w / z
            j, n, _ = _best(ws)
            if j != NULL:
                best_b[i] = (j, n)
        seen: set[tuple[int, int]] = set()
        for j, (i, n) in best_a.items():
            if best_b.get(i) == (j, n):
                p = pairs[(src[i], n)]
                p.links += 1
                if (src[i], n) not in seen:
                    seen.add((src[i], n))
                    p.units.append(u)
    return Result(c, dict(pairs), dict(src_count), dict(node_count), [dict(d) for d in t_a], [dict(d) for d in t_b])
