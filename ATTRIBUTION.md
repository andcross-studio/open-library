# Third-Party Attribution & Upstream Registry

All original code, schemas, documentation, and clean-room Public Domain datasets in this repository are dedicated to the Public Domain under **[CC0 1.0 Universal](LICENSE)**.

This register documents every external open-licensed model, scholarly dataset, and Public Domain print source referenced or fetched by our reproducible pipelines. See [`LICENSING.md`](LICENSING.md) for bucket isolation rules.

---

## 1. Upstream `Apache-2.0` / `MIT` / `CC BY 4.0` Resources (`upstream/cc-by/`)

| Resource | Maintainer / Source | License | Used By | Attribution Text |
|---|---|---|---|---|
| **Kraken OCR (`>= 7.2.0`)** | Benjamin Kiessling (`mittagessen/kraken`) | **Apache-2.0** | `pipelines/cloud-ocr`, `pipelines/syriac-peshitta` | Kraken OCR engine (Apache-2.0) |
| **Mosul East Syriac Kraken Model** (`mosul_east_syriac.safetensors`) | Zenodo DOI `10.5281/zenodo.24615674` | **Apache-2.0** | `pipelines/cloud-ocr`, `pipelines/syriac-peshitta` | Mosul East Syriac HTR/OCR model (`10.5281/zenodo.24615674`, Apache-2.0) |
| **Tesseract `tessdata_best`** (`syr`, `lat`, `grc`, `eng`) | `tesseract-ocr/tessdata_best` | **Apache-2.0** | `pipelines/cloud-ocr`, `pipelines/syriac-peshitta` | Tesseract OCR `tessdata_best` (Apache-2.0) |
| **CATMuS Print Latin Model** (`catmus-print-fondue-large.mlmodel`) | Zenodo DOI `10.5281/zenodo.10592716` | **CC BY 4.0** | `pipelines/cloud-ocr` | CATMuS Print (`10.5281/zenodo.10592716`, CC BY 4.0) |
| **CLLG Polytonic Greek v3 Model** (`cllg_polytonic_greek_v3.safetensors`) | Zenodo DOI `10.5281/zenodo.23999544` | **CC BY 4.0** | `pipelines/cloud-ocr` | CLLG Polytonic Greek v3 (`10.5281/zenodo.23999544`, CC BY 4.0) |
| **STEPBible-Data** (`TAHOT`, `TAGNT`, `TBESH`, `TBESG`, `TVTMS`) | Tyndale House Cambridge & STEPBible.org | **CC BY 4.0** | `pipelines/word-align`, `pipelines/crossrefs`, `pipelines/latin-vulgate` | STEPBible Data (www.STEPBible.org), Tyndale House Cambridge, CC BY 4.0 |
| **OpenBible.info Cross-References** | Stephen Smith / OpenBible.info | **CC BY 4.0** | `pipelines/crossrefs` | Cross references: OpenBible.info, CC BY 4.0 (www.openbible.info) |
| **SIL `libpalaso` Versification Tables** (`eng.vrs`, `org.vrs`, `lxx.vrs`, `vul.vrs`) | SIL Global (`sillsdev/libpalaso`) | **MIT** | `pipelines/crossrefs/versification` | Versification tables: SIL Global `libpalaso` (MIT License) |

---

## 2. Upstream `CC BY-SA 4.0` Resources (`upstream/cc-by-sa/`)

These datasets are strictly isolated to pipelines that explicitly opt into them. Derived datasets incorporating these sources must be distributed under `CC BY-SA 4.0` with attribution and never mixed into `cc0/` outputs.

| Resource | Maintainer / Source | License | Used By | Attribution Text |
|---|---|---|---|---|
| **LiLa Knowledge Base Lemma Bank** | CIRCSE Research Centre, Università Cattolica del Sacro Cuore | **CC BY-SA 4.0** | `pipelines/latin-vulgate` | LiLa: Linking Latin Knowledge Base Lemma Bank, CIRCSE, CC BY-SA 4.0 |
| **Perseus Digital Library XML** (Lewis & Short 1879, Elementary Lewis 1890) | Perseus Digital Library, Tufts University | **CC BY-SA 4.0** (XML markup; underlying 1879/1890 text is Public Domain) | `pipelines/latin-vulgate` | Perseus Digital Library (Tufts University), CC BY-SA 4.0 |
| **Swete Septuagint Morphological Data** | First1KGreek / Hidden Manna / QuantForge | **CC BY-SA 4.0** | `pipelines/word-align`, `pipelines/crossrefs` | Swete Septuagint word/morphology data via First1KGreek / Hidden Manna / QuantForge (CC BY-SA 4.0) |

---

## 3. Worldwide Public Domain Sources (`cc0/`)

All primary scans and historical texts below meet our dual-jurisdiction Worldwide Public Domain criteria (US published `<= 1930` AND EU/UK author/editor death `<= 1955`), or are explicitly dedicated to the Public Domain (`CC0-1.0`):

- **Mosul Peshitta (1887–1891)** — Clemens Joseph David (d. 1890), Dominican Press, Mosul (Vols. 1–3; Princeton Theological Seminary / Internet Archive scans)
- **BFBS Syriac New Testament (1905–1920)** — G. H. Gwilliam (d. 1913) & J. Gwynn (d. 1917), British and Foreign Bible Society
- **William Jennings (d. 1927), *Lexicon to the Syriac New Testament (Peshitta)*** (Oxford: Clarendon Press, 1926) — clean-room OCR committed at [`data/lexicon/syriac/jennings-1926.tsv`](data/lexicon/syriac/jennings-1926.tsv)
- **Jessie Payne Smith / Margoliouth (d. 1933), *A Compendious Syriac Dictionary*** (Oxford: Clarendon Press, 1903) — clean-room OCR committed at [`data/lexicon/syriac/payne-smith-1903.tsv`](data/lexicon/syriac/payne-smith-1903.tsv)
- **Clementine Vulgate (1592 / Hetzenauer 1906)** — Public Domain
- **William Whitaker's WORDS** — Public Domain (dedicated by William Whitaker, d. 2010)
- **Lewis & Short (1879) & Elementary Lewis (1890)** — Public Domain text (Charlton T. Lewis d. 1904; Charles Short d. 1886)
- **Treasury of Scripture Knowledge (TSK 1.4)** — CrossWire SWORD module (original 1836 work by R. A. Torrey / Samuel Bagster, Public Domain)
- **Berean Standard Bible (`BSB`) & Majority Standard Bible (`MSB`) Translation Tables** — Public Domain (`CC0-1.0`)
- **King James Version (1769) & Brenton Septuagint (1851)** — Public Domain (KJV PD outside UK Crown Patent)
- **60 Worldwide-PD Syriac, Latin, and Polytonic Greek Volumes** — cataloged with Internet Archive and Bavarian State Library (MDZ) identifiers and death-year verification in [`pipelines/cloud-ocr/manifest.json`](pipelines/cloud-ocr/manifest.json)
