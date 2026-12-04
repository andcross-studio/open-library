# EEBO-TCP cohort 3b

1,959 Christian works from the Early English Books Online–Text Creation Partnership. Each transcription
carries the TCP's own CC0 1.0 dedication, checked in every file at ingest.

Cohort 3b adds the works of authors whose tradition is now settled by evidence, plus the Society of
Friends' own writing (the `quaker` stream). `author-traditions.tsv` is the author table behind it
(CC0): one row per TCP author heading, with its stream and the evidence for it (the Wikidata item and
its religion or order, the person's description, and the Wikipedia or Dictionary of National Biography
wording). An author goes in only when the sources agree. Converts, generic labels, conflicts and
unmatched headings were left out for review.

The text is in two GitHub Release archives (`releases.json`), one gzip-compressed `andcross-book/1` JSON
Lines file per work. `sources.json` pins every source file (URL, bytes, SHA-256) with its metadata.
`selection.tsv` gives the reason for each pick.
