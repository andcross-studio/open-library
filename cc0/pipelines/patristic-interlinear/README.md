# `cc0/pipelines/patristic-interlinear`

Patristic & Historical Interlinear + Word Study Engine (`CC0-1.0`).

Enables English <-> Original-Language interlinear alignment and Word Study across Church Fathers, early historians, and Latin/Greek/Syriac theological classics — linking directly against an `original.sqlite` lexicon index with **zero lexicon duplication**.

## Modules

- `align_sections.py`: Canonical patristic section-reference parser (`1 Clem 1.1`, `Didache 1.1`, `Ignatius Eph 1.1`, `Eusebius VC 1.1`, `Augustine Conf. 1.1`, `Augustine Civ. Dei 1.1`, `Pliny Ep. 10.96`) and English <-> Original passage aligner handling 1:1, 1:N merged, N:1 sentence-boundary sub-spans, recension filtering, and book-level sequential alignment.
- `tag_original.py`: Original-language morphological tagger emitting the 6-field raw-DEFLATE wire format `(surface, lemma_id, lemma, morph, gloss, translit)`:
  - **Latin (`la`):** standalone Vulgate corpus / suffix / enclitic analyzer mapped onto `original.sqlite`'s `lang = 'la'` `lemma:N` entries.
  - **Greek (`grc`):** clean-room polytonic Greek morphological lemmatizer/tagger + SBL transliterator matched directly against `original.sqlite`'s `G...` / `XG...` lexicon and `gnt`/`lxx` empirical forms.
  - **Syriac (`syr`):** backed directly by [`pipelines/syriac-peshitta/syriac_morph.py`](../../../pipelines/syriac-peshitta/syriac_morph.py) and our Worldwide-PD Syriac lexicons ([`data/lexicon/syriac/`](../../../data/lexicon/syriac/)).
- `align_words.py`: Clean-room English <-> Original UTF-16 word-span aligner (adapting [`pipelines/word-align/text_spans.py`](../../../pipelines/word-align/text_spans.py)) + hard UTF-16 invariant validator + additive SQLite writer (`passage_section_align`, `passage_orig_tokens`, `passage_word_align`, `patristic_rendering_summary`).
- `run_pilots.py`: End-to-end pilot runner writing prototype SQLite outputs and metrics outside git.
- `test_patristic_interlinear.py`: Offline unit test suite (`python3 -I cc0/pipelines/patristic-interlinear/test_patristic_interlinear.py -v`).

## Usage

```bash
# Run offline unit tests (stdlib only, zero network)
python3 -I -m unittest discover -s cc0/pipelines/patristic-interlinear -p 'test_*.py' -v

# Run pilots against local content releases (writes outside git)
python3 -I cc0/pipelines/patristic-interlinear/run_pilots.py \
  --releases /path/to/releases \
  --ledger /path/to/ledger.json \
  --original /path/to/original.sqlite \
  --out /path/to/out
```
