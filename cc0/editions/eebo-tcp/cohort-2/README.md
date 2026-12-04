# EEBO-TCP cohort 2

3,916 Christian works from the Early English Books Online–Text Creation Partnership, each
transcription dedicated to the public domain by the TCP under CC0 1.0 (checked in every file at
ingest; Phase II texts state it in their waiver sentence).

The text is in four GitHub Release archives (`releases.json` lists tags, assets and SHA-256s). Each
archive holds one gzip-compressed `andcross-book/1` JSON Lines file per work. Bulk text stays out of Git.

- `sources.json` pins every source file: its TCP URL, byte count and SHA-256, with the work's
  metadata (author, date, tradition, language, category and the `psalter-hymnal` tag for the hymnal lane).
- `selection.tsv` gives the reason for each pick: its category (theology, sermons, devotional, church
  history, catechisms and confessions, psalters and hymnals), the subject heading or title words that
  placed it there, the Christian Open Library row it matched (if any), and the basis of its tradition.
