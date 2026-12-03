#!/usr/bin/env python3
"""GPU-accelerated Kraken 7.2 OCR runner for Mosul Peshitta (Vols. 1–3) on Google Colab.

Produces byte-for-byte schema-compatible per-page JSON checkpoints (`pages/pNNNN.json`)
identical to `pipelines/syriac-peshitta/ocr_mosul.py`, using CUDA GPU inference (`batch_size=32`)
plus background `pdftoppm` prefetching so the GPU stays saturated.

Downloads pinned, SHA-256-verified Pure PD Mosul PDFs from Internet Archive and the
Apache-2.0 Mosul East Syriac model (`10.5281/zenodo.24615674`) directly on the Colab VM,
then packs all JSON checkpoints into `/content/<vol>_p<start>_<end>.tar.gz`.

Colab VM one-time bootstrap (NOTE the `safetensors>=0.8.0` fix required on Colab,
whose preinstalled older `safetensors` cannot load Kraken 7.2 `.safetensors` weights):

    !apt-get -qq update && apt-get -qq install -y poppler-utils
    !pip install -q -U "safetensors>=0.8.0" "kraken>=7.2.0"

Usage (via `colab exec` or `colab run`):
    python3 colab_mosul_gpu.py --volume vol2 --start-page 13 --end-page 691

For multi-script, multi-book, auto-sharded orchestration across 2 Colab GPU VMs,
see `pipelines/cloud-ocr/` (`colab_orchestrator.py` + `colab_worker.py`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

USER_AGENT = "andcross-fetch/1.0 (+https://andcross.studio)"

# Live Colab fix: Colab's preinstalled safetensors is too old for Kraken 7.2 weights.
COLAB_BOOTSTRAP_PKGS = ('safetensors>=0.8.0', 'kraken>=7.2.0')

MODEL_SPEC = {
    "file": "mosul_east_syriac.safetensors",
    "url": "https://zenodo.org/api/records/24615674/files/mosul_east_syriac.safetensors/content",
    "sha256": "d66d691cbe0b0668df022ede2ccfc1c00186fd652a8a669b653ea382ddf953ce",
}

VOLUMES: Dict[str, Dict[str, Any]] = {
    "vol1": {
        "source_id": "mosul-1887-ot1-pdf",
        "pdf_file": "bibliasacrajuxta01unse.pdf",
        "url": "https://archive.org/download/bibliasacrajuxta01unse/bibliasacrajuxta01unse.pdf",
        "sha256": "37efd5760f6fd082ad6910bea937a2b5f7c01a37ba7f2b7aee79634befdc3a3c",
        "out_subdir": "mosul-vol1-ot",
        "default_start": 19,
        "default_end": 728,
        "page_offset": 18,
        "dpi": 300,
    },
    "vol2": {
        "source_id": "mosul-1888-ot2-pdf",
        "pdf_file": "bibliasacrajuxta02unse.pdf",
        "url": "https://archive.org/download/bibliasacrajuxta02unse/bibliasacrajuxta02unse.pdf",
        "sha256": "d90169a8033de09ce3d95796db9746ae9876e13dc9c8897704f237489025b719",
        "out_subdir": "mosul-vol2-ot",
        "default_start": 13,
        "default_end": 691,
        "page_offset": 12,
        "dpi": 300,
    },
    "vol3": {
        "source_id": "mosul-1891-nt-pdf",
        "pdf_file": "bibliasacrajuxta03unse.pdf",
        "url": "https://archive.org/download/bibliasacrajuxta03unse/bibliasacrajuxta03unse.pdf",
        "sha256": "74a1cd620497df771d410fbb7da1484339b5d084f2c1e1861de0cd01708f58c6",
        "out_subdir": "mosul-vol3-nt",
        "default_start": 13,
        "default_end": 440,
        "page_offset": 12,
        "dpi": 300,
    },
}


def syriac_char_count(text: str) -> int:
    return sum(1 for ch in text if "\u0700" <= ch <= "\u074f")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def download_verified(url: str, dest: Path, expected_sha256: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and sha256_file(dest) == expected_sha256:
        print(f"[fetch] cached & verified: {dest.name}", flush=True)
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"[fetch] downloading {dest.name} ...", flush=True)
    t0 = time.perf_counter()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
        total = 0
        while True:
            buf = resp.read(1 << 20)
            if not buf:
                break
            out.write(buf)
            total += len(buf)
    got = sha256_file(tmp)
    if got != expected_sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch for {dest.name}: got {got}, expected {expected_sha256}")
    os.replace(tmp, dest)
    print(f"[fetch] verified {dest.name} ({total / 1e6:.1f} MB in {time.perf_counter() - t0:.1f}s)", flush=True)
    return dest


def find_column_rule(im: Any) -> Optional[Dict[str, Any]]:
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


def split_columns_along_rule(im: Any, rule: Dict[str, Any]) -> Tuple[Any, int, Any, int, int]:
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


def extract_crop_alto_boxes(alto_xml: str, *, x_off: int, y_off: int, col_label: str) -> List[Dict[str, Any]]:
    root = ET.fromstring(alto_xml)
    ns = root.tag.split("}")[0][1:] if root.tag.startswith("{") else ""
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


def extract_ordered_alto_boxes(alto_xml: str, *, full_width_ratio: float = 0.6) -> List[Dict[str, Any]]:
    root = ET.fromstring(alto_xml)
    ns = root.tag.split("}")[0][1:] if root.tag.startswith("{") else ""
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
        for it in sorted((x for x in band if x[0] + x[1] / 2.0 >= mid), key=lambda x: x[2]):
            ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "right", "text": it[4]})
        for it in sorted((x for x in band if x[0] + x[1] / 2.0 < mid), key=lambda x: x[2]):
            ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "left", "text": it[4]})
        for it in full:
            if it[2] == bottom:
                ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "full", "text": it[4]})
        top = bottom
    return ordered


def render_pdf_page(pdf_path: Path, pdf_page: int, dpi: int, img_path: Path) -> Tuple[Path, float]:
    t0 = time.perf_counter()
    if img_path.is_file() and img_path.stat().st_size > 0:
        return img_path, 0.0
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
        tmp_png.unlink(missing_ok=True)
    return img_path, time.perf_counter() - t0


def is_valid_checkpoint(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(obj, dict) and isinstance(obj.get("lines"), list) and "pdf_page" in obj
    except (OSError, ValueError):
        return False


def atomic_write_json(dest: Path, payload: Dict[str, Any]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, dest)


def main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--volume", choices=sorted(VOLUMES.keys()), required=True)
    ap.add_argument("--start-page", type=int, default=None)
    ap.add_argument("--end-page", type=int, default=None)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--work-dir", type=str, default="/content/mosul-ocr")
    ap.add_argument("--out-tar", type=str, default=None)
    ap.add_argument("--prefetch", type=int, default=8)
    args = ap.parse_args(argv)

    import torch
    from importlib import resources
    from kraken import serialization
    from kraken.configs import RecognitionInferenceConfig, SegmentationInferenceConfig
    from kraken.lib.util import open_image
    from kraken.tasks import RecognitionTaskModel, SegmentationTaskModel

    has_cuda = torch.cuda.is_available()
    accel = "gpu" if has_cuda else "cpu"
    dev_name = torch.cuda.get_device_name(0) if has_cuda else "CPU"
    print(f"[gpu] accelerator={accel} device={dev_name} torch={torch.__version__}", flush=True)

    vol_cfg = VOLUMES[args.volume]
    work_dir = Path(args.work_dir)
    model_path = download_verified(MODEL_SPEC["url"], work_dir / "models" / MODEL_SPEC["file"], MODEL_SPEC["sha256"])
    pdf_path = download_verified(vol_cfg["url"], work_dir / "raw" / vol_cfg["pdf_file"], vol_cfg["sha256"])

    pages_dir = work_dir / "out" / vol_cfg["out_subdir"] / "pages"
    images_dir = work_dir / "tmp_images" / vol_cfg["out_subdir"]
    pages_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)

    s = vol_cfg["default_start"] if args.start_page is None else args.start_page
    e = vol_cfg["default_end"] if args.end_page is None else args.end_page
    all_pages = list(range(s, e + 1))
    todo = [p for p in all_pages if not is_valid_checkpoint(pages_dir / f"p{p:04d}.json")]
    print(f"[plan] {args.volume} pp. {s}..{e}: {len(all_pages)} total, {len(todo)} remaining", flush=True)

    if todo:
        t_load0 = time.perf_counter()
        seg_model_path = Path(resources.files("kraken").joinpath("blla.mlmodel"))
        seg_model = SegmentationTaskModel.load_model(seg_model_path)
        rec_model = RecognitionTaskModel.load_model(model_path)
        print(f"[model] loaded in {time.perf_counter() - t_load0:.2f}s", flush=True)

        seg_cfg = SegmentationInferenceConfig(
            text_direction="horizontal-rl",
            accelerator=accel,
            device=1,
            precision="32-true",
        )
        rec_cfg = RecognitionInferenceConfig(
            bidi_reordering="R",
            accelerator=accel,
            device=1,
            batch_size=args.batch_size if has_cuda else 1,
            num_line_workers=2 if has_cuda else 0,
            precision="32-true",
        )

        dpi = vol_cfg["dpi"]
        t_start = time.perf_counter()
        done = 0
        total = len(todo)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            inflight: Dict[int, concurrent.futures.Future] = {}
            next_idx = 0

            def refill() -> None:
                nonlocal next_idx
                while len(inflight) < args.prefetch and next_idx < len(todo):
                    p = todo[next_idx]
                    next_idx += 1
                    inflight[p] = pool.submit(render_pdf_page, pdf_path, p, dpi, images_dir / f"p{p:04d}.png")

            refill()
            for pdf_page in todo:
                fut = inflight.pop(pdf_page)
                refill()

                t0 = time.perf_counter()
                img_path, t_render = fut.result()
                im = open_image(str(img_path))
                img_w, img_h = im.size
                rule = find_column_rule(im)

                t1 = time.perf_counter()
                if rule is not None:
                    right_im, rx_off, left_im, lx_off, y_crop_top = split_columns_along_rule(im, rule)
                    t_seg = 0.0
                    t_rec = 0.0
                    boxes: List[Dict[str, Any]] = []
                    for col_label, crop_im, x_off in (("right", right_im, rx_off), ("left", left_im, lx_off)):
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
                        boxes.extend(extract_crop_alto_boxes(alto, x_off=x_off, y_off=y_crop_top, col_label=col_label))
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
                merged_warnings = [
                    b
                    for b in boxes
                    if b["col"] == "full" and (0.14 * img_h) < b["y"] < (0.88 * img_h) and len(b["text"]) > 35
                ]
                payload: Dict[str, Any] = {
                    "volume": args.volume,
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
                    "model_sha256": MODEL_SPEC["sha256"],
                    "line_count": len(boxes),
                    "syriac_chars": syriac_char_count("\n".join(ordered_lines)),
                    "merged_line_warnings": len(merged_warnings),
                    "lines": boxes,
                    "ordered_text": "\n".join(ordered_lines),
                }
                atomic_write_json(pages_dir / f"p{pdf_page:04d}.json", payload)
                img_path.unlink(missing_ok=True)

                done += 1
                if done == 1 or done % 10 == 0 or done == total:
                    avg = (time.perf_counter() - t_start) / done
                    eta_m = (total - done) * avg / 60.0
                    print(
                        f"[GPU] p{pdf_page:04d} ({done}/{total}) {elapsed:4.2f}s "
                        f"(seg={t_seg:.2f} rec={t_rec:.2f}) lines={len(boxes):2d} "
                        f"avg={avg:.2f}s/p eta={eta_m:.1f}m",
                        flush=True,
                    )

    out_tar = Path(args.out_tar) if args.out_tar else Path(f"/content/{vol_cfg['out_subdir']}_p{s}_{e}.tar.gz")
    out_tar.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_tar, "w:gz") as tf:
        for p in all_pages:
            fp = pages_dir / f"p{p:04d}.json"
            if fp.is_file():
                tf.add(fp, arcname=fp.name)
    print(f"[done] packed {out_tar} ({out_tar.stat().st_size / 1e6:.2f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
