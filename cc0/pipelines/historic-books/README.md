# `cc0/pipelines/historic-books`

Reusable, stdlib-only ingestion pipeline for public-domain historic Christian literature (16th–17th Century Reformation, Anabaptist, Puritan, & Devotional Classics Wave 1 and beyond).

Emits deterministic, contract-compliant normalized JSONL archives in **both**:
1. **`early_christian` / `historic_books` normalized points** (`*.points.jsonl.gz`) — compatible with `tools/content-release` (`--from-file`), carrying `age_id: "reformation"` (and `track: "anabaptist"` for the Anabaptist parallel shelf), `date_start`, `date_end`, `century`, `author`, `author_short`, canonical OSIS `scripture_refs`, original-language pairing (`parallel_of`), edition/translator provenance, and a `record: "volume"` summary point.
2. **`andcross-book/1` normalized book records** (`*.content.jsonl.gz` + `*.meta.json`) — strictly matching `docs/data/content-contract.schema.json` and `scripts/check-content-contract.ts` (including exact canonical SHA-256 `h` and `h_corrected` hashes).

## Licensing Policy (Zero Exceptions)

Enforced programmatically in [`licensing.py`](licensing.py):
- **Dual-Jurisdiction Worldwide PD ONLY:** US published `<= 1930` **and** EU/UK translator/editor death `<= 1955` (life+70), or verified anonymous/collective pre-1925 publications, or original-language texts authored before 1900.
- **Scoped CC BY-SA 4.0** is allowed *only* for Wikisource original-language transcriptions of PD texts (e.g., Léon Brunschvicg's 1897 French *Pensées*). Zero NC/ND licenses.
- **Hard Denylist** rejects Battles Calvin (1960), *Luther's Works* AE, Packer *Bondage* / 1959 Owen intro, Banner of Truth paperbacks/modernizations, Herald Press Anabaptist translations, GAMEO, Krailsheimer/Lafuma Pascal, John K. Ryan Francis de Sales, Stillman Fénelon, Tappert/Kolb-Wengert Book of Concord & Spener, Giger/Dennison Turretin, Kavanaugh/Rodriguez & E. Allison Peers Teresa/John of the Cross, Theodore Graebner (1939) Galatians, and Robert E. Smith Small Catechism.
- **Zero Boilerplate Leakage:** Project Gutenberg headers/footers/transcriber notes, CCEL/Logos notices, and Google Books/IA cover notices are stripped and checked on every emitted record.

## Usage

All downloaded raw sources and built outputs are stored **outside git** via `--sources-dir` / `--out-dir` (or env vars `ANDCROSS_HISTORIC_SOURCES` / `ANDCROSS_HISTORIC_OUT`; default git-ignored `.data/`). Never commit raw sources, binaries, or built archives into git.

```bash
# 1. Verify manifest licensing & metadata offline
python3 -I cc0/pipelines/historic-books/ingest.py verify \
  --manifest cc0/pipelines/historic-books/sources_reformation.json --require-pinned

# 2. Fetch raw sources and verify exact SHA-256 & byte lengths
python3 -I cc0/pipelines/historic-books/ingest.py fetch \
  --manifest cc0/pipelines/historic-books/sources_reformation.json \
  --sources-dir "$ANDCROSS_HISTORIC_SOURCES"

# 3. Parse, hygiene-check, and emit normalized JSONL.gz + ingest_report.json
python3 -I cc0/pipelines/historic-books/ingest.py build \
  --manifest cc0/pipelines/historic-books/sources_reformation.json \
  --sources-dir "$ANDCROSS_HISTORIC_SOURCES" \
  --out-dir "$ANDCROSS_HISTORIC_OUT"

# 4. Run offline unit tests
python3 -I -m unittest discover -s cc0/pipelines/historic-books -p 'test_*.py' -v
```

## Files

| File | Purpose |
|---|---|
| `licensing.py` | Dual-jurisdiction Worldwide PD validator, modern-edition denylist, and boilerplate/contamination scanner |
| `scripture.py` | ThML `<scripRef>` and plain-text (Arabic & Roman numeral) Scripture reference extractor -> canonical OSIS |
| `parsers.py` | Clean parsers for CCEL ThML XML (including parallel table columns), Project Gutenberg `.txt`, IA OCR `_djvu.txt`, BookOfConcord.org 1921 Triglot bundles, and Wikisource bundles |
| `normalize.py` | Deterministic emitters for `early_christian` points JSONL.gz and `andcross-book/1` JSONL.gz |
| `ingest.py` | CLI driver (`verify`, `fetch`, `pin`, `build`) |
| `ingest_awakenings_c18_c19.py` | Track 3B CLI driver for 18th–19th c. Awakenings, Reference Classics & Pre-1931 Worldwide-PD Wave (includes Matthew Henry 66/66 verifier & SQLite catalog emitter) |
| `sources_reformation.json` | SHA-256-pinned manifest of Wave 1 Reformation, Anabaptist, Puritan, & Devotional sources |
| `sources_awakenings_c18_c19.json` | SHA-256-pinned manifest of Track 3B (74 volumes/works across Matthew Henry 66/66, Schaff HCC & Creeds, Edwards, Wesley, Whitefield, Wilberforce, Richard Allen, Spurgeon, Finney, Palmer, Simpson, Moody, Torrey, Hodge, Ryle, Müller, Hudson Taylor, Paton, Thérèse FR 1912, Newman, Murray, Chesterton, Machen, Vos) |
| `sources_medieval_c09_c15.json` | SHA-256-pinned manifest of Track 3C 9th–15th Century Medieval Core Wave (37 works, Worldwide PD + scoped Wikisource CC BY-SA 4.0) |
| `ingest_medieval_c09_c15.py` | Track 3C CLI driver (`verify`, `fetch`, `pin`, `build`, `run`) with strict dual-jurisdiction Worldwide-PD & Tradition/Stream Lens (`stream_id`, `streams[]`) checks |
| `ocr_queue_reformation.json` | Verified PD scan-OCR queue for Colab GPU OCR (Burroughs 1651, Calvin 1559 Latin, 3-column Triglot Concordia PDF, unabridged Baxter 1650, Dutch *Martyrs Mirror* 1685) |
| `ocr_queue_awakenings_c18_c19.json` | Cleanly logged unavailable/OCR-queued Track 3B items (Whitefield 1738–41 Journals, Thérèse Dziewicki 1901 EN, William Seymour *The Apostolic Faith* 1906–08) |
| `ingest_historical_heresies.py` | CLI driver (`verify`, `fetch`, `pin`, `build`) for the Historical Heresies Primary Sources & Ecumenical Refutation Cross-Links Wave (`stream_id: "historical-heresy"`, `category: "historical-heresy"`) |
| `sources_historical_heresies.json` | SHA-256-pinned Worldwide-PD manifest across all 11 historical heresy families (Arianism, Monarchianism, Marcionism, Early Gnosticism, Montanism, Manichaeism, Donatism, Pelagianism, Nestorianism, Eutychianism, Socinianism) with conciliar condemnations & ANF/NPNF orthodox refutation links |
| `test_historic_books.py` | Offline unit test suite (Wave 1 Reformation/Puritans + core pipeline) |
| `test_awakenings_c18_c19.py` | Offline unit test suite (Track 3B Worldwide-PD gate, copyright traps, DocSouth TEI, CCEL stub rejection, Matthew Henry 66/66, SQLite & `resources.json` registration) |
| `test_medieval_c09_c15.py` | Offline unit test suite (Track 3C Medieval Worldwide-PD gate, parsers, normalizers, and `resources.json` routing) |
| `test_historical_heresies.py` | Offline unit test suite (Historical Heresies Worldwide-PD gate, hard blocks for Nag Hammadi & Driver/Hodgson 1925, badging, parsers, & registry routing) |
