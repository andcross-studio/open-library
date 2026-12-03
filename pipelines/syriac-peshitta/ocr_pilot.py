#!/usr/bin/env python3
"""Reproducible Syriac Peshitta OCR pilot benchmark.

Extracts target pages (including Genesis 1:1 and Matthew 4:11) directly from the
sha256-pinned public-domain scans in pipelines/syriac-peshitta/.data/raw/ and benchmarks:
  1. Tesseract 5 (tessdata_best/syr.traineddata, Apache-2.0) across PSM modes 3, 4, 6
     and image preprocessing (grayscale autocontrast + Otsu binarization + border trim
     + RTL two-column splitting).
  2. Kraken 7.2 + Mosul East Syriac model (10.5281/zenodo.24615674, Apache-2.0) on CPU,
     when installed in .data/venv-kraken/bin/kraken (or on PATH).

Outputs:
  - .data/pilot-out/benchmark.json (all timings, CER/WER metrics, extracted snippets)
  - .data/pilot-out/<page>_<run>.txt (raw Unicode Syriac OCR outputs)

Usage:
    python3 -I pipelines/syriac-peshitta/fetch.py --pilot
    python3 -I pipelines/syriac-peshitta/ocr_pilot.py             # runs Tesseract + Kraken (if available)
    python3 -I pipelines/syriac-peshitta/ocr_pilot.py --tesseract-only
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402
import syriac_norm as sn  # noqa: E402

DATA = Path(os.environ.get("SYRPESHITTA_DATA", HERE / ".data"))
PILOT_PAGES = DATA / "pilot-pages"
PILOT_OUT = DATA / "pilot-out"

# Eye-verified printed ground-truth snippets from the scanned PD editions (NFC)
GROUND_TRUTH = {
    "gen_1_1_east": "ܒܪܹܫܝܼܬ݂ ܒܪܵܐ ܐܲܠܵܗܵܐ ܝܵܬ݂ ܫܡܲܝܵܐ ܘܝܵܬ݂ ܐܲܪܥܵܐ.",
    "gen_1_1_cons": "ܒܪܫܝܬ ܒܪܐ ܐܠܗܐ ܝܬ ܫܡܝܐ ܘܝܬ ܐܪܥܐ",
    "gen_1_1_5_cons": (
        "ܒܪܫܝܬ ܒܪܐ ܐܠܗܐ ܝܬ ܫܡܝܐ ܘܝܬ ܐܪܥܐ "
        "ܘܐܪܥܐ ܗܘܬ ܬܘܗ ܘܒܘܗ ܘܚܫܘܟܐ ܥܠ ܐܦܝ ܬܗܘܡܐ ܘܪܘܚܗ ܕܐܠܗܐ ܡܪܚܦܐ ܥܠ ܐܦܝ ܡܝܐ "
        "ܘܐܡܪ ܐܠܗܐ ܢܗܘܐ ܢܘܗܪܐ ܘܗܘܐ ܢܘܗܪܐ "
        "ܘܚܙܐ ܐܠܗܐ ܠܢܘܗܪܐ ܕܫܦܝܪ ܘܦܪܫ ܐܠܗܐ ܒܝܬ ܢܘܗܪܐ ܠܚܫܘܟܐ "
        "ܘܩܪܐ ܐܠܗܐ ܠܢܘܗܪܐ ܐܝܡܡܐ ܘܠܚܫܘܟܐ ܩܪܐ ܠܠܝܐ ܘܗܘܐ ܪܡܫܐ ܘܗܘܐ ܨܦܪܐ ܝܘܡܐ ܚܕ"
    ),
    "matt_4_11_west": "ܗܳܝܕܶܝܢ ܫܰܒܩܶܗ ܐܳܟܶܠܩܰܪܨܳܐ. ܘܗܳܐ ܡܰܠܰܐܟܶ̈ܐ ܩܪܶܒܘ ܘܰܡܫܰܡܫܺܝܢ ܗ݈ܘܰܘ ܠܶܗ܀",
    "matt_4_11_east": "ܗܵܝܕܹܝܢ ܫܲܒ݂ܩܹܗ ܐܵܟܹܠܩܲܪܨܵܐ. ܘܗܵܐ ܡܲܠܲܐܟܹ̈ܐ ܩܪܸܒ݂ܘ ܘܲܡܫܲܡܫܝܼܢ ܗ̄ܘ̣ܵܘ ܠܹܗ.",
    "matt_4_11_cons": "ܗܝܕܝܢ ܫܒܩܗ ܐܟܠܩܪܨܐ ܘܗܐ ܡܠܐܟܐ ܩܪܒܘ ܘܡܫܡܫܝܢ ܗܘܘ ܠܗ",
    "matt_1_1_cons": "ܟܬܒܐ ܕܝܠܝܕܘܬܗ ܕܝܫܘܥ ܡܫܝܚܐ ܒܪܗ ܕܕܘܝܕ ܒܪܗ ܕܐܒܪܗܡ",
}

# Pilot page targets (5 distinct Bible pages + 1 Estrangela Pentateuch benchmark = 6 pages)
PILOT_TARGETS: List[Dict[str, Any]] = [
    {
        "id": "bfbs1905_matt1",
        "source_id": "bfbs-1905-nt-jp2",
        "kind": "jp2_zip",
        "entry": "newtestamentinsy00lond_jp2/newtestamentinsy00lond_0013.jp2",
        "label": "BFBS 1905-1920 NT p. 1 (Matt 1:1-23, Serto vocalized)",
        "script": "Serto (vocalized)",
        "columns": 1,
        "crop_box": (0.04, 0.22, 0.96, 0.95),
        "target_verse": "Matt.1.1",
        "gt_cons": GROUND_TRUTH["matt_1_1_cons"],
        "gt_full": None,
        "kraken": False,
    },
    {
        "id": "bfbs1905_matt4",
        "source_id": "bfbs-1905-nt-jp2",
        "kind": "jp2_zip",
        "entry": "newtestamentinsy00lond_jp2/newtestamentinsy00lond_0016.jp2",
        "label": "BFBS 1905-1920 NT p. 4 (Matt 4:6-5:8, incl. Matt 4:11, Serto vocalized)",
        "script": "Serto (vocalized)",
        "columns": 1,
        "crop_box": (0.04, 0.08, 0.95, 0.96),
        "target_verse": "Matt.4.11",
        "gt_cons": GROUND_TRUTH["matt_4_11_cons"],
        "gt_full": GROUND_TRUTH["matt_4_11_west"],
        "kraken": False,
    },
    {
        "id": "mosul1887_gen1",
        "source_id": "mosul-1887-ot1-pdf",
        "kind": "pdf",
        "page": 19,
        "dpi": 300,
        "label": "Mosul 1887 OT Vol. 1 p. 1 (Gen 1:1-12, East Syriac vocalized)",
        "script": "East Syriac (vocalized)",
        "columns": 2,
        "col_boxes": [
            # Right column first (RTL), below ornamental banner, inside border frame
            (0.545, 0.44, 0.935, 0.885),
            (0.145, 0.44, 0.535, 0.885),
        ],
        "target_verse": "Gen.1.1",
        "gt_cons": GROUND_TRUTH["gen_1_1_cons"],
        "gt_full": GROUND_TRUTH["gen_1_1_east"],
        "gt_block_cons": GROUND_TRUTH["gen_1_1_5_cons"],
        "kraken": True,
    },
    {
        "id": "mosul1891_matt4",
        "source_id": "mosul-1891-nt-pdf",
        "kind": "pdf",
        "page": 17,
        "dpi": 300,
        "label": "Mosul 1891 NT Vol. 3 p. 5 (Matt 4:9-5:5, incl. Matt 4:11, East Syriac vocalized)",
        "script": "East Syriac (vocalized)",
        "columns": 2,
        "col_boxes": [
            (0.535, 0.095, 0.930, 0.885),
            (0.130, 0.095, 0.525, 0.885),
        ],
        "target_verse": "Matt.4.11",
        "gt_cons": GROUND_TRUTH["matt_4_11_cons"],
        "gt_full": GROUND_TRUTH["matt_4_11_east"],
        "kraken": True,
    },
    {
        "id": "urmia1913_gen1",
        "source_id": "urmia-1913-ot-pdf",
        "kind": "pdf",
        "page": 11,
        "dpi": 400,
        "label": "TBS 1913 / Urmia 1852 OT p. 1 (Gen 1:1-2:14, East Syriac vocalized)",
        "script": "East Syriac (vocalized)",
        "columns": 2,
        "col_boxes": [
            (0.515, 0.11, 0.96, 0.955),
            (0.055, 0.11, 0.505, 0.955),
        ],
        "target_verse": "Gen.1.1",
        "gt_cons": GROUND_TRUTH["gen_1_1_cons"],
        "gt_full": GROUND_TRUTH["gen_1_1_east"],
        "kraken": False,
    },
    {
        "id": "bfbs1914_gen1",
        "source_id": "bfbs-1914-pent-pdf",
        "kind": "pdf",
        "page": 11,
        "dpi": 400,
        "label": "BFBS 1914 Pentateuch p. 1 (Gen 1:1-13, Estrangela unvocalized)",
        "script": "Estrangela (unvocalized)",
        "columns": 1,
        "crop_box": (0.06, 0.30, 0.96, 0.96),
        "target_verse": "Gen.1.1",
        "gt_cons": GROUND_TRUTH["gen_1_1_cons"],
        "gt_full": None,
        "kraken": False,
    },
]


def extract_page(target: Dict[str, Any]) -> Path:
    PILOT_PAGES.mkdir(parents=True, exist_ok=True)
    src = fetch.path_of(target["source_id"])
    if target["kind"] == "jp2_zip":
        out = PILOT_PAGES / f"{target['id']}.png"
        if not out.exists():
            from PIL import Image
            import io
            with zipfile.ZipFile(src) as z:
                raw = z.read(target["entry"])
            im = Image.open(io.BytesIO(raw))
            im.save(out)
        return out
    out = PILOT_PAGES / f"{target['id']}.png"
    if not out.exists():
        prefix = PILOT_PAGES / target["id"]
        subprocess.run(
            [
                "pdftoppm",
                "-png",
                "-r",
                str(target["dpi"]),
                "-f",
                str(target["page"]),
                "-l",
                str(target["page"]),
                "-singlefile",
                str(src),
                str(prefix),
            ],
            check=True,
        )
    return out


def otsu_threshold(gray_img) -> int:
    hist = gray_img.histogram()
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    sum_b = 0.0
    w_b = 0.0
    max_var = -1.0
    thresh = 160
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var = w_b * w_f * (m_b - m_f) ** 2
        if var > max_var:
            max_var = var
            thresh = t
    return thresh


def preprocess_for_tesseract(img_path: Path, target: Dict[str, Any]) -> List[Path]:
    """Produce grayscale-autocontrast + Otsu-binarized crops (RTL column order for 2-col pages)."""
    from PIL import Image, ImageOps

    im = Image.open(img_path).convert("L")
    w, h = im.size
    boxes = target.get("col_boxes") or [target.get("crop_box", (0.02, 0.02, 0.98, 0.98))]
    out_paths: List[Path] = []
    for idx, (x0, y0, x1, y1) in enumerate(boxes):
        crop = im.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
        crop = ImageOps.autocontrast(crop, cutoff=1)
        t = otsu_threshold(crop)
        bw = crop.point(lambda p, th=t: 255 if p > th else 0, mode="1").convert("L")
        dest = PILOT_PAGES / f"{target['id']}_prep_c{idx}.png"
        bw.save(dest)
        out_paths.append(dest)
    return out_paths


def run_tesseract(img_paths: List[Path], psm: int, tessdata_dir: Path) -> Tuple[str, float]:
    t0 = time.perf_counter()
    chunks: List[str] = []
    for p in img_paths:
        res = subprocess.run(
            [
                "tesseract",
                str(p),
                "stdout",
                "--tessdata-dir",
                str(tessdata_dir),
                "-l",
                "syr",
                "--psm",
                str(psm),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        chunks.append(res.stdout.strip())
    dt = time.perf_counter() - t0
    return "\n".join(c for c in chunks if c), dt


def find_kraken_bin() -> Optional[Path]:
    local = DATA / "venv-kraken/bin/kraken"
    if local.exists():
        return local
    found = shutil.which("kraken")
    return Path(found) if found else None


def run_kraken(
    kraken_bin: Path,
    img_path: Path,
    model_path: Path,
    alto_out: Path,
    *,
    threads: int = 8,
) -> Tuple[List[str], float]:
    t0 = time.perf_counter()
    subprocess.run(
        [
            str(kraken_bin),
            "--threads",
            str(threads),
            "-a",
            "-i",
            str(img_path),
            str(alto_out),
            "segment",
            "-bl",
            "-d",
            "horizontal-rl",
            "ocr",
            "-n",
            "--base-dir",
            "R",
            "-m",
            str(model_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    dt = time.perf_counter() - t0
    lines = sn.order_alto_columns(alto_out.read_text(encoding="utf-8"))
    return lines, dt


def best_matching_span(full_text: str, gt_cons: str) -> str:
    """Locate the contiguous line(s) in OCR output closest to the target verse ground truth."""
    lines = [sn.normalize_syriac(ln) for ln in full_text.splitlines() if ln.strip()]
    if not lines:
        return ""
    best_score = 10.0
    best_span = lines[0]
    gt_words = gt_cons.split()
    max_window = 3 if len(gt_words) <= 15 else 12
    for i in range(len(lines)):
        for w in range(1, min(max_window + 1, len(lines) - i + 1)):
            cand = " ".join(lines[i : i + w])
            _, _, rate = sn.cer(gt_cons, cand, consonantal=True)
            if rate < best_score:
                best_score = rate
                best_span = cand
    return best_span


def score_output(text: str, target: Dict[str, Any]) -> Dict[str, Any]:
    span = best_matching_span(text, target["gt_cons"])
    # Strip leading verse markers like "11 " or "ܝܐ: " from span before scoring
    cleaned_span = span
    if target["id"].startswith("mosul"):
        verses = sn.parse_mosul_verses(text.splitlines())
        want_v = int(target["target_verse"].split(".")[-1])
        for _, vnum, vtxt in verses:
            if vnum == want_v:
                cleaned_span = vtxt
                break
    elif target["id"] == "bfbs1914_gen1" and "." in cleaned_span:
        # BFBS 1914 prints the opening of Gen 1:2 on the same line after the period of Gen 1:1
        cleaned_span = cleaned_span.split(".", 1)[0] + "."
    c_edits, c_len, c_rate = sn.cer(target["gt_cons"], cleaned_span, consonantal=True)
    w_edits, w_len, w_rate = sn.wer(target["gt_cons"], cleaned_span, consonantal=True)
    res: Dict[str, Any] = {
        "syr_chars": sn.syriac_char_count(text),
        "lines": len([ln for ln in text.splitlines() if ln.strip()]),
        "snippet": cleaned_span,
        "cons_cer": round(c_rate, 4),
        "cons_edits": f"{c_edits}/{c_len}",
        "cons_wer": round(w_rate, 4),
    }
    if target.get("gt_full"):
        f_edits, f_len, f_rate = sn.cer(target["gt_full"], cleaned_span, consonantal=False)
        res["full_cer"] = round(f_rate, 4)
        res["full_edits"] = f"{f_edits}/{f_len}"
    if target.get("gt_block_cons") and target["id"].startswith("mosul"):
        verses = sn.parse_mosul_verses(text.splitlines())
        v1_5 = " ".join(vtxt for _, vn, vtxt in verses if 1 <= vn <= 5)
        if v1_5:
            b_ed, b_len, b_rate = sn.cer(target["gt_block_cons"], v1_5, consonantal=True)
            res["block_1_5_cons_cer"] = round(b_rate, 4)
            res["block_1_5_edits"] = f"{b_ed}/{b_len}"
    return res


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description="Run the Syriac Peshitta OCR pilot benchmark.")
    ap.add_argument("--tesseract-only", action="store_true", help="Skip Kraken even if installed")
    ap.add_argument("--threads", type=int, default=8, help="CPU threads for Kraken (default: 8)")
    ap.add_argument("--only", nargs="*", help="Run only specific target IDs")
    args = ap.parse_args(argv)

    tessdata_dir = fetch.path_of("tessdata-syr").parent
    PILOT_OUT.mkdir(parents=True, exist_ok=True)
    kraken_bin = None if args.tesseract_only else find_kraken_bin()
    kraken_model = None
    if kraken_bin:
        try:
            kraken_model = fetch.path_of("kraken-mosul-model")
        except SystemExit:
            kraken_bin = None

    results: List[Dict[str, Any]] = []
    targets = [t for t in PILOT_TARGETS if not args.only or t["id"] in args.only]

    for target in targets:
        print(f"\n=== {target['id']}: {target['label']} ===", flush=True)
        img_path = extract_page(target)
        prep_paths = preprocess_for_tesseract(img_path, target)

        page_entry: Dict[str, Any] = {
            "id": target["id"],
            "source_id": target["source_id"],
            "label": target["label"],
            "script": target["script"],
            "target_verse": target["target_verse"],
            "runs": {},
        }

        # Tesseract raw across PSM 3, 4, 6
        for psm in (3, 4, 6):
            txt, dt = run_tesseract([img_path], psm, tessdata_dir)
            key = f"tess_raw_psm{psm}"
            (PILOT_OUT / f"{target['id']}_{key}.txt").write_text(txt + "\n", encoding="utf-8")
            metrics = score_output(txt, target)
            metrics["seconds"] = round(dt, 2)
            page_entry["runs"][key] = metrics
            print(
                f"  {key:18s}  {dt:5.2f}s  cons_CER={metrics['cons_cer']*100:5.1f}% ({metrics['cons_edits']})"
                f"  snippet={metrics['snippet'][:70]}",
                flush=True,
            )

        # Tesseract preprocessed + column-cropped (PSM 4 & 6)
        for psm in (4, 6):
            txt, dt = run_tesseract(prep_paths, psm, tessdata_dir)
            key = f"tess_prep_psm{psm}"
            (PILOT_OUT / f"{target['id']}_{key}.txt").write_text(txt + "\n", encoding="utf-8")
            metrics = score_output(txt, target)
            metrics["seconds"] = round(dt, 2)
            page_entry["runs"][key] = metrics
            print(
                f"  {key:18s}  {dt:5.2f}s  cons_CER={metrics['cons_cer']*100:5.1f}% ({metrics['cons_edits']})"
                f"  snippet={metrics['snippet'][:70]}",
                flush=True,
            )

        # Kraken 7.2 + Mosul East Syriac model (on Mosul pages + Urmia generalization check)
        if kraken_bin and kraken_model and (target["kraken"] or target["id"] == "urmia1913_gen1"):
            alto_out = PILOT_OUT / f"{target['id']}_kraken.xml"
            lines, dt = run_kraken(kraken_bin, img_path, kraken_model, alto_out, threads=args.threads)
            txt = "\n".join(lines)
            key = "kraken_mosul"
            (PILOT_OUT / f"{target['id']}_{key}.txt").write_text(txt + "\n", encoding="utf-8")
            metrics = score_output(txt, target)
            metrics["seconds"] = round(dt, 2)
            page_entry["runs"][key] = metrics
            extra = ""
            if "full_cer" in metrics:
                extra = f"  full_CER={metrics['full_cer']*100:5.1f}% ({metrics['full_edits']})"
            if "block_1_5_cons_cer" in metrics:
                extra += f"  Gen1:1-5_cons_CER={metrics['block_1_5_cons_cer']*100:4.2f}% ({metrics['block_1_5_edits']})"
            print(
                f"  {key:18s}  {dt:5.2f}s  cons_CER={metrics['cons_cer']*100:5.1f}% ({metrics['cons_edits']}){extra}"
                f"  snippet={metrics['snippet'][:70]}",
                flush=True,
            )

        results.append(page_entry)

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "kraken_available": bool(kraken_bin and kraken_model),
        "pages": results,
    }
    report_path = PILOT_OUT / "benchmark.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nWrote benchmark report to {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
