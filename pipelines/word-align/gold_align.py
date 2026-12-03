"""Gold-tier word aligners (`confidence = 1000` / `950`) for:
  - BSB (OT + NT) and MSB (OT from BSB + NT from MSB) via `study.sqlite` `alignment`
  - ABP (OT + NT) via `abp-words.tsv`
  - KJV (OT + NT) via `original.sqlite` `tagged_english`

Projects every gold unit onto exact UTF-16 `(start_u16, end_u16)` spans of live
`passages.content` and exact 0-based `(hk, layer, orig_pos, strongs)` of `original.sqlite`.

Pure Python 3.9+ stdlib, deterministic, offline.
"""
from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
import unicodedata
import zlib
from typing import Any, Sequence

from hub_loader import OriginalCorpus, OrigWord, VerseHub
from text_spans import (
    ARTICLES,
    EN_FUNC_WORDS,
    EnToken,
    english_skeleton,
    greek_skeleton,
    hebrew_skeleton,
    norm_en,
    skeleton_sim,
    stem_en,
    strongs_base,
    strongs_match,
    tokenize_english,
    trim_span_tokens,
)

AlignRow = tuple[int, int, int, int, str, int, str, str, int]

_RE_PUNCT_STRIP = re.compile(r"[^\w'’]+", re.UNICODE)


def _strip_greek_accents(s: str) -> str:
    nfd = unicodedata.normalize("NFD", s or "")
    return "".join(ch for ch in nfd if not unicodedata.combining(ch)).lower().replace("ς", "σ")


def _strip_hebrew_niqqud(s: str) -> str:
    return "".join(ch for ch in (s or "") if "\u05D0" <= ch <= "\u05EA")


def _surface_norm(surface: str, layer: str) -> str:
    if layer == "hb":
        return _strip_hebrew_niqqud(surface)
    return _strip_greek_accents(surface)


# ----------------------------------------------------------------------------- DP sequence alignment (gold orig -> original.sqlite)

def _match_orig_seq(
    gold_orig: Sequence[tuple[str | None, str]],
    pack_orig: Sequence[OrigWord],
    layer: str,
) -> dict[int, OrigWord]:
    """Monotonic DP alignment from `gold_orig` `[(strongs_base, surface)]` to `pack_orig` (`OrigWord`).

    Handles NA28 vs TAGNT(NA28+TR) length differences (e.g. Rom 8:1), Berean NULL Strong's
    at synthetic suffix tokens (e.g. Isa 7:14 H9036), and split/merged LXX verses (e.g. Ps 22:1).
    """
    m, n = len(gold_orig), len(pack_orig)
    if m == 0 or n == 0:
        return {}
    g_s = [strongs_base(s) for s, _ in gold_orig]
    p_s = [w.strongs for w in pack_orig]
    # Fast path: exact 1:1 length & Strong's alignment (covers >90% of verses without DP)
    if m == n and all((gs == ps) or (gs is None and ps.startswith("H903")) for gs, ps in zip(g_s, p_s)):
        return {i: pack_orig[i] for i in range(m)}
    g_surf = [_surface_norm(surf, layer) for _, surf in gold_orig]
    p_surf = [_surface_norm(w.surface, layer) for w in pack_orig]

    # DP table: score[i][j] = best score aligning gold[:i] to pack[:j]
    neg_inf = -1e9
    dp = [[0.0] * (n + 1) for _ in range(m + 1)]
    bt = [[0] * (n + 1) for _ in range(m + 1)]  # 1=diag(match), 2=up(skip gold), 3=left(skip pack)

    for i in range(1, m + 1):
        gs_i = g_s[i - 1]
        gf_i = g_surf[i - 1]
        for j in range(1, n + 1):
            # Pairwise affinity
            ps_j = p_s[j - 1]
            pf_j = p_surf[j - 1]
            pair_sc = neg_inf
            if gs_i and ps_j:
                if gs_i == ps_j:
                    pair_sc = 5.0
                elif strongs_match(gs_i, ps_j):
                    pair_sc = 4.2
            if gf_i and pf_j and gf_i == pf_j:
                pair_sc = max(pair_sc, 4.5)
            elif gf_i and pf_j and len(gf_i) >= 3 and (gf_i in pf_j or pf_j in gf_i):
                pair_sc = max(pair_sc, 3.0)
            elif not gs_i and not ps_j:
                pair_sc = max(pair_sc, 2.0)
            elif not gs_i and ps_j and ps_j.startswith("H903"):
                # Berean leaves Hebrew standalone suffix H903x as None
                pair_sc = max(pair_sc, 3.5)

            best = dp[i - 1][j] - 0.1  # skip gold[i-1]
            move = 2
            left = dp[i][j - 1] - 0.05  # skip pack[j-1] (cheaper: TAGNT has TR extra tokens)
            if left > best:
                best = left
                move = 3
            if pair_sc > 0:
                diag = dp[i - 1][j - 1] + pair_sc - 0.01 * abs((i / m) - (j / n))
                if diag >= best:
                    best = diag
                    move = 1
            dp[i][j] = best
            bt[i][j] = move

    out: dict[int, OrigWord] = {}
    i, j = m, n
    while i > 0 and j > 0:
        mv = bt[i][j]
        if mv == 1:
            out[i - 1] = pack_orig[j - 1]
            i -= 1
            j -= 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    return out


# ----------------------------------------------------------------------------- Monotonic English phrase placement

def _phrase_tokens(phrase_text: str) -> list[tuple[str, str, str]]:
    """Return `[(lower, norm, stem), ...]` for an English gold phrase."""
    toks = tokenize_english(phrase_text)
    return [(t.lower, t.norm, t.stem) for t in toks]


def _find_phrase_span(
    en_tokens: Sequence[EnToken],
    phrase_toks: Sequence[tuple[str, str, str]],
    cursor: int,
    max_lookahead: int = 16,
) -> tuple[int, int] | None:
    """Find earliest monotonic match for `phrase_toks` in `en_tokens[cursor:]`.

    Returns inclusive `(start_idx, end_idx)` into `en_tokens`.
    """
    k = len(phrase_toks)
    n = len(en_tokens)
    if k == 0 or cursor >= n:
        return None
    end_start = min(n - k, cursor + max_lookahead)
    if end_start < cursor:
        end_start = cursor

    # Pass 1: exact lowercase match
    for pos in range(cursor, min(n - k + 1, end_start + 1)):
        if all(en_tokens[pos + d].lower == phrase_toks[d][0] for d in range(k)):
            return pos, pos + k - 1

    # Pass 2: normalized match (apostrophes, archaic/modern forms)
    for pos in range(cursor, min(n - k + 1, end_start + 1)):
        if all(en_tokens[pos + d].norm == phrase_toks[d][1] for d in range(k)):
            return pos, pos + k - 1

    # Pass 3: stem match
    for pos in range(cursor, min(n - k + 1, end_start + 1)):
        if all(en_tokens[pos + d].stem == phrase_toks[d][2] for d in range(k)):
            return pos, pos + k - 1

    # Pass 4: wider exact/norm search anywhere after cursor (handles reordered clauses)
    for pos in range(end_start + 1, n - k + 1):
        if all(en_tokens[pos + d].lower == phrase_toks[d][0] for d in range(k)):
            return pos, pos + k - 1
    for pos in range(end_start + 1, n - k + 1):
        if all(en_tokens[pos + d].norm == phrase_toks[d][1] for d in range(k)):
            return pos, pos + k - 1

    # Pass 5: fallback on multi-word phrase where bsb.corrections.jsonl edited 1 word
    if k >= 2:
        content_p = [pt for pt in phrase_toks if pt[0] not in EN_FUNC_WORDS]
        if content_p:
            # Find shortest window near cursor matching the content words
            hits: list[int] = []
            c_cur = cursor
            for _low, nrm, stm in content_p:
                found = None
                for pos in range(c_cur, min(n, cursor + max_lookahead + k + 4)):
                    if en_tokens[pos].norm == nrm or en_tokens[pos].stem == stm:
                        found = pos
                        break
                if found is not None:
                    hits.append(found)
                    c_cur = found + 1
            if hits and (hits[-1] - hits[0]) <= k + 3:
                return hits[0], hits[-1]
    return None


# ----------------------------------------------------------------------------- Sub-phrase refinement (multi-orig unit)

def _lex_affinity(ow: OrigWord, tok: EnToken) -> float:
    """Fast clean-room lexical affinity between one `OrigWord` and one `EnToken`."""
    score = 0.0
    if ow.strongs == "G3588" or ow.coarse_pos == "ART":
        return 3.0 if tok.lower in ARTICLES else -2.0
    if ow.role == "content":
        if tok.norm in ow.gloss_terms:
            score += 3.5
        elif tok.stem in ow.gloss_terms:
            score += 2.8
        if ow.coarse_pos in ("PROPN", "NOUN") and ow.skeleton and len(ow.skeleton) >= 2:
            esk = english_skeleton(tok.text)
            if esk:
                sim = skeleton_sim(ow.skeleton, esk)
                if sim >= 0.72:
                    score += 3.5 * sim
        # Divine name special case: YHWH / Kurios <-> LORD / Jehovah / Yahweh
        if ow.strongs in ("H3068", "G2962") and tok.norm == "lord":
            score += 4.0
        if ow.strongs in ("H430", "G2316") and tok.norm == "god":
            score += 4.0
        if tok.is_func:
            score -= 1.2
        else:
            score += 0.4
    else:
        if tok.norm in ow.gloss_terms or tok.stem in ow.gloss_terms:
            score += 2.0
        if tok.is_func:
            score += 0.8
        else:
            score -= 1.0
    return score


def _emit_unit_links(
    passage_id: int,
    en_tokens: Sequence[EnToken],
    span_a: int,
    span_b: int,
    orig_words: Sequence[OrigWord],
    core_span: tuple[int, int] | None = None,
    base_conf: int = 1000,
) -> list[AlignRow]:
    """Emit word_align rows mapping `orig_words` onto `en_tokens[span_a..span_b]`."""
    out: list[AlignRow] = []
    if not orig_words or span_a > span_b:
        return out

    if len(orig_words) == 1:
        ow = orig_words[0]
        if ow.strongs == "G3588" or ow.coarse_pos == "ART":
            # Only align definite article to an actual English article token inside the span
            art_idxs = [i for i in range(span_a, span_b + 1) if en_tokens[i].lower in ARTICLES]
            if not art_idxs:
                return out
            a_i = art_idxs[0]
            out.append((
                passage_id, ow.hk, en_tokens[a_i].start_u16, en_tokens[a_i].end_u16,
                ow.layer, ow.orig_pos, ow.strongs, "function", base_conf,
            ))
            return out

        sa, sb = core_span if core_span is not None else (span_a, span_b)
        trimmed = trim_span_tokens(en_tokens, sa, sb, ow.role)
        if trimmed is None:
            return out
        ta, tb = trimmed
        out.append((
            passage_id, ow.hk, en_tokens[ta].start_u16, en_tokens[tb].end_u16,
            ow.layer, ow.orig_pos, ow.strongs, ow.role, base_conf,
        ))
        return out

    # Multiple original words mapped to one English phrase (e.g. ABP "God made" -> [G4160, G3588, G2316]).
    # Split content original words across content English tokens when unambiguous.
    content_orig = [ow for ow in orig_words if ow.role == "content"]
    func_orig = [ow for ow in orig_words if ow.role == "function"]
    tok_indices = list(range(span_a, span_b + 1))
    content_toks = [i for i in tok_indices if not en_tokens[i].is_func]

    used_toks: set[int] = set()
    if len(content_orig) >= 2 and len(content_toks) >= 2:
        # Competitive greedy lexical assignment within the phrase
        cands: list[tuple[float, int, int]] = []
        for oi, ow in enumerate(content_orig):
            for ti in content_toks:
                sc = _lex_affinity(ow, en_tokens[ti])
                cands.append((sc, oi, ti))
        cands.sort(key=lambda x: (-x[0], x[1], x[2]))
        assigned_o: dict[int, int] = {}
        for sc, oi, ti in cands:
            if oi in assigned_o or ti in used_toks:
                continue
            if sc > 0.2:
                assigned_o[oi] = ti
                used_toks.add(ti)
        # Any leftover content_orig gets the trimmed span or remaining content token
        remaining_t = [ti for ti in content_toks if ti not in used_toks]
        for oi, ow in enumerate(content_orig):
            if oi in assigned_o:
                ti = assigned_o[oi]
                out.append((
                    passage_id, ow.hk, en_tokens[ti].start_u16, en_tokens[ti].end_u16,
                    ow.layer, ow.orig_pos, ow.strongs, "content", min(base_conf, 950),
                ))
            elif remaining_t:
                ti = remaining_t.pop(0)
                used_toks.add(ti)
                out.append((
                    passage_id, ow.hk, en_tokens[ti].start_u16, en_tokens[ti].end_u16,
                    ow.layer, ow.orig_pos, ow.strongs, "content", min(base_conf, 920),
                ))
            else:
                trimmed = trim_span_tokens(en_tokens, span_a, span_b, "content")
                if trimmed:
                    ta, tb = trimmed
                    out.append((
                        passage_id, ow.hk, en_tokens[ta].start_u16, en_tokens[tb].end_u16,
                        ow.layer, ow.orig_pos, ow.strongs, "content", min(base_conf, 920),
                    ))
    else:
        # 0 or 1 content original word (e.g. "the LORD" -> [G3588, G2962] or "Hallelujah" -> [H1984, H3050])
        trimmed = trim_span_tokens(en_tokens, span_a, span_b, "content")
        for ow in content_orig:
            if trimmed is not None:
                ta, tb = trimmed
                for ti in range(ta, tb + 1):
                    used_toks.add(ti)
                out.append((
                    passage_id, ow.hk, en_tokens[ta].start_u16, en_tokens[tb].end_u16,
                    ow.layer, ow.orig_pos, ow.strongs, "content", base_conf,
                ))

    # Align function original words to unclaimed function English tokens in the span
    func_toks = [i for i in tok_indices if i not in used_toks and en_tokens[i].is_func]
    if func_orig and func_toks:
        fcands: list[tuple[float, int, int]] = []
        for oi, ow in enumerate(func_orig):
            for ti in func_toks:
                sc = _lex_affinity(ow, en_tokens[ti])
                if sc > 0.0:
                    fcands.append((sc, oi, ti))
        fcands.sort(key=lambda x: (-x[0], x[1], x[2]))
        f_used_o: set[int] = set()
        f_used_t: set[int] = set()
        for sc, oi, ti in fcands:
            if oi in f_used_o or ti in f_used_t:
                continue
            f_used_o.add(oi)
            f_used_t.add(ti)
            ow = func_orig[oi]
            out.append((
                passage_id, ow.hk, en_tokens[ti].start_u16, en_tokens[ti].end_u16,
                ow.layer, ow.orig_pos, ow.strongs, "function", min(base_conf, 950),
            ))
    return out


# ----------------------------------------------------------------------------- 1. Gold BSB & MSB (study.sqlite)

def _extract_berean_phrase(raw_text: Any) -> tuple[str, str | None]:
    """Decode a Berean `p[i][0]` entry into `(full_text, rendered_core_text | None)`.

    `raw_text` is either a plain string ('In the beginning') or a list of `[text, tag]`
    segments (`[['the', 's'], [' beginning', 'r']]`), where `'r'` marks the lexical core.
    """
    if isinstance(raw_text, str):
        return raw_text, None
    if isinstance(raw_text, list):
        full_parts: list[str] = []
        core_parts: list[str] = []
        for seg in raw_text:
            if isinstance(seg, (list, tuple)) and len(seg) >= 2:
                txt, tag = str(seg[0]), str(seg[1])
                full_parts.append(txt)
                if tag == "r":
                    core_parts.append(txt)
            else:
                full_parts.append(str(seg))
        full = "".join(full_parts)
        core = "".join(core_parts).strip() if core_parts else None
        return full, (core if core else None)
    return str(raw_text or ""), None


def align_berean_gold(
    bible_code: str,
    passages: Sequence[tuple[int, str, str, str]],  # (passage_id, kind, ref, content)
    study_db: pathlib.Path,
    orig: OriginalCorpus,
    hub: VerseHub,
) -> tuple[list[AlignRow], set[int]]:
    """Gold Berean alignment for `bsb` (OT+NT) and `msb` (BSB OT + MSB NT).

    Returns `(rows, covered_passage_ids)`.
    """
    st = sqlite3.connect(f"file:{study_db}?mode=ro", uri=True)
    try:
        # Load chapter JSON blobs lazily by (translation, chapter)
        chap_cache: dict[tuple[str, str], dict[str, Any]] = {}

        def get_verse_entry(vref: str, is_nt: bool) -> dict[str, Any] | None:
            tr = "msb" if (bible_code == "msb" and is_nt) else "bsb"
            parts = vref.split(".")
            if len(parts) < 2:
                return None
            chap = f"{parts[0]}.{parts[1]}"
            key = (tr, chap)
            if key not in chap_cache:
                row = st.execute(
                    "SELECT data FROM alignment WHERE translation = ? AND chapter = ?", (tr, chap)
                ).fetchone()
                chap_cache[key] = json.loads(zlib.decompress(row[0], -15)) if row else {}
            return chap_cache[key].get(vref)

        all_rows: dict[tuple[int, int, str, int, int], AlignRow] = {}
        covered: set[int] = set()

        for pid, kind, ref, content in passages:
            if kind not in ("verse", "superscription") or not content:
                continue
            hks = hub.resolve_ref(bible_code, ref)
            if not hks:
                continue
            en_tokens = tokenize_english(content)
            if not en_tokens:
                continue

            # Determine if NT from first hk
            is_nt = (hks[0] // 100_000_000) >= 40
            entry = get_verse_entry(ref, is_nt)
            if entry is None and len(hks) == 1:
                href = hub.hk_to_ref.get(hks[0])
                if href:
                    entry = get_verse_entry(href, is_nt)
            if not entry:
                continue

            layer = "gnt" if is_nt else "hb"
            pack_orig = orig.words_for_hks(bible_code, hks)
            if not pack_orig:
                continue

            gold_o = [(o[2], o[0]) for o in entry.get("o", ())]
            o_map = _match_orig_seq(gold_o, pack_orig, layer)
            if not o_map:
                continue

            cursor = 0
            p_rows: list[AlignRow] = []
            for ph in entry.get("p", ()):
                raw_txt = ph[0]
                o_idxs = ph[3] if len(ph) > 3 and ph[3] else []
                if not o_idxs:
                    # Advance cursor past supplied phrase without emitting links
                    full_txt, _ = _extract_berean_phrase(raw_txt)
                    pt = _phrase_tokens(full_txt)
                    if pt:
                        sp = _find_phrase_span(en_tokens, pt, cursor, max_lookahead=8)
                        if sp is not None:
                            cursor = sp[1] + 1
                    continue
                full_txt, core_txt = _extract_berean_phrase(raw_txt)
                pt = _phrase_tokens(full_txt)
                if not pt:
                    continue
                sp = _find_phrase_span(en_tokens, pt, cursor, max_lookahead=16)
                if sp is None:
                    continue
                cursor = sp[1] + 1
                matched_orig = [o_map[oi] for oi in o_idxs if oi in o_map]
                if not matched_orig:
                    continue

                core_span = None
                if core_txt and len(matched_orig) == 1:
                    cpt = _phrase_tokens(core_txt)
                    if cpt:
                        csp = _find_phrase_span(en_tokens[sp[0]: sp[1] + 1], cpt, 0, max_lookahead=8)
                        if csp is not None:
                            core_span = (sp[0] + csp[0], sp[0] + csp[1])

                p_rows.extend(_emit_unit_links(pid, en_tokens, sp[0], sp[1], matched_orig, core_span=core_span, base_conf=1000))

            if p_rows:
                covered.add(pid)
                for r in p_rows:
                    pk = (r[0], r[1], r[4], r[5], r[2])
                    if pk not in all_rows or r[8] > all_rows[pk][8]:
                        all_rows[pk] = r

        return sorted(all_rows.values(), key=lambda r: (r[0], r[1], r[4], r[5], r[2])), covered
    finally:
        st.close()


# ----------------------------------------------------------------------------- 2. Gold ABP (abp-words.tsv)

def _find_unclaimed_phrase_span(
    en_tokens: Sequence[EnToken],
    content: str,
    raw_phrase: str,
    phrase_toks: Sequence[tuple[str, str, str]],
    used_en: set[int],
    expected_pos: float,
) -> tuple[int, int] | None:
    """Place an ABP Greek-ordered English phrase onto unclaimed tokens in `en_tokens`.

    Handles clause reorderings between Greek and English (e.g. `Matt 4:11` 'left him / the devil',
    `John 1:1` 'God. / was / the word', `Joel 2:1` 'is at hand / the day'), using trailing
    punctuation hints (like `'God.'` vs `'God,'`) and proximity to `expected_pos` to break ties.
    """
    k = len(phrase_toks)
    n = len(en_tokens)
    if k == 0 or n < k:
        return None
    stripped_raw = raw_phrase.strip()
    trail_punct = stripped_raw[-1] if stripped_raw and stripped_raw[-1] in ".,;:!?" else ""

    for level in (0, 1, 2):  # 0=exact lower, 1=norm, 2=stem
        cands: list[tuple[float, int, int]] = []
        for pos in range(0, n - k + 1):
            if any((pos + d) in used_en for d in range(k)):
                continue
            ok = True
            for d in range(k):
                tok = en_tokens[pos + d]
                if level == 0:
                    if tok.lower != phrase_toks[d][0]:
                        ok = False
                        break
                elif level == 1:
                    if tok.norm != phrase_toks[d][1]:
                        ok = False
                        break
                else:
                    if tok.stem != phrase_toks[d][2]:
                        ok = False
                        break
            if ok:
                dist = abs((pos + 0.5 * k) - expected_pos)
                # Prefer matching trailing punctuation when a word repeats (e.g. 'God,' vs 'God.')
                punct_bonus = 0.0
                if trail_punct:
                    end_cp = en_tokens[pos + k - 1].cp_end
                    if end_cp < len(content) and content[end_cp] == trail_punct:
                        punct_bonus = -5.0
                cands.append((dist + punct_bonus, pos, pos + k - 1))
        if cands:
            cands.sort(key=lambda x: (x[0], x[1]))
            return cands[0][1], cands[0][2]
    return None


def align_abp_gold(
    passages: Sequence[tuple[int, str, str, str]],
    abp_words_tsv: pathlib.Path,
    orig: OriginalCorpus,
    hub: VerseHub,
) -> tuple[list[AlignRow], set[int]]:
    """Gold Apostolic Bible Polyglot alignment from `abp-words.tsv` onto Swete `lxx` (OT) and TAGNT `gnt` (NT)."""
    # Group rows by ref -> ordered units -> list of (greek, strongs, english)
    by_ref: dict[str, dict[int, list[tuple[str, str, str]]]] = collections.defaultdict(
        lambda: collections.defaultdict(list)
    )
    with open(abp_words_tsv, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        idx_ref = header.index("ref")
        idx_unit = header.index("unit")
        idx_grk = header.index("greek")
        idx_str = header.index("strongs")
        idx_eng = header.index("english")
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) <= max(idx_ref, idx_unit, idx_grk, idx_str, idx_eng):
                continue
            by_ref[parts[idx_ref]][int(parts[idx_unit])].append(
                (parts[idx_grk], parts[idx_str], parts[idx_eng])
            )

    all_rows: dict[tuple[int, int, str, int, int], AlignRow] = {}
    covered: set[int] = set()

    for pid, kind, ref, content in passages:
        if kind not in ("verse", "superscription") or not content:
            continue
        units_dict = by_ref.get(ref)
        if not units_dict:
            continue
        hks = hub.resolve_ref("abp", ref)
        if not hks:
            continue
        en_tokens = tokenize_english(content)
        if not en_tokens:
            continue

        is_nt = (hks[0] // 100_000_000) >= 40
        layer = "gnt" if is_nt else "lxx"
        pack_orig = orig.words_for_hks("abp", hks)
        if not pack_orig:
            continue

        # Flatten Greek words across units in reading order for monotonic DP against original.sqlite
        unit_keys = sorted(units_dict)
        gold_o: list[tuple[str | None, str]] = []
        unit_slices: list[tuple[str, int, int]] = []  # (english_phrase, o_start, o_end)
        for uk in unit_keys:
            urows = units_dict[uk]
            o_start = len(gold_o)
            eng_phrase = ""
            for grk, strg, eng in urows:
                gold_o.append((strg, grk))
                if eng and not eng_phrase:
                    eng_phrase = eng
            unit_slices.append((eng_phrase, o_start, len(gold_o)))

        o_map = _match_orig_seq(gold_o, pack_orig, layer)
        if not o_map:
            continue

        # Place multi-word and content units first so single function words ('the', 'and', 'was')
        # never steal tokens inside reordered phrases!
        n_units = max(1, len(unit_slices))
        n_en = len(en_tokens)
        unit_order = sorted(
            range(len(unit_slices)),
            key=lambda u: (
                -len(_phrase_tokens(unit_slices[u][0])),
                0 if any(t[0] not in EN_FUNC_WORDS for t in _phrase_tokens(unit_slices[u][0])) else 1,
                u,
            ),
        )
        used_en: set[int] = set()
        placed_spans: dict[int, tuple[int, int]] = {}
        for u_idx in unit_order:
            eng_phrase, _os, _oe = unit_slices[u_idx]
            pt = _phrase_tokens(eng_phrase)
            if not pt:
                continue
            exp_pos = ((u_idx + 0.5) / n_units) * n_en
            sp = _find_unclaimed_phrase_span(en_tokens, content, eng_phrase, pt, used_en, exp_pos)
            if sp is not None:
                placed_spans[u_idx] = sp
                for ti in range(sp[0], sp[1] + 1):
                    used_en.add(ti)

        p_rows: list[AlignRow] = []
        for u_idx, (_eng_phrase, o_start, o_end) in enumerate(unit_slices):
            sp = placed_spans.get(u_idx)
            if sp is None:
                continue
            matched_orig = [o_map[oi] for oi in range(o_start, o_end) if oi in o_map]
            if not matched_orig:
                continue
            p_rows.extend(_emit_unit_links(pid, en_tokens, sp[0], sp[1], matched_orig, base_conf=1000))

        if p_rows:
            covered.add(pid)
            for r in p_rows:
                pk = (r[0], r[1], r[4], r[5], r[2])
                if pk not in all_rows or r[8] > all_rows[pk][8]:
                    all_rows[pk] = r

    return sorted(all_rows.values(), key=lambda r: (r[0], r[1], r[4], r[5], r[2])), covered


# ----------------------------------------------------------------------------- 3. Gold KJV (original.sqlite tagged_english)

def align_kjv_gold(
    passages: Sequence[tuple[int, str, str, str]],
    orig: OriginalCorpus,
    hub: VerseHub,
) -> tuple[list[AlignRow], set[int]]:
    """Gold KJV OT+NT alignment from `original.sqlite` `tagged_english` (`translation = 'kjv'`)."""
    all_rows: dict[tuple[int, int, str, int, int], AlignRow] = {}
    covered: set[int] = set()

    for pid, kind, ref, content in passages:
        if kind not in ("verse", "superscription") or not content:
            continue
        hks = hub.resolve_ref("kjv", ref)
        if not hks:
            continue
        # Apocrypha (book > 66) has no tagged_english -> leave uncovered for clean-room LXX aligner!
        if any((hk // 100_000_000) > 66 for hk in hks):
            continue
        tagged_items: list[tuple[str, list[str]]] = []
        for hk in hks:
            t = orig.kjv_tagged.get(hk)
            if t:
                tagged_items.extend(t)
        if not tagged_items:
            continue
        en_tokens = tokenize_english(content)
        if not en_tokens:
            continue

        is_nt = (hks[0] // 100_000_000) >= 40
        layer = "gnt" if is_nt else "hb"
        pack_orig = orig.words_for_hks("kjv", hks)
        if not pack_orig:
            continue

        # Place each KJV tagged phrase monotonically on en_tokens
        placed: list[tuple[int, int, list[str]]] = []
        cursor = 0
        for phrase, nums in tagged_items:
            pt = _phrase_tokens(phrase)
            if not pt:
                continue
            sp = _find_phrase_span(en_tokens, pt, cursor, max_lookahead=16)
            if sp is None:
                continue
            cursor = sp[1] + 1
            if nums:
                placed.append((sp[0], sp[1], nums))

        if not placed:
            continue

        # Match each tagged Strong's number to a unique `OrigWord` in `pack_orig` (monotonic preference!)
        # Build lookup from base Strong's -> available indices in pack_orig
        by_strongs: dict[str, list[int]] = collections.defaultdict(list)
        for pi, ow in enumerate(pack_orig):
            if ow.strongs:
                by_strongs[ow.strongs].append(pi)

        used_pack: set[int] = set()
        p_rows: list[AlignRow] = []
        n_en = max(1, len(en_tokens))
        n_or = max(1, len(pack_orig))

        for sa, sb, nums in placed:
            en_rel = ((sa + sb) * 0.5) / n_en
            matched_orig: list[OrigWord] = []
            for num in nums:
                # Candidate pack indices with exact Strong's match, else alias match
                cands = [pi for pi in by_strongs.get(num, ()) if pi not in used_pack]
                if not cands:
                    cands = [
                        pi for pi, ow in enumerate(pack_orig)
                        if pi not in used_pack and strongs_match(num, ow.strongs)
                    ]
                if not cands:
                    # Allow reuse only when English translates one Hebrew/Greek word as split phrases
                    cands = list(by_strongs.get(num, ()))
                if not cands:
                    continue
                # Pick closest to relative reading position
                best_pi = min(cands, key=lambda pi: abs((pi / n_or) - en_rel))
                used_pack.add(best_pi)
                matched_orig.append(pack_orig[best_pi])

            if matched_orig:
                p_rows.extend(_emit_unit_links(pid, en_tokens, sa, sb, matched_orig, base_conf=1000))

        if p_rows:
            covered.add(pid)
            for r in p_rows:
                pk = (r[0], r[1], r[4], r[5], r[2])
                if pk not in all_rows or r[8] > all_rows[pk][8]:
                    all_rows[pk] = r

    return sorted(all_rows.values(), key=lambda r: (r[0], r[1], r[4], r[5], r[2])), covered
