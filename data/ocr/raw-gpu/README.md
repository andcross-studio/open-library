# Raw GPU page OCR (unproofread)

Machine OCR of public-domain printed editions. We publish it as recognized, before any proofreading. Each GitHub Release holds
one `cc0-pd` archive with a JSONL file per work, with one row per PDF page in page order (format
`andcross-ocr-source-pages/1`, the same form as [`../december-2026/`](../december-2026/)). Pages 1 to N are checked
complete and unique against the scan's true PDF page count. Each work also gets a README that records the pinned scan
and the OCR model and its licence.

[`manifest.json`](manifest.json) lists every release: the asset SHA-256s and, per work, the scan pin (URL, bytes, IA SHA-1),
the OCR model, the JSONL SHA-256 and the page counts.

- **Status:** unproofread. Running heads, column numbers, apparatus and recognition errors are kept. Do not cite this
  text as a transcription. Proofread editions are published separately when they are ready.
- **Licence:** the editions are in the public domain, and our OCR output is CC0-1.0. The OCR models (Kraken; CLLG
  Polytonic Greek v3, CC-BY-4.0; Mosul East Syriac, Apache-2.0) are credited and place no terms on their output.
- **Rebuild:** use [`pipelines/cloud-ocr/build_raw_ocr_release.py`](../../../pipelines/cloud-ocr/build_raw_ocr_release.py).
