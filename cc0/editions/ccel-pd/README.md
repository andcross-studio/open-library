# CCEL public-domain classics

Public-domain Christian classics from the [Christian Classics Ethereal Library](https://ccel.org/) (CCEL), normalized to `andcross-book/1`: 298 works. The texts are published as release archives; git holds the pins, the death-year table and the rights evidence.

| Cohort | Works | Release | Archive SHA-256 |
|---|---:|---|---|
| 1 | 194 | [ccel-pd-c1-r20261204T063247Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-c1-r20261204T063247Z) | `2516c2410405303a6b5eb2a743fcd200c7988fde3f6cf4c4af857ce26f97f1c1` |
| 2 | 74 | [ccel-pd-c2-r20261204T063247Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-c2-r20261204T063247Z) | `6d9241f2b365cb8c27853448c37fa72bc1d61cc11230c8649a19f4a60b521b06` |
| 3 | 16 | [ccel-pd-c3-r20261204T063247Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-c3-r20261204T063247Z) | `f6f2739ac1008763e63ffe507965bb415829c7958cd404628a76b444f08eb1c3` |
| reinstated (anonymous ruling) | 7 | [ccel-pd-r1-r20261204T092300Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-r1-r20261204T092300Z) | `c68734271f5ef3899c51b76341802eadf07e3f529af486aead7b8df87eb092cf` |
| reinstated (printed ≤ 1870) | 5 | [ccel-pd-r2-r20261204T115004Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-r2-r20261204T115004Z) | `566cc9fb146d8fc86a40ff954d1548cf2be8f2ac7db10b5663cec9cac91f23c3` |
| reinstated (printed ≤ 1870, corrected) | 1 | [ccel-pd-r3-r20261204T120241Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-r3-r20261204T120241Z) | `2d1b5588b31bdd89aa296f1eae9bde43aa01ede8859bed18c60520078b162f89` |
| Calvin, *Institutes* (Beveridge 1845) | 1 | [ccel-pd-calvin-r20261204T132341Z](https://github.com/future-church-company/open-library/releases/tag/ccel-pd-calvin-r20261204T132341Z) | `6454a6a87f364b2a60cbb2328cee5c09b56a9be624975aff82f47d88c656d8dd` |

These releases supersede two earlier sets, both deleted with their tags:
- `ccel-pd-c1-r20261204T022819Z`, recalled after a rights recheck of translations and editors;
- the cohort 1–2 releases `r20261204T042434Z`, which recorded series editors as translators.

**Files**
- The `sources_ccel_pd.*.json` files pin every source ThML file by URL, SHA-256 and bytes. Each entry carries its print edition, its translators and editors, and its `rights_basis`. Each file also lists its held-back works with their reasons.
- [`deaths.json`](deaths.json) (CC0) gives death years from Wikidata (pinned by QID and entity revision) and Library of Congress name authorities (pinned by URI).
- [`corrections.jsonl`](corrections.jsonl) (CC0) holds recorded corrections. Each is an exact-match op with its rule, the reader's note and the reason, and the record keeps its original text. So far there is one: a CCEL transcriber's note removed from Teresa's *Life*.
- [`anon_evidence.json`](anon_evidence.json) (CC0) logs, for each translation that had no named translator, the identity search and the ≤ 1870 printing check, with the reviewed decision; parked works carry their blocker.

**Rights.** CCEL's own rights field is never evidence. Each work clears on one of three bases:
- `author-death`: the print edition is dated 1930 or earlier, and every named author, translator, editor and reviser died in 1955 or earlier;
- `anonymous-70-from-publication`: a translation published anonymously, by 1930 and more than 70 years ago, after a logged identity search;
- `presumed-dead-printed-<=1870`: the earliest dated printing we hold of that text or translation is 1870 or earlier (the printing is pinned: our own source, or an Internet Archive printing whose text matches ours).

A contributor identified with a death year after 1955 blocks on any basis. Works stay out if their front matter shows a later year or copyright, if their text cites a modern copyrighted Bible version, or if they are anthologies whose contributors are not all proven.

Producer: `tools/ccel-pd` in the andcross books repository. Licence: public-domain texts; the andcross normalisation, pins, table and evidence are CC0-1.0. Please support CCEL: <https://ccel.org/donate>.
