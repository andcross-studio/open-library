# Latin lexicon: match rates and precision

From `build.py` on the pinned inputs (`sources.json`) with `data/corrections.tsv` and the council's
`data/overrides.tsv` (2,964 decisions);
`.data/out/stats.json` has the same numbers. Percentages are of all entries in the source. Rebuild,
rerun `sample.py draw` and `sample.py score`, and update this file whenever a rule changes.

## Lewis & Short (1879): 51,645 entries

| Stage | Entries | % | Cumulative linked |
|---|---:|---:|---:|
| exact | 43,766 | 84.74 % | 84.74 % |
| variant | 3,838 | 7.43 % | 92.17 % |
| fuzzy | 171 | 0.33 % | 92.50 % |
| override (council decision) | 1,889 | 3.66 % | **96.16 %** |
| none (council: no LiLa lemma) | 368 | 0.71 % | |
| review | 1,613 | 3.12 % | |

Review: 1,610 items the council left unresolved (`council unresolved`) and 3 disputed links whose
automatic link no longer holds. Excluding Perseus's 2 remaining spurious readings, 96.36 % are
linked; 47,290 distinct LiLa IDs.

## Lewis, Elementary Latin Dictionary (1890): 17,582 entries

| Stage | Entries | % | Cumulative linked |
|---|---:|---:|---:|
| exact | 14,228 | 80.92 % | 80.92 % |
| variant | 2,237 | 12.72 % | 93.64 % |
| fuzzy | 44 | 0.25 % | 93.89 % |
| override (council decision) | 676 | 3.84 % | **97.74 %** |
| none (council: no LiLa lemma) | 31 | 0.18 % | |
| review | 366 | 2.08 % | |

Review: 366 items the council left unresolved. 16,534 distinct LiLa IDs. Lewis 1890 has more
variant links because it gives participles and adverbs entries of their own, which LiLa files as
hypolemmas.

The council (`council.py`; report in `docs/data/latin-lexicon-council-2026-11-13.md`): two members,
Codex gpt-6.1-terra and Claude Opus 5.5, each alone on the same evidence; agreement is written to
`data/overrides.tsv` (decided_by "council codex+opus"), disagreement stays in review.

## Precision

50 links per stage and source (`labels/*.tsv`, drawn by `sample.py` with a fixed hash rank),
checked against the entry's headword, grammar and gloss and the LiLa record's label, POS,
inflection, gender and lemma. **The labels are model-labelled** (an AI model, Claude Opus 5.5), not
by people. `?` means LiLa's record cannot confirm or refute the link (a name with no gloss, a bare
cross-reference); precision is y / (y + n) and leaves `?` out. The lower bound is the 95 % Wilson
interval.

| Source | Stage | Sample | y | n | ? | Precision | 95 % lower bound |
|---|---|---:|---:|---:|---:|---:|---:|
| Lewis & Short | exact | 50 | 49 | 0 | 1 | 100.0 % | 92.7 % |
| Lewis & Short | variant | 50 | 49 | 0 | 1 | 100.0 % | 92.7 % |
| Lewis & Short | fuzzy | 50 | 46 | 0 | 4 | 100.0 % | 92.3 % |
| Lewis 1890 | exact | 50 | 50 | 0 | 0 | 100.0 % | 92.9 % |
| Lewis 1890 | variant | 50 | 50 | 0 | 0 | 100.0 % | 92.9 % |
| Lewis 1890 | fuzzy | 45 | 43 | 1 | 1 | 97.7 % | 88.2 % |

The one `n` (āmissum "a loss" → admissum "a crime") is overridden in `data/overrides.tsv`.

**These samples are the last of several rounds**, and earlier rounds found errors that the rules
now prevent (each fix is in the README's method and has a test):

- fuzzy by one letter linked other words (lanipes → linipes, offirmate → affirmate): a single
  edit now only proposes a candidate for review;
- `-ci-`/`-ti-` in the skeleton made Tityos and tichius one key; `i → e` gave pinsor → pensor and
  victrix → uectrix: both rules changed;
- a capitalized name matched a common noun (Succi, a Thracian people → sucus "juice");
- a fuzzy spelling replaced a form LiLa has (victrix): fuzzy now runs only for unknown forms;
- participles took a noun lemma with the same form (effūsus → effusus "a pouring out"; parēns →
  parens "parent"): a clearly better hypolemma now wins over a weak exact link;
- a homograph took a poor leftover (acceptor 1 "receiver" → the name Acceptor; sum 2 "= eum" → sum
  the verb): now review;
- headword parsing in Lewis 1890 ("carnifex or carnufex", "(accītus").

**Known limits.** Where LiLa holds a single record that mixes two words, a link follows LiLa (e.g.
LiLa's homoeusios record also carries the spelling homousios; that entry is overridden to "no
link" until LiLa splits them). Where LiLa lacks a word but has a homograph of another origin, the
link can be wrong although the form and grammar agree (rosātus "of roses" against LiLa's rosatus,
participle of roso; overridden). Such cases are rare in the samples but not zero; the review file
and the overrides are where they get fixed.
