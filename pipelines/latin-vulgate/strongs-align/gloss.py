"""The gloss check: do the English of a Strong's number and of a Latin dictionary entry agree?

Both sides are reduced to English word stems:
- the Strong's side from Strong's own definition and KJV renderings, STEPBible's gloss, and
  Abbott-Smith (Greek) or Brown–Driver–Briggs (Hebrew);
- the Latin side from WORDS' meanings for the lemma, Lewis 1890's entry and the Lewis & Short entry.

Dictionary text mixes English with Latin, Greek and abbreviations, so only words of an English
vocabulary are kept: every word used in WORDS' English meanings (about 20,000, from 38,000
dictionary lines). Each shared stem is weighted by how rare it is in those meanings (idf), so
"heaven" counts for more than "make". Grammatical labels (relative, interrogative, conjunction …)
are kept apart as `features`: they rank homographs (qui against quis) but never make agreement.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

STOP = set("""a an the and or nor but of to in into on at by for from with as is are was were be been
being it its so such than then there here also etc esp cf eg ie viz lit fig pl sg sing abb abl acc dat gen nom voc perf pres
fut part pass act mid w x s t used use usage see same thing things person persons something someone make made do
done get got have has had become becomes way manner kind sort very much more most less""".split())
# the metalanguage of dictionaries (grammar, references, editorial words): never evidence of meaning
META = set("""ad ii id iii iv vi inf adj adv subst pron prep conj interj num art ind subj imp perf ppl gerund
sometimes sometim preceding preced original origin between simple simpl case cases third point after before
like mean meaning means general single both yet even since said thought introduce introduc introducing particle
particl clause claus new moreover common rare indirect direct verb verbs noun nouns numeral word words form forms
sense senses only well place places time times first second late later early class classical writer writers poet
poets prose phrase construction constr pass passive active middle trans intrans impers comp sup dim freq inch
compound compounds root stem greek latin hebrew aramaic gr lat heb fr ger engl english vid opp syn rel part parts
neut masc fem plur sing gen dat acc abl voc nom etym derived deriv properly prop strictly strict usually usual
esp especially also other another any all some each every one two foll followed following obj object subject
subj expressed express express expression signification signif signify denote denoting denotes cited cite
quoted quote quotation text texts reading read mss ms ed edd editor edition l c v ib ibid id auct""".split())
STOP |= META - {"each", "every", "all", "any", "some", "one", "two", "other", "another", "place", "time",
                "first", "second", "root", "word", "words", "new", "single", "both", "well", "point", "mean"}

FEATURES = {"conj": "conjunction", "conjunction": "conjunction", "prep": "preposition", "preposition": "preposition",
            "rel": "relative", "relative": "relative", "interrog": "interrogative", "interrogative": "interrogative",
            "interr": "interrogative", "indef": "indefinite", "indefinite": "indefinite", "demonstr": "demonstrative",
            "demonstrative": "demonstrative", "demons": "demonstrative", "pers": "personal", "personal": "personal",
            "neg": "negative", "negative": "negative", "adv": "adverb", "adverb": "adverb", "pron": "pronoun",
            "pronoun": "pronoun", "interj": "interjection", "interjection": "interjection", "particle": "particle"}

# Words that carry meaning only for function words: a pronoun, conjunction or preposition may agree
# on them (ὅς and qui on "who, which"), a noun or verb may not (ἀδιάκριτος "without partiality" is
# not sine "without").
FUNCTION_STEMS = {"who", "whom", "which", "what", "that", "this", "these", "those", "he", "she", "it", "they",
                  "them", "his", "her", "its", "their", "him", "i", "me", "my", "we", "us", "our", "you", "your",
                  "thou", "thee", "thy", "not", "no", "none", "nor", "any", "all", "each", "every", "some", "one",
                  "other", "another", "without", "among", "between", "about", "upon", "under", "over", "through",
                  "befor", "after", "against", "toward", "within", "out", "up", "down", "off", "away", "again",
                  "still", "now", "then", "when", "where", "whi", "why", "how", "if", "though", "although", "because",
                  "therefor", "thu", "also", "even", "only", "yet", "lest", "whether", "either", "neither", "both",
                  "there", "here", "self", "same", "own", "certain", "together", "near", "far", "around", "round"}

# Latin words dictionaries and WORDS' own meanings quote among the English
LATIN_STOP = set("""est sunt esse fuit qui quae quod quam quem quid per non sed cum atque aut vel sic nec neque
nisi enim etiam iam tam tum nunc hic haec hoc ille illa illud ipse ipsa ipsum sui suus sua suum eius ego tu nos vos
sub pro prae inter ante post circum contra extra intra supra infra ultra apud ab ad ex de et ac ut ne si se te me
ager genu res rem rei dies deus""".split())

_WORD = re.compile(r"[a-z]+")


def stem(w: str) -> str:
    """A light English stemmer: plurals, -ed, -ing, -ly, -ness, -ful (loves, loved, loving → love)."""
    for suf, rep in (("iness", "y"), ("ness", ""), ("fully", ""), ("ful", ""), ("ically", "ic"), ("ily", "y"),
                     ("ly", ""), ("ies", "y"), ("ied", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and not (suf == "s" and w.endswith("ss")):
            w = w[: -len(suf)] + rep
            break
    if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "ls":  # running → runn → run
        w = w[:-1]
    if w.endswith("e") and len(w) > 4:  # love/lov, create/creat
        w = w[:-1]
    return w


@dataclass
class Vocabulary:
    """English stems from WORDS' meanings, with their idf over the dictionary lines."""

    stems_ok: set[str]  # English stems (to filter dictionary text)
    idf: dict[str, float]  # stem → idf

    @classmethod
    def from_meanings(cls, meanings: list[str], english: list[str] | None = None) -> Vocabulary:
        """`meanings`: WORDS' English meanings (the idf base). `english`: texts known to be English
        (Strong's definitions and KJV renderings, STEPBible glosses); when given, a word must occur
        in both, which keeps out the Latin and the abbreviations WORDS' meanings quote (est, pr)."""
        df: Counter[str] = Counter()
        for m in meanings:
            df.update({stem(w) for w in _WORD.findall(m.lower()) if _content(w)})
        ok = set(df)
        if english is not None:
            seen: set[str] = set()
            for t in english:
                seen |= {stem(w) for w in _WORD.findall(t.lower()) if _content(w)}
            ok &= seen
        n = len(meanings)
        return cls(ok, {s: math.log(n / c) for s, c in df.items()})

    def stems(self, text: str) -> set[str]:
        return {st for w in _WORD.findall(text.lower()) if _content(w) and (st := stem(w)) in self.stems_ok}

    def weight(self, s: str) -> float:
        return self.idf.get(s, 0.0)


def _content(w: str) -> bool:
    return len(w) > 2 and w not in STOP and w not in LATIN_STOP


def features(text: str) -> set[str]:
    return {FEATURES[w] for w in _WORD.findall(text.lower()) if w in FEATURES}


@dataclass(frozen=True)
class Agreement:
    score: float  # sum of the shared stems' idf
    shared: tuple[str, ...]  # the shared stems, rarest first, equally rare ones by the alphabet (at most 6)
    features: tuple[str, ...]  # shared grammatical labels

    @property
    def label(self) -> str:
        """`strong` (two shared stems, or one rare one), `weak` (one common stem), `none`."""
        if not self.shared:
            return "none"
        if len(self.shared) >= 2 or self.score >= STRONG_IDF:
            return "strong"
        return "weak"


STRONG_IDF = 5.0  # one stem in fewer than ~1 in 150 WORDS lines


def agree(vocab: Vocabulary, strongs_text: str, latin_text: str, function_word: bool = False) -> Agreement:
    """`function_word`: the Strong's number is a pronoun, conjunction, preposition, particle or
    adverb, so FUNCTION_STEMS count."""
    a, b = vocab.stems(strongs_text), vocab.stems(latin_text)
    shared = sorted((x for x in a & b if function_word or x not in FUNCTION_STEMS), key=lambda s: (-vocab.weight(s), s))
    return Agreement(round(sum(vocab.weight(s) for s in shared), 3), tuple(shared[:6]),
                     tuple(sorted(features(strongs_text) & features(latin_text))))
