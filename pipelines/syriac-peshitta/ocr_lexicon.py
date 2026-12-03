#!/usr/bin/env python3
"""Resumable, checkpointed bilingual Syriac+English dictionary OCR runner for pure
public-domain Syriac lexicons (Step 2 of the Syriac Peshitta pipeline).

Supports:
  - jennings    : William Jennings, Lexicon to the Syriac New Testament (1926),
                  252 pp., single-column hanging-indent Serto + English (PDF pp. 17..247).
  - payne-smith : J. Payne Smith (Mrs. Margoliouth), A Compendious Syriac Dictionary (1903),
                  652 pp., two-column first-line-indented Serto + English (PDF pp. 17..642).

Strategy (benchmarked against raw Tesseract eng+syr, which misreads ~40% of short
Serto headwords as Latin):
  1. Render each page to grayscale PNG via `pdftoppm -gray -png` (cached under
     `<out_dir>/renders/pNNNN.png` for resumability).
  2. Split columns (1 col for Jennings; vertical-rule split for Payne Smith).
  3. Run Tesseract 5 `-l eng --psm 4 tsv` (`OMP_THREAD_LIMIT=1`) on each column to get
     clean English text + exact line/word geometry.
  4. Identify entry-start lines (hanging indent in Jennings; first-line indent starting
     with a Syriac-like token in Payne Smith) and extract headword bounding boxes,
     merging over-split adjacent Syriac fragments while keeping comma/`or`/`emph.`
     alternate forms distinct.
  5. Upscale (1.5x bicubic + autocontrast) and stack all headword crops from the column
     onto a single padded contact sheet and run ONE pure `-l syr --psm 6 tsv` call,
     mapping words back to slots by vertical band; fall back to individual `-l syr --psm 8`
     (and Otsu `--psm 7`) only for empty/tiny slots.
  6. Atomically write `<out_dir>/pages/pNNNN.json`.

Pure stdlib + Pillow + system `pdftoppm` & `tesseract` (Apache-2.0 `syr.traineddata`
+ `eng.traineddata`). Zero SEDRA / ETCBC / CAL / NC / ND data.

Usage:
    SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \\
      nice -n 19 python3 -I pipelines/syriac-peshitta/ocr_lexicon.py \\
      --source jennings --workers 4
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402

SOURCES: Dict[str, Dict[str, Any]] = {
    "jennings": {
        "source_id": "jennings-1926",
        "pdf_file": "lexicontosyriacn0000jenn.pdf",
        "out_subdir": "jennings-1926",
        "total_pages": 252,
        "default_start": 17,   # Printed p. 13 (Alaph)
        "default_end": 247,    # Printed p. 243 (end of Taw)
        "page_offset": 4,      # pdf_page = printed_page + 4
        "dpi": 300,
        "columns": 1,
    },
    "payne-smith": {
        "source_id": "payne-smith-1903",
        "pdf_file": "compendioussyria00payn.pdf",
        "out_subdir": "payne-smith-1903",
        "total_pages": 652,
        "default_start": 17,   # Printed p. 1 (Alaph)
        "default_end": 642,    # Printed p. 626 (end of Addenda)
        "page_offset": 16,     # pdf_page = printed_page + 16
        "dpi": 250,
        "columns": 2,
    },
}

# English grammatical abbreviations & common words that mark the end of a Syriac headword zone.
ENGLISH_STOP_WORDS = {
    "m", "f", "c", "pl", "sg", "sing", "adj", "adv", "prep", "conj", "pron", "interj",
    "see", "as", "rt", "p", "part", "inf", "infin", "imp", "imper", "fut", "act", "pass",
    "dim", "abbr", "abbrev", "subst", "num", "pers", "abs", "absol", "emph", "constr",
    "coll", "collect", "denom", "comp", "compos", "cf", "fr", "from", "of", "the", "a",
    "an", "to", "in", "with", "for", "and", "or", "by", "on", "at", "not", "also", "used",
    "same", "root", "verb", "gen", "com", "heb", "ar", "arab", "gr", "gk", "chald",
    "syr", "e-syr", "w-syr", "lexx", "lit", "metaph", "opp", "esp", "prob", "perh",
    "usu", "usually", "rarely", "generally", "properly", "contr", "derivatives",
    "peal", "pael", "aphel", "ethpe", "ethpeel", "ethpa", "ethpaal", "ettaph", "ethtaph",
    "shaphel", "shaph", "eshtaph", "esht", "palpel", "ethpalpal", "pal", "pa", "aph", "pe",
    "oh", "ah", "lo", "behold", "page", "note", "when", "wherever", "where", "while",
    "pronounced", "written", "shortened", "contracted", "called", "meaning", "name",
    "pers", "lat", "assyrian", "persian", "arabic", "greek", "hebrew", "aramaic",
    "no", "but", "if", "so", "one", "two", "three", "four", "five", "six", "seven",
}

# Connector tokens between alternate Syriac headword forms on the same line.
HEADWORD_CONNECTORS = {"or", "and", "emph", "abs", "constr", "pl", "f", "fem"}


def default_data_dir() -> Path:
    env = os.environ.get("SYRPESHITTA_DATA")
    if env:
        return Path(env).expanduser()
    return HERE / ".data"


def ensure_tessdata_combo(data_dir: Path) -> Path:
    """Create/refresh `<data_dir>/tessdata-combo` linking `syr.traineddata` with system
    `eng.traineddata` and Tesseract `configs/` so `tsv` output works reliably."""
    syr_src = data_dir / "tessdata" / "syr.traineddata"
    if not syr_src.is_file():
        raise FileNotFoundError(
            f"Missing {syr_src}; run `python3 pipelines/syriac-peshitta/fetch.py` first."
        )

    sys_candidates = [
        Path("/usr/share/tesseract-ocr/5/tessdata"),
        Path("/usr/share/tesseract-ocr/4.00/tessdata"),
        Path("/usr/share/tessdata"),
        Path("/opt/homebrew/share/tessdata"),
        Path("/usr/local/share/tessdata"),
    ]
    sys_tess: Optional[Path] = None
    for cand in sys_candidates:
        if (cand / "eng.traineddata").is_file():
            sys_tess = cand
            break
    if sys_tess is None:
        raise FileNotFoundError("Could not locate system eng.traineddata for Tesseract.")

    combo = data_dir / "tessdata-combo"
    combo.mkdir(parents=True, exist_ok=True)
    for name, target in [
        ("syr.traineddata", syr_src),
        ("eng.traineddata", sys_tess / "eng.traineddata"),
        ("configs", sys_tess / "configs"),
    ]:
        dst = combo / name
        if target.exists() and not dst.exists():
            try:
                dst.symlink_to(target)
            except FileExistsError:
                pass
    return combo


def otsu_threshold(im_gray: Image.Image) -> int:
    hist = im_gray.histogram()
    total = im_gray.width * im_gray.height
    if total == 0:
        return 128
    sum_all = sum(i * h for i, h in enumerate(hist))
    sum_b = 0.0
    w_b = 0
    best_var = -1.0
    thresh = 128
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
        if var > best_var:
            best_var = var
            thresh = t
    return thresh


def find_column_split(im_gray: Image.Image) -> int:
    """Locate the vertical column rule near the center of a two-column Payne Smith page."""
    w, h = im_gray.size
    x0, x1 = int(0.42 * w), int(0.58 * w)
    y0, y1 = int(0.10 * h), int(0.90 * h)
    crop = im_gray.crop((x0, y0, x1, y1))
    px = crop.load()
    cw, ch = crop.size
    best_x = cw // 2
    best_dark = -1
    step = 4
    rows = max(1, ch // step)
    for x in range(cw):
        dark = 0
        for y in range(0, ch, step):
            if px[x, y] < 145:
                dark += 1
        if dark > best_dark:
            best_dark = dark
            best_x = x
    if best_dark > rows * 0.35:
        return x0 + best_x
    return w // 2


def run_tesseract_tsv(
    img_path: Path, tessdata_dir: Path, lang: str, psm: int
) -> str:
    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"
    return subprocess.check_output(
        [
            "tesseract",
            str(img_path),
            "stdout",
            "--tessdata-dir",
            str(tessdata_dir),
            "-l",
            lang,
            "--psm",
            str(psm),
            "tsv",
        ],
        env=env,
        stderr=subprocess.DEVNULL,
    ).decode("utf-8", "ignore")


def run_tesseract_text(
    img_path: Path, tessdata_dir: Path, lang: str, psm: int
) -> str:
    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"
    return subprocess.check_output(
        [
            "tesseract",
            str(img_path),
            "stdout",
            "--tessdata-dir",
            str(tessdata_dir),
            "-l",
            lang,
            "--psm",
            str(psm),
        ],
        env=env,
        stderr=subprocess.DEVNULL,
    ).decode("utf-8", "ignore").strip()


WordBox = Tuple[int, int, int, int, float, str]  # x, y, w, h, conf, text


def parse_tsv_lines(tsv_text: str) -> List[Tuple[int, int, List[WordBox]]]:
    """Group Tesseract TSV level-5 word rows into top-to-bottom text lines."""
    lines: Dict[Tuple[int, int, int], List[WordBox]] = {}
    for row in tsv_text.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        txt = cols[11].strip()
        if not txt:
            continue
        try:
            key = (int(cols[2]), int(cols[3]), int(cols[4]))
            wb: WordBox = (
                int(cols[6]),
                int(cols[7]),
                int(cols[8]),
                int(cols[9]),
                float(cols[10]),
                txt,
            )
        except ValueError:
            continue
        lines.setdefault(key, []).append(wb)
    out: List[Tuple[int, int, List[WordBox]]] = []
    for ws in lines.values():
        ws.sort(key=lambda it: it[0])
        y_top = min(w[1] for w in ws)
        y_bot = max(w[1] + w[3] for w in ws)
        out.append((y_top, y_bot, ws))
    out.sort(key=lambda it: it[0])
    return out


def is_clean_english_token(txt: str, conf: float) -> bool:
    """Return True if an English-TSV token is clearly English/Latin rather than garbled Syriac."""
    t = txt.strip(".,;:!?()[]\"'—–-")
    if not t:
        return False
    tl = t.lower()
    if tl in ENGLISH_STOP_WORDS:
        # Short 1-letter tokens like "a", "m", "f", "c", "p" need decent confidence or trailing dot
        if len(tl) == 1:
            return conf >= 55 or txt.endswith(".") or txt in ("m.", "f.", "c.", "p.", "a")
        return True
    # Clear capitalized English word (proper name or sentence starter)
    if re.fullmatch(r"[A-Z][a-z]{2,}", t) and conf >= 68:
        return True
    # Clear lowercase English word (3+ letters)
    if re.fullmatch(r"[a-z]{3,}", t) and conf >= 74:
        return True
    # Clear ALL-CAPS grammatical label (APHEL, PAEL, ETHPA, etc.)
    if re.fullmatch(r"[A-Z]{2,}", t) and conf >= 72:
        return True
    # Clear Arabic number (verse/page number)
    if re.fullmatch(r"\d+[a-z]?", t) and conf >= 78:
        return True
    return False


def is_syriac_like_token(w: WordBox) -> bool:
    """Return True if an English-TSV token looks like a Syriac word misread by the English LSTM."""
    return not is_clean_english_token(w[5], w[4])


def extract_headword_boxes(
    ws: Sequence[WordBox],
    y0: int,
    y1: int,
    col_w: int,
    col_h: int,
    *,
    is_jennings: bool,
) -> Tuple[List[Tuple[int, int, int, int]], int]:
    """Identify Syriac headword crop boxes at the start of an entry line.

    Returns (boxes, rest_word_index), where:
      - boxes is a list of (x0, y0, x1, y1) crops (one per distinct headword form,
        merging adjacent over-split Syriac fragments within <= 14 px when no comma
        or connector separates them).
      - rest_word_index is the index into `ws` where the English definition begins.
    """
    n = len(ws)
    if n == 0:
        return [], 0

    # Group contiguous Syriac-like tokens at the start of the line, plus secondary forms
    # separated by comma, "or", "and", or "emph." (e.g. `ܡܠܐ, emph. ܡܠܬܐ` or `ܐܠܗ emph. ܐܠܗܐ`).
    groups: List[List[WordBox]] = [[ws[0]]]
    j = 1
    max_scan = min(n, 7)
    saw_emph = False
    while j < max_scan:
        w = ws[j]
        prev = ws[j - 1]
        gap = w[0] - (prev[0] + prev[2])
        raw_t = w[5].strip()
        clean_t = raw_t.strip(".,;:!?()[]").lower()

        # Check connector words ("or", "and", "emph.") followed by a Syriac-like token
        if clean_t in ("or", "and", "emph", "abs") and j + 1 < n and is_syriac_like_token(ws[j + 1]):
            if clean_t == "emph":
                saw_emph = True
            groups.append([ws[j + 1]])
            j += 2
            continue

        # Stop immediately on English POS / gloss tokens
        if not is_syriac_like_token(w):
            break

        # Stop if huge horizontal gap (e.g. stray margin noise)
        if gap > int(col_w * 0.08):
            break

        prev_had_sep = prev[5].rstrip().endswith((",", ";", ")"))
        # Merge adjacent fragments within a single Syriac word (small gap & no comma)
        if not prev_had_sep and gap <= 14 and len(groups[-1]) < 3:
            groups[-1].append(w)
        else:
            # Separate Syriac form (e.g. comma-separated `ܒܪ, ܒܪܐ`, or `(root)`, or two-word construct `ܒܪ ܐܢܫܐ`)
            if len(groups) >= 3 and not saw_emph:
                break
            groups.append([w])
        j += 1

    rest_idx = j

    # Convert token groups to tight horizontal / generous vertical crop boxes,
    # clamping horizontal edges so a crop never bleeds into the neighboring English/comma token.
    boxes: List[Tuple[int, int, int, int]] = []
    # Map each group's boundary relative to all words in `ws`
    word_to_idx = {id(w): idx for idx, w in enumerate(ws)}
    for grp in groups:
        gx0 = min(w[0] for w in grp)
        gx1 = max(w[0] + w[2] for w in grp)
        gy0 = min(min(w[1] for w in grp), y0)
        gy1 = max(max(w[1] + w[3] for w in grp), y1)

        first_i = word_to_idx.get(id(grp[0]), 0)
        last_i = word_to_idx.get(id(grp[-1]), n - 1)

        pad_l = 8
        pad_r = 9
        if first_i > 0:
            prev_right = ws[first_i - 1][0] + ws[first_i - 1][2]
            pad_l = min(pad_l, max(2, gx0 - prev_right - 2))
        if last_i + 1 < n:
            next_left = ws[last_i + 1][0]
            pad_r = min(pad_r, max(2, next_left - gx1 - 2))

        # Generous vertical pad (+14px) captures Serto Greek vowels & seyame above/below line
        pad_v = 14 if is_jennings else 12
        bx0 = max(0, gx0 - pad_l)
        bx1 = min(col_w, gx1 + pad_r)
        by0 = max(0, gy0 - pad_v)
        by1 = min(col_h, gy1 + pad_v)
        if bx1 - bx0 >= 6 and by1 - by0 >= 6:
            boxes.append((bx0, by0, bx1, by1))

    return boxes, rest_idx


def _clean_syr_ocr_string(raw: str) -> str:
    """Keep Syriac words from a Tesseract `-l syr` output string, normalized NFC."""
    toks = []
    for tok in raw.split():
        cleaned = tok.strip(".,;:?!()[]\"'`'’‘-—–_/\\|<>«»*~^")
        if cleaned and sn.syriac_char_count(cleaned) > 0:
            # Strip stray non-Syriac punctuation/ASCII glued to start/end of Syriac word
            cleaned = re.sub(r"^[^\u0710-\u074f\u0304\u0307\u0308\u0323\u0331]+", "", cleaned)
            cleaned = re.sub(r"[^\u0710-\u074f\u0304\u0307\u0308\u0323\u0331]+$", "", cleaned)
            if cleaned and sn.syriac_char_count(cleaned) > 0:
                toks.append(sn.normalize_syriac(cleaned))
    return " ".join(toks)


def ocr_syr_crops_batched(
    col_gray: Image.Image,
    boxes: Sequence[Tuple[int, int, int, int]],
    tessdata_dir: Path,
    td: Path,
) -> List[str]:
    """OCR a column's Syriac headword crops via one stacked `-l syr --psm 6 tsv` pass,
    with automatic per-crop fallback to `--psm 8` (grayscale) and `--psm 7` (Otsu)
    for any empty or suspiciously short slot."""
    if not boxes:
        return []

    pad = 24
    scaled: List[Image.Image] = []
    for (x0, y0, x1, y1) in boxes:
        c = col_gray.crop((x0, y0, x1, y1))
        c = ImageOps.autocontrast(c, cutoff=1)
        scaled.append(c)

    max_w = max(c.width for c in scaled) + 2 * pad
    bands: List[Tuple[int, int]] = []
    ycur = pad
    for c in scaled:
        bands.append((ycur, ycur + c.height))
        ycur += c.height + pad

    sheet = Image.new("L", (max_w, ycur), 255)
    for (by0, _), c in zip(bands, scaled):
        sheet.paste(c, (max_w - pad - c.width, by0))

    sheet_path = td / "syr_sheet.png"
    sheet.save(sheet_path)
    tsv = run_tesseract_tsv(sheet_path, tessdata_dir, "syr", 6)

    slots: List[List[Tuple[int, str, float]]] = [[] for _ in scaled]
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        try:
            x, y, w, h, conf = int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9]), float(cols[10])
        except ValueError:
            continue
        txt = cols[11].strip()
        yc = y + h / 2.0
        for i, (by0, by1) in enumerate(bands):
            if by0 - pad / 2 <= yc <= by1 + pad / 2:
                slots[i].append((x, txt, conf))
                break

    results: List[str] = []
    for i, ws in enumerate(slots):
        # Order RTL (rightmost x first) for multi-word Syriac phrases
        ordered = [t for _, t, _ in sorted(ws, key=lambda it: -it[0])]
        cleaned = _clean_syr_ocr_string(" ".join(ordered))
        ck = sn.consonantal_key(cleaned).replace(" ", "")
        crop_w = boxes[i][2] - boxes[i][0]
        # Fallback if empty, or single consonant on a wide crop (> 42 px)
        if not ck or (len(ck) < 2 and crop_w > 42):
            c_fb = ImageOps.expand(scaled[i], border=24, fill=255)
            fb_path = td / f"fb_{i}.png"
            c_fb.save(fb_path)
            raw8 = run_tesseract_text(fb_path, tessdata_dir, "syr", 8)
            cand8 = _clean_syr_ocr_string(raw8)
            ck8 = sn.consonantal_key(cand8).replace(" ", "")
            if len(ck8) > len(ck):
                cleaned, ck = cand8, ck8
            if not ck:
                th = otsu_threshold(c_fb)
                bw = c_fb.point(lambda p, t=th: 255 if p > t else 0, mode="L")
                bw_path = td / f"fb_bw_{i}.png"
                bw.save(bw_path)
                raw7 = run_tesseract_text(bw_path, tessdata_dir, "syr", 7)
                cand7 = _clean_syr_ocr_string(raw7)
                if len(sn.consonantal_key(cand7).replace(" ", "")) > len(ck):
                    cleaned = cand7
        results.append(cleaned)
    return results


def ocr_column(
    col_gray: Image.Image,
    side: str,
    source_key: str,
    tessdata_dir: Path,
    td: Path,
) -> Dict[str, Any]:
    """Run hybrid English-TSV + stacked-Syriac OCR on one dictionary column."""
    is_jennings = source_key == "jennings"
    col_w, col_h = col_gray.size
    col_path = td / f"col_{side}.png"
    col_gray.save(col_path)

    eng_tsv = run_tesseract_tsv(col_path, tessdata_dir, "eng", 4)
    lines = parse_tsv_lines(eng_tsv)
    if not lines:
        return {"side": side, "width": col_w, "height": col_h, "flush_x": 0, "lines": []}

    xs = sorted(ws[0][0] for _, _, ws in lines)
    flush_x = xs[max(0, int(len(xs) * 0.12))]

    all_boxes: List[Tuple[int, int, int, int]] = []
    line_records: List[Dict[str, Any]] = []

    for y0, y1, ws in lines:
        x0 = ws[0][0]
        eng_full = " ".join(w[5] for w in ws)
        if is_jennings:
            # Hanging indent: every flush-left body line is an entry start unless its first token
            # is unmistakably a multi-letter English word (never reject digits like '22' for ܟܕ or '45' for ܒܒܠ!)
            is_start = x0 <= flush_x + max(20, int(col_w * 0.022))
            t0_clean = ws[0][5].strip(".,;:!?()[]\"'")
            if (
                is_start
                and not ws[0][5].startswith("(")
                and re.fullmatch(r"[A-Za-z]{4,}", t0_clean)
                and ws[0][4] >= 82
            ):
                is_start = False
        else:
            # Payne Smith: first-line indent starting with a Syriac-like token
            indent_min = max(14, int(col_w * 0.015))
            indent_max = max(95, int(col_w * 0.14))
            is_start = (
                (flush_x + indent_min <= x0 <= flush_x + indent_max)
                and is_syriac_like_token(ws[0])
            )

        crop_slice = (0, 0)
        rest_idx = 0
        if is_start:
            boxes, rest_idx = extract_headword_boxes(
                ws, y0, y1, col_w, col_h, is_jennings=is_jennings
            )
            start_i = len(all_boxes)
            all_boxes.extend(boxes)
            crop_slice = (start_i, len(boxes))

        eng_rest = " ".join(w[5] for w in ws[rest_idx:]) if is_start else eng_full
        line_records.append(
            {
                "y0": y0,
                "y1": y1,
                "x0": x0,
                "is_entry_start": is_start,
                "_crop_slice": crop_slice,
                "headwords": [],
                "eng_rest": eng_rest,
                "eng_full": eng_full,
            }
        )

    syr_out = ocr_syr_crops_batched(col_gray, all_boxes, tessdata_dir, td)
    for rec in line_records:
        start_i, cnt = rec.pop("_crop_slice")
        if cnt > 0:
            hws = [s for s in syr_out[start_i : start_i + cnt] if s]
            rec["headwords"] = hws
            if not hws:
                rec["is_entry_start"] = False

    return {
        "side": side,
        "width": col_w,
        "height": col_h,
        "flush_x": flush_x,
        "lines": line_records,
    }


def render_page_png(pdf_path: Path, page_num: int, dpi: int, png_path: Path) -> Path:
    """Render a single PDF page to grayscale PNG atomically (reusing existing PNG)."""
    if png_path.is_file() and png_path.stat().st_size > 1000:
        return png_path
    png_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(png_path.parent)) as td:
        prefix = Path(td) / "pg"
        subprocess.run(
            [
                "pdftoppm",
                "-gray",
                "-png",
                "-r",
                str(dpi),
                "-f",
                str(page_num),
                "-l",
                str(page_num),
                str(pdf_path),
                str(prefix),
            ],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        rendered = sorted(Path(td).glob("pg-*.png"))
        if not rendered:
            raise RuntimeError(f"pdftoppm produced no PNG for page {page_num}")
        os.replace(rendered[0], png_path)
    return png_path


def process_one_page(args: Tuple[str, str, str, str, int, int, bool]) -> Dict[str, Any]:
    """Worker entry point: render + hybrid OCR + atomic JSON checkpoint for one PDF page."""
    source_key, pdf_str, out_str, tess_str, page_num, dpi, force = args
    try:
        os.nice(19)
    except OSError:
        pass

    spec = SOURCES[source_key]
    out_dir = Path(out_str)
    ckpt_path = out_dir / "pages" / f"p{page_num:04d}.json"
    if not force and ckpt_path.is_file() and ckpt_path.stat().st_size > 50:
        return {"page": page_num, "status": "cached"}

    t0 = time.time()
    render_path = out_dir / "renders" / f"p{page_num:04d}.png"
    render_page_png(Path(pdf_str), page_num, dpi, render_path)

    im = Image.open(render_path).convert("L")
    w, h = im.size
    tessdata_dir = Path(tess_str)

    columns_data: List[Dict[str, Any]] = []
    split_x: Optional[int] = None
    with tempfile.TemporaryDirectory() as td_str:
        td = Path(td_str)
        if spec["columns"] == 1:
            y_top = int(h * 0.082)
            y_bot = int(h * 0.965)
            body = im.crop((0, y_top, w, y_bot))
            columns_data.append(ocr_column(body, "S", source_key, tessdata_dir, td))
        else:
            split_x = find_column_split(im)
            y_top = int(h * 0.072)
            y_bot = int(h * 0.955)
            left_im = im.crop((0, y_top, max(1, split_x - 6), y_bot))
            right_im = im.crop((min(w - 1, split_x + 6), y_top, w, y_bot))
            columns_data.append(ocr_column(left_im, "L", source_key, tessdata_dir, td))
            columns_data.append(ocr_column(right_im, "R", source_key, tessdata_dir, td))

    elapsed = round(time.time() - t0, 3)
    entry_count = sum(
        1
        for col in columns_data
        for ln in col["lines"]
        if ln.get("is_entry_start") and ln.get("headwords")
    )

    payload = {
        "source": spec["source_id"],
        "pdf_page": page_num,
        "printed_page": page_num - spec["page_offset"],
        "dpi": dpi,
        "width": w,
        "height": h,
        "split_x": split_x,
        "entry_starts": entry_count,
        "elapsed_s": elapsed,
        "columns": columns_data,
    }

    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = ckpt_path.with_suffix(f".json.tmp.{os.getpid()}")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=None) + "\n", encoding="utf-8")
    os.replace(tmp_path, ckpt_path)
    return {
        "page": page_num,
        "status": "ok",
        "entries": entry_count,
        "elapsed_s": elapsed,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Resumable bilingual Syriac+English lexicon OCR runner.")
    ap.add_argument("--source", required=True, choices=sorted(SOURCES.keys()))
    ap.add_argument("--data-dir", type=Path, default=default_data_dir())
    ap.add_argument("--start", type=int, default=None, help="First PDF page (1-based, inclusive)")
    ap.add_argument("--end", type=int, default=None, help="Last PDF page (1-based, inclusive)")
    ap.add_argument("--pages", type=str, default=None, help="Comma-separated specific PDF pages")
    ap.add_argument("--workers", type=int, default=4, help="Max worker processes (default: 4)")
    ap.add_argument("--dpi", type=int, default=None, help="Render DPI override")
    ap.add_argument("--force", action="store_true", help="Re-OCR already checkpointed pages")
    args = ap.parse_args(argv)

    spec = SOURCES[args.source]
    data_dir: Path = args.data_dir.expanduser().resolve()
    pdf_path = data_dir / "raw" / spec["pdf_file"]
    if not pdf_path.is_file():
        print(f"ERROR: PDF not found: {pdf_path}", file=sys.stderr)
        return 2

    tessdata_dir = ensure_tessdata_combo(data_dir)
    out_dir = data_dir / "ocr-out" / spec["out_subdir"]
    out_dir.mkdir(parents=True, exist_ok=True)

    dpi = args.dpi if args.dpi is not None else spec["dpi"]
    if args.pages:
        pages = [int(x.strip()) for x in args.pages.split(",") if x.strip()]
    else:
        p_start = args.start if args.start is not None else spec["default_start"]
        p_end = args.end if args.end is not None else spec["default_end"]
        pages = list(range(p_start, p_end + 1))

    workers = max(1, min(args.workers, 4))
    tasks = [
        (args.source, str(pdf_path), str(out_dir), str(tessdata_dir), pg, dpi, args.force)
        for pg in pages
    ]

    t0 = time.time()
    done = 0
    cached = 0
    total_entries = 0
    errors = 0

    print(
        f"[ocr_lexicon] source={args.source} pages={len(pages)} "
        f"({pages[0]}..{pages[-1]}) dpi={dpi} workers={workers} out={out_dir}",
        flush=True,
    )

    if workers == 1:
        for task in tasks:
            try:
                res = process_one_page(task)
                done += 1
                if res["status"] == "cached":
                    cached += 1
                else:
                    total_entries += res.get("entries", 0)
                if done % 10 == 0 or done == len(pages):
                    print(
                        f"  [{done}/{len(pages)}] p{res['page']:04d} {res['status']} "
                        f"entries={res.get('entries', '-')} elapsed={time.time()-t0:.1f}s",
                        flush=True,
                    )
            except Exception as exc:
                errors += 1
                print(f"  ERROR p{task[4]}: {exc}", file=sys.stderr, flush=True)
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(process_one_page, t): t[4] for t in tasks}
            for fut in concurrent.futures.as_completed(futs):
                pg = futs[fut]
                try:
                    res = fut.result()
                    done += 1
                    if res["status"] == "cached":
                        cached += 1
                    else:
                        total_entries += res.get("entries", 0)
                    if done % 15 == 0 or done == len(pages):
                        dt = time.time() - t0
                        new_pages = max(1, done - cached)
                        rate = dt / new_pages if done > cached else 0.0
                        print(
                            f"  [{done}/{len(pages)}] cached={cached} new={done-cached} "
                            f"entries_new={total_entries} wall={dt:.1f}s ({rate:.2f}s/new_pg)",
                            flush=True,
                        )
                except Exception as exc:
                    errors += 1
                    print(f"  ERROR p{pg}: {exc}", file=sys.stderr, flush=True)

    wall = time.time() - t0
    print(
        f"[ocr_lexicon] DONE source={args.source} ok={done} cached={cached} "
        f"errors={errors} entries_new={total_entries} wall={wall:.1f}s",
        flush=True,
    )
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
