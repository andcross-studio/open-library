# andcross open library

**Public-domain and openly licensed Bibles, Church Fathers, Christian books and lexicons, as open data with every source and licence beside it.**

[![andcross's own work: CC0-1.0](https://img.shields.io/badge/andcross's_own_work-CC0_1.0-lightgrey.svg)](LICENSE)
[![Sources: PD, CC BY, CC BY-SA](https://img.shields.io/badge/sources-PD_%C2%B7_CC_BY_%C2%B7_CC_BY--SA-lightgrey.svg)](LICENSING.md)
[![Site: andcross.studio](https://img.shields.io/badge/site-andcross.studio-black.svg)](https://andcross.studio/)
[![REST API: no key](https://img.shields.io/badge/REST_API-no_key-black.svg)](https://andcross.studio/developers/)
[![MCP server: no auth](https://img.shields.io/badge/MCP_server-no_auth-black.svg)](https://andcross.studio/developers/#mcp)

This is andcross's bulk download: [andcross.studio](https://andcross.studio/), its API and its MCP
server all point here for the whole library at once. What andcross made (code, ledgers, clean-room transcriptions and tables) is dedicated to the public
domain under [CC0 1.0](LICENSE). Texts and data from others keep their own licences: public domain,
CC BY or CC BY-SA, kept apart in their own folders and release archives, with the credit in
[ATTRIBUTION.md](ATTRIBUTION.md) and in the `NOTICE.txt` of each CC BY or CC BY-SA archive. Nothing here is non-commercial or
no-derivatives. The rules are in [LICENSING.md](LICENSING.md).

## Quick start

**Download.** Clone the repository, or take the [zip of `master`](https://github.com/andcross-studio/open-library/archive/refs/heads/master.zip).
The large editions, alignment databases and OCR outputs are on the
[releases page](https://github.com/andcross-studio/open-library/releases), with checksums.

```sh
git clone --depth 1 https://github.com/andcross-studio/open-library.git
```

**Use the data with nothing installed.** Everything here is a plain file: tables are tab-separated text, records are JSON, and
releases are `.tar.gz` archives with their checksums. The [index](data/live/index/) has one line for each resource, naming the release
and the archive it is in. For the World English Bible:

```sh
grep -h '"bible:web"' data/live/index/bible.jsonl      # its "tag" and "archive"
base=https://github.com/andcross-studio/open-library/releases/download/TAG
curl -fLO "$base/ARCHIVE" && curl -fLO "$base/SHA256SUMS.txt"
sha256sum --ignore-missing -c SHA256SUMS.txt           # on a Mac: shasum -a 256 --ignore-missing -c SHA256SUMS.txt
tar -xzf ARCHIVE files/bible.web
gzip -dc files/bible.web/*.points.tsv.gz | cut -f4     # one JSON record a line
```

**Or let `./openlib` do it.** It fetches a resource, checks it line by line against the index in this repository, and prints its words:

```sh
./openlib find web bible                 # what there is
./openlib get bible:web                  # fetch and check it; kept in build/openlib/
./openlib read bible:web John.3.16       # or a whole book: John
./openlib check some.points.tsv.gz       # check a file you already have
```

It is written in [Blood](https://blood-lang.org), in [`blood/`](blood/). The first run fetches the pinned compiler, checks it and builds
the program, which takes a few minutes and needs Clang 16 or later, on an Apple silicon Mac or on Linux. After that it starts at once.

**The API, in one call.** The same library is served live at `https://andcross.studio/api/v1`: free,
read-only, no key, JSON with a citation and licence on every passage
([docs](https://andcross.studio/developers/), [OpenAPI](https://andcross.studio/api/v1/openapi.json)).

```sh
curl https://andcross.studio/api/v1/passages/bible:kjv/John.3.16
```

**The MCP server, in one command.** AI agents can resolve, read, search and cite the same texts
through `https://andcross.studio/mcp` (Streamable HTTP, no auth, read-only). In Claude Code:

```sh
claude mcp add --transport http andcross https://andcross.studio/mcp
```

Setup for Claude, Cursor, VS Code and ChatGPT is on the
[developers page](https://andcross.studio/developers/#mcp). The API and the MCP server serve only
openly licensed texts, and the MCP server leaves out anything whose catalog entry bars AI use.

## Cite this dataset

If you use this data in research, please cite it. GitHub's "Cite this repository" button reads
[CITATION.cff](CITATION.cff). In BibTeX:

```bibtex
@misc{andcross_open_library,
  author       = {{andcross}},
  title        = {andcross open library: public-domain and openly licensed Christian texts, Bibles and lexicons},
  url          = {https://github.com/andcross-studio/open-library},
  note         = {Dataset. andcross's own work CC0 1.0; sources under their own licences},
  year         = {2026}
}
```

When you use a CC BY or CC BY-SA source from here, credit it as well, with the attribution text in
[ATTRIBUTION.md](ATTRIBUTION.md) (or the archive's `NOTICE.txt`).

## About this repository

**A Public Domain (`CC0-1.0`) open-source toolkit and clean-room dataset repository for classical Christian literature, Public Domain & open-licensed Bibles, transparent "Classic Car Restoration" ledgers, historical lexicons, interlinear word alignments, and reproducible multi-script OCR.**

---

## Mission

Two thousand years of Christian writings, biblical manuscripts, lexicons, and translations belong to the whole world—not locked inside paywalls, non-commercial silos, or brittle proprietary databases.

This repository publishes:
1. **Transparent "Classic Car Restoration" Ledgers ([`cc0/restoration/`](cc0/restoration/)):** A 28-op JSONL schema (`*.corrections.jsonl`), exact-match applier (zero silent misses), upstream-fix transparency (`op: "listed"`), house-rule aggregator, `andcross-book/1` exporter, and Markdown Corrections page generator preserving every unmodified original reading alongside every documented repair.
2. **Clean-room, dual-jurisdiction Worldwide Public Domain datasets & pipelines** (`US <= 1930` AND `EU/UK death <= 1955`), dedicated to the Public Domain under [`CC0-1.0`](LICENSE) — spanning Pre-800s Church Fathers, Early Non-Christian Historians, 9th–15th c. Medieval Core, Reformation/Anabaptist/Puritan classics, 18th–19th c. Awakenings & Reference Classics, Historical Heresies Primary Sources, Wave 1 Manuscripts / Textual Variants / Canon Journey / IIIF, Patristic Interlinear (Greek, Latin, Syriac), the complete Mosul 1887–1891 Syriac Peshitta Bible (OT + Deuterocanon + NT), and 16 clean Tier 1 World-Language Bibles.
3. **License-isolated GitHub Release packaging ([`scripts/export_open_release.py`](scripts/export_open_release.py), [`docs/RELEASES.md`](docs/RELEASES.md)):** Bundles clean Public Domain Bibles, reference datasets, and restoration ledgers into strictly isolated `cc0-pd`, `cc-by`, and `cc-by-sa` `.tar.gz` archives with SHA-256 checksums—never committing large binaries to Git.
4. **Strict, automated license hygiene ([`scripts/check_open.py`](scripts/check_open.py)):** Enforces zero `NC`/`ND` contamination, zero leaked secrets, zero proprietary Bibles, zero bloated binaries in Git, and 100% passing unit tests across the entire repository.

---

## Directory Map

| Path | Description | License Bucket |
|---|---|---|
| [`cc0/restoration/`](cc0/restoration/) | Transparent "Classic Car Restoration" Ledger schema (`SCHEMA.md`), 28-op validator, exact-match applier, `andcross-book/1` exporter, and Markdown Corrections page generator (`restoration_ledger.py`) | `CC0-1.0` |
| [`cc0/pipelines/pre800-wave3/`](cc0/pipelines/pre800-wave3/) | SHA-256-pinned fetcher, parser, and deterministic emitter for Wave 3 pre-800s patristic writings (English PD, Latin PD, isolated Greek/Wikisource CC BY-SA) | `CC0-1.0` code; PD / isolated `CC BY-SA 4.0` outputs |
| [`cc0/pipelines/early-historians/`](cc0/pipelines/early-historians/) | Early Non-Christian Historians & Primary Witnesses (Josephus, Philo, Tacitus, Pliny, Suetonius, Julian, Ammianus, Procopius, etc.) with EN↔Greek/Latin section alignment | `CC0-1.0` code; PD English & Latin / isolated `CC BY-SA 4.0` Greek |
| [`cc0/pipelines/patristic-interlinear/`](cc0/pipelines/patristic-interlinear/) | Patristic & historical English ↔ Greek/Latin/Syriac section & UTF-16 word-span interlinear engine + 6-field raw-DEFLATE morphological tagger | `CC0-1.0` code |
| [`cc0/pipelines/historic-books/`](cc0/pipelines/historic-books/) | Reusable Worldwide-PD ingestion pipeline across 4 SHA-256-pinned waves (213 works): Reformation/Anabaptist/Puritan (65), 18th–19th c. Awakenings & Reference Classics incl. 66/66 Matthew Henry (74), 9th–15th c. Medieval Core (37), & Historical Heresies Primary Sources across 11 families (37) | `CC0-1.0` code; Worldwide PD / scoped Wikisource `CC BY-SA 4.0` outputs |
| [`cc0/pipelines/manuscripts/`](cc0/pipelines/manuscripts/) | Wave 1 Manuscripts, Textual Variants, Canon Journey & IIIF pipeline: curated `CC0-1.0` NT variants (218 across all 27 books) & 76-book Canon Journey, Tier A IIIF vs Tier B link-only guards, 5-family NT matrix, TAHOT OT apparatus, & isolated CNTR Class-1 witnesses | `CC0-1.0` code & curated JSONL; `CC0`/`PD`/`CC BY 4.0` pack; isolated `CC BY-SA 4.0` CNTR pack |
| [`cc0/pipelines/world-bibles/`](cc0/pipelines/world-bibles/) | Wave 1 World-Language Open-Licensed Bibles ingester (16 clean Tier 1 languages, 22 full Bibles, Universal Verse Hub `hk`, multilingual poetic projection, RTL/CJK SQLite packs) | `CC0-1.0` code; PD / CC0 / CC BY / isolated `CC BY-SA 4.0` packs |
| [`cc0/art/dore-1866/`](cc0/art/dore-1866/) | Gustave Doré's 243 Bible plates (Tours, 1866): plate table with verses (OSIS, `vk`, `hk`) and pinned Wikimedia Commons / BnF sources, the four-corner rectify + curved-edge mesh recipe with the owner's acceptance bars, the DDColor colour step, and per-variant release archives (originals, processed, colourized, thumbnails) | `CC0-1.0` (our edits and code); plates Public Domain |
| [`cc0/scripture/syriac-peshitta/`](cc0/scripture/syriac-peshitta/) | Complete Mosul 1887–1888 Syriac Peshitta OT + Deuterocanon split TSVs (`peshitta-ot1-mosul1887.tsv` [13,377 verses], `peshitta-ot2-mosul1888.tsv` [13,931 verses]; 46 books, 27,308 verses) + 121-op Classic Car Restoration ledger (`peshitta-ot-mosul.corrections.jsonl`) | `CC0-1.0` / Worldwide PD (`Apache-2.0` Kraken OCR) |
| [`pipelines/cloud-ocr/`](pipelines/cloud-ocr/) | Resumable multi-script Colab GPU OCR worker, 2-GPU orchestrator, and 60-volume verified Worldwide-PD scan manifest (Syriac, Latin, Polytonic Greek) | `CC0-1.0` code; PD scans; `Apache-2.0`/`CC BY 4.0` OCR models |
| [`pipelines/syriac-peshitta/`](pipelines/syriac-peshitta/) | Clean-room Syriac Peshitta OCR, normalization, complete Mosul 1887–1888 OT + Deuterocanon (`parse_mosul_ot.py`, `data/mosul-ot-qa-report.json`) & Mosul 1891 NT (`parse_mosul_nt.py`) parsers, Jennings/Payne Smith lexicon OCR & parser, and Classical Syriac morphological lemmatizer | `CC0-1.0` (zero SEDRA/ETCBC/CAL) |
| [`pipelines/latin-vulgate/`](pipelines/latin-vulgate/) | Lewis & Short (1879) / Lewis (1890) → LiLa Lemma Bank linker (`lexicon/`) and Strong's ↔ Clementine Vulgate morphological aligner (`strongs-align/`) | `CC0-1.0` code; built link tables `CC BY-SA 4.0` |
| [`pipelines/word-align/`](pipelines/word-align/) | Universal hub-aligned (`hk`) Original Language (Hebrew / Greek NT / Septuagint) ↔ English UTF-16 word span aligner | `CC0-1.0` code; outputs follow input license |
| [`pipelines/crossrefs/`](pipelines/crossrefs/) | Intra-biblical quotation/allusion builder, TSK + OpenBible deduplicator, cross-reference lexical echo finder, and standalone versification hub utilities | `CC0-1.0` code; see [`ATTRIBUTION.md`](ATTRIBUTION.md) |
| [`pipelines/citations/`](pipelines/citations/) | Scripture citation extractor for historical books and footnote reference parser (`citations.py`, `note_refs.py`) | `CC0-1.0` |
| [`pipelines/i18n/`](pipelines/i18n/) | Localized Bible book name extractor (`extract_book_names.py`) for open-licensed USFM Bibles | `CC0-1.0` code |
| [`data/lexicon/syriac/`](data/lexicon/syriac/) | Committed clean-room Syriac lexicons: `jennings-1926.tsv` (2,693 entries) & `payne-smith-1903.tsv` (13,517 entries) | `CC0-1.0` / Worldwide PD |
| [`data/scripture/`](data/scripture/) | `peshitta-nt-mosul1891.tsv` (7,953 verses), `poetic-structure.tsv` (10,018 hub verses), `kjv-versification.tsv`, `lxx-versification.tsv`, & `book-names-i18n.json` | `CC0-1.0` / PD / MIT metadata |
| [`data/chronology/`](data/chronology/) | Canonical Church History Ages taxonomy (`ages.ts`, `ages.json`, `movements.json`, `chronology.json`) | `CC0-1.0` |
| [`docs/`](docs/) | Release publishing guide ([`RELEASES.md`](docs/RELEASES.md)), 1st–19th century PD roadmap ([`century-audit-1-1900.md`](docs/century-audit-1-1900.md)), & open World Bibles audit ([`world-bibles-catalog.md`](docs/world-bibles-catalog.md)) | `CC0-1.0` |
| [`scripts/`](scripts/) | Automated CI hygiene gate ([`check_open.py`](scripts/check_open.py)) & license-isolated GitHub Release exporter ([`export_open_release.py`](scripts/export_open_release.py)) | `CC0-1.0` |
| [`cc0/`](cc0/), [`upstream/cc-by/`](upstream/cc-by/), [`upstream/cc-by-sa/`](upstream/cc-by-sa/) | Strict license bucket boundaries for generated datasets | Isolated per [`LICENSING.md`](LICENSING.md) |

---

## Browse recent datasets

- [World Bible verse text, Aramaic and Gothic witnesses, and Odes](data/scripture/december-2026/)
- [Download editions, alignment databases, source OCR, and checksums](https://github.com/andcross-studio/open-library/releases)

## Quickstart

### 1. Verify Everything Offline (Python 3.10+, stdlib only)

Run the automated hygiene gate and every offline unit test suite across `pipelines/`, `cc0/`, and `scripts/`:

```bash
python3 -I scripts/check_open.py --verbose
```

### 2. Validate & Render a Classic Car Restoration Ledger

```bash
python3 -I cc0/restoration/restoration_ledger.py validate path/to/vol.corrections.jsonl
python3 -I cc0/restoration/restoration_ledger.py render \
  --title "Ante-Nicene Fathers, Vol. I" \
  --ledger path/to/vol.corrections.jsonl \
  --note path/to/corrections-note.md
```

### 3. Export License-Isolated Public Domain Bibles & Reference Releases

```bash
# Bundle committed CC0-1.0 / PD datasets into deterministic .tar.gz archives (outside git)
python3 -I scripts/export_open_release.py export \
  --tag v2026.12.0 \
  --from-repo \
  --out dist/v2026.12.0

# Verify SHA256SUMS.txt, embedded manifests, and strict bucket isolation
python3 -I scripts/export_open_release.py verify dist/v2026.12.0
```

See [`docs/RELEASES.md`](docs/RELEASES.md) for full multi-bucket Bible, reference, and restoration-ledger GitHub Release workflows.

### 4. Cloud GPU OCR & Worldwide-PD Historical Pipelines

```bash
# Validate dual-jurisdiction PD manifests offline (zero network)
python3 -I pipelines/cloud-ocr/colab_orchestrator.py validate
python3 -I cc0/pipelines/pre800-wave3/fetch_wave3.py --check
python3 -I cc0/pipelines/early-historians/fetch.py --check
python3 -I cc0/pipelines/historic-books/ingest.py verify \
  --manifest cc0/pipelines/historic-books/sources_reformation.json --require-pinned
python3 -I cc0/pipelines/historic-books/ingest_awakenings_c18_c19.py verify --require-pinned
python3 -I cc0/pipelines/historic-books/ingest_medieval_c09_c15.py verify --require-pinned
python3 -I cc0/pipelines/historic-books/ingest_historical_heresies.py verify --require-pinned
python3 -I cc0/pipelines/world-bibles/ingest_world_bibles.py --check
```

---

## Licensing & Attribution

- **Original code & clean-room Public Domain data:** [`CC0 1.0 Universal`](LICENSE)
- **Strict Worldwide-PD policy & bucket isolation:** [`LICENSING.md`](LICENSING.md)
- **Complete upstream credit & SHA-256 dataset provenance:** [`ATTRIBUTION.md`](ATTRIBUTION.md)

Every contribution must pass `python3 -I scripts/check_open.py` with zero warnings or errors.
