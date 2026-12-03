# `cc0/pipelines/early-historians`

SHA-256 pinned fetcher, parser, aligner, and exporter for **Early Non-Christian Historians & Primary Witnesses (1st–6th c. AD)** (`CC0-1.0`).

Produces deterministic normalized JSONL points and `andcross-book/1` per-resource JSONL with aligned `section_ref` / `align_key` keys between English translations and Greek/Latin originals for downstream interlinear and word-alignment workflows.

## Standardized Witness Taxonomy (Never Church Fathers)

Every work and passage carries standardized, non-patristic metadata under the `history:*` resource namespace:

- `category`: `"jewish-witness"` | `"classical-witness"` | `"pagan-polemic"` | `"secular-history"`
- `tradition`: `"second-temple-jewish"` | `"greco-roman-pagan"` | `"imperial-pagan"` | `"neoplatonist-pagan"` | `"late-antique-secular-christian"`
- `age_id`: `"pre-nicaea"` (1st–3rd c. & Second Temple background) | `"post-nicaea"` (4th–6th c.)
- `date_start`, `date_end`, `century`, `author`, `author_short`, `license`

## Strict ShareAlike (`CC BY-SA 4.0`) Isolation

- **`early_historians`** (`history:josephus`, `history:philo`, `history:tacitus`, `history:pliny`, `history:suetonius`, `history:origo-constantini`, `history:pseudepigrapha-charles`, `history:julian`, `history:ammianus`, `history:lucian`, `history:marcus-aurelius`, `history:procopius`, `history:zosimus`, `history:eutropius`, `history:jordanes`): **100% pure Worldwide Public Domain (`pd-classical`)** English translations (pre-1931 and verified unrenewed US PD). Zero Perseus/First1KGreek CC BY-SA text ever enters any English resource.
- **`history:orig-latin-pd`** (`early_historians_orig`, `"vectors": {}`): **100% pure Public Domain (`pd-classical`)** Latin originals from The Latin Library.
- **`history:orig-greek-cc-by-sa`** (`early_historians_orig`, `"vectors": {}`): **strictly isolated `CC BY-SA 4.0` (`classical-cc-by-sa`)** Greek TEI XML originals from commit-pinned `PerseusDL/canonical-greekLit` and `OpenGreekAndLatin/First1KGreek`.

## Usage

All raw downloads and built artifacts stay outside git (configured via `--sources-dir` / `$EARLY_HISTORIANS_SOURCES_DIR` and `--out-dir` / `$EARLY_HISTORIANS_INPUTS_DIR`).

```bash
# 1. Verify pinned SHA-256 manifest offline
python3 -I cc0/pipelines/early-historians/fetch.py --check

# 2. Fetch all 255 SHA-256 pinned sources
python3 -I cc0/pipelines/early-historians/fetch.py \
  --sources-dir "$EARLY_HISTORIANS_SOURCES_DIR"

# 3. Parse, align EN <-> Greek/Latin, export normalized JSONL + andcross-book/1, and verify all 31 landmarks
python3 -I cc0/pipelines/early-historians/export_historians.py \
  --sources-dir "$EARLY_HISTORIANS_SOURCES_DIR" \
  --out-dir "$EARLY_HISTORIANS_INPUTS_DIR"
```

## Tests

```bash
python3 -I -m unittest discover -s cc0/pipelines/early-historians -p 'test_*.py' -v
```
