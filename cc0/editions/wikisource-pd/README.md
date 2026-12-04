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
- **Excluded:** stubs pointing at scans, incomplete transcriptions and reference dictionaries.

Producer: `tools/historic-books/wikisource_pd.py` in theology-books (PR #3574).

## Releases

| Cohort.part | Tag | Works | Asset | SHA-256 | Bytes |
|---|---|---|---|---|---|
| 1.1 | [wikisource-pd-c1p1-r20261204T035328Z](https://github.com/andcross-studio/open-library/releases/tag/wikisource-pd-c1p1-r20261204T035328Z) | 70 | `open-library-wikisource-pd-c1p1-r20261204T035328Z-reference-cc-by-sa.tar.gz` | `11bf2b44f0ee1802bbe498002e1611f6d3f8c383a1c113c16600788b1ddd2882` | 19,288,563 |
| 1.2 | [wikisource-pd-c1p2-r20261204T035350Z](https://github.com/andcross-studio/open-library/releases/tag/wikisource-pd-c1p2-r20261204T035350Z) | 69 | `open-library-wikisource-pd-c1p2-r20261204T035350Z-reference-cc-by-sa.tar.gz` | `339dcb3af4e50fba55cd61e43c30b4a6128710b203613b6fd8de1184556f74c1` | 5,785,128 |
