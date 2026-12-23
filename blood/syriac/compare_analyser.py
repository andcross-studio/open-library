#!/usr/bin/env python3
"""The word analyser in Python and in Blood, on the published Peshitta and on made words: every column of every word, to the letter.

  python3 -I blood/syriac/compare_analyser.py PROGRAM SCRATCH [WORDS]

First the whole New Testament with its report, as published. Then WORDS made words in each of six runs (each prefix, ending and irregular form put
on real words, vowels changed, letters misread), against damaged lexicons, half of them with the English of a verse beside them. Agreement says
nothing of a rule no word needed, so three more things must hold: the grammar in Blood is the Python's row for row, every choice the Python's
analyser makes went both ways, and every pattern the English is cleaned by was found."""
import collections
import os
import dis
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parents[2]
sys.path.insert(0, str(ROOT / "pipelines/syriac-peshitta"))
import syriac_morph as sm  # noqa: E402

LEXICON = ROOT / "data/lexicon/syriac"
NT = ROOT / "data/scripture/peshitta-nt-mosul1891.tsv"
ENGLISH = "love debt servant work whole peace word full again repent before precede one rejoice who from that he she king house write say come go give god son man day heaven earth water hand eye".split()
NOISE = ["@) ", "of place: above, ", "adverb of time: ", "a) ", "cf. ", "Jixs, ", "J$o ", "ABCD ", "aB ", "3x ", "the ", "to ", "see ", "pl ", "rt", "fut", "xii 4", "(x) ", "; ", ", ", " with", " esp. ", ", constr", "bcdfgh ", "jct ", "fruiz ", "/ruth ",
         "adjwration ", "first letter of the alphabet ", "Twenty-second letter of the Syriac alphabet ", "a very long phrase of six words ", "somewhat longer meaning, another long meaning ", "_", "?", "|", "\\", "~", "é ", "same ", "GOD ", "NT ", "world ", "lengths ", " . ; ", "one; .; "]


def row(osis, a):
    return "\t".join([osis, a.surface, "", a.morph, a.match_kind, f"{a.score:.3f}", a.lemma, a.consonantal_key, a.pos, a.short_gloss, a.source, a.lexicon_id, a.jennings_id, a.ps_id])


def blood(program, d, *more):
    p = subprocess.run([program, "words", "--lexicon", str(d / "lexicon"), "--by-hand", str(d / "hand.tsv"), "--corpus", str(d / "corpus.tsv"), "--out", str(d / "b.tsv"), *more], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(p.stderr)
    rows = [r.split("\t") for r in (d / "b.tsv").read_text(encoding="utf-8").split("\n")[1:-1]]
    return ["\t".join(r[:2] + [""] + r[3:]) for r in rows]


class Near:
    def __init__(self, verses):
        self.verses = {v: sm._content_words(t) for v, t in verses.items()}

    def verse_gloss_words(self, osis):
        return self.verses.get(osis, frozenset())


def make(d, r, real, n):
    """A lexicon with damage, and a corpus of made words."""
    os.makedirs(d / "lexicon")
    keys = []
    for t in sorted(LEXICON.glob("*.tsv")):
        rows = [x.split("\t") for x in t.read_text(encoding="utf-8").split("\n") if x and x[0] != "#"][1:]
        out = []
        for c in rows:
            if r.random() < .5:
                continue
            if r.random() < .3:
                c[4] = r.choice(NOISE) + c[4] + r.choice(NOISE + [""] * 20)
            if r.random() < .1:
                c[4] = r.choice(["", r.choice(NOISE), "a " + r.choice(ENGLISH)])
            if r.random() < .1:
                c[3] = r.choice(["verb", "noun", "adj", "prep", "pron", "dem", "interrog", "num", "conj", "interj", "adv", "proper", "neg", "part", "noun:m", ""])
            if r.random() < .05:
                c[5] = ""
            if r.random() < .05:
                c[2] = r.choice(HOMOGRAPHS)
            keys.append(c[2])
            out.append("\t".join(c))
        (d / "lexicon" / t.name).write_text("# damaged\nid\tx\n" + "\n".join(out) + "\n", encoding="utf-8")
    hand = [x for x in sm.DEFAULT_OVERRIDES.read_text(encoding="utf-8").split("\n") if x]
    (d / "hand.tsv").write_text("\n".join(x for i, x in enumerate(hand) if i < 5 or r.random() < .6) + "\n", encoding="utf-8")
    vowels = [chr(c) for c in range(0x730, 0x740)] + ["̈", "݁", "݂", "", "", "", ""]
    befores = [""] * 6 + [p[0] for p in sm.PROCLITICS]
    begins = [""] * 8 + [p[0] for p in sm.VERB_PREFIXES]
    ends = [""] * 5 + [p[0] for p in sm.NOMINAL_SUFFIXES + sm.NOMINAL_ENDINGS + sm.VERB_SUFFIXES]
    closed = list(sm.PREP_SUFFIX_FORMS) + list(sm.IRREGULAR_STEMS) + HOMOGRAPHS
    words = []
    for _ in range(n):
        k = r.random()
        if k < .25:
            words.append(r.choice(real) if k > .002 else "ܼ܏ܑ")
            continue
        if k < .33:   # few letters, or a word misspelt and otherwise whole: what no rule reads
            s = "".join(r.choice("ܕܪܨܛܦܩܓܙܥ") for _ in range(r.choice([1, 2, 2, 3]))) if k < .28 else r.choice(real)
            i = r.randrange(len(s) + 1)
            words.append(s[:i] + r.choice(["", "ܘ", "ܝ", "ܕ", "ܪ"]) + s[i:] if k > .26 else s)
            continue
        if k < .43:
            s = r.choice(["", "", "ܘ", "ܕ", "ܒ"]) + r.choice(HOMOGRAPHS)
            some = r.sample([chr(c) for c in range(0x730, 0x740)] + ["̈"], 2)
            words.append("".join(c + r.choice(some + [""]) for c in s))
            continue
        s = r.choice(closed) if k < .55 else r.choice(keys).replace(" ", "")
        if k > .7:
            s = r.choice(begins) + (s[:-1] if r.random() < .6 else s) + r.choice(ends)
        if k > .93 and s:
            i = r.randrange(len(s))
            s = r.choice([s[:i] + chr(r.randrange(0x710, 0x72D)) + s[i + 1:], s[:i] + "ܘ" + s[i:], s[:i] + "ܝ" + s[i:], s.replace("ܘ", "").replace("ܝ", ""), s.replace("ܕ", "ܪ")])
        s = r.choice(befores) + s
        words.append("".join(c + r.choice(vowels) for c in s))
    verses, near = [], {}
    for i in range(0, len(words), 10):
        verses.append((f"X.{i}", " ".join(words[i:i + 10])))
        near[f"X.{i}"] = " ".join(r.sample(ENGLISH, 8))
    (d / "corpus.tsv").write_text("".join(f"{v}\t{t}\n" for v, t in verses), encoding="utf-8")
    (d / "near.tsv").write_text("".join(f"{v}\t{t}\n" for v, t in near.items()), encoding="utf-8")
    return verses, near


HOMOGRAPHS = ["ܘܠܐ", "ܕܠܐ", "ܠܐ", "ܚܘܒܐ", "ܗܘ", "ܗܝ", "ܡܢ", "ܥܒܕܐ", "ܫܠܡܐ", "ܬܘܒ", "ܡܠܐ", "ܡܠܬܐ", "ܚܕܐ", "ܩܕܡ", "ܒܩܕܡ", "ܩܕܡܝ", "ܩܕܡܘܗܝ", "ܐܘ", "ܠܐܐ", "ܠܝܐ"]


WATCHED = [sm._content_words, sm.is_alphabet_letter_entry, sm._looks_like_ocr_garble_token, sm.clean_short_gloss, sm.SyriacLexicon.__init__, sm._medial_mater_skeleton] + [
    getattr(sm.SyriacMorphAnalyzer, n) for n in ("_entry_quality_bonus", "_vocalization_bonus", "_score_candidate", "_generate_weak_roots", "_collect_stem_candidates", "_fuzzy_fallback", "analyze_word")]
WENT = set()
PARTS = 4
SOURCE = Path(sm.__file__).read_text(encoding="utf-8").split("\n")


def codes(c):
    yield c
    for k in c.co_consts:
        if hasattr(k, "co_code"):
            yield from codes(k)


def watch():
    """Notes which way each choice in the Python went, by where it stands."""
    m = sys.monitoring
    if m.get_tool(1):
        return
    m.use_tool_id(1, "both ways")
    kinds = [m.events.BRANCH_LEFT, m.events.BRANCH_RIGHT] if hasattr(m.events, "BRANCH_LEFT") else [m.events.BRANCH]

    def went(c, at, to):
        WENT.add((c.co_qualname, c.co_firstlineno, at, to))
        return m.DISABLE if len(kinds) == 2 else None
    for k in kinds:
        m.register_callback(1, k, went)
    for f in WATCHED:
        for c in codes(f.__code__):
            m.set_local_events(1, c, sum(kinds))


# Choices that can't go the other way, by the line they stand in and why.
NEVER = {
    "total_len += len(cl_clean) + (2 if kept else 0)": "a phrase was kept the line before",
    "if cand and len(cand) >= 3:": "a phrase of two letters is refused as a number or a stub already",
    "self.raw_by_id: Dict[str, LexiconEntry] = dict(raw_by_id or {e.id: e for e in self.entries})": "load_dir always gives them",
    "self.override_keys: Set[str] = set(override_keys or set())": "every lexicon here has some made by hand",
    "ck=full_ck or stem,": "analyze_word always gives it",
    "if suf and stem.endswith(suf) and len(stem) - len(suf) >= 2:": "no noun's ending in the table is empty",
    "if not vpref and not vsuf and len(core) == len(stem):": "with nothing taken off, nothing is shorter",
    "if len(root_k) < 2:": "a root is made of two letters at least",
    "if parallel_words is not None:": "only another program calls it with them",
}


def hidden(before):
    """Whether a jump is Python's own test that `any` is still the built-in one, and not a choice in the source."""
    return len(before) > 1 and before[-1].opname == "IS_OP" and before[-2].opname == "LOAD_COMMON_CONSTANT"


def one_way(went):
    """The lines with a choice that never went both ways."""
    out = []
    ways = collections.defaultdict(set)
    for name, line, at, to in went:
        ways[name, line, at].add(to)
    for f in WATCHED:
        for c in codes(f.__code__):
            if c.co_name == "__annotate__":
                continue
            all_ = [i for i in dis.get_instructions(c) if i.opname != "CACHE"]
            for k, i in enumerate(all_):
                if "POP_JUMP" in i.opname and len(ways[c.co_qualname, c.co_firstlineno, i.offset]) < 2 and not hidden(all_[:k]):
                    line = SOURCE[i.positions.lineno - 1].strip()
                    if line not in NEVER:
                        out.append(f"{i.positions.lineno}: {line}")
    return sorted(set(out))


def grammar():
    """The tables in Blood that aren't the Python's."""
    source = Path(__file__).with_name("grammar.blood").read_text(encoding="utf-8")
    words = lambda r: " ".join(x or "-" for x in r)
    want = {
        "BEFORE": sm.PROCLITICS, "PREPOSITIONS": [(k, *v) for k, v in sm.PREP_SUFFIX_FORMS.items()], "IRREGULAR": [(k, " ".join(a), b) for k, (a, b) in sm.IRREGULAR_STEMS.items()],
        "POSSESSIVE": [(a, b, words(c)) for a, b, c in sm.NOMINAL_SUFFIXES], "NOUN_ENDINGS": [(a, b, words(c)) for a, b, c in sm.NOMINAL_ENDINGS],
        "VERB_BEGINS": [(a, b, c or "") for a, b, c in sm.VERB_PREFIXES], "VERB_ENDS": sm.VERB_SUFFIXES}
    got = {n: re.findall(r"\(([^()]*)\)", body) for n, body in re.findall(r"const (\w+): [^=]*= \[\n(.*?)\n\]", source, re.S)}
    return [n for n in set(want) | set(got) if [tuple(re.findall(r'"([^"]*)"', r)) for r in got.get(n, [])] != [tuple(r) for r in want.get(n, [])]]


def unmet():
    """The patterns of sense.blood that nothing in the lexicons or the noise has."""
    source = Path(__file__).with_name("sense.blood").read_text(encoding="utf-8")
    fixes = re.findall(r'\(r"(.*)", "(.*)"\)', source)
    out = [] if fixes == list(sm._OCR_GLOSS_FIXES) else ["the misreadings aren't the Python's"]
    texts = NOISE + [n + "word" for n in NOISE] + ["word" + n for n in NOISE]
    for t in LEXICON.glob("*.tsv"):
        texts += [x for r in t.read_text(encoding="utf-8").split("\n") if r.count("\t") > 6 for x in r.split("\t")[4:6]]
    whole = "\n".join(texts)
    for name, p in re.findall(r'\("([^"]+)", r"(.*)"\)', source):
        p = p.replace(r"\p{Lu}", "[A-Z]").replace(r"\p{Ll}", "[a-z]").replace(r"\p{L}", "[a-z]").replace(r"\p{Nd}", r"\d")
        if not re.search(p, whole, re.M):
            out.append("never found: " + name)
    return out


def differ(a, b):
    if len(a) != len(b):
        return [f"{len(a)} words in Python, {len(b)} in Blood"]
    return [f"{x}\n    {y}" for x, y in zip(a, b) if x != y]


def python(lexicon, hand, verses, near):
    an = sm.SyriacMorphAnalyzer(sm.SyriacLexicon.load_dir(lexicon, overrides_path=hand), Near(near) if near else None)
    out, seen = [], {}
    for v, t in verses:
        for w in sm.sn.tokenize_syriac_words(t):
            if near or w not in seen:
                seen[w] = an.analyze_word(w, osis=v)
            out.append(row(v, seen[w]))
    return out, an


def made(job):
    program, scratch, i, n = job
    watch()
    d = Path(scratch, f"made-{i}")
    r = random.Random(i)
    real = [w for _, t in sm.load_peshitta_tsv(NT) for w in t.split()]
    verses, near = make(d, r, real, n)
    near = near if i % 2 else None
    a, _ = python(d / "lexicon", d / "hand.tsv", verses, near)
    return f"made {i}", len(a), differ(a, blood(program, d, *(["--near", str(d / "near.tsv")] if near else []))), collections.Counter(x.split("\t")[4] for x in a), set(WENT)


def published(job):
    program, scratch, part, parts = job
    """A part of the New Testament, word by word; the first part has the report of the whole too."""
    d = Path(scratch, f"nt-{part}")
    os.makedirs(d)
    os.symlink(LEXICON, d / "lexicon")
    os.symlink(sm.DEFAULT_OVERRIDES, d / "hand.tsv")
    verses = sm.load_peshitta_tsv(NT)[part::parts]
    (d / "corpus.tsv").write_text("".join(f"{v}\t{t}\n" for v, t in verses), encoding="utf-8")
    a, an = python(d / "lexicon", d / "hand.tsv", verses, None)
    refs = [verses[k][0] for k in (0, 9, 99)]
    bad = differ(a, blood(program, d, "--report", str(d / "r.json"), "--verses", ",".join(refs), "--top", "30"))
    cache = {}
    slow = an.analyze_word
    an.analyze_word = lambda w, **k: cache.get(w) or cache.setdefault(w, slow(w, **k))
    want = sm.json.dumps(sm.evaluate_corpus(an, verses, refs, top_n=30), ensure_ascii=False, indent=2) + "\n"
    if want != (d / "r.json").read_text(encoding="utf-8"):
        (d / "want.json").write_text(want, encoding="utf-8")
        bad.append(f"the report differs: {d}/want.json and r.json")
    return f"nt {part}", len(a), bad, collections.Counter(x.split("\t")[4] for x in a), set()


def main():
    program, scratch = (os.path.abspath(p) for p in sys.argv[1:3])
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 3000
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    wrong = [f"not the Python's: {n}" for n in grammar()] + unmet()
    went = set()
    failed = False
    with ProcessPoolExecutor(4) as ex:
        jobs = [ex.submit(published, (program, scratch, k, 4)) for k in range(PARTS)] + [ex.submit(made, (program, scratch, i, n)) for i in range(6)]
        for j in jobs:
            name, count, bad, kinds, ways = j.result()
            went |= ways
            print(f"{name}: {count} words, {len(bad)} differ {dict(kinds)}", flush=True)
            for x in bad[:4]:
                print("  " + x)
            failed |= bool(bad)
    wrong += [f"went one way only, {x}" for x in one_way(went)]
    for x in wrong:
        print(x)
    return failed or bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
