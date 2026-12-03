# Third-party sources and licences (`pipelines/syriac-peshitta`)

Strict provenance and licence contract for the Syriac Peshitta OCR pipeline (Step 1 text layer `verse.layer = 'syr'` and Step 2 PD lexicon / `XS00001+` supplemental lemma tagging).

## Hard rules

1. **Zero NonCommercial (NC), NoDerivatives (ND), or unlicensed data.**
   The following widely circulated Syriac corpora are **strictly excluded** — never fetched, never read as a draft, never used for OCR training, and never used as an alignment or validation oracle without explicit commercial clearance:
   - **SEDRA / Beth Mardutho** (`CC BY-NC` / non-profit terms)
   - **ETCBC `peshitta`** (`CC BY-NC`)
   - **ETCBC `syrnt`** (inherits SEDRA 3 non-profit terms)
   - **CAL (Comprehensive Aramaic Lexicon)** (`© Hebrew Union College`)
   - **CrossWire `Peshitta` / `tertullian.org` (John Richards, May 2001):** claims BFBS 1905 public domain, but gives no digitization provenance demonstrating independence from Way International (1986) or SEDRA; therefore **rejected**.
   - **eBible.org:** carries no Classical Syriac (`syr`/`syc`) Peshitta in `translations.csv` (only modern Assyrian Neo-Aramaic `aii`, `© 2014 Aramaic Bible Translation, Inc.`); therefore **not applicable**.
   - **Internet Archive `syriacbible00lond`:** erroneously dated `1823` in IA metadata, but visual inspection of leaf `n970` shows an `1898` Modern Syriac (Assyrian Neo-Aramaic) Bible; therefore **rejected**.
2. **Pure Public Domain scans only.** Every Bible and lexicon scan in `sources.json` is an authentic pre-1927 print edition whose authors/editors died >70 years ago (public domain in the United States and in life+70 jurisdictions worldwide), hosted openly on the Internet Archive (`access-restricted-item: false`).
3. **Permissive OSI-approved OCR models only.** Every pinned OCR engine and weight file is **Apache-2.0** (and its training data, where third-party, is **CC BY 4.0** with documented zero-existing-digital-text provenance).
4. **Never commit raw scans or model binaries.** All downloaded files live under git-ignored `pipelines/syriac-peshitta/.data/` (or `$SYRPESHITTA_DATA`) and are verified by both exact byte length and SHA-256 in `fetch.py`.

## Pinned sources (`sources.json`)

### OCR engines & models (Apache-2.0)

| ID | Work / Model | Licence | Provenance |
|---|---|---|---|
| `tessdata-syr` | Tesseract `tessdata_best/syr.traineddata` (`9ddc24e7`) | Apache-2.0 | `github.com/tesseract-ocr/tessdata_best` |
| `kraken-mosul-model` | Vocalized East Syriac print recognition for the Mosul Peshitta (`mosul_east_syriac.safetensors`) | Apache-2.0 | Zenodo `10.5281/zenodo.24615674`; fine-tuned from PP-OCRv6 medium (`10.5281/zenodo.21788410`, Apache-2.0) with Kraken 7.2 (Apache-2.0) on `10.5281/zenodo.24615334` (CC BY 4.0, transcribed directly from IA `bibliasacrajuxta03unse` scans with zero existing digital text used) |
| `kraken-mosul-column-order` | `column_order.py` (ALTO RTL two-column reader) | Apache-2.0 | Zenodo `10.5281/zenodo.24615674` |

### Public-domain Peshitta scans (Step 1)

| ID | Edition | Date | Script | IA Item | Licence |
|---|---|---|---|---|---|
| `mosul-1887-ot1-pdf` | *Biblia Sacra juxta versionem simplicem quae dicitur Pschitta*, Tomus I (Mosul: Typis Fratrum Praedicatorum) | 1887 | East Syriac (vocalized) | `bibliasacrajuxta01unse` | Public Domain (ed. C. J. David d. 1890, G. E.-J. Khayyath d. 1899) |
| `mosul-1888-ot2-pdf` | *Biblia Sacra ... Pschitta*, Tomus II (Mosul) | 1888 | East Syriac (vocalized) | `bibliasacrajuxta02unse` | Public Domain |
| `mosul-1891-nt-pdf` | *Biblia Sacra ... Pschitta*, Tomus III: Novum Testamentum (Mosul) | 1891 | East Syriac (vocalized) | `bibliasacrajuxta03unse` | Public Domain |
| `bfbs-1905-nt-jp2` | *The New Testament in Syriac* (London: British & Foreign Bible Society; Gwilliam, Pinkerton, Gwynn) | 1905–1920 | West Syriac / Serto (vocalized) | `newtestamentinsy00lond` | Public Domain (Gwilliam d. 1913, Pinkerton d. 1916, Gwynn d. 1917) |
| `urmia-1913-ot-pdf` | *Old Testament in Syriac*, Peshitto Version, reprinted from the Urmiah Edition of 1852 (London: Trinitarian Bible Society) | 1852 / 1913 | East Syriac (vocalized) | `oldtestamentins00lond` | Public Domain |
| `lee-1823-bible-pdf` | *Vetus et Novum Testamentum Syriace* (London: BFBS; ed. Samuel Lee) | 1823 | West Syriac / Serto (unvocalized) | `vetusetnovumtest00lees` | Public Domain (Samuel Lee d. 1852) |
| `bfbs-1914-pent-pdf` | *Pentateuchus Syriace post Samuelem Lee* (London: BFBS; Barnes, Mitchell, Pinkerton) | 1914 | Estrangela (unvocalized) | `ktavadeauritaauk00lees` | Public Domain (Barnes d. 1938, Mitchell d. 1917, Pinkerton d. 1916) |

### Public-domain Syriac lexicons (Step 2)

| ID | Work | Date | IA Item | Licence | Committed Output |
|---|---|---|---|---|---|
| `payne-smith-1903-pdf` | J. Payne Smith (Mrs. Margoliouth), *A Compendious Syriac Dictionary, founded upon the Thesaurus Syriacus of R. Payne Smith, D.D.* (Oxford: Clarendon Press) | 1903 | `compendioussyria00payn` | Public Domain worldwide (R. Payne Smith d. 1895, J. Payne Smith d. 1933) | `data/lexicon/syriac/payne-smith-1903*.tsv` (Tesseract 5 Apache-2.0 `eng` + `tessdata_best/syr.traineddata`) |
| `jennings-1926-pdf` | William Jennings, *Lexicon to the Syriac New Testament (Peshitta)* (Oxford: Clarendon Press) | 1926 | `lexicontosyriacn0000jenn` | Public Domain (US PD since 2022-01-01; William Jennings d. 1927, PD in life+70 jurisdictions) | `data/lexicon/syriac/jennings-1926.tsv` (Tesseract 5 Apache-2.0 `eng` + `tessdata_best/syr.traineddata`) |

The clean-room morphological analyzer (`pipelines/syriac-peshitta/syriac_morph.py`) implements standard published Classical Syriac grammar (proclitics, possessive/object suffixes, nominal states, seyame, verbal stems Peal/Pael/Aphel/Ethpeel/Ethpaal/Ettaphal/Shaphel, and weak-root patterns) over those pure-PD lexicons, with optional read-only contextual gloss disambiguation against our existing `original.sqlite` Greek NT (`gnt`) layer. **Zero SEDRA, ETCBC, CAL, NC, or ND data is used.**
