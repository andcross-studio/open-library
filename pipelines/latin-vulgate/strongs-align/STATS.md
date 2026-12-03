# Strong's → Latin: rates

From `nice -n 19 python3 -I pipelines/latin-vulgate/strongs-align/build.py` with the council's overrides (2026-11-13). Every
Strong's number is in exactly one of `map.tsv`, `review.tsv` and `none.tsv` (`test_qa.py`). Full lists:
`docs/data/strongs-latin-report.md`.

| | numbers | used by Strong's | mapped | with a Lewis & Short entry | LiLa only | one-to-many | review | none |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Greek (G) | 5,624 | 5,523 | 4,684 | 4,599 | 85 | 649 | 154 | 786 |
| Hebrew/Aramaic (H) | 8,674 | 8,674 | 4,668 | 4,563 | 105 | 1,120 | 505 | 3,501 |

Before the council: G 4,407 mapped / 533 review / 684 none; H 4,292 / 977 / 3,405.

Mapped, by stage:

| stage | G | H |
|---|---:|---:|
| `aligned` (aligned links + gloss match) | 3,858 | 3,420 |
| `override` (council: both members agreed) | 334 | 464 |
| `aligned-rare` (used ≤ 10 times: posterior mass + strong gloss match) | 296 | 369 |
| `aligned-rare-gloss` (used ≤ 10 times: a word of the verse with a two-stem gloss match) | 196 | 415 |

Precision (council sample, 40 numbers per testament and stage, model-labelled by both members alone;
"rank 1 right" = both members' answers include the rank-1 entry; "same set" = both give exactly the
mapped entries):

| stage | G rank 1 | G same set | H rank 1 | H same set |
|---|---:|---:|---:|---:|
| `aligned` | 88 % | 72 % | 88 % | 32 % |
| `aligned-rare` | 75 % | 50 % | 88 % | 50 % |
| `aligned-rare-gloss` | 80 % | 45 % | 75 % | 32 % |
| `aligned-name` (withdrawn after this sample) | 48 % | 48 % | 36 % | 31 % |

The main errors: periphrases mapped to one of their words (θεόπνευστος → divinitus for *divinitus
inspirata*), a neighbouring word in the verse, a name mapped to a same-spelled common word or namesake.
The sample's corrections are overrides; the namesake stage is gone.

None, by reason:

| reason | G | H |
|---|---:|---:|
| proper name: Lewis & Short has no entry (the Vulgate's name is found; LiLa ID kept when it has one) | 250 | 1,594 |
| proper name: no aligned Latin name with a Lewis & Short entry | 99 | 899 |
| rare: aligned only to common Latin words whose meaning differs | 129 | 702 |
| not in the tagged text (STEPBible tags these words with another number) | 94 | 165 |
| not used (Strong's numbers this one out) | 101 | 0 |
| council: no Latin equivalent (both members) | 72 | 45 |
| no consistent Latin rendering | 13 | 56 |
| proper name: Lewis & Short has only a namesake | 24 | 20 |
| too rare to align, and no candidate's gloss agrees | 2 | 11 |
| function word the Vulgate does not render consistently | 2 | 9 |

Review: 659 numbers, all `council unresolved` (the two members gave different answers; both are in
`data/council.tsv`). Council: 1,510 review items (851 resolved, 659 unresolved) and 301 sample items
(136 confirmed, 64 corrected, 101 disputed: the mapping stays, both answers recorded).

Alignment: NT 7,929 units (141,718 Greek tokens), OT 23,094 units (540,120 Hebrew/Aramaic tokens and
prefixes); 98.6 % of the Vulgate's 612,221 tokens get a lexicon node.
