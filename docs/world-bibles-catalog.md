# Multilingual World-Language Bibles Catalog & Wave 1 Ingestion Architecture

Status: **Audited & Verified (2026-12-02)** — live upstream catalog audit across all 20 Priority Tier 1 world languages, SHA-256 verification of 37 downloaded USFM archives (cached outside git under `$ANDCROSS_WORLD_BIBLES_DIR`), verbatim license verification from each edition's `copr.htm` / upstream license page, localized book-name metadata (`data/scripture/book-names-i18n.json`), and Wave 1 end-to-end ingestion architecture onto the Universal Verse Hub (`hk`).

---

## 1. Strict Licensing Gate & Audit Summary

Every candidate edition was audited directly against its primary upstream license text (`https://ebible.org/<id>/copr.htm`, `https://emendatio.reverdin.eu/en/licenza/`, CrossWire SWORD `mods.d/*.conf`, and BibleSuperSearch API metadata) with `User-Agent: andcross-fetch/1.0`.

- **Accepted licenses (ONLY):**
  - **Public Domain (`pd`)** — verified worldwide expiration or explicit author dedication (jurisdiction caveats such as US URAA restoration or EU life+70 are flagged explicitly and never swept under the rug).
  - **`CC0 1.0 Universal` (`cc0`)**
  - **`CC BY 4.0` (`cc-by`)** (note: Portuguese `porbr2018` is `CC BY 3.0 BR`, documented transparently alongside `CC BY-SA 4.0` `poronbv`).
  - **`CC BY-SA 4.0` (`cc-by-sa`)** — **explicitly flagged** on every resource so share-alike stays strictly scoped to that individual `bible:<id>` resource and its standalone `app-pack:bible.<id>` pack (never mixed into `app-pack:bundle` or `app-pack:search`).
- **Strictly rejected:** `CC BY-NC`, `CC BY-ND`, `CC BY-NC-ND`, `CC BY-NC-SA`, `GPL`, `GFDL`, `All Rights Reserved`, CrossWire-only distribution permissions, and unstated rights.

### Readiness Summary Across the 20 Priority Tier 1 Languages

| Status | Count | Languages |
|---|---:|---|
| **Ready for Wave 1 USFM full-Bible ingestion (66 or 73 books)** | **16** | `es`, `de`, `fr`, `pt`, `zh-Hans`, `zh-Hant`, `ar`, `ru`, `it`, `nl`, `sw`, `tl`, `vi`, `hi`, `pl`, `uk` |
| — of which **PD / CC0 / CC BY 4.0** (zero share-alike) | **12** | `es`, `de`, `fr`, `zh-Hans`, `zh-Hant`, `ar`, `ru`, `it`, `nl`, `vi`, `pl`, `uk` (+ `tl` via PD CrossWire `TagAngBiblia` 1905; `pt` via `CC BY 3.0 BR` `porbr2018`) |
| — of which **CC BY-SA 4.0** (share-alike scoped per pack) | **4** | `pt` (`poronbv`), `sw` (`swhonen`), `tl` (`tglulb` USFM), `hi` (`hin2017` / `hincv`) |
| — of which **Deuterocanon (73 books) verified in USFM** | **5** | `es` (`es-torres-amat-1884`, PD+CC0), `de` (`de-allioli-1839`, PD+CC0), `fr` (`francl`, CC BY-SA 4.0), `nl` (`nld1939`, PD), `pl` (`pl-wujek-1911`, PD+CC0) |
| **Flagged upstream gaps / legal caveats (hold or partial)** | **4** | `ko` (eBible `kor` corrupt — missing 111 verses incl. 1 Pet 5 + URAA caveat), `ja` (`jpnm` is draft; `jpn1965` is NT-only; `JapBungo` 1887/1917 is PD SWORD; `JapKougo` 1955 has US URAA caveat), `id` (`ind` TSI is 48-book partial CC BY-SA 4.0; `indayt` rejected NC/ND), `ro` (`ron1924` is Moldovan Cyrillic + EU Cornilescu copyright until 2046; `ronbl` is NT-only PD draft) |

---

## 2. Collision-Free Naming Convention (`<lang>-<edition>`)

Existing English Bibles use bare lowercase codes (`bsb`, `kjv`, `web`, `asv`, `rv`, `dra`, …) with implicit `lang: "en"`.

**All non-English world Bibles MUST use `<lang>-<edition>`** (lowercase BCP-47 tag + short lowercase edition slug, matching `[a-z0-9-]+`):

- **Resource ID:** `bible:<lang>-<edition>` (e.g. `bible:es-rv1909`, `bible:zh-hans-cuv`, `bible:ar-vd`)
- **Verse Hub Scheme ID:** `versification:hub-<lang>-<edition>` (e.g. `versification:hub-ru-synodal`)

Why `<lang>-<edition>` instead of bare slugs (`rv1909`, `ulb`, `nbv`):
1. **Zero collisions with English or sibling languages:** `rv` is already English Revised Version (1885); `ulb` repeats across Swahili, Tagalog, and Portuguese; `nbv`/`ovcb`/`ocv` repeat across Biblica Open editions.
2. **100% compatible with existing validators:** `tools/content-release/content_release.py` and `tools/app-packs/app_packs.py` (`app-pack:bible.<id>`) already permit hyphens in resource and scheme IDs (precedent: `hebrew-mt`, `swete-og`, `books-index`).
3. **Self-grouping in manifests and exports:** Every language sorts together cleanly without extra lookup tables.

---

## 3. Verified Priority Tier 1 Catalog (All 20 Languages)

> **Poetry column key:** `multi (q1+q2)` = genuine multi-line poetic cola splits preserved directly from upstream USFM; `flat-q1` = upstream puts `\q1` on poetic verses with zero `\q2` splits; `none` = prose paragraphs only (no `\q*` tags).
>
> **Share-alike flag:** Editions marked **`CC BY-SA 4.0 ⚠️`** carry share-alike obligations and MUST remain isolated in their own `bible:<id>` resource and standalone `app-pack:bible.<id>` on-demand pack (never merged into `app-pack:bundle` or `app-pack:search`).

### 3.1 Master Matrix (Primary + Key Deuterocanon / Modern Secondaries)

| Lang | Proposed ID | Dir / Script | Native Title (Abbr) | Year | License | Upstream ID & Format | Books (Ch / Verses) | Vrs | Upstream Poetry | Zip Bytes | SHA-256 (verified local cache) |
|---|---|---|---|---|---|---|---|---|---|---:|---|
| `es` | `es-rv1909` | `ltr` / `Latn` | Santa Biblia — Reina-Valera 1909 (`RVR1909`) | 1909 | **PD** | eBible `spaRV1909` (USFM) | 66 (1,189 / 31,102) | `eng` | `none` | 2,384,901 | `56937c2be9ad278aed91370d6a15a98fe976f275d0cbaa6e26910291d949c7a5` |
| `es` | `es-pddpt` *(modern)* | `ltr` / `Latn` | Palabra de Dios para ti (`PDDPT`) | 2020 | **CC BY 4.0** | eBible `spapddpt` (USFM) | 66 (1,189 / 31,081 + 3 br.) | `eng` | `flat-q1` (10,197) | 2,471,068 | `e0d556bb087b16b039a7b7bded086ec3ab95a7bff5eb18b89751f2e8f8785e1b` |
| `es` | `es-torres1884` *(DC)* | `ltr` / `Latn` | La Sagrada Biblia — Torres Amat (`TA1884`) | 1884 | **PD + CC0** | Emendatio `es-torres-amat-1884` (USFM) | **73** (1,334 / 35,807) | `vul` | `none` | 1,876,918 | `28413518af5cf19dd60d823b8007bdb40cc84f6a08c0d6838b3d2bb9cf3e7f4d` |
| `de` | `de-luther1912` | `ltr` / `Latn` | Lutherbibel 1912 (`LUT1912`) | 1912 | **PD** | eBible `deu1912` (USFM) | 66 (1,189 / 31,102) | `eng` | `flat-q1` (2,461) | 2,499,701 | `76fb83f108dd9029e2ec63c582b5a7e2acc46736d7b1659f802dff27f5563af7` |
| `de` | `de-schlachter1951` *(modern)* | `ltr` / `Latn` | Die Schlachter-Bibel 1951 (`SCH1951`) | 1951 | **CC BY 4.0** | eBible `deu1951` (USFM) | 66 (1,189 / 31,102) | `eng` | `none` | 1,541,349 | `c61ecc937a33fb8d9946ba49169bcb6648d4774a4b8a639ba1daac86c7614076` |
| `de` | `de-allioli1839` *(DC)* | `ltr` / `Latn` | Die Heilige Schrift — Allioli (`ALL1839`) | 1839 | **PD + CC0** | Emendatio `de-allioli-1839` (USFM) | **73** (1,334 / 35,807) | `vul` | `none` | 1,714,168 | `d47502977446c9ac230b6b8fb57754da23e64910bc458fc7011a1a054046781d` |
| `fr` | `fr-lsg1910` | `ltr` / `Latn` | Louis Segond 1910 (`LSG`) | 1910 | **PD** | eBible `fraLSG` (USFM) | 66 (1,189 / 31,170) | `segond` | `flat-q1` (23,917) | 3,474,538 | `64c4fe2a84d92f958deb0d1add4247d126a21c8a51e5b3058338f661a42d4900` |
| `fr` | `fr-ncl` *(DC)* | `ltr` / `Latn` | Sainte Bible néo-Crampon Libre (`NCL`) | 2022 | **CC BY-SA 4.0 ⚠️** | eBible `francl` (USFM) | **73** (1,334 / 35,530) | `org` | `multi` (q1=1583, q2=943) | 3,738,195 | `bb0a849f3db97352d990462ab0984162d0f5b790f2dd5250eb444b233d476d49` |
| `pt` | `pt-onbv` | `ltr` / `Latn` | Biblica® Open Nova Bíblia Viva (`ONBV`) | 2007/2010 | **CC BY-SA 4.0 ⚠️** | eBible `poronbv` (USFM) | 66 (1,189 / 31,105) | `eng` | `multi` (q1=779, q2=2626) | 1,717,114 | `7737bf255a0c79d0d802e28d032672e81d275fbddae23da054341ed5e153b79c` |
| `pt` | `pt-blivre` *(alt, CC BY 3.0 BR)* | `ltr` / `Latn` | Bíblia Livre (`BLIVRE`) | 2018 | **CC BY 3.0 BR** *(note 3.0)* | eBible `porbr2018` (USFM) | 66 (1,189 / 31,101) | `eng` | `none` | 1,474,572 | `a87ca5b14a9105aea73d734ea28d9ad7c5e6b1cf6e81809e29798bc470e68c17` |
| `zh-Hans` | `zh-hans-cuv` | `ltr` / `Hans` | 新标点和合本 (`CUVS`) | 1919 | **PD** | eBible `cmn-cu89s` (USFM) | 66 (1,189 / 31,021 + 70 br.) | `eng` | `flat-q1` (20,578) | 1,401,616 | `28a26d8503e9622d96260557eb77e4751de57f542098e4c2df0b20e5a96fd92f` |
| `zh-Hans` | `zh-hans-ccb` *(modern)* | `ltr` / `Hans` | Biblica® 圣经当代译本开放资源 (`CCBS`) | 2022 | **CC BY-SA 4.0 ⚠️** | eBible `cmncbs` (USFM) | 66 (1,189 / 30,961 + 134 br.) | `eng` | `multi` (q1=19341, q2=956) | 1,422,085 | `f292997ee3e9d7a048f9543333378120d2a51c5e9206f28bc9744761edfbdeff` |
| `zh-Hant` | `zh-hant-cuv` | `ltr` / `Hant` | 新標點和合本 (`CUVT`) | 1919 | **PD** | eBible `cmn-cu89t` (USFM) | 66 (1,189 / 31,021 + 70 br.) | `eng` | `flat-q1` (20,579) | 1,404,280 | `ccf6cc2c33dffb51bb524a0ef26b9d1c57ed7cdca522ef2994a11cfc7888e045` |
| `zh-Hant` | `zh-hant-ccb` *(modern)* | `ltr` / `Hant` | Biblica® 聖經，當代譯本開放資源 (`CCBT`) | 2023 | **CC BY-SA 4.0 ⚠️** | eBible `cmncbt` (USFM) | 66 (1,189 / 30,961 + 134 br.) | `eng` | `multi` (q1=19341, q2=956) | 1,425,515 | `ee47cbc807f56db3e3fbe7aa21f8df9fbcee966f33d1c3fe9ca09f184b12fe12` |
| `ko` | **HOLD** *(see §3.2)* | `ltr` / `Hang` | 한국어 성경 (`kor` — **BLOCKED**) | 1910/1961 | **AUDIT FAIL** *(corrupt + URAA)* | eBible `kor` (USFM) | 66 (1,188! / 30,991 — missing 1 Pet 5) | `eng` | `none` | 1,416,322 | `287f2192323d34d65e2713a3adb24c4ab0f86e9e85430156cf630c5f1a55602e` |
| `ja` | `ja-bungo` *(or hold; §3.2)* | `ltr` / `Jpan` | 文語訳聖書 — 明治元訳・大正改訳 (`BUNGO`) | 1887/1917 | **PD** *(worldwide)* | CrossWire `JapBungo` (SWORD) | 66 (1,189) | `eng` | `none` | *(SWORD)* | *(verify on SWORD import; eBible `jpnm` draft & `jpn1965` NT cached below)* |
| `ar` | `ar-vd` | `rtl` / `Arab` | الكتاب المقدس، فان دايك (`SVD`) | 1865 | **PD** | eBible `arb-vd` (USFM) | 66 (1,189 / 31,104) | `eng` | `none` | 1,744,910 | `fd420ac7b224d42be23997fef298c2193d12788d95d2db7103904184cdda766a` |
| `ar` | `ar-nav` *(modern)* | `rtl` / `Arab` | كتاب الحياة مجاني (`NAV`) | 2012 | **CC BY-SA 4.0 ⚠️** | eBible `arbnav` (USFM) | 66 (1,189 / 31,103) | `eng` | `none` | 1,977,649 | `0fcb07ae4adeeb44925838a0fec22c82dd85b01024feee72164824d680be9490` |
| `ru` | `ru-synodal` | `ltr` / `Cyrl` | Синодальный перевод (`SYNOD`) | 1876 | **PD** | eBible `russyn` (USFM) | 66 (1,189 / 31,169) | `rso` | `flat-q1` (3,444) | 1,639,834 | `9af20fe73fff9370acc8fd03cc0ffa718e1cf107d83fc401d41dcadc6c4e4a88` |
| `it` | `it-riveduta1927` | `ltr` / `Latn` | Riveduta Bibbia 1927 (`RIV1927`) | 1927 | **PD** *(Luzzi d. 1948)* | eBible `ita1927` (USFM) | 66 (1,189 / 31,102) | `eng` | `none` | 1,495,261 | `437eebe0f1b7a1bca857a36df76b8f473f0093a45b6ec42af78a889b202768f5` |
| `it` | `it-diodati1885` *(classic)* | `ltr` / `Latn` | Diodati Bibbia 1885 (`DIOD1885`) | 1641/1885 | **PD** | eBible `ita1885` (USFM) | 66 (1,189 / 31,095) | `eng` | `flat-q1` (11,396) | 1,929,168 | `509c769e98c1de3c963dc84d77643581359d6e1acbccaa926b3c8a2271c61000` |
| `nl` | `nl-sv1917` | `ltr` / `Latn` | De Heilige Schrift 1917 — Statenvertaling (`SV1917`) | 1637/1917 | **PD** | eBible `nld` (USFM) | 66 (1,189 / 31,102) | `eng` | `none` | 1,476,072 | `7c76b55b640789304a7ff0a505236f69e715fa7fca4ebcf8dd237ee6c16cf58c` |
| `nl` | `nl-canisius1939` *(DC)* | `ltr` / `Latn` | Petrus Canisiusvertaling 1939 (`PC1939`) | 1939 | **PD** *(cleared w/ KBS)* | eBible `nld1939` (USFM) | **73** (1,328 / 35,335) | `eng` | `none` | 1,706,264 | `5a811477f5df00f473781b3bcc26c69a9e0842c7350f506b90e8be540db33c1c` |
| `id` | `id-tsi` *(partial 48b; §3.2)* | `ltr` / `Latn` | Alkitab Terjemahan Sederhana Indonesia (`TSI`) | 2021 | **CC BY-SA 4.0 ⚠️** | eBible `ind` (USFM) | **48** (21 OT + 27 NT / 20,650) | `eng` | `multi` (q1=3628, q2=3251, q3=1713) | 1,377,614 | `d1ff802cda2deb3300cb35bce587e03e61a111fe9434b1692520bc4088bbc55e` |
| `sw` | `sw-neno` | `ltr` / `Latn` | Biblica® Toleo Wazi Neno (`NENO`) | 2015 | **CC BY-SA 4.0 ⚠️** | eBible `swhonen` (USFM) | 66 (1,189 / 31,103) | `eng` | `multi` (q1=11407, q2=13016, q3=14) | 1,507,621 | `9ad97f89077ba8a07c94b907c70f2b1980a00a1f43f411752bb57d106c9fc0c6` |
| `sw` | `sw-ulb` *(literal alt)* | `ltr` / `Latn` | Biblia Takatifu — Swahili ULB (`SWHULB`) | 2019 | **CC BY-SA 4.0 ⚠️** | eBible `swhulb` (USFM) | 66 (1,189 / 31,101) | `eng` | `none` | 1,419,713 | `378238d3b8f4f301d14302a31938103efd709cacea746bdd0052f3b84738b370` |
| `tl` | `tl-ulb` | `ltr` / `Latn` | Banal na Bibliya — Tagalog ULB (`TGLULB`) | 2018 | **CC BY-SA 4.0 ⚠️** | eBible `tglulb` (USFM) | 66 (1,189 / 31,103 + 1 br.) | `eng` | `none` | 1,542,961 | `05094b8218a03b5046158f6f5454838a837315400ae6dd340aec0de76c6e18b9` |
| `tl` | `tl-angbiblia1905` *(PD alt)* | `ltr` / `Latn` | Ang Biblia (1905) (`ADB1905`) | 1905 | **PD** *(worldwide)* | CrossWire `TagAngBiblia` / BSS `tagab` | 66 (1,189) | `eng` | `none` | *(SWORD/BSS)* | *(clean zero-SA PD option via existing `bss-json` reader)* |
| `vi` | `vi-cadman1934` | `ltr` / `Latn` | Kinh Thánh (Bản Truyền Thống 1925) (`VI1934`) | 1923/1925 | **PD** *(Cadman d. 1948)* | eBible `vie1934` (USFM) | 66 (1,189 / 31,102) | `eng` | `none` | 1,518,384 | `c4f34e28d0612776a53272f0ef735b9b0d3b7d47f584cfd2fbcb9cdd8386908b` |
| `vi` | `vi-ovcb` *(modern)* | `ltr` / `Latn` | Biblica® Kinh Thánh Hiện Đại (`OVCB`) | 2015 | **CC BY-SA 4.0 ⚠️** | eBible `vieovcb` (USFM) | 66 (1,189 / 31,096) | `eng` | `multi` (q1=10318, q2=12190) | 1,618,093 | `278cc43c4e0c2d610105bf28215ecbb06a1efdb04413279ef03ec9ee590dcdeb` |
| `hi` | `hi-ocv` | `ltr` / `Deva` | Biblica® हिंदी समकालीन संस्करण (`OHCV`) | 2019 | **CC BY-SA 4.0 ⚠️** | eBible `hincv` (USFM) | 66 (1,189 / 31,087 + 16 br.) | `eng` | `multi` (q1=10936, q2=12232, q3=6) | 2,152,150 | `431b58b8a6657f0bd11aeb5a797e175ffcc340b540b3fc401660ec20e4fb86d3` |
| `hi` | `hi-irv` *(formal alt)* | `ltr` / `Deva` | इंडियन रिवाइज्ड वर्जन (IRV) हिंदी (`IRVHI`) | 2019 | **CC BY-SA 4.0 ⚠️** | eBible `hin2017` (USFM) | 66 (1,189 / 31,104) | `eng` | `flat-q1` (q1=12086, q2=13) | 2,243,258 | `7fe5d5b089c42e3f1b1f533a8042a757aed773880f1e3e824fc905f8dd7f1f0a` |
| `pl` | `pl-wujek1911` *(DC)* | `ltr` / `Latn` | Pismo Święte — Biblia Jakuba Wujka (`WUJ1911`) | 1599/1911 | **PD + CC0** | Emendatio `pl-wujek-1911` (USFM) | **73** (1,334 / 35,798) | `vul` | `none` | 1,618,430 | `d58dc2cc7f54641c81388e491a3ee1fba2be9dbeb42e86cb8bfc5518f50ac323` |
| `pl` | `pl-bg1881` *(Protestant)* | `ltr` / `Latn` | Biblia Gdańska (1881) (`BG1881`) | 1632/1881 | **PD** *(worldwide)* | CrossWire `PolGdanska` / BSS `polbg` | 66 (1,189) | `eng` | `none` | *(SWORD/BSS)* | *(clean Protestant PD option via existing `bss-json` reader)* |
| `uk` | `uk-kulish1905` | `ltr` / `Cyrl` | Біблія в пер. П. Куліша та І. Пулюя (`UKR1905`) | 1905 | **PD** *(all translators d. ≤1918)* | eBible `ukr1871` (USFM) | 66 (1,189 / 31,082) | `eng` | `none` | 1,731,389 | `df5f0a70ed9720352b9a36c3c8bb981ebf3298a9e660cb552de4a71800344356` |
| `ro` | **HOLD** *(see §3.2)* | `ltr` / `Latn` | *(No clean Latin full PD/CC-BY Bible yet)* | — | **GAP** | `ron1924` (Cyrillic!) / `ronbl` (NT-only PD) | 66 Cyrillic / 27 Latin NT | `eng` | `multi` | 1,735,347 / 429,242 | `ron1924`: `1cef73a5...80c` · `ronbl`: `385a9503...69a` |

*(Additional cached & verified USFM archives: `deuelo` [Elberfelder 1905, PD, 1,505,239 bytes, `5f856284117dbdb9536376501b617e73c361660b8cdec3e5ab64b6554ac71555`], `jpnm` [Japanese Freedom Bible PD draft, 1,548,767 bytes, `25d099bb16868eebb61eb9a9ab1985cdb7fff9475b89e5b40fdbb807ce5c2fce`], `jpn1965` [Shinkaiyaku 1965 NT-only PD, 436,775 bytes, `04e96cd06ca8a434fed7493f4128d6128bf84f1f18bbd17d51dcac0493228599`].)*

---

### 3.2 Verbatim License Evidence & Forensic Audit Notes (By Language)

#### 1. Spanish (`es`)
- **Primary (`es-rv1909`):** `https://ebible.org/Scriptures/spaRV1909_usfm.zip` — Reina-Valera 1909 (66 books, `eng`, Strong's `\w` tags).
  > Verbatim `copr.htm`: `"The Holy Bible in Spanish, Reina Valera translation of 1909 Public Domain Language: Español (Spanish) Dialect: Castellano 1909 Translation by: Reina y Valera Dominio Público"`
- **Modern Secondary (`es-pddpt`):** `https://ebible.org/Scriptures/spapddpt_usfm.zip` — *Palabra de Dios para ti* (2020, 66 books, `eng`, `\wj` red letter, 2,105 headings, 234 footnotes, Strong's `\w` tags).
  > Verbatim `copr.htm`: `"copyright © 2020 Asociacion Biblica Latinoamericana ... This translation is made available to you under the terms of the Creative Commons Attribution license 4.0. You may share and redistribute this Bible translation or extracts from it in any format..."`
- **Deuterocanon (`es-torres1884`):** `https://emendatio.reverdin.eu/scarica/es-torres-amat-1884.usfm.zip` — Félix Torres Amat 1884 (73 books, `vul`, full Greek Esther in `ESG` & Daniel in `DAG`).
  > Verbatim Emendatio `/en/licenza/`: `"All collations, correction tables, IIIF regions, API structures, and code produced by Emendatio (Reverdin Fides) are dedicated to the public domain under CC0 1.0 Universal."` (Historical 1884 text is Public Domain worldwide.)
- **Also verified on eBible:** `spabes` (PD, simple Spanish 2026), `spavbl` (CC BY-SA 4.0), `spaonbv` (Biblica Open, CC BY-SA 4.0), `spablm`/`spabll` (PD drafts with 15–16 DC books — explicitly marked `"Este es un borrador de traducción"`).
- **Rejected:** `spaLBLA` / `spanblh` (Lockman Foundation, ARR), `sparvg` (`"DERECHOS RESERVADOS ... Completely prohibited to print, or reproduce the text for the purpose of profit"`), `spav1602p` (`"Todos los derechos reservados ... Prohibida su reproducción con fines de lucro"`), `spantbt` (ARR, `Redistributable=False`).

#### 2. German (`de`)
- **Primary (`de-luther1912`):** `https://ebible.org/Scriptures/deu1912_usfm.zip` — Lutherbibel 1912 (66 books, `eng`, Strong's `\w` tags).
  > Verbatim `copr.htm`: `"The Holy Bible in German, Luther 1912 Public Domain Language: Deutsch (German, Standard) Translation by: Martin Luther ... Public Domain"`
- **Modern Secondary (`de-schlachter1951`):** `https://ebible.org/Scriptures/deu1951_usfm.zip` — Schlachter 1951 (66 books, `eng`, clean prose).
  > Verbatim `copr.htm`: `"copyright © 1951 Genfer Bibelgeschellschaft (Geneva Bible Society) ... This translation is made available to you under the terms of the Creative Commons Attribution license 4.0."`
- **Literal PD Secondary (`de-elb1905`):** `https://ebible.org/Scriptures/deuelo_usfm.zip` — Darby Unrevidierte Elberfelder 1905 (66 books, **PD**).
- **Deuterocanon (`de-allioli1839`):** `https://emendatio.reverdin.eu/scarica/de-allioli-1839.usfm.zip` — Allioli 1839 (73 books, `vul`, **PD + CC0 1.0**).
- **Rejected:** `deuelbbk` (`"Creative Commons Attribution-Noncommercial-No Derivatives license 4.0"` — NC + ND!).

#### 3. French (`fr`)
- **Primary (`fr-lsg1910`):** `https://ebible.org/Scriptures/fraLSG_usfm.zip` — Louis Segond 1910 (66 books, `segond` versification with 31,170 verses, `\wj` red letter, `\x` cross-refs, Strong's `\w` tags, 1,476 headings).
  > Verbatim `copr.htm`: `"The Holy Bible in French, Louis Segond version of 1910 Public Domain ... Cette Bible est dans le domaine public. Il n'est pas protégé par copyright. This Bible is in the Public Domain. It is not copyrighted."`
- **Deuterocanon (`fr-ncl`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/francl_usfm.zip` — *Sainte Bible néo-Crampon Libre* (2022, 73 books incl. 7 DC, `org` versification, genuine `q1`+`q2` poetry, 2,516 footnotes, 1,117 headings).
  > Verbatim `copr.htm`: `"copyright © 2022 Fraternité de Tibériade ... This translation is made available to you under the terms of the Creative Commons Attribution Share-Alike license 4.0."`
- **Also verified PD:** `frajnd` (French Darby 1885/2024, PD), `fra_fob` (Ostervald, PD), CrossWire `FreCrampon` (1923, PD, 73 books). Note `frasbl` is a PD draft (`"Il s'agit d'un brouillon de traduction"`).

#### 4. Portuguese (`pt`)
- **Primary (`pt-onbv`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/poronbv_usfm.zip` — *Biblica® Open Nova Bíblia Viva* (2007/2010, 66 books, `eng`, genuine `q1`+`q2` poetry, `\d=116`, 3,737 footnotes).
  > Verbatim `copr.htm`: `"Biblica® Open Nova Bíblia Viva™ Copyright © 2007, 2010 by Biblica, Inc. ... This work is made available under the Creative Commons Attribution-ShareAlike 4.0 International License (CC BY-SA)."`
- **Attribution-Only Secondary (`pt-blivre`, CC BY 3.0 BR):** `https://ebible.org/Scriptures/porbr2018_usfm.zip` — *Bíblia Livre* (2018, Brazilian Portuguese updated from Almeida 1819, 66 books, `eng`, 2,535 footnotes).
  > Verbatim `copr.htm`: `"Copyright © Diego Santos, Mario Sérgio, e Marco Teles, http://sites.google.com/site/biblialivre/ - fevereiro de 2018. Licença Creative Commons Atribuição 3.0 Brasil (http://creativecommons.org/licenses/by/3.0/br/)."`
  - *Note:* `CC BY 3.0 BR` is permissive attribution-only (no NC, no ND, no SA), flagged only because it is v3.0 BR rather than v4.0. If Wave 1 requires strict 4.0 tags only, use `pt-onbv` (`CC BY-SA 4.0`); if 3.0 BY is accepted, `pt-blivre` avoids share-alike completely.
- **Rejected / Caution:** CrossWire `PorAlmeida1911` (`DistributionLicense=GPL` — reject GPL!), `porbrntbt` (`Redistributable=False`), `por-WBTC` (NT-only, ARR), `porbrbsl` (PD with 15 DC, but explicit draft `"Este é um rascunho de tradução"`), BibleSuperSearch `almeida_ra` (modern ARA revisions are copyrighted by SBB despite BSS's PD tag — avoid).

#### 5 & 6. Chinese Simplified (`zh-Hans`) & Chinese Traditional (`zh-Hant`)
- **Primary Simplified (`zh-hans-cuv`):** `https://ebible.org/Scriptures/cmn-cu89s_usfm.zip` — *新标点和合本* (Chinese Union Version 1919, Simplified, Shen `　神` edition, 66 books, 1,189 chapters, 31,021 verses + 70 bridges, `eng`, 1,013 footnotes, `\d=116`).
  > Verbatim `copr.htm`: `"新标点和合本 Chinese Union Version (simplified) Public Domain Language: 中国语文 (Chinese) Dialect: Mandarin, simplified script ... Public Domain"`
- **Primary Traditional (`zh-hant-cuv`):** `https://ebible.org/Scriptures/cmn-cu89t_usfm.zip` — *新標點和合本* (Chinese Union Version 1919, Traditional, Shangdi `上帝` edition, 66 books, 1,189 chapters, 31,021 verses + 70 bridges, `eng`, 1,013 footnotes, `\d=116`).
  > Verbatim `copr.htm`: `"新標點和合本 Chinese Union Version (traditional) Public Domain Language: 中國語文 (Chinese) Dialect: Mandarin, traditional script ... Public Domain"`
- **Modern Secondaries (`zh-hans-ccb` / `zh-hant-ccb`, CC BY-SA 4.0 ⚠️):** `cmncbs` (2022) & `cmncbt` (2023) — *Biblica® Open Chinese Contemporary Bible*, both carrying genuine multi-line poetry (`q1=19,341, q2=956`) and full 66-book 1-char `\toc3` abbreviations.
  > Verbatim `copr.htm`: `"本《圣经/新约/音频》或“作品”是按照知识共享协议-同样分享4.0国际许可证（CC BY-SA）提供的。"`
- **Rejected / Caution:** `cmn-ncvs` / `cmn-ncvt` (WWBS, ARR), `cmn2006` (WBTC, ARR), `cmnswcb` (PD draft `"为译本草稿"`), CrossWire `ChiSB` (Studium Biblicum 1968 — not PD in US/HK despite CrossWire's tag).

#### 7. Korean (`ko`) — **FLAGGED / HOLD FOR CLEAN SOURCE**
- **Forensic Audit Finding on eBible `kor` (`https://ebible.org/Scriptures/kor_usfm.zip`):**
  > Verbatim `copr.htm`: `"한국어 성경 The Holy Bible in Korean, 1910 translation Public Domain Language: 한국인 (Korean) Contributor: 레널즈, 이승두, 김정삼 ... Public Domain"`
  - **Two blocking defects discovered upon inspecting the USFM bytes:**
    1. **Corrupt / incomplete text:** Only **1,188 chapters** and **30,991 verses** (zero bridges) — **missing 111 verses across 19 books**, including **all of 1 Peter chapter 5** (14 verses) plus truncated chapters in 1 Peter 2–4, Colossians (86/95), Psalms (2,429/2,461), and Genesis (1,520/1,533).
    2. **Orthography / URAA provenance mismatch:** Although labeled "1910 translation" (`구역성경`), `Gen 1:1` (`태초에 하나님이 천지를 창조하시니라`) and `John 3:16` (`하나님이 세상을 이처럼 사랑하사 독생자를 주셨으니 이는 저를 믿는 자마다 멸망치 않고 영생을 얻게 하려 하심이니라`) use the modernized spelling of the **1952/1961 *개역한글판* (Korean Revised Version / KRV)**, NOT 1910/1911 archaic Hangul orthography.
- **Why CrossWire `KorRV` (1952/1961 KRV) is also held:** While KRV entered the Public Domain in South Korea on December 31, 2011 (50-year corporate term), it was still under Korean copyright on January 1, 1996, triggering **US URAA copyright restoration (17 U.S.C. § 104A)** for 95 years from publication (through **2056** in the US). CrossWire `KorHKJV` is non-commercial only (**REJECTED**).
- **Recommendation:** **Hold Korean full-Bible ingestion for Wave 2** until either (a) an authentic, complete pre-1928 Korean *구역성경* (1911) scan/transcription is verified, or (b) legal review clears KRV 1961 / an explicit CC BY or CC BY-SA full Korean translation becomes available. *(Localized Korean book names in `book-names-i18n.json` are clean factual proper nouns and ready for iOS UI.)*

#### 8. Japanese (`ja`) — **FLAGGED / CLASSICAL PD OR HOLD MODERN**
- **eBible `jpnm` (Japanese Freedom Bible):** `https://ebible.org/Scriptures/jpnm_usfm.zip` — 66 books, 1,189 chapters, 31,103 verses, `eng`, rich multi-line poetry (`q1=8,683, q2=11,307`), `\wj=4,580`, `fn=1,202`.
  > Verbatim `copr.htm`: `"この聖書翻訳には著作権が設定されていません。この聖書翻訳の公式な配布元は eBible.org です。これは翻訳の草案です。 ... Public Domain"`
  - **Caveat:** Explicitly self-described as a **draft translation** (`これは翻訳の草案です`) derived from open English/original bases — should NOT ship as our flagship Japanese Bible without native scholarly review.
- **eBible `jpn1965` (*新改訳新約聖書 1965*):** `https://ebible.org/Scriptures/jpn1965_usfm.zip` — **PD** (explicit abandonment of copyright documented), but **NT-only** (27 books, 7,939 verses).
- **CrossWire `JapBungo` (*文語訳聖書* — Meiji OT 1887 + Taisho NT 1917):** **Public Domain worldwide** (66 books, `eng`, classical literary Japanese; SWORD module). Cleanest legal full Japanese Bible today if we add a SWORD reader or convert to USFM.
- **Why CrossWire `JapKougo` (*口語訳聖書*, 1954/1955) is held:** Entered Public Domain in Japan on January 1, 2006 (50-year corporate term), but was under Japanese copyright on January 1, 1996 — triggering **US URAA copyright restoration through 2049–2050**. CrossWire `JapLifeline` is non-commercial only (**REJECTED**).
- **Recommendation:** Either import `ja-bungo` (1887/1917 classical Japanese, PD worldwide) + `ja-shinkai1965` (NT-only modern PD), or hold full modern Japanese until a verified non-draft CC BY / CC BY-SA modern full Bible is available.

#### 9. Arabic (`ar`) — **RTL (`dir: "rtl"`)**
- **Primary (`ar-vd`):** `https://ebible.org/Scriptures/arb-vd_usfm.zip` — Smith–Van Dyck 1865 (66 books, 1,189 chapters, 31,104 verses, `eng`, fully vocalized with tashkeel, `\d=120`, 1,998 headings).
  > Verbatim `copr.htm`: `"الكتاب المقدس باللغة العربية، فان دايك Arabic Van Dyck translation of the Holy Bible Public Domain Language: العربية (Arabic) Dialect: standard Translation by: Syrian Mission Contributor: American Bible Society ... Public Domain"`
- **Modern Secondary (`ar-nav`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/arbnav_usfm.zip` — *Biblica® Open New Arabic Version / Ketab El Hayat* (2012, 66 books, `eng`).
  > Verbatim `copr.htm`: `"Biblica® Open New Arabic Version ... أتيح هذا العمل بموجب ترخيص دولي (CC BY-SA) ... http://creativecommons.org/licenses/by-sa/4.0"`
- **Rejected:** `arbwbtc` (WBTC, ARR, `Redistributable=False`), CrossWire `AraSVD` (tagged non-commercial SWORD-only; use eBible `arb-vd` PD instead).

#### 10. Russian (`ru`)
- **Primary (`ru-synodal`):** `https://ebible.org/Scriptures/russyn_usfm.zip` — *Синодальный перевод* (Russian Synodal Translation 1876, 66 books, 1,189 chapters, 31,169 verses, **`rso`** versification: LXX/Vulgate Psalm numbering with Hebrew superscriptions as v.1, while Joel=3 & Malachi=4).
  > Verbatim `copr.htm`: `"Синодальный перевод Synodal Translation of the Holy Bible in Russian Public Domain Language: русский (Russian) ... Public Domain"`
- **Orthodox Deuterocanon Note:** CrossWire `RusSynodal` (**PD**) carries the full 77-book Russian Orthodox Synodal canon (with 11 Deuterocanonical books) for a future Wave 2 Orthodox upgrade.
- **Note / Rejected:** `rusfb` is a PD draft (`"Это черновой вариант перевода"`); CrossWire `RusCARS*`, `RusSynodalLIO`, `RusVZh` are copyrighted (**REJECTED**).

#### 11. Italian (`it`)
- **Primary (`it-riveduta1927`):** `https://ebible.org/Scriptures/ita1927_usfm.zip` — *La Sacra Bibbia Riveduta* (Giovanni Luzzi, 1927, 66 books, `eng`, clean modern-readable Italian). Luzzi died in 1948 (EU life+70 expired 2019) and 1927 + 95 expired in the US in 2023 → **Public Domain worldwide**.
  > Verbatim `copr.htm`: `"Riveduta Bibbia 1927 The Holy Bible in Italian, Riveduta 1927 Public Domain Language: lingua italiana (Italian) Contributor: Bible Society in Italy ... Public Domain"`
- **Classic Secondary (`it-diodati1885`):** `https://ebible.org/Scriptures/ita1885_usfm.zip` — Giovanni Diodati 1641/1885 (66 books, `eng`, **PD**, 1,678 headings, `\d=116`).

#### 12. Dutch (`nl`)
- **Primary (`nl-sv1917`):** `https://ebible.org/Scriptures/nld_usfm.zip` — *De Heilige Schrift 1917* (Statenvertaling in 1917 spelling, 66 books, 31,102 verses, `eng`, **PD worldwide**).
  > Verbatim `copr.htm`: `"De Heilige Schrift 1917 The Holy Bible in Dutch, 1917 Public Domain Language: Nederlands (Dutch) ... Public Domain"`
- **Catholic Deuterocanon (`nl-canisius1939`):** `https://ebible.org/Scriptures/nld1939_usfm.zip` — *Petrus Canisiusvertaling 1939* (73 books incl. 7 DC + full Greek Daniel in `DAG`, 1,328 chapters, 35,335 verses, `eng`, **PD** — explicitly cleared with publisher Het Spectrum, KVO, and KBS).
  > Verbatim `copr.htm`: `"Concerning the copyright contacts have been made with the original publisher (1), the Katholieke Vereniging voor Oecumene (2) and the Katholieke Bijbelstichting (3) and no objections have been found against this publication. Taking into account the legal terms, this edition can be considered to be in the public domain."`
- **Rejected:** `nldnbg` (GNU Free Documentation License 1.3 — not in allowed license list), `nldgbv` (NT-only, ARR).

#### 13. Indonesian (`id`) — **FLAGGED / PARTIAL CC BY-SA 4.0 OR HOLD**
- **Cleanest Open USFM (`id-tsi`, CC BY-SA 4.0 ⚠️, PARTIAL 48 books):** `https://ebible.org/Scriptures/ind_usfm.zip` — *Alkitab Terjemahan Sederhana Indonesia, Edisi Ketiga* (2021, Albata & Pioneer Bible Translators; 21 OT + 27 NT = **48 books**, 20,650 verses; rich `q1`/`q2`/`q3` poetry, 1,276 footnotes). Missing 18 OT books (`1Chr`, `2Chr`, `Job`, `Ps`, `Song`, `Jer`, `Lam`, `Ezek`, `Dan`, `Hos`, `Joel`, `Amos`, `Obad`, `Mic`, `Nah`, `Hab`, `Zeph`, `Hag`).
  > Verbatim `copr.htm`: `"© 2021 oleh Yayasan Alkitab Bahasa Kita (Albata) dan Pioneer Bible Translators International This translation is made available to you under the terms of the Creative Commons Attribution Share-Alike license 4.0."`
- **Strictly Rejected Popular Editions:**
  - `indayt` (*Alkitab Yang Terbuka*, YLSA): **REJECTED** — `copr.htm` imposes BOTH `"Creative Commons(CC) type is Credit(BY), Non-Commercial(NC), Shareable(SA)"` AND `"Creative Commons Attribution-No Derivatives license 4.0 ... You do not use this work for commercial purposes"`.
  - `indo_tb` (*Terjemahan Baru*, LAI 1974/1994): **REJECTED** — Copyrighted by Lembaga Alkitab Indonesia (`"Not to be sold for profit"`).
  - `indags` (*Alkitab Gratis untuk Semua*) & BTT `id_ulb`: NT-only (27 books, CC BY-SA 4.0).
- **Historical Caveat (`indo_tm`, *Terjemahan Lama* 1958):** Composite of Klinkert's 1879 OT (PD worldwide) + Werner Bode's 1938 NT (Bode d. 1942 → PD in Indonesia/EU, but 1938 + 95 = **2033 US URAA caveat**).
- **Recommendation:** Either ship `id-tsi` (CC BY-SA 4.0 ⚠️) with `books.partial: true` + `books.gap` (using the exact partial-Bible UI pattern already proven by `tyn`, `mur`, `eth` in `translations.json`) and auto-complete as Albata publishes remaining OT books, OR hold Indonesian until a full 66-book PD/CC-BY-SA USFM exists.

#### 14. Swahili (`sw`)
- **Primary (`sw-neno`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/swhonen_usfm.zip` — *Biblica® Toleo Wazi Neno: Bibilia Takatifu* (2015, 66 books, 31,103 verses, `eng`, exemplary USFM with `q1=11,407`, `q2=13,016`, `q3=14`, `\d=116`, `\wj=4,458`, `fn=936`, `s=2,314`).
  > Verbatim `copr.htm`: `"The Holy Bible in Swahili, Open Kiswahili Contemporary Version (Neno) 2015 ... copyright © 1984, 1989, 2009, 2015 Biblica, Inc. ... This translation is made available to you under the terms of the Creative Commons Attribution Share-Alike license 4.0."`
- **Literal Secondary (`sw-ulb`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/swhulb_usfm.zip` — Door43 Swahili ULB (2019, 66 books, `eng`, prose). Also `swhonmm` (Biblica Open 2024, CC BY-SA 4.0).
- **Gap note:** Standard Swahili Union Version (1952) remains copyrighted by Bible Societies of Kenya/Tanzania; eBible `swh1850` (Krapf, PD) is only 26 NT books.

#### 15. Tagalog (`tl`)
- **Primary USFM (`tl-ulb`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/tglulb_usfm.zip` — *Banal na Bibliya* (Door43 Tagalog Unlocked Literal Bible 2018, 66 books, 31,103 verses, `eng`).
  > Verbatim `copr.htm`: `"Tagalog Unlocked Literal Bible copyright © 2018 Door43 World Missions Community ... This translation is made available to you under the terms of the Creative Commons Attribution Share-Alike license 4.0."`
- **Zero-Share-Alike PD Alternative (`tl-angbiblia1905`):** CrossWire `TagAngBiblia` / BibleSuperSearch `tagab` — *Ang Biblia* (Philippine Bible Society **1905**, 66 books, `eng`, **Public Domain worldwide**). Can be ingested natively today via `build_translations.py`'s existing `bss-json` reader if Wave 1 prefers PD over CC BY-SA 4.0.

#### 16. Vietnamese (`vi`)
- **Primary (`vi-cadman1934`):** `https://ebible.org/Scriptures/vie1934_usfm.zip` — *Kinh Thánh* (William Cadman, NT 1923 / OT 1925, 66 books, 31,102 verses, `eng`, **Public Domain worldwide** — Cadman died 1948).
  > Verbatim `copr.htm`: `"Translation by: William Cadman (1883-1948) ... NT first published 1923, OT first published 1925. The New Testament permanently and irrevocably entered the Public Domain on January 1, 2019 due to copyright expiration. The Old Testament entered the Public Domain on January 1, 2021."`
- **Modern Secondary (`vi-ovcb`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/vieovcb_usfm.zip` — *Biblica® Open Vietnamese Contemporary Bible* (2015, 66 books, `eng`, rich `q1=10,318, q2=12,190` poetry).
- **Rejected:** `vie2011` (WBTC, ARR), CrossWire `VieLCCMN` & `VietNVB` (copyrighted, CrossWire-only permission).

#### 17. Hindi (`hi`)
- **Primary (`hi-ocv`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/hincv_usfm.zip` — *Biblica® Open Hindi Contemporary Version* (2019, 66 books, 31,087 verses + 16 bridges, `eng`, Devanagari script, exemplary `q1=10,936, q2=12,232, q3=6` poetry, `\d=118`, `fn=911`, `s=1,936`).
  > Verbatim `copr.htm`: `"Biblica® Open Hindi Contemporary Version™ Copyright © 1978, 2009, 2016, 2019 by Biblica, Inc. ... This work is made available under the Creative Commons Attribution-ShareAlike 4.0 International License (CC BY-SA)."`
- **Formal/Literal Secondary (`hi-irv`, CC BY-SA 4.0 ⚠️):** `https://ebible.org/Scriptures/hin2017_usfm.zip` — *Indian Revised Version (IRV) Hindi 2019* (Bridge Connectivity Solutions, 66 books, 31,104 verses, `eng`, `\wj=4,564`). *Note:* `hin2017` embeds inline cross-references in `\bdit (...)` inside verse text (e.g. Gen 1:1 `\bdit (इब्रा. 1:10, ...)`), requiring a parser strip rule if ingested; `hi-ocv` is cleaner out of the box, while `hin2017` provides the standard Hindi book names (`मत्ती`) used in `book-names-i18n.json`.
- **Rejected:** `hin2010` (WBTC, ARR, `Redistributable=False`).

#### 18. Polish (`pl`)
- **Why eBible is REJECTED for Polish:** eBible's only full Polish Bible, `polubg` (*Uwspółcześniona Biblia Gdańska* 2018), carries **`Creative Commons Attribution-No Derivatives license 4.0`** (`CC BY-ND 4.0` — **STRICTLY REJECTED**). `polsz` is NT-only (CC BY-SA 4.0). BibleSuperSearch `pol_nbg` (2012) also carries a no-modifications clause (`"bez zadnych dodatków w tekscie"`) — **REJECTED**.
- **Primary USFM + Deuterocanon (`pl-wujek1911`):** `https://emendatio.reverdin.eu/scarica/pl-wujek-1911.usfm.zip` — *Pismo Święte Starego i Nowego Testamentu* (Jakub Wujek 1599; 1911 reprint of 1873–74 Warsaw ed.; 73 books incl. 7 DC + `ESG`/`DAG`, 35,798 verses, `vul`, **PD + CC0 1.0 Universal**).
  > Verbatim Emendatio `/en/licenza/`: `"All collations, correction tables, IIIF regions, API structures, and code produced by Emendatio (Reverdin Fides) are dedicated to the public domain under CC0 1.0 Universal."`
- **Primary Protestant PD (`pl-bg1881`):** CrossWire `PolGdanska` / BibleSuperSearch `polbg` — *Biblia Gdańska* (**1881**, 66 books, `eng`, **Public Domain worldwide**). Ingestable immediately via `build_translations.py`'s existing `bss-json` reader.

#### 19. Ukrainian (`uk`)
- **Primary (`uk-kulish1905`):** `https://ebible.org/Scriptures/ukr1871_usfm.zip` — *Біблія в пер. П. Куліша, І. Нечуй-Левицького та І. Пулюя* (1903/1905, 66 books, 31,082 verses, `eng`, `\wj=4,158`, `fn=204`). All three translators died by 1918 → **Public Domain worldwide**. *(Note: retains historical 1905 Galician orthography such as `сьвіт`; `ukrfb` is a PD modernization draft.)*
  > Verbatim `copr.htm`: `"The Holy Bible in Ukrainian, translated by P. Kulish and I. Pulyu in 1905 Public Domain Language: Українська (Ukrainian) Translation by: Panteleimon Kulish Contributor: Ivan Semenovych Nechui-Levytsky, Ivan Pavlovych Puluj ... Public Domain"`
- **Rejected / Caution:**
  - `ukr1996` (Bob Jones University): **REJECTED** — `"Use of the work for profit making purposes is expressly forbidden ... provided that the work is in no way modified and provided that those who use it hold strongly to the doctrines..."`
  - CrossWire `UkrOgienko` (Ivan Ohienko, d. 1972): **HELD** — although CrossWire tags it PD, Ohienko died in 1972, so Ukraine/EU life+70 lasts through **2042** (and 1962 publication carries US URAA risk).
  - `ukronpu`: NT + Psalms only (CC BY-SA 4.0).

#### 20. Romanian (`ro`) — **FLAGGED / LICENSING & SCRIPT GAP**
- **Why Romanian has NO clean Latin-script full Bible on eBible or CrossWire today:**
  - `ron1924` (eBible, Dumitru Cornilescu 1924): Written in **Moldovan Cyrillic script** (`Ла ынчепут, Думнезеу а фэкут черуриле ши пэмынтул.`), missing 1 chapter (1,188/1,189). Furthermore, Dumitru Cornilescu lived **1891–1975**: while his 1924 edition entered the US Public Domain after 95 years, **Romania/EU life+70 copyright lasts through December 31, 2045**.
  - CrossWire `RomCor`: **REJECTED** (`DistributionLicense=Copyrighted. Distribution permitted to CrossWire Bible Society`, BFBS copyright).
  - `ronbtf` (eBible, *Biblia Traducerea Fidela* 2015): **REJECTED** (`Copyright © 2015 Brian James Nibbe, Sr. ... Used by permission`, `Redistributable=False`).
  - `ronbl` (eBible, *Biblia Liberă*): **PD** in modern Latin script, but **NT-only draft** (27 books, 7,958 verses, `"Aceasta este o schiță de traducere"`).
- **Recommendation:** **Hold Romanian full-Bible ingestion for Wave 2** until either (a) a pre-1915 Latin-script PD Romanian edition (*Biblia 1914 Sinodală* or *Nitzulescu 1897–1914*) is digitized into clean USFM, or (b) `ronbl` completes its Old Testament and leaves draft status.

---

### 3.3 Summary of Rejected / Held Popular Editions

| Edition | Lang | Source | Reason for Rejection / Hold |
|---|---|---|---|
| `indayt` (AYT) | `id` | eBible | **REJECT** — `CC BY-NC-SA` + `CC BY-ND` (non-commercial & no-derivs) |
| `indo_tb` (Terjemahan Baru) | `id` | BSS / LAI | **REJECT** — Copyrighted by LAI (non-profit only) |
| `polubg` (Updated Gdańsk) | `pl` | eBible | **REJECT** — `CC BY-ND 4.0` (no-derivs) |
| `pol_nbg` (Nowa Biblia Gdańska) | `pl` | BSS | **REJECT** — No-modifications restriction |
| `deuelbbk` (Elberfelder BK) | `de` | eBible | **REJECT** — `CC BY-NC-ND 4.0` |
| `nldnbg` (NBG 1951) | `nl` | eBible | **REJECT** — GNU FDL 1.3 (not in allowed license list) |
| `ukr1996` (BJU Ukrainian) | `uk` | eBible | **REJECT** — Non-commercial + no-derivs + doctrinal test |
| `sparvg`, `spav1602p`, `spaLBLA` | `es` | eBible | **REJECT** — All Rights Reserved / non-commercial / no-derivs |
| `ronbtf` (Fidela), `RomCor` | `ro` | eBible / CrossWire | **REJECT** — All Rights Reserved / CrossWire-only permission |
| `PorAlmeida1911` | `pt` | CrossWire | **REJECT** — `GPL` (copyleft software license, outside allowed list) |
| `cmn-ncvs/t`, `hin2010`, `vie2011`, `arbwbtc` | `zh/hi/vi/ar` | eBible | **REJECT** — All Rights Reserved (`Redistributable=False`) |
| `kor` (eBible) / `KorRV` (1961) | `ko` | eBible / CrossWire | **HOLD** — eBible `kor` missing 111 verses (incl. 1 Pet 5) + KRV 1961 US URAA risk (2056) |
| `JapKougo` (1955) | `ja` | CrossWire | **HOLD** — PD in Japan (2006) but US URAA restoration risk through 2050 |
| `UkrOgienko` (1962) | `uk` | CrossWire | **HOLD** — Ohienko d. 1972 → Ukraine/EU copyright through 2042 |
| `ron1924` (Cornilescu 1924) | `ro` | eBible | **HOLD** — Moldovan Cyrillic script + Cornilescu d. 1975 (EU copyright through 2045) |
| `indo_tm` (Terjemahan Lama 1958) | `id` | BSS | **HOLD** — Klinkert 1879 OT is PD, but Bode 1938 NT carries US URAA risk through 2033 |

---

## 4. Localized Book Names Metadata (`book-names-i18n.json`)

- **Data artifact:** `data/scripture/book-names-i18n.json` (187 KB, UTF-8 NFC, format `andcross-book-names-i18n/1`)
- **Extractor:** `pipelines/i18n/extract_book_names.py` (Python 3.9+ stdlib only, deterministic, `--check` drift guard)
- **Offline unit test:** `pipelines/i18n/test_book_names.py` (`python3 -I -m unittest discover -s pipelines/i18n -p 'test_*.py' -v`, 11 tests, ~0.02 s, zero network/zip dependency)

### Schema & Pipeline Consumption Contract

```json
{
  "format": "andcross-book-names-i18n/1",
  "canonicalBooks": ["Gen", "Exod", "...", "Rev"],
  "deuterocanonicalBooks": ["Tob", "Jdt", "AddEsth", "EsthGr", "Wis", "Sir", "Bar", "..."],
  "languages": {
    "ar": {
      "nativeName": "العربية",
      "englishName": "Arabic",
      "dir": "rtl",
      "script": "Arab",
      "sources": [
        { "id": "arb-vd", "license": "pd", "role": "primary", "booksUsed": 66 },
        { "id": "arbnav", "license": "cc-by-sa-4.0", "role": "short+abbr", "booksUsed": 66 }
      ],
      "books": {
        "Gen": { "title": "اَلتَّكْوِينُ", "short": "التكوين", "abbr": "تك" }
      }
    }
  }
}
```

- **Coverage:** All **21 languages** (`en` baseline from BSB/WEB/KJV + all 20 Priority Tier 1 languages) carry **100% of the 66 canonical OSIS books** in exact canonical reading order, plus native deuterocanonical book names for `en` (19 DC), `es` (9), `de` (9), `pl` (9), `nl` (8), and `fr` (7).
- **Extractor safeguards:**
  - Prefers proper-case `\toc1` over ALL-CAPS `\h` (fixing `fraLSG` `GENÈSE` and `ukr1871` `ПЕРВА КНИГА МОЙСЕЯ`).
  - Filters untranslated raw English 3-letter USFM codes from non-English `\toc3` (fixing `nld` `REV`/`JDG` and `tglulb` `psa`/`rev`).
  - Mirrors Catholic Vulgate `ESG`/`DAG` book titles onto canonical `Esth`/`Dan` when separate `EST`/`DAN` files are absent (`pl-wujek-1911`, `es-torres-amat-1884`, `de-allioli-1839`).
  - Uses modern Latin-script Romanian (`ronbl` NT + standard canonical OT) rather than Moldovan Cyrillic, and completes the 18 OT books missing from Indonesian `ind` TSI using factual canonical book names tagged `standard-canonical`.
- **Downstream consumption:** Any web, CLI, or mobile client can consume `data/scripture/book-names-i18n.json` directly for localized book pickers, abbreviations, RTL direction metadata, and cross-reference formatting.

---

## 5. End-to-End Wave 1 Ingestion Architecture

Wave 1 targets the **16 ready Tier 1 languages** (recommended initial batch: **16 primary full Bibles + 5 Deuterocanon editions = 21 Bibles**, or 16 primaries first) with clean metadata separation and native typography preservation.

### 5.1 Source Manifest Schema

Add four optional metadata fields (defaulting to English LTR for all 38 existing entries so zero existing records break):

```json
{
  "id": "ar-vd",
  "lang": "ar",
  "dir": "rtl",
  "script": "Arab",
  "nativeTitle": "الكتاب المقدس باللغة العربية، فان دايك",
  "abbreviation": "SVD",
  "name": "Arabic Smith–Van Dyck Bible",
  "versification": "eng"
}
```

- `lang`: canonical BCP-47 tag (`es`, `de`, `fr`, `pt`, `zh-Hans`, `zh-Hant`, `ar`, `ru`, `it`, `nl`, `id`, `sw`, `tl`, `vi`, `hi`, `pl`, `uk`, `ro`). Defaults to `"en"` when omitted.
- `dir`: `"ltr"` or `"rtl"`. Drives right-to-left layout direction for Arabic and other RTL scripts.
- `script`: ISO 15924 code (`Latn`, `Hans`, `Hant`, `Hang`, `Jpan`, `Arab`, `Cyrl`, `Deva`). Drives typography selection and poetry-projection gating.
- `nativeTitle`: Native-script display name shown in the language-grouped Bible picker alongside `name`.
- Fetch scripts should pass a clear `User-Agent` header to `ebible.org` and cache USFM zips under `$OPEN_LIBRARY_WORLD_BIBLES_DIR` (outside git, never committed).

### 5.2 USFM Parsing & Poetry Projection (`build_corpus.py`, `build_translations.py`, `tools/poetry/project_poetry.py`)

Three surgical changes keep every world Bible faithful to its native typography:

1. **Gate English-clause poetry projection by language/script (`build_corpus.py:project_bible_poetry` & `tools/poetry/project_poetry.py`):**
   - `project_poetry.py` relies on English punctuation (`STRONG_PUNCT_RE`), English clause conjunctions (`COMMA_CLAUSE_WORDS`, `BARE_CLAUSE_WORDS`), and English Psalm superscription regexes (`PSALM_TITLE_LEAD_RE`).
   - Running it on `cmn-cu89s` / `cmn-cu89t` (which carry ~20,578 `flat-q1` markers!) or Arabic/Hindi/CJK/Cyrillic would trigger `is_flat_upstream_q1()` and split verses at bogus offsets or fail Latin word-boundary matching.
   - **Rule:** Pass `lang` and `script` into `project_bible_poetry()`. When `lang != "en"`:
     - **Preserve all upstream USFM poetic markup (`\q1`, `\q2`, `\q3`, `\b`) 100% untouched** (gives immediate rich multi-line poetry on `sw-neno`, `hi-ocv`, `pt-onbv`, `fr-ncl`, `vi-ovcb`, `zh-hans-ccb`, `zh-hant-ccb`, `id-tsi`).
     - **Skip `project_poetry.project_verse()`** for all non-English editions (especially CJK, Arabic, Devanagari, Cyrillic) in Wave 1; optional Latin-script punctuation-only projection can be evaluated separately in Wave 2 with per-language QA.
2. **Preserve French typographic spacing (`build_corpus.py:tidy_spacing`):**
   - `STRAY_SPACE` (`(?<=[\w’”)]) (?=[,;:!?]|\.(?! \.))`) strips spaces before `; : ! ?`, which is a BSB English cleanup rule but corrupts standard French typography (`fr-lsg1910`, `fr-ncl`). Gate `tidy_spacing` to `lang == "en"` (or `id == "bsb"`).
3. **Catholic Vulgate `ESG`/`DAG` books without separate `EST`/`DAN` (`build_translations.py:read_usfm_zip`):**
   - `es-torres1884`, `de-allioli1839`, and `pl-wujek1911` (all 73-book Emendatio USFM zips) store full 16-chapter Esther under `\id ESG` and full 14-chapter Daniel under `\id DAG`, with no `EST`/`DAN` files (`nl-canisius1939` stores Daniel under `DAG`).
   - `read_usfm_zip()` already maps full-book `ESG` (starting at ch. 1) to `EsthGr` and `DAG` to `DanGr` — verify `build_corpus.py` places `EsthGr`/`DanGr` in the book list cleanly and that `hub_points.py` maps chapters 1–10:3 of `EsthGr` → `Esth` and 10:4–16:24 → `AddEsth` (and `DanGr` → `Dan` + `PrAzar`/`Sus`/`Bel`) via TVTMS (already supported in `hub_points.py:std_book()`!).
   - Also strip `hin2017`'s inline `\bdit (...)` parenthetical cross-references if `hi-irv` is ingested, or prefer `hi-ocv` (`hincv`), which keeps notes cleanly in `\f ... \f*`.

### 5.3 Universal Verse Hub Mapping (`pipelines/crossrefs/versification/`)

Every world Bible maps cleanly onto the neutral `hk` verse-hub key via `TVTMS` and SIL `libpalaso` `.vrs` tables:

| Versification Scheme | Wave 1 World Bibles | Mapping Behavior in `hub_points.py` & TVTMS |
|---|---|---|
| `eng` | `es-rv1909`, `es-pddpt`, `de-luther1912`, `de-schlachter1951`, `pt-onbv`, `pt-blivre`, `zh-hans-cuv`, `zh-hant-cuv`, `ar-vd`, `it-riveduta1927`, `nl-sv1917`, `nl-canisius1939`, `sw-neno`, `tl-ulb`, `vi-cadman1934`, `hi-ocv`, `hi-irv`, `uk-kulish1905` | Near-identity with `versification:hub` (only verse-bridge rows like CUV's 70 bridges & OHCV's 16 bridges emit `merged` rows in `scheme_map`). |
| `vul` | `es-torres1884`, `de-allioli1839`, `pl-wujek1911` | Identical to existing `dra` (`versification:hub-dra`): LXX/Vulgate Psalms 9–147 with titles in v.1, Esther 10:4–16:24 in `ESG`→`AddEsth`, Daniel additions in `DAG`→`PrAzar`/`Sus`/`Bel`. |
| `org` | `fr-ncl` | Identical to existing Hebrew/MT-numbered schemes (`jps`, `hebrew-mt`): Psalm titles as v.1, Joel 4 chapters, Malachi 3 chapters, plus 7 Catholic Deuterocanonical books via TVTMS. |
| `rso` | `ru-synodal` | TVTMS natively includes Russian Synodal (`RSO`) columns (LXX/Vulgate Psalm numbering + titles in v.1, Joel 3 chapters, Malachi 4 chapters, 3 John 15 verses). Add `rus.vrs` (MIT, SIL `libpalaso`) alongside `org/eng/lxx/vul.vrs` in `sources/bibles.json` for `vk` keying, and let `hub_points.py` generate `versification:hub-ru-synodal` from live verse inventory + TVTMS! |
| `segond` | `fr-lsg1910` | TVTMS natively handles Segond numbering (Hebrew Psalm titles as v.1–2, while keeping Joel 3 / Malachi 4). Add `docs/data/versification/hub-exceptions/fr-lsg1910.tsv` only if TVTMS leaves any edge verse undecided. |

Because `hub_points.py:load_schemes()` automatically discovers every live `bible:*` resource in the content release ledger and `resources.json` already routes every `scheme_map`/`scheme_meta` point to `versification:hub-<scheme>` (line 210), **no new routing rules are needed for versification** once the Bibles are live in the ledger!

### 5.4 License Bucket Isolation & FTS5 Typography Notes

1. **Per-license isolation (`LICENSING.md`):**
   - Pure Public Domain / `CC0-1.0` editions belong in `cc0/`.
   - `CC BY 4.0` editions belong in `upstream/cc-by/` with full upstream credit.
   - `CC BY-SA 4.0` editions belong strictly in `upstream/cc-by-sa/` with full upstream copyright & attribution, never mixed into `cc0/` or `upstream/cc-by/`.
2. **FTS5 tokenizer note for CJK (`zh-Hans`, `zh-Hant`, `ja`, `ko`):**
   - SQLite's default `unicode61` FTS5 tokenizer splits on whitespace and does not tokenize unspaced Chinese or Japanese text. For CJK offline full-text indexes, use SQLite's built-in `trigram` FTS5 tokenizer (available since SQLite 3.34).
