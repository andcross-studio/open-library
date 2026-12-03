# Licences: the Strong's → Latin map

What `pipelines/latin-vulgate/strongs-align/` reads, what it ships and what is committed, with each licence as the
source states it (see root `LICENSING.md`). Built link tables are isolated under `upstream/cc-by-sa/` per `LICENSING.md`.

## The rules

1. **Only public-domain or openly licensed inputs**, each pinned by sha256 in `sources.json`.
2. **Never an NC or NC-SA resource**, not even as a check: no PROIEL (its Vulgate is CC BY-NC-SA),
   no CIRCSE NC releases, no CATSS. The rules of `pipelines/latin-vulgate/lexicon/THIRD_PARTY.md` apply to the
   Latin side.
3. **Never the Berean tables** unless explicitly cleared under open licensing (the Berean Interlinear tables' terms
   are not settled). STEPBible TAGNT is used instead.
4. **STEPBible TBESH's definitions are never read.** Its header says they are based on Abridged BDB by
   Online Bible and that "Permission should be gained from Online Bible before these definitions are
   applied in any project". We read only its number, gloss and word-type columns (Tyndale House, CC
   BY 4.0). The Hebrew gloss check uses Strong's own Hebrew dictionary and Brown–Driver–Briggs
   (public-domain texts) from the Open Scriptures HebrewLexicon instead.
5. **The alignment, the lemmatizer and the matcher are our own code.** No mapping is copied from
   another project's Strong's-to-Latin or interlinear data.
6. **The map is CC BY-SA 4.0**: it names LiLa Lemma Bank IDs and Lewis & Short / Lewis 1890 entries
   through the Latin lexicon (CC BY-SA 4.0). The attribution lines are in `build.py` (`ATTRIBUTION`)
   and in every `manifest.json`.
7. **No raw downloads in git.** `fetch.py` downloads into the git-ignored `.data/raw/`; the build
   writes the git-ignored `.data/out/`.

## Inputs (fetched by `fetch.py`, pinned by sha256; never committed)

| Input | Licence (as the source states it) | Credit required | What we take |
|---|---|---|---|
| STEPBible TAGNT (Mat–Jhn, Act–Rev), STEPBible/STEPBible-Data git 5de0a47 | **CC BY 4.0** (file header: "Data created by www.STEPBible.org based on work at Tyndale House Cambridge (CC BY 4.0)") | **yes**: Tyndale House Cambridge and STEPBible.org, a link to STEPBible.github.io/STEPBible-Data, and a note of changes | Greek words with their Strong's numbers (and Strong's own form numbers from "Alt Strongs"), verse by verse |
| STEPBible TAHOT (4 files), same commit | **CC BY 4.0** | **yes** (as above) | Hebrew and Aramaic words (prefixes split) with their Strong's numbers |
| STEPBible TBESG, same commit | **CC BY 4.0**; definitions from Abbott-Smith (1922, public domain), edited by STEPBible | **yes** | gloss, word type, Abbott-Smith definition (gloss check only) |
| STEPBible TBESH, same commit | **CC BY 4.0**, except the brief definitions (Online Bible permission: never read) | **yes** | gloss and word type only |
| STEPBible TVTMS, same commit | **CC BY 4.0** | **yes** | Hebrew and Latin verse numbering against the standard numbering |
| Clementine Vulgate, eBible.org `latVUC` USFM | **public domain** (eBible.org details page; `copr.htm`) | no (we credit eBible.org) | the Latin verses; the Glossa Ordinaria footnotes are removed |
| William Whitaker's WORDS: DICTLINE.GEN, INFLECTS.LAT, UNIQUES.LAT, LICENCE.txt, mk270/whitakers-words git fb7fb6f | free use: "Permission is hereby freely given for any and all use of program and data" (LICENCE.txt) | courtesy credit | stems, endings and English meanings, for our lemmatizer and the gloss check's vocabulary |
| Strong's Greek Dictionary (1890) XML, morphgnt/strongs-dictionary-xml git dd6758b | 1890 text public domain; XML **CC0 1.0** | no | the G numbers, lemmas, "Not Used" markers, Strong's definitions and KJV renderings |
| Open Scriptures HebrewLexicon (HebrewStrong.xml, BrownDriverBriggs.xml, LexicalIndex.xml), git 21c9add | **CC BY 4.0** for the files; "The actual text of Brown, Driver, Briggs and Strong's Hebrew dictionary remain in the public domain" | **yes**: the Open Scriptures Hebrew Bible Project | the H numbers, lemmas, names, Strong's definitions; BDB definitions (gloss check only) |
| The Latin lexicon (`pipelines/latin-vulgate/lexicon`: LiLa Lemma Bank V1.2, Perseus Lewis & Short and Lewis 1890) | **CC BY-SA 4.0** (see its THIRD_PARTY.md) | **yes** | LiLa IDs and forms, L&S / Lewis 1890 entries and their links |

## Committed files

| File | What | Origin and licence |
|---|---|---|
| `pipelines/latin-vulgate/strongs-align/*.py`, `sources.json` | the builder and the pins | written for this repository; the repository's licence CC0-1.0 (see root `LICENSE`) |
| `pipelines/latin-vulgate/strongs-align/README.md`, `THIRD_PARTY.md`, `STATS.md`, `docs/data/strongs-latin*.md` | method, rules, contract, rates, report | the repository's licence; the report quotes Strong's numbers, lemmas and glosses (STEPBible, CC BY 4.0) and Latin headwords (CC BY-SA 4.0), so it is CC BY-SA 4.0 |
| `pipelines/latin-vulgate/strongs-align/data/overrides.tsv`, `data/council.tsv` | council decisions and both members' answers | written by AI models (Codex gpt-6.1-terra and Claude Opus 5.5), not by people; names LiLa IDs and L&S entries, so CC BY-SA 4.0 with the map |
| test fixtures in `pipelines/latin-vulgate/strongs-align/test_*.py` | a few lines of TAGNT, TAHOT, TVTMS, the Vulgate and WORDS in their own layout | quoted from the inputs above under their licences |
