# Intra-biblical references (lane XR, decisions maintainers 33)

Builds the NT→OT and OT→OT quotations, allusions and echoes for the printed books and the iOS app.
The export contract (files, schema, versions, licences, attribution, the book handoff):
[`docs/data/intra-biblical-refs.md`](../../docs/data/intra-biblical-refs.md). Per-book counts:
[`STATS.md`](STATS.md).

From a clean clone (no private data; the inputs are public and pinned by sha256):

```sh
apps/ios/Packages/AndcrossContent/scripts/install-pack --build    # the content pack (the BSB and KJV English)
apps/ios/Packages/AndcrossOriginal/scripts/install-pack           # lane OL's pack (MT↔LXX mapping, Swete); optional
python3 -I pipelines/crossrefs/intra_biblical/fetch.py     # the pinned inputs → pipelines/crossrefs/intra_biblical/.data/raw
python3 -I pipelines/crossrefs/intra_biblical/build.py     # → pipelines/crossrefs/intra_biblical/.data/out (about 75 s)
apps/ios/Packages/AndcrossContent/scripts/install-pack            # again: now it also installs the links file
python3 -I -m unittest discover -s pipelines/crossrefs/intra_biblical -p 'test_*.py'
python3 -I pipelines/crossrefs/intra_biblical/sample.py score   # the precision table from labels/precision-sample.tsv
python3 -I pipelines/crossrefs/intra_biblical/build.py --probe Matt.2.15:Hos.11.1   # one pair's evidence
python3 -I pipelines/crossrefs/intra_biblical/export_crossrefs_tsv.py   # lane IM's acbundle crossrefs.tsv (§5.2)
```

`fetch.py` takes a pin whose upstream drifted or vanished (OpenBible regenerates `cross-references.zip` under its
URL) from our blob mirror, `$ANDCROSS_BLOBS_URL/<sha256>`, checked against the same pin; neither matching stops it.

Standard library only. `.data/` is git-ignored. The English comes from the app's content pack where
AndcrossContent's `install-pack` puts it (`$XR_PACK` to point elsewhere); the MT↔LXX mapping and
Swete's tagged Septuagint from lane OL's pack where AndcrossOriginal's `install-pack` puts it
(`$XR_OL`; decisions maintainers 34; without it the build falls back to its own alignment and says so). A
missing input stops the build with the command that makes it. `$XR_RAW` and `$XR_OUT` move the
inputs and the output. Licences of every input and committed file: [`THIRD_PARTY.md`](THIRD_PARTY.md).

## Method

1. **Candidates.** Every pair the Treasury of Scripture Knowledge or OpenBible.info lists between a
   NT and an OT verse, or between two OT verses (272,820 after scope). TSK's ThML lists are parsed
   with book and chapter carried forward (1,227 unreadable pieces of 381,859, mostly whole chapters).
2. **Orientation and scope.** The NT cites the OT. Between OT books the later book cites the earlier,
   by a traditional order of writing (`ORDER` in build.py: the Pentateuch, Job, the histories, the
   Psalms, the prophets in their centuries, Chronicles–Ezra–Nehemiah, Malachi), and within the
   Psalter and Proverbs the later unit cites the earlier. Out of scope: NT↔NT; one book or work
   repeating itself (Exodus 25 and 37, 1–2 Samuel as one work); inside the Pentateuch except
   Deuteronomy restating Exodus–Numbers; the same chapter.
3. **Verification by wording**, per pair, on the verse of the cited range that matches best:
   - *NT→OT:* the Greek NT (STEPBible TAGNT, the NA text's words) against the cited verse's
     **Septuagint twin**, by **lane OL's one MT↔LXX mapping** (its pack's `verse_key` and
     `brenton_key`: Psalms renumbered, Jeremiah's oracles reordered, Mal 4, Joel 2:28, Kingdoms, …).
     Two comparisons: Brenton's Greek by stem, and Swete's Greek (OL's, tagged) by lexicon entry
     (Strong's number, or the lemma for LXX-only words) against TAGNT's Strong's numbers; the better
     counts. Also the NT verse in both BSB and KJV against the cited verse in both (a quotation that
     follows the Hebrew: Matt 2:15). Without OL's pack the build falls back to its own alignment (the
     Brenton English nearest the KJV, `Corpus.twin`), warns, and says so in the manifest.
   - *Which text an NT quotation follows* (`evidence.textForm`, for lane VA's peek): `lxx` when the
     Septuagint comparison is strong and the English of the Hebrew under 0.6 of it (Heb 10:5 ← Ps 40:6:
     "a body you prepared for me" against "my ears you have opened"); `mt` the reverse (Matt 2:15:
     "my son" against the LXX's "his children"); `both` when they agree. 195 marked NT quotations
     follow the LXX, 13 the Hebrew, 235 both.
   - *OT→OT:* the Hebrew (STEPBible TAHOT) by Strong's number, and the English as above.
   - Words become keys (Greek: a 5-letter accentless stem and the TAGNT lemma; Hebrew: the main
     Strong's number; English: a lightly stemmed word). Hand-written function-word lists are dropped;
     each other key weighs its inverse document frequency; proper nouns weigh half (lists of names
     are not quotations).
   - `match`: the longest common subsequence of content words, cut into clusters wherever either
     side skips more than two; the best cluster's size and weight. A cluster whose every word pair is
     common (in more than 15 verses: "says the LORD of hosts") is a stock phrase and counts as shared
     vocabulary only.
   - `phrase`: the longest run of identical words (function words included) holding a 4-gram found in
     at most 5 verses: "I will be to him a Father, and he shall be to me a Son" (Heb 1:5, 2 Sam 7:14)
     is all common words.
   - A **quotation formula** in the citing verse, or ending the verse before it: γέγραπται, τὸ
     ῥηθέν, ἀνέγνωτε, λέγει ἡ γραφή, "fulfilled" with what was spoken or written; Hebrew כָּתוּב with
     the Law or Moses. None in Revelation (its "written" is a scroll or a name).
4. **Type and confidence** (`classify`): a *quotation* is a run of the cited wording (four weighty
   words in order in the original, a verbatim phrase of five Greek or six Hebrew words, half the
   shorter verse, or four words in both English translations for the NT); with a formula, three
   shared words in both English translations or two weighty words in the original suffice. An
   *allusion* is two weighty words in order, or 12 or more weight of shared plain vocabulary. An
   *echo* is lighter shared vocabulary the sources endorse. Confidence adds up the evidence and the
   endorsement (TSK, OpenBible votes, listed from both verses).
5. **Spans to highlight** (`spans.py`, decisions maintainers 36): the shared BSB run on both sides, widened
   for a quotation to its quotation marks (citing side; the one quotation holding most of the run,
   as Heb 1:5 quotes Ps 2:7 and 2 Sam 7:14) or its clause; a quotation with no shared English run
   (one that follows the LXX) takes its quotation marks. 3,014 of the 3,040 marks have both spans.
6. **Marks** (`is_mark`): confidence ≥ 0.80, among the verse's leading links (≥ 0.6 of its strongest),
   and: a formula quotation always; a quotation with a strong run or listed from both verses; an
   allusion listed from both verses with two weighty words in the original; never an echo.

## Precision

A link is *right* if the citing verse really draws on the cited verse (not just a shared word or
topic); its *type* is right if it is drawn as the right class (the quotation rule, the allusion's
dots, or an echo). Each link was read by hand in the BSB, with the Greek or Hebrew evidence beside it,
by this lane (Claude Opus 5.5), against open knowledge of where the NT quotes the OT; no copyrighted
list was used. Labels: [`labels/precision-sample.tsv`](labels/precision-sample.tsv). The sample was
drawn once, after the round-2 rules were frozen (seed 3311), stratified by testament and class.

| stratum | n | link precision | type precision |
|---|---:|---:|---:|
| NT→OT formula mark | 12 | 100% (12/12) | 100% (12/12) |
| NT→OT quotation mark | 14 | 100% (14/14) | 93% (13/14) |
| NT→OT allusion mark | 12 | 92% (11/12) | 50% (6/12) |
| NT→OT sheet only | 8 | 25% (2/8) | 25% (2/8) |
| NT→OT echo | 5 | 60% (3/5) | 60% (3/5) |
| OT→OT formula mark | 8 | 75% (6/8) | 75% (6/8) |
| OT→OT quotation mark | 16 | 94% (15/16) | 81% (13/16) |
| OT→OT allusion mark | 14 | 64% (9/14) | 57% (8/14) |
| OT→OT sheet only | 8 | 12% (1/8) | 12% (1/8) |
| OT→OT echo | 5 | 40% (2/5) | 40% (2/5) |
| **NT→OT all marks** | 38 | **97%** (37/38) | 82% (31/38) |
| **OT→OT all marks** | 38 | **79%** (30/38) | 71% (27/38) |
| **all marks** | 76 | **88%** (67/76) | 76% (58/76) |
| all not marks | 26 | 31% (8/26) | 31% (8/26) |
| all | 102 | 74% (75/102) | 65% (66/102) |

**With OL's Swete in the pass** (after this sample): the 76 marks above keep their class, so the
table stands (two unmarked links moved and are left out by `sample.py score`). The pass added 135
marks and dropped 6 (side links whose real source is another verse: Gal 3:10 → Deut 29:20, which
quotes Deut 27:26). Twenty of the 135, drawn at random (seed 3434,
[`labels/ol-added-marks.tsv`](labels/ol-added-marks.tsv)): **16/20 right (80 %)**, 13/20 typed right
(misses: a place name, "fear and trembling", short quotations drawn as allusions). All marks
together: about 88 % (≈ 0.88 × 2,908 + 0.80 × 135 over 3,043; 3,040 since OL's filters dropped
Daniel's Old Greek and the Greek-only additions).

Read with care: n is small per stratum (±10–15 points at 95 %); the marks are what the reader sees,
and they are right nine times in ten. The unmarked links are, as intended, mostly noise: that is
why they stay in the sheet. The type errors among NT allusion marks are almost all quotations drawn
as allusions (Rom 3:15, Gal 3:8, Mark 10:19, 1 Pet 3:14: short quotations of two or three weighty
words) — the safe direction. The weakest stratum is OT→OT allusion marks (64 %): stock phrases and
shared idioms (Ps 13:5, 2 Sam 17:8) and parallels to the wrong verse.

## Hill climb

| round | rules | sample | marks | mark precision (link / type) |
|---|---|---|---:|---|
| 0 | calibration on 20 known pairs (Matt 2:15, the Hebrews 1 catena, Jer 26:18 → Mic 3:12, …) | seed 33, 115 links, read only | 13,150 | not measured |
| 1 | stoplists, names, stock phrases, OT scope | seed 20261112, 115 links, labelled | 5,782 | **64 %** (54/85) / 35 % (30/85) |
| 2 | the LXX twin (versification: since maintainers 34, lane OL's mapping) instead of a ±2-verse window; formulas tightened (not Revelation; not "fulfilled" alone; the verse before only when it introduces); quotations need four weighty words; marks need the verse's lead, and both-ways listing (round 1: quotations listed both ways were right 18/18, one-way 20/37) | seed 3311, 102 links, labelled (frozen first) | 2,914 | **88 %** (67/76) / 76 % |
| 2 + OL | lane OL's mapping and Swete by lexicon entry (maintainers 34) | the round-2 sample (unchanged) + 20 of the 135 added marks | 3,040 | ≈ 88 % / ≈ 76 % (added: 80 % / 65 %) |

Round 1's sample became the development set for round 2; round 2's figures are on a fresh sample
drawn after its rules were frozen. Stopped here: the marks clear 85 %; the next step (OT→OT allusion
marks, the quotation/allusion line for short NT quotations) needs a new feature, not a threshold,
and is a follow-up.

## Not here yet (follow-ups)

- OT→OT allusion marks (64 %): a rarity test on the shared phrase, or showing OT→OT allusions in the
  sheet only (that would put the marks at about 94 % on this sample, but it was chosen after seeing
  it, so it needs its own fresh sample).
- Short NT quotations drawn as allusions (Rom 3:15, Gal 3:8): weigh a verbatim LXX phrase of three
  weighty words as a quotation when both verses list each other.
- Multi-verse quotations are one link per verse pair (Rom 3:10–18 is nine links); grouping them for
  the book's single rule is the book thread's call.
- The Apocrypha (TSK has none; OpenBible has few) and NT↔NT parallels (out of scope for maintainers 33).
