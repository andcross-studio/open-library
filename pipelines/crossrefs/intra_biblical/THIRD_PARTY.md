# Licences: the intra-biblical references (lane XR)

What `pipelines/crossrefs/intra_biblical/` reads, what it ships and what is committed, with each licence as
the source states it (decisions maintainers 47). For lane OS's repository manifest; the same credit lines
are the export's `attribution` (`docs/data/intra-biblical-refs.md`, "Attribution").

## Inputs (fetched at build time by `fetch.py`, pinned by sha256; never committed)

| Input | Licence (as stated by the source) | Credit required | What XR ships from it |
|---|---|---|---|
| The Treasury of Scripture Knowledge (c. 1880), CrossWire SWORD module TSK 1.4 | Public domain (module `DistributionLicense=Public Domain`) | no | candidate verse pairs |
| OpenBible.info cross references (`cross_references.txt`, "www.openbible.info CC-BY") | **CC BY 4.0** (https://www.openbible.info/labs/cross-references/: "licensed under a Creative Commons Attribution License", creativecommons.org/licenses/by/4.0) | **yes**: "Cross references: OpenBible.info, CC BY (www.openbible.info)" | candidate verse pairs and their vote counts (`votes`) |
| STEPBible TAHOT, TAGNT (Tyndale House, Cambridge), git 5de0a47 | **CC BY 4.0** | **yes**: "STEPBible.org, Tyndale House, Cambridge, CC BY 4.0" | confidences and types computed from the Hebrew and Greek; Hebrew/Greek word indices (`spans.citing`/`cited`) |
| STEPBible TVTMS (the Hebrew–Greek–English verse mapping), through lane OL's pack | **CC BY 4.0** | **yes** (as above) | the LXX verse references (`evidence.lxx.ref`, `lxxRef`) |
| Brenton's Septuagint (1851), Greek and English, eBible.org | Public domain | no | the comparison and its word indices (`spans.lxx`) |
| Swete's Septuagint as tagged by lane OL (Hidden Manna / First1KGreek) | **CC BY-SA 4.0** | **yes** (OL's credit line) | **no Swete words**: only confidences and `textForm` influenced by the comparison. **Flagged for maintainers:** whether scores computed from a CC BY-SA text make the dataset an adaptation (ShareAlike). XR's view: they don't (no expression of the text is reproduced), but it's maintainers's call. |
| BSB and KJV (the app's content pack) | Public domain | no | the English comparison; BSB word indices (`spans.citingEnglish`/`citedEnglish`) |

Not used and never copied: NA28/UBS *loci citati vel allegati*, the UBS OT-in-the-NT index, Beale &
Carson, Archer & Chirichigno (all copyrighted).

## Committed files

| File | What | Origin and licence |
|---|---|---|
| `pipelines/crossrefs/intra_biblical/*.py`, `*.json` (`sources.json`, `intra-biblical-refs.schema.json`), `data/canon.json` | the builder, the pins, the schema; `canon.json` is the KJV's verse counts per chapter (facts) | written for this repository; the repository's licence (not yet chosen: maintainers) |
| `pipelines/crossrefs/intra_biblical/labels/precision-sample.tsv`, `labels/ol-added-marks.tsv` | the precision samples' hand labels | **model-labelled**: written for this repository by lane XR, an AI model (Claude Opus 5.5), not by a person or a third party; the repository's licence. They name verse pairs only (no Bible text). |
| `pipelines/crossrefs/intra_biblical/STATS.md`, `README.md` | counts and method | the repository's licence |
| `apps/ios/Packages/AndcrossContent/Tests/AndcrossContentTests/Fixtures/intra-biblical-refs-test.sqlite` | ~1,800 links from the build (10 chapters), for the app's tests | **derived data**: from TSK (PD), OpenBible.info (**CC BY 4.0**), STEPBible TAHOT/TAGNT/TVTMS (**CC BY 4.0**), Brenton (PD) and BSB word indices (PD); the credit lines are in its `meta.attribution` |
| `docs/pm/andcross-ios/proof/XR/*.png` | screenshots of this app | the app's own screens: BSB text (PD), EB Garamond (SIL OFL, `packages/andcross-design/fonts`); no third-party images |

## Built outputs (not committed; `.data/out/`)

`intra-biblical-refs.json`, `.sqlite`, `crossrefs.tsv` carry the same derivation as the test fixture
and the four credit lines in `attribution`; anyone redistributing them shows those lines (OpenBible.info
and STEPBible require it).
