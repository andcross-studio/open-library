"""Repairs of the colour model's green streaks.

On bright, nearly colourless sky or water the model sometimes paints a small, strong green or yellow-green streak
(Lab a -20…-50, b +45…+80), most often along a horizon. The streak is in no scan and in no engraving. Each one was
found by its colour, checked by eye against the plate, and recorded as a box in plates.json
(`colour.repair.boxes`, [x, y, w, h] in the plate's pixels). Palms, leaves and robes that are meant to be green have no box.

`repair` gives the streak inside each box the colour (a/b) of the ground around it. The lightness is never touched, so
the engraving's lines stay exactly as they are; pixels outside the boxes' streaks do not change.
"""
from __future__ import annotations

from typing import Sequence

METHOD = "ground-ab-v1"
BASE_WIDTH = 1290.0  # the distances below are in pixels of a plate this wide


def repair(bgr, boxes: Sequence[Sequence[int]]):
    """bgr: the colour plate, uint8, as OpenCV holds it. Returns a repaired copy."""
    import cv2
    import numpy as np
    H, W = bgr.shape[:2]
    s = W / BASE_WIDTH
    out = bgr.copy()
    lab = cv2.cvtColor(bgr.astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    r, dx, dy = int(40 * s), int(12 * s), int(4 * s)
    for x, y, w, h in boxes:
        x0, x1, y0, y1 = max(0, x - r), min(W, x + w + r), max(0, y - r), min(H, y + h + r)
        p = lab[y0:y1, x0:x1].copy()
        a, b = (cv2.GaussianBlur(p[..., c], (0, 0), 1.2 * s) for c in (1, 2))
        green = np.clip((-a - 3) / 5, 0, 1) * np.clip((b - 6) / 8, 0, 1)
        _, comp = cv2.connectedComponents((green > .15).astype(np.uint8))
        inside = np.zeros(green.shape, bool)
        inside[max(0, y - y0 - dy):y - y0 + h + dy, max(0, x - x0 - dx):x - x0 + w + dx] = True
        ids = [i for i in np.unique(comp[inside]) if i]
        streak = (np.isin(comp, ids) & inside).astype(np.uint8)
        streak = cv2.dilate(streak, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(9 * s) | 1,) * 2))
        weight = cv2.GaussianBlur(streak.astype(np.float32), (0, 0), 2 * s)
        near = cv2.dilate(streak, np.ones((int(5 * s) | 1,) * 2, np.uint8))
        ground = ((near == 0) & (green < .1)).astype(np.float32)
        den = cv2.GaussianBlur(ground, (0, 0), 14 * s) + 1e-4
        for c in (1, 2):
            fill = cv2.GaussianBlur(p[..., c] * ground, (0, 0), 14 * s) / den
            p[..., c] = p[..., c] * (1 - weight) + weight * fill
        q = (np.clip(cv2.cvtColor(p, cv2.COLOR_LAB2BGR), 0, 1) * 255).round().astype(np.uint8)
        touched = weight > .004
        out[y0:y1, x0:x1][touched] = q[touched]
        lab[y0:y1, x0:x1] = p
    return out
