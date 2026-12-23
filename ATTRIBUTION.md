# Third-Party Attribution & Upstream Registry

All original code, schemas, documentation, restoration-ledger tooling, and clean-room Public Domain datasets in this repository are dedicated to the Public Domain under **[CC0 1.0 Universal](LICENSE)**.

This register documents every external open-licensed model, Bible edition, scholarly dataset, and Public Domain print source referenced or fetched by our reproducible pipelines and release exporter. See [`LICENSING.md`](LICENSING.md) for bucket isolation rules and [`docs/RELEASES.md`](docs/RELEASES.md) for release packaging.

---

## 1. Upstream `Apache-2.0` / `MIT` / `CC BY` Resources (`upstream/cc-by/`)

| Resource | Maintainer / Source | License | Used By | Attribution Text |
|---|---|---|---|---|
| **Kraken OCR (`>= 7.2.0`)** | Benjamin Kiessling (`mittagessen/kraken`) | **Apache-2.0** | `pipelines/cloud-ocr`, `pipelines/syriac-peshitta` | Kraken OCR engine (Apache-2.0) |
| **Mosul East Syriac Kraken Model** (`mosul_east_syriac.safetensors`) | Zenodo DOI `10.5281/zenodo.24615674` | **Apache-2.0** | `pipelines/cloud-ocr`, `pipelines/syriac-peshitta` | Mosul East Syriac HTR/OCR model (`10.5281/zenodo.24615674`, Apache-2.0) |
| **Tesseract `tessdata_best`** (`syr`, `lat`, `grc`, `eng`) | `tesseract-ocr/tessdata_best` | **Apache-2.0** | `pipelines/cloud-ocr`, `pipelines/syriac-peshitta` | Tesseract OCR `tessdata_best` (Apache-2.0) |
| **CATMuS Print Latin Model** (`catmus-print-fondue-large.mlmodel`) | Zenodo DOI `10.5281/zenodo.10592716` | **CC BY 4.0** | `pipelines/cloud-ocr` | CATMuS Print (`10.5281/zenodo.10592716`, CC BY 4.0) |
| **CLLG Polytonic Greek v3 Model** (`cllg_polytonic_greek_v3.safetensors`) | Zenodo DOI `10.5281/zenodo.23999544` | **CC BY 4.0** | `pipelines/cloud-ocr` | CLLG Polytonic Greek v3 (`10.5281/zenodo.23999544`, CC BY 4.0) |
| **STEPBible-Data** (`TAHOT`, `TAGNT`, `TBESH`, `TBESG`, `TVTMS`) | Tyndale House Cambridge & STEPBible.org | **CC BY 4.0** | `pipelines/word-align`, `pipelines/crossrefs`, `pipelines/latin-vulgate`, `cc0/pipelines/world-bibles`, `cc0/pipelines/manuscripts` | STEPBible Data (www.STEPBible.org), Tyndale House Cambridge, CC BY 4.0 |
| **SBL Greek New Testament (`SBLGNT`)** | Society of Biblical Literature & Logos Bible Software (ed. Michael W. Holmes, 2010) | **CC BY 4.0** | `cc0/pipelines/manuscripts` | The Greek New Testament: SBL Edition (SBLGNT), CC BY 4.0 |
| **CNTR Statistical Restoration (`SR`) & King James Textus Receptus (`KJTR`)** | Alan Bunning / Center for New Testament Restoration | **CC BY 4.0** | `cc0/pipelines/manuscripts` | Alan Bunning, Center for New Testament Restoration (greekcntr.org), CC BY 4.0 |
| **Chester Beatty Biblical Papyri IIIF (`P45`, `P46`, `P47`)** | Chester Beatty Library, Dublin (`viewer.cbl.ie`) | **CC BY 4.0** | `cc0/pipelines/manuscripts` | Images courtesy of the Chester Beatty Library, Dublin, CC BY 4.0 |
| **OpenBible.info Cross-References** | Stephen Smith / OpenBible.info | **CC BY 4.0** | `pipelines/crossrefs` | Cross references: OpenBible.info, CC BY 4.0 (www.openbible.info) |
| **SIL `libpalaso` Versification Tables** (`eng.vrs`, `org.vrs`, `lxx.vrs`, `vul.vrs`) | SIL Global (`sillsdev/libpalaso`) | **MIT** | `pipelines/crossrefs/versification`, `data/scripture/lxx-versification.tsv` | Versification tables: SIL Global `libpalaso` (MIT License) |
| **Unicode Character Database 16.0** (canonical decompositions and combining classes) | Unicode, Inc. | **Unicode License v3** | `blood/nfc` | © 1991–2026 Unicode, Inc.; the licence is in [`blood/nfc/UNICODE-LICENSE.txt`](blood/nfc/UNICODE-LICENSE.txt) |
| **Spanish *Palabra de Dios para ti* (`es-pddpt`)** | Asociación Bíblica Latinoamericana (eBible `spapddpt`) | **CC BY 4.0** | `cc0/pipelines/world-bibles` | Palabra de Dios para ti (2020), Asociación Bíblica Latinoamericana, CC BY 4.0 |
| **German *Schlachter-Bibel 1951* (`de-schlachter1951`)** | Genfer Bibelgesellschaft (eBible `deu1951`) | **CC BY 4.0** | `cc0/pipelines/world-bibles` | Die Schlachter-Bibel 1951, Genfer Bibelgesellschaft, CC BY 4.0 |
| **Portuguese *Bíblia Livre* (`pt-blivre`)** | Diego Santos, Mario Sérgio, & Marco Teles (eBible `porbr2018`) | **CC BY 3.0 BR** | `cc0/pipelines/world-bibles` | Bíblia Livre (2018), CC BY 3.0 BR |

---

## 2. Upstream `CC BY-SA 4.0` Resources (`upstream/cc-by-sa/`)

These datasets are strictly isolated to pipelines and release archives that explicitly opt into them. Derived datasets incorporating these sources must be distributed under `CC BY-SA 4.0` with attribution and never mixed into `cc0/` outputs.

| Resource | Maintainer / Source | License | Used By | Attribution Text |
|---|---|---|---|---|
| **LiLa Knowledge Base Lemma Bank** | CIRCSE Research Centre, Università Cattolica del Sacro Cuore | **CC BY-SA 4.0** | `pipelines/latin-vulgate` | LiLa: Linking Latin Knowledge Base Lemma Bank, CIRCSE, CC BY-SA 4.0 |
| **Perseus Digital Library TEI XML** (`canonical-greekLit`, Lewis & Short, Elementary Lewis) | Perseus Digital Library, Tufts University | **CC BY-SA 4.0** | `pipelines/latin-vulgate`, `cc0/pipelines/early-historians` | Perseus Digital Library (Tufts University), CC BY-SA 4.0 |
| **Open Greek and Latin `First1KGreek` TEI XML** | Open Greek and Latin Project | **CC BY-SA 4.0** | `cc0/pipelines/pre800-wave3`, `cc0/pipelines/early-historians`, `cc0/pipelines/historic-books` | Open Greek and Latin / First1KGreek Project, CC BY-SA 4.0 |
| **CNTR Early NT Manuscript Transcriptions (`transcriptions`)** | Alan Bunning / Center for New Testament Restoration | **CC BY-SA 4.0** | `cc0/pipelines/manuscripts` (`cntr-witnesses.sqlite` ONLY) | Alan Bunning, Center for New Testament Restoration (greekcntr.org), CC BY-SA 4.0 |
| **Swete Septuagint Morphological Data** | First1KGreek / Hidden Manna / QuantForge | **CC BY-SA 4.0** | `pipelines/word-align`, `pipelines/crossrefs` | Swete Septuagint word/morphology data via First1KGreek / Hidden Manna / QuantForge (CC BY-SA 4.0) |
| **English & French Wikisource Proofread Editions** | Wikisource Contributors | **CC BY-SA 4.0** | `cc0/pipelines/pre800-wave3`, `cc0/pipelines/historic-books` | Wikisource Contributors, CC BY-SA 4.0 |
| **Open-Licensed World Bibles (`fr-ncl`, `pt-onbv`, `sw-neno`, `tl-ulb`, `hi-ocv`, etc.)** | Fraternité de Tibériade, Biblica Open, Door43 World Missions Community (via eBible.org) | **CC BY-SA 4.0** | `cc0/pipelines/world-bibles` | Per-edition verbatim attribution embedded in `NOTICE.txt` and [`docs/world-bibles-catalog.md`](docs/world-bibles-catalog.md) |

---

## 3. Worldwide Public Domain Sources (`cc0/`)

All primary scans, Bibles, and historical texts below meet our dual-jurisdiction Worldwide Public Domain criteria (US published `<= 1930` AND EU/UK author/editor death `<= 1955`), or are explicitly dedicated to the Public Domain (`CC0-1.0`):

- **Mosul Peshitta Complete Bible (1887–1891)** — Clemens Joseph David (d. 1890), Dominican Press, Mosul — clean-room OT + Deuterocanon committed at [`cc0/scripture/syriac-peshitta/peshitta-ot1-mosul1887.tsv`](cc0/scripture/syriac-peshitta/peshitta-ot1-mosul1887.tsv) (Vol. 1, 13,377 verses), [`cc0/scripture/syriac-peshitta/peshitta-ot2-mosul1888.tsv`](cc0/scripture/syriac-peshitta/peshitta-ot2-mosul1888.tsv) (Vol. 2, 13,931 verses; 46 books, 27,308 OT/DC verses total), and 87-op Classic Car Restoration ledger [`cc0/scripture/syriac-peshitta/peshitta-ot-mosul.corrections.jsonl`](cc0/scripture/syriac-peshitta/peshitta-ot-mosul.corrections.jsonl); clean-room NT committed at [`data/scripture/peshitta-nt-mosul1891.tsv`](data/scripture/peshitta-nt-mosul1891.tsv) (7,953 verses; **35,261 total Syriac Peshitta Bible verses across 73 books**)
- **Urmia East Syriac Old Testament (1852 / Trinitarian Bible Society 1913 reprint)** — Pure Public Domain print scan (`oldtestamentins00lond.pdf`), used strictly to restore the two missing physical leaves in the Princeton Mosul scan (`1Kgs 22:23–2Kgs 1:3` and `Jer 5:10–6:19`) documented in [`peshitta-ot-mosul.corrections.jsonl`](cc0/scripture/syriac-peshitta/peshitta-ot-mosul.corrections.jsonl)
- **BFBS Syriac New Testament (1905–1920)** — G. H. Gwilliam (d. 1913) & J. Gwynn (d. 1917), British and Foreign Bible Society
- **William Jennings (d. 1927), *Lexicon to the Syriac New Testament (Peshitta)*** (Oxford: Clarendon Press, 1926) — committed at [`data/lexicon/syriac/jennings-1926.tsv`](data/lexicon/syriac/jennings-1926.tsv)
- **Jessie Payne Smith / Margoliouth (d. 1933), *A Compendious Syriac Dictionary*** (Oxford: Clarendon Press, 1903) — committed at [`data/lexicon/syriac/payne-smith-1903.tsv`](data/lexicon/syriac/payne-smith-1903.tsv)
- **Clementine Vulgate (1592 / Hetzenauer 1906)** — Public Domain
- **William Whitaker's WORDS** — Public Domain (dedicated by William Whitaker, d. 2010)
- **Lewis & Short (1879) & Elementary Lewis (1890)** — Public Domain text (Charlton T. Lewis d. 1904; Charles Short d. 1886)
- **Treasury of Scripture Knowledge (TSK 1.4)** — Public Domain (1836)
- **Berean Standard Bible (`BSB`) & Majority Standard Bible (`MSB`)** — Dedicated to the Public Domain (`CC0-1.0`); poetic structure ratios committed at [`data/scripture/poetic-structure.tsv`](data/scripture/poetic-structure.tsv)
- **World English Bible (`WEB`), King James Version (1769), & Brenton Septuagint (1851)** — Public Domain (KJV PD outside UK Crown Patent); KJV verse counts at [`data/scripture/kjv-versification.tsv`](data/scripture/kjv-versification.tsv)
- **Worldwide-PD World-Language Bibles** — Reina-Valera 1909 (`es-rv1909`), Torres Amat 1884 (`es-torres1884`, Emendatio `CC0-1.0`), Luther 1912 (`de-luther1912`), Allioli 1839 (`de-allioli1839`, Emendatio `CC0-1.0`), Louis Segond 1910 (`fr-lsg1910`), Chinese Union Version 1919 (`zh-hans-cuv`, `zh-hant-cuv`), Smith–Van Dyck 1865 (`ar-vd`), Russian Synodal 1876 (`ru-synodal`), Luzzi Riveduta 1927 (`it-riveduta1927`), Statenvertaling 1917 (`nl-sv1917`), Petrus Canisius 1939 (`nl-canisius1939`), Cadman 1925 (`vi-cadman1934`), Wujek 1911 (`pl-wujek1911`, Emendatio `CC0-1.0`), Kulish–Puluj 1905 (`uk-kulish1905`) — audited in [`docs/world-bibles-catalog.md`](docs/world-bibles-catalog.md)
- **Pre-800s Patristic Wave 3, Early Non-Christian Historians, & Historic Christian Books Waves (Medieval, Reformation, Awakenings, Historical Heresies)** — SHA-256-pinned Worldwide-PD primary sources in [`cc0/pipelines/pre800-wave3/sources.json`](cc0/pipelines/pre800-wave3/sources.json), [`cc0/pipelines/early-historians/sources.json`](cc0/pipelines/early-historians/sources.json), [`cc0/pipelines/historic-books/sources_reformation.json`](cc0/pipelines/historic-books/sources_reformation.json), [`cc0/pipelines/historic-books/sources_awakenings_c18_c19.json`](cc0/pipelines/historic-books/sources_awakenings_c18_c19.json), [`cc0/pipelines/historic-books/sources_medieval_c09_c15.json`](cc0/pipelines/historic-books/sources_medieval_c09_c15.json), and [`cc0/pipelines/historic-books/sources_historical_heresies.json`](cc0/pipelines/historic-books/sources_historical_heresies.json)
- **Wave 1 Manuscripts, Textual Variants, Canon Journey & Tier A PD/CC0 Facsimiles** — Curated `CC0-1.0` datasets ([`curated_nt_variants.jsonl`](cc0/pipelines/manuscripts/data/curated_nt_variants.jsonl), [`canon_journey.jsonl`](cc0/pipelines/manuscripts/data/canon_journey.jsonl)), Robinson–Pierpont Byzantine Majority Textform (`CC0-1.0`), Tischendorf 8th Critical Greek NT (1869–1872, `PD`), Smithsonian Freer Gallery Codex Washingtonianus `F1906.274` (`CC0-1.0`), and pre-1923 photographic manuscript facsimiles on Internet Archive IIIF (Sinaiticus Lake 1911/1922, Alexandrinus British Museum 1909, Bezae Cambridge 1899 — `PD`) in [`cc0/pipelines/manuscripts/`](cc0/pipelines/manuscripts/)
- **60 Worldwide-PD Syriac, Latin, and Polytonic Greek Scan Volumes** — cataloged with Internet Archive and Bavarian State Library (MDZ) identifiers and death-year verification in [`pipelines/cloud-ocr/manifest.json`](pipelines/cloud-ocr/manifest.json)
- **Proofread OCR editions and raw GPU OCR** ([`data/ocr/december-2026/`](data/ocr/december-2026/), [`data/ocr/raw-gpu/`](data/ocr/raw-gpu/)): William Bright (d. 1901), *Canons of the First Four General Councils*, 2nd ed. (Oxford, 1892); J. Rendel Harris (d. 1941) and J. Armitage Robinson (d. 1933), *The Apology of Aristides*, 2nd ed. (Cambridge, 1893); J. Rendel Harris, *The Odes and Psalms of Solomon*, 2nd ed. (Cambridge, 1911); William Jennings (d. 1927), revised by J. U. I. (Ulric) Gantillon (d. 1934), *Lexicon to the Syriac New Testament* (Oxford, 1926; death years from the National Probate Calendar, evidence in [`jennings-syriac-lexicon-1926.rights.json`](data/ocr/december-2026/jennings-syriac-lexicon-1926.rights.json)); J.-P. Migne (d. 1875), *Patrologia Graeca* (Paris, 1857–66); Margaret Dunlop Gibson (d. 1920), *The Didascalia Apostolorum in Syriac* (Cambridge, 1903). All are worldwide public domain. Our OCR, proofreading and corrections ledgers are `CC0-1.0`. Credited OCR models: CLLG Polytonic Greek v3 (`CC-BY-4.0`, doi:10.5281/zenodo.23999544) and Mosul East Syriac (`Apache-2.0`, doi:10.5281/zenodo.24615674); neither places terms on its output.
