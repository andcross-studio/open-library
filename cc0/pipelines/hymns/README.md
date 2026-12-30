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

| Release | Contents | Asset (cc0-pd) | SHA-256 |
|---|---|---|---|
| [`hymnals-batch1-r20261204T043447Z`](https://github.com/future-church-company/open-library/releases/tag/hymnals-batch1-r20261204T043447Z) | 32 hymnals (incl. Olney 1779 v2) | `open-library-hymnals-batch1-r20261204T043447Z-reference-cc0-pd.tar.gz` | `694334d9d8f15e2325b31d3c9cc48bb21c54f455d33a7af1c3c2f4ebc2579869` |
| [`hymnals-batch2-r20261204T043447Z`](https://github.com/future-church-company/open-library/releases/tag/hymnals-batch2-r20261204T043447Z) | 13 hymnals + cumulative `hymntexts:index` and `crossrefs:hymns` | `open-library-hymnals-batch2-r20261204T043447Z-reference-cc0-pd.tar.gz` | `2720676ce12ddc6621d3ab7bed497eac366e9ea938a821ef3ce3342a99430546` |

These supersede the recalled `hymnals-batch1-r20261203T222748Z`, `hymnals-batch2-r20261204T020454Z` and `hymnals-olney-fix-r20261204T030735Z`.

**Rights.** Each hymnal in `sources.json` has a `rights` record, and the build releases only those marked `cleared`.

A cleared hymnal names its people with Wikidata ids and death dates, or it states its basis. There are two bases:
- **The printing-date bound:** a contributor to a book printed in 1861 or earlier would have to have lived past 110 to die after 1955.
- **The TCP CC0 dedication.**

`pending` records carry their reason. Eight hymnals are pending:
- Prudentius tr. Pope and Davis: R. F. Davis is unproven.
- Gerhardt's *Spiritual Songs*: the translator John Kelly is unidentified.
- Bevan's *Ter Steegen* II: its initialled contributors are unidentified.
- Lewis's *Sweet Singers of Wales*: the authors of the Welsh originals are unchecked.
- Otterbein 1890, Longfellow's *Book of Hymns* (1910 printing), Episcopal 1916, Lutheran 1912: anthologies printed after 1861.

## Corrections and pronunciation

- **Corrections:** `corrections/<hymnal>.corrections.jsonl` (CC0) holds our corrections, applied with exact matching; the source's original is kept in each record's `changes[]`. Olney's five corrected headings are checked against the 1779 first edition, whose three tables of contents are transcribed in `evidence/olney-1779-tables.tsv`.
- **Pronunciation:** `pronunciations.tsv` (CC0) is the house lexicon behind `lines[].pron`, the hints for archaic forms (`{at, len, ipa?, spoken?}` in UTF-16 offsets).
