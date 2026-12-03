# pipelines/crossrefs

The cross-reference producers for the content releases. `crossrefs_points.py` writes the registry's file collection
`crossrefs` (`content registry`) as one points file, and `release tooling` releases it with no
database; `crossref_echo.py` writes `crossref_echo` ("The echo", below):

| Resource | Record | What |
|---|---|---|
| `crossrefs:tsk` | `crossref` | TSK's links that OpenBible lacks, one point per `from` verse, `source: "tsk"`, `kind: "reference"` |
| `crossrefs:aggregate` | `crossref_aggregate` | link counts by book and by chapter over OpenBible ∪ those TSK links |
| `crossrefs:echo` | `crossref_echo`, `echo_words`, `crossref_echo_meta` | the words a cross reference's two verses share, and where the BSB and the KJV render them |

The shapes are in the content contract, §14.4 and §19 (`docs/data/content-contract.md`).

```
python3 -I pipelines/crossrefs/intra_biblical/fetch.py                 # the pinned TSK and OpenBible files
python3 -I pipelines/crossrefs/crossrefs_points.py --out build/crossrefs
python3 -I release tooling/content_release.py build --from-file crossrefs=build/crossrefs/crossrefs.points.jsonl
```

For a dry run, add `--out <scratch> --ledger <scratch>/ledger.json --changelog <scratch>/changelog.jsonl` to the build:
the committed ledger and changelog then stay as they are. `crossrefs.report.json`, beside the points, has every count,
the overlap with OpenBible and the sample verses. Tests: `python3 -I pipelines/crossrefs/test_crossrefs_points.py`. The
last of them runs on the pinned inputs when they have been fetched.

**De-duplication.** OpenBible.info was built from TSK and merged its neighbouring references into ranges, so a TSK link
is OpenBible's when OpenBible has the same (from verse, to range), or a range from the same verse that holds every verse
of it. Under Luke 23:46, TSK's Matt 27:46–49 and 27:50–56 are OpenBible's Matt 27:46–56. With the pinned inputs:

- TSK has 383,086 references: 381,859 parsed and 1,227 unreadable (whole chapters, mostly).
- That makes 377,486 links (1,700 to the verse itself are dropped).
- Of those, 284,353 are OpenBible's with the same range and 91,487 sit inside an OpenBible range.
- 1,646 are added, from 1,370 verses.

What TSK adds, by kind:
- references inside the same chapter;
- long multi-chapter ranges (Acts 1:3 → John 20–21);
- the verses modern texts set aside (Isa 10:2 → Matt 23:14, Matt 27:15 → Luke 23:17, Luke 9:20 → Acts 8:37).

**Licences.** TSK is public domain. OpenBible.info is CC BY 4.0, and its credit, "Cross references: OpenBible.info, CC BY
(www.openbible.info)", is the `crossrefs:aggregate` resource's attribution.

**The OpenBible pin.** The URL in `sources.json` now serves a newer file (sha256 `650cafbd…`, seen 2026-11-30), so
`fetch.py` refuses it. The pinned file (`d31c71a7…`) is the one the content pack's `crossrefs:openbible` was built from.
Re-pinning is a reviewed change of its own, made together with the pack.

## The echo

`crossref_echo.py` (contract §19) finds, for each cross reference of the app's pack, the content lemmas (nouns, verbs,
adjectives, names) its two verses share in the Hebrew and the Greek. A pair passes with two of them, or one rare one (in
at most 0.25 % of its testament's verses).

- Within a testament it compares the original pack's Hebrew with Hebrew and the NT's Greek with Greek.
- Across the testaments it compares the NT's Greek with the OT verse's Septuagint, and bridges each Greek lemma back to
  the Hebrew it renders. A pair that fails that takes the same rule on the Hebrew side (v2): the NT's Greek against the
  OT's Hebrew, through the lexicon link the bridge learns from the Septuagint.
- The stop-list, `echo_stoplist.tsv` (v2), names the lemmas that don't count toward the two: be, say/speak, all,
  do/make, give, go, come and have, as lexicon ids checked against the pack's Strong's numbers. Edit it there and
  rerun.
- A target range wider than one chapter is judged verse by verse (v2).

For each verse of a passing pair it gives the UTF-16 ranges of the BSB's and the KJV's English words for each echoed
lemma.

```
python3 -I pipelines/crossrefs/crossref_echo.py --original ORIGINAL.sqlite --bundle BUNDLE-APP.sqlite \
    --bsb-tables BSB_TABLES.tsv --out build/crossref-echo
python3 -I release tooling/content_release.py build --from-file crossref_echo=build/crossref-echo/crossref_echo.points.jsonl
python3 -I downstream pack tooling/app_packs.py cut-crossref-echo --releases DIR --out DIR
```

**Inputs.**
- The original-language pack, `original.sqlite` (schema 8): `lexicon`, `morph`, `verse` (`hb`, `gnt`, `lxx`),
  `verse_key`, `tagged_english`.
- A release-based export's `bundle-app.sqlite`: its `crossrefs` (OpenBible.info and the BSB's, WEB's, MSB's and BLB's
  own references, every source; TSK's added links and the ABP's quotations are not in it) and the verse texts of
  `bible:bsb` and `bible:kjv`.
- The Berean tables, `bsb_tables.tsv` (`pipelines/crossrefs/berean_tables.py` reads them).

None is committed. The run reads them read-only, peaks at 1.8 GB and takes about 40 s; run it under a memory cap
(`systemd-run --user --scope -p MemoryMax=4G`). `crossref_echo.report.json`, beside the points, has every count, the
alignment rates, the sample pairs, a failing one, the shared lemmas that pass most pairs, what the stop-list and the
range rule change, and a seeded sample of 20 pairs that pass on the Hebrew side, for review.

**Tests:** `python3 -I pipelines/crossrefs/test_crossref_echo.py`, on a synthetic pack, bundle and table. With
`ECHO_ORIGINAL`, `ECHO_BUNDLE` and `ECHO_BSB_TABLES` set, the last test runs on the real inputs.

**Licence.** `crossrefs-echo` (mixed-open): OpenBible.info (CC BY 4.0) and the Bibles' own references (public domain);
STEPBible's TAHOT, TAGNT, TBESH and TBESG (CC BY 4.0); the Septuagint's word data, Hidden Manna and QuantForge on
First1KGreek's Swete (CC BY-SA 4.0), under which the rows that come through it (`via: "lxx"`, and `"hebrew"`, whose
lexicon link is learnt from it) are shared; the Berean
tables and the KJV's Strong's tagging (public domain). Changes by andcross: the content set, the rare rule, the bridge
and the English alignment above.
