# The library's tools in Blood

| Path | What it is |
|---|---|
| `library/` | reads the index, release archives and points files; it is handed bytes and opens nothing |
| `openlib/` | the `./openlib` command: files, downloads (through `curl`) and messages |
| `gate/` | what must hold before a merge: licences, secrets, sizes, JSON, each correction ledger's shape, and every Python test |
| `release/` | packs data into release archives, one kind of licence in each, and checks a packed release |
| `nfc/` | Unicode normalization (`NFC`, `NFD`, `NFKC`, `NFKD`), which Blood 0.0.19 lacks; its table is made from Unicode's data by `make_table.py`, under the Unicode License |
| `restoration/` | Classic Car Restoration Ledger (`*.corrections.jsonl`): 28-op validator, exact-match applier, `andcross-book/1` exporter, and Markdown Corrections page renderer |
| `syriac/` | the Syriac Peshitta: text in one form, its verses from the OCR's page files, the entries of two Syriac lexicons, and the lexicon's word for each word of a text |
| `latin/` | the entries of two Latin dictionaries, each linked to its word in the LiLa Lemma Bank, and the Latin words for each Strong's number |
| `wave3/` | Wave 3 pre-800s early Christian writings: manifest check, cache verification, and deterministic JSONL(.gz) / `andcross-book/1` builder |
| `textkit/` | patterns by name, and a text without what stands around it |
| `licences/` | the open licences data may carry here, and what may go into what |
| `tool` | builds one of these when its sources change, then runs it |
| `toolchain.tsv`, `blood` | the pinned compiler and its checksums; `blood` fetches it once, checks it and runs it |

```sh
cd blood
./blood pkg fetch  # once, on a fresh machine: the packages in package.lock
./blood test      # the tests
./blood check && ./blood lint openlib library gate release restoration syriac latin wave3 textkit nfc
```

The gate, from the top of the repository:

```sh
blood/tool gate                   # everything, the tests four suites at a time
blood/tool gate --skip-tests      # only the files
```

It checks licences, secrets, sizes, JSON, each correction ledger's shape in `cc0/restoration/ledgers.json`, and every remaining Python test suite.
(The replaced Python `scripts/check_open.py` and `cc0/restoration/ledger_shapes.py` live in git history up to commit `0c81d32`.)
A private name is found even with an accented letter against it, but not with the old letter ſ for its s; `NaN` in a JSON file is refused;
and a broken JSON file is named with the byte it breaks at.

Releases:

```sh
blood/tool release export --tag TAG --spec FILE --out DIR
blood/tool release check --spec FILE     # the entries that can't be packed, by their place in the file, and why
blood/tool release verify DIR
blood/tool release raw-ocr …              # page files from the OCR workers
```

It takes release specs and packs archives whose unpacked bytes match the Python exporter's (compressed archives are slightly smaller under Blood's
gzip compressor).

The Syriac Peshitta, from the page files of its OCR:

```sh
P=cc0/scripture/syriac-peshitta
blood/tool syriac nt --pages DIR --fixes pipelines/syriac-peshitta/data/mosul-nt-fixes.json --out FILE --report FILE
blood/tool syriac ot --vol1 DIR --vol2 DIR --corrections $P/peshitta-ot-mosul.corrections.jsonl --kjv data/scripture/kjv-versification.tsv \
  --out1 FILE --out2 FILE --report FILE
```

They make the three published tables to the byte. (The replaced Python parsers live in git history up to `0c81d32`.)

The two Syriac lexicons, from the page files of their OCR:

```sh
blood/tool syriac lexicon --book jennings --pages DIR --out DIR --ledger data/lexicon/syriac/jennings-1926.corrections.jsonl
blood/tool syriac lexicon --book payne-smith --pages DIR --out DIR
```

Jennings comes out as published, to the byte. Payne Smith's published ids are fixed ([the rule](../data/lexicon/README.md)), so what this makes of it
is only for comparing. Neither is ever written into a folder that holds published tables.

The lexicon's word, form and short meaning for each word of a text:

```sh
blood/tool syriac words --lexicon data/lexicon/syriac --by-hand pipelines/syriac-peshitta/data/syriac-lexicon-overrides.tsv \
  --corpus data/scripture/peshitta-nt-mosul1891.tsv --out FILE --report FILE
```

It gives each word its lexicon entry, form and short meaning, and writes the report. Where the Python could read the English of a verse's Greek
from a database to disambiguate homographs, this reads it from `--near` (a verse and its English words on a line).

The Latin dictionaries, each entry linked to its word in the LiLa Lemma Bank:

```sh
L=pipelines/latin-vulgate/lexicon
python3 -I $L/fetch.py                                                      # the pinned inputs
blood/tool latin links --inputs $L/.data/raw --decisions $L/data --out DIR
```

It writes `links.tsv`, `review.tsv` and `stats.json` to the byte, but not `manifest.json` (which holds the time and the commit).
It stops where a form is filed under a lemma the bank hasn't.

The Latin for each Strong's number, learnt from the verses of the Greek, the Hebrew and the Vulgate:

```sh
S=pipelines/latin-vulgate/strongs-align
python3 -I $S/fetch.py                                                      # the pinned texts and lexicons
blood/tool latin map --inputs $L/.data/raw --decisions $L/data --links DIR/links.tsv --texts $S/.data/raw --rulings $S/data --out DIR2
```

It writes `map.tsv`, `review.tsv`, `none.tsv`, `evidence.tsv` and `stats.json` to the byte in half a minute instead of twelve, but
not `manifest.json`. It stops at a ruling for a word that neither the bank nor the books have. Weights that agree to nine digits are taken as ties
(first wins). (The replaced Python lives in git history up to `0c81d32`.)

Wave 3 pre-800s early Christian writings, from the pinned public-domain and isolated CC BY-SA 4.0 sources:

```sh
W=cc0/pipelines/pre800-wave3
python3 -I $W/fetch_wave3.py --cache-dir "$ANDCROSS_WAVE3_SOURCES"            # fetch pinned files
blood/tool wave3 check                                                        # offline sources.json and ocr-queue.json check
blood/tool wave3 verify --cache-dir "$ANDCROSS_WAVE3_SOURCES"                 # SHA-256 and byte-length check of cached files
blood/tool wave3 build --cache-dir "$ANDCROSS_WAVE3_SOURCES" --out-dir DIR \
  --book-out DIR/patristic-wave3.book.jsonl.gz --report DIR/wave3.report.json
```

It writes the same decompressed JSONL records (`early_christian.wave3.points.jsonl.gz`, `early_christian_orig.wave3.points.jsonl.gz`, and optional
`andcross-book/1` output) and `wave3.report.json` in about 3 seconds for all 26 works (9,846 passages).
Compressed `.jsonl.gz` bytes differ because Blood uses its own gzip compressor. (The replaced Python builder lives in git history up to `0c81d32`.)

Classic Car Restoration ledgers (`*.corrections.jsonl`, 28 canonical ops):

```sh
blood/tool restoration validate path/to/vol.corrections.jsonl
blood/tool restoration apply  --ledger path/to/vol.corrections.jsonl --blocks blocks.json --out applied.json
blood/tool restoration export --volume anf01 --ledger path/to/vol.corrections.jsonl --blocks blocks_list.json --out export.json
blood/tool restoration render --title "ANF Vol. I" --ledger path/to/vol.corrections.jsonl --note corrections-note.md --out corrections.md
```

It was proven byte for byte against the Python it replaced (`cc0/restoration/restoration_ledger.py`, last in `4c0b7f134e13`) on `validate`, `apply`, `export` (`andcross-book/1` JSON with `h_corrected` and `h` SHA-256), and `render`.

A points file (`andcross-points-tsv/1`) is gzipped lines of five tab-separated fields, in order of id:

| Field | What it is |
|---|---|
| `id` | the record's own id |
| `h` | sha256 of the payload's bytes |
| `hv` | sha256 over each vector in order of name: the name, a zero byte, then the vector's bytes; of nothing when there are none |
| payload | the record, as JSON |
| vectors | `{"name": "base64 of 32-bit little-endian floats"}`, or `{}` |

A resource's `content_hash` in the index is the sha256 over `id`, tab, `h`, tab, `hv`, line feed for every line. So a file can be proved
against the index alone, wherever it came from.
