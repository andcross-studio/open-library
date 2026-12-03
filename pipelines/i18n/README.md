# Internationalized Bible Book Names (`pipelines/i18n/`)

Extracts localized Bible book names (`title`, `short`, `abbr`) directly from open-licensed USFM archives (`\id`, `\h`, `\toc1`, `\toc2`, `\toc3`) into deterministic UTF-8 NFC JSON at [`../../data/scripture/book-names-i18n.json`](../../data/scripture/book-names-i18n.json).

See [`../../docs/world-bibles-catalog.md`](../../docs/world-bibles-catalog.md) for the full catalog of open-licensed World Bibles.

## Offline Check & Unit Tests

```bash
python3 -I -m unittest discover -s pipelines/i18n -p 'test_*.py' -v

# With local USFM zips cached outside git:
python3 -I pipelines/i18n/extract_book_names.py \
  --world-dir "$OPEN_LIBRARY_WORLD_BIBLES_DIR" \
  --en-dir "$OPEN_LIBRARY_BIBLES_DIR" \
  --check
```
