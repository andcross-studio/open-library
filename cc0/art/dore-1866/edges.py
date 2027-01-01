"""The last cut: a few px more off a side whose edge still shows a pale line that is not the engraving's own.

A scan's paper or a worn border can leave a line 1-3 px wide along part of an edge, too thin for rectify.edge_residue
(which asks for two full lines). The engraving itself is full of white lines, so each stretch of an edge is compared with
its own plate just inside: it is a fault when it is paler than anything the same stretch has 10-45 px in.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

SIDES = ("left", "top", "right", "bottom")  # the order of `trim`
DEPTH = 80        # px of each edge that are looked at
SEGMENTS = 24     # stretches per side
WIDTHS = (1.1, 1.8, 3.2)  # line widths looked for, px
INSIDE = range(10, 46)
MORE = 10.0       # levels paler than the palest line inside
MAX_CUT = 8       # px: more than this starts to take the picture, and the signatures, with it
SIGNED_CUT = 2    # ...and where a name is engraved right up to the edge (`signed_edges`), this


def segments(img) -> Dict[str, Any]:
    """Per side, the mean of each line from the edge in, in SEGMENTS stretches: an array DEPTH x SEGMENTS."""
    import numpy as np
    a = np.asarray(img.convert("L")).astype(np.float32)
    out = {}
    for side, e in zip(SIDES, (a.T, a, a.T[::-1], a[::-1])):
        e, n = e[:DEPTH], e.shape[1]
        out[side] = np.stack([e[:, i * n // SEGMENTS:(i + 1) * n // SEGMENTS].mean(axis=1) for i in range(SEGMENTS)], axis=1)
    return out


def excess(seg, cut: int):
    """Per stretch, how much paler the edge is, `cut` px further in, than the palest line of that width inside it."""
    import numpy as np

    def line(t: int, w: float):
        k = int(w)
        return (seg[t:t + k].sum(axis=0) + (w - k) * seg[t + k]) / w

    return np.max([line(cut, w) - np.max([line(cut + j, w) for j in INSIDE], axis=0) for w in WIDTHS], axis=0)


def ranked(images: Sequence[Any], signed: Sequence[str] = ()) -> List[List[int]]:
    """Per side [left, top, right, bottom], the cuts from best to worst: the one that leaves least fault in any version
    of the plate, and of equals the smallest."""
    import numpy as np
    segs = [segments(im) for im in images]
    out = []
    for side in SIDES:
        worst = [np.max([excess(s[side], t) for s in segs], axis=0) for t in range(MAX_CUT + 1)]
        light = [float(np.maximum(x - MORE, 0).sum()) for x in worst]
        cuts = sorted(range(MAX_CUT + 1), key=lambda t: (light[t], t))
        out.append(list(dict.fromkeys(min(t, SIGNED_CUT) if side in signed else t for t in cuts)))
    return out


def plan(images: Sequence[Any], signed: Sequence[str] = (), fails: Optional[Callable[[List[int]], List[str]]] = None) -> List[int]:
    """The `trim`: each side's best cut. `fails` names the sides a cut plate still fails another check on (its new edge
    can land on a white line of the engraving); each of those takes its next best."""
    cuts = ranked(images, signed)
    at = [0, 0, 0, 0]
    while True:
        trim = [c[i] for c, i in zip(cuts, at)]
        failing = fails(trim) if fails else []
        again = [k for k, side in enumerate(SIDES) if side in failing and at[k] + 1 < len(cuts[k])]
        if not again:
            return trim
        for k in again:
            at[k] += 1
