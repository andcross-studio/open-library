#!/usr/bin/env python3
"""Independent 2nd-witness QA comparing Mosul 1891 NT (Kraken OCR) against
BFBS 1905–1920 Critical Peshitta NT (`newtestamentinsy00lond_jp2.zip`, Tesseract 5
`tessdata_best/syr.traineddata`, Otsu binarization + PSM 6) across a stratified sample
of 12 chapters spanning Gospels, Acts, Pauline Epistles, Hebrews, Catholic Epistles,
and Revelation.

Pure public-domain scans + Apache-2.0 Tesseract model; zero SEDRA/ETCBC/CAL data.

Usage:
    SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \\
      python3 -I pipelines/syriac-peshitta/qa_bfbs_nt.py \\
      --mosul-tsv data/scripture/peshitta-nt-mosul1891.tsv
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402

# Stratified 12-chapter BFBS 1905-1920 NT sample (all verified directly from JP2 leaves).
BFBS_SAMPLE_TARGETS: List[Dict[str, Any]] = [
    {"id": "matt_1", "book": "Matt", "chapter": 1, "leaves": [13, 14], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 2, 3, 16, 18, 21, 23]},
    {"id": "matt_4", "book": "Matt", "chapter": 4, "leaves": [16], "crop": (0.04, 0.08, 0.96, 0.96), "verses": [10, 11, 16, 17, 19, 23]},
    {"id": "mark_1", "book": "Mark", "chapter": 1, "leaves": [57], "crop": (0.04, 0.20, 0.96, 0.95), "verses": [1, 2, 3, 4, 8, 9, 11]},
    {"id": "luke_2", "book": "Luke", "chapter": 2, "leaves": [87, 88], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 4, 7, 10, 11, 14]},
    {"id": "john_1", "book": "John", "chapter": 1, "leaves": [133], "crop": (0.04, 0.20, 0.96, 0.95), "verses": [1, 2, 3, 4, 5, 14]},
    {"id": "acts_2", "book": "Acts", "chapter": 2, "leaves": [174, 175, 176], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 2, 3, 4, 17, 21]},
    {"id": "rom_8", "book": "Rom", "chapter": 8, "leaves": [245, 246], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 2, 14, 15, 28]},
    {"id": "1cor_13", "book": "1Cor", "chapter": 13, "leaves": [268, 269], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 4, 5, 7, 8, 13]},
    {"id": "eph_1", "book": "Eph", "chapter": 1, "leaves": [291, 292], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 3, 4, 7, 10]},
    {"id": "heb_1", "book": "Heb", "chapter": 1, "leaves": [325], "crop": (0.04, 0.16, 0.96, 0.95), "verses": [1, 2, 3, 4, 8]},
    {"id": "1pet_1", "book": "1Pet", "chapter": 1, "leaves": [226, 227], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 3, 4, 18, 19]},
    {"id": "rev_22", "book": "Rev", "chapter": 22, "leaves": [364, 365, 366], "crop": (0.04, 0.08, 0.96, 0.95), "verses": [1, 12, 13, 17, 20, 21]},
]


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


def ocr_bfbs_leaf(
    z: zipfile.ZipFile,
    leaf: int,
    crop: Tuple[float, float, float, float],
    tessdata_dir: Path,
    cache_dir: Path,
) -> str:
    txt_cache = cache_dir / f"bfbs_leaf_{leaf:04d}.txt"
    if txt_cache.is_file() and txt_cache.stat().st_size > 0:
        return txt_cache.read_text(encoding="utf-8")

    from PIL import Image, ImageOps

    entry = f"newtestamentinsy00lond_jp2/newtestamentinsy00lond_{leaf:04d}.jp2"
    im = Image.open(io.BytesIO(z.read(entry))).convert("L")
    w, h = im.size
    x0, y0, x1, y1 = crop
    cropped = im.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
    cropped = ImageOps.autocontrast(cropped, cutoff=1)
    th = otsu_threshold(cropped)
    bw = cropped.point(lambda p, t=th: 255 if p > t else 0, mode="1").convert("L")
    png_path = cache_dir / f"bfbs_leaf_{leaf:04d}_prep.png"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bw.save(png_path)

    res = subprocess.run(
        [
            "tesseract",
            str(png_path),
            "stdout",
            "--tessdata-dir",
            str(tessdata_dir),
            "-l",
            "syr",
            "--psm",
            "6",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    txt = res.stdout.strip()
    txt_cache.write_text(txt + "\n", encoding="utf-8")
    return txt


def best_consonantal_match(mosul_verse: str, bfbs_text: str) -> Tuple[float, int, int, str]:
    """Slide a word-window over BFBS Tesseract consonantal text to find the best matching
    span for `mosul_verse`, returning `(agreement_pct, edits, ref_len, best_bfbs_cons)`."""
    ref_cons = sn.consonantal_key(mosul_verse)
    ref_words = ref_cons.split()
    bfbs_words = sn.consonantal_key(bfbs_text).split()
    if not ref_words or not bfbs_words:
        return 0.0, len(ref_cons), max(len(ref_cons), 1), ""

    n_ref = len(ref_words)
    best_ed = 10**9
    best_span = ""
    lo_w = max(1, int(n_ref * 0.75))
    hi_w = min(len(bfbs_words), int(n_ref * 1.30) + 2)
    ref_set = set(ref_words)

    # Fast anchor pass: score windows that share at least 2 words (or 1 for very short verses)
    min_overlap = 1 if n_ref <= 4 else 2
    for i in range(len(bfbs_words)):
        window_prefix = set(bfbs_words[i : i + hi_w])
        if len(ref_set & window_prefix) < min_overlap:
            continue
        for wlen in range(lo_w, hi_w + 1):
            if i + wlen > len(bfbs_words):
                break
            cand = " ".join(bfbs_words[i : i + wlen])
            # Length-difference lower bound pruning
            if abs(len(cand) - len(ref_cons)) >= best_ed:
                continue
            ed = sn.levenshtein(ref_cons, cand)
            if ed < best_ed:
                best_ed = ed
                best_span = cand

    if best_ed == 10**9:
        best_ed = len(ref_cons)
    rate = max(0.0, 1.0 - best_ed / max(len(ref_cons), 1))
    return round(rate * 100.0, 2), best_ed, len(ref_cons), best_span


def load_mosul_tsv(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) >= 2:
            out[parts[0].strip()] = parts[1].strip()
    return out


def main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser(description="Stratified BFBS 1905-1920 NT 2nd-witness QA.")
    ap.add_argument("--data-dir", type=Path, default=None, help="Syriac data root")
    ap.add_argument("--mosul-tsv", type=Path, default=None, help="Parsed Mosul NT TSV to compare against")
    ap.add_argument("--out-report", type=Path, default=None, help="Output JSON report path")
    ap.add_argument("--ocr-only", action="store_true", help="Only pre-run Tesseract OCR cache on BFBS sample leaves")
    args = ap.parse_args(argv)

    data_dir = args.data_dir or Path(os.environ.get("SYRPESHITTA_DATA", HERE / ".data")).expanduser()
    bfbs_zip = data_dir / "raw" / "newtestamentinsy00lond_jp2.zip"
    tessdata_dir = data_dir / "tessdata"
    cache_dir = data_dir / "ocr-out" / "bfbs-nt-sample"
    out_report = args.out_report or (cache_dir / "bfbs_qa_report.json")

    if not bfbs_zip.is_file():
        raise SystemExit(f"Missing BFBS JP2 zip: {bfbs_zip}")

    t0 = time.perf_counter()
    bfbs_texts: Dict[str, str] = {}
    with zipfile.ZipFile(bfbs_zip) as z:
        for tgt in BFBS_SAMPLE_TARGETS:
            chunks = [ocr_bfbs_leaf(z, leaf, tgt["crop"], tessdata_dir, cache_dir) for leaf in tgt["leaves"]]
            bfbs_texts[tgt["id"]] = "\n".join(chunks)
            print(f"  BFBS {tgt['id']:8s} leaves={tgt['leaves']} syr_chars={sn.syriac_char_count(bfbs_texts[tgt['id']])}", flush=True)

    if args.ocr_only or args.mosul_tsv is None or not args.mosul_tsv.is_file():
        print(f"Pre-cached {len(bfbs_texts)} BFBS chapters in {time.perf_counter()-t0:.1f}s.")
        return 0

    mosul = load_mosul_tsv(args.mosul_tsv)
    chapter_reports: List[Dict[str, Any]] = []
    all_agreements: List[float] = []
    total_edits = 0
    total_chars = 0
    discrepancies: List[Dict[str, Any]] = []

    for tgt in BFBS_SAMPLE_TARGETS:
        b, ch = tgt["book"], tgt["chapter"]
        bfbs_txt = bfbs_texts[tgt["id"]]
        v_rows = []
        for vn in tgt["verses"]:
            osis = f"{b}.{ch}.{vn}"
            m_txt = mosul.get(osis)
            if not m_txt:
                v_rows.append({"osis": osis, "status": "missing_in_mosul"})
                continue
            agree, edits, rlen, bfbs_span = best_consonantal_match(m_txt, bfbs_txt)
            all_agreements.append(agree)
            total_edits += edits
            total_chars += rlen
            row = {
                "osis": osis,
                "agreement_pct": agree,
                "edits": edits,
                "ref_cons_len": rlen,
                "mosul_cons": sn.consonantal_key(m_txt),
                "bfbs_cons": bfbs_span,
            }
            v_rows.append(row)
            if agree < 88.0:
                discrepancies.append(row)
        avg_ch = round(sum(r["agreement_pct"] for r in v_rows if "agreement_pct" in r) / max(len(v_rows), 1), 2)
        chapter_reports.append(
            {
                "id": tgt["id"],
                "book": b,
                "chapter": ch,
                "leaves": tgt["leaves"],
                "mean_agreement_pct": avg_ch,
                "verses_checked": len(v_rows),
                "verses": v_rows,
            }
        )
        print(f"  QA {b:5s} ch {ch:2d} ({len(v_rows)} verses): mean consonantal agreement = {avg_ch:5.2f}%", flush=True)

    overall_char_agree = round((1.0 - total_edits / max(total_chars, 1)) * 100.0, 2)
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "chapters_checked": len(chapter_reports),
        "verses_checked": len(all_agreements),
        "overall_consonantal_agreement_pct": overall_char_agree,
        "total_consonantal_edits": total_edits,
        "total_consonantal_chars": total_chars,
        "discrepancies_below_88pct": discrepancies,
        "chapters": chapter_reports,
    }
    out_report.parent.mkdir(parents=True, exist_ok=True)
    out_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nBFBS 2nd-witness QA complete: {len(all_agreements)} verses across {len(chapter_reports)} chapters, "
        f"overall consonantal agreement = {overall_char_agree:.2f}% ({total_edits}/{total_chars} edits; "
        f"{len(discrepancies)} verses < 88%). Report: {out_report}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
