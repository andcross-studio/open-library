#!/usr/bin/env python3
"""Build a GitHub Release of raw (UNPROOFREAD) GPU page OCR for one work family.

Each work is given as one or more page directories (fleet job shards, each holding
``pNNNN.json`` page files written by ``colab_worker.py``). The builder:

  * merges the shards by ``pdf_page`` (probe shards lose to full shards; any other
    duplicate must be byte-identical),
  * requires pages 1..N to be complete and unique, N = the true PDF page count,
  * checks every page's ``work_id`` and OCR model against the scan manifest,
  * writes one JSONL per work (one row per PDF page, in page order) and a README
    recording the pinned scan, the OCR model and its licence, and the UNPROOFREAD
    status,
  * exports license-isolated archives with ``scripts/export_open_release.py``
    (items flagged ``unproofread``/``uncorrected``), adds ``ocr-manifest.json``
    (format ``andcross-ocr-source-pages/1``), and verifies the result.

Usage::

    python3 -I pipelines/cloud-ocr/build_raw_ocr_release.py \
        --tag migne-pg-cyril-ocr-r20261204T030000Z \
        --manifest pipelines/cloud-ocr/manifest.json \
        --page-counts pdf-page-counts.tsv \
        --work cyril-alexandria-pg68=/path/pages \
        --work cyril-alexandria-pg71=/path/cyril-pg71-01/pages,/path/cyril-pg71-02/pages \
        --out dist/<tag>

Standard library only. Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import export_open_release as exp  # noqa: E402

PAGE_RE = re.compile(r"^p(\d{4,})\.json$")
OCR_FORMAT = "andcross-ocr-source-pages/1"


class BuildError(Exception):
    pass


def load_counts(path: Path) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        n, url = line.split("\t", 1)
        counts[url.strip()] = int(n)
    return counts


def merge_pages(work_id: str, dirs: List[Path]) -> Tuple[Dict[int, bytes], List[str]]:
    pages: Dict[int, Tuple[bytes, bool]] = {}
    notes: List[str] = []
    for d in dirs:
        is_probe = "probe" in d.parent.name
        files = sorted(p for p in d.iterdir() if PAGE_RE.match(p.name))
        if not files:
            raise BuildError(f"{work_id}: no page files in {d}")
        for f in files:
            n = int(PAGE_RE.match(f.name).group(1))
            raw = f.read_bytes()
            row = json.loads(raw)
            if row.get("pdf_page") != n:
                raise BuildError(f"{f}: pdf_page {row.get('pdf_page')} != file number {n}")
            if row.get("work_id") != work_id:
                raise BuildError(f"{f}: work_id {row.get('work_id')!r} != {work_id!r}")
            compact = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if n in pages:
                prev, prev_probe = pages[n]
                if prev == compact:
                    continue
                if is_probe and not prev_probe:
                    notes.append(f"p{n}: probe shard {d.parent.name} dropped for full shard")
                    continue
                if prev_probe and not is_probe:
                    notes.append(f"p{n}: full shard {d.parent.name} replaces probe")
                else:
                    raise BuildError(f"{work_id}: page {n} differs between shards ({d})")
            pages[n] = (compact, is_probe)
    return {n: v[0] for n, v in pages.items()}, notes


def scan_pin(work: Dict[str, Any]) -> Dict[str, Any]:
    pin = {k: work[k] for k in ("url", "details_url", "bytes", "sha1_ia", "sha256", "md5") if work.get(k)}
    if not (pin.get("sha1_ia") or pin.get("sha256")):
        raise BuildError(f"{work['id']}: scan has no pinned sha1/sha256 in the manifest")
    return pin


def readme(work: Dict[str, Any], pin: Dict[str, Any], model_id: str, model: Dict[str, Any], n: int,
           with_text: int, tag: str) -> str:
    hashes = ", ".join(f"{k} `{pin[k]}`" for k in ("sha256", "sha1_ia") if pin.get(k))
    return "\n".join([
        f"# {work['title']} — raw page OCR (UNPROOFREAD)",
        "",
        "**Status: unproofread machine OCR.** Rows are the recognizer's output exactly as produced,",
        "including running heads, column numbers, apparatus and recognition errors. Do not cite it",
        "as a transcription of the edition.",
        "",
        f"- Edition: {work['edition']} — Public Domain (published {work['pub_year']}).",
        f"- Scan: {pin['url']} ({pin.get('bytes', '?')} bytes; {hashes}).",
        f"- Pages: {n} PDF pages, 1–{n}, complete and unique; {with_text} with recognized lines.",
        f"- OCR: Kraken, model `{model_id}` — {model['file']} ({model['license']}, DOI {model.get('doi', 'n/a')},"
        f" {model['url']}). The model is credited; it places no terms on its output.",
        "- Licence of this file: the OCR output is dedicated to the public domain under CC0-1.0;",
        "  the underlying edition is in the public domain.",
        f"- Release: `{tag}`. Format: JSONL, one row per PDF page in page order (`{OCR_FORMAT}`).",
        "",
    ])


def build(tag: str, manifest_path: Path, counts_path: Path, works_args: List[str], out: Path,
          title: str) -> Dict[str, Any]:
    out = out.resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_id = {w["id"]: w for w in manifest["works"]}
    models = manifest["models"]
    counts = load_counts(counts_path)
    stage = out.parent / (out.name + ".stage")
    stage.mkdir(parents=True, exist_ok=True)
    items: List[Dict[str, Any]] = []
    ocr_works: List[Dict[str, Any]] = []
    for arg in works_args:
        work_id, _, dirs_s = arg.partition("=")
        work = by_id.get(work_id)
        if work is None:
            raise BuildError(f"{work_id}: not in scan manifest")
        if work.get("license") != "Public Domain":
            raise BuildError(f"{work_id}: scan licence {work.get('license')!r} is not Public Domain")
        n = counts.get(work["url"])
        if n is None:
            raise BuildError(f"{work_id}: no true PDF page count for {work['url']}")
        pages, notes = merge_pages(work_id, [Path(d) for d in dirs_s.split(",")])
        want = set(range(1, n + 1))
        missing, extra = sorted(want - set(pages)), sorted(set(pages) - want)
        if missing or extra:
            raise BuildError(f"{work_id}: pages incomplete for {n}-page PDF: missing {missing[:10]}"
                             f"{'…' if len(missing) > 10 else ''} ({len(missing)}), extra {extra[:10]}")
        rows = [json.loads(pages[i]) for i in range(1, n + 1)]
        model_ids = {r["model_id"] for r in rows}
        if len(model_ids) != 1:
            raise BuildError(f"{work_id}: mixed OCR models {sorted(model_ids)}")
        model_id = model_ids.pop()
        model = models[model_id]
        for r in rows:
            if model.get("md5") and r.get("model_md5") not in (None, "none", model["md5"]):
                raise BuildError(f"{work_id} p{r['pdf_page']}: model md5 {r['model_md5']} != manifest")
            if model.get("sha256") and r.get("model_sha256") not in (None, model["sha256"]):
                raise BuildError(f"{work_id} p{r['pdf_page']}: model sha256 mismatch")
        with_text = sum(1 for r in rows if r.get("line_count"))
        pin = scan_pin(work)
        wdir = stage / work_id
        wdir.mkdir(exist_ok=True)
        jsonl = wdir / f"{work_id}.jsonl"
        jsonl.write_bytes(b"".join(pages[i] + b"\n" for i in range(1, n + 1)))
        note = wdir / "README.md"
        note.write_text(readme(work, pin, model_id, model, n, with_text, tag), encoding="utf-8")
        items.append({
            "id": work_id,
            "category": "reference",
            "title": f"{work['title']} — raw page OCR (UNPROOFREAD)",
            "language": work.get("language", ""),
            "license": "CC0-1.0",
            "attribution": (f"Edition: {work['edition']} (Public Domain); scan {pin['url']}. "
                            f"OCR model {model_id} ({model['license']}, {model.get('doi', model['url'])}), credited; "
                            "OCR output CC0-1.0, unproofread."),
            "path": str(jsonl),
            "note_path": str(note),
            "flags": ["unproofread", "uncorrected"],
        })
        ocr_works.append({
            "work": work_id,
            "title": work["title"],
            "author": work.get("author"),
            "edition": work["edition"],
            "language": work.get("language"),
            "source_url": work.get("details_url") or work["url"],
            "scan": pin,
            "license": "Public Domain",
            "ocr_license": "CC0-1.0",
            "ocr_model": {"id": model_id, "file": model["file"], "license": model["license"],
                          "doi": model.get("doi"), "url": model["url"]},
            "artifact_item": work_id,
            "jsonl_sha256": hashlib.sha256(jsonl.read_bytes()).hexdigest(),
            "pdf_pages": n,
            "pages_with_detected_lines": with_text,
            "merge_notes": notes,
        })
        print(f"[raw-ocr] {work_id}: {n} pages complete, {with_text} with text, model {model_id}"
              + (f"; {len(notes)} merge note(s)" if notes else ""))
    exp.build_release(tag, items, out, base_dir=stage)
    ocr_manifest = {"format": OCR_FORMAT, "status": "unproofread OCR", "flags": ["unproofread", "uncorrected"],
                    "release_tag": tag, "title": title, "works": ocr_works}
    om = out / "ocr-manifest.json"
    om.write_text(json.dumps(ocr_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with (out / "SHA256SUMS.txt").open("a", encoding="utf-8") as fh:
        fh.write(f"{exp.sha256_file(om)}  ocr-manifest.json\n")
    errors = exp.verify_release(out)
    if errors:
        raise BuildError("verify failed: " + "; ".join(errors))
    return ocr_manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--page-counts", type=Path, required=True)
    ap.add_argument("--work", action="append", required=True, help="work_id=dir[,dir...]")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    try:
        build(a.tag, a.manifest, a.page_counts, a.work, a.out, a.title)
    except (BuildError, exp.ReleaseGuardError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"[raw-ocr] VERIFIED {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
