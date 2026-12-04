# Internet Archive books: uncorrected IA OCR

Public-domain Christian books from Internet Archive scans, in **the Archive's own OCR text, uncorrected**. Nobody has
proofread this text. It has OCR errors, broken words and stray characters, and it is published as found so that
readers can use the books now. Every work links back to its scan, page by page, so any reading can be checked.

The books come from the Christian Open Library catalogue, matched to Internet Archive scans.

## Rights

Every work is public domain in both jurisdictions we check, proven per work (`rights_basis` in the pins):

- **USA:** published in or before 1930;
- **life + 70 countries:** every named author, translator, editor and reviser has a proven death year in or before 1955
  (`basis: author-death`, with the evidence). A date alone settles nothing.

Withheld until proven (never released): anonymous or corporate works without a logged identity search (the
anonymous-works rule), anthologies and hymnals unless every contributor is proven, and any work whose front matter
through the title page shows a later year or names a translator or editor without a proven death year. "Public domain
in country X" bases do not count. Our processing (selection, page links, JSON form) is dedicated to the public domain
under CC0 1.0.

On 2026-12-04 the first six releases (batches 01–06) were recalled when these tests were tightened. The works that pass
are re-released as batches 07 onward (`releases.json` lists both).

## Files

The text is in GitHub Release archives (`*-cc0-pd.tar.gz`; tags and SHA-256s in `releases.json`). Each archive holds
one gzip-compressed JSON Lines file per work, `<identifier>.ia-ocr.jsonl.gz` (`andcross-ia-ocr/1`):

- line 1, the work: `text_status: "uncorrected IA OCR"`, `flag: "uncorrected"`, title, author, year, edition, the IA
  identifier, `scan_url`, `title_page_url`, `leaf_url` (a template, `…/page/n{leaf}`), the md5/sha1 of each IA file
  read, and the rights basis;
- then one line per passage, in reading order: `seq`, `text`, `division`, `leaf` (the reader page), `page` (the
  printed number, when the Archive read one) and `page_url`.

`batchNN.pins.json` pins each batch: per work its IA identifier, scan and title-page links, the IA files' checksums,
the rights basis, and the SHA-256 of the file in the archive.

A later proofread or re-OCRed text of a work will replace it under the same identifier.
