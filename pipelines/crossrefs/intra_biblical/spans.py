"""The words a highlight tints (decisions maintainers 36: lane R's docked panel tints the quoted span in the
reader and in the panel). Word indices count the dataset's words: runs of ASCII letters, an
apostrophe and lower-case letters kept on (`[A-Za-z]+('[a-z]+)?`), 0-based. The app's Core
`ScriptureLinkSpans` counts the same way and mirrors `widen` for translations other than the BSB.

A quotation's span is the shared run (`verify.match`) widened:
- on the citing side, to the quotation marks around it where the translation has them (the BSB marks
  NT quotations: Matt 2:15 “Out of Egypt I called My Son.”; an opening mark with no close runs to the
  verse's end, Heb 10:5);
- otherwise, on either side, to its clause: back to the clause's start (at most 4 words) and on to its
  end (at most 6), clauses ending at , ; : . ! ? — and quotation marks.
An allusion keeps its shared words.
"""

from __future__ import annotations

import re

WORD = re.compile(r"[A-Za-z]+(?:'[a-z]+)?")
CLAUSE_END = set(",;:.!?“”—")
BACK, ON = 4, 6


def words(text: str) -> list[tuple[int, int]]:
    """Each word's (start, end) character offsets."""
    return [(m.start(), m.end()) for m in WORD.finditer(text)]


def quote_segments(text: str) -> list[tuple[int, int]]:
    """Character ranges inside double quotation marks (“…”, or “… to the end), and single ones
    opened by ‘ (closed by a ’ not inside a word)."""
    out = []
    for m in re.finditer(r"“([^”]*)(”|$)", text):
        out.append((m.start(1), m.end(1)))
    for m in re.finditer(r"‘(.*?)(’(?![A-Za-z])|$)", text):
        out.append((m.start(1), m.end(1)))
    return out


def widen(text: str, span: tuple[int, int] | None, quotation: bool, citing: bool) -> tuple[int, int] | None:
    """The word span a highlight tints, from the shared run's word span."""
    if span is None:
        return None
    ws = words(text)
    if not ws or span[1] >= len(ws):
        return span
    a, b = span
    if not quotation:
        return a, b
    if citing:
        lo_c, hi_c = ws[a][0], ws[b][1]
        # the one quotation holding most of the shared run (a verse may quote twice: Heb 1:5)
        best, best_overlap = None, 0
        for s, e in quote_segments(text):
            inside = [i for i, (ws_, we) in enumerate(ws) if ws_ >= s and we <= e]
            overlap = sum(1 for i in inside if a <= i <= b)
            if inside and overlap > best_overlap:
                best, best_overlap = (inside[0], inside[-1]), overlap
        if best:
            return best

    def boundary_before(i: int) -> bool:   # a clause ends right before word i
        gap = text[ws[i - 1][1]:ws[i][0]] if i > 0 else "."
        return any(ch in CLAUSE_END for ch in gap)

    def boundary_after(i: int) -> bool:    # a clause ends right after word i
        gap = text[ws[i][1]:ws[i + 1][0]] if i + 1 < len(ws) else "."
        return any(ch in CLAUSE_END for ch in gap)

    lo = a
    for _ in range(BACK):
        if boundary_before(lo):
            break
        lo -= 1
    else:
        lo = a if not boundary_before(lo) else lo
    hi = b
    for _ in range(ON):
        if boundary_after(hi):
            break
        hi += 1
    else:
        hi = b if not boundary_after(hi) else hi
    return lo, hi
