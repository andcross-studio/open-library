# Manuscripts, Canon Journey, Textual Variants & CNTR Witnesses Schema (Wave 1)

Status: **Wave 1 (schema version 1)** · Authoritative DDL: [`schema.sql`](schema.sql).

This document defines the two standalone, strictly license-isolated SQLite packs that power andcross's **Full Canon Journey**, **Textual Variants Apparatus**, and **Interactive IIIF Manuscript Viewer**, joining cleanly with original-language scripture packs on canonical OSIS verse keys (`vk`, e.g. `John.1.18`, `Mark.16.9`, `Isa.53.11`) and `canon` sort integers (`book_order * 1_000_000 + chapter * 1000 + verse`).

---

## 1. Strict License Isolation & Legal Gates (Zero Exceptions)

| Pack ID | SQLite File | Allowed Licenses | Tier | Contents |
|---|---|---|---|---|
| `app-pack:manuscripts` | `manuscripts.sqlite` | **`CC0-1.0`**, **`PD`**, **`CC-BY-4.0`** ONLY | `on-demand` | Manuscript catalog, Tier A IIIF & Tier B link-only folio index, 5-family automated NT variant matrix, STEPBible TAHOT Hebrew OT apparatus variants, 150+ curated NT textual variants (`CC0-1.0`), and 76-book Canon Journey (`CC0-1.0`) |
| `app-pack:cntr-witnesses` | `cntr-witnesses.sqlite` | **`CC-BY-SA-4.0`** (isolated) | `on-demand` | All 130 CNTR Class-1 early NT Papyri & Uncials (`P1`–`P141`, `01` א through `0308`), parsed from CNTR MES into clean Greek + diplomatic text + nomina sacra + scribal correction layers, attributed to Alan Bunning / Center for New Testament Restoration |

### Hard Enforcement Rules
1. **Zero ShareAlike Bleed:** `manuscripts.sqlite` enforces `CHECK (license IN ('CC0-1.0', 'CC-BY-4.0', 'PD'))` on `source` and `variant_units`, and `CHECK (iiif_license IS NULL OR iiif_license IN ('CC0-1.0', 'CC-BY-4.0', 'PD'))` on `manuscripts`. Zero `CC-BY-SA-4.0` rows ever enter `manuscripts.sqlite`.
2. **Tier A vs. Tier B IIIF Split:**
   - **Tier A (In-App Zoomable IIIF):** Only commercial-safe `CC0-1.0`, `CC-BY-4.0`, or verified worldwide `PD` facsimiles populate `iiif_manifest_url`:
     - **P45** (Chester Beatty `BP_I_f_*`, `CC-BY-4.0`)
     - **P46** (Chester Beatty `BP_II_f_*`, `CC-BY-4.0` + UMich `PD`)
     - **P47** (Chester Beatty `BP_III_f_*`, `CC-BY-4.0`)
     - **Codex Washingtonianus (`W` / `ga-032`)** — Smithsonian Freer Gallery `F1906.274` (`CC0-1.0`) ONLY! *(Henry Arthur Sanders's 1912 facsimile `facsimileofwashi01sand` is on a 29-day EU/UK hold until `2027-01-01` because Sanders died Nov 16, 1956, and is explicitly excluded and guarded against in unit tests.)*
     - **Codex Sinaiticus (`א` / `ga-01`)** — Helen & Kirsopp Lake 1911 NT & 1922 OT photographic facsimiles on IA IIIF (`PD`)
     - **Codex Alexandrinus (`A` / `ga-02`)** — British Museum 1909 NT photographic facsimile on IA IIIF (`PD`)
     - **Codex Bezae (`D` / `ga-05`)** — Cambridge University Press 1899 photogravure facsimile Vols. 1–2 on IA IIIF (`PD`)
     - **Mosul 1891 & BFBS 1905 Syriac Peshitta NT** — IA IIIF (`PD`)
   - **Tier B (External Link-Out Only):** Institutional NC / All Rights Reserved viewers (**Codex Vaticanus `B`**, **P75**, **P52**, **P66**, **Codex Amiatinus**, **Great Isaiah Scroll `1QIsaᵃ`**, Cambridge color **Bezae**) MUST keep `iiif_manifest_url = NULL`, `iiif_image_service = NULL`, and `license = 'LINK-ONLY'` on folios, populating only `external_viewer_url` / `external_page_url` for `SFSafariViewController` link-out. Enforced by SQLite `CHECK (license != 'LINK-ONLY' OR (iiif_manifest_url IS NULL AND iiif_image_service IS NULL))`.
3. **Zero NC / ND / ARR Sources:** Never ingest `OpenGNT`, `ETCBC/dss`, `codexsinaiticus.org`, standalone `THGNT`, DigiVatLib IIIF tiles, `facsimileofwashi01sand` (until 2027-01-01), or IA `Leningrad_Codex_Color_Images` / `Aleppo_Codex_direct_scan`.

---

## 2. Pack 1: `manuscripts.sqlite` (`app-pack:manuscripts`)

### Tables
- **`meta`**: Pack metadata (`schemaVersion`, `packId`, `builtAt`, `licenseSummary`, row counts).
- **`source`**: Full primary-source attribution and license text for every upstream dataset (`andcross-tc-curated`, `sblgnt`, `cntr-sr`, `cntr-kjtr`, `rp-byz`, `tischendorf-8th`, `stepbible-tahot`, `cbl-iiif`, `smithsonian-freer`, `ia-pd-facsimiles`).
- **`manuscripts`**: Catalog of ancient textual witnesses (both Tier A IIIF and Tier B link-only + key historical witnesses referenced in `canon_journey` and `variant_readings`), keyed by stable slug (`P45`, `P46`, `P47`, `P52`, `P66`, `P75`, `ga-01`, `ga-02`, `ga-03`, `ga-04`, `ga-05`, `ga-032`, `1QIsaa`, `vulg-amiat`, `syr-mosul1891`, `syr-bfbs1905`, etc.).
- **`manuscript_folios`**: Verse-range-to-folio lookup (`canon_from`, `canon_to`) supporting fast SQLite range queries:
  ```sql
  SELECT f.*, m.siglum, m.name
    FROM manuscript_folios f
    JOIN manuscripts m ON m.id = f.manuscript_id
   WHERE f.canon_from <= :canon AND f.canon_to >= :canon
   ORDER BY m.date_min, f.id;
  ```
- **`variant_units`**: One row per variation unit on an OSIS verse key (`vk`) and text layer (`gnt`, `hb`). Carries `significance` (`major`, `meaning`, `minor`, `orthographic`), `category`, `scribal_cause`, human-readable `title`, and `educational_note`.
  - **Curated NT variants** (`id = 'var:<vk>:<n>'`, `source = 'andcross-tc-curated'`, `license = 'CC0-1.0'`): 150+ richly authored textual-criticism notes covering landmark NT variants across all 27 books.
  - **Automated 5-Family NT Matrix** (`id = 'var:nt5:<vk>:<n>'`, `source = 'andcross-nt5-matrix'`, `license = 'CC-BY-4.0'`): Automated word-level alignment and classification across **CNTR SR** (Early Critical, `CC BY 4.0`), **SBLGNT** (Modern Critical, `CC BY 4.0`), **Tischendorf 8th** (19th-c. Critical, `PD`), **Robinson–Pierpont** (Byzantine Majority, `CC0-1.0`), and **CNTR KJTR** (Textus Receptus, `CC BY 4.0`) across all 7,957 NT verses, distinguishing meaningful textual differences from orthographic / movable-nu (`ν` ephelkystikon) / crasis / punctuation variations.
  - **STEPBible TAHOT Hebrew OT Apparatus** (`id = 'var:tahot:<vk>:<word_ord>'`, `source = 'stepbible-tahot'`, `license = 'CC-BY-4.0'`): Structured OT apparatus variants (Ketiv/Qere, Aleppo Codex, Codex Cairensis, Dead Sea Scrolls `D`, LXX retroversions `X`, Ben Chayyim, Leningrad spelling, punctuation).
- **`variant_readings`**: Ordered competing readings (`ord = 1..N`) for each `variant_units.id`, carrying original-script text, transliteration, English gloss, compact `witness_summary`, structured `witnesses_json`, edition/translation alignment `editions_json`, `earliest_century`, and `is_critical_preferred`.
- **`canon_journey`**: Per-book Canon Journey for all 66 Protestant canonical books + 10 key Deuterocanonical works, recording `composed_range`, `earliest_ms_id`, `earliest_ms_note`, `canon_attestations_json` (linking directly to andcross's live ANF/NPNF patristic `ref_key` targets: Muratorian Fragment `anf05:v.iii.iii`, Eusebius *HE* `npnf201:he.3.25` / `npnf201:he.4.26` / `npnf201:he.6.25`, Athanasius *Festal Letter 39* `npnf204:ep.39`, Councils of Laodicea & Carthage `npnf214`), and `transmission_chain_json`.

---

## 3. Pack 2: `cntr-witnesses.sqlite` (`app-pack:cntr-witnesses`)

Strictly isolated **`CC-BY-SA-4.0`** pack built from `Center-for-New-Testament-Restoration/transcriptions` (Alan Bunning, Center for New Testament Restoration).

### Tables
- **`meta`**, **`source`**: Pack metadata and explicit `CC-BY-SA-4.0` attribution to Alan Bunning / CNTR.
- **`witness_meta`**: All 130 Class-1 early NT Papyri (`P1`–`P141`) and early Uncials (`01` א through `0308`), keyed by `id` matching `manuscripts.id` (`P66`, `ga-01`, `ga-03`, `ga-05`, `ga-032`, etc.).
- **`witness_verses`**: One row per extant `(witness_id, vk)` verse, parsed from CNTR's `BBCCCVVV` keys and MES diplomatic markup:
  - `clean_text`: clean Unicode Greek (primary reading, MES control syntax stripped)
  - `diplomatic_text`: original MES diplomatic transcription preserving page (`\`), column (`\|`), line (`/`), nomina sacra (`=...`), missing/lacuna (`^`), damaged (`%`), and scribal correction layers (`x{}`, `a{}`, `b{}`, `c{}`)
  - `nomina_sacra_json`: JSON array of nomina sacra strings in the verse
  - `corrections_json`: JSON array of `{"hand": "...", "text": "..."}` correction entries
  - `has_lacuna`: `1` if the verse contains missing (`^`) or damaged (`%`) characters

---

## 4. Builders & Verification

```bash
# Build Wave 1A (app-pack:manuscripts, CC0/PD/CC-BY-4.0 ONLY)
python3 -I cc0/pipelines/manuscripts/build_manuscripts_pack.py

# Build Wave 1B (app-pack:cntr-witnesses, isolated CC-BY-SA-4.0)
python3 -I cc0/pipelines/manuscripts/build_cntr_witnesses.py

# Run full unit test & legal-isolation guard suite
python3 -I -m unittest discover -s cc0/pipelines/manuscripts -p 'test_*.py' -v
```

Outputs are written outside git to `.data/out/` (or `$ANDCROSS_CONTENT_DIR/inputs/manuscripts-wave1/` when set): `manuscripts.sqlite`, `manuscripts.sqlite.xz`, `manuscripts.manifest.json`, `cntr-witnesses.sqlite`, `cntr-witnesses.sqlite.xz`, and `cntr-witnesses.manifest.json`.
