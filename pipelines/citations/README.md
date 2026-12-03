# Scripture Citation & Footnote Reference Extractors (`pipelines/citations/`)

Standalone Python 3 standard-library utilities (`CC0-1.0`) for extracting structured Scripture citations and UTF-16 character spans from historical books and Bible footnotes:

- **`citations.py`** — Extracts Scripture quotations, allusions (`cf`), inline refs, margin refs, and note refs from structured book exports into normalized `(from_vk, to_vk)` verse-key ranges and UTF-16 offsets.
- **`note_refs.py`** — Parses USFM `\ref ...|...\ref*` footnote targets and printed Scripture references in Bible footnotes into OSIS IDs and exact UTF-16 spans.

## Offline Unit Tests

```bash
python3 -I -m unittest discover -s pipelines/citations -p 'test_*.py' -v
```
