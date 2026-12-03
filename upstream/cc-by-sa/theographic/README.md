# Theographic Bible graph

This directory publishes an edition-neutral projection of Robert Rouse’s
Theographic Bible Metadata under **CC BY-SA 4.0**. The plain JSONL files contain
people, places, events, groups, linked Easton entries, relationships, and OSIS
verse associations. Upstream record identifiers form the stable entity IDs.

Theographic credits STEPBible TIPNR and OpenBible.info Bible Geocoding, both
CC BY 4.0, and the CCEL transcription of M. G. Easton’s 1897 dictionary.
Theographic also credits Marshall Genealogy and Complete Bible Genealogy as
research references. The combined graph carries the upstream ShareAlike terms.

```bash
python3 upstream/cc-by-sa/theographic/build.py --fetch \
  --sources build/theographic/source --out build/theographic/output
```

The build verifies pinned source hashes and writes the equivalent SQLite index.
Verse text, generated summaries, and modern date tables are outside this export.

[Source and license](https://github.com/robertrouse/theographic-bible-metadata/tree/4886c5adb73e2237463cc35d3e97cb4a8614fabd)
· [Source bibliography](https://github.com/robertrouse/theographic-bible-metadata/blob/4886c5adb73e2237463cc35d3e97cb4a8614fabd/docs/data-source-bibliography.md)
