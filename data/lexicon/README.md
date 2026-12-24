# Lexicons: read this before importing or changing one

**An entry's id is permanent.** It holds for every lexicon we publish, because the app, the overrides and other people's work point at ids.

- An id once published keeps its entry for good. Its headword, gloss and definition may be corrected; the id stays.
- A new entry gets the next free number, at the end of the table, wherever it stands in the book. Entries are never renumbered.
- An entry that turns out not to be one is dropped, and its id is retired. An id is never used again.
- After its first publication a table is never rebuilt over. It changes only through its ledger, `<table>.corrections.jsonl` beside it:
  one operation a change, with the old text, the new, and where on the page it was read. A dropped row is kept whole in the ledger.
- A parser writes somewhere else, and its output is compared with the published table. `blood/tool syriac lexicon` refuses to write here.

A new importer therefore numbers its entries once, before the first publication, and from then on reads the ids from the published table.

`test_syriac_lexicon.py` holds each table here to its ledger: every change is in the table, no retired id is, and no id stands twice.
