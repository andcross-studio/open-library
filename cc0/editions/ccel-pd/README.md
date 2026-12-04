# CCEL public-domain classics

Public-domain Christian classics from the [Christian Classics Ethereal Library](https://ccel.org/) (CCEL), normalized to `andcross-book/1`. The texts are published as release archives. Git holds only the pins and the death-year table.

| Cohort | Works | Release | Archive SHA-256 |
|---|---:|---|---|
| 1 | 194 | [ccel-pd-c1-r20261204T063247Z](https://github.com/andcross-studio/open-library/releases/tag/ccel-pd-c1-r20261204T063247Z) | `2516c2410405303a6b5eb2a743fcd200c7988fde3f6cf4c4af857ce26f97f1c1` |
| 2 | 74 | [ccel-pd-c2-r20261204T063247Z](https://github.com/andcross-studio/open-library/releases/tag/ccel-pd-c2-r20261204T063247Z) | `6d9241f2b365cb8c27853448c37fa72bc1d61cc11230c8649a19f4a60b521b06` |
| 3 | 16 | [ccel-pd-c3-r20261204T063247Z](https://github.com/andcross-studio/open-library/releases/tag/ccel-pd-c3-r20261204T063247Z) | `f6f2739ac1008763e63ffe507965bb415829c7958cd404628a76b444f08eb1c3` |
| reinstated | 7 | [ccel-pd-r1-r20261204T092300Z](https://github.com/andcross-studio/open-library/releases/tag/ccel-pd-r1-r20261204T092300Z) | `c68734271f5ef3899c51b76341802eadf07e3f529af486aead7b8df87eb092cf` |

These releases supersede the recalled `ccel-pd-c1-r20261204T022819Z` (33 works moved to pending after a rights recheck of translations and editors) and the cohort 1–2 releases `r20261204T042434Z`. Those carried the same works but recorded series editors as translators.

- [`sources_ccel_pd.c1.json`](sources_ccel_pd.c1.json), [`.c2.json`](sources_ccel_pd.c2.json) and [`.c3.json`](sources_ccel_pd.c3.json) pin every source ThML file by URL, SHA-256 and bytes, with its print edition and rights basis. They also list every held-back work with its reason.
- [`sources_ccel_pd.r1.json`](sources_ccel_pd.r1.json) pins the works reinstated under the anonymous-translation ruling. Every pinned work records its `rights_basis`: `author-death`, or `anonymous-70-from-publication` (a translation published anonymously, by 1930 and more than 70 years ago).
- [`anon_evidence.json`](anon_evidence.json) (CC0) logs the identity search for each translation that had no named translator. It covers the CCEL title page, prefaces and notes; the original printings on the Internet Archive, with the title page read from each scan; Open Library edition statements; and Library of Congress catalogue records. Each work's outcome is identified, anonymous or unresolved, and the reviewed decision is recorded.
- [`deaths.json`](deaths.json) (CC0) gives the death years that were not in CCEL's own data. Each comes from Wikidata (pinned by QID and entity revision) or from Library of Congress name authorities (pinned by URI, chosen by an LC name/title heading for the work when names collide). A translator must have been alive within ten years of the edition, and a name that a reprinted earlier translator could also bear stays unresolved. CCEL's author-page dates are used only to choose among Wikidata candidates and are never the source. Homonyms are kept apart by name, role and edition year.

**Rights rule.** The print edition is dated 1930 or earlier (for a translation, the translation's own edition), and every named author, translator, editor and reviser died in 1955 or earlier. CCEL's own rights field is not evidence. A work stays out if any of these holds:
- it is a translation with no named translator, or one whose death year is unproven;
- its title page names an editor or reviser whose death year is unproven;
- it is an anthology whose contributors are not all proven;
- its front matter shows a year or a copyright after 1930;
- its text cites a modern copyrighted Bible version.

Producer: `tools/ccel-pd` in the andcross books repository. Licence: public domain texts; the andcross normalisation, pins and table are CC0-1.0. Please support CCEL: <https://ccel.org/donate>.
