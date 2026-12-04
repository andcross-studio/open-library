# Internet Archive books: uncorrected IA OCR

Public-domain Christian books from Internet Archive scans, in **the Archive's own OCR text, uncorrected**. Nobody has
proofread this text. It has OCR errors, broken words and stray characters, and it is published as found so that
readers can use the books now. Every work links back to its scan, page by page, so any reading can be checked.

The books come from the Christian Open Library catalogue, matched to Internet Archive scans.

## Rights

Every work is public domain in both jurisdictions we check:

- **USA:** published in or before 1930;
- **life + 70 countries:** every author, translator and editor died in or before 1955. An edition printed by 1870 settles
  this by age. A corporate author (a church, conference or society) is settled by its publication year.

The check uses the Archive's metadata (date, creator) against the scan's front matter, through the title page. Any
item whose front matter shows a later year, or names a translator or editor whose death year is not recorded, stays
out. Our processing (selection, page links, JSON form) is dedicated to the public domain under CC0 1.0.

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
