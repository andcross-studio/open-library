#!/usr/bin/env python3
"""Resumable, checkpointed multi-worker CPU Kraken 7.2 OCR runner for the Mosul Peshitta
(Dominican Press, 1887–1891; Vols. 1–3, Pure Public Domain).

Uses the Apache-2.0 Kraken 7.2 Mosul East Syriac model (`mosul_east_syriac.safetensors`,
Zenodo 10.5281/zenodo.24615674) with in-process model reuse (loading segmentation + recognition
models once per worker) and atomic per-page JSON checkpoints (`pages/pNNNN.json`).

Supports all three Mosul volumes:
  - vol3 : bibliasacrajuxta03unse.pdf (1891 NT, 444 pp.; default pages 13..440: Matt 1..Rev 22 + TOC)
  - vol1 : bibliasacrajuxta01unse.pdf (1887 OT Vol. 1, 734 pp.; default pages 19..734)
  - vol2 : bibliasacrajuxta02unse.pdf (1888 OT Vol. 2, 698 pp.; default pages 1..698)

Usage:
    SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \\
      nice -n 19 python3 -I pipelines/syriac-peshitta/ocr_mosul.py \\
      --volume vol3 --workers 2 --threads 6
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import resource
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402

VOLUMES: Dict[str, Dict[str, Any]] = {
    "vol3": {
        "source_id": "mosul-1891-nt-pdf",
        "pdf_file": "bibliasacrajuxta03unse.pdf",
        "out_subdir": "mosul-vol3-nt",
        "total_pages": 444,
        "default_start": 13,  # Printed p. 1 (Matt 1:1)
        "default_end": 440,   # Printed p. 426 (Rev 22:21) = p. 438 + 2 TOC pages (439-440)
        "page_offset": 12,    # pdf_page = printed_page + 12
        "dpi": 300,
    },
    "vol1": {
        "source_id": "mosul-1887-ot1-pdf",
        "pdf_file": "bibliasacrajuxta01unse.pdf",
        "out_subdir": "mosul-vol1-ot1",
        "total_pages": 734,
        "default_start": 19,  # Printed p. 1 (Gen 1:1)
        "default_end": 734,
        "page_offset": 18,
        "dpi": 300,
    },
    "vol2": {
        "source_id": "mosul-1888-ot2-pdf",
        "pdf_file": "bibliasacrajuxta02unse.pdf",
        "out_subdir": "mosul-vol2-ot2",
        "total_pages": 698,
        "default_start": 1,
        "default_end": 698,
        "page_offset": 0,
        "dpi": 300,
    },
}

MODEL_REL = Path("models/mosul_east_syriac.safetensors")
MODEL_SHA256 = "d66d691cbe0b0668df022ede2ccfc1c00186fd652a8a669b653ea382ddf953ce"


def default_data_dir() -> Path:
    env = os.environ.get("SYRPESHITTA_DATA")
    if env:
        return Path(env).expanduser()
    return HERE / ".data"


def find_column_rule(im: Any) -> Optional[Dict[str, Any]]:
    """Detect the central vertical column divider rule (allowing scan tilt up to ~2.3 deg)
    on a two-column Mosul page.

    Fits `x(y) = m * y + b` across 24 horizontal bands via RANSAC-style inlier maximization,
    then traces the rule vertically along `x(y)` to obtain exact `y_top` / `y_bot` and
    checks for the top horizontal header rule `y_hdr`.
    """
    import numpy as np

    gray = np.asarray(im.convert("L"))
    h, w = gray.shape
    x0, x1 = int(0.41 * w), int(0.59 * w)
    y_a, y_b = int(0.10 * h), int(0.88 * h)
    n_bands = 24
    step = max(1, (y_b - y_a) // n_bands)

    ys_pts: List[float] = []
    xs_pts: List[float] = []
    for i in range(n_bands):
        ya = y_a + i * step
        yb = ya + step
        band = gray[ya:yb, x0:x1] < 145
        scores = band.mean(axis=0)
        rel = int(np.argmax(scores))
        if scores[rel] >= 0.45:
            ys_pts.append((ya + yb) / 2.0)
            xs_pts.append(float(x0 + rel))
    if len(ys_pts) < 4:
        return None

    ys_arr = np.array(ys_pts)
    xs_arr = np.array(xs_pts)
    best_inliers = np.array([], dtype=int)
    for i in range(len(ys_arr)):
        for j in range(i + 1, len(ys_arr)):
            if abs(ys_arr[j] - ys_arr[i]) < 0.08 * h:
                continue
            m_cand = (xs_arr[j] - xs_arr[i]) / (ys_arr[j] - ys_arr[i])
            if abs(m_cand) > 0.04:
                continue
            b_cand = xs_arr[i] - m_cand * ys_arr[i]
            inliers = np.where(np.abs(xs_arr - (m_cand * ys_arr + b_cand)) <= 6.0)[0]
            if len(inliers) > len(best_inliers):
                best_inliers = inliers
    if len(best_inliers) < 4:
        return None

    m, b = np.polyfit(ys_arr[best_inliers], xs_arr[best_inliers], 1)
    y_lo, y_hi = int(0.070 * h), int(0.915 * h)
    on_rule: List[int] = []
    for y in range(y_lo, y_hi):
        cx = int(round(m * y + b))
        if 4 <= cx < w - 4 and (gray[y, cx - 4 : cx + 5] < 150).any():
            on_rule.append(y)
    if len(on_rule) < int(0.12 * h):
        return None

    runs: List[Tuple[int, int]] = []
    rs = prev = on_rule[0]
    for y in on_rule[1:]:
        if y - prev > 35:
            runs.append((rs, prev))
            rs = y
        prev = y
    runs.append((rs, prev))
    y_top, y_bot = max(runs, key=lambda r: r[1] - r[0])
    if (y_bot - y_top) < int(0.12 * h) or y_top > int(0.49 * h):
        return None

    # Check for top horizontal header rule (absent on book-opener banner pages)
    hband = gray[int(0.065 * h) : int(0.115 * h), int(0.18 * w) : int(0.82 * w)] < 150
    hscores = hband.mean(axis=1)
    hrel = int(np.argmax(hscores))
    y_hdr = int(0.065 * h) + hrel if float(hscores[hrel]) > 0.45 else None
    is_opener = bool((y_top > int(0.30 * h)) and (y_hdr is None))

    return {
        "m": round(float(m), 6),
        "b": round(float(b), 2),
        "x": int(round(m * ((y_top + y_bot) / 2.0) + b)),
        "rx_top": int(round(m * y_top + b)),
        "rx_bot": int(round(m * y_bot + b)),
        "y_top": int(y_top),
        "y_bot": int(y_bot),
        "y_hdr": int(y_hdr) if y_hdr is not None else None,
        "inliers": int(len(best_inliers)),
        "is_book_opener": is_opener,
    }


def split_columns_along_rule(
    im: Any,
    rule: Dict[str, Any],
) -> Tuple[Any, int, Any, int, int]:
    """Crop right and left columns cleanly along the tilted vertical rule `x(y) = m*y + b`,
    masking pixels across the rule with paper background color so tilted pages never clip
    edge glyphs or leak ink across columns."""
    import numpy as np
    from PIL import Image

    rgb = np.asarray(im.convert("RGB"))
    img_h, img_w, _ = rgb.shape
    m = rule["m"]
    b = rule["b"]

    if rule["is_book_opener"]:
        y_crop_top = max(0, rule["y_top"] - 25)
    else:
        y_crop_top = max(0, min(rule["y_top"], rule["y_hdr"] or rule["y_top"]) - 15)
    y_crop_bot = min(img_h, int(0.912 * img_h))

    ys = np.arange(y_crop_top, y_crop_bot)
    rxs = np.rint(m * ys + b).astype(int)
    rx_min = max(0, int(rxs.min()) - 4)
    rx_max = min(img_w, int(rxs.max()) + 4)

    # Sample paper background color from a clean vertical strip near the outer margin
    bg = np.median(rgb[y_crop_top:y_crop_bot, max(0, rx_min - 25) : max(1, rx_min - 12)], axis=(0, 1)).astype(np.uint8)

    pad = 48
    right_arr = rgb[y_crop_top:y_crop_bot, rx_min:img_w].copy()
    xs_r = np.arange(rx_min, img_w)[None, :]
    right_arr[xs_r <= (rxs[:, None] + 2)] = bg
    pad_strip = np.broadcast_to(bg, (right_arr.shape[0], pad, 3)).copy()
    right_padded = np.concatenate([pad_strip, right_arr], axis=1)

    left_arr = rgb[y_crop_top:y_crop_bot, 0:rx_max].copy()
    xs_l = np.arange(0, rx_max)[None, :]
    left_arr[xs_l >= (rxs[:, None] - 2)] = bg
    left_padded = np.concatenate([left_arr, pad_strip], axis=1)

    return Image.fromarray(right_padded), rx_min - pad, Image.fromarray(left_padded), 0, y_crop_top


def extract_crop_alto_boxes(
    alto_xml: str,
    *,
    x_off: int,
    y_off: int,
    col_label: str,
) -> List[Dict[str, Any]]:
    """Extract lines from a single-column cropped ALTO XML, translating coordinates back
    into full-page pixel space and sorting top-to-bottom."""
    root = ET.fromstring(alto_xml)
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0][1:]
    tl_tag = f"{{{ns}}}TextLine" if ns else "TextLine"
    str_tag = f"{{{ns}}}String" if ns else "String"

    out: List[Dict[str, Any]] = []
    for tl in root.iter(tl_tag):
        hpos = int(float(tl.get("HPOS", "0"))) + x_off
        width = int(float(tl.get("WIDTH", "0")))
        vpos = int(float(tl.get("VPOS", "0"))) + y_off
        height = int(float(tl.get("HEIGHT", "0")))
        text = " ".join(s.get("CONTENT", "") for s in tl.iter(str_tag)).strip()
        if text:
            out.append({"x": hpos, "y": vpos, "w": width, "h": height, "col": col_label, "text": text})
    out.sort(key=lambda b: b["y"])
    return out


def extract_ordered_alto_boxes(
    alto_xml: str,
    *,
    full_width_ratio: float = 0.6,
) -> List[Dict[str, Any]]:
    """Extract text lines with bounding boxes from Kraken ALTO XML in RTL two-column order
    (right column top-to-bottom, then left column top-to-bottom), matching
    Zenodo 24615674 `column_order.py` and `syriac_norm.order_alto_columns()`."""
    root = ET.fromstring(alto_xml)
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0][1:]
    tl_tag = f"{{{ns}}}TextLine" if ns else "TextLine"
    str_tag = f"{{{ns}}}String" if ns else "String"

    items: List[Tuple[int, int, int, int, str]] = []
    for tl in root.iter(tl_tag):
        hpos = int(float(tl.get("HPOS", "0")))
        width = int(float(tl.get("WIDTH", "0")))
        vpos = int(float(tl.get("VPOS", "0")))
        height = int(float(tl.get("HEIGHT", "0")))
        text = " ".join(s.get("CONTENT", "") for s in tl.iter(str_tag)).strip()
        if text:
            items.append((hpos, width, vpos, height, text))

    if not items:
        return []

    left = min(x for x, _, _, _, _ in items)
    right = max(x + w for x, w, _, _, _ in items)
    span = max(right - left, 1)
    mid = (left + right) / 2.0

    full = sorted((it for it in items if it[1] > full_width_ratio * span), key=lambda it: it[2])
    cols = [it for it in items if it[1] <= full_width_ratio * span]

    ordered: List[Dict[str, Any]] = []
    top = -1
    for bottom in [it[2] for it in full] + [10**9]:
        band = [it for it in cols if top <= it[2] < bottom]
        # Right column first (RTL book layout), top-to-bottom
        for it in sorted((x for x in band if x[0] + x[1] / 2.0 >= mid), key=lambda x: x[2]):
            ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "right", "text": it[4]})
        for it in sorted((x for x in band if x[0] + x[1] / 2.0 < mid), key=lambda x: x[2]):
            ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "left", "text": it[4]})
        for it in full:
            if it[2] == bottom:
                ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "full", "text": it[4]})
        top = bottom
    return ordered


def checkpoint_path(pages_dir: Path, pdf_page: int) -> Path:
    return pages_dir / f"p{pdf_page:04d}.json"


def is_valid_checkpoint(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(obj, dict) and isinstance(obj.get("lines"), list) and "pdf_page" in obj
    except (OSError, ValueError):
        return False


def render_pdf_page(pdf_path: Path, pdf_page: int, dpi: int, img_path: Path) -> Path:
    """Render a single PDF page to PNG atomically using pdftoppm."""
    if img_path.is_file() and img_path.stat().st_size > 0:
        return img_path
    img_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_prefix = img_path.parent / f".tmp_{img_path.stem}_{os.getpid()}"
    tmp_png = Path(f"{tmp_prefix}.png")
    try:
        subprocess.run(
            [
                "pdftoppm",
                "-png",
                "-r",
                str(dpi),
                "-f",
                str(pdf_page),
                "-l",
                str(pdf_page),
                "-singlefile",
                str(pdf_path),
                str(tmp_prefix),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        os.replace(tmp_png, img_path)
    finally:
        if tmp_png.exists():
            try:
                tmp_png.unlink()
            except OSError:
                pass
    return img_path


def atomic_write_json(dest: Path, payload: Dict[str, Any]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    data = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, dest)


def parse_page_list(
    vol_cfg: Dict[str, Any],
    start_page: Optional[int],
    end_page: Optional[int],
    explicit_pages: Optional[str],
) -> List[int]:
    if explicit_pages:
        out: List[int] = []
        for part in explicit_pages.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                a, b = part.split("-", 1)
                out.extend(range(int(a), int(b) + 1))
            else:
                out.append(int(part))
        return sorted(set(out))
    s = vol_cfg["default_start"] if start_page is None else start_page
    e = vol_cfg["default_end"] if end_page is None else end_page
    return list(range(s, e + 1))


def shard_pages(pages: Sequence[int], workers: int) -> List[List[int]]:
    """Interleave pages across workers for even load balancing."""
    w = max(1, min(workers, len(pages)))
    shards: List[List[int]] = [[] for _ in range(w)]
    for idx, p in enumerate(pages):
        shards[idx % w].append(p)
    return shards


def run_worker(
    *,
    worker_id: int,
    volume: str,
    pdf_path: Path,
    model_path: Path,
    out_dir: Path,
    pages: Sequence[int],
    dpi: int,
    threads: int,
    keep_images: bool,
    force: bool,
) -> int:
    """In-process Kraken 7.2 worker loop. Loads segmentation + recognition models once
    and processes assigned pages sequentially with atomic JSON checkpoints."""
    try:
        os.nice(19)
    except OSError:
        pass

    import torch
    from importlib import resources
    from threadpoolctl import threadpool_limits
    from kraken import serialization
    from kraken.configs import RecognitionInferenceConfig, SegmentationInferenceConfig
    from kraken.lib.util import open_image
    from kraken.tasks import RecognitionTaskModel, SegmentationTaskModel

    torch.set_num_threads(threads)
    t_load0 = time.perf_counter()
    seg_model_path = Path(resources.files("kraken").joinpath("blla.mlmodel"))
    seg_model = SegmentationTaskModel.load_model(seg_model_path)
    rec_model = RecognitionTaskModel.load_model(model_path)
    t_load = time.perf_counter() - t_load0

    seg_cfg = SegmentationInferenceConfig(
        text_direction="horizontal-rl",
        accelerator="cpu",
        device=1,
        num_threads=threads,
    )
    rec_cfg = RecognitionInferenceConfig(
        bidi_reordering="R",
        accelerator="cpu",
        device=1,
        batch_size=1,
        num_line_workers=0,
        num_threads=threads,
    )

    vol_cfg = VOLUMES[volume]
    pages_dir = out_dir / "pages"
    images_dir = out_dir / "images"
    pages_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)

    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    print(
        f"[W{worker_id}] loaded models in {t_load:.2f}s (threads={threads}, rss={rss_mb:.0f}MB), "
        f"assigned {len(pages)} pages",
        flush=True,
    )

    done = 0
    total = len(pages)
    t_start = time.perf_counter()

    with threadpool_limits(limits=threads):
        for pdf_page in pages:
            ckpt = checkpoint_path(pages_dir, pdf_page)
            if not force and is_valid_checkpoint(ckpt):
                done += 1
                continue

            t0 = time.perf_counter()
            img_path = images_dir / f"p{pdf_page:04d}.png"
            render_pdf_page(pdf_path, pdf_page, dpi, img_path)
            t_render = time.perf_counter() - t0

            im = open_image(str(img_path))
            img_w, img_h = im.size
            rule = find_column_rule(im)

            t1 = time.perf_counter()
            if rule is not None:
                right_im, rx_off, left_im, lx_off, y_crop_top = split_columns_along_rule(im, rule)

                t_seg = 0.0
                t_rec = 0.0
                boxes: List[Dict[str, Any]] = []
                for col_label, crop_im, x_off in (
                    ("right", right_im, rx_off),
                    ("left", left_im, lx_off),
                ):
                    ts0 = time.perf_counter()
                    bounds = seg_model.predict(im=crop_im, config=seg_cfg)
                    t_seg += time.perf_counter() - ts0
                    tr0 = time.perf_counter()
                    preds = list(rec_model.predict(im=crop_im, segmentation=bounds, config=rec_cfg))
                    t_rec += time.perf_counter() - tr0
                    results = dataclasses.replace(bounds, lines=preds, imagename=str(img_path))
                    alto = serialization.serialize(
                        results=results,
                        image_size=crop_im.size,
                        writing_mode="horizontal-tb",
                        template="alto",
                        template_source="native",
                    )
                    boxes.extend(
                        extract_crop_alto_boxes(
                            alto, x_off=x_off, y_off=y_crop_top, col_label=col_label
                        )
                    )
                mode = "rule_split"
            else:
                bounds = seg_model.predict(im=im, config=seg_cfg)
                t_seg = time.perf_counter() - t1

                t2 = time.perf_counter()
                preds = list(rec_model.predict(im=im, segmentation=bounds, config=rec_cfg))
                t_rec = time.perf_counter() - t2

                results = dataclasses.replace(bounds, lines=preds, imagename=str(img_path))
                alto = serialization.serialize(
                    results=results,
                    image_size=im.size,
                    writing_mode="horizontal-tb",
                    template="alto",
                    template_source="native",
                )
                boxes = extract_ordered_alto_boxes(alto)
                mode = "full_page"

            ordered_lines = [b["text"] for b in boxes]
            elapsed = time.perf_counter() - t0

            # Flag any unexpected full-width line inside the body area (possible cross-column merge)
            merged_warnings = [
                b
                for b in boxes
                if b["col"] == "full" and (0.14 * img_h) < b["y"] < (0.88 * img_h) and len(b["text"]) > 35
            ]

            payload: Dict[str, Any] = {
                "volume": volume,
                "source_id": vol_cfg["source_id"],
                "pdf_page": pdf_page,
                "printed_page": pdf_page - vol_cfg["page_offset"] if vol_cfg["page_offset"] else None,
                "dpi": dpi,
                "image_size": [img_w, img_h],
                "ocr_mode": mode,
                "column_rule": rule,
                "elapsed_sec": round(elapsed, 2),
                "render_sec": round(t_render, 2),
                "seg_sec": round(t_seg, 2),
                "rec_sec": round(t_rec, 2),
                "model_sha256": MODEL_SHA256,
                "line_count": len(boxes),
                "syriac_chars": sn.syriac_char_count("\n".join(ordered_lines)),
                "merged_line_warnings": len(merged_warnings),
                "lines": boxes,
                "ordered_text": "\n".join(ordered_lines),
            }
            atomic_write_json(ckpt, payload)

            if not keep_images:
                try:
                    img_path.unlink()
                except OSError:
                    pass

            done += 1
            rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
            avg = (time.perf_counter() - t_start) / max(done, 1)
            rem_min = (total - done) * avg / 60.0
            warn_s = f" WARN_MERGED={len(merged_warnings)}" if merged_warnings else ""
            print(
                f"[W{worker_id}] p{pdf_page:04d} ({done}/{total}) "
                f"{elapsed:5.1f}s (rnd={t_render:.1f} seg={t_seg:.1f} rec={t_rec:.1f}) "
                f"lines={len(boxes):2d} rss={rss_mb:.0f}MB eta={rem_min:.1f}m{warn_s}",
                flush=True,
            )

    print(f"[W{worker_id}] finished {done}/{total} pages", flush=True)
    return 0


def find_kraken_python(data_dir: Path) -> Path:
    cand = data_dir / "venv-kraken" / "bin" / "python"
    if cand.exists():
        return cand
    return Path(sys.executable)


def run_coordinator(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
    vol_cfg = VOLUMES[args.volume]
    pdf_path = data_dir / "raw" / vol_cfg["pdf_file"]
    model_path = data_dir / MODEL_REL
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else (data_dir / "ocr-out" / vol_cfg["out_subdir"])
    pages_dir = out_dir / "pages"
    dpi = args.dpi or vol_cfg["dpi"]

    if not pdf_path.is_file():
        raise SystemExit(f"Missing PDF: {pdf_path}")
    if not model_path.is_file():
        raise SystemExit(f"Missing Kraken model: {model_path}")

    all_pages = parse_page_list(vol_cfg, args.start_page, args.end_page, args.pages)
    todo = [p for p in all_pages if args.force or not is_valid_checkpoint(checkpoint_path(pages_dir, p))]

    print(
        f"Mosul OCR ({args.volume}: {vol_cfg['pdf_file']}): "
        f"{len(all_pages)} target pages, {len(all_pages) - len(todo)} already checkpointed, {len(todo)} to run",
        flush=True,
    )
    print(f"Output dir: {out_dir}", flush=True)

    if not todo:
        print("All target pages already checkpointed. Nothing to do.", flush=True)
        return 0

    kraken_py = find_kraken_python(data_dir)
    shards = shard_pages(todo, args.workers)
    print(
        f"Launching {len(shards)} worker(s) x {args.threads} threads via {kraken_py}",
        flush=True,
    )

    t0 = time.perf_counter()
    procs: List[Tuple[int, subprocess.Popen]] = []
    for wid, shard in enumerate(shards):
        env = os.environ.copy()
        env["OMP_NUM_THREADS"] = str(args.threads)
        env["MKL_NUM_THREADS"] = str(args.threads)
        env["OPENBLAS_NUM_THREADS"] = str(args.threads)
        env["VECLIB_MAXIMUM_THREADS"] = str(args.threads)
        env["NUMEXPR_NUM_THREADS"] = str(args.threads)
        env["SYRPESHITTA_DATA"] = str(data_dir)

        cmd = [
            str(kraken_py),
            str(Path(__file__).resolve()),
            "--worker-mode",
            "--worker-id",
            str(wid),
            "--volume",
            args.volume,
            "--data-dir",
            str(data_dir),
            "--out-dir",
            str(out_dir),
            "--dpi",
            str(dpi),
            "--threads",
            str(args.threads),
            "--pages",
            ",".join(str(p) for p in shard),
        ]
        if args.keep_images:
            cmd.append("--keep-images")
        else:
            cmd.append("--no-keep-images")
        if args.force:
            cmd.append("--force")

        proc = subprocess.Popen(cmd, env=env)
        procs.append((wid, proc))

    failed = []
    for wid, proc in procs:
        rc = proc.wait()
        if rc != 0:
            failed.append((wid, rc))

    elapsed = time.perf_counter() - t0
    done_now = sum(1 for p in all_pages if is_valid_checkpoint(checkpoint_path(pages_dir, p)))
    print(
        f"Run finished in {elapsed/60.0:.2f} min: {done_now}/{len(all_pages)} pages checkpointed.",
        flush=True,
    )
    if failed:
        print(f"ERROR: worker failures: {failed}", file=sys.stderr, flush=True)
        return 1
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Checkpointed multi-worker Kraken 7.2 OCR for Mosul Peshitta.")
    ap.add_argument("--volume", choices=sorted(VOLUMES.keys()), default="vol3", help="Mosul volume (default: vol3)")
    ap.add_argument("--start-page", type=int, default=None, help="1-based start PDF page")
    ap.add_argument("--end-page", type=int, default=None, help="1-based end PDF page (inclusive)")
    ap.add_argument("--pages", type=str, default=None, help="Explicit comma-separated pages/ranges (e.g. 13,17,438-440)")
    ap.add_argument("--workers", type=int, default=2, help="Parallel worker processes (default: 2)")
    ap.add_argument("--threads", type=int, default=6, help="CPU threads per worker (default: 6)")
    ap.add_argument("--dpi", type=int, default=None, help="Render DPI (default: 300)")
    ap.add_argument("--data-dir", type=str, default=None, help="Data root (default: $SYRPESHITTA_DATA or .data)")
    ap.add_argument("--out-dir", type=str, default=None, help="Output dir (default: <data>/ocr-out/mosul-<vol>)")
    ap.add_argument("--keep-images", dest="keep_images", action="store_true", default=True, help="Keep rendered 300-DPI PNGs (default)")
    ap.add_argument("--no-keep-images", dest="keep_images", action="store_false", help="Delete PNG after checkpointing JSON")
    ap.add_argument("--force", action="store_true", help="Re-OCR pages even if valid checkpoint exists")
    ap.add_argument("--worker-mode", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--worker-id", type=int, default=0, help=argparse.SUPPRESS)
    return ap


def main(argv: Sequence[str]) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    if args.worker_mode:
        data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
        vol_cfg = VOLUMES[args.volume]
        pdf_path = data_dir / "raw" / vol_cfg["pdf_file"]
        model_path = data_dir / MODEL_REL
        out_dir = Path(args.out_dir).expanduser() if args.out_dir else (data_dir / "ocr-out" / vol_cfg["out_subdir"])
        dpi = args.dpi or vol_cfg["dpi"]
        pages = parse_page_list(vol_cfg, args.start_page, args.end_page, args.pages)
        return run_worker(
            worker_id=args.worker_id,
            volume=args.volume,
            pdf_path=pdf_path,
            model_path=model_path,
            out_dir=out_dir,
            pages=pages,
            dpi=dpi,
            threads=args.threads,
            keep_images=args.keep_images,
            force=args.force,
        )
    return run_coordinator(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
