# Open Library (`andcross-studio/open-library`)

**A Public Domain (`CC0-1.0`) open-source toolkit and clean-room dataset repository for classical Christian literature, original-language Scripture corpora, historical lexicons, word alignments, and reproducible multi-script OCR.**

[![License: CC0-1.0](https://img.shields.io/badge/License-CC0_1.0-lightgrey.svg)](LICENSE)

---

## Mission

Two thousand years of Christian writings, biblical manuscripts, lexicons, and translations belong to the whole world—not locked inside paywalls, non-commercial silos, or brittle proprietary databases.

This repository publishes:
1. **Clean-room, dual-jurisdiction Worldwide Public Domain datasets** (`US <= 1930` AND `EU/UK death <= 1955`), dedicated to the Public Domain under [`CC0-1.0`](LICENSE).
2. **Reproducible Python 3 standard-library pipelines** for multi-script Cloud GPU OCR (Syriac, Latin, Polytonic Greek), classical Syriac & Latin morphological analysis, universal hub-aligned word alignment, intra-biblical cross-references, patristic Scripture citation extraction, and localized Bible book names.
3. **Strict, automated license hygiene** (`scripts/check_open.py`) enforcing zero `NC`/`ND` contamination, zero leaked secrets, zero proprietary Bibles, and zero bloated binaries in Git.

---

## Directory Map

| Path | Description | License Bucket |
|---|---|---|
| [`pipelines/cloud-ocr/`](pipelines/cloud-ocr/) | Resumable multi-script Colab GPU OCR worker, 2-GPU orchestrator, and 60-volume verified Worldwide-PD scan manifest (Syriac, Latin, Polytonic Greek) | `CC0-1.0` code; PD scans; `Apache-2.0`/`CC BY 4.0` OCR models |
| [`pipelines/syriac-peshitta/`](pipelines/syriac-peshitta/) | Clean-room Syriac Peshitta OCR, normalization, Mosul 1891 NT parser, Jennings/Payne Smith lexicon OCR & parser, and Classical Syriac morphological lemmatizer | `CC0-1.0` (zero SEDRA/ETCBC/CAL) |
| [`pipelines/latin-vulgate/`](pipelines/latin-vulgate/) | Lewis & Short (1879) / Lewis (1890) → LiLa Lemma Bank linker (`lexicon/`) and Strong's ↔ Clementine Vulgate morphological aligner (`strongs-align/`) | `CC0-1.0` code; built link tables `CC BY-SA 4.0` |
| [`pipelines/word-align/`](pipelines/word-align/) | Universal hub-aligned (`hk`) Original Language (Hebrew / Greek NT / Septuagint) ↔ English UTF-16 word span aligner | `CC0-1.0` code; outputs follow input license |
| [`pipelines/crossrefs/`](pipelines/crossrefs/) | Intra-biblical quotation/allusion builder, TSK + OpenBible deduplicator, cross-reference lexical echo finder, and standalone versification hub utilities | `CC0-1.0` code; see [`ATTRIBUTION.md`](ATTRIBUTION.md) |
| [`pipelines/citations/`](pipelines/citations/) | Scripture citation extractor for historical books and footnote reference parser (`citations.py`, `note_refs.py`) | `CC0-1.0` |
| [`pipelines/i18n/`](pipelines/i18n/) | Localized Bible book name extractor (`extract_book_names.py`) for open-licensed USFM Bibles | `CC0-1.0` code |
| [`data/lexicon/syriac/`](data/lexicon/syriac/) | Committed clean-room Syriac lexicons: `jennings-1926.tsv` (2,693 entries) & `payne-smith-1903.tsv` (13,517 entries) | `CC0-1.0` / Worldwide PD |
| [`data/scripture/`](data/scripture/) | `peshitta-nt-mosul1891.tsv` (7,953 verses, clean-room OCR) & `book-names-i18n.json` | `CC0-1.0` / open-licensed metadata |
| [`data/chronology/`](data/chronology/) | Canonical Church History Ages taxonomy (`ages.ts`, `ages.json`, `movements.json`, `chronology.json`) | `CC0-1.0` |
| [`docs/`](docs/) | 1st–19th century Public Domain acquisition roadmap (`century-audit-1-1900.md`) & open World Bibles catalog (`world-bibles-catalog.md`) | `CC0-1.0` |
| [`cc0/`](cc0/), [`upstream/cc-by/`](upstream/cc-by/), [`upstream/cc-by-sa/`](upstream/cc-by-sa/) | Strict license bucket boundaries for generated datasets | Isolated per [`LICENSING.md`](LICENSING.md) |
| [`scripts/check_open.py`](scripts/check_open.py) | Automated CI gate: secrets/path scan, zero NC/ND check, 5 MiB / binary check, JSON validation, and full unit test runner | `CC0-1.0` |

---

## Quickstart

### 1. Verify Everything Offline (Python 3.10+, stdlib only)

Run the automated hygiene gate and every offline unit test suite across all pipelines:

```bash
python3 -I scripts/check_open.py --verbose
```

### 2. Cloud GPU OCR for 60 Worldwide-PD Volumes (Syriac, Latin, Polytonic Greek)

```bash
# Validate dual-jurisdiction PD rules and commercial-clean model pins
python3 -I pipelines/cloud-ocr/colab_orchestrator.py validate

# Inspect queues and compute estimates
python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue syriac
python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue latin
python3 -I pipelines/cloud-ocr/colab_orchestrator.py list --queue greek
```

See [`pipelines/cloud-ocr/README.md`](pipelines/cloud-ocr/README.md) for headless Colab OAuth setup, resumable checkpointing, and GPU throughput benchmarks.

### 3. Run the Clean-Room Syriac Peshitta Morphological Lemmatizer

```bash
python3 -I pipelines/syriac-peshitta/syriac_morph.py \
  --corpus data/scripture/peshitta-nt-mosul1891.tsv \
  --lexicon-dir data/lexicon/syriac
```

### 4. Reproduce Latin Lexicon & Strong's ↔ Vulgate Alignments

```bash
python3 -I pipelines/latin-vulgate/lexicon/fetch.py
nice -n 19 python3 -I pipelines/latin-vulgate/lexicon/build.py

python3 -I pipelines/latin-vulgate/strongs-align/fetch.py
nice -n 19 python3 -I pipelines/latin-vulgate/strongs-align/build.py
```

---

## Licensing & Attribution

- **Original code & clean-room Public Domain data:** [`CC0 1.0 Universal`](LICENSE)
- **Strict Worldwide-PD policy & bucket isolation:** [`LICENSING.md`](LICENSING.md)
- **Complete upstream credit & SHA-256 dataset provenance:** [`ATTRIBUTION.md`](ATTRIBUTION.md)

Every contribution must pass `python3 -I scripts/check_open.py` with zero warnings or errors.
