# `cc0/pipelines/patristic-interlinear`

Patristic & Historical Interlinear + Word Study Engine (`CC0-1.0`).

Matches English and original-language sections, and gives each original word its dictionary form, across Church Fathers, early historians, and Latin/Greek/Syriac theological classics — linking directly against an `original.sqlite` lexicon index with **zero lexicon duplication**.

## Modules

- `align_sections.py`: Canonical patristic section-reference parser (`1 Clem 1.1`, `Didache 1.1`, `Ignatius Eph 1.1`, `Eusebius VC 1.1`, `Augustine Conf. 1.1`, `Augustine Civ. Dei 1.1`, `Pliny Ep. 10.96`) and English <-> Original passage aligner handling 1:1, 1:N merged, N:1 sentence-boundary sub-spans, recension filtering, and book-level sequential alignment.
- `tag_original.py`: Original-language morphological tagger emitting the 6-field raw-DEFLATE wire format `(surface, lemma_id, lemma, morph, gloss, translit)`:
  - **Latin (`la`):** standalone Vulgate corpus / suffix / enclitic analyzer mapped onto `original.sqlite`'s `lang = 'la'` `lemma:N` entries.
  - **Greek (`grc`):** clean-room polytonic Greek morphological lemmatizer/tagger + SBL transliterator matched directly against `original.sqlite`'s `G...` / `XG...` lexicon and `gnt`/`lxx` empirical forms.
  - **Syriac (`syr`):** backed directly by [`pipelines/syriac-peshitta/syriac_morph.py`](../../../pipelines/syriac-peshitta/syriac_morph.py) and our Worldwide-PD Syriac lexicons ([`data/lexicon/syriac/`](../../../data/lexicon/syriac/)).
- `test_patristic_interlinear.py`: Offline unit test suite (`python3 -I cc0/pipelines/patristic-interlinear/test_patristic_interlinear.py -v`).

## Usage

```bash
# Run offline unit tests (stdlib only, zero network)
python3 -I -m unittest discover -s cc0/pipelines/patristic-interlinear -p 'test_*.py' -v
```

## The word linker was withdrawn

`align_words.py` linked English words to original words by dictionary glosses, likeness and counting. It was removed on
2026-12-24, with `run_pilots.py`, because too many of its links were wrong. Two AI judges from different makers read random samples of them:

| Links | Read | Right, by Claude Opus 5.6 | Right, by GPT |
|---|---:|---:|---:|
| Early historians, Greek and Latin | 277 | 36.5% | 35.0% |
| Latin pilot: Benedict, Boethius, Bede | 150 | 65.3% | 60.7% |

Both judges caught every wrong link planted among the samples. No scholar has checked these figures. The links it made
are withdrawn from this repository too. The section matching and the tagger are separate programs and stay.
