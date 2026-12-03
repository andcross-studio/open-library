# Licensing & Public Domain Policy

**andcross-studio/open-library** is a standalone open-source and public-domain repository for classical Christian literature, original-language Scripture corpora, lexicons, morphological tools, word alignments, citation extractors, and reproducible OCR pipelines.

## 1. Repository Dedication (`CC0-1.0`)

Every script, pipeline, OCR orchestrator, parser, normalizer, morphological analyzer, word aligner, citation extractor, schema, test suite, and clean-room Public Domain dataset authored in this repository is dedicated to the worldwide Public Domain under **[CC0 1.0 Universal](LICENSE)** (`CC0-1.0`).

You may copy, modify, distribute, and build upon all `CC0-1.0` materials in this repository for any purpose—including academic, personal, non-profit, and commercial use—without asking permission.

## 2. Dual-Jurisdiction Worldwide Public Domain Rule

Every historical print scan, primary text, and clean-room lexicon we digitize or include as Public Domain must satisfy **both** US and EU/UK copyright clearance simultaneously:

| Jurisdiction | Requirement | Threshold (as of 2026) |
|---|---|---|
| **United States** | Published at least 95 years ago | **Publication year `<= 1930`** |
| **European Union & United Kingdom** | Author, translator, and critical editor life + 70 years | **Death year `<= 1955`** |

Works that are Public Domain in only one jurisdiction (e.g., published in 1924 by a translator who died in 1962) are **excluded** from our Worldwide Public Domain manifests.

## 3. Strictly Prohibited Licenses & Sources

To keep the entire ecosystem unconditionally reusable and commercial-clean, the following are **never permitted** in active manifests, pipelines, or committed data:

- **Non-Commercial (`NC`) licenses:** `CC BY-NC`, `CC BY-NC-SA`, `CC BY-NC-ND`
- **No-Derivatives (`ND`) licenses:** `CC BY-ND`, `CC BY-NC-ND`
- **Revenue-capped or custom non-OSI weights:** e.g., Modified OpenRAIL-M with commercial revenue caps
- **Restricted scholarly databases:** SEDRA, ETCBC/BHSA (non-commercial tiers), CAL (Comprehensive Aramaic Lexicon), CATSS/CCAT, Corpus Thomisticum
- **Proprietary or modern copyrighted Bible translations**

Automated CI (`scripts/check_open.py`) enforces these restrictions on every commit and pull request.

## 4. Strict License Bucket Separation

Because some optional upstream scholarly resources carry attribution (`CC BY 4.0`, `Apache-2.0`, `MIT`) or Share-Alike (`CC BY-SA 4.0`) terms, this repository enforces strict directory and provenance separation so Share-Alike obligations never contaminate `CC0-1.0` or `CC BY 4.0` outputs:

| Bucket / Path | License | Rules |
|---|---|---|
| Root code, `pipelines/`, `scripts/`, `data/chronology/`, `data/lexicon/syriac/`, `data/scripture/peshitta-nt-mosul1891.tsv`, `cc0/` | **`CC0-1.0` / Public Domain** | Zero restrictions; zero upstream CC-BY or CC-BY-SA contamination. |
| `upstream/cc-by/` | **`CC BY 4.0` / `Apache-2.0` / `MIT`** | Commercial-clean; requires attribution per [`ATTRIBUTION.md`](ATTRIBUTION.md). |
| `upstream/cc-by-sa/` | **`CC BY-SA 4.0`** | Commercial-clean; requires attribution and Share-Alike for derivatives. Strictly isolated from `cc0/` and `upstream/cc-by/`. |

### Pipeline Output Licensing Notes

- **`pipelines/cloud-ocr/`**: Code and manifest are `CC0-1.0`. Every scan in `manifest.json` is Worldwide Public Domain; every OCR engine and weight file is `Apache-2.0` or `CC BY 4.0`. OCR outputs of Worldwide-PD scans are Public Domain (`CC0-1.0`), with upstream model credit recorded in [`ATTRIBUTION.md`](ATTRIBUTION.md).
- **`pipelines/syriac-peshitta/`**: Code, Mosul 1891 Peshitta NT text (`data/scripture/peshitta-nt-mosul1891.tsv`), and Jennings 1926 / Payne Smith 1903 lexicons (`data/lexicon/syriac/`) are 100% clean-room Public Domain (`CC0-1.0`).
- **`pipelines/latin-vulgate/`**: Code is `CC0-1.0`. Reproducible builds link Public Domain dictionaries (Lewis & Short 1879, Lewis 1890, Whitaker's WORDS) and the Clementine Vulgate with Perseus TEI XML and the LiLa Lemma Bank (`CC BY-SA 4.0`) and STEPBible (`CC BY 4.0`), so built link tables carry `CC BY-SA 4.0` and belong in `upstream/cc-by-sa/`.
- **`pipelines/word-align/`**: Code is `CC0-1.0`. Output license follows the specific upstream inputs chosen at build time (`CC BY 4.0` for STEPBible TAHOT/TAGNT; `CC BY-SA 4.0` when Swete Septuagint morphological data is included).
- **`pipelines/crossrefs/`**: Code is `CC0-1.0`. TSK outputs are Public Domain; OpenBible.info and STEPBible TVTMS outputs require `CC BY 4.0` attribution; Septuagint-bridged echo rows carry `CC BY-SA 4.0`.
- **`pipelines/citations/`**: Code is `CC0-1.0`.
- **`pipelines/i18n/`**: Code is `CC0-1.0`. `data/scripture/book-names-i18n.json` aggregates factual Bible book names extracted from open-licensed USFM editions (`PD`, `CC0`, `CC BY`, `CC BY-SA`); source provenance is embedded inside the JSON manifest.

## 5. Binary & Size Hygiene

Git tracks source code, schemas, documentation, and compact plain-text datasets (`< 5 MiB` per file). Raw PDFs, JP2 archives, OCR model weights (`.safetensors`, `.mlmodel`, `.traineddata`), SQLite databases, and compressed binaries are git-ignored and fetched reproducibly via SHA-256-pinned scripts or published as separate release artifacts.
