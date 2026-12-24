# The library's tools in Blood

| Path | What it is |
|---|---|
| `library/` | reads the index, release archives and points files; it is handed bytes and opens nothing |
| `openlib/` | the `./openlib` command: files, downloads (through `curl`) and messages |
| `gate/` | what must hold before a merge: licences, secrets, sizes, JSON, each correction ledger's shape, and every Python test |
| `release/` | packs data into release archives, one kind of licence in each, and checks a packed release |
| `nfc/` | Unicode's composed form (NFC), which Blood 0.0.19 lacks; its table is made from Unicode's data by `make_table.py`, under the Unicode License |
| `syriac/` | the Syriac Peshitta: text in one form, its verses from the OCR's page files, the entries of two Syriac lexicons, and the lexicon's word for each word of a text |
| `latin/` | the entries of two Latin dictionaries, each linked to its word in the LiLa Lemma Bank, and the Latin words for each Strong's number |
| `wave3/` | Wave 3 pre-800s early Christian writings: manifest check, cache verification, and deterministic JSONL(.gz) / `andcross-book/1` builder |
| `textkit/` | patterns by name, and a text without what stands around it |
| `licences/` | the open licences data may carry here, and what may go into what |
| `tool` | builds one of these when its sources change, then runs it |
| `toolchain.tsv`, `blood` | the pinned compiler and its checksums; `blood` fetches it once, checks it and runs it |

```sh
cd blood
./blood test      # the tests
./blood check && ./blood lint openlib library gate release syriac latin wave3 textkit nfc
```

The gate, from the top of the repository:

```sh
blood/tool gate                   # everything, the tests four suites at a time
blood/tool gate --skip-tests      # only the files
```

It reports what `scripts/check_open.py` reports, and holds each correction ledger to its shape in `cc0/restoration/ledgers.json` itself, where the
Python does that in a test. `check_open.py` which stays beside it until 30 December 2026 as the way back. A change to one goes in both
until then. It differs in four ways: a private name is found even with an accented letter against it, but not with the old
letter ſ for its s; `NaN` in a JSON file is refused; and a broken JSON file is named with the byte it breaks at.

Releases:

```sh
blood/tool release export --tag TAG --spec FILE --out DIR
blood/tool release check --spec FILE     # the entries that can't be packed, by their place in the file, and why
blood/tool release verify DIR
blood/tool release raw-ocr …              # page files from the OCR workers, as pipelines/cloud-ocr/build_raw_ocr_release.py packs them
```

It takes the specs `scripts/export_open_release.py` takes, which stays beside it until 30 December 2026 in the same way. The archives hold the same
bytes once unpacked. Compressed they come out slightly smaller, so their own checksums differ from what the Python would have given.

The Syriac Peshitta, from the page files of its OCR:

```sh
P=cc0/scripture/syriac-peshitta
blood/tool syriac nt --pages DIR --fixes pipelines/syriac-peshitta/data/mosul-nt-fixes.json --out FILE --report FILE
blood/tool syriac ot --vol1 DIR --vol2 DIR --corrections $P/peshitta-ot-mosul.corrections.jsonl --kjv data/scripture/kjv-versification.tsv \
  --out1 FILE --out2 FILE --report FILE
```

They make the three published tables to the byte, as `parse_mosul_nt.py` and `parse_mosul_ot.py` do. Those two also compare the verses with Hebrew,
Greek and Latin Bibles from a database, take other page ranges, and write the volumes into one file. `syriac/compare_norm.py`, `compare_nt.py` and
`compare_ot.py` hold the two against each other, on damaged pages too.

The two Syriac lexicons, from the page files of their OCR:

```sh
blood/tool syriac lexicon --book jennings --pages DIR --out DIR --ledger data/lexicon/syriac/jennings-1926.corrections.jsonl
blood/tool syriac lexicon --book payne-smith --pages DIR --out DIR
```

Jennings comes out as published, to the byte. Payne Smith's published ids are fixed ([the rule](../data/lexicon/README.md)), so what this makes of it
is only for comparing. Neither is ever written into a folder that holds published tables. `syriac/compare_lexicon.py` holds this against
`parse_lexicon.py`, on damaged pages too.

The lexicon's word, form and short meaning for each word of a text:

```sh
blood/tool syriac words --lexicon data/lexicon/syriac --by-hand pipelines/syriac-peshitta/data/syriac-lexicon-overrides.tsv \
  --corpus data/scripture/peshitta-nt-mosul1891.tsv --out FILE --report FILE
```

It gives each word what `syriac_morph.py` gives it, and the same report. The Python prints the report's tables too, and doesn't write the words out.
Where the Python can read the English of a verse's Greek from a database, to tell apart words of the same letters, this reads it from a table: `--near`,
a verse and its English words on a line. `syriac/compare_analyser.py` holds the two against each other, on the New Testament and on made words.

The Latin dictionaries, each entry linked to its word in the LiLa Lemma Bank:

```sh
L=pipelines/latin-vulgate/lexicon
python3 -I $L/fetch.py                                                      # the pinned inputs
blood/tool latin links --inputs $L/.data/raw --decisions $L/data --out DIR
```

It writes `links.tsv`, `review.tsv` and `stats.json` to the byte as `build.py` does, but not its `manifest.json`, which holds the time and the commit.
It stops where a form is filed under a lemma the bank hasn't, which the Python only finds when it needs that lemma. `latin/compare_links.py` holds
the two against each other, on damaged books too. It and `syriac/compare_analyser.py` also check, with `both_ways.py`, that each choice the Python
makes went both ways in what they compared.

The Latin for each Strong's number, learnt from the verses of the Greek, the Hebrew and the Vulgate:

```sh
S=pipelines/latin-vulgate/strongs-align
python3 -I $S/fetch.py                                                      # the pinned texts and lexicons
blood/tool latin map --inputs $L/.data/raw --decisions $L/data --links DIR/links.tsv --texts $S/.data/raw --rulings $S/data --out DIR2
```

It writes `map.tsv`, `review.tsv`, `none.tsv`, `evidence.tsv` and `stats.json` to the byte as `build.py` does, in half a minute instead of twelve, but
not `manifest.json`. It stops at a ruling for a word that neither the bank nor the books have, which the Python prints. The weights the two reach differ
in the fifteenth digit, so both take weights that agree to nine digits for equal, and the first of them. `latin/compare_map.py` holds the two
against each other, on damaged texts too.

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
`andcross-book/1` output) and the same `wave3.report.json` to the byte as `build_wave3.py` does, in about 3 seconds for all 26 works (9,846 passages).
Compressed `.jsonl.gz` bytes differ because Blood uses its own gzip compressor. `wave3/compare_wave3.py` holds the two against each other, on damaged
inputs and broken manifests too.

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
