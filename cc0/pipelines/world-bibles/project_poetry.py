#!/usr/bin/env python3
"""Universal hub-aligned poetic formatting projector for Bible translations.

Projects canonical poetic structure (`data/scripture/poetic-structure.tsv`, keyed by
verse-hub `hk`) onto any Bible verse that lacks upstream USFM poetic (`q*`) formatting, without
ever modifying a single character of `content`, `italics`, `wj`, `footnotes`, or `headings`.

Design & invariants:
- Per-verse by hub `hk` (supports single `hk`, split `part` verses, merged multi-`hk` verses,
  and Psalm title + verse 1 merged verses like Brenton/BLB/JPS).
- Upstream preservation: if the verse's upstream source already provides poetic `q*` formatting
  (`style` or any entry in `lines` matching `is_poetry_style`), it is kept 100% untouched.
- `content` is never modified (byte-for-byte identical).
- Every `at` in `lines` is a valid UTF-16 code-unit offset (`0 <= at < u16len(content)`),
  strictly ascending except `(at, "b")` immediately followed by `(at, style)` for stanza breaks.
- Matches USFM / SQLite pack conventions:
  `style` holds the opening effective style (e.g. `"q1"`, `"q2"`, or `"p"` for mixed prose+poetry),
  and `lines` is omitted (empty `[]`) when it adds no more than `style` (a single line at 0 with
  no opening stanza break).

Python 3.9+, standard library only.
"""
from __future__ import annotations

import functools
import pathlib
import re
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
DEFAULT_REFERENCE = REPO / "data" / "scripture" / "poetic-structure.tsv"

# Alignment & typography tuning constants
MAX_DRIFT = 0.24          # max fractional distance from reference split
MAX_DRIFT_PUNCT = 0.28    # slight extra reach for strong clause punctuation (; : — ! ? .)
SKIP_COST = 0.56          # penalty for coalescing two cola when no good break exists
DIST_WEIGHT = 1.55        # weight on |cand_frac - target_frac|
MIN_COLON_WORDS = 2       # avoid 1-word orphan lines (except qr or very short verses)
MIN_COLON_U16 = 8         # minimum UTF-16 length for a normal colon

# Strong clause/sentence punctuation: ; : ! ? . — – (and ABP's spaced/trailing hyphen " - " / "- ")
STRONG_PUNCT_RE = re.compile(
    r"(?:"
    r"[;:!?][”’\"'\)\]]*\s+"
    r"|\.(?!\s*\.)[”’\"'\)\]]*\s+"
    r"|—\s*"
    r"|\s+–\s+"
    r"|\s+-\s+"
    r"|(?<=\w)-\s+"
    r")"
)

# Comma followed by optional closing quote/bracket and whitespace
COMMA_RE = re.compile(r",[”’\"'\)\]]*\s+")

# Words that commonly open a poetic colon after a comma (Tier 2a)
COMMA_CLAUSE_WORDS = frozenset({
    "and", "for", "but", "nor", "or", "yet", "so", "that", "which", "who", "whom", "whose",
    "when", "while", "where", "though", "although", "because", "since", "until", "unless",
    "before", "after", "even", "neither", "yea", "behold", "lo", "surely", "indeed",
    "therefore", "then", "thus", "as", "like", "lest", "whether", "neither", "o",
})

# Clause conjunctions for bare (unpunctuated) breaks (Tier 3a)
BARE_CLAUSE_WORDS = frozenset({
    "and", "for", "but", "nor", "or", "yet", "because", "neither", "though", "although",
    "unless", "until", "lest", "therefore", "that", "which", "who", "when", "while", "where",
})

# Prepositional/phrase starters for last-resort bare breaks (Tier 3b)
BARE_PHRASE_WORDS = frozenset({
    "before", "behind", "upon", "unto", "into", "from", "with", "against", "among",
    "through", "under", "above", "even", "like", "as", "without", "towards", "toward",
})

# Abbreviations that should not trigger a sentence-end break on '.'
ABBREV_RE = re.compile(r"\b(?:St|Mr|Mrs|Ms|Dr|vs|cf|ch|v|vv|No|Mt)\.$", re.I)

# Word boundary matcher for bare conjunction scanning
SPACE_WORD_RE = re.compile(r"\s+(?=[“‘\"'\(\[]*[A-Za-z])")

# Psalm superscription sentence boundary (for merged [Ps.N.0, Ps.N.1] verses)
PSALM_TITLE_SENT_RE = re.compile(r"(?:\.|;|:)\s+(?=[“‘\"'\(\[]*[A-Z])")
PSALM_TITLE_LEAD_RE = re.compile(
    r"^(?:A\s+Psalm|Psalm|To\s+the\s+chief|For\s+the\s+(?:end|one\s+directing|Leader|choirmaster|director)|"
    r"Of\s+David|Of\s+Asaph|Of\s+Solomon|Of\s+the\s+sons|A\s+Song|Song\s+of|Maschil|A\s+Maskil|Michtam|A\s+Miktam|"
    r"Shiggaion|A\s+Prayer|Prayer\s+of|Alleluia|Hallelujah|Praise\s+of|A\s+Praise|The\s+Prayer|Instruction\s+of|"
    r"Title|On\s+the\s+)",
    re.I,
)


class PoeticEntry(NamedTuple):
    hk: int
    ref: str
    source: str
    stanza_before: bool
    styles: Tuple[Tuple[bool, str], ...]   # ((has_b_before, base_style), ...)
    splits: Tuple[float, ...]              # len(styles) - 1 fractional UTF-16 positions in (0, 1)


class PoeticProjection(NamedTuple):
    style: str
    lines: Tuple[Tuple[int, str], ...]     # empty when single line at 0 with no opening `b`


def u16len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def is_poetry_style(style: Optional[str]) -> bool:
    """Matches iOS ReaderDocument.isPoetry: q, q1-q3, qm1..., qr, qc (not qa, qs, qd)."""
    return bool(style) and style.startswith("q") and style not in ("qa", "qs", "qd")


def has_upstream_poetry(style: Optional[str], lines: Optional[Sequence[Tuple[int, str]]]) -> bool:
    """True when the verse already has poetic q* formatting from its upstream source."""
    if is_poetry_style(style):
        return True
    if lines:
        for _at, st in lines:
            if is_poetry_style(st):
                return True
    return False


def is_flat_upstream_q1(style: Optional[str], lines: Optional[Sequence[Tuple[int, str]]]) -> bool:
    """True when upstream only applied a flat single-line `q1` tag with zero intra-verse cola splits.

    Several public-domain USFM Bibles (KJV, DBY, BBE, DRA, RV) mark every Psalm verse with a single
    `\\q1` paragraph (`style='q1'`, `lines=None` or `[(0, 'b'), (0, 'q1')]`) without splitting cola
    into `q1`/`q2` lines. Detecting this lets us project canonical cola splits onto flat `q1` verses
    while keeping all genuine multi-line upstream poetry (and intentional `q2`/`q3`/`qr`/`qc` lines)
    100% untouched.
    """
    if style == "q1" and not lines:
        return True
    if lines:
        if any(at > 0 for at, _st in lines):
            return False
        non_b = [st for _at, st in lines if st != "b"]
        if non_b and all(st == "q1" for st in non_b) and (style is None or style == "q1"):
            return True
    return False


def is_psalm_title_hk(hk: int) -> bool:
    """True for a hub Psalm superscription unit (book 19, verse 0, sub 0: Ps.N.0)."""
    vk, sub = divmod(hk, 100)
    book, rem = divmod(vk, 1_000_000)
    verse = rem % 1000
    return book == 19 and verse == 0 and sub == 0


def parse_entry(hk: int, ref: str, source: str, stanza_before: int, styles_s: str, splits_s: str) -> PoeticEntry:
    raw_styles = styles_s.split(",")
    styles: List[Tuple[bool, str]] = []
    for i, tok in enumerate(raw_styles):
        if i == 0:
            styles.append((bool(stanza_before), tok))
        elif tok.startswith("b+"):
            styles.append((True, tok[2:]))
        else:
            styles.append((False, tok))
    splits = tuple(float(x) for x in splits_s.split(",")) if splits_s else ()
    if len(styles) != len(splits) + 1:
        raise ValueError(f"hk {hk}: styles ({len(styles)}) != splits + 1 ({len(splits) + 1})")
    return PoeticEntry(hk, ref, source, bool(stanza_before), tuple(styles), splits)


@functools.lru_cache(maxsize=4)
def load_reference(path: str = str(DEFAULT_REFERENCE)) -> Dict[int, PoeticEntry]:
    """Load the committed canonical poetic reference TSV into {hk: PoeticEntry}."""
    out: Dict[int, PoeticEntry] = {}
    p = pathlib.Path(path)
    with p.open("r", encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        if header != ["hk", "ref", "source", "stanza_before", "styles", "splits"]:
            raise ValueError(f"{p}: unexpected header {header!r}")
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            hk_s, ref, source, sb_s, styles_s, splits_s = line.split("\t")
            hk = int(hk_s)
            out[hk] = parse_entry(hk, ref, source, int(sb_s), styles_s, splits_s)
    return out


def _u16_prefix_table(text: str) -> List[int]:
    """Map each Python char index i in 0..len(text) to its UTF-16 code-unit offset."""
    out = [0] * (len(text) + 1)
    acc = 0
    for i, ch in enumerate(text):
        acc += 2 if ord(ch) > 0xFFFF else 1
        out[i + 1] = acc
    return out


def _first_word_lower(s: str) -> str:
    m = re.match(r"^[“‘\"'\(\[]*([A-Za-z]+)", s)
    return m.group(1).lower() if m else ""


def _unbalanced_paren_or_bracket(prefix: str) -> bool:
    """True if prefix has an unclosed '(' or '[' (avoid splitting mid-parenthetical)."""
    return (prefix.count("(") > prefix.count(")")) or (prefix.count("[") > prefix.count("]"))


def _candidate_breaks(text: str, u16_of: List[int]) -> List[Tuple[int, int, float, int]]:
    """Find candidate colon-break positions in `text`.

    Returns sorted list of (char_pos, u16_pos, tier_cost, tier_id):
      tier 1 (cost 0.00-0.08): strong clause/sentence punctuation (; : ! ? . — – -)
      tier 2 (cost 0.08-0.14): comma + clause word (0.08) or general comma (0.14)
      tier 3 (cost 0.24-0.34): bare clause conjunction (0.24) or phrase starter (0.34)
    """
    n = len(text)
    best: Dict[int, Tuple[float, int]] = {}

    def record(pos: int, cost: float, tier: int) -> None:
        if pos <= 0 or pos >= n:
            return
        # Never land on whitespace or closing/trailing punctuation
        if text[pos].isspace() or text[pos] in ",;:.!?)]}”’":
            return
        # Never split inside an unclosed parenthetical/bracket (like "[is he]")
        if _unbalanced_paren_or_bracket(text[:pos]):
            return
        prev = best.get(pos)
        if prev is None or cost < prev[0]:
            best[pos] = (cost, tier)

    # Tier 1: strong punctuation (sentence ends . ! ? beat clause marks ; : — slightly)
    for m in STRONG_PUNCT_RE.finditer(text):
        seg = m.group(0)
        pos = m.end()
        if pos >= n:
            continue
        if seg.startswith("."):
            if ABBREV_RE.search(text[:m.start() + 1]):
                continue
            # A period followed by a lowercase word (e.g. ABP typo "chastisement. for")
            # is penalised relative to a true sentence boundary or semicolon.
            next_alpha = re.search(r"[A-Za-z]", text[pos:pos + 6])
            if next_alpha and next_alpha.group(0).islower():
                record(pos, 0.14, 1)
            else:
                record(pos, 0.00, 1)
        elif seg[0] in "!?":
            next_alpha = re.search(r"[A-Za-z]", text[pos:pos + 6])
            record(pos, 0.00 if (next_alpha and next_alpha.group(0).isupper()) else 0.02, 1)
        elif seg.startswith("—"):
            record(pos, 0.03, 1)
        elif "-" in seg or "–" in seg:
            record(pos, 0.04, 1)
        else:
            # ; and :
            record(pos, 0.03, 1)

    # Tier 2: commas
    for m in COMMA_RE.finditer(text):
        pos = m.end()
        if pos >= n:
            continue
        word = _first_word_lower(text[pos:])
        if word in COMMA_CLAUSE_WORDS:
            record(pos, 0.08, 2)
        else:
            record(pos, 0.15, 2)

    # Tier 3: bare clause conjunctions & phrase starters
    for m in SPACE_WORD_RE.finditer(text):
        pos = m.end()
        if pos >= n:
            continue
        # Skip if already preceded by punctuation (already scored in Tier 1/2)
        if pos in best:
            continue
        word = _first_word_lower(text[pos:])
        if word in BARE_CLAUSE_WORDS:
            record(pos, 0.28, 3)
        elif word in BARE_PHRASE_WORDS:
            record(pos, 0.36, 3)

    return [(pos, u16_of[pos], cost, tier) for pos, (cost, tier) in sorted(best.items())]


def _colon_ok(text: str, a_char: int, b_char: int, a_u16: int, b_u16: int, style: str, total_u16: int) -> bool:
    """Check minimum colon length to avoid ugly 1-word orphan lines."""
    if b_u16 <= a_u16:
        return False
    seg = text[a_char:b_char].strip()
    if not seg:
        return False
    u_len = u16len(seg)
    if style == "qr":
        # Right-aligned refrains like "Selah." or "Amen!" may be a single word.
        return len(seg) >= 3
    words = seg.split()
    if total_u16 < 24:
        return len(words) >= 2 and u_len >= 5
    return len(words) >= MIN_COLON_WORDS and u_len >= MIN_COLON_U16


def _project_entry_on_text(
    text: str,
    entry: PoeticEntry,
    *,
    force_stanza_before: Optional[bool] = None,
) -> Optional[PoeticProjection]:
    """Align `entry`'s colon styles & splits onto `text` using exact dynamic programming."""
    total_u16 = u16len(text)
    if total_u16 == 0:
        return None

    stanza0 = entry.stanza_before if force_stanza_before is None else force_stanza_before
    styles = entry.styles
    splits = entry.splits
    k_splits = len(splits)

    if k_splits == 0:
        base0 = styles[0][1]
        if not is_poetry_style(base0):
            return None
        lines = ((0, "b"), (0, base0)) if stanza0 else ()
        return PoeticProjection(style=base0, lines=lines)

    u16_of = _u16_prefix_table(text)
    cands = _candidate_breaks(text, u16_of)

    # DP over target splits 0..k_splits-1.
    # State at step i (after deciding splits 0..i-1):
    #   last_idx in {-1} U {0..len(cands)-1}: index of the last chosen candidate (-1 = none yet)
    #   Value: (min_cost, chosen_pairs) where chosen_pairs is tuple of (split_idx, cand_idx)
    n_cands = len(cands)
    INF = 1e9

    # dp[last_idx + 1] = (cost, back_chosen_list)
    dp: Dict[int, Tuple[float, List[Tuple[int, int]]]] = {-1: (0.0, [])}

    for k in range(k_splits):
        target = splits[k]
        next_has_b, next_style = styles[k + 1]
        prev_style_k = styles[k][1]
        is_prose_to_poetry = (not is_poetry_style(prev_style_k)) and is_poetry_style(next_style)
        # Transition from prose intro into poetry (e.g. "Thus says the LORD: ...") prefers strong punct
        # and should resist being skipped slightly more than an internal poetic colon break.
        skip_pen = SKIP_COST + (0.12 if is_prose_to_poetry else 0.0)

        new_dp: Dict[int, Tuple[float, List[Tuple[int, int]]]] = {}

        def relax(state: int, cost: float, path: List[Tuple[int, int]]) -> None:
            cur = new_dp.get(state)
            if cur is None or cost < cur[0]:
                new_dp[state] = (cost, path)

        for last_idx, (cur_cost, path) in dp.items():
            # Option A: skip split k (coalesce colon k+1 into preceding colon)
            relax(last_idx, cur_cost + skip_pen, path)

            # Option B: place split k at candidate ci > last_idx
            prev_char = cands[last_idx][0] if last_idx >= 0 else 0
            prev_u16 = cands[last_idx][1] if last_idx >= 0 else 0
            # Effective style of the colon ending at ci
            opening_style = styles[path[-1][0] + 1][1] if path else styles[0][1]

            for ci in range(last_idx + 1, n_cands):
                c_char, c_u16, tier_cost, tier_id = cands[ci]
                frac = c_u16 / total_u16
                drift = abs(frac - target)
                max_d = MAX_DRIFT_PUNCT if tier_id == 1 else MAX_DRIFT
                if drift > max_d:
                    if frac > target + max_d:
                        break
                    continue
                if not _colon_ok(text, prev_char, c_char, prev_u16, c_u16, opening_style, total_u16):
                    continue
                # Also ensure the remaining tail after ci isn't an illegal tiny orphan
                if not _colon_ok(text, c_char, len(text), c_u16, total_u16, next_style, total_u16):
                    continue
                bonus = -0.04 if (is_prose_to_poetry or next_has_b) and tier_id == 1 else 0.0
                # Slightly penalise Tier 3 bare breaks for prose->poetry transitions
                if is_prose_to_poetry and tier_id == 3:
                    bonus += 0.14
                step_cost = max(0.0, tier_cost + DIST_WEIGHT * drift + bonus)
                relax(ci, cur_cost + step_cost, path + [(k, ci)])

        dp = new_dp

    # Choose best final state
    best_cost = INF
    best_path: List[Tuple[int, int]] = []
    for _state, (cost, path) in dp.items():
        if cost < best_cost:
            best_cost = cost
            best_path = path

    # Build final (style, lines)
    base0 = styles[0][1]
    raw_lines: List[Tuple[int, str]] = []
    if stanza0:
        raw_lines.append((0, "b"))
    raw_lines.append((0, base0))

    for split_idx, ci in best_path:
        c_u16 = cands[ci][1]
        has_b, st = styles[split_idx + 1]
        if has_b:
            raw_lines.append((c_u16, "b"))
        raw_lines.append((c_u16, st))

    # Must contain at least one poetic line (if a mixed prose+poetry verse failed to split
    # at the prose->poetry boundary, leave it untouched prose rather than mis-indenting).
    if not any(is_poetry_style(st) for _, st in raw_lines):
        return None

    # Omit `lines` when it says no more than `passages.style` (one line at 0, no `b`)
    final_lines: Tuple[Tuple[int, str], ...] = () if raw_lines == [(0, base0)] else tuple(raw_lines)
    return PoeticProjection(style=base0, lines=final_lines)


def _slice_entry_for_part(entry: PoeticEntry, part: str) -> Optional[PoeticEntry]:
    """Slice a multi-colon PoeticEntry for a split verse holding part `a` or `b` of a hub unit."""
    n = len(entry.styles)
    if n == 1:
        st0 = entry.styles[0][1]
        if not is_poetry_style(st0):
            return None
        sb = entry.stanza_before if part == "a" else False
        return PoeticEntry(entry.hk, entry.ref, entry.source, sb, ((sb, st0),), ())

    if n == 2:
        if part == "a":
            st0 = entry.styles[0][1]
            if not is_poetry_style(st0):
                return None
            return PoeticEntry(entry.hk, entry.ref, entry.source, entry.stanza_before,
                               ((entry.stanza_before, st0),), ())
        if part == "b":
            st1 = entry.styles[1][1]
            if not is_poetry_style(st1):
                return None
            return PoeticEntry(entry.hk, entry.ref, entry.source, False, ((False, st1),), ())
        st_fallback = next((s for _, s in entry.styles if is_poetry_style(s)), "q1")
        return PoeticEntry(entry.hk, entry.ref, entry.source, False, ((False, st_fallback),), ())

    mid = n // 2
    s_mid = entry.splits[mid - 1]
    if part == "a":
        sub_styles = entry.styles[:mid]
        if not any(is_poetry_style(s) for _, s in sub_styles):
            return None
        sub_splits = tuple(s / s_mid for s in entry.splits[:mid - 1])
        return PoeticEntry(entry.hk, entry.ref, entry.source, entry.stanza_before, sub_styles, sub_splits)
    if part == "b":
        sub_styles = ((False, entry.styles[mid][1]),) + entry.styles[mid + 1:]
        if not any(is_poetry_style(s) for _, s in sub_styles):
            return None
        sub_splits = tuple((s - s_mid) / (1.0 - s_mid) for s in entry.splits[mid:])
        return PoeticEntry(entry.hk, entry.ref, entry.source, False, sub_styles, sub_splits)
    st_fallback = next((s for _, s in entry.styles if is_poetry_style(s)), "q1")
    return PoeticEntry(entry.hk, entry.ref, entry.source, False, ((False, st_fallback),), ())


def _combine_entries(items: Sequence[Optional[PoeticEntry]]) -> Optional[PoeticEntry]:
    """Combine PoeticEntry objects for a merged multi-hk verse proportionally by colon count."""
    if not any(e is not None for e in items):
        return None
    weights = [len(e.styles) if e is not None else 2 for e in items]
    total_w = sum(weights)
    styles: List[Tuple[bool, str]] = []
    splits: List[float] = []
    stanza_before = False
    acc = 0
    first_entry: Optional[PoeticEntry] = None

    for idx, (e, w) in enumerate(zip(items, weights)):
        lo = acc / total_w
        hi = (acc + w) / total_w
        acc += w
        if e is None:
            seg_styles: Tuple[Tuple[bool, str], ...] = ((False, "p"),)
            seg_splits: Tuple[float, ...] = ()
            seg_sb = False
        else:
            if first_entry is None:
                first_entry = e
            seg_styles = e.styles
            seg_splits = e.splits
            seg_sb = e.stanza_before
        if idx == 0:
            stanza_before = seg_sb
            styles.append((stanza_before, seg_styles[0][1]))
        else:
            # Opening of a merged subsequent unit: add stanza break if that unit opens a stanza
            # or transitions from prose to poetry
            prev_st = styles[-1][1]
            need_b = seg_sb or (not is_poetry_style(prev_st) and is_poetry_style(seg_styles[0][1]))
            styles.append((need_b, seg_styles[0][1]))
            splits.append(lo)
        for (has_b_i, st_i), f_i in zip(seg_styles[1:], seg_splits):
            styles.append((has_b_i, st_i))
            splits.append(lo + f_i * (hi - lo))

    assert first_entry is not None
    return PoeticEntry(
        first_entry.hk,
        first_entry.ref,
        first_entry.source,
        stanza_before,
        tuple(styles),
        tuple(splits),
    )


def _find_psalm_title_split(text: str) -> Optional[int]:
    """For a merged [Ps.N.0, Ps.N.1] verse (e.g. 'A Psalm of David. The Lord tends me...'),
    locate the character index where verse 1 begins after the superscription title."""
    n = len(text)
    if n < 20:
        return None
    # Collect sentence boundaries in the first 75% of the verse
    ends = [m.end() for m in PSALM_TITLE_SENT_RE.finditer(text) if 6 <= m.end() <= int(n * 0.75)]
    if not ends:
        return None
    # If multiple short title sentences appear (e.g. "Of David. A Maskil. Blessed..."),
    # advance past consecutive short superscription sentences while they match title phrases.
    cut = ends[0]
    for nxt in ends[1:]:
        seg = text[cut:nxt].strip()
        if len(seg) <= 45 and PSALM_TITLE_LEAD_RE.match(seg):
            cut = nxt
        else:
            break
    # Ensure substantial verse text remains after the title
    if len(text[cut:].strip().split()) < 3:
        return None
    return cut


def project_verse(
    content: str,
    hks: Sequence[int],
    *,
    parts: Optional[Sequence[Optional[str]]] = None,
    upstream_style: Optional[str] = None,
    upstream_lines: Optional[Sequence[Tuple[int, str]]] = None,
    reference: Optional[Dict[int, PoeticEntry]] = None,
) -> Optional[PoeticProjection]:
    """Project universal poetic formatting onto a single verse.

    Returns a `PoeticProjection(style, lines)` if the verse should receive projected poetry,
    or `None` if it already has upstream poetry or is not poetic in the canonical reference.
    """
    if not content or not hks:
        return None
    flat_q1 = False
    if has_upstream_poetry(upstream_style, upstream_lines):
        if not is_flat_upstream_q1(upstream_style, upstream_lines):
            return None
        flat_q1 = True

    ref = load_reference() if reference is None else reference
    parts_seq: Sequence[Optional[str]] = parts if parts is not None else [None] * len(hks)

    def _finalize(proj: Optional[PoeticProjection]) -> Optional[PoeticProjection]:
        if proj is None:
            return None
        if not flat_q1:
            return proj
        # For flat upstream `q1` verses (e.g. KJV/DBY/BBE/DRA/RV Psalms), only upgrade when
        # projection stays purely poetic and actually adds intra-verse cola breaks (`at > 0`).
        if not is_poetry_style(proj.style) or not any(at > 0 for at, _st in proj.lines):
            return None
        upstream_has_b0 = bool(upstream_lines and any(at == 0 and st == "b" for at, st in upstream_lines))
        if upstream_has_b0 and (not proj.lines or proj.lines[0] != (0, "b")):
            return PoeticProjection(style=proj.style, lines=((0, "b"),) + proj.lines)
        return proj

    # Special case: merged Psalm title (Ps.N.0) + poetic verse 1 (e.g. Brenton Ps.22.1, BLB Ps.32.1)
    if len(hks) >= 2 and is_psalm_title_hk(hks[0]):
        rest_entries = [ref.get(h) for h in hks[1:]]
        if any(e is not None for e in rest_entries):
            merged_rest = rest_entries[0] if len(rest_entries) == 1 else _combine_entries(rest_entries)
            if merged_rest is not None:
                cut = _find_psalm_title_split(content)
                if cut is not None:
                    cut_u16 = u16len(content[:cut])
                    sub_proj = _project_entry_on_text(content[cut:], merged_rest, force_stanza_before=False)
                    if sub_proj is not None:
                        sub_lines = list(sub_proj.lines) if sub_proj.lines else [(0, sub_proj.style)]
                        out_lines: List[Tuple[int, str]] = [(0, "p"), (cut_u16, "b")]
                        for at, st in sub_lines:
                            out_lines.append((cut_u16 + at, st))
                        return _finalize(PoeticProjection(style="p", lines=tuple(out_lines)))
                # Fallback if title boundary isn't cleanly marked: project verse 1 entry on whole verse
                return _finalize(_project_entry_on_text(content, merged_rest))

    # Single hk
    if len(hks) == 1:
        entry = ref.get(hks[0])
        if entry is None:
            return None
        part = parts_seq[0] if parts_seq else None
        if part is not None:
            entry = _slice_entry_for_part(entry, part)
            if entry is None:
                return None
        return _finalize(_project_entry_on_text(content, entry))

    # Multi-hk merged verse
    entries: List[Optional[PoeticEntry]] = []
    for h, part in zip(hks, parts_seq):
        e = ref.get(h)
        if e is not None and part is not None:
            e = _slice_entry_for_part(e, part)
        entries.append(e)
    if not any(e is not None for e in entries):
        return None
    combined = _combine_entries(entries)
    if combined is None:
        return None
    return _finalize(_project_entry_on_text(content, combined))


def validate_projection(content: str, proj: PoeticProjection) -> None:
    """Assert every hard invariant of a projected verse (UTF-16 bounds, ordering, poetry)."""
    total = u16len(content)
    if total <= 0:
        raise ValueError("empty content cannot be projected")
    if not proj.style:
        raise ValueError("projection style must be non-empty")
    if not proj.lines:
        if not is_poetry_style(proj.style):
            raise ValueError(f"empty lines with non-poetic style {proj.style!r}")
        return
    if proj.lines == ((0, proj.style),):
        raise ValueError("redundant lines [(0, style)] should be omitted")
    prev_at = -1
    prev_st = ""
    has_q = False
    for i, (at, st) in enumerate(proj.lines):
        if not (0 <= at < total):
            raise ValueError(f"UTF-16 offset {at} out of range [0, {total})")
        if at < prev_at:
            raise ValueError(f"non-ascending offset {at} after {prev_at}")
        if at == prev_at and prev_st != "b":
            raise ValueError(f"duplicate offset {at} without preceding 'b' ({prev_st!r}, {st!r})")
        if is_poetry_style(st):
            has_q = True
        prev_at, prev_st = at, st
    if not has_q:
        raise ValueError(f"projection contains no poetic style: {proj.lines!r}")
