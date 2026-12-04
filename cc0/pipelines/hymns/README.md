# Hymnals: public-domain hymnals as printed (`andcross-hymns/1`)

This pipeline turns pinned public-domain and CC0 hymnal transcriptions into structured records.

- **Hymnals:** each hymnal is kept as printed, with its own numbers, sections, stanzas, meters and spelling.
- **Hymn texts:** the same text in several hymnals is linked by a `hymntext` record and never merged.
- **Verse lookup:** a reference list answers "hymns on this verse" through the universal verse hub (`hk`).

| Record | Key | Holds |
|---|---|---|
| `hymnal` | `hymnal:<slug>` | title, compilers, year, edition, sections, source pins, licence |
| `hymn` | `hymn:<hymnal>:<number>` | one printing: number (and spoken form), title, first line, authors, meter, stanzas with line objects `{text, indent?, repeat?, lang?}`, the refrain stored once with `refrain_after` markers, scripture with tiers, page, text id |
| `hymntext` | `hymntext:<first-line slug>` | the text across hymnals: members, language, `original_text` |
| `hymn_ref` | `hymnref:<hymnal>:<number>:<n>` | one scripture place: OSIS range, hub keys, tier (paraphrase, quote, allusion or theme) |

## Run

```sh
python3 -I cc0/pipelines/hymns/hymns.py fetch --sources-dir .data/hymn-sources
python3 -I cc0/pipelines/hymns/hymns.py build --sources-dir .data/hymn-sources --out-dir .data/hymns --batch 1 \
  [--hub versification_hub.points.jsonl ...]
python3 -I cc0/pipelines/hymns/test_hymns.py
```

`build` writes `hymns.points.jsonl` (one `{id, payload}` per line, sorted by id) and `hymns.summary.json`. The built data
is published as a GitHub Release asset, never committed.

## Sources and rights

Every file is pinned in `sources.json` by URL and SHA-256, and `build` refuses a mismatch.

- **CCEL ThML hymnals:** CCEL must mark them public domain, and the printing must be from before 1931.
- **EEBO-TCP and Evans-TCP psalters:** the TEI header must carry the CC0 dedication. These are the Scottish Psalter
  1650, the Bay Psalm Book 1640, the New England Psalm Book 1651 and Sternhold and Hopkins 1562.
- **Hymnary.org** is never a source. It is used for lookup and cross-checking by hand only.

The code and our derived fields are dedicated to the public domain under CC0-1.0: keys, clusters, normalized meters,
spoken forms and tiers.

## Releases

| Release | Hymnals | Asset (cc0-pd) | SHA-256 |
|---|---|---|---|
| [`hymnals-batch1-r20261203T222748Z`](https://github.com/andcross-studio/open-library/releases/tag/hymnals-batch1-r20261203T222748Z) | 37 | `open-library-hymnals-batch1-r20261203T222748Z-reference-cc0-pd.tar.gz` | `fea1ae04f8df45a5b1006cf079dd670961997ab62fd439b4a1bf4f427ca47001` |
| [`hymnals-batch2-r20261204T020454Z`](https://github.com/andcross-studio/open-library/releases/tag/hymnals-batch2-r20261204T020454Z) | 14 new, 7 corrected | `open-library-hymnals-batch2-r20261204T020454Z-reference-cc0-pd.tar.gz` | `a684630835aed1fab131df30eb710c570793ba08d7554003de263c231602bd7c` |
| [`hymnals-olney-fix-r20261204T030735Z`](https://github.com/andcross-studio/open-library/releases/tag/hymnals-olney-fix-r20261204T030735Z) | Olney 1779 v2 | `open-library-hymnals-olney-fix-r20261204T030735Z-reference-cc0-pd.tar.gz` | `ba0a43462e30ec1bcea2f0c2eebc543a43e8188f14aadcc07511d609b85f4d7e` |

Each archive holds one JSONL file per hymnal, plus `hymntexts:index` and `crossrefs:hymns` (cumulative).

**Held out until their rights are cleared for worldwide public domain:**
- the 1916 Episcopal Hymnal: every author's death year must be confirmed;
- the Evangelical Lutheran Hymn-Book: Gutenberg's copy carries a 1927 alteration, so its printing year must be confirmed.

Their pins stay in `sources.json`, but their records are not in these releases, nor in the index or the verse lookup.

## Corrections and pronunciation

- **Corrections:** `corrections/<hymnal>.corrections.jsonl` (CC0) holds our corrections, applied with exact matching; the source's original is kept in each record's `changes[]`. Olney's five corrected headings are checked against the 1779 first edition, whose three tables of contents are transcribed in `evidence/olney-1779-tables.tsv`.
- **Pronunciation:** `pronunciations.tsv` (CC0) is the house lexicon behind `lines[].pron`, the hints for archaic forms (`{at, len, ipa?, spoken?}` in UTF-16 offsets).
