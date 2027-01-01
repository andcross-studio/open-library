# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow==10.4.0", "numpy==2.5.5", "opencv-python-headless==5.1.0.95"]
# ///
"""The plates' geometry: from a scan to a true rectangle cut inside the engraved border (crop rule A, the owner's pick
2026-12-03), and the owner's acceptance bars measured on exactly what ships.

Measuring (NumPy and OpenCV; it never moves a pixel that ships) writes these parameters into each plate's `geometry`:

  method      "quad" (four fitted border lines) or "bbox" (the coarse crop's rectangle, when a line cannot be fitted)
  corners     the border's outer corners tl, tr, br, bl, in the quarter-turned scan's pixel coordinates
  wh          the rectangle the border maps onto (mean of opposite sides)
  mesh        null, or per side the quadratic (highest power first) of the border's remaining gap deviation along that
              side, in canonical coordinates; Coons-blended across the plate and composed with the homography into
              one Pillow MESH transform of `mesh_grid` x `mesh_grid` cells (for bowed pages)
  pad         px added on every side of the rectangle (negative: inside the border, crop rule A), or per side
              [left, top, right, bottom]
  levels      black and white points from the cut plate's own tones
  trim        px taken off [left, top, right, bottom] last of all (edges.py); absent: none. The colour is made before it
  override    any of the above set by hand; wins over every measured value. `seed_corners` (tl, tr, br, bl) instead
              replaces only the detected quad as the starting point: refinement and mesh still run (method "seed")

Applying (`apply`) uses Pillow and plain Python only: one bicubic resample (PERSPECTIVE, or MESH when `mesh` is
set), then the levels LUT. So the published pixels depend only on Pillow 10.4.0 and these numbers.

The method is the iOS Doré lane's prototype (2026-12-03), proven on dore-007 and dore-201 against the bars:
  1. the picture's rough box: the largest dark region after closing the hatching (detection copy, 2000 px);
  2. each side on its own: 32 segments; per segment, the outermost position where the dark share reaches half of the
     picture's own level just inside; a robust line per side; corners where the lines meet;
  3. refinement on the output: per column/row the gap from the crop edge to the border line, fitted, re-intersected
     and mapped back through the homography, until each side is within 0.02 degrees (4 passes at most);
  4. bowed edges (a side still failing): per-side quadratics of the gap deviation, accumulated over up to six
     passes, the best kept, applied as the MESH above;
  5. crop rule A: the rectangle moved in by max(3 px, 0.3 % of the scan's short side); a side whose 2 px edge strip
     still fails the residue test moves in by that much again, up to three more times (`pad` is then
     [left, top, right, bottom]).
The bars (recipe.json `acceptance`): every edge level/plumb to <= 0.05 degrees and its crop-edge-to-border gap
changing by <= 1 px end to end, measured on the outside-rule render of the same warp (where the line is visible); and
no edge residue on the plate as cut, in black and white and in colour (the outer 2 px against the band 2.5-5 % in:
paper, ink, flat-strip and colour tests).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

DETECT_LONG = 2000
SEGS = 32
INSIDE = (3, 0.003)    # crop rule A: max(3 px, 0.3 % of the short side) inside the border's outer edge
OUTSIDE = (3, 0.004)   # the measuring render: max(3 px, 0.4 %) outside it, so the line is visible
EDGE = 2
BAND_FRAC = (0.025, 0.05)  # the interior band an edge strip is compared with, clear of any strip a crop left behind
PAPER_D, INK_D, CHROMA_D = 0.30, 0.35, 12.0
FLAT_D, FLAT_STD = 20.0, 0.45
SEGMENTS = 10     # each edge is also judged in this many segments: a sliver near one corner hides in a whole-edge mean
NEAR = (10, 24)   # px in: the plate just inside, that a segment's strip is compared with
SLIVER_D = 30.0   # a sliver: lines this much lighter than the plate NEAR in, in one run from the edge
SLIVER_COVER = 0.75  # ...and continuous: the outer EDGE px that light along at least this share of the segment
                     # (confirmed slivers 0.77-1.0; dore-025's highlight strokes at its lower edge 0.57 at most)
MESH_PASSES = 6
RESIDUE_STEPS = 3


# ================================================================================ applying: Pillow and plain Python

def _solve(A: List[List[float]], b: List[float]) -> List[float]:
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        M[col], M[piv] = M[piv], M[col]
        if abs(M[col][col]) < 1e-12:
            raise ValueError("degenerate corners")
        for r in range(col + 1, n):
            f = M[r][col] / M[col][col]
            for k in range(col, n + 1):
                M[r][k] -= f * M[col][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (M[r][n] - sum(M[r][k] * x[k] for k in range(r + 1, n))) / M[r][r]
    return x


def canonical_h(corners: Sequence[Sequence[float]], wh: Sequence[int]) -> List[List[float]]:
    """The 3x3 homography taking the W x H rectangle's corners to the border's corners (tl, tr, br, bl)."""
    W, H = wh
    dst = [(0.0, 0.0), (float(W), 0.0), (float(W), float(H)), (0.0, float(H))]
    A: List[List[float]] = []
    b: List[float] = []
    for (x, y), (u, v) in zip(dst, corners):
        A.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y]); b.append(u)
        A.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y]); b.append(v)
    h = _solve(A, b) + [1.0]
    return [h[0:3], h[3:6], h[6:9]]


def _mul(A: List[List[float]], B: List[List[float]]) -> List[List[float]]:
    return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _apply_h(Hm: List[List[float]], x: float, y: float) -> Tuple[float, float]:
    w = Hm[2][0] * x + Hm[2][1] * y + Hm[2][2]
    return ((Hm[0][0] * x + Hm[0][1] * y + Hm[0][2]) / w, (Hm[1][0] * x + Hm[1][1] * y + Hm[1][2]) / w)


def _polyval(q: Sequence[float], t: float) -> float:
    acc = 0.0
    for c in q:
        acc = acc * t + c
    return acc


def pads4(pad: Any) -> Tuple[int, int, int, int]:
    """`pad` as (left, top, right, bottom): one number for every side, or a list of four."""
    if isinstance(pad, (list, tuple)):
        return int(pad[0]), int(pad[1]), int(pad[2]), int(pad[3])
    return int(pad), int(pad), int(pad), int(pad)


def warp(im, corners, wh, pad: Any, mesh: Optional[Dict[str, Sequence[float]]] = None, grid: int = 24):
    """The border quad onto a rectangle W x H grown by `pad` px (negative: inside), one number for every side or
    [left, top, right, bottom]. One bicubic resample, paper-white outside the scan."""
    from PIL import Image
    W, H = int(wh[0]), int(wh[1])
    pl, pt, pr, pb = pads4(pad)
    H0 = canonical_h(corners, (W, H))
    ow, oh = W + pl + pr, H + pt + pb
    fill: Any = 255 if im.mode == "L" else (255, 255, 255)
    if not mesh:
        Hp = _mul(H0, [[1.0, 0.0, -float(pl)], [0.0, 1.0, -float(pt)], [0.0, 0.0, 1.0]])
        s = Hp[2][2]
        coeffs = tuple(Hp[i][j] / s for i in range(3) for j in range(3))[:8]
        return im.transform((ow, oh), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC, fillcolor=fill)

    def src(ox: float, oy: float) -> Tuple[float, float]:
        cx, cy = ox - pl, oy - pt
        u, v = min(max(cx / W, 0.0), 1.0), min(max(cy / H, 0.0), 1.0)
        ev = lambda side, t: _polyval(mesh[side], t) if side in mesh else 0.0  # noqa: E731
        dy = (1 - v) * ev("top", cx) - v * ev("bottom", cx)
        dx = (1 - u) * ev("left", cy) - u * ev("right", cy)
        return _apply_h(H0, cx + dx, cy + dy)

    xs = [ow * i / grid for i in range(grid + 1)]
    ys = [oh * j / grid for j in range(grid + 1)]
    pts = [[src(x, y) for x in xs] for y in ys]
    cells = []
    for j in range(grid):
        for i in range(grid):
            box = (int(round(xs[i])), int(round(ys[j])), int(round(xs[i + 1])), int(round(ys[j + 1])))
            nw, sw, se, ne = pts[j][i], pts[j + 1][i], pts[j + 1][i + 1], pts[j][i + 1]
            cells.append((box, (nw[0], nw[1], sw[0], sw[1], se[0], se[1], ne[0], ne[1])))
    return im.transform((ow, oh), Image.Transform.MESH, cells, Image.Resampling.BICUBIC, fillcolor=fill)


def tone_levels(im) -> Tuple[int, int]:
    """Black and white points from the plate's own tones: the darkest 0.5 % to black, the 99.5th percentile to white."""
    hist = im.histogram()
    n = sum(hist)
    lo = hi = None
    acc = 0
    for v in range(256):
        acc += hist[v]
        if lo is None and acc >= n * 0.005:
            lo = v
        if hi is None and acc >= n * 0.995:
            hi = v
    return min(int(lo or 0), 48), max(int(hi or 255), 150)


def level_lut(black: int, white: int) -> List[int]:
    out = []
    for i in range(256):
        x = (i - black) / float(white - black)
        out.append(int((0.0 if x < 0 else 1.0 if x > 1 else x) * 255 + 0.5))
    return out


def effective(geo: Dict[str, Any]) -> Dict[str, Any]:
    g = dict(geo)
    g.update(geo.get("override") or {})
    return g


def apply(scan, geo: Dict[str, Any]):
    """The plate as published, from the quarter-turned grayscale scan and its stored parameters."""
    g = effective(geo)
    img = warp(scan, g["corners"], g["wh"], g["pad"], g.get("mesh"), int(g.get("mesh_grid", 24)))
    black, white = g["levels"]
    return trimmed(img.point(level_lut(int(black), int(white))), g.get("trim"))


def trimmed(im, trim: Optional[Sequence[int]]):
    """The plate without `trim` px on its [left, top, right, bottom]: a crop, so no pixel changes."""
    if not trim or not any(trim):
        return im
    l, t, r, b = trim
    return im.crop((l, t, im.width - r, im.height - b))


def pads_for(size: Tuple[int, int]) -> Tuple[int, int]:
    u = min(size)
    return -max(INSIDE[0], int(INSIDE[1] * u)), max(OUTSIDE[0], int(OUTSIDE[1] * u))


# ================================================================================ measuring: NumPy and OpenCV

def paper_level(a) -> int:
    import numpy as np
    hist = np.bincount(a.ravel(), minlength=256)
    acc = np.cumsum(hist[::-1])
    return 255 - int(np.searchsorted(acc, a.size * 0.10))


def picture_box(small, paper: int) -> Tuple[int, int, int, int]:
    import cv2
    import numpy as np
    h, w = small.shape
    mask = (small < paper - 40).astype(np.uint8)
    k = max(3, int(min(h, w) * 0.012)) | 1
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(closed, 8)
    if n <= 1:
        return (0, 0, w, h)
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, bw, bh = (int(v) for v in stats[i, :4])
    return (x, y, x + bw, y + bh)


def side_boundaries(a, box, paper, side):
    import numpy as np
    h, w = a.shape
    x0, y0, x1, y1 = box
    d = a < min(110, paper - 90)  # ink, not grey: a scan's grey margin strip (dore-008: 150-180) is not picture
    if side in ("top", "bottom"):
        lo, hi = int(x0 + 0.05 * (x1 - x0)), int(x1 - 0.05 * (x1 - x0))
        span = h
    else:
        lo, hi = int(y0 + 0.05 * (y1 - y0)), int(y1 - 0.05 * (y1 - y0))
        span = w
    reach = int(0.05 * span)
    deep = (int(0.04 * span), int(0.10 * span))
    cs, ps = [], []
    edges = np.linspace(lo, hi, SEGS + 1).astype(int)
    for s0, s1 in zip(edges[:-1], edges[1:]):
        if side == "top":
            start = max(0, y0 - reach)
            prof = d[start:min(h, y0 + reach), s0:s1].mean(axis=1)
            ref = d[y0 + deep[0]:y0 + deep[1], s0:s1].mean()
            sgn, base = 1, start
        elif side == "bottom":
            end = min(h, y1 + reach)
            prof = d[max(0, y1 - reach):end, s0:s1].mean(axis=1)[::-1]
            ref = d[y1 - deep[1]:y1 - deep[0], s0:s1].mean()
            sgn, base = -1, end - 1
        elif side == "left":
            start = max(0, x0 - reach)
            prof = d[s0:s1, start:min(w, x0 + reach)].mean(axis=0)
            ref = d[s0:s1, x0 + deep[0]:x0 + deep[1]].mean()
            sgn, base = 1, start
        else:
            end = min(w, x1 + reach)
            prof = d[s0:s1, max(0, x1 - reach):end].mean(axis=0)[::-1]
            ref = d[s0:s1, x1 - deep[1]:x1 - deep[0]].mean()
            sgn, base = -1, end - 1
        if not np.isfinite(ref) or ref < 0.08:
            continue  # a pale stretch of picture (sky) gives no edge here
        sm = np.convolve(prof, np.ones(5) / 5, mode="same")
        idx = np.nonzero(sm >= 0.5 * ref)[0]
        if len(idx) == 0:
            continue
        cs.append((s0 + s1) / 2)
        ps.append(base + sgn * float(idx[0]))
    return np.array(cs), np.array(ps)


def robust_line(cs, ps):
    import numpy as np
    if len(cs) < 6:
        return None
    keep = np.ones(len(cs), bool)
    for _ in range(6):
        k, c = np.polyfit(cs[keep], ps[keep], 1)
        res = np.abs(ps - (k * cs + c))
        keep = res <= max(1.5, 2.5 * float(np.median(res[keep])))
    k, c = np.polyfit(cs[keep], ps[keep], 1)
    return float(k), float(c), float(keep.mean())


def _meet(kh: float, ch: float, kv: float, cv: float) -> Tuple[float, float]:
    y = (kh * cv + ch) / (1 - kh * kv)
    return (kv * y + cv, y)


def quad(im):
    """The four border lines and their corners (tl, tr, br, bl) in scan coordinates, or None."""
    import numpy as np
    from PIL import Image
    a = np.asarray(im)
    h, w = a.shape
    s = max(w, h) / DETECT_LONG
    small = np.asarray(im.resize((round(w / s), round(h / s)), Image.Resampling.BOX))
    paper = paper_level(small)
    bx = [int(v * s) for v in picture_box(small, paper)]
    lines = {side: robust_line(*side_boundaries(a, bx, paper, side)) for side in ("top", "bottom", "left", "right")}
    if any(v is None for v in lines.values()):
        return None, lines
    kt, ct, _ = lines["top"]; kb, cb, _ = lines["bottom"]
    kl, cl, _ = lines["left"]; kr, cr, _ = lines["right"]
    return [_meet(kt, ct, kl, cl), _meet(kt, ct, kr, cr), _meet(kb, cb, kr, cr), _meet(kb, cb, kl, cl)], lines


def size_of(corners) -> Tuple[int, int]:
    tl, tr, br, bl = corners
    return (round((math.dist(tl, tr) + math.dist(bl, br)) / 2), round((math.dist(tl, bl) + math.dist(tr, br)) / 2))


def edge_metrics(img, pad: int, deg: int = 2):
    """On an outside-rule render (border `pad` px in from each edge): per side the fitted angle of the border line
    (deg), the fitted end-to-end change of the gap (px), the p10-p90 spread of the gaps (px), the fit in output
    coordinates (for refinement) and the gap's quadratic along the side (for the mesh)."""
    import numpy as np
    a = np.asarray(img).astype(np.int16)
    h, w = a.shape
    paper = paper_level(a[::4, ::4].astype(np.uint8))
    win = pad * 3 + 25
    out: Dict[str, Any] = {}
    fits: Dict[str, Tuple[float, float]] = {}
    quads: Dict[str, Any] = {}
    for side in ("top", "bottom", "left", "right"):
        if side in ("top", "bottom"):
            idx = np.arange(int(0.05 * w), int(0.95 * w))
            band = a[:win, idx] if side == "top" else a[h - win:, idx][::-1]
        else:
            idx = np.arange(int(0.05 * h), int(0.95 * h))
            band = a[idx, :win].T if side == "left" else a[idx, w - win:][:, ::-1].T
        # the border line is the first thing clearly darker than the margin outside it (a faint rule under a pale sky
        # is darker than the paper but not black; a grey scan strip outside the line raises the margin level); a line
        # still not found is looked for once more at paper - 50 before the side counts as not found
        T = min(120, paper - 80)
        outside = float(np.median(band[: max(2, pad // 2)]))
        Ts = min(outside - 45, max(T, outside - 45)) if outside > T + 45 else T
        for thr in (Ts, paper - 50):
            dk = band < thr
            two = dk[:-1] & dk[1:]
            has = two.any(axis=0)
            if has.sum() >= 0.5 * len(idx):
                break
        g = np.where(has, two.argmax(axis=0), -1).astype(float)
        if has.sum() < 0.5 * len(idx):
            out[side] = None
            continue
        xs, gs = idx[has].astype(float), g[has]
        keep = np.ones(len(xs), bool)
        for _ in range(6):
            k, c = np.polyfit(xs[keep], gs[keep], 1)
            res = np.abs(gs - (k * xs + c))
            keep = res <= max(1.0, 3.0 * float(np.median(res[keep])))
        k, c = np.polyfit(xs[keep], gs[keep], 1)
        L = float(xs[-1] - xs[0])
        quads[side] = np.polyfit(xs[keep] - pad, gs[keep] - pad, deg)
        fits[side] = {"top": (k, c), "bottom": (-k, (h - 1) - c), "left": (k, c), "right": (-k, (w - 1) - c)}[side]
        out[side] = {"angle_deg": round(math.degrees(math.atan(k)), 3), "gap_end_to_end_px": round(abs(k) * L, 2),
                     "gap_spread_px": round(float(np.percentile(gs[keep], 90) - np.percentile(gs[keep], 10)), 2),
                     "gap_px": round(float(np.median(gs[keep])), 1), "measured": round(float(keep.mean() * has.mean()), 2)}
    return out, fits, quads


def score(met: Dict[str, Any], bars: Dict[str, Any]) -> float:
    """How far the worst side is from the bars (<= 1 passes; a side not found counts as far)."""
    worst = 0.0
    for v in met.values():
        if v is None:
            return 1e9
        worst = max(worst, abs(v["angle_deg"]) / float(bars["max_edge_deg"]),
                    v["gap_end_to_end_px"] / float(bars["max_gap_change"]))
    return worst


def geometry_ok(met: Dict[str, Any], bars: Dict[str, Any]) -> bool:
    return all(v is not None and abs(v["angle_deg"]) <= float(bars["max_edge_deg"])
               and v["gap_end_to_end_px"] <= float(bars["max_gap_change"]) for v in met.values())


def edge_residue(img, paper: int) -> Dict[str, Any]:
    """No 2 px edge strip may differ from the band 2.5-5 % in: paper share (+0.30), near-black share (+0.35), a flat
    strip (median tone > 20 levels off with under 0.45 of the band's texture), and on colour plates median chroma above
    the band's 95th percentile (+12). Each edge is also judged in 10 segments: a run of >= 2 lines from the edge more
    than 30 levels lighter than the plate 10-24 px in, then one step down, continuous along >= 75 % of the segment, is a
    sliver. The iOS Doré lane's dore_checks.py at 78f177540."""
    import numpy as np
    L = np.asarray(img.convert("L")).astype(np.float32)
    chroma = None
    if img.mode == "RGB":
        import cv2
        lab = cv2.cvtColor(np.asarray(img).astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
        chroma = np.hypot(lab[..., 1], lab[..., 2])
    h, w = L.shape
    strips = {"top": (slice(0, EDGE), slice(None)), "bottom": (slice(h - EDGE, h), slice(None)),
              "left": (slice(None), slice(0, EDGE)), "right": (slice(None), slice(w - EDGE, w))}
    y0, y1 = max(EDGE + 4, int(BAND_FRAC[0] * h)), max(EDGE + 12, int(BAND_FRAC[1] * h))
    x0, x1 = max(EDGE + 4, int(BAND_FRAC[0] * w)), max(EDGE + 12, int(BAND_FRAC[1] * w))
    bands = {"top": (slice(y0, y1), slice(None)), "bottom": (slice(h - y1, h - y0), slice(None)),
             "left": (slice(None), slice(x0, x1)), "right": (slice(None), slice(w - x1, w - x0))}
    edges, ok = {}, True
    for side in strips:
        s, bd = L[strips[side]], L[bands[side]]
        paper_d = float((s >= paper - 20).mean() - (bd >= paper - 20).mean())
        ink_d = float((s <= 40).mean() - (bd <= 40).mean())
        # flat strip: along the edge the strip is one tone (a scan shadow or grey margin), unlike hatching
        flat_d = abs(float(np.median(s)) - float(np.median(bd)))
        flat = flat_d > FLAT_D and float(np.std(s)) < FLAT_STD * float(np.std(bd))
        e: Dict[str, Any] = {"paper_d": round(paper_d, 3), "ink_d": round(ink_d, 3), "flat_d": round(flat_d, 1),
                             "flat": bool(flat)}
        bad = paper_d > PAPER_D or ink_d > INK_D or flat
        if chroma is not None:
            cd = float(np.median(chroma[strips[side]]) - np.percentile(chroma[bands[side]], 95))
            e["chroma_d"] = round(cd, 1)
            bad = bad or cd > CHROMA_D
        # segment by segment: a light sliver along part of the edge (a residual bow near a corner). Per segment, the
        # mean of each line from the edge in: a sliver is a run of k >= EDGE light lines, then one step down to the
        # plate (k lines brighter than the plateau NEAR in by SLIVER_D, and one crossing). Hatching parallel to the edge
        # alternates light and dark every few px, so it crosses many times and is not a sliver.
        n = w if side in ("top", "bottom") else h
        slivers, widest = [], 0
        for i in range(SEGMENTS):
            a0, a1 = i * n // SEGMENTS, (i + 1) * n // SEGMENTS
            if side == "top":
                prof = L[:NEAR[1], a0:a1].mean(axis=1)
            elif side == "bottom":
                prof = L[h - NEAR[1]:, a0:a1].mean(axis=1)[::-1]
            elif side == "left":
                prof = L[a0:a1, :NEAR[1]].mean(axis=0)
            else:
                prof = L[a0:a1, w - NEAR[1]:].mean(axis=0)[::-1]
            plateau = float(np.median(prof[NEAR[0]:]))
            k = 0
            while k < NEAR[0] and prof[k] > plateau + SLIVER_D:
                k += 1
            hi, lo, state, crossings = plateau + 0.6 * SLIVER_D, plateau + 0.3 * SLIVER_D, None, 0
            for v in prof:
                now = "hi" if v > hi else "lo" if v < lo else state
                if state is not None and now != state:
                    crossings += 1
                state = now
            if k >= EDGE and crossings <= 1:
                # continuous along the edge, not scattered highlight strokes (dore-025's rock)
                if side == "top":
                    st, nb = L[:EDGE, a0:a1].mean(axis=0), L[NEAR[0]:NEAR[1], a0:a1]
                elif side == "bottom":
                    st, nb = L[h - EDGE:, a0:a1].mean(axis=0), L[h - NEAR[1]:h - NEAR[0], a0:a1]
                elif side == "left":
                    st, nb = L[a0:a1, :EDGE].mean(axis=1), L[a0:a1, NEAR[0]:NEAR[1]]
                else:
                    st, nb = L[a0:a1, w - EDGE:].mean(axis=1), L[a0:a1, w - NEAR[1]:w - NEAR[0]]
                if float((st > float(np.median(nb)) + SLIVER_D).mean()) >= SLIVER_COVER:
                    slivers.append(i)
                    widest = max(widest, k)
        e["sliver_segments"] = slivers
        e["sliver_px"] = widest
        bad = bad or bool(slivers)
        e["pass"] = not bad
        ok = ok and not bad
        edges[side] = e
    return {"pass": ok, "edges": edges}


def measure(scan, geo: Dict[str, Any], bars: Dict[str, Any]) -> Dict[str, Any]:
    """Measure one plate: the corners, the refinement, the mesh when needed, the levels, and the bars' results.
    Returns the new `geometry` (the coarse `crop` and `rotate90` kept; `override` kept and applied)."""
    import numpy as np
    ins, outp = pads_for(scan.size)
    corners, lines = quad(scan)
    g: Dict[str, Any] = {k: geo[k] for k in ("rotate90", "crop") if k in geo}
    g["override"] = geo.get("override") or {}
    if corners is None:
        l, t, r, b = geo["crop"]
        corners = [(l, t), (r, t), (r, b), (l, b)]
        g["method"] = "bbox"
    else:
        g["method"] = "quad"
    before = {k: (None if v is None else round(math.degrees(math.atan(v[0])), 3)) for k, v in lines.items()}
    ov = g["override"]
    if "corners" in ov:
        corners = [tuple(c) for c in ov["corners"]]
    elif "seed_corners" in ov:
        # hand-checked starting corners for a plate whose border a line fit cannot find (a faint rule under a pale
        # sky); the refinement and the mesh then run from them as from detected corners
        corners = [tuple(c) for c in ov["seed_corners"]]
        g["method"] = "seed"
    wh = size_of(corners)
    hist = []
    met: Dict[str, Any] = {}
    for _ in range(4):
        img = warp(scan, corners, wh, outp)
        met, fits, _ = edge_metrics(img, outp)
        hist.append({k: (None if v is None else v["angle_deg"]) for k, v in met.items()})
        if "corners" in ov or len(fits) < 4 or all(v and abs(v["angle_deg"]) <= 0.02 for v in met.values()):
            break
        oc = [_meet(*fits["top"], *fits["left"]), _meet(*fits["top"], *fits["right"]),
              _meet(*fits["bottom"], *fits["right"]), _meet(*fits["bottom"], *fits["left"])]
        Hp = _mul(canonical_h(corners, wh), [[1.0, 0.0, -float(outp)], [0.0, 1.0, -float(outp)], [0.0, 0.0, 1.0]])
        corners = [_apply_h(Hp, x, y) for x, y in oc]
        wh = size_of(corners)
    mesh = ov.get("mesh")
    # sides the curved-edge correction may bend (override `mesh_sides`: leave out a side whose faint rule measures
    # as noise); default all four
    mesh_sides = set(ov.get("mesh_sides") or ("top", "bottom", "left", "right"))
    if mesh is None and not geometry_ok(met, bars):
        # curved-edge correction: accumulate the per-side quadratics over up to MESH_PASSES passes and keep the best
        # (the plain homography stays when no mesh beats it)
        acc: Dict[str, Any] = {}
        best = (score(met, bars), None)
        for _ in range(MESH_PASSES):
            cur = {k: [round(float(x), 12) for x in q] for k, q in acc.items()} or None
            met_b, _, qs = edge_metrics(warp(scan, corners, wh, outp, cur), outp)
            if cur is not None and score(met_b, bars) < best[0]:
                best = (score(met_b, bars), cur)
            if cur is not None and geometry_ok(met_b, bars):
                break
            for k, q in qs.items():
                if k in mesh_sides:
                    acc[k] = (acc[k] + q) if k in acc else q
        mesh = best[1]
        if best[0] > 1.0:
            # still failing: try a cubic per side (a page bowed into an S), from the plain homography again; kept
            # only when it beats the quadratic. A plate the quadratic already passes never reaches this.
            acc3: Dict[str, Any] = {}
            for _ in range(MESH_PASSES):
                cur = {k: [round(float(x), 12) for x in q] for k, q in acc3.items()} or None
                met_b, _, qs = edge_metrics(warp(scan, corners, wh, outp, cur), outp, deg=3)
                if cur is not None and score(met_b, bars) < best[0]:
                    best = (score(met_b, bars), cur)
                if cur is not None and geometry_ok(met_b, bars):
                    break
                for k, q in qs.items():
                    if k in mesh_sides:
                        acc3[k] = (acc3[k] + q) if k in acc3 else q
            mesh = best[1]
    if mesh:
        met, _, _ = edge_metrics(warp(scan, corners, wh, outp, mesh), outp)  # measure exactly the warp that ships
    g.update({"corners": [[round(x, 3), round(y, 3)] for x, y in corners], "wh": list(wh), "mesh": mesh,
              "mesh_grid": 24, "pad": ov.get("pad", ins)})
    paper = paper_level(np.asarray(scan)[::4, ::4])

    def cut_at(pad):
        c = warp(scan, g["corners"], g["wh"], pad, mesh)
        lv = list(ov.get("levels") or tone_levels(c))
        out = c.point(level_lut(*lv))
        return lv, out, edge_residue(out, paper)

    levels, shipped, residue = cut_at(g["pad"])
    # a side whose strip still shows paper, rule or a scan strip: move that side in, a step of the base inset at a
    # time, up to RESIDUE_STEPS steps (crop rule A: inside the border; the other sides keep the base inset)
    if not residue["pass"] and "pad" not in ov:
        pads = list(pads4(g["pad"]))
        order = {"left": 0, "top": 1, "right": 2, "bottom": 3}
        for _ in range(RESIDUE_STEPS):
            for side, e in residue["edges"].items():
                if not e["pass"]:
                    # in by the base inset, or by a sliver's width + 1 px where that is wider
                    pads[order[side]] -= max(-ins, int(e.get("sliver_px", 0)) + 1)
            levels, shipped, residue = cut_at(pads)
            if residue["pass"]:
                break
        g["pad"] = pads if residue["pass"] else g["pad"]
        if not residue["pass"]:
            levels, shipped, residue = cut_at(g["pad"])
    g["levels"] = levels
    gp = geometry_ok(met, bars)
    fail = []
    if not gp:
        fail += ["edge-%s" % k for k, v in met.items()
                 if v is None or abs(v["angle_deg"]) > float(bars["max_edge_deg"]) or v["gap_end_to_end_px"] > float(bars["max_gap_change"])]
    if not residue["pass"]:
        fail += ["residue-%s" % k for k, v in residue["edges"].items() if not v["pass"]]
    g["size"] = list(shipped.size)
    g["aspect"] = round(shipped.size[0] / float(shipped.size[1]), 4)
    g["checks"] = {"angles_before": before, "refine_angles": hist, "edges": met, "residue": residue,
                   "paper": paper, "pass": not fail, "fail": fail}
    return g
