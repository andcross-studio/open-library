# Christian works from English Wikisource

These are public-domain Christian works as transcribed by English Wikisource. The texts are published as GitHub Release archives in the **share-alike bucket** (`*-cc-by-sa.tar.gz`), because the transcriptions are CC BY-SA 4.0 by the English Wikisource contributors. They never go into a public-domain archive.

This folder holds only our metadata, one `cohortC-partN.pins.json` file per release:

- each work's Wikisource page;
- the SHA-256 of the fetched bundle (rendered pages with their revision ids);
- the header year;
- the death years of the author, translator and editor (Wikidata);
- the SHA-256 of the built `andcross-book/1` files.

## Rights, per work
- **US:** a public-domain template on the page, and a header year of 1930 or earlier.
- **Life+70 countries:** every named author, translator and editor died by 1955.
- **Translations:** a translation needs a named translator who died by 1930, because the header year may be the original's. Unnamed translations stay out.
- **Anthologies and periodicals:** every contributor counts. One passes only from an edition of 1865 or earlier.
- **Duplicates:** works already published from Project Gutenberg are left out.
- **Excluded:** stubs pointing at scans, incomplete transcriptions and reference dictionaries.

Producer: `tools/historic-books/wikisource_pd.py` in theology-books (PR #3574).

## Releases

| Cohort.part | Tag | Works | Asset | SHA-256 | Bytes |
|---|---|---|---|---|---|
| 1.1 | [wikisource-pd-c1p1-r20261204T043407Z](https://github.com/future-church-company/open-library/releases/tag/wikisource-pd-c1p1-r20261204T043407Z) | 66 | `open-library-wikisource-pd-c1p1-r20261204T043407Z-reference-cc-by-sa.tar.gz` | `6afcb4b765fbd1bb16fadaee78235705c1c15db8a4ae127c10f641bc86182ba3` | 19,860,224 |
| 1.2 | [wikisource-pd-c1p2-r20261204T043428Z](https://github.com/future-church-company/open-library/releases/tag/wikisource-pd-c1p2-r20261204T043428Z) | 65 | `open-library-wikisource-pd-c1p2-r20261204T043428Z-reference-cc-by-sa.tar.gz` | `71ab75d770fbbee7f62f4cb2608e57aa4c3867f2d148c144b28a249267a9ff07` | 3,669,956 |

## Recalled 2026-12-04

`wikisource-pd-c1p1-r20261204T035328Z` and `wikisource-pd-c1p2-r20261204T035350Z` were deleted. Part 2 held *The Book of American Negro Poetry* (1922), an anthology with contributors who died after 1955, so it fails life+70. Part 1 held two translations with no named translator and two duplicates of Gutenberg works. All of these are now pending or held, and the releases above supersede both.
