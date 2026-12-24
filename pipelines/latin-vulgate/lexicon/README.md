# Latin lexicon: dictionary entries linked to LiLa Lemma Bank IDs

A "Strong's for Latin" for Open Library: every Lewis & Short entry (then
Lewis 1890, Whitaker's Words, Wiktionary etymologies, the Clementine Vulgate) linked to a stable
LiLa Lemma Bank ID by our own text matching. The export contract (files, IDs, schema,
provenance): [`docs/data/latin-lexicon.md`](../../docs/data/latin-lexicon.md). Licences and the
rules every change must keep: [`THIRD_PARTY.md`](THIRD_PARTY.md). The data is CC BY-SA 4.0 and is
not published without maintainers's yes.

From a clean clone (public inputs, pinned by sha256):

```sh
python3 -I pipelines/latin-vulgate/lexicon/fetch.py      # the pinned inputs → pipelines/latin-vulgate/lexicon/.data/raw (about 105 MB)
blood/tool latin links --inputs pipelines/latin-vulgate/lexicon/.data/raw --decisions pipelines/latin-vulgate/lexicon/data --out pipelines/latin-vulgate/lexicon/.data/out
(cd blood && ./blood test latin)
```

`.data/` is git-ignored; `$LATLEX_RAW` and `$LATLEX_OUT` move the inputs and the output. Run the
build at low priority (`nice -n 19`): it is data work only.

## Plan

Built in small PRs, each with golden tests and `scripts/check` green:

1. **Inputs and normalization** (#433): the pins and `fetch.py`, the licence rules, the
   contract, and `normalize.py`.
2. **Readers** (#435): `lila.py` reads the Lemma Bank's Turtle (lemmas, hypolemmas, written forms, POS,
   gender, inflection type, variant links) straight from the pinned zip; `dictionary.py` reads Lewis &
   Short and Lewis 1890 into entries (key, homograph number, headword and alternative spellings,
   part of speech, gender, declension or conjugation, cross-reference-only entries).
3. **Matching** (#451; `match.py`, `build.py`): the stages below, `links.tsv`, `review.tsv`,
   `stats.json`, the manifest.
4. **Precision** (this PR): `sample.py` draws 50 links per stage and source by a fixed hash rank;
   the labels are committed (`labels/`, model-labelled), and the table is in `STATS.md`. Hand
   decisions for review rows go in `data/overrides.tsv`.
5. **More sources**: Lewis 1890 through the same matcher; then Whitaker's Words, Wiktionary
   etymologies and the Clementine Vulgate's lemmas, each in its own PR with its licence row.

## Method

1. **Normalize** (`normalize.py`). `norm` strips macrons, breves and accents (also Perseus's
   spacing `^` and its Cyrillic ў for y-breve), opens æ and œ, folds v → u and j → i, keeps a–z.
   Homograph numbers come off the key (`abactus2` → `abactus`, 2) and are kept apart.
   `skeleton` is a looser key for candidates only: prefix assimilation (`inl-` = `ill-`),
   Greek spellings (`ph` = `f`, `y` = `i`), `ae`/`oe` = `e` unless the e is marked as a separate
   vowel (aër), `h` dropped, double letters single.
2. **Grammar** (`dictionary.py`). From the entry's head, and from its first ~500 characters
   because Perseus often opens the first sense inside the head's parenthesis: the genitive or
   principal parts (`ae, f.` → n1 feminine; `āvi, ātum, 1` → v1; `ēre` → v2, `ĕre` → v3; `fŭi,
   esse` → irregular; `ea, id` → pronoun), the gender, the `<pos>` or an italic part-of-speech
   word opening the first sense (`conj.`), "Part. of X", "= X" / "v. X". An entry with no
   grammar at all is marked `bare`.
3. **Exact**: `norm(headword)` is a written form of a LiLa *lemma* and the grammar fits
   (`match.fit`: part of speech, class, gender, deponency, capitalized names against
   `proper_noun`; LiLa's gentile names are adjectives). The best fit must lead the next by 0.15.
   Numbered homographs (malus 1–3) are assigned together, each to a distinct, plausible lemma
   (within 0.3 of its best fit); when two print the same grammar and want the same lemma (liber 2
   "child", liber 4 "book"; caelum 1 and 2), or one could only take a poor leftover (acceptor 2
   "hawk" against LiLa's name Acceptor), they go to review rather than be decided by file order.
   Un-numbered entries that normalize alike (Jēsus, Ĭēsus) are one word printed twice and may
   share a lemma. Rivals that are
   LiLa duplicates of the leader (two `tiara` records) are not a tie: the better fit or lower
   ID is taken and `why` names the duplicates.
4. **Variant** (when no lemma has the form, or when a variant fits clearly better than the exact
   pick: effūsus, adj., is the hypolemma of effundo, not LiLa's noun effusus "a pouring out"): a LiLa *hypolemma* with the headword's form
   (participles, adverbs in -ē and -iter, which LiLa files under their lemma), an alternative
   spelling from the entry's head (`inr-` → inrigatio), a LiLa `lemmaVariant` of a lemma with the
   form, or the entry's own "= X" when X is spelled nearly the same.
5. **Fuzzy** (only for a headword of four letters or more that LiLa has no record of at all; if
   LiLa has the form with other grammar, the entry goes to review with those records): spelling
   and morphology rules (a plural headword to the singular, Greek -os/-on/-ē to -us/-um/-a, e → i,
   uo/uu, -cunque, quu/cu, ii/i, b → u between vowels, ci/ti, mn/m, x/cs, p/ph), or the same
   skeleton. The winner must fit the grammar with no conflict (a capitalized name only matches a
   LiLa name or adjective) and lead by 0.15. One soft edit (a vowel for a vowel, c/t, …, never
   the first letter) only proposes a candidate for review: too many real words differ by one
   letter (lanipes "wool-footed" / linipes).
6. **Review**: the rest, with up to five scored candidates: `ambiguous`, `no candidate`, `low
   score`, `spurious` (Perseus `type="spur"`, a false reading). `data/overrides.tsv` resolves
   rows by hand and wins over every stage.

`python3 -I pipelines/latin-vulgate/lexicon/build.py --probe ls:malus2` shows one entry's grammar, every
candidate with its fit, and the decision.

Typos in the sources are fixed only as corrections with provenance (`data/corrections.tsv`,
`corrections.py`), never by editing a pinned input; each cites the printed book's leaf and page
(`scans.py` finds them in the Internet Archive scans of the 1879 and 1890 printings).

Match rates per stage and the hand-checked precision samples are in [`STATS.md`](STATS.md).

## Historical Python scripts (git archive)

The linker now runs in Blood (`blood/tool latin links`; see [`blood/latin/`](../../../blood/latin/)). The replaced Python linker (`build.py`, `corrections.py`, `dictionary.py`, `lila.py`, `match.py`, `normalize.py`, and their tests) and the one-off November 2026 review scripts below were removed after parity proof; the last commit containing all of them is `4c50d93c96b02be9610c6f4cf1d06c4f259c4b7c`:

- `council.py` (`test_council.py`) — produced `data/council.tsv` and `data/overrides.tsv` from two-member council review packets (last commit: `4c50d93c96b02be9610c6f4cf1d06c4f259c4b7c`).
- `sample.py` (`test_sample.py`) — produced the fixed 50-entry precision samples in `labels/` and the precision tables in `STATS.md` (last commit: `4c50d93c96b02be9610c6f4cf1d06c4f259c4b7c`).
- `scans.py` — looked up Internet Archive scan leaves, page numbers, and OCR snippets to cite provenance in `data/corrections.tsv` (last commit: `4c50d93c96b02be9610c6f4cf1d06c4f259c4b7c`).
