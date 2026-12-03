# Latin Vulgate & Classical Latin Lexicon Pipelines (`pipelines/latin-vulgate/`)

Standalone, Python 3 standard-library pipelines for Classical & Ecclesiastical Latin lexical linking, morphological lemmatization, and Clementine Vulgate ↔ Hebrew/Greek Strong's alignment:

- **[`lexicon/`](lexicon/)** — Links every **Lewis & Short (1879)** and **Elementary Lewis (1890)** dictionary entry to a stable **LiLa Lemma Bank** ID, with provenance-tracked typo corrections (`corrections.py`) and precision sampling (`sample.py`).
- **[`strongs-align/`](strongs-align/)** — Clean-room **William Whitaker's WORDS** morphological analyzer (`whitaker.py`), Clementine Vulgate reader (`bible.py`), and bidirectional IBM Model 1 alignment mapping every Greek (`G`) and Hebrew/Aramaic (`H`) Strong's number to its Latin lexicon renderings in the Vulgate.

## Quickstart (Offline Tests)

```bash
python3 -I -m unittest discover -s pipelines/latin-vulgate/lexicon -p 'test_*.py' -v
python3 -I -m unittest discover -s pipelines/latin-vulgate/strongs-align -p 'test_*.py' -v
```

## Licensing

- All pipeline code and tests in this directory are dedicated to the Public Domain under [`CC0-1.0`](../../LICENSE).
- Reproducible builds download pinned upstream datasets including the LiLa Lemma Bank and Perseus TEI XML (`CC BY-SA 4.0`) and STEPBible (`CC BY 4.0`). Built alignment tables therefore carry **`CC BY-SA 4.0`** and belong in [`../../upstream/cc-by-sa/`](../../upstream/cc-by-sa/). See [`../../LICENSING.md`](../../LICENSING.md) and [`../../ATTRIBUTION.md`](../../ATTRIBUTION.md).
