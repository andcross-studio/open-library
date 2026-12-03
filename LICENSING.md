# Licensing & Public Domain Policy

**andcross-studio/open-library** is a standalone open-source and public-domain repository for classical Christian literature, Public Domain & open-licensed Bibles, transparent "Classic Car Restoration" ledgers, lexicons, morphological tools, interlinear word alignments, citation extractors, and reproducible OCR pipelines.

## 1. Repository Dedication (`CC0-1.0`)

Every script, pipeline, restoration-ledger tool, release exporter, OCR orchestrator, parser, normalizer, morphological analyzer, word aligner, citation extractor, schema, test suite, and clean-room Public Domain dataset authored in this repository is dedicated to the worldwide Public Domain under **[CC0 1.0 Universal](LICENSE)** (`CC0-1.0`).

You may copy, modify, distribute, and build upon all `CC0-1.0` materials in this repository for any purpose—including academic, personal, non-profit, and commercial use—without asking permission.

## 2. Dual-Jurisdiction Worldwide Public Domain Rule

Every historical print scan, primary text, and clean-room lexicon we digitize or include as Public Domain must satisfy **both** US and EU/UK copyright clearance simultaneously:

| Jurisdiction | Requirement | Threshold (as of 2026) |
|---|---|---|
| **United States** | Published at least 95 years ago | **Publication year `<= 1930`** |
| **European Union & United Kingdom** | Author, translator, and critical editor life + 70 years | **Death year `<= 1955`** |

Works that are Public Domain in only one jurisdiction (e.g., published in 1924 by a translator who died in 1962) are **excluded** from our Worldwide Public Domain manifests.

## 3. Strictly Prohibited Licenses & Sources

To keep the entire ecosystem unconditionally reusable and commercial-clean, the following are **never permitted** in active manifests, pipelines, release exports, or committed data:

- **Non-Commercial (`NC`) licenses:** `CC BY-NC`, `CC BY-NC-SA`, `CC BY-NC-ND`
- **No-Derivatives (`ND`) licenses:** `CC BY-ND`, `CC BY-NC-ND`
- **Copyleft software / documentation licenses for texts:** `GPL`, `AGPL`, `GFDL`
- **Revenue-capped or custom non-OSI weights:** e.g., Modified OpenRAIL-M with commercial revenue caps
- **Restricted scholarly databases:** SEDRA, ETCBC/BHSA (non-commercial tiers), CAL (Comprehensive Aramaic Lexicon), CATSS/CCAT, Corpus Thomisticum
- **Proprietary or modern copyrighted Bible translations** (`All Rights Reserved`, non-redistributable editions)

Automated CI ([`scripts/check_open.py`](scripts/check_open.py)) and the release exporter ([`scripts/export_open_release.py`](scripts/export_open_release.py)) enforce these restrictions programmatically.

## 4. Strict License Bucket Separation

Because some optional upstream scholarly resources and open-licensed modern Bibles carry attribution (`CC BY 4.0`, `CC BY 3.0`, `Apache-2.0`, `MIT`) or Share-Alike (`CC BY-SA 4.0`) terms, this repository and its GitHub Release archives enforce strict directory and archive isolation so Share-Alike obligations never contaminate `CC0-1.0` or `CC BY 4.0` outputs:

| Bucket / Path / Release Suffix | License | Rules |
|---|---|---|
| Root code, `pipelines/`, `scripts/`, `data/chronology/`, `data/lexicon/syriac/`, `data/scripture/peshitta-nt-mosul1891.tsv`, `data/scripture/poetic-structure.tsv`, `cc0/`, `*-cc0-pd.tar.gz` | **`CC0-1.0` / Public Domain** | Zero restrictions; zero upstream `CC BY` or `CC BY-SA` contamination. |
| `upstream/cc-by/`, `*-cc-by.tar.gz` | **`CC BY 4.0` / `CC BY 3.0` / `Apache-2.0` / `MIT`** | Commercial-clean; requires attribution per [`ATTRIBUTION.md`](ATTRIBUTION.md) and embedded `NOTICE.txt`. |
| `upstream/cc-by-sa/`, `*-cc-by-sa.tar.gz` | **`CC BY-SA 4.0`** | Commercial-clean; requires attribution and Share-Alike for derivatives. Strictly isolated from `cc0/` and `upstream/cc-by/`. |

### Pipeline & Dataset Output Licensing Notes

- **`cc0/restoration/`**: Schema, validator, applier, exporter, Markdown renderer, and original restoration ledgers are `CC0-1.0`.
- **`cc0/pipelines/pre800-wave3/`**: Code is `CC0-1.0`. English and Latin PD texts emit to `pd-patristic` resources; Wikisource Pseudo-Macarius and First1KGreek Greek TEI emit to strictly isolated `*-cc-by-sa` resources.
- **`cc0/pipelines/early-historians/`**: Code is `CC0-1.0`. All English translations and Latin Library originals emit to `pd-classical`; Perseus/First1KGreek Greek originals emit strictly to isolated `history:orig-greek-cc-by-sa`.
- **`cc0/pipelines/patristic-interlinear/`**: Code is `CC0-1.0`. Alignment outputs inherit the license of the source text pair and lexicon index chosen at build time.
- **`cc0/pipelines/historic-books/`**: Code and Worldwide-PD Reformation/Anabaptist/Puritan outputs are `CC0-1.0` / PD; optional Wikisource original-language transcriptions carry isolated `CC BY-SA 4.0`.
- **`cc0/pipelines/world-bibles/`**: Code is `CC0-1.0`. Each of the 22 verified Wave 1 Bibles is packaged into its own license-isolated bucket (`pd`/`cc0`, `cc-by`, or isolated `cc-by-sa` on-demand pack). Held languages with unresolved copyright or corrupt upstream text (`ko`, `ja`, `id`, `ro`) are blocked by code.
- **`cc0/art/dore-1866/`**: Code, plate table and andcross's edits of the plates (straightening, cropping, tone levels, colourization, thumbnails) are `CC0-1.0`; the 1866 engravings and the faithful scans of them are Public Domain. The DDColor colour model (`Apache-2.0`) is a tool only: neither its code nor its weights is in the repository or any archive.
- **`pipelines/cloud-ocr/`**: Code and manifest are `CC0-1.0`. Every scan in `manifest.json` is Worldwide Public Domain; every OCR engine and weight file is `Apache-2.0` or `CC BY 4.0`.
- **`pipelines/syriac-peshitta/`**: Code, Mosul 1891 Peshitta NT text (`data/scripture/peshitta-nt-mosul1891.tsv`), and Jennings 1926 / Payne Smith 1903 lexicons (`data/lexicon/syriac/`) are 100% clean-room Public Domain (`CC0-1.0`).
- **`pipelines/latin-vulgate/`**: Code is `CC0-1.0`. Built link tables combining Perseus XML and LiLa (`CC BY-SA 4.0`) belong in `upstream/cc-by-sa/`.
- **`pipelines/word-align/` & `pipelines/crossrefs/`**: Code is `CC0-1.0`. Outputs follow input license (`PD` for TSK/BSB/MSB, `CC BY 4.0` for STEPBible/OpenBible, `CC BY-SA 4.0` when Swete LXX morphology is included).
- **`pipelines/citations/` & `pipelines/i18n/`**: Code is `CC0-1.0`. `data/scripture/book-names-i18n.json` records factual localized book names with embedded provenance; `data/scripture/poetic-structure.tsv` contains numeric structural lineation ratios derived from `BSB` (`CC0-1.0`) and `WEB` (`PD`).

## 5. Binary & Size Hygiene

Git tracks source code, schemas, documentation, and compact plain-text datasets (`< 5 MiB` per file). Raw PDFs, JP2 archives, OCR model weights (`.safetensors`, `.mlmodel`, `.traineddata`), SQLite databases, and compressed `.tar.gz`/`.xz`/`.zip` release archives are git-ignored and published reproducibly via [`scripts/export_open_release.py`](scripts/export_open_release.py) and GitHub Releases (see [`docs/RELEASES.md`](docs/RELEASES.md)).
