# Licences: the Latin lexicon

What `pipelines/latin-vulgate/lexicon/` reads, what it ships and what is committed, with each licence as the
source states it (see root `LICENSING.md`). The rules come from a licence audit of the Latin lexical
resources made on 2026-11-13 for maintainers (kept outside the repository); this file is the summary that
governs this tool.

## The rules

1. **Only the commercially safe set** goes in: the LiLa Lemma Bank **V1.2**, the Perseus TEI XML
   of Lewis & Short (1879) and of Lewis's *Elementary Latin Dictionary* (1890), Whitaker's Words,
   English Wiktionary's Latin etymologies (from Wiktionary itself), and the Clementine Vulgate.
2. **Never an NC or NC-SA resource**, not even to check our own links against. That rules out
   CIRCSE's Lewis & Short RDF link set (CC BY-NC-SA 4.0), the older CLARIN-IT dump of the Lemma
   Bank (CC BY-NC-SA 4.0), Word Formation Latin, LEMLAT 3.0 and PrinParLat, the Index Thomisticus
   Treebank, PROIEL, LatinAffectus, the CIRCSE Latin WordNet revision and the other BY-NC-SA
   CIRCSE releases. CC BY-SA and CC BY-NC-SA cannot be combined in one adapted work.
3. **Never a copyrighted dictionary**: de Vaan (Brill), Blaise (Brepols), Stelten, the OLD,
   Lexicala, Lexicon Bohemorum (academic use only), Gaffiot 2016, Souter (US copyright to 2045),
   Gaffiot 1934 (US status uncertain until 2030).
4. **Our linking is our own code.** Entries are linked to LiLa IDs by text matching here, never
   copied from another project's link set.
5. **The combined lexicon is CC BY-SA 4.0**, because it adapts the Lemma Bank: attribution to
   CIRCSE / LiLa and to every other source below, a link to the licence, and a note of changes.
   Every field records which source it came from (`docs/data/latin-lexicon.md`, "Provenance").
   The code in this folder can be licensed separately (the repository's licence, not yet chosen:
   maintainers).
6. **Nothing goes public without maintainers's yes**: no release of the dataset, no upload, no change of
   the repository's visibility.
7. **No raw downloads in git.** `fetch.py` downloads the inputs into the git-ignored `.data/raw/`,
   pinned by sha256 in `sources.json`; the build writes to the git-ignored `.data/out/`.

## Inputs (fetched by `fetch.py`, pinned by sha256; never committed)

| Input | Licence (as stated by the source) | Credit required | What we take |
|---|---|---|---|
| LiLa Lemma Bank V1.2 (CIRCSE), Zenodo doi:10.5281/zenodo.8300851, git 65d4795 | **CC BY-SA 4.0** (the zip's `LICENSE` is the CC BY-SA 4.0 legal code; README "Copyright"; Zenodo release notes: "License updated (CC-BY-SA)") | **yes**: "LiLa Lemma Bank (CIRCSE, Università Cattolica del Sacro Cuore), CC BY-SA 4.0; Mambrini & Passarotti 2023, JOHD, doi:10.5334/johd.145" | lemma and hypolemma IDs, written forms, POS, gender, inflection type, variant links |
| Lewis & Short, *A Latin Dictionary* (1879), Perseus TEI `lat.ls.perseus-eng2.xml`, PerseusDL/lexica git 1c34cdf | 1879 text: **public domain**. Encoding: **CC BY-SA 4.0** (the file's `<availability>`; `license.md`) | **yes**: "Lewis & Short, A Latin Dictionary (1879), Perseus Digital Library, http://www.perseus.tufts.edu/, https://github.com/PerseusDL/lexica, CC BY-SA 4.0" | headwords, homograph numbers, grammar, definitions |
| Lewis, *An Elementary Latin Dictionary* (1890), Perseus TEI `viaf2845558.viaf001.xml`, same repository and commit | 1890 text: **public domain**. Encoding: **CC BY-SA 4.0** | **yes** (as for Lewis & Short) | headwords, grammar, short definitions |

| Internet Archive scans of the printed books: Lewis & Short 1879 (`latindictionaryf00andr`) and Lewis 1890 (`lewis-an-elementary-latin-dictionary-1890`); only their OCR text, page index and page map are fetched | The books: **public domain**. The OCR and page maps are Internet Archive derivatives of public-domain books | no (we cite item, page and leaf) | **evidence only**: the leaf and page cited for a correction or a review item; nothing from the scans is committed or shipped |

Perseus asks that corrections be offered back to the Perseus Digital Library: the Perseus keying
errors in `data/corrections.tsv` (`note` "Perseus keying error") are that list.

Whitaker's Words, Wiktionary etymologies and the Clementine Vulgate join in later PRs, each with
its row here and its pin in `sources.json`.

## Committed files

| File | What | Origin and licence |
|---|---|---|
| `pipelines/latin-vulgate/lexicon/*.py`, `sources.json` | the builder and the pins | written for this repository; the repository's licence CC0-1.0 (see root `LICENSE`) |
| `pipelines/latin-vulgate/lexicon/README.md`, `THIRD_PARTY.md`, `docs/data/latin-lexicon.md` | method, rules, contract | the repository's licence |
| `pipelines/latin-vulgate/lexicon/labels/*.tsv` | the precision samples: entry IDs, headwords, first glosses and LiLa labels, with y / n / ? | **model-labelled** by an AI model (Claude Opus 5.5), not by people; the quoted headwords and glosses are from Lewis & Short / Lewis 1890 (PD text, CC BY-SA 4.0 encoding) and the labels from the Lemma Bank (CC BY-SA 4.0), so these files are CC BY-SA 4.0 |
| `pipelines/latin-vulgate/lexicon/data/overrides.tsv` | the council's decisions: entry, LiLa ID or `-`, decided_by (`council codex+opus`), both members' reasons | decided by two AI models in agreement (council.py), not by people; names LiLa IDs and quotes the sources, so CC BY-SA 4.0 with the dataset |
| `pipelines/latin-vulgate/lexicon/STATS.md` | rates and precision | the repository's licence |
| `pipelines/latin-vulgate/lexicon/data/council.tsv`, `docs/data/latin-lexicon-council-2026-11-13.md` | the council: each item, both members' answers and reasons, the resolution | written by AI models (Codex gpt-6.1-terra and Claude Opus 5.5), not by people; the reasons quote headwords and glosses of Lewis & Short / Lewis 1890 and LiLa labels, so CC BY-SA 4.0 with the dataset |
| `pipelines/latin-vulgate/lexicon/data/corrections.tsv` | corrections: entry or LiLa ID, field, the old and new value (a word or phrase quoted from the source), evidence, who decided | quotes a few words of Lewis & Short / Lewis 1890 (PD text, CC BY-SA 4.0 encoding); CC BY-SA 4.0 with the dataset |
| test fixtures in `pipelines/latin-vulgate/lexicon/test_*.py` | a few headwords and short entry fragments (Lewis & Short, Lewis 1890, LiLa) | quoted from the inputs above under their licences (PD text; CC BY-SA 4.0 encoding and Lemma Bank) |
