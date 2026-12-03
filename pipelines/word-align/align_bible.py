"""Clean-room universal dual-signal word aligner for all Bible translations.

Aligns any Bible translation directly to Original Languages (`hb` TAHOT, `gnt` TAGNT,
`lxx` Swete) keyed via the universal verse hub (`hk`) — never KJV `vk`:
  - Signal 1 (Direct Original <-> English): lexicon gloss overlap + proper-name
    consonant-skeleton phonetic matching + coarse POS compatibility + per-Bible
    bidirectional FastAlign IBM Model 1/2 EM with explicit NULL state.
  - Signal 2 (Gold English-pivot transfer): monotonic alignment against public-domain
    Gold BSB & Gold KJV verses sharing the exact same universal `hk` (strictly
    disabled for the held-out Bible during holdout evaluation, and never using ABP!).

Pure Python 3.9+ stdlib, deterministic, bounded memory, offline.
"""
from __future__ import annotations

import collections
import dataclasses
import math
from typing import Sequence

from hub_loader import OriginalCorpus, OrigWord, VerseHub
from text_spans import (
    ARTICLES,
    EnToken,
    english_skeleton,
    skeleton_sim,
    tokenize_english,
)

AlignRow = tuple[int, int, int, int, str, int, str, str, int]

# Precomputed diagonal decay table exp(-lambda * d) for d in [0, 1]
_EXP_STEPS = 256
_DIAG_LAMBDA = 3.0
_EXP_TABLE = [math.exp(-_DIAG_LAMBDA * (k / _EXP_STEPS)) for k in range(_EXP_STEPS + 2)]

# High-value lexical/function word priors (strictly clean-room linguistic facts)
_FUNC_STRONGS_EN: dict[str, frozenset[str]] = {
    "G2532": frozenset({"and", "also", "even"}),
    "G1161": frozenset({"but", "and", "now", "then"}),
    "G1063": frozenset({"for"}),
    "G3767": frozenset({"therefore", "then", "so"}),
    "G686": frozenset({"therefore", "then", "so"}),
    "G1722": frozenset({"in", "among", "by", "with", "on", "at"}),
    "G1519": frozenset({"into", "to", "for", "toward"}),
    "G1537": frozenset({"from", "out", "of"}),
    "G575": frozenset({"from", "of", "by", "away"}),
    "G4314": frozenset({"to", "with", "toward", "against"}),
    "G1909": frozenset({"on", "upon", "over", "at", "against"}),
    "G1223": frozenset({"through", "by", "because"}),
    "G2596": frozenset({"according", "against", "throughout", "after"}),
    "G3326": frozenset({"with", "after"}),
    "G5259": frozenset({"by", "under"}),
    "G3756": frozenset({"not", "no"}),
    "G3361": frozenset({"not", "no", "lest"}),
    "G3762": frozenset({"no", "none", "nothing", "neither"}),
    "G846": frozenset({"he", "him", "his", "she", "her", "it", "its", "they", "them", "their", "himself"}),
    "G1473": frozenset({"i", "me", "my", "we", "us", "our"}),
    "G4771": frozenset({"you", "your"}),
    "G3739": frozenset({"who", "which", "that", "whom", "whose"}),
    "G3754": frozenset({"that", "because", "for"}),
    "G5613": frozenset({"as", "like", "when"}),
    "G5119": frozenset({"then"}),
    "G3568": frozenset({"now"}),
    "G2400": frozenset({"behold", "look", "see", "lo"}),
    "H3808": frozenset({"not", "no"}),
    "H408": frozenset({"not", "no"}),
    "H3588": frozenset({"for", "that", "because", "when", "if", "surely"}),
    "H834": frozenset({"who", "which", "that", "whom", "where"}),
    "H4480": frozenset({"from", "of", "out", "than"}),
    "H5921": frozenset({"on", "upon", "over", "against", "about", "above"}),
    "H413": frozenset({"to", "into", "toward"}),
    "H5704": frozenset({"until", "to", "even", "as"}),
    "H5973": frozenset({"with"}),
    "H3651": frozenset({"therefore", "so", "thus"}),
    "H2009": frozenset({"behold", "look", "lo"}),
    "H1931": frozenset({"he", "himself", "it", "that"}),
    "H859": frozenset({"you", "your"}),
    "H595": frozenset({"i", "me"}),
    "H589": frozenset({"i", "me"}),
    "H1992": frozenset({"they", "them"}),
}

_CONTENT_LEX_BOOST: dict[str, frozenset[str]] = {
    "H3068": frozenset({"lord", "jehovah", "yahweh"}),
    "H3069": frozenset({"god", "lord"}),
    "H136": frozenset({"lord"}),
    "H430": frozenset({"god", "gods"}),
    "G2316": frozenset({"god"}),
    "G2962": frozenset({"lord", "master"}),
    "G5547": frozenset({"christ", "messiah", "anointed"}),
    "G2424": frozenset({"jesus", "joshua"}),
    "G4151": frozenset({"spirit", "wind", "breath"}),
    "H7307": frozenset({"spirit", "wind", "breath"}),
    "H1697": frozenset({"word", "words", "matter", "thing", "speech"}),
    "G3056": frozenset({"word", "words", "speech", "account", "message", "saying"}),
    "H7462": frozenset({"shepherd", "feed", "tend", "pastor"}),
    "G4165": frozenset({"shepherd", "tend", "tends", "feed", "pastor"}),
    "H2637": frozenset({"want", "lack", "need"}),
    "G5302": frozenset({"want", "lack", "need", "fail"}),
    "H5959": frozenset({"virgin", "maiden", "young"}),
    "G3933": frozenset({"virgin", "maiden"}),
    "H7782": frozenset({"trumpet", "horn", "shofar", "cornet"}),
    "G4536": frozenset({"trumpet"}),
    "G4537": frozenset({"sound", "trumpet", "blow"}),
    "G32": frozenset({"angel", "angels", "messenger", "messengers"}),
    "G1228": frozenset({"devil", "slanderer"}),
    "G1247": frozenset({"minister", "ministered", "ministering", "serve", "served", "serving", "attend", "attended", "wait"}),
    "G2631": frozenset({"condemnation", "judgment"}),
}


# ----------------------------------------------------------------------------- Gold Pivot Bank (BSB & KJV only, PD)

@dataclasses.dataclass(slots=True)
class PivotVerse:
    tokens: list[EnToken]
    # en_idx -> list of (hk, layer, orig_pos, strongs, role)
    links: dict[int, list[tuple[int, str, int, str, str]]]
    # (hk, layer, orig_pos) -> set of en_idx (tracks multi-word gold spans like "ram's horn")
    orig_to_en: dict[tuple[int, str, int], list[int]]


class PivotBank:
    """Stores public-domain Gold BSB and Gold KJV alignments keyed by `(layer, hk)`
    plus empirical `(strongs, en_norm)` lexical priors. Never holds ABP."""

    def __init__(self) -> None:
        # source_name ('bsb'|'kjv') -> (layer, hk) -> PivotVerse
        self.verses: dict[str, dict[tuple[str, int], PivotVerse]] = collections.defaultdict(dict)
        # source_name -> (strongs, en_norm) -> count
        self.lex_counts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)

    def add_gold_bible(
        self,
        source_name: str,
        passages: Sequence[tuple[int, str, str, str]],
        rows: Sequence[AlignRow],
    ) -> None:
        if source_name == "abp":
            raise ValueError("PivotBank must never ingest permission-licensed ABP data")
        content_by_pid = {pid: content for pid, _k, _r, content in passages}
        rows_by_pid: dict[int, list[AlignRow]] = collections.defaultdict(list)
        for r in rows:
            rows_by_pid[r[0]].append(r)

        src_verses = self.verses[source_name]
        src_counts = self.lex_counts[source_name]

        for pid, prows in rows_by_pid.items():
            content = content_by_pid.get(pid)
            if not content:
                continue
            tokens = tokenize_english(content)
            if not tokens:
                continue
            # Map start_u16 / end_u16 to token indices
            u16_start_to_idx = {t.start_u16: t.idx for t in tokens}
            u16_end_to_idx = {t.end_u16: t.idx for t in tokens}

            # Group rows by (layer, hk)
            by_lhk: dict[tuple[str, int], list[AlignRow]] = collections.defaultdict(list)
            for r in prows:
                by_lhk[(r[4], r[1])].append(r)

            for (layer, hk), lrows in by_lhk.items():
                links: dict[int, list[tuple[int, str, int, str, str]]] = collections.defaultdict(list)
                orig_to_en: dict[tuple[int, str, int], list[int]] = collections.defaultdict(list)
                for _p, _hk, su, eu, ly, opos, strg, role, _conf in lrows:
                    i0 = u16_start_to_idx.get(su)
                    i1 = u16_end_to_idx.get(eu)
                    if i0 is None or i1 is None:
                        # Fallback overlap lookup
                        covered = [t.idx for t in tokens if t.start_u16 >= su and t.end_u16 <= eu]
                    else:
                        covered = list(range(i0, i1 + 1))
                    for ti in covered:
                        links[ti].append((hk, ly, opos, strg, role))
                        orig_to_en[(hk, ly, opos)].append(ti)
                        if strg and role == "content" and not tokens[ti].is_func:
                            src_counts[(strg, tokens[ti].norm)] += 1
                if links:
                    src_verses[(layer, hk)] = PivotVerse(
                        tokens=tokens,
                        links=dict(links),
                        orig_to_en=dict(orig_to_en),
                    )

    def merged_lex_priors(self, exclude: set[str] | None = None) -> dict[tuple[str, str], float]:
        """Return damped log-prior weights `{(strongs, en_norm): weight}` excluding `exclude` sources."""
        ex = exclude or set()
        agg: collections.Counter = collections.Counter()
        for src, cnt in self.lex_counts.items():
            if src in ex:
                continue
            agg.update(cnt)
        # Filter rare 1-off noise and damp with log1p so target EM can override
        return {k: 1.4 * math.log1p(v) for k, v in agg.items() if v >= 2}

    def sources(self, exclude: set[str] | None = None) -> list[str]:
        ex = exclude or set()
        return [s for s in sorted(self.verses) if s not in ex]


# ----------------------------------------------------------------------------- English-to-English monotonic pivot aligner

def _en_token_sim(a: EnToken, b: EnToken) -> float:
    """Fast similarity between two English tokens across translations (handles archaic <-> modern)."""
    if a.lower == b.lower:
        return 1.00
    if a.norm == b.norm:
        return 0.94
    if a.stem == b.stem and len(a.stem) >= 3:
        return 0.86
    if not a.is_func and not b.is_func and (a.is_cap or b.is_cap):
        sa, sb = english_skeleton(a.text), english_skeleton(b.text)
        if sa and sb:
            sim = skeleton_sim(sa, sb)
            if sim >= 0.80:
                return 0.84 * sim
    return 0.0


def _align_en_to_pivot(
    target_toks: Sequence[EnToken],
    pivot_toks: Sequence[EnToken],
) -> dict[int, tuple[int, float]]:
    """Monotonic greedy/DP English-to-English token alignment `target_idx -> (pivot_idx, sim)`.

    Enforces reading-order consistency for repeated tokens (e.g. 'Word', 'God', 'the', 'and').
    """
    nt, np = len(target_toks), len(pivot_toks)
    if nt == 0 or np == 0:
        return {}
    # DP maximizes sum of token similarities with mild diagonal tie-breaker
    dp = [[0.0] * (np + 1) for _ in range(nt + 1)]
    bt = [[0] * (np + 1) for _ in range(nt + 1)]  # 1=match, 2=skip target, 3=skip pivot

    for i in range(1, nt + 1):
        ta = target_toks[i - 1]
        ri = i / nt
        for j in range(1, np + 1):
            best = dp[i - 1][j]
            mv = 2
            left = dp[i][j - 1]
            if left > best:
                best = left
                mv = 3
            sim = _en_token_sim(ta, pivot_toks[j - 1])
            if sim > 0.0:
                # Slight bonus for content matches and diagonal proximity
                bonus = (1.15 if not ta.is_func else 0.70) * sim - 0.04 * abs(ri - (j / np))
                diag = dp[i - 1][j - 1] + bonus
                if diag > best:
                    best = diag
                    mv = 1
            dp[i][j] = best
            bt[i][j] = mv

    out: dict[int, tuple[int, float]] = {}
    i, j = nt, np
    while i > 0 and j > 0:
        mv = bt[i][j]
        if mv == 1:
            sim = _en_token_sim(target_toks[i - 1], pivot_toks[j - 1])
            if sim > 0.0:
                out[i - 1] = (j - 1, sim)
            i -= 1
            j -= 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    return out


# ----------------------------------------------------------------------------- Clean-room lexical prior + FastAlign EM

def _direct_lex_score(ow: OrigWord, tok: EnToken) -> float:
    """Direct clean-room lexical score in `[0.0, 1.0]` from `original.sqlite` gloss + phonetic skeleton."""
    strg = ow.strongs
    if ow.role == "content":
        if strg in _CONTENT_LEX_BOOST and (tok.norm in _CONTENT_LEX_BOOST[strg] or tok.lower in _CONTENT_LEX_BOOST[strg]):
            return 1.0
        if tok.is_func:
            return 0.0
        if tok.norm in ow.gloss_terms:
            return 0.90
        if tok.stem in ow.gloss_terms:
            return 0.78
        if ow.coarse_pos in ("PROPN", "NOUN") and ow.skeleton and len(ow.skeleton) >= 2:
            esk = english_skeleton(tok.text)
            if esk:
                sim = skeleton_sim(ow.skeleton, esk)
                if sim >= 0.75:
                    return 0.92 * sim
        return 0.0
    else:
        if ow.coarse_pos == "ART" or strg == "G3588":
            return 0.95 if tok.lower in ARTICLES else 0.0
        if not tok.is_func:
            return 0.0
        if strg in _FUNC_STRONGS_EN and (tok.norm in _FUNC_STRONGS_EN[strg] or tok.lower in _FUNC_STRONGS_EN[strg]):
            return 0.92
        if tok.norm in ow.gloss_terms or tok.stem in ow.gloss_terms:
            return 0.65
        return 0.0


def _train_content_em(
    verse_pairs: Sequence[tuple[list[int], list[int]]],  # (orig_content_sym_ids, en_content_word_ids)
    priors: dict[tuple[int, int], float],
    m1_iters: int = 2,
    m2_iters: int = 2,
) -> tuple[dict[tuple[int, int], float], dict[tuple[int, int], float]]:
    """Bidirectional FastAlign IBM Model 1 + Diagonal-Tension IBM Model 2 with explicit NULL state.

    Returns `(t_e_given_o, t_o_given_e)` keyed by `(o_sym_id, e_word_id)` (0 = NULL).
    """
    NULL = 0
    P_NULL = 0.08
    exp_tbl = _EXP_TABLE
    exp_steps = _EXP_STEPS

    # Collect active vocabulary pairs appearing in at least one verse
    t_fwd: dict[tuple[int, int], float] = {}
    t_rev: dict[tuple[int, int], float] = {}

    # Initialize from MAP priors + uniform base
    o_totals: dict[int, float] = collections.defaultdict(float)
    e_totals: dict[int, float] = collections.defaultdict(float)
    for osyms, eids in verse_pairs:
        for o in osyms:
            k0 = (o, NULL)
            if k0 not in t_rev:
                t_rev[k0] = 1.0
                e_totals[NULL] += 1.0
            for e in eids:
                k = (o, e)
                if k not in t_fwd:
                    w = 0.25 + priors.get(k, 0.0)
                    t_fwd[k] = w
                    t_rev[k] = w
                    o_totals[o] += w
                    e_totals[e] += w
        for e in eids:
            k0 = (NULL, e)
            if k0 not in t_fwd:
                t_fwd[k0] = 1.0
                o_totals[NULL] += 1.0

    for k, v in list(t_fwd.items()):
        t_fwd[k] = v / o_totals[k[0]]
    for k, v in list(t_rev.items()):
        t_rev[k] = v / e_totals[k[1]]

    total_iters = m1_iters + m2_iters
    # Forward EM: P(e | o)
    for it in range(total_iters):
        use_diag = it >= m1_iters
        counts: dict[tuple[int, int], float] = collections.defaultdict(float)
        totals: dict[int, float] = collections.defaultdict(float)
        # MAP prior smoothing (keeps lexical/gloss anchor from drifting on low-freq words)
        for k, pw in priors.items():
            if pw > 0.0 and k in t_fwd:
                c = 0.35 * pw
                counts[k] += c
                totals[k[0]] += c

        for osyms, eids in verse_pairs:
            no = len(osyms)
            ne = len(eids)
            if no == 0 or ne == 0:
                continue
            inv_no = 1.0 / no
            inv_ne = 1.0 / ne
            for j, e in enumerate(eids):
                rj = (j + 0.5) * inv_ne
                p0 = P_NULL * t_fwd.get((NULL, e), 1e-6)
                z = p0
                ws = [0.0] * no
                if use_diag:
                    for i, o in enumerate(osyms):
                        d = abs((i + 0.5) * inv_no - rj)
                        w = t_fwd[(o, e)] * exp_tbl[int(d * exp_steps)]
                        ws[i] = w
                        z += w
                else:
                    for i, o in enumerate(osyms):
                        w = t_fwd[(o, e)]
                        ws[i] = w
                        z += w
                if z <= 0.0:
                    continue
                inv_z = 1.0 / z
                c0 = p0 * inv_z
                counts[(NULL, e)] += c0
                totals[NULL] += c0
                for i, o in enumerate(osyms):
                    c = ws[i] * inv_z
                    counts[(o, e)] += c
                    totals[o] += c
        t_fwd = {k: (v / totals[k[0]]) if totals[k[0]] > 0.0 else 1e-6 for k, v in counts.items()}

    # Reverse EM: P(o | e)
    for it in range(total_iters):
        use_diag = it >= m1_iters
        counts = collections.defaultdict(float)
        totals = collections.defaultdict(float)
        for k, pw in priors.items():
            if pw > 0.0 and k in t_rev:
                c = 0.35 * pw
                counts[k] += c
                totals[k[1]] += c

        for osyms, eids in verse_pairs:
            no = len(osyms)
            ne = len(eids)
            if no == 0 or ne == 0:
                continue
            inv_no = 1.0 / no
            inv_ne = 1.0 / ne
            for i, o in enumerate(osyms):
                ri = (i + 0.5) * inv_no
                p0 = P_NULL * t_rev.get((o, NULL), 1e-6)
                z = p0
                ws = [0.0] * ne
                if use_diag:
                    for j, e in enumerate(eids):
                        d = abs(ri - (j + 0.5) * inv_ne)
                        w = t_rev[(o, e)] * exp_tbl[int(d * exp_steps)]
                        ws[j] = w
                        z += w
                else:
                    for j, e in enumerate(eids):
                        w = t_rev[(o, e)]
                        ws[j] = w
                        z += w
                if z <= 0.0:
                    continue
                inv_z = 1.0 / z
                c0 = p0 * inv_z
                counts[(o, NULL)] += c0
                totals[NULL] += c0
                for j, e in enumerate(eids):
                    c = ws[j] * inv_z
                    counts[(o, e)] += c
                    totals[e] += c
        t_rev = {k: (v / totals[k[1]]) if totals[k[1]] > 0.0 else 1e-6 for k, v in counts.items()}

    return t_fwd, t_rev


# ----------------------------------------------------------------------------- Universal Bible Aligner

def align_bible_universal(
    bible_code: str,
    passages: Sequence[tuple[int, str, str, str]],  # (passage_id, kind, ref, content)
    orig: OriginalCorpus,
    hub: VerseHub,
    pivot_bank: PivotBank | None = None,
    *,
    exclude_pivots: set[str] | None = None,
    skip_pids: set[int] | None = None,
    use_pivot: bool = True,
) -> list[AlignRow]:
    """Align all passages (excluding `skip_pids`) of `bible_code` to Original Languages via universal `hk`."""
    skip = skip_pids or set()
    ex = set(exclude_pivots or ())
    ex.add(bible_code)

    # 1. Prepare all verses: tokenize English + fetch universal hk Original words
    prepared: list[tuple[int, list[int], list[OrigWord], list[EnToken]]] = []
    o_vocab: dict[str, int] = {}
    e_vocab: dict[str, int] = {}
    # Map (o_id, e_id) -> best direct lexical prior weight across corpus
    priors: dict[tuple[int, int], float] = {}
    gold_lex_priors = (
        pivot_bank.merged_lex_priors(exclude=ex) if (use_pivot and pivot_bank is not None) else {}
    )

    verse_em_pairs: list[tuple[list[int], list[int]]] = []
    o_sym_cache: dict[tuple[str, int | None], int] = {}

    for pid, kind, ref, content in passages:
        if pid in skip or kind not in ("verse", "superscription") or not content:
            continue
        hks = hub.resolve_ref(bible_code, ref)
        if not hks:
            continue
        owords = orig.words_for_hks(bible_code, hks)
        if not owords:
            continue
        etoks = tokenize_english(content)
        if not etoks:
            continue
        prepared.append((pid, hks, owords, etoks))

        # Collect content token IDs for FastAlign EM
        o_cids: list[int] = []
        o_cobjs: list[OrigWord] = []
        for ow in owords:
            if ow.role != "content":
                continue
            sk = (ow.strongs, ow.lex_id if not ow.strongs else None)
            oid = o_sym_cache.get(sk)
            if oid is None:
                key_str = ow.strongs if ow.strongs else f"L{ow.lex_id}"
                oid = o_vocab.setdefault(key_str, len(o_vocab) + 1)
                o_sym_cache[sk] = oid
            o_cids.append(oid)
            o_cobjs.append(ow)

        e_cids: list[int] = []
        e_cobjs: list[EnToken] = []
        for tok in etoks:
            if tok.is_func:
                continue
            eid = e_vocab.get(tok.norm)
            if eid is None:
                eid = len(e_vocab) + 1
                e_vocab[tok.norm] = eid
            e_cids.append(eid)
            e_cobjs.append(tok)

        if o_cids and e_cids:
            verse_em_pairs.append((o_cids, e_cids))
            for ow, oid in zip(o_cobjs, o_cids):
                for tok, eid in zip(e_cobjs, e_cids):
                    pk = (oid, eid)
                    if pk not in priors:
                        dl = _direct_lex_score(ow, tok)
                        gp = gold_lex_priors.get((ow.strongs, tok.norm), 0.0) if ow.strongs else 0.0
                        w = (4.5 * dl) + gp
                        if w > 0.0:
                            priors[pk] = w

    if not prepared:
        return []

    # 2. Train per-Bible bidirectional FastAlign IBM Model 1/2 EM on content words
    t_fwd, t_rev = _train_content_em(verse_em_pairs, priors, m1_iters=2, m2_iters=2)

    # 3. Decode every verse combining Signal 1 (EM + direct lexical/phonetic) + Signal 2 (Gold English pivot)
    pivot_sources = pivot_bank.sources(exclude=ex) if (use_pivot and pivot_bank is not None) else []
    all_rows: dict[tuple[int, int, str, int, int], AlignRow] = {}
    P_NULL = 0.08
    exp_tbl = _EXP_TABLE
    exp_steps = _EXP_STEPS

    for pid, hks, owords, etoks in prepared:
        no = len(owords)
        ne = len(etoks)
        if no == 0 or ne == 0:
            continue

        # Build index (hk, layer, orig_pos) -> index in owords
        orig_idx_by_key: dict[tuple[int, str, int], int] = {
            (ow.hk, ow.layer, ow.orig_pos): i for i, ow in enumerate(owords)
        }

        # --- Signal 2: Gold English-pivot transfer via universal (layer, hk) ---
        # pivot_scores[(oi, ei)] = list of pivot similarities across BSB / KJV
        pivot_hits: dict[tuple[int, int], list[float]] = collections.defaultdict(list)
        # pivot_phrase_groups: set of (oi, ei1, ei2) when a single gold orig word spans adjacent target tokens
        pivot_multi: dict[int, set[int]] = collections.defaultdict(set)

        if pivot_sources and pivot_bank is not None:
            # Group unique (layer, hk) pairs present in owords
            lhk_seen: list[tuple[str, int]] = []
            for ow in owords:
                lk = (ow.layer, ow.hk)
                if lk not in lhk_seen:
                    lhk_seen.append(lk)

            for src in pivot_sources:
                src_map = pivot_bank.verses[src]
                # Gather pivot tokens & links across all (layer, hk) of this passage
                p_toks: list[EnToken] = []
                p_links: dict[int, list[tuple[int, str, int, str, str]]] = {}
                p_orig_multi: set[tuple[int, str, int]] = set()
                offset = 0
                for lk in lhk_seen:
                    pv = src_map.get(lk)
                    if pv is None:
                        continue
                    p_toks.extend(pv.tokens)
                    for pi_tok, llist in pv.links.items():
                        p_links[offset + pi_tok] = llist
                    for ok, elist in pv.orig_to_en.items():
                        if len(elist) >= 2:
                            p_orig_multi.add(ok)
                    offset += len(pv.tokens)
                if not p_toks:
                    continue
                en_map = _align_en_to_pivot(etoks, p_toks)
                for ei, (pi_tok, sim) in en_map.items():
                    for hk_p, ly_p, opos_p, _strg, _role in p_links.get(pi_tok, ()):
                        oi = orig_idx_by_key.get((hk_p, ly_p, opos_p))
                        if oi is not None:
                            pivot_hits[(oi, ei)].append(sim)
                            if (hk_p, ly_p, opos_p) in p_orig_multi:
                                pivot_multi[oi].add(ei)

        # --- Signal 1: EM posteriors over this verse's content tokens ---
        c_ois = [i for i, ow in enumerate(owords) if ow.role == "content"]
        c_eis = [j for j, tok in enumerate(etoks) if not tok.is_func]
        nco = len(c_ois)
        nce = len(c_eis)

        em_post: dict[tuple[int, int], float] = {}
        if nco > 0 and nce > 0:
            c_oids = [
                o_vocab.get(owords[i].strongs if owords[i].strongs else f"L{owords[i].lex_id}", 0)
                for i in c_ois
            ]
            c_eids = [e_vocab.get(etoks[j].norm, 0) for j in c_eis]

            # Forward posterior P(o_i | e_j)
            p_fwd_mat = [[0.0] * nce for _ in range(nco)]
            for jj, eid in enumerate(c_eids):
                rj = (jj + 0.5) / nce
                z = P_NULL * t_fwd.get((0, eid), 1e-6)
                col = [0.0] * nco
                for ii, oid in enumerate(c_oids):
                    d = abs((ii + 0.5) / nco - rj)
                    w = t_fwd.get((oid, eid), 1e-6) * exp_tbl[int(d * exp_steps)]
                    col[ii] = w
                    z += w
                if z > 0.0:
                    inv_z = 1.0 / z
                    for ii in range(nco):
                        p_fwd_mat[ii][jj] = col[ii] * inv_z

            # Reverse posterior P(e_j | o_i)
            for ii, oid in enumerate(c_oids):
                ri = (ii + 0.5) / nco
                z = P_NULL * t_rev.get((oid, 0), 1e-6)
                row = [0.0] * nce
                for jj, eid in enumerate(c_eids):
                    d = abs(ri - (jj + 0.5) / nce)
                    w = t_rev.get((oid, eid), 1e-6) * exp_tbl[int(d * exp_steps)]
                    row[jj] = w
                    z += w
                if z > 0.0:
                    inv_z = 1.0 / z
                    oi = c_ois[ii]
                    for jj in range(nce):
                        pr = row[jj] * inv_z
                        pf = p_fwd_mat[ii][jj]
                        s_em = math.sqrt(pf * pr)
                        if s_em > 0.01:
                            em_post[(oi, c_eis[jj])] = s_em

        # --- Score & decode content words ---
        content_scores: dict[tuple[int, int], float] = {}
        cands: list[tuple[float, int, int]] = []
        for oi in c_ois:
            ow = owords[oi]
            ri = (oi + 0.5) / no
            for ei in c_eis:
                tok = etoks[ei]
                s_em = em_post.get((oi, ei), 0.0)
                s_lex = _direct_lex_score(ow, tok)
                phits = pivot_hits.get((oi, ei))
                if phits:
                    if len(phits) >= 2:
                        s_piv = min(1.0, 0.65 * max(phits) + 0.45 * min(phits))
                    else:
                        s_piv = phits[0]
                else:
                    s_piv = 0.0

                if s_em < 0.02 and s_lex < 0.02 and s_piv < 0.02:
                    continue

                diag = math.exp(-1.6 * abs(ri - ((ei + 0.5) / ne)))
                if s_piv > 0.0:
                    sc = 0.46 * s_piv + 0.34 * s_em + 0.14 * s_lex + 0.06 * diag
                    if s_piv >= 0.85 and (s_em >= 0.12 or s_lex >= 0.40):
                        sc = min(1.0, sc + 0.10)
                else:
                    sc = 0.62 * s_em + 0.28 * s_lex + 0.10 * diag
                    if s_em >= 0.40 and s_lex >= 0.50:
                        sc = min(1.0, sc + 0.12)
                # Slight preference for NA28 tokens over TR-only tokens in GNT unless pivot/EM proves TR
                if not ow.gnt_in_na and s_piv == 0.0:
                    sc *= 0.92
                content_scores[(oi, ei)] = sc
                if sc >= 0.28:
                    cands.append((sc, oi, ei))

        # Greedy 1-to-1 anchor selection (highest score first)
        cands.sort(key=lambda x: (-x[0], x[1], x[2]))
        assigned_o: dict[int, tuple[int, int, float]] = {}  # oi -> (e_start, e_end, best_score)
        used_e: set[int] = set()
        for sc, oi, ei in cands:
            if oi in assigned_o or ei in used_e:
                continue
            assigned_o[oi] = (ei, ei, sc)
            used_e.add(ei)

        # Uncross repeated identical Strong's numbers in the same verse (e.g. G3056 'Word' x3 in John 1:1)
        by_strg: dict[str, list[int]] = collections.defaultdict(list)
        for oi in sorted(assigned_o):
            s = owords[oi].strongs
            if s:
                by_strg[s].append(oi)
        for s, ois in by_strg.items():
            if len(ois) >= 2:
                es = sorted((assigned_o[oi][0], assigned_o[oi][1], assigned_o[oi][2]) for oi in ois)
                for oi, span_tuple in zip(ois, es):
                    assigned_o[oi] = span_tuple

        # Contiguous phrase expansion for multi-word renderings of one original word (e.g. "ram's horn")
        for oi in sorted(assigned_o):
            ea, eb, sc0 = assigned_o[oi]
            for nb in (ea - 1, eb + 1):
                if nb < 0 or nb >= ne or nb in used_e or etoks[nb].is_func:
                    continue
                nb_sc = content_scores.get((oi, nb), 0.0)
                in_piv_multi = nb in pivot_multi.get(oi, ())
                if (nb_sc >= 0.44) or (in_piv_multi and nb_sc >= 0.30):
                    # Ensure nb isn't strongly claimed by some unassigned original word
                    best_other = max(
                        (content_scores.get((oo, nb), 0.0) for oo in c_ois if oo != oi and oo not in assigned_o),
                        default=0.0,
                    )
                    if nb_sc >= best_other:
                        used_e.add(nb)
                        ea = min(ea, nb)
                        eb = max(eb, nb)
                        assigned_o[oi] = (ea, eb, sc0)

        # Emit content rows
        p_rows: list[AlignRow] = []
        for oi, (ea, eb, sc) in assigned_o.items():
            ow = owords[oi]
            conf = max(100, min(950, int(round(100.0 + 850.0 * min(1.0, sc)))))
            p_rows.append((
                pid, ow.hk, etoks[ea].start_u16, etoks[eb].end_u16,
                ow.layer, ow.orig_pos, ow.strongs, "content", conf,
            ))

        # --- Decode function words (articles attached to head; preps/conjs/prons to unclaimed func tokens) ---
        func_ois = [i for i, ow in enumerate(owords) if ow.role == "function" and ow.strongs != "H853"]
        func_cands: list[tuple[float, int, int]] = []
        for oi in func_ois:
            ow = owords[oi]
            if ow.coarse_pos == "ART" or ow.strongs == "G3588":
                # Attach Greek article to English article directly preceding its aligned head noun/adj
                for step in (1, 2):
                    if oi + step < no and (oi + step) in assigned_o:
                        head_ea = assigned_o[oi + step][0]
                        if head_ea > 0 and (head_ea - 1) not in used_e and etoks[head_ea - 1].lower in ARTICLES:
                            art_ei = head_ea - 1
                            used_e.add(art_ei)
                            head_sc = assigned_o[oi + step][2]
                            conf = max(100, min(920, int(round(100.0 + 800.0 * min(1.0, head_sc)))))
                            p_rows.append((
                                pid, ow.hk, etoks[art_ei].start_u16, etoks[art_ei].end_u16,
                                ow.layer, ow.orig_pos, ow.strongs, "function", conf,
                            ))
                        break
                continue

            ri = (oi + 0.5) / no
            for ei, tok in enumerate(etoks):
                if ei in used_e or not tok.is_func:
                    continue
                s_lex = _direct_lex_score(ow, tok)
                phits = pivot_hits.get((oi, ei))
                s_piv = max(phits) if phits else 0.0
                if s_lex < 0.05 and s_piv < 0.05:
                    continue
                diag = math.exp(-2.2 * abs(ri - ((ei + 0.5) / ne)))
                if s_piv > 0.0:
                    sc = 0.50 * s_piv + 0.35 * s_lex + 0.15 * diag
                else:
                    sc = 0.72 * s_lex + 0.28 * diag
                if sc >= 0.45:
                    func_cands.append((sc, oi, ei))

        func_cands.sort(key=lambda x: (-x[0], x[1], x[2]))
        used_fo: set[int] = set()
        for sc, oi, ei in func_cands:
            if oi in used_fo or ei in used_e:
                continue
            used_fo.add(oi)
            used_e.add(ei)
            ow = owords[oi]
            conf = max(100, min(920, int(round(100.0 + 800.0 * min(1.0, sc)))))
            p_rows.append((
                pid, ow.hk, etoks[ei].start_u16, etoks[ei].end_u16,
                ow.layer, ow.orig_pos, ow.strongs, "function", conf,
            ))

        for r in p_rows:
            pk = (r[0], r[1], r[4], r[5], r[2])
            if pk not in all_rows or r[8] > all_rows[pk][8]:
                all_rows[pk] = r

    return sorted(all_rows.values(), key=lambda r: (r[0], r[1], r[4], r[5], r[2]))
