# pipelines/word-align

Universal hub-aligned (`hk`) word-level alignment from Original Languages (TAHOT `hb`, TAGNT `gnt`, Swete `lxx`) into exact UTF-16 `(start_u16, end_u16)` word spans across all 37 Bible translations.

Replaces the legacy KJV-only `study_rendering` / `tagged_english` assumption with a universal, translation-agnostic, per-Bible `word_align` + `rendering_summary` layer shipped directly inside each Bible's own SQLite (`bundle-app.sqlite` for BSB and each on-demand `bible.<code>` `item.sqlite`), keeping `original.sqlite` lean and keeping standalone SQLite packs self-contained.

## Architecture & Tiers

Every Bible passage (`verse` and `superscription`) is paired to its original-language verse(s) strictly through **`versification:hub` + `versification:hub-<scheme>` (`hk`)** — never KJV `vk`:

- **NT (`book 40..66`):** aligns directly to TAGNT `gnt` (`layer = 'gnt'`).
- **LXX-based OT (`brenton`, `abp`) & Deuterocanon (`book > 66`):** aligns directly to Swete `lxx` (`layer = 'lxx'`). Merged Swete verses (such as `Ps.22.1` spanning `[Ps.23.0, Ps.23.1]`) are split at the Hebrew title/v.1 boundary so every word carries its exact `hk`.
- **MT-based OT (all other 35 Bibles):** aligns directly to TAHOT `hb` (`layer = 'hb'`), falling back to `lxx` only where `hb` has no verse for that `hk`.

### Alignment tiers

1. **Gold tier (`confidence = 1000`, sub-phrase refined `950`):**
   - **BSB (OT + NT) & MSB (BSB OT + MSB NT):** Berean alignment tables (`study.sqlite` `alignment`), projected onto live `passages.content` via monotonic token matching (resilient to `bsb.corrections.jsonl`, curly apostrophes, and punctuation) and DP-matched to exact 0-based `original.sqlite` `orig_pos`.
   - **ABP (OT + NT):** Apostolic Bible Polyglot interlinear (`abp-words.tsv`), projected onto `bible:abp` with Greek-to-English reordering support and sub-phrase lexical splitting onto Swete `lxx` (OT) and TAGNT `gnt` (NT). **Strict licensing boundary:** ABP data stays exclusively inside `bible.abp` and is never ingested into `PivotBank` or any other Bible.
   - **KJV (OT + NT):** `original.sqlite` `tagged_english` (`translation = 'kjv'`), projected onto `bible:kjv` with monotonic repeated-lemma disambiguation (`G3056` in `John 1:1`, etc.). KJV Apocrypha falls through cleanly to the universal LXX aligner.
2. **Clean-room universal dual-signal tier (`confidence = 100..950`)** for all remaining 33 Bibles (plus any uncovered verses such as KJV Apocrypha):
   - **Signal 1 (Direct Original ↔ English):** `original.sqlite` TBESH/TBESG/LSJ lexicon gloss overlap + proper-name consonant-skeleton phonetic matching + coarse POS compatibility + per-Bible bidirectional FastAlign IBM Model 1/2 EM with explicit NULL state.
   - **Signal 2 (Gold English-pivot transfer):** Monotonic English-to-English alignment against public-domain Gold BSB & Gold KJV verses sharing the exact same universal `hk` (handling archaic↔modern equivalences like `thee`/`you`, `hath`/`has`, `sheweth`/`shows`, `Jehovah`/`LORD`, `Sion`/`Zion`).
   - Leaves supplied/paraphrased words cleanly unaligned rather than forcing noisy spans.

## SQLite Schema (per Bible SQLite)

Embedded into `bundle-app.sqlite` (for BSB) and each `bible.<code>`'s `item.sqlite`:

```sql
CREATE TABLE word_align (
  passage_id INTEGER NOT NULL,
  hk INTEGER NOT NULL,
  start_u16 INTEGER NOT NULL,
  end_u16 INTEGER NOT NULL,
  layer TEXT NOT NULL,          -- 'hb' | 'gnt' | 'lxx'
  orig_pos INTEGER NOT NULL,    -- 0-based index in original.sqlite verse.words
  strongs TEXT NOT NULL,        -- e.g. 'H1697', 'G3056', 'XG01016' ('' if NULL in lexicon)
  role TEXT NOT NULL,           -- 'content' | 'function'
  confidence INTEGER NOT NULL,  -- 1..1000 (1000 = gold exact, 100..950 = clean-room)
  PRIMARY KEY (passage_id, hk, layer, orig_pos, start_u16)
) WITHOUT ROWID;
CREATE INDEX word_align_by_strongs ON word_align (strongs, hk);
CREATE INDEX word_align_by_orig ON word_align (hk, layer, orig_pos);

CREATE TABLE rendering_summary (
  strongs TEXT NOT NULL,
  rendering TEXT NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (strongs, rendering)
) WITHOUT ROWID;
```

- `word_align_by_strongs (strongs, hk)` powers single-query batch highlight fetching for 50-verse Occurrences pages (`WHERE strongs = ? AND hk IN (...)`).
- `word_align_by_orig (hk, layer, orig_pos)` powers bidirectional English ↔ Interlinear highlighting.
- `rendering_summary` aggregates normalized `role = 'content'` display renderings (mirroring `study.py`'s `study_rendering` case folding and `< 10%` function-word filtering) for Word Study's Translations tab and Occurrences rendering filter in the user's active Bible.

## Hard Invariants (`validate_word_align`)

Every generated and injected row is strictly verified against stored `passages.content`:

- `0 <= start_u16 < end_u16 <= u16len(content)` (exact UTF-16 code units matching Swift `NSRange` 1:1).
- Neither `start_u16` nor `end_u16` splits a UTF-16 surrogate pair.
- Clean word boundaries: never mid-word, no leading/trailing whitespace or outer punctuation.
- `passages.content`, `italics`, `wj`, `lines`, `style`, `footnotes`, `headings`, `chunks`, and `vector_sets` are **never modified** (zero diff).

## Usage

### Build per-Bible alignment artifacts

```bash
python3 -I pipelines/word-align/build_word_align.py \
  --bundle <export>/bundle-app.sqlite \
  --keys <export>/keys.sqlite \
  --original <inputs>/original-pack/original.sqlite \
  --study <export>/study.sqlite \
  --abp-words <build>/abp/abp-words.tsv \
  --releases <releases> \
  --ledger data/ledger.json \
  --out build/word-align \
  --bibles bsb kjv abp web brenton ylt \
  --audit --eval-holdout
```

Use `--all` to process all 37 Bibles present in `--bundle`.

### Embed into Bible app packs (standalone per-Bible SQLite)

```bash
python3 -I downstream pack builders/app_packs.py cut-items \
  --export <export> \
  --releases <releases> \
  --out build/app-packs \
  --word-align build/word-align
```

### Run offline unit tests

```bash
python3 -I pipelines/word-align/test_word_align.py -v
python3 -I downstream pack builders/test_cut_word_align.py -v
```

## Licensing

100% clean-room, zero CATSS/CCAT, zero NC/ND datasets:

- STEPBible TAHOT, TAGNT, TBESH, TBESG, TVTMS (Tyndale House Cambridge, CC BY 4.0)
- Swete Septuagint via Hidden Manna / QuantForge / First1KGreek (CC BY-SA 4.0, scoped to LXX-aligned packs)
- Berean Bible tables (public domain) and KJV Strong's tagging (public domain outside the UK)
- Apostolic Bible Polyglot interlinear (used by permission; strictly isolated to `bible.abp` and never used as a pivot for any other Bible)
