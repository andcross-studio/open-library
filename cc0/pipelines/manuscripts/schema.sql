-- Wave 1 Manuscripts, Canon Journey, Textual Variants & Isolated CNTR Witnesses Schema
-- Keyed to andcross's canonical OSIS verse IDs (`vk`, e.g. `John.1.18`, `Mark.16.9`, `Isa.53.11`)
-- and canonical integer sort order (`canon = book_order * 1_000_000 + chapter * 1000 + verse`).
--
-- STRICT LICENSE ISOLATION:
--   * Pack 1 (`manuscripts.sqlite`, `app-pack:manuscripts`) holds ONLY `CC0-1.0`, `PD`, and `CC-BY-4.0`
--     data. SQLite CHECK constraints reject `CC-BY-SA-4.0`, NC, ND, and Tier B IIIF URLs at insert time.
--   * Pack 2 (`cntr-witnesses.sqlite`, `app-pack:cntr-witnesses`) is strictly isolated under `CC-BY-SA-4.0`
--     (Alan Bunning / Center for New Testament Restoration) and joins cleanly on `(vk, manuscript_id)`.

-- @pack: manuscripts
-- =============================================================================
-- PACK 1: app-pack:manuscripts (manuscripts.sqlite — CC0-1.0 / PD / CC-BY-4.0)
-- =============================================================================

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE source (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  edition TEXT,
  url TEXT NOT NULL,
  license TEXT NOT NULL CHECK (license IN ('CC0-1.0', 'CC-BY-4.0', 'PD')),
  license_url TEXT NOT NULL,
  license_statement TEXT NOT NULL,
  credit TEXT NOT NULL
) WITHOUT ROWID;

-- 1. Manuscripts & Textual Witnesses
-- Tier A manuscripts carry commercial-safe IIIF manifests (`CC0-1.0`, `CC-BY-4.0`, or verified pre-1927 `PD`).
-- Tier B manuscripts (institutional NC / All Rights Reserved viewers) MUST keep `iiif_manifest_url = NULL`
-- and `iiif_license = NULL`, populating only `external_viewer_url` for Safari link-out.
CREATE TABLE manuscripts (
  id TEXT PRIMARY KEY,              -- stable slug: 'P45', 'P46', 'P47', 'P52', 'P66', 'P75', 'ga-01', 'ga-02', 'ga-03', 'ga-05', 'ga-032', '1QIsaa', 'vulg-amiat', 'syr-mosul1891'
  siglum TEXT NOT NULL,             -- display siglum: '𝔓45', 'א', 'A', 'B', 'D', 'W', '1QIsaᵃ', 'syrᵖ'
  ga_or_catalog_id TEXT,            -- 'P45', '01', 'Vat.gr.1209', 'F1906.274', 'CBL BP I'
  name TEXT NOT NULL,               -- 'Papyrus 45 (Chester Beatty I)', 'Codex Sinaiticus'
  language TEXT NOT NULL,           -- ISO 639-3: 'grc' | 'hbo' | 'arc' | 'syc' | 'lat' | 'got' | 'cop'
  script TEXT NOT NULL,             -- 'Greek Papyrus' | 'Greek Uncial' | 'Square Hebrew' | 'East Syriac' | 'Latin Uncial'
  date_min INTEGER NOT NULL,        -- negative for BC (e.g. -125), positive for AD (e.g. 200, 350)
  date_max INTEGER NOT NULL,
  century_label TEXT NOT NULL,      -- '3rd c.', '4th c.', '2nd c. BC'
  text_family TEXT NOT NULL,        -- 'Alexandrian' | 'Western' | 'Byzantine' | 'Caesarean' | 'Early-Papyrus' | 'Masoretic' | 'Qumran-Independent' | 'Peshitta' | 'Old-Syriac' | 'Old-Latin' | 'Vulgate'
  provenance TEXT,
  repository TEXT,
  iiif_manifest_url TEXT,           -- ONLY Tier A commercial-safe IIIF manifest (NULL if Tier B!)
  iiif_license TEXT CHECK (iiif_license IS NULL OR iiif_license IN ('CC0-1.0', 'CC-BY-4.0', 'PD')),
  external_viewer_url TEXT,         -- Safe institutional portal / Tier B Safari deep-link
  transcription_source TEXT,        -- Source/pack reference (e.g. 'app-pack:cntr-witnesses', 'pd-mosul-1891')
  summary TEXT NOT NULL,
  CHECK (iiif_manifest_url IS NULL OR iiif_license IS NOT NULL)
) WITHOUT ROWID;

-- 2. Verse-to-Folio Mapping (instant "Tap verse -> View manuscript folio")
CREATE TABLE manuscript_folios (
  id INTEGER PRIMARY KEY,
  manuscript_id TEXT NOT NULL REFERENCES manuscripts(id),
  folio_label TEXT NOT NULL,        -- 'BP_I_f_24 (Acts 10:31–11:14)', 'Plate 145r (John 1:1–18)', 'f. 1r'
  vk_from TEXT NOT NULL,            -- canonical OSIS start key: 'John.1.1'
  vk_to TEXT NOT NULL,              -- canonical OSIS end key:   'John.1.18'
  canon_from INTEGER NOT NULL,      -- sortable canonical integer
  canon_to INTEGER NOT NULL,
  iiif_manifest_url TEXT,           -- per-folio manifest override (Chester Beatty Goobi, IA IIIF, Smithsonian IDS)
  canvas_index INTEGER,             -- 0-based canvas index inside manifest
  iiif_image_service TEXT,          -- IIIF Image API base URL for fast tile/thumbnail loading
  region_xywh TEXT,                 -- optional normalized or pixel crop 'pct:10,25,40,12'
  external_page_url TEXT,           -- Tier B per-folio deep link (e.g. digi.vatlib.it/view/...)
  license TEXT NOT NULL CHECK (license IN ('CC0-1.0', 'CC-BY-4.0', 'PD', 'LINK-ONLY')),
  CHECK (license != 'LINK-ONLY' OR (iiif_manifest_url IS NULL AND iiif_image_service IS NULL))
);
CREATE INDEX idx_folios_range ON manuscript_folios (canon_from, canon_to, manuscript_id);
CREATE INDEX idx_folios_ms ON manuscript_folios (manuscript_id, canon_from);

-- 3. Textual Variant Units (one per meaningful variation unit on a verse)
CREATE TABLE variant_units (
  id TEXT PRIMARY KEY,              -- stable key: 'var:John.1.18:1', 'var:nt5:Matt.1.18:1', 'var:tahot:Isa.27.2:4'
  vk TEXT NOT NULL,                 -- anchor OSIS verse key: 'John.1.18'
  vk_end TEXT,                      -- optional range end: 'John.8.11', 'Mark.16.20'
  canon INTEGER NOT NULL,           -- sortable canonical key
  layer TEXT NOT NULL CHECK (layer IN ('gnt', 'hb', 'lxx', 'syr', 'vul')),
  word_ord_start INTEGER,           -- 1-based word span in default layer's verse.words blob
  word_ord_end INTEGER,
  significance TEXT NOT NULL CHECK (significance IN ('major', 'meaning', 'minor', 'orthographic')),
  category TEXT NOT NULL CHECK (category IN ('omission', 'addition', 'substitution', 'transposition', 'pericope', 'harmonization', 'ketiv', 'punctuation', 'spelling')),
  scribal_cause TEXT NOT NULL,      -- 'homoioteleuton' | 'harmonization' | 'itacism' | 'nomina-sacra' | 'explanatory-gloss' | 'theological-clarification' | 'dittography' | 'haplography' | 'liturgical-expansion' | 'word-division' | 'orthography' | 'textual-tradition' | 'masoretic-qere-ketiv' | 'lxx-vorlage'
  title TEXT NOT NULL,
  educational_note TEXT NOT NULL,
  source TEXT NOT NULL REFERENCES source(id),
  license TEXT NOT NULL CHECK (license IN ('CC0-1.0', 'CC-BY-4.0', 'PD'))
) WITHOUT ROWID;
CREATE INDEX idx_variant_units_vk ON variant_units (vk, layer);
CREATE INDEX idx_variant_units_canon ON variant_units (canon, layer);
CREATE INDEX idx_variant_units_sig ON variant_units (significance, layer);

-- 4. Readings & Witness Transmission Chains per Variant Unit
CREATE TABLE variant_readings (
  id TEXT PRIMARY KEY,              -- 'var:John.1.18:1:r1'
  unit_id TEXT NOT NULL REFERENCES variant_units(id),
  ord INTEGER NOT NULL,             -- 1 = primary critical reading, 2..N = competing readings
  reading_orig TEXT NOT NULL,       -- 'μονογενὴς θεός' | 'ὁ μονογενὴς υἱός' | '' (omits)
  reading_translit TEXT,            -- 'monogenēs theos'
  reading_gloss TEXT NOT NULL,      -- 'the only [begotten] God'
  witness_summary TEXT NOT NULL,    -- compact UI chip string
  witnesses_json TEXT NOT NULL,     -- [{"ms_id":"P66","hand":"*","century":2,"family":"Early-Papyrus"}, ...]
  editions_json TEXT NOT NULL,      -- {"critical":["SBLGNT","SR"],"majority":["RP"],"tr":["KJTR"],"nineteenth":["Tischendorf"],"en_follows":["BSB","KJV"]}
  earliest_century INTEGER NOT NULL,-- e.g. 2 (2nd c. AD), -2 (2nd c. BC)
  is_critical_preferred INTEGER NOT NULL DEFAULT 0 CHECK (is_critical_preferred IN (0, 1))
) WITHOUT ROWID;
CREATE INDEX idx_variant_readings_unit ON variant_readings (unit_id, ord);

-- 5. Full Canon Journey (Per Bible Book: Autograph -> Papyri -> Uncials -> Canon Lists -> Versions -> Printed Editions)
CREATE TABLE canon_journey (
  book_osis TEXT PRIMARY KEY,       -- 'Gen', 'Isa', 'Matt', 'John', 'Rom', 'Rev', 'Tob', etc.
  testament TEXT NOT NULL CHECK (testament IN ('OT', 'DC', 'NT')),
  original_lang TEXT NOT NULL,      -- 'hbo' | 'hbo+arc' | 'grc'
  composed_range TEXT NOT NULL,     -- 'c. AD 85–95'
  earliest_ms_id TEXT REFERENCES manuscripts(id),
  earliest_ms_note TEXT NOT NULL,
  canon_attestations_json TEXT NOT NULL, -- [{"source":"Muratorian Fragment","year":175,"status":"accepted","ref_key":"anf05:v.iii.iii"}, ...]
  transmission_chain_json TEXT NOT NULL  -- [{"era":"2nd c.","label":"Early Papyri","witnesses":["P52","P66","P75"]}, ...]
) WITHOUT ROWID;

-- @endpack: manuscripts


-- @pack: cntr-witnesses
-- =============================================================================
-- PACK 2: app-pack:cntr-witnesses (cntr-witnesses.sqlite — ISOLATED CC-BY-SA-4.0)
-- =============================================================================

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE source (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  edition TEXT,
  url TEXT NOT NULL,
  license TEXT NOT NULL CHECK (license = 'CC-BY-SA-4.0'),
  license_url TEXT NOT NULL,
  license_statement TEXT NOT NULL,
  credit TEXT NOT NULL
) WITHOUT ROWID;

-- Metadata for all CNTR Class-1 early NT Papyri & Uncials (P1..P141, 01..0308)
CREATE TABLE witness_meta (
  id TEXT PRIMARY KEY,              -- matches manuscripts.id ('P66', 'ga-01', 'ga-03', 'ga-05', 'ga-032', ...)
  cntr_id TEXT NOT NULL UNIQUE,     -- upstream CNTR filename stem ('P66', '01', '03', '05', '032', ...)
  siglum TEXT NOT NULL,             -- display siglum ('𝔓66', 'א', 'B', 'D', 'W', '0171', ...)
  name TEXT NOT NULL,               -- 'Papyrus 66', 'Codex Sinaiticus (01)', ...
  ms_class INTEGER NOT NULL,        -- 1 (Class 1 early NT manuscripts through ~400 AD)
  ms_type TEXT NOT NULL CHECK (ms_type IN ('papyrus', 'uncial')),
  date_min INTEGER,
  date_max INTEGER,
  century_label TEXT,
  verse_count INTEGER NOT NULL DEFAULT 0,
  books_json TEXT NOT NULL,         -- JSON array of extant OSIS book codes
  source TEXT NOT NULL REFERENCES source(id),
  license TEXT NOT NULL CHECK (license = 'CC-BY-SA-4.0')
) WITHOUT ROWID;

-- Per-verse diplomatic & clean Greek transcriptions parsed from CNTR MES format
CREATE TABLE witness_verses (
  witness_id TEXT NOT NULL REFERENCES witness_meta(id),
  vk TEXT NOT NULL,                 -- canonical OSIS verse key ('John.1.1', 'Mark.16.14', ...)
  bbcccvvv TEXT NOT NULL,           -- original CNTR 8-digit key ('43001001')
  canon INTEGER NOT NULL,           -- sortable canonical integer matching original.sqlite & manuscripts.sqlite
  clean_text TEXT NOT NULL,         -- clean Unicode Greek text (MES structural markers stripped, primary hand)
  diplomatic_text TEXT NOT NULL,    -- preserved CNTR MES diplomatic transcription (page/col/line/hand/nomina sacra)
  nomina_sacra_json TEXT NOT NULL,  -- JSON array of nomina sacra forms marked with '=' in MES
  corrections_json TEXT NOT NULL,   -- JSON array of {"hand":"a","text":"..."} scribal correction layers
  has_lacuna INTEGER NOT NULL DEFAULT 0 CHECK (has_lacuna IN (0, 1)),
  PRIMARY KEY (witness_id, vk)
) WITHOUT ROWID;
CREATE INDEX idx_witness_verses_vk ON witness_verses (vk, witness_id);
CREATE INDEX idx_witness_verses_canon ON witness_verses (witness_id, canon);

-- @endpack: cntr-witnesses
