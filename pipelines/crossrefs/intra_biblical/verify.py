"""The verification pass: how much wording a citing verse shares with the verse it is said to cite,
in the Greek (NT against the Septuagint), the Hebrew (OT against OT, by Strong's number) and the
English (BSB and KJV, both translated from the Hebrew), and what that makes the link.

Method (README.md, "Method"):
- Each language's words are reduced to keys (Greek: a 5-letter accentless stem; Hebrew: the main
  Strong's number; English: a lightly stemmed lower-case word). The most frequent keys of each
  language are function words and are dropped; every other key weighs its inverse document
  frequency over the verses of that language (`idf`), so rare words count for more.
- `match`: the longest common subsequence of the two verses' content keys, cut into clusters where
  either side skips more than `GAP` content words; the best cluster (by weight) is the shared
  wording. Its size, weight and word spans are the evidence. A quotation is a dense cluster; an
  allusion shares a few weighty words; an echo, one.
- A quotation formula ("it is written", "that it might be fulfilled", "as it is written in the law
  of Moses") is looked for in the citing verse and the verse before it.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from sources import Word

GAP = 2  # content words either side may skip inside one cluster
STOCK = 15  # a word pair in more verses than this is common


class Lang:
    """One language's keys: which are function words and what each content key weighs."""

    def __init__(self, name: str, verses: list[list[Word]], stop: set[str],
                 stop_prefix: str | None = None, use_alt: bool = False):
        self.name = name
        self.use_alt = use_alt
        df: Counter[str] = Counter()
        for ws in verses:
            df.update({w.key for w in ws if w.key} | ({w.alt for w in ws if w.alt} if use_alt else set()))
        self.n = max(1, len(verses))
        self.stop = set(stop)
        if stop_prefix:
            self.stop |= {k for k in df if k.startswith(stop_prefix)}
        self.idf = {k: math.log(self.n / c) for k, c in df.items()}
        # how many verses hold each pair of consecutive content words: a cluster whose every pair
        # is common is a stock phrase ("says the LORD of hosts"), not a citation
        self.pair_df: Counter[tuple[str, str]] = Counter()
        for ws in verses:
            keys = [ks[0] for _, ks in self.content(ws)]
            self.pair_df.update(set(zip(keys, keys[1:])))

    def content(self, words: list[Word]) -> list[tuple[int, tuple[str, ...]]]:
        """(word index, keys) for each content word."""
        out = []
        for i, w in enumerate(words):
            if w.alt and w.alt in self.stop:
                continue  # an NT word whose lemma is a function word
            keys = tuple(k for k in ((w.key, w.alt) if self.use_alt else (w.key,)) if k and k not in self.stop)
            if keys:
                out.append((i, keys))
        return out

    def weight(self, keys: tuple[str, ...], name: bool = False) -> float:
        """A content word's weight: its idf, halved for a proper noun (lists of names and places
        are not quotations)."""
        w = max(self.idf.get(k, 0.0) for k in keys)
        return w * 0.5 if name else w


@dataclass
class Match:
    size: int = 0               # content words in the best cluster
    weight: float = 0.0         # their summed idf
    shared: float = 0.0         # idf of every content key the two verses share (a set, not a run)
    shared_n: int = 0
    a_span: tuple[int, int] | None = None   # word indices (inclusive) in the citing verse
    b_span: tuple[int, int] | None = None   # … and in the cited verse
    words: tuple[str, ...] = ()             # the cluster's words as printed in the citing verse
    stock: bool = False                     # every word pair of the cluster is common (STOCK)
    plain: int = 0                          # cluster words that are not proper nouns
    plain_weight: float = 0.0               # … and their weight
    shared_plain: float = 0.0               # `shared` without proper nouns

    def better(self, other: "Match") -> bool:
        return (self.weight, self.shared) > (other.weight, other.shared)


def match(lang: Lang, a: list[Word], b: list[Word]) -> Match:
    ca, cb = lang.content(a), lang.content(b)
    if not ca or not cb:
        return Match()
    keys_b = set(k for _, ks in cb for k in ks)
    keys_a = set(k for _, ks in ca for k in ks)
    common = keys_a & keys_b
    m = Match()
    if not common:
        return m
    # the shared vocabulary, one weight per word of the citing verse that has a partner
    seen = set()
    for wi, ks in ca:
        hit = [k for k in ks if k in common]
        if hit and hit[0] not in seen:
            seen.add(hit[0])
            m.shared += lang.weight(tuple(hit), a[wi].name)
            if not a[wi].name:
                m.shared_plain += lang.weight(tuple(hit))
            m.shared_n += 1
    if m.shared_n < 1:
        return m
    # LCS over the content words (a word matches when any of its keys does)
    n, k = len(ca), len(cb)
    eq = [[bool(set(ca[i][1]) & set(cb[j][1])) for j in range(k)] for i in range(n)]
    L = [[0] * (k + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        Li, Li1, e = L[i], L[i + 1], eq[i]
        for j in range(k - 1, -1, -1):
            Li[j] = Li1[j + 1] + 1 if e[j] else max(Li1[j], Li[j + 1])
    pairs = []
    i = j = 0
    while i < n and j < k:
        if eq[i][j] and L[i][j] == L[i + 1][j + 1] + 1:
            pairs.append((i, j))
            i += 1
            j += 1
        elif L[i + 1][j] >= L[i][j + 1]:
            i += 1
        else:
            j += 1
    if not pairs:
        return m
    # clusters: consecutive pairs with at most GAP content words skipped on either side
    best: list[tuple[int, int]] = []
    best_w = -1.0
    cur = [pairs[0]]
    for p in pairs[1:]:
        if p[0] - cur[-1][0] - 1 <= GAP and p[1] - cur[-1][1] - 1 <= GAP:
            cur.append(p)
        else:
            w = sum(lang.weight(ca[x][1], a[ca[x][0]].name) for x, _ in cur)
            if w > best_w:
                best, best_w = cur, w
            cur = [p]
    w = sum(lang.weight(ca[x][1], a[ca[x][0]].name) for x, _ in cur)
    if w > best_w:
        best, best_w = cur, w
    m.size = len(best)
    m.weight = best_w
    m.a_span = (ca[best[0][0]][0], ca[best[-1][0]][0])
    m.b_span = (cb[best[0][1]][0], cb[best[-1][1]][0])
    m.words = tuple(a[ca[x][0]].text for x, _ in best)
    m.plain = sum(not a[ca[x][0]].name for x, _ in best)
    m.plain_weight = sum(lang.weight(ca[x][1]) for x, _ in best if not a[ca[x][0]].name)
    keys = [ca[x][1][0] for x, _ in best]
    pairs_df = [lang.pair_df.get(p, 0) for p in zip(keys, keys[1:])]
    m.stock = bool(pairs_df) and min(pairs_df) > STOCK
    return m


# ---------------------------------------------------------------------------------------------
# Quotation formulas
# ---------------------------------------------------------------------------------------------

# Greek NT, as accentless forms (sources.greek_plain): "it is written", "that it might be
# fulfilled", "what was spoken", "the Scripture says", "have you not read", "Moses wrote".
GREEK_FORMULA_FORMS = {
    "γεγραπται", "γεγραμμενον", "γεγραμμενα", "γεγραμμενοσ", "γεγραμμενη", "εγραφη", "εγραψεν", "γραφει",
    "ρηθεν", "ερρεθη", "ερρηθη", "ειρηται", "ειρημενον",
    "ανεγνωτε", "αναγινωσκετε",
}
# "fulfilled" is a formula only with what was spoken or written (round 1: Luke 21:24's "until the
# times of the Gentiles are fulfilled" is not one)
GREEK_FULFIL = {"πληρωθη", "επληρωθη", "πληρωθηναι", "πεπληρωται", "πληρωθωσιν"}
GREEK_FULFIL_WITH = {"ρηθεν", "γραφη", "γεγραμμενον", "γεγραμμενα", "λογοσ"}
# Scripture speaking in the present ("the Scripture says", "David says", "Moses writes")
GREEK_FORMULA_IF = {"λεγει", "φησιν", "μαρτυρει", "γραφει"}
# a previous verse that ends by introducing what follows
GREEK_INTRODUCES = {"λεγοντοσ", "λεγων", "λεγει", "λεγουσα", "φησιν", "οτι", "γεγραπται"}
# (round 1: "the prophet" alone named a person, Luke 24:19, so the prophets are named by book)
GREEK_SCRIPTURE = {"γραφη", "γραφαι", "γραφησ", "γραφαισ", "γραφασ",
                   "ησαιασ", "ησαιου", "ιερεμιου", "δαυιδ", "δαυειδ", "μωυσησ", "μωυσεωσ", "νομω", "νομοσ",
                   "ψαλμων", "ψαλμω", "ωσηε", "ιωηλ"}
# Hebrew (by Strong's): כָּתַב "written" with the Law, Moses or the book
HEBREW_WRITTEN = "H3789"
HEBREW_SCRIPTURE = {"H8451", "H4872"}  # the Law, Moses ("the book" alone may be a chronicle)


def greek_formula(verse: list[str], before: list[str], book: str = "") -> str | None:
    """A formula in the verse, or at the end of the verse before it when that verse ends by
    introducing what follows ("… through Jeremiah the prophet, saying:" with the quotation in this
    verse). Revelation never introduces its Scripture with a formula, and its "written" is a scroll
    or a name (round 1), so it has none."""
    if book == "Rev":
        return None
    windows = [verse]
    if before and before[-1] in GREEK_INTRODUCES:
        windows.append(before)
    for w in windows:
        s = set(w)
        hit = s & GREEK_FORMULA_FORMS
        if hit:
            return sorted(hit)[0]
        if s & GREEK_FULFIL and s & GREEK_FULFIL_WITH:
            return sorted(s & GREEK_FULFIL)[0]
    v = set(verse)
    if v & GREEK_FORMULA_IF and v & GREEK_SCRIPTURE:
        return sorted(v & GREEK_FORMULA_IF)[0] + " + " + sorted(v & GREEK_SCRIPTURE)[0]
    return None


def hebrew_formula(verse: list[str], before: list[str]) -> str | None:
    for keys in (verse, before):
        s = set(keys)
        if HEBREW_WRITTEN in s and s & HEBREW_SCRIPTURE:
            return "כָּתוּב (" + "/".join(sorted(s & HEBREW_SCRIPTURE)) + ")"
    return None


# ---------------------------------------------------------------------------------------------
# Function words (dropped before matching). Hand-written, so that frequent content words (son,
# Lord, God, Israel, king, to be in Hebrew phrases) still count, weighed down by their idf.
# ---------------------------------------------------------------------------------------------

ENGLISH_STOP = set("""
a an the and or but nor if then than so that this these those there here thus therefore wherefore
of to in into on onto upon at by for from with within without about against among unto toward towards
over under through throughout before after behind beside besides between until till while when whence
whom who whose which what whatever whoever where whither why how
i me my mine myself we us our ours ourselves you your yours yourself yourselves thou thee thy thine
thyself ye he him his himself she her hers herself it its itself they them their theirs themselves
is am are was were be been being do doe did done hath hast had has have having shall shalt should
will wilt would may might must can could not no nay yea yes also even very too all any each every
some such own same other another one up down out off again once only just now ever
as like let o oh lo behold
""".split())

# Greek: 5-letter accentless stems (sources.greek_stem) of the article, pronouns, particles,
# conjunctions, prepositions and the forms of "to be"; NT words are also dropped by lemma.
_GREEK_FUNCTION = """
ο η το του τησ των τω τη τοισ ταισ τον την τουσ τασ τα οι αι
και δε γαρ ουν τε μεν αλλα αλλ αλλ η ει εαν αν οτι ινα ωσ ωσπερ καθωσ ουτωσ ουτω ουδε ουτε μηδε μητε
εν εισ εκ εξ απο προσ επι κατα κατ καθ μετα μετ μεθ δια δι περι υπο υπ υφ παρα παρ υπερ αντι συν αχρι εωσ εμπροσθεν ενωπιον
ου ουκ ουχ μη ουχι ναι
αυτοσ αυτου αυτω αυτον αυτη αυτησ αυτην αυτο αυτων αυτοισ αυτουσ αυτασ αυταισ
εγω μου μοι με εμου εμοι εμε συ σου σοι σε ημεισ ημων ημιν ημασ υμεισ υμων υμιν υμασ
οσ ου ω ον ην ησ αι ων οισ ουσ α οστισ ητισ οτι τισ τι τινοσ τινι τινα
ουτοσ τουτου τουτω τουτον αυτη ταυτησ ταυτην τουτο τουτων τουτοισ τουτουσ ταυτα εκεινοσ εκεινου εκεινω εκεινον εκεινη εκεινα
ειμι εστιν εστι εισιν ην ησαν εσται εσονται ειναι ων ουσα ον εσμεν εστε ει ισθι εστω γενηται
"""
GREEK_STOP = {w[:5] for w in _GREEK_FUNCTION.split()}

HEBREW_STOP = {
    "H0853", "H0834", "H3588", "H3605", "H5921", "H0413", "H3808", "H1931", "H0589", "H0595", "H4480",
    "H5973", "H3651", "H0518", "H1571", "H2088", "H0859", "H1992", "H1961", "H0408", "H0369", "H6258",
    "H8033", "H3541", "H4100", "H4310", "H0854", "H0310", "H5704", "H3602", "H0389", "H0637", "H0176",
    "H2063", "H0428", "H1887", "H2005", "H2009", "H3863", "H3884", "H6435", "H7535", "H8478", "H0996",
}


# ---------------------------------------------------------------------------------------------
# Verbatim phrases of common words (the Hebrew): "I will be to him a father, and he shall be to me
# a son" is all common words, so `match` weighs it lightly. A contiguous run of every word counts
# when it holds a phrase that is rare in the whole OT (a 4-gram in at most RARE verses), so stock
# formulas ("thus says the LORD of hosts, the God of Israel") never do.
# ---------------------------------------------------------------------------------------------

RARE = 5


def ngrams(keys: list[str], n: int = 4) -> set[tuple[str, ...]]:
    return {tuple(keys[i:i + n]) for i in range(len(keys) - n + 1)}


def phrase(a: list[str], b: list[str], df: dict) -> tuple[int, tuple[int, int] | None, tuple[int, int] | None]:
    """The longest contiguous run of identical keys (all words) holding a rare 4-gram:
    (length, a span, b span)."""
    n, k = len(a), len(b)
    best = (0, None, None)
    prev = [0] * (k + 1)
    for i in range(1, n + 1):
        cur = [0] * (k + 1)
        ai = a[i - 1]
        for j in range(1, k + 1):
            if ai and ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                L = cur[j]
                if L >= 4 and L > best[0]:
                    run = a[i - L:i]
                    if any(df.get(g, 0) <= RARE for g in ngrams(run)):
                        best = (L, (i - L, i - 1), (j - L, j - 1))
        prev = cur
    return best


# Greek function words by Strong's number (the article, conjunctions, particles, prepositions,
# pronouns, "to be"), for the lemma-level comparison with OL's Swete.
GREEK_STOP_STRONGS = {"G" + n for n in """
3588 2532 846 1161 1722 1519 1537 575 4314 1909 2596 3326 1223 4012 5259 3844 5228 4862 473 891 2193 1715 1799
3754 2443 1063 3767 235 1487 1437 302 5613 5618 2531 3779 3761 3777 3366 3383 2228 5037 3303 1065 3756 3361 3780 3483
3739 3748 3778 1565 1473 4771 2249 5210 1438 846 5101 5100 1510 4674 1699 2251 5212 4675 3450 4572 1683
""".split()}
