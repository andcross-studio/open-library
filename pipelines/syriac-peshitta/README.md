# Syriac Peshitta OCR pipeline (`pipelines/syriac-peshitta`)

Pure public-domain Syriac Peshitta (OT + Deuterocanon + NT) OCR acquisition, normalization, and benchmarking toolchain — **zero NC / ND / SEDRA / ETCBC / CAL contamination**.

- **Architecture, source audit, pilot results & Step 1 / Step 2 plan:** [`docs/data/syriac-peshitta-pipeline.md`](../../docs/data/syriac-peshitta-pipeline.md)
- **Licences & provenance rules:** [`THIRD_PARTY.md`](THIRD_PARTY.md)
- **Pinned inputs & SHA-256 manifest:** [`sources.json`](sources.json)

## Quickstart (from a clean clone)

All scripts use Python 3.9+ standard library (plus system `tesseract`, `pdftoppm`, and `Pillow` for preprocessing in `ocr_pilot.py`; optional CPU `kraken>=7.2.0` in a git-ignored `.data/venv-kraken/` for high-accuracy Mosul East Syriac OCR).

```sh
# 1. Offline unit tests (no downloads required; Python 3.9+)
python3 -I -m unittest discover -s pipelines/syriac-peshitta -p 'test_*.py' -v

# 2. Fetch required OCR assets (tessdata_best/syr.traineddata + column_order.py, ~12 MiB)
python3 -I pipelines/syriac-peshitta/fetch.py

# 3. Fetch pilot scans + Apache-2.0 Mosul Kraken model (~460 MiB into git-ignored .data/)
python3 -I pipelines/syriac-peshitta/fetch.py --pilot

# 4. (Optional) Install CPU Kraken 7.2 into git-ignored .data/venv-kraken/
uv venv --python 3.12 pipelines/syriac-peshitta/.data/venv-kraken
uv pip install --python pipelines/syriac-peshitta/.data/venv-kraken/bin/python \
  --extra-index-url https://download.pytorch.org/whl/cpu \
  --index-strategy unsafe-best-match "kraken>=7.2.0"

# 5. Run the real 6-page OCR pilot benchmark (Genesis 1:1, Matthew 1:1, Matthew 4:11)
nice -n 19 python3 -I pipelines/syriac-peshitta/ocr_pilot.py --threads 8
# Or Tesseract-only (no Kraken venv required):
nice -n 19 python3 -I pipelines/syriac-peshitta/ocr_pilot.py --tesseract-only
```

`.data/` is git-ignored (`pipelines/syriac-peshitta/.gitignore`). Set `$SYRPESHITTA_DATA` to store downloads and pilot outputs outside the checkout. Never commit PDFs, JP2 zips, `.traineddata`, or `.safetensors` files.

## Files

| File | Purpose |
|---|---|
| `sources.json` | SHA-256 + byte-length pinned pure-PD Internet Archive scans (OT, NT, Step 2 lexicons) and Apache-2.0 OCR models |
| `fetch.py` | Reproducible downloader with strict byte-length + SHA-256 verification |
| `syriac_norm.py` | Pure-stdlib Unicode Syriac NFC normalization, canonical mark ordering, diacritic stripping, transliteration, Syriac numeral & verse parsers, ALTO two-column RTL sorter, and CER/WER evaluators |
| `ocr_pilot.py` | End-to-end 6-page OCR pilot benchmark comparing Tesseract 5 (`tessdata_best/syr`, PSM 3/4/6, raw vs Otsu+column-crop) and Kraken 7.2 (`mosul_east_syriac.safetensors`) |
| `ocr_mosul.py` | Resumable, checkpointed multi-worker CPU Kraken 7.2 OCR runner for the Mosul Peshitta (Vols. 1–3) |
| `colab_mosul_gpu.py` | Google Colab CUDA GPU Kraken 7.2 runner for Mosul Peshitta Vols. 1–3 (byte-compatible with `ocr_mosul.py`; requires `safetensors>=0.8.0` on Colab; see also [`pipelines/cloud-ocr/README.md`](../cloud-ocr/README.md)) |
| `parse_mosul_nt.py` | Mosul 1891 NT verse parser producing `data/scripture/peshitta-nt-mosul1891.tsv` |
| `parse_mosul_ot.py` | Mosul 1887–1888 OT + Deuterocanon verse parser (all 1,389 Vol. 1 + Vol. 2 pages) producing `cc0/scripture/syriac-peshitta/peshitta-ot1-mosul1887.tsv`, `peshitta-ot2-mosul1888.tsv`, optional out-of-repo combined TSVs, and `data/mosul-ot-qa-report.json` with canonical `peshitta-ot-mosul.corrections.jsonl` ledger support |
| `test_parse_mosul_ot.py` | Offline stdlib unit tests for Mosul OT + Deuterocanon parsing, mid-page splits, Psalm/Deuterocanon headings, transposed Chronicles recovery, corrections ledger, QA report, and committed TSV integrity |
| `ocr_lexicon.py` | Resumable, checkpointed bilingual Syriac+English dictionary OCR runner (hybrid English TSV layout + stacked pure-`syr` headword crops) for Jennings (1926) and Payne Smith (1903) |
| `parse_lexicon.py` | Monotonic-abjad DP parser producing clean NFC-normalized TSVs (`jennings-1926.tsv`, `payne-smith-1903.tsv`) in `build/lexicon/`, a table's correction ledger applied |
| `syriac_morph.py` | Clean-room Classical Syriac morphological analyzer & lemmatizer (proclitics, possessive/object suffixes, nominal states, seyame, Peal/Pael/Aphel/Ethpeel/Ethpaal/Ettaphal/Shaphel, weak roots, and optional read-only GNT contextual disambiguation) |
| `test_syriac_peshitta.py` | Offline stdlib unit tests for normalization, numerals, and source hygiene |
| `test_parse_mosul.py` | Offline stdlib unit tests for Mosul NT parsing and ALTO extraction |
| `test_syriac_lexicon.py` | Offline stdlib unit tests for lexicon parsing, morphological analysis, and committed TSV integrity |
| `THIRD_PARTY.md` | Strict zero-NC/zero-SEDRA licence policy and attribution register |

## Step 2 Lexicon & Morphological Lemmatizer Pipeline

```sh
# 1. Resumable bilingual OCR (writes page renders & atomic JSON checkpoints under $SYRPESHITTA_DATA/ocr-out/)
SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \
  nice -n 19 python3 -I pipelines/syriac-peshitta/ocr_lexicon.py --source jennings --workers 4
SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \
  nice -n 19 python3 -I pipelines/syriac-peshitta/ocr_lexicon.py --source payne-smith --workers 4

# 2. Parse into build/lexicon/, with Jennings's 2,088 corrections applied from its ledger. The published tables are not touched:
#    Jennings comes out as published. Payne Smith does not: until 23 December 2026 each run could keep or drop a few headwords by chance,
#    and ids are numbered by position. Published ids are permanent, so its table changes only through its ledger (data/lexicon/README.md).
SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \
  python3 -I pipelines/syriac-peshitta/parse_lexicon.py --all

# 3. Evaluate clean-room morphological lemmatizer across all 7,953 Mosul 1891 NT verses
python3 -I pipelines/syriac-peshitta/syriac_morph.py \
  --corpus data/scripture/peshitta-nt-mosul1891.tsv \
  --lexicon-dir data/lexicon/syriac
```

- **Committed pure-PD lexicons:** `data/lexicon/syriac/jennings-1926.tsv` (2,693 entries, 483 KiB) and `data/lexicon/syriac/payne-smith-1903.tsv` (13,516 entries, 2.45 MiB) — **16,209 total entries** across **13,061 unique consonantal keys** and all 22 Syriac letters.
- **Mosul 1891 NT coverage:** **98.69%** (**108,748 / 110,194** tokens across all 7,953 verses; 19,956 exact, 44,643 irregular/paradigm, 44,116 morphological, 33 conservative `ܕ↔ܪ` fuzzy; 57,823 Jennings / 21,896 Payne Smith / 29,029 curated).

## Pilot headline findings

- **Primary full-Bible engine (OT + Deuterocanon + NT):** **Kraken 7.2** + Apache-2.0 **Mosul East Syriac** model (`10.5281/zenodo.24615674`) on Princeton/IA scans of the **Mosul Peshitta (1887–1891)** achieves **0.0% consonantal CER (0/249 chars across Gen 1:1–5; 0/48 chars on Matt 4:11)** and **0.0%–2.1% full-diacritic CER** at **23–33 s/page** on CPU (8 threads). Full 1,876-page Mosul Peshitta fits in **~8–11 hours** across 2 parallel CPU workers on a multi-core workstation.
- **Secondary NT witness & fast baseline:** **Tesseract 5** (`tessdata_best/syr.traineddata`, Apache-2.0) runs at **0.9–4.5 s/page** on CPU: **0.0% consonantal CER** on Estrangela (`ktavadeauritaauk00lees`, Gen 1:1) and column-cropped Mosul Gen 1:1, **2.2%–6.2% consonantal CER** on BFBS 1905–1920 Serto NT (`newtestamentinsy00lond`, Matt 1:1 & Matt 4:11) after Otsu binarization + PSM 6, and **3.2% consonantal CER** on Urmia 1913 OT (`oldtestamentins00lond`, Gen 1:1).
