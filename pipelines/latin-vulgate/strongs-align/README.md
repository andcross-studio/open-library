# Strong's → Latin: every Strong's number mapped to Latin lexicon entries

For Open Library: each Strong's number, Greek (G) and Hebrew/Aramaic (H),
mapped to the Lewis & Short entries (with their Lewis 1890 entries and LiLa Lemma Bank IDs, through
the Latin lexicon in `pipelines/latin-vulgate/lexicon`) that render it in the Clementine Vulgate. One number may
map to several Latin words (ranked); a number with no real Latin counterpart maps to none, with a
reason. Every mapping carries its evidence. The file contract:
[`docs/data/strongs-latin.md`](../../docs/data/strongs-latin.md). Licences and rules:
[`THIRD_PARTY.md`](THIRD_PARTY.md). The data is CC BY-SA 4.0 and is isolated under `upstream/cc-by-sa/` per `LICENSING.md`.
Nothing here goes into a vector database.

From a clean clone (public inputs pinned by sha256; Python 3 standard library only; data work, so
`nice -n 19`):

```sh
L=pipelines/latin-vulgate/lexicon
S=pipelines/latin-vulgate/strongs-align
python3 -I $L/fetch.py && blood/tool latin links --inputs $L/.data/raw --decisions $L/data --out $L/.data/out
python3 -I $S/fetch.py   # the pinned inputs → $S/.data/raw (about 170 MB)
blood/tool latin map --inputs $L/.data/raw --decisions $L/data --links $L/.data/out/links.tsv --texts $S/.data/raw --rulings $S/data --out $S/.data/out
(cd blood && ./blood test latin)
```

`.data/` is git-ignored; `$STRLAT_RAW` and `$STRLAT_OUT` move the inputs and the output
(`$LATLEX_RAW`, `$LATLEX_OUT` the Latin lexicon's).

## Plan

Built in small PRs, each with tests and `scripts/check` green:

1. **Inputs, readers, lemmatizer**: the pins, `fetch.py`, the licence rules, the contract;
   `bible.py` (tagged texts, Vulgate, versification, the Strong's key), `whitaker.py` (our WORDS
   lemmatizer), `latin.py` (Vulgate word → LiLa / Lewis & Short).
2. **Alignment and the map**: `align.py`, `gloss.py`, `decide.py`, `build.py`; the QA gates
   (`test_qa.py`); rates in `STATS.md`.
3. **Council and report** (`council.py`): every review number plus a precision sample of accepted
   mappings to a two-member council (Codex gpt-6.1-terra and Claude Opus 5.5 only, each alone);
   agreements to `data/overrides.tsv`, every answer in `data/council.tsv`, disagreements kept in review
   as "council unresolved"; the report `docs/data/strongs-latin-report.md`.

## Method

1. **The Strong's side** (`bible.py`). STEPBible's TAGNT and TAHOT tag every word of the Greek NT and
   the Hebrew OT. Its disambiguated numbers (`G2424G`, `H7225G`) fold to Strong's own; where Strong's
   gave a common inflected form its own number (G2076 ἐστί, G5213 ὑμῖν) and STEPBible records it in
   "Alt Strongs", the word takes that number when Strong's spells it like the word. TAHOT's prefixes
   and suffixes (H9001–H9049: "and", "the", "in", "my") are alignment tokens but not Strong's numbers.
   Hebrew verses are keyed by their Hebrew number.
2. **The Latin side** (`bible.py`, `whitaker.py`, `latin.py`). The Clementine Vulgate without its
   Glossa footnotes. TVTMS maps Hebrew and Latin numbering to the standard one, so each tagged verse
   meets its Latin verse(s) (Ps 51 Hebrew = Ps 50 Latin; Dan 3:24 Aramaic = Dan 3:91 Latin); a unit
   whose Latin is far shorter or longer than its source is joined to its neighbour (Jerome's verse
   breaks fall elsewhere). Each Latin word is lemmatized by our own WORDS-based analyzer (stems and
   endings from WORDS' public data; enclitics, contracted perfects, esse, pronoun packs), then each
   WORDS line becomes the LiLa records with its dictionary form and a fitting part of speech,
   declension and gender (a record the Latin lexicon linked an entry to beats an unlinked duplicate).
   A word WORDS cannot analyze (mostly Hebrew names) is looked up in LiLa as it stands or, for a name,
   by its Latin ending (Jordanem → Iordanes).
3. **Alignment** (`align.py`): IBM Model 1 with fast_align's diagonal prior, run both ways, where a
   Latin word is a small set of candidate lemmas and the alignment picks the lemma as it picks the
   source word (so est = sum, not edo, because it translates εἰμί). Lemmas no alignment can tell apart
   (LiLa's qui and quis share every form) form one group; a tempered prior over each lemma's forms
   breaks ties between lemmas that share a form (the conjunction ut, whose only form is ut, against
   utor). A link is *aligned* when both directions choose it (the intersection).
4. **Evidence per pair** (`decide.py`): aligned links and the verses they fall in (with example
   references), soft counts both ways, P(Latin | Strong's) and P(Strong's | Latin), the share of the
   number's aligned links, and the gloss check (`gloss.py`): Strong's definition, KJV renderings,
   STEPBible's gloss and Abbott-Smith (G) or BDB (H) against WORDS' meanings and the Lewis & Short /
   Lewis 1890 entries, as English word stems weighted by rarity, with function words counted only
   for function words and dictionary metalanguage left out.
5. **Decision**, in stages: `override` (council); `none` for "Not Used" numbers and numbers the
   tagged text never uses; `aligned` (enough aligned links and a gloss match; further candidates for
   one-to-many need a tenth of the links and the gloss match too; a proper name maps only to a Lewis &
   Short name, or to a common word on a real gloss match, as יְהוָה to Dominus); `aligned-rare` and `aligned-rare-gloss` (numbers used ten times or fewer: posterior mass plus a
   strong gloss match); then `review` (aligned often but the glosses disagree; homographs the evidence
   cannot separate; rare numbers aligned to a Latin word that is mostly theirs) or `none` with a reason.

A rare name aligned only with a same-spelled Lewis & Short name is not mapped: the council's precision
sample found such classical namesakes right 36–48 % of the time (Annas is not Dido's sister Anna).

Match rates, precision and the reasons for none are in [`STATS.md`](STATS.md); the full lists in the
report.

## Historical Python scripts (git archive)

The alignment and mapping pipeline now runs in Blood (`blood/tool latin map`; see [`blood/latin/`](../../../blood/latin/)). The replaced Python pipeline (`align.py`, `build.py`, `decide.py`, `gloss.py`, `latin.py`, `whitaker.py`, and tests; last commit `0c81d32c1ea3d67df2f1b97938aadf7a87048a49`), `bible.py`, and the one-off November 2026 review script below were removed after parity proof:

- `council.py` (`test_council.py`) — produced `data/council.tsv`, `data/overrides.tsv`, and `docs/data/strongs-latin-report.md` from two-member council review packets (last commit: `4c50d93c96b02be9610c6f4cf1d06c4f259c4b7c`).
