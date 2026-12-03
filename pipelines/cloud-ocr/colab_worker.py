#!/usr/bin/env python3
"""Unified multi-script Cloud GPU OCR worker for Google Colab (and local dry-runs).

Supports three commercial-clean (Apache-2.0 / CC-BY-4.0) engine profiles:
  - `kraken-syriac`   : Kraken 7.2 GPU + Apache-2.0 Mosul East Syriac model
                        (`10.5281/zenodo.24615674`), byte-compatible with
                        `pipelines/syriac-peshitta/ocr_mosul.py` per-page JSON schema,
                        plus optional Tesseract `tessdata_best` (`syr+eng+grc`)
                        hybrid pass for bilingual lexicons (e.g. Jennings 1926).
  - `latin-print`     : Kraken 7.2 GPU + CC-BY-4.0 CATMuS-Print Large model
                        (`10.5281/zenodo.10592716`) for 16th–20th c. Latin editions
                        + optional Tesseract `tessdata_best` (`lat+eng`) hybrid/fallback.
  - `polytonic-greek` : Kraken 7.2 GPU + CC-BY-4.0 CLLG Polytonic Greek v3 model
                        (`10.5281/zenodo.23999544`, trained on polytonic Greek + Latin
                        critical editions like Migne PG) + optional Tesseract
                        `tessdata_best` (`grc+lat+eng`) hybrid/fallback.

Features:
  - Multi-worker GPU execution on high-VRAM VMs (`--gpu-workers auto`: 1 on T4,
    2 on L4 / 24 GB, 3 on A100 40 GB, 4 on A100/H100 80 GB).
  - Background `pdftoppm` / IIIF canvas prefetching so the GPU stays saturated.
  - Atomic per-page JSON checkpoints (`pages/pNNNN.json`), full resumability,
    and automatic `.tar.gz` archive packing.
  - Supports both Internet Archive PDFs (SHA-256 / SHA-1 / size verified) and
    IIIF v2 manifests (e.g., Bavarian State Library MDZ `bsb10634931`).

Colab VM one-time bootstrap (codified in `--bootstrap`):
    apt-get -qq update && apt-get -qq install -y poppler-utils tesseract-ocr
    pip install -q -U "safetensors>=0.8.0" "kraken>=7.2.0"

Note: Upgrading `safetensors>=0.8.0` is required on Google Colab, whose preinstalled
older `safetensors` wheel fails when loading Kraken 7.2 `.safetensors` checkpoints.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import hashlib
import json
import multiprocessing as mp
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
HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "manifest.json"
COLAB_PIP_PACKAGES = ("safetensors>=0.8.0", "kraken>=7.2.0")


# ---------------------------------------------------------------------------
# Pure-stdlib script character metrics & checksum helpers
# ---------------------------------------------------------------------------


def syriac_char_count(text: str) -> int:
    return sum(1 for ch in text if "\u0700" <= ch <= "\u074f")


def greek_char_count(text: str) -> int:
    return sum(
        1
        for ch in text
        if ("\u0370" <= ch <= "\u03ff") or ("\u1f00" <= ch <= "\u1fff")
    )


def latin_char_count(text: str) -> int:
    return sum(
        1
        for ch in text
        if ("A" <= ch <= "Z")
        or ("a" <= ch <= "z")
        or ("\u00c0" <= ch <= "\u024f")
    )


def hash_file(path: Path, algorithm: str = "sha256") -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_file_integrity(
    path: Path,
    *,
    expected_sha256: Optional[str] = None,
    expected_sha1: Optional[str] = None,
    expected_md5: Optional[str] = None,
    expected_bytes: Optional[int] = None,
) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    if expected_bytes is not None and path.stat().st_size != expected_bytes:
        return False
    if expected_sha256 is not None and hash_file(path, "sha256") != expected_sha256:
        return False
    if expected_sha1 is not None and hash_file(path, "sha1") != expected_sha1:
        return False
    if expected_md5 is not None and hash_file(path, "md5") != expected_md5:
        return False
    return True


def download_verified(
    url: str,
    dest: Path,
    *,
    expected_sha256: Optional[str] = None,
    expected_sha1: Optional[str] = None,
    expected_md5: Optional[str] = None,
    expected_bytes: Optional[int] = None,
    timeout: int = 300,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if verify_file_integrity(
        dest,
        expected_sha256=expected_sha256,
        expected_sha1=expected_sha1,
        expected_md5=expected_md5,
        expected_bytes=expected_bytes,
    ):
        print(f"[fetch] cached & verified: {dest.name}", flush=True)
        return dest

    tmp = dest.with_suffix(dest.suffix + f".part.{os.getpid()}")
    print(f"[fetch] downloading {dest.name} ...", flush=True)
    t0 = time.perf_counter()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as out:
            total = 0
            while True:
                buf = resp.read(1 << 20)
                if not buf:
                    break
                out.write(buf)
                total += len(buf)
        if not verify_file_integrity(
            tmp,
            expected_sha256=expected_sha256,
            expected_sha1=expected_sha1,
            expected_md5=expected_md5,
            expected_bytes=expected_bytes,
        ):
            raise RuntimeError(
                f"Integrity verification failed for {dest.name} (downloaded {total} bytes)"
            )
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    print(
        f"[fetch] verified {dest.name} ({total / 1e6:.1f} MB in {time.perf_counter() - t0:.1f}s)",
        flush=True,
    )
    return dest


# ---------------------------------------------------------------------------
# Checkpoint & multi-worker page partitioning helpers
# ---------------------------------------------------------------------------


def is_valid_checkpoint(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return (
            isinstance(obj, dict)
            and isinstance(obj.get("lines"), list)
            and isinstance(obj.get("pdf_page"), int)
        )
    except (OSError, ValueError):
        return False


def atomic_write_json(dest: Path, payload: Dict[str, Any]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, dest)


def recommend_gpu_workers(vram_gb: float, requested: str = "auto") -> int:
    """Choose concurrent Kraken GPU worker processes based on available VRAM."""
    if requested != "auto":
        n = int(requested)
        if n < 1:
            raise ValueError(f"--gpu-workers must be >= 1, got {n}")
        return n
    if vram_gb >= 70.0:
        return 4
    if vram_gb >= 35.0:
        return 3
    if vram_gb >= 20.0:
        return 2
    return 1


def partition_pages_for_workers(pages: Sequence[int], num_workers: int) -> List[List[int]]:
    """Evenly stride-partition pages across local GPU workers to balance dense/blank pages."""
    if num_workers <= 1 or len(pages) <= 1:
        return [list(pages)] if pages else []
    buckets: List[List[int]] = [[] for _ in range(min(num_workers, len(pages)))]
    for idx, page in enumerate(pages):
        buckets[idx % len(buckets)].append(page)
    return [b for b in buckets if b]


def pack_checkpoints_tar(pages_dir: Path, all_pages: Sequence[int], out_tar: Path) -> Tuple[Path, int]:
    out_tar.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_tar.with_name(f".{out_tar.name}.tmp.{os.getpid()}")
    packed = 0
    try:
        with tarfile.open(tmp, "w:gz") as tf:
            for p in all_pages:
                fp = pages_dir / f"p{p:04d}.json"
                if is_valid_checkpoint(fp):
                    tf.add(fp, arcname=fp.name)
                    packed += 1
        os.replace(tmp, out_tar)
    finally:
        tmp.unlink(missing_ok=True)
    return out_tar, packed


# ---------------------------------------------------------------------------
# ALTO XML box extraction (RTL + LTR, single-column + two-column)
# ---------------------------------------------------------------------------


def extract_crop_alto_boxes(
    alto_xml: str,
    *,
    x_off: int,
    y_off: int,
    col_label: str,
) -> List[Dict[str, Any]]:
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


def extract_ordered_alto_boxes(
    alto_xml: str,
    *,
    reading_order: str = "rtl",
    columns: int = 2,
    full_width_ratio: float = 0.6,
) -> List[Dict[str, Any]]:
    """Extract ordered text-line boxes from Kraken ALTO XML.

    - `columns == 1`: pure top-to-bottom reading order (`col = "full"`).
    - `columns == 2` with `reading_order == "rtl"`: right column then left column per band
      (matches `pipelines/syriac-peshitta/ocr_mosul.py` & `colab_mosul_gpu.py`).
    - `columns == 2` with `reading_order == "ltr"`: left column then right column per band
      (Latin / Polytonic Greek / Migne PG / Leonina folios).
    """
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

    if columns <= 1:
        items.sort(key=lambda it: (it[2], it[0]))
        return [
            {"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "full", "text": it[4]}
            for it in items
        ]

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
        right_col = sorted((x for x in band if x[0] + x[1] / 2.0 >= mid), key=lambda x: x[2])
        left_col = sorted((x for x in band if x[0] + x[1] / 2.0 < mid), key=lambda x: x[2])
        first_col, first_lbl, second_col, second_lbl = (
            (right_col, "right", left_col, "left")
            if reading_order == "rtl"
            else (left_col, "left", right_col, "right")
        )
        for it in first_col:
            ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": first_lbl, "text": it[4]})
        for it in second_col:
            ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": second_lbl, "text": it[4]})
        for it in full:
            if it[2] == bottom:
                ordered.append({"x": it[0], "y": it[2], "w": it[1], "h": it[3], "col": "full", "text": it[4]})
        top = bottom
    return ordered


# ---------------------------------------------------------------------------
# Column rule detection & splitting (Mosul Peshitta / two-column prints)
# ---------------------------------------------------------------------------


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

    bg = np.median(
        rgb[y_crop_top:y_crop_bot, max(0, rx_min - 25) : max(1, rx_min - 12)],
        axis=(0, 1),
    ).astype(np.uint8)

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


# ---------------------------------------------------------------------------
# PDF & IIIF page rendering + Tesseract hybrid runner
# ---------------------------------------------------------------------------


def probe_pdf_page_count(pdf_path: Path) -> int:
    res = subprocess.run(
        ["pdfinfo", str(pdf_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    for line in res.stdout.splitlines():
        if line.startswith("Pages:"):
            return int(line.split(":", 1)[1].strip())
    raise RuntimeError(f"Could not determine page count from pdfinfo for {pdf_path}")


def load_iiif_canvas_urls(manifest_url: str) -> List[str]:
    req = urllib.request.Request(manifest_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        doc = json.loads(resp.read().decode("utf-8"))
    urls: List[str] = []
    for seq in doc.get("sequences", []):
        for canvas in seq.get("canvases", []):
            images = canvas.get("images", [])
            if not images:
                continue
            res = images[0].get("resource", {})
            service = res.get("service", {})
            if isinstance(service, list) and service:
                service = service[0]
            svc_id = service.get("@id") if isinstance(service, dict) else None
            if svc_id:
                urls.append(f"{svc_id.rstrip('/')}/full/full/0/default.jpg")
            elif res.get("@id"):
                urls.append(str(res["@id"]))
    return urls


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


def fetch_iiif_page(canvas_url: str, img_path: Path) -> Tuple[Path, float]:
    t0 = time.perf_counter()
    if img_path.is_file() and img_path.stat().st_size > 0:
        return img_path, 0.0
    img_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = img_path.with_name(f".{img_path.name}.part.{os.getpid()}")
    req = urllib.request.Request(canvas_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
            out.write(resp.read())
        os.replace(tmp, img_path)
    finally:
        tmp.unlink(missing_ok=True)
    return img_path, time.perf_counter() - t0


def run_tesseract_page(
    img_path: Path,
    *,
    tessdata_dir: Path,
    langs: Sequence[str],
    psm: int = 3,
) -> Tuple[str, float]:
    t0 = time.perf_counter()
    lang_str = "+".join(langs)
    cmd = [
        "tesseract",
        str(img_path),
        "stdout",
        "--tessdata-dir",
        str(tessdata_dir),
        "-l",
        lang_str,
        "--psm",
        str(psm),
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return res.stdout.strip(), time.perf_counter() - t0


# ---------------------------------------------------------------------------
# Colab VM bootstrap
# ---------------------------------------------------------------------------


def bootstrap_colab_environment() -> None:
    """Install system OCR helpers + Kraken 7.2 with the live `safetensors>=0.8.0` fix."""
    print("[bootstrap] installing poppler-utils and tesseract-ocr ...", flush=True)
    subprocess.run(
        ["bash", "-lc", "apt-get -qq update && apt-get -qq install -y poppler-utils tesseract-ocr"],
        check=True,
    )
    print(f"[bootstrap] upgrading Python OCR packages: {' '.join(COLAB_PIP_PACKAGES)} ...", flush=True)
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "-U", *COLAB_PIP_PACKAGES],
        check=True,
    )


# ---------------------------------------------------------------------------
# GPU Worker Loop (single or multi-process on L4/A100/high-mem)
# ---------------------------------------------------------------------------


def _run_worker_slice(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Execute Kraken (+ optional Tesseract hybrid) OCR for a worker's page slice."""
    import torch
    from importlib import resources
    from kraken import serialization
    from kraken.configs import RecognitionInferenceConfig, SegmentationInferenceConfig
    from kraken.lib.util import open_image
    from kraken.tasks import RecognitionTaskModel, SegmentationTaskModel

    worker_id: int = cfg["worker_id"]
    todo: List[int] = cfg["pages"]
    work: Dict[str, Any] = cfg["work"]
    profile: Dict[str, Any] = cfg["profile"]
    model_meta: Dict[str, Any] = cfg["model_meta"]
    model_path = Path(cfg["model_path"])
    pdf_path = Path(cfg["pdf_path"]) if cfg.get("pdf_path") else None
    iiif_urls: Optional[List[str]] = cfg.get("iiif_urls")
    pages_dir = Path(cfg["pages_dir"])
    images_dir = Path(cfg["images_dir"])
    tessdata_dir = Path(cfg["tessdata_dir"]) if cfg.get("tessdata_dir") else None
    tesseract_hybrid: bool = cfg["tesseract_hybrid"]
    tesseract_only: bool = cfg["tesseract_only"]
    batch_size: int = cfg["batch_size"]
    prefetch: int = cfg["prefetch"]
    dpi: int = int(cfg["dpi"])

    has_cuda = torch.cuda.is_available()
    accel = "gpu" if has_cuda else "cpu"
    text_dir = profile["text_direction"]
    bidi = profile["bidi_reordering"]
    reading_order = "rtl" if text_dir.endswith("rl") else "ltr"
    columns = int(work.get("columns", 1))
    layout_mode = work.get("layout_mode", "single_col")
    use_rule_split = layout_mode == "mosul_rule_split"
    tess_langs = profile.get("hybrid_tesseract_langs", ["eng"])
    tess_psm = 6 if columns == 1 else 3

    seg_model = None
    rec_model = None
    seg_cfg = None
    rec_cfg = None

    if not tesseract_only:
        t_load0 = time.perf_counter()
        seg_model_path = Path(resources.files("kraken").joinpath("blla.mlmodel"))
        seg_model = SegmentationTaskModel.load_model(seg_model_path)
        rec_model = RecognitionTaskModel.load_model(model_path)
        print(
            f"[w{worker_id}] loaded Kraken models ({model_path.name}) in {time.perf_counter() - t_load0:.2f}s",
            flush=True,
        )
        seg_cfg = SegmentationInferenceConfig(
            text_direction=text_dir,
            accelerator=accel,
            device=1,
            precision="32-true",
        )
        rec_cfg = RecognitionInferenceConfig(
            bidi_reordering=bidi,
            accelerator=accel,
            device=1,
            batch_size=batch_size if has_cuda else 1,
            num_line_workers=2 if has_cuda else 0,
            precision="32-true",
        )

    t_start = time.perf_counter()
    done = 0
    total = len(todo)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        inflight: Dict[int, concurrent.futures.Future] = {}
        next_idx = 0

        def submit_page(p: int) -> concurrent.futures.Future:
            if iiif_urls is not None:
                return pool.submit(fetch_iiif_page, iiif_urls[p - 1], images_dir / f"p{p:04d}.jpg")
            assert pdf_path is not None
            return pool.submit(render_pdf_page, pdf_path, p, dpi, images_dir / f"p{p:04d}.png")

        def refill() -> None:
            nonlocal next_idx
            while len(inflight) < prefetch and next_idx < len(todo):
                p = todo[next_idx]
                next_idx += 1
                inflight[p] = submit_page(p)

        refill()
        for pdf_page in todo:
            fut = inflight.pop(pdf_page)
            refill()

            t0 = time.perf_counter()
            img_path, t_render = fut.result()
            im = open_image(str(img_path))
            img_w, img_h = im.size
            rule: Optional[Dict[str, Any]] = None
            t_seg = 0.0
            t_rec = 0.0
            boxes: List[Dict[str, Any]] = []
            tess_text: Optional[str] = None
            t_tess = 0.0

            if tesseract_only:
                assert tessdata_dir is not None
                tess_text, t_tess = run_tesseract_page(
                    img_path, tessdata_dir=tessdata_dir, langs=tess_langs, psm=tess_psm
                )
                boxes = [
                    {"x": 0, "y": idx * 40, "w": img_w, "h": 36, "col": "full", "text": line}
                    for idx, line in enumerate(tess_text.splitlines())
                    if line.strip()
                ]
                mode = "tesseract_only"
            else:
                assert seg_model is not None and rec_model is not None
                if use_rule_split:
                    rule = find_column_rule(im)
                t1 = time.perf_counter()
                if rule is not None:
                    right_im, rx_off, left_im, lx_off, y_crop_top = split_columns_along_rule(im, rule)
                    col_order = (
                        (("right", right_im, rx_off), ("left", left_im, lx_off))
                        if reading_order == "rtl"
                        else (("left", left_im, lx_off), ("right", right_im, rx_off))
                    )
                    for col_label, crop_im, x_off in col_order:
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
                            extract_crop_alto_boxes(alto, x_off=x_off, y_off=y_crop_top, col_label=col_label)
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
                    boxes = extract_ordered_alto_boxes(
                        alto,
                        reading_order=reading_order,
                        columns=columns,
                    )
                    mode = "full_page"

                if tesseract_hybrid and tessdata_dir is not None:
                    tess_text, t_tess = run_tesseract_page(
                        img_path, tessdata_dir=tessdata_dir, langs=tess_langs, psm=tess_psm
                    )
                    mode = f"{mode}+tesseract_hybrid"

            ordered_lines = [b["text"] for b in boxes]
            ordered_text = "\n".join(ordered_lines)
            elapsed = time.perf_counter() - t0
            merged_warnings = [
                b
                for b in boxes
                if b["col"] == "full"
                and columns >= 2
                and (0.14 * img_h) < b["y"] < (0.88 * img_h)
                and len(b["text"]) > 35
            ]

            payload: Dict[str, Any] = {
                "work_id": work["id"],
                "source_id": work["archive_id"],
                "engine_profile": work["engine_profile"],
                "language": work["language"],
                "pdf_page": pdf_page,
                "dpi": dpi,
                "image_size": [img_w, img_h],
                "ocr_mode": mode,
                "column_rule": rule,
                "elapsed_sec": round(elapsed, 2),
                "render_sec": round(t_render, 2),
                "seg_sec": round(t_seg, 2),
                "rec_sec": round(t_rec, 2),
                "model_id": profile["primary_model"],
                "model_sha256": model_meta.get("sha256"),
                "model_md5": model_meta.get("md5"),
                "line_count": len(boxes),
                "syriac_chars": syriac_char_count(ordered_text),
                "greek_chars": greek_char_count(ordered_text),
                "latin_chars": latin_char_count(ordered_text),
                "merged_line_warnings": len(merged_warnings),
                "lines": boxes,
                "ordered_text": ordered_text,
            }
            if tess_text is not None:
                payload["tesseract_sec"] = round(t_tess, 2)
                payload["tesseract_langs"] = "+".join(tess_langs)
                payload["tesseract_text"] = tess_text

            atomic_write_json(pages_dir / f"p{pdf_page:04d}.json", payload)
            img_path.unlink(missing_ok=True)

            done += 1
            if done == 1 or done % 10 == 0 or done == total:
                avg = (time.perf_counter() - t_start) / done
                eta_m = (total - done) * avg / 60.0
                print(
                    f"[w{worker_id}] p{pdf_page:04d} ({done}/{total}) {elapsed:4.2f}s "
                    f"(seg={t_seg:.2f} rec={t_rec:.2f}) lines={len(boxes):2d} "
                    f"avg={avg:.2f}s/p eta={eta_m:.1f}m",
                    flush=True,
                )

    return {"worker_id": worker_id, "pages_done": done, "elapsed_sec": round(time.perf_counter() - t_start, 2)}


# ---------------------------------------------------------------------------
# Manifest loading & CLI entry point
# ---------------------------------------------------------------------------


def load_manifest(path: Path = DEFAULT_MANIFEST) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def find_work(manifest: Dict[str, Any], work_id: str) -> Dict[str, Any]:
    for work in manifest.get("works", []):
        if work.get("id") == work_id:
            return work
    raise KeyError(f"Unknown work id in manifest: {work_id}")


def ensure_tessdata(manifest: Dict[str, Any], langs: Sequence[str], tessdata_dir: Path) -> Path:
    models = manifest["models"]
    for lang in langs:
        key = f"tessdata-best-{lang}"
        if key not in models:
            raise KeyError(f"Missing tessdata model entry in manifest: {key}")
        m = models[key]
        download_verified(
            m["url"],
            tessdata_dir / m["file"],
            expected_sha256=m.get("sha256"),
            expected_md5=m.get("md5"),
            expected_bytes=m.get("bytes"),
        )
    return tessdata_dir


def main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser(description="Unified Multi-Script Cloud GPU OCR Worker")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--work-id", required=True, help="Work ID from manifest.json")
    ap.add_argument("--engine-profile", default=None, help="Override work engine profile")
    ap.add_argument("--start-page", type=int, default=1)
    ap.add_argument("--end-page", type=int, default=None)
    ap.add_argument("--batch-size", type=int, default=None)
    ap.add_argument("--gpu-workers", default="auto", help="Concurrent GPU workers ('auto' or int >= 1)")
    ap.add_argument("--prefetch", type=int, default=8)
    ap.add_argument("--work-dir", type=Path, default=Path("/content/cloud-ocr"))
    ap.add_argument("--out-tar", type=Path, default=None)
    ap.add_argument("--tesseract-hybrid", action="store_true", help="Also run Tesseract tessdata_best pass")
    ap.add_argument("--tesseract-only", action="store_true", help="Use Tesseract tessdata_best without Kraken")
    ap.add_argument("--bootstrap", action="store_true", help="Install Colab apt + pip deps before running")
    ap.add_argument("--dry-run", action="store_true", help="Print resolved execution plan and exit 0")
    args = ap.parse_args(argv)

    manifest = load_manifest(args.manifest)
    work = find_work(manifest, args.work_id)
    profile_name = args.engine_profile or work["engine_profile"]
    profile = manifest["engine_profiles"][profile_name]
    model_meta = manifest["models"][profile["primary_model"]]

    if work.get("layout_mode") == "bilingual_lexicon":
        args.tesseract_hybrid = True

    work_dir = args.work_dir
    pages_dir = work_dir / "out" / work["id"] / "pages"
    images_dir = work_dir / "tmp_images" / work["id"]
    batch_size = args.batch_size or int(profile.get("default_batch_size", 32))
    dpi = int(work.get("dpi", 300))

    end_page = args.end_page or work.get("pages")
    if args.dry_run:
        plan = {
            "work_id": work["id"],
            "title": work["title"],
            "queue": work["queue"],
            "engine_profile": profile_name,
            "primary_model": profile["primary_model"],
            "model_license": model_meta["license"],
            "work_license": work["license"],
            "source_provider": work["source_provider"],
            "url": work["url"],
            "start_page": args.start_page,
            "end_page": end_page,
            "dpi": dpi,
            "batch_size": batch_size,
            "gpu_workers": args.gpu_workers,
            "tesseract_hybrid": args.tesseract_hybrid,
            "tesseract_only": args.tesseract_only,
            "pages_dir": str(pages_dir),
            "out_tar": str(
                args.out_tar
                or Path(f"/content/{work['id']}_p{args.start_page}_{end_page or 'end'}.tar.gz")
            ),
        }
        print(json.dumps(plan, indent=2))
        return 0

    if args.bootstrap:
        bootstrap_colab_environment()

    import torch

    has_cuda = torch.cuda.is_available()
    dev_name = torch.cuda.get_device_name(0) if has_cuda else "CPU"
    vram_gb = (
        torch.cuda.get_device_properties(0).total_memory / (1024**3)
        if has_cuda
        else 0.0
    )
    n_workers = recommend_gpu_workers(vram_gb, args.gpu_workers) if has_cuda else 1
    print(
        f"[gpu] device={dev_name} vram={vram_gb:.1f}GB gpu_workers={n_workers} torch={torch.__version__}",
        flush=True,
    )

    pages_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)

    model_path = work_dir / "models" / model_meta["file"]
    if not args.tesseract_only:
        download_verified(
            model_meta["url"],
            model_path,
            expected_sha256=model_meta.get("sha256"),
            expected_md5=model_meta.get("md5"),
            expected_bytes=model_meta.get("bytes"),
        )

    tessdata_dir: Optional[Path] = None
    if args.tesseract_hybrid or args.tesseract_only:
        tessdata_dir = ensure_tessdata(
            manifest, profile.get("hybrid_tesseract_langs", ["eng"]), work_dir / "tessdata"
        )

    pdf_path: Optional[Path] = None
    iiif_urls: Optional[List[str]] = None
    if work["source_provider"] == "mdz_iiif":
        iiif_urls = load_iiif_canvas_urls(work["url"])
        total_source_pages = len(iiif_urls)
    else:
        pdf_path = download_verified(
            work["url"],
            work_dir / "raw" / work["pdf_file"],
            expected_sha256=work.get("sha256"),
            expected_sha1=work.get("sha1_ia"),
            expected_bytes=work.get("bytes"),
        )
        total_source_pages = probe_pdf_page_count(pdf_path)

    s = max(1, args.start_page)
    e = min(total_source_pages, args.end_page if args.end_page is not None else total_source_pages)
    all_pages = list(range(s, e + 1))
    todo = [p for p in all_pages if not is_valid_checkpoint(pages_dir / f"p{p:04d}.json")]
    print(
        f"[plan] {work['id']} pp. {s}..{e} (source={total_source_pages}): "
        f"{len(all_pages)} in shard, {len(todo)} remaining",
        flush=True,
    )

    if todo:
        slices = partition_pages_for_workers(todo, n_workers)
        worker_cfgs = [
            {
                "worker_id": idx,
                "pages": sl,
                "work": work,
                "profile": profile,
                "model_meta": model_meta,
                "model_path": str(model_path),
                "pdf_path": str(pdf_path) if pdf_path else None,
                "iiif_urls": iiif_urls,
                "pages_dir": str(pages_dir),
                "images_dir": str(images_dir),
                "tessdata_dir": str(tessdata_dir) if tessdata_dir else None,
                "tesseract_hybrid": args.tesseract_hybrid,
                "tesseract_only": args.tesseract_only,
                "batch_size": batch_size,
                "prefetch": args.prefetch,
                "dpi": dpi,
            }
            for idx, sl in enumerate(slices)
        ]
        if len(worker_cfgs) == 1:
            _run_worker_slice(worker_cfgs[0])
        else:
            ctx = mp.get_context("spawn")
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=len(worker_cfgs), mp_context=ctx
            ) as pool:
                futs = [pool.submit(_run_worker_slice, c) for c in worker_cfgs]
                for fut in concurrent.futures.as_completed(futs):
                    res = fut.result()
                    print(f"[worker-done] {res}", flush=True)

    out_tar = args.out_tar or Path(f"/content/{work['id']}_p{s}_{e}.tar.gz")
    out_tar, packed = pack_checkpoints_tar(pages_dir, all_pages, out_tar)
    print(
        f"[done] packed {packed}/{len(all_pages)} checkpoints -> {out_tar} "
        f"({out_tar.stat().st_size / 1e6:.2f} MB)",
        flush=True,
    )
    return 0 if packed == len(all_pages) else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
