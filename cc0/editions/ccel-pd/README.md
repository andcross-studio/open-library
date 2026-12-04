# CCEL public-domain classics

Public-domain Christian classics from the [Christian Classics Ethereal Library](https://ccel.org/) (CCEL), normalized to `andcross-book/1`. The texts are published as release archives. Git holds only the pins and the death-year table.

| Cohort | Works | Release | Archive SHA-256 |
|---|---:|---|---|
| 1 | 194 | [ccel-pd-c1-r20261204T042434Z](https://github.com/andcross-studio/open-library/releases/tag/ccel-pd-c1-r20261204T042434Z) | `05ca6cf9194583ae55aca57851f2bb40bebdb1d4ff2f94e1731a4b93c4f04564` |
| 2 | 74 | [ccel-pd-c2-r20261204T042434Z](https://github.com/andcross-studio/open-library/releases/tag/ccel-pd-c2-r20261204T042434Z) | `53c92d8cb224c2bb9351771fabfc2bfca7c81f94ae73b3088d0bcbe50ef19afa` |

Cohort 1 supersedes the recalled `ccel-pd-c1-r20261204T022819Z`. A rights recheck moved 33 of its works to pending: translations with no proven translator, and unproven editors.

- [`sources_ccel_pd.c1.json`](sources_ccel_pd.c1.json) and [`sources_ccel_pd.c2.json`](sources_ccel_pd.c2.json) pin every source ThML file by URL, SHA-256 and bytes, with its print edition and rights basis. They also list every held-back work with its reason.
- [`deaths.json`](deaths.json) (CC0) gives the death years that were not in CCEL's own data. Each comes from Wikidata and is pinned by QID and entity revision. CCEL's author-page dates are used only to choose among Wikidata candidates and are never the source. Homonyms are kept apart by name, role and edition year.

**Rights rule.** The print edition is dated 1930 or earlier (for a translation, the translation's own edition), and every named author, translator, editor and reviser died in 1955 or earlier. CCEL's own rights field is not evidence. A work stays out if any of these holds:
- it is a translation with no named translator, or one whose death year is unproven;
- its title page names an editor or reviser whose death year is unproven;
- it is an anthology whose contributors are not all proven;
- its front matter shows a year or a copyright after 1930;
- its text cites a modern copyrighted Bible version.

Producer: `tools/ccel-pd` in the andcross books repository. Licence: public domain texts; the andcross normalisation, pins and table are CC0-1.0. Please support CCEL: <https://ccel.org/donate>.
