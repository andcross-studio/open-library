# Greek and Syriac page OCR

The JSONL files hold the actual source-recognition rows in scan-page order:
the Harris Odes, Jennings’s Syriac lexicon, Aristides, and Bright’s councils.
These are unproofread OCR. The manifest identifies the public-domain editions
and reports pages with detected lines.

[Raw archives and checksums](https://github.com/future-church-company/open-library/releases/tag/historical-greek-syriac-ocr-v1)

## Aristides’ Syriac Apology

The digitized title page identifies the scan as the 1893 second edition edited by J. Rendel Harris and J. Armitage Robinson. The archive listing gives the first edition’s year, 1891. The raw filename and OCR job ID retain that original label so existing archive links resolve.

The Syriac text is bound in right-to-left reading order. [The reading-order JSONL](aristides-apology-syriac-harris-1893.jsonl) follows print pages 1–28, which correspond to PDF pages 162–135. Each row preserves the recognized text exactly, including any running headers, footnotes, and recognition errors. [Source scan](https://archive.org/details/apologyofaristid00arisrich)

## Bright’s *Canons of the First Four General Councils*, proofread

[The proofread pages](bright-canons-four-councils-1892.proofread.jsonl) give each scan page as printed, one printed line per line: the Greek of the canons with every accent and breathing, and Bright’s English notes. Every line was compared with the 1892 Oxford scan. [The corrections ledger](bright-canons-four-councils-1892.corrections.jsonl) (`CC0-1.0`) turns [the raw OCR](bright-canons-four-councils-1892.jsonl) into those pages exactly. It lists 6,965 OCR misreads and 29 misprints of the 1892 print, which are kept as printed with the intended reading. The raw OCR’s character error rate was 2.9 %, and 11.9 % of its Greek words were wrong. [Source scan](https://archive.org/details/canonsoffirstfou00brig) · [Release download](https://github.com/future-church-company/open-library/releases/tag/bright-canons-1892-proofread-r20261204T022726Z)

## Aristides’ *Apology*, proofread

[The proofread pages](aristides-apology-1891.proofread.jsonl) give each of the 170 scan pages as printed, one printed line per line: Harris’s introduction, translation and notes, Robinson’s appendix and his Greek text of the Apology with its apparatus, the indexes, and the Syriac text (print pages 1–28). Every line was compared with the 1893 Cambridge scan; readings the scan leaves uncertain are listed with each page. [The corrections ledger](aristides-apology-1891.corrections.jsonl) (`CC0-1.0`) turns [the raw OCR](aristides-apology-1891.jsonl) into those pages exactly; it keeps 9 misprints of the 1893 print as printed, with the intended reading. The raw OCR came from a Syriac model, which cannot read the English, Greek and Latin pages, so its character error rate was 52 % over the book and 10.0 % on the Syriac text. [The reviewed rows](aristides-apology-1891.reviewed-rows.jsonl) give each correction with its reason: 1167 in the Syriac pages and 1976 elsewhere. [Source scan](https://archive.org/details/apologyofaristid00arisrich) · [Release download](https://github.com/future-church-company/open-library/releases/tag/aristides-apology-1893-proofread-r20261204T042415Z)

## Harris’s *Odes and Psalms of Solomon*, proofread

[The proofread pages](odes-solomon-harris-1911.proofread.jsonl) give each scan page as printed, one printed line per line: Harris’s English introduction, his translation of the Odes and of the Psalms of Solomon with their notes, and the Syriac text of both. Every line of all 262 pages was compared with the 1911 Cambridge scan. [The corrections ledger](odes-solomon-harris-1911.corrections.jsonl) (`CC0-1.0`) turns [the raw OCR](odes-solomon-harris-1911.jsonl) into those pages. It has one row for each of the 8,299 printed lines whose text differs from the OCR. The raw OCR used a Syriac model on every page, so its English and Greek are mostly unreadable: its character error rate is 36.9 % on Latin-script lines, 86 % on Greek and 15.7 % on Syriac. [The Odes by ode and verse](odes-solomon-harris-1911.odes.tsv) give Harris’s English for Odes 1 and 3–42 (509 verses) and his Syriac for Odes 3–42 (508 verses), keyed as the andcross app keys them. Ode 2 is lost, and Ode 1 survives only in the Coptic *Pistis Sophia*. [Source scan](https://archive.org/details/odespsalmsofsolo00harruoft) · [Release download](https://github.com/future-church-company/open-library/releases/tag/odes-solomon-harris-1911-proofread-r20261204T045313Z)

## Jennings’s *Lexicon to the Syriac New Testament*, proofread

[The proofread pages](jennings-syriac-lexicon-1926.proofread.jsonl) give each scan page as printed, one printed line per line: the Syriac headwords and forms (West Syriac vowels), the Greek they translate, and Jennings’s English glosses and New Testament references. Every line was compared with the 1926 Oxford scan. [The corrections ledger](jennings-syriac-lexicon-1926.corrections.jsonl) (`CC0-1.0`) turns [the raw OCR](jennings-syriac-lexicon-1926.jsonl) into those pages exactly, one op per OCR line. It lists 7,808 OCR misreads and 14 printing faults of the 1926 print, which are kept as printed. The Syriac vowel points are the least certain readings. The corrected entries also update [the structured lexicon](../../lexicon/syriac/jennings-1926.tsv), with [its own ledger](../../lexicon/syriac/jennings-1926.corrections.jsonl): 2,088 of 2,693 rows corrected (headwords and definitions; short glosses unchanged). · [Release download](https://github.com/future-church-company/open-library/releases/tag/jennings-syriac-lexicon-1926-proofread-r20261204T082740Z)

William Jennings died on 27 February 1927 and his reviser, Ulric Gantillon (James Ulric Innes Gantillon), on 20 July 1934. Both dates come from the national probate calendars, cited with the other records in [the rights evidence](jennings-syriac-lexicon-1926.rights.json).
