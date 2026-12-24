#!/usr/bin/env python3
"""The Latin dictionaries' links in Python and in Blood: every field of every entry, and the three files the build writes, to the byte.

  python3 -I blood/latin/compare_links.py PROGRAM INPUTS SCRATCH [ROUNDS] [--part]

INPUTS holds what pipelines/latin-vulgate/lexicon/fetch.py downloads. First everything, as published (--part leaves it out: two minutes); then ROUNDS of a part of both books, damaged,
against a part of the bank and mostly without the decisions made by hand, which otherwise hide what the matcher would choose; then made words, for
the keys alone. Agreement says nothing of a rule nothing needed, so the tables of rules must be the Python's, and each choice the Python makes must
have gone both ways."""
import collections
import csv
import json
import os
import random
import re
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parents[2]
HERE = ROOT / "pipelines/latin-vulgate/lexicon"
sys.path[:0] = [str(HERE), str(ROOT / "blood")]
import build as B  # noqa: E402
import corrections as C  # noqa: E402
import dictionary as D  # noqa: E402
import lila as L  # noqa: E402
import match as M  # noqa: E402
import normalize as N  # noqa: E402
from both_ways import WENT, one_way, watch  # noqa: E402

BANK = "LiLa_Lemma-Bank-V1.2.zip"
WATCHED = [N._fold, N.split_homograph, N.skeleton, N.expand_alt, N._common_suffix, L.infl_class, L._curie, L.items_from, L.Bank.build.__func__, L.Bank.lemma_of, D.pos_from_word, D.genders_from, D.classify_itype,
           D._head_elements, D._early_elements, D._sense_lead_label, D._head_text, D._first_gloss, D.entry_from_element, M.fit, M._same_lemma, M._decide, M._best_per_item, M._soft_edit1, M._soft, M.respellings, M._similar] + [
    getattr(M.Matcher, n) for n in ("_scored", "exact_candidates", "variant_candidates", "fuzzy_candidates", "link", "exact_or_variant", "link_all", "_link_group")]
# Choices that can't go the other way, by the line they stand in: how many, and why.
NEVER = {
    'if _ADJ12.match(", ".join(tokens[:2])) or plain in {"a um", "a, um"}:': (1, "the pattern has both already"),
    'if len(g) > 1 or g == "is":': (1, "is has two letters"),
    'if m and (re.search(r"\\bpart\\b", mood.lower()) or m):': (1, "m again"),
    "if iid is None:": (1, "it stops the build"),
    'elif not e.proper and i.pos == "proper_noun" and e.pos != "proper_noun":': (1, "a proper noun begins with a capital"),
    'if e.pos == "verb" and i.pos == "verb" and i.infl:': (1, "a verb fits verbs alone, and what doesn't fit is out by then"),
    "if i.id in seen:": (1, "the bank's lists have each item once"),
    "exclude = exclude or set()": (1, "nothing is ever excluded"),
    "cands = [c for c in cands if c.item.id not in exclude]": (1, "nothing is ever excluded"),
    "iid = best[k] if best else None": (1, "leaving all without a lemma is always a way"),
    "if t != n and len(t) >= 3:": (2, "every rule changes a word of four letters or more, and takes one letter at most"),
    'has_sense_text = any(s.tag == "sense" and len(" ".join(_text(s).split())) > 40 for s in el.iter("sense"))': (1, "only senses are gone through"),
    "if a == b or abs(len(a) - len(b)) > 1:": (1, "the same spelling is found by its skeleton before"),
    'return extra == "h" or (extra in "aeiou" and any(c in "aeiou" for c in beside))': (1, "a skeleton has no h, so such a word is found by it before"),
    "if score > best_score or (score == best_score and best is not None and abs(len(h) - cut - len(tail)) < abs(len(h) - best - len(tail))):": (1, "the first place scores above none"),
}


def entries_of(d, fixes):
    return [e for s, f in B.SOURCES.items() for e in D.read_entries(d / f, s, fixes=fixes)]


def cells(e):
    return [e.id, e.key, e.headword, "" if e.homograph is None else str(e.homograph), e.pos or "", e.cls or "", "".join(sorted(e.genders)), " ".join(e.alts), "deponent" if e.deponent else "", e.of or "",
            e.see or "", e.kind, e.gloss, "bare" if e.bare else "", " ".join(e.corrected), e.norm, "name" if e.proper else ""]


def both(program, inputs, hand, out):
    """Runs the two; what differs."""
    for d in ("a", "b"):
        os.makedirs(out / d)
    fixes = C.load(hand / "corrections.tsv")
    B.HERE = hand.parent
    bank = L.Bank.build(L.read_zip(inputs / BANK, fixes=fixes, strict=True))
    entries = entries_of(inputs, fixes)
    links = M.Matcher(bank, B.read_overrides(), B.read_held()).link_all(entries)
    B.write_links(out / "a/links.tsv", links)
    B.write_review(out / "a/review.tsv", links)
    (out / "a/stats.json").write_text(json.dumps(B.stats(links), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    args = ["--inputs", str(inputs), "--decisions", str(hand)]
    p = subprocess.run([program, "links", *args, "--out", str(out / "b")], capture_output=True, text=True)
    q = subprocess.run([program, "entries", *args], capture_output=True, text=True)
    if p.returncode or q.returncode:
        return len(entries), {}, [p.stderr + q.stderr]
    bad = []
    got = list(csv.reader(q.stdout.split("\n")[:-1], delimiter="\t"))
    for e, y in zip(entries, got):
        x = cells(e)
        if x != y:
            bad.append(f"{x}\n    {y}")
    if len(got) != len(entries):
        bad.append(f"{len(entries)} entries in Python, {len(got)} in Blood")
    for f in ("links.tsv", "review.tsv", "stats.json"):
        a, b = ((out / d / f).read_text(encoding="utf-8").split("\n") for d in "ab")
        bad += [f"{f}: {x}\n    {y}" for x, y in zip(a, b) if x != y] or ([f"{f}: another length"] if len(a) != len(b) else [])
    return len(entries), collections.Counter(k.stage + (" " + k.reason if k.reason else "") for k in links), bad


ENDINGS = ["ae", "i", "ii", "ei", "ūs", "us", "is", "e", "a, um", "ĕra, ĕrum", "ntis", "āvi, ātum, 1", "2", "ēre", "x, ēre", "x, ĕre", "āre, x", "x, īre", "x, āri", "fui, esse", "ivi, ire", "ĭri", "ea, id", "indecl.", "ĕri", "bri", "orum", "arum",
           "es", "is, e", "entis", "ātis", "ōnis", "", ",.", "o", "3", "n", "um, a", "a", "x, i", "1.", "a, um, x"]
PARTS = ["adj.", "adv.", "v. a.", "v. dep. n.", "subst.", "prep.", "conj.", "interj.", "pron.", "part.", "num. adj.", "P. a.", "n.", "x", "Adj. num.", "praep.", "verb"]
GENDERS = ["m.", "f.", "n.", "comm.", "com.", "m. and f.", "x", "masc.", "f. n."]
HEADS = ["({})", "{} or {}x", "{}, or {}us", "{} (-ius)", "{} (inr-, {}a)", "{} or VI", "{} - {}", "{} and {}", "({}", "{})", "{},", "{} (a, b or c)", "-", "{}-", "{} (x) or y", "A", "Ab", "Ærō", "{},;", "or {}", "{} (a, {}b)", "{} (,a)", "{} (-aa, x, )"]
SAID = ["= {}, q. v.", "v. {}", " v. 2. {}", "see {}", "Part. of {}", "P. a. from {}", "Part. perf. of {}, x", "part. of", "adv. x", " x" * 120, "(= {})", "é ", "Part. ", "P. of x", "= ^_", "<sense>" + "word " * 9 + "</sense> v. {}", "<etym><sense>x</sense></etym> see {}"]


def damage(text, tag, r, share, names, doubles):
    """A part of a book's entries, some of them changed."""
    out = []
    for m in re.finditer(rf"<{tag}\b.*?</{tag}>", text, re.S):
        if r.random() > share:
            continue
        s = m[0]
        name = r.choice(names)

        def one(t, new, extra=""):
            nonlocal s
            s, n = re.subn(rf"(<{t}\b[^>]*>).*?(</{t}>)", lambda k: k[1] + new + k[2], s, count=1, flags=re.S)
            if not n and extra:
                s = s.replace("</orth>", f"</orth>, <{t}>{new}</{t}>", 1)
        x = r.random()
        if x < .10:
            one("itype", r.choice(ENDINGS), "yes")
        elif x < .15:
            one("pos", r.choice(PARTS), "yes")
        elif x < .20:
            one("gen", r.choice(GENDERS), "yes")
        elif x < .32:
            one("orth", r.choice(HEADS).format(name, name))
        elif x < .40:   # misspelt a little
            k = re.search(r"<orth\b[^>]*>([^<]*)", s)
            if k and len(k[1]) > 2 and "&" not in k[1]:
                w, i = k[1], r.randrange(len(k[1]))
                w = r.choice([w[:i] + r.choice("aeioubcdghmnpstx") + w[i + 1:], w[:i] + w[i + 1:], w[:i] + r.choice("aeiouhn") + w[i:], w[:i] + w[i:i + 1] + w[i:], w.replace("e", "i"), w[0].swapcase() + w[1:]])
                s = s[:k.start(1)] + w + s[k.end(1):]
        elif x < .48:   # only a pointer, or a part of another
            s = re.sub(rf"(<{tag}\b[^>]*>).*", lambda k: k[1], s, flags=re.S) + f"<orth>{r.choice([name, name[:-1] + 'x', 'Aba'])}</orth>" + r.choice(["", ", ", " <mood>Part.</mood> ", "<mood>part.</mood>", "<pos></pos>", "<gen></gen>"]) + r.choice(SAID).format(r.choice([name, r.choice(names)])) + f"</{tag}>"
        elif x < .52:
            s = re.sub(r"<sense\b[^>]*>", lambda k: k[0] + r.choice(["<hi rend=\"ital\">conj.</hi> ", "<hi rend=\"ital\">x</hi>", " y <hi>adv.</hi>", "<hi rend=\"ital\"></hi>", "<tr> </tr>"]), s, count=1)
        elif x < .55:
            s = re.sub(r"<(itype|gen|pos|orth)\b.*?</\1>", "", s, flags=re.S)
        elif x < .58:
            s = s.replace(f"<{tag} ", f"<{tag} n=\"{r.choice(['1', '2', '3', 'x', '0'])}\" ", 1) if " n=" not in s.split(">")[0] else s
        elif x < .61:
            s = re.sub(r"type=\"[^\"]*\"", r.choice(["type=\"spur\"", ""]), s, count=1)
        elif x < .63:
            s = re.sub(r"key=\"[^\"]*\"", r.choice(["", "key=\"12\"", "key=\"\"", f"key=\"{N.norm(name)}2\""]), s, count=1)
        out.append(s)
        if x > .97:   # the same word some times over, numbered: homographs, most of a word the bank has more than once
            name = r.choice(doubles)
            for n in range(1, r.choice([3, 3, 4, 5, 8, 8, 10])):
                e = f"<{tag} key=\"{name}{n}\"><orth>{r.choice([name, name, name.capitalize()])}</orth>, <itype>{r.choice(ENDINGS)}</itype>" + r.choice(["", f"<gen>{r.choice(GENDERS)}</gen>", f"<pos>{r.choice(PARTS)}</pos>"])
                out.append(e + f" <sense><hi rend=\"ital\">word</hi></sense></{tag}>")
        elif x > .965:
            out += [re.sub(r"key=\"([^\"0-9]*)[0-9]*\"", lambda k: f"key=\"{k[1]}{n}\"", s, count=1) for n in range(2, r.choice([3, 4, 5, 7, 8, 10]))]
    return "<?xml version=\"1.0\"?>\n<!DOCTYPE x [<!ENTITY a \"b>\">]>\n<x><!-- a note -->\n" + "\n".join(out) + "\n</x>\n"


def make(inputs, d, i):
    """A part of the books and of the bank, damaged, in d/in, with decisions in d/hand/data."""
    r = random.Random(i)
    os.makedirs(d / "in")
    os.makedirs(d / "hand/data")
    with zipfile.ZipFile(inputs / BANK) as z:
        whole = z.read(next(n for n in z.namelist() if n.endswith("/rdf/lemmaBank.ttl"))).decode("utf-8")
    first, *rest = whole.split("\n\n")
    kept = [first] + [s for s in rest if r.random() < (.05 if i % 2 else .15)]
    by_name = {s.split(" ", 1)[0].strip(): s for s in rest}
    there = {s.split(" ", 1)[0].strip() for s in kept}
    for s in kept:   # and what each is filed under, which this comes to in turn
        for p in re.findall(r"lila\w+:\d+", "".join(re.findall(r"lila:isHypolemma([^;]*)", s))):
            if p not in there:
                there.add(p)
                kept.append(by_name[p])
    for k in range(1, len(kept)):   # some with other grammar, some twice under other numbers
        x = r.random()
        if x < .03:
            kept[k] = re.sub(r"lila:hasPOS\s+lila:\w+", "lila:hasPOS lila:" + r.choice(list(L.POS)), kept[k])
        elif x < .05:
            kept[k] = re.sub(r"lila:hasInflectionType\s+lila:\w+", "lila:hasInflectionType lila:" + r.choice(["i", "p", "n", "n6", "n7e", "v5r", "v6", "v1d", "n2ne", "vx", "v3r", "v9"]), kept[k])
        elif x < .11:   # something left out, or said otherwise
            lines = kept[k].split("\n")
            if len(lines) > 3:
                del lines[r.randrange(1, len(lines) - 1)]
            kept[k] = "\n".join(lines)
        elif x < .13:
            kept[k] = re.sub(r'(rdfs:label|ontolex:writtenRep)(\s+)"[^"]*"', lambda m: f'{m[1]}{m[2]}"{r.choice(["", "12", "x^", "Abc"])}"', kept[k], count=1)
        elif x < .15:
            kept[k] = re.sub(r"(lila:hasGender\s+)lila:\w+", r"\1lila:common , lila:neuter", kept[k])
        elif x < .17:
            kept[k] = re.sub(r"(lila:isHypolemma\s+)lila\w+:\d+", lambda m: m[1] + r.choice(["lila:none", "lilaLemma:x", kept[k].split(" ", 1)[0]]), kept[k])
        elif x < .23 and "isHypolemma" in kept[k]:   # filed under itself
            kept[k] = re.sub(r"(lila:isHypolemma\s+)lila\w+:\d+", lambda m: m[1] + kept[k].split(" ", 1)[0], kept[k])
        elif x < .24:
            kept[k] = re.sub(r"(lila:lemmaVariant\s+)lila\w+:\d+", r"\1lilaBase:4 , lilaLemma:1", kept[k])
        elif x < .19:
            kept.append(re.sub(r"^(lila\w+:)(\d+)", r"\g<1>9999\g<2>", kept[k]))
    doubles = []
    for k in r.sample([k for k in range(1, len(kept)) if re.match(r"lilaLemma:\d", kept[k]) and re.search(r'writtenRep\s+"[a-z]{3,}"', kept[k])], 60):
        doubles.append(re.search(r'writtenRep\s+"([a-z]+)"', kept[k])[1])
        form, home = doubles[-1], kept[k].split(" ", 1)[0]
        if r.random() < .5:   # and a form filed under it, or a verb without its inflection
            kept.append(f'lilaIpoLemma:7788{home[10:]}  a  lila:Hypolemma ;\n  rdfs:label "{form}" ;\n  lila:hasInflectionType lila:n6 ;\n  lila:hasPOS lila:adjective ;\n  lila:isHypolemma {home} ;\n  ontolex:writtenRep "{form}" .')
        else:
            kept.append(f'lilaLemma:7799{home[10:]}  a  lila:Lemma ;\n  rdfs:label "{form}" ;\n  lila:hasPOS lila:verb ;\n  ontolex:writtenRep "{form}" .')
        for n in range(r.choice([1, 1, 2, 3])):   # once more, as another word or as the same
            s = re.sub(r"^(lila\w+:)(\d+)", rf"\g<1>7{n}77\g<2>", kept[k])
            if r.random() < .6:
                s = re.sub(r"lila:hasPOS\s+lila:\w+", "lila:hasPOS lila:" + r.choice(["noun", "verb", "adjective", "adverb"]), s)
            kept.append(re.sub(r"\n\s+lila:hasInflectionType[^\n]*", "", s) if r.random() < .3 else s)
    with zipfile.ZipFile(d / "in" / BANK, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("top/rdf/lemmaBank.ttl", "\n\n".join(kept))
    names = r.sample(re.findall(r'rdfs:label\s+"([^"]+)"', "\n".join(kept)), 2000)
    for s, f in B.SOURCES.items():
        text = (inputs / f).read_text(encoding="utf-8")
        (d / "in" / f).write_text(damage(text, "entryFree" if s == "ls" else "entry", r, .04 if s == "ls" else .06, names, doubles), encoding="utf-8")
    ids = [e.id for e in entries_of(d / "in", [])]
    bank = re.findall(r"^lilaLemma:(\d+)", "\n".join(kept), re.M)
    hand = d / "hand/data"
    hand.joinpath("corrections.tsv").write_text("\t".join(C.COLUMNS) + "\n", encoding="utf-8")
    hand.joinpath("overrides.tsv").write_text("# by hand\nentry\tlila\n" + "".join(f"{x}\t{r.choice(['-', 'lemma:' + r.choice(bank)])}\n" for x in r.sample(ids, 30)), encoding="utf-8")
    hand.joinpath("council.tsv").write_text("entry\tnote\tstatus\n" + "".join(f"{x}\t\"a \"\"b\"\"\"\t{r.choice(['unresolved', 'agreed'])}\n" for x in r.sample(ids, 60)), encoding="utf-8")


def damaged(job):
    program, inputs, scratch, i = job
    watch(WATCHED)
    d = Path(scratch, f"part-{i}")
    make(inputs, d, i)
    n, stages, bad = both(program, d / "in", d / "hand/data", d)
    return f"part {i}", n, stages, bad, set(WENT)


def everything(job):
    program, inputs, scratch, _ = job
    return ("all", *both(program, inputs, HERE / "data", Path(scratch, "all")), set())


def keys(job):
    """The keys of made words, and one spelling made whole after another."""
    program, _, scratch, i = job
    watch(WATCHED)
    r = random.Random(i)
    pieces = [a for a, _ in N._ASSIMILATION] + [a for a, _ in N._GREEK] + list("aeioubcdfghlmnpqrstvxyzjkwAEIOUJV") + ["ă", "ē", "ĭ", "ō", "ў", "ӯ", "æ", "œ", "Æ", "Œ", "ĳ", "ꝑ", "ſ", "ß", "ﬁ", "ı", "aë", "oē", "Aĕ", "ae", "oe", "^", "_", "̆", "̈", "-", " ", "1", "23", ".", "tt", "é"]
    lines = []
    for _ in range(12000):
        w = "".join(r.choice(pieces) for _ in range(r.randrange(1, 7)))
        k = r.randrange(len(w) + 1)
        lines.append(w + " " + r.choice(["-" + w[k:], w[:k] + "-", "-" + r.choice(pieces) + w[k:], w[:k] + r.choice(pieces) + "-", "-", "- -", r.choice(pieces), "-us", "in-", w + "x-"]) + r.choice(["", "", " ", "2"]))
    f = Path(scratch, "words.txt")
    f.write_text("\n".join(lines), encoding="utf-8")
    want = []
    for s in lines:
        w, n = N.split_homograph(s)
        two = " ".join(s.split()).split(" ")
        want.append("\t".join([N.norm(s), N.skeleton(s), N.strip_marks(s), w, "" if n is None else str(n), (N.expand_alt(two[0], two[1]) or "") if len(two) > 1 else ""]))
    got = subprocess.run([program, "forms", str(f)], capture_output=True, text=True).stdout.split("\n")[:-1]
    return "keys", len(lines), {}, [f"{x!r}: {a!r}\n    {b!r}" for x, a, b in zip(lines, want, got) if a != b] + ([] if len(got) == len(want) else ["another length"]), set(WENT)


def tables():
    """The tables of rules in Blood that aren't the Python's."""
    source = {f: (Path(__file__).with_name(f + ".blood")).read_text(encoding="utf-8") for f in ("form", "bank", "entry", "links", "tree")}

    def rows(f, name):
        body = re.search(rf"const {name}: [^=]*= \[(.*?)\n?\]\n", source[f], re.S)[1]
        return [tuple(a if a else b for a, b in re.findall(r'"((?:[^"\\]|\\.)*)"|([\d.]+|true|false)(?=,|$)', re.sub(r'(^|(?<= ))r"', '"', x))) for x in re.findall(r"\(((?:r?\"(?:[^\"\\]|\\.)*\"|[^()\"])*)\)", body)]
    noun = {"noun", "proper_noun", None}
    want = {
        ("form", "ASSIMILATED"): set(N._ASSIMILATION), ("form", "GREEK"): list(N._GREEK), ("bank", "POS"): list(L.POS.items()),
        ("links", "FITS"): [(a, b, str(w)) for a, x in M._POS_OK.items() for b, w in x.items()],
        ("links", "RESPELL"): [(a, b, c, "true" if d == noun else "false") for a, b, c, d in M._RESPELL]}
    bad = [f"{n} isn't the Python's" for (f, n), w in want.items() if (set(rows(f, n)) if isinstance(w, set) else rows(f, n)) != w]
    pos = dict(rows("entry", "PATTERNS"))
    if [(pos[n], p) for n, p in rows("entry", "PARTS")] != D._POS_WORDS:
        bad.append("PARTS isn't the Python's")
    if {frozenset(p) for p in re.findall(r'"(\w\w)"', re.search(r"fn soft\(.*?\n}", source["links"], re.S)[0])} != M._SOFT_PAIRS:
        bad.append("the soft pairs aren't the Python's")
    return bad


def main():
    if sys.argv[1] == "make":   # for compare_map.py: a damaged part, and the Python's links of it
        inputs, d = Path(sys.argv[2]), Path(sys.argv[3])
        make(inputs, d, int(sys.argv[4]))
        bank = L.Bank.build(L.read_zip(d / "in" / BANK, fixes=[], strict=True))
        B.write_links(d / "links.tsv", M.Matcher(bank).link_all(entries_of(d / "in", [])))
        return 0
    program, inputs, scratch = (Path(os.path.abspath(p)) for p in sys.argv[1:4])
    rounds = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    wrong = tables()
    went = set()
    failed = False
    with ProcessPoolExecutor(3) as ex:
        jobs = [ex.submit(keys, (program, inputs, scratch, 0))] + ([ex.submit(everything, (program, inputs, scratch, 0))] if "--part" not in sys.argv else []) + [ex.submit(damaged, (program, inputs, scratch, i)) for i in range(rounds)]
        for j in jobs:
            name, n, stages, bad, ways = j.result()
            went |= ways
            print(f"{name}: {n}, {len(bad)} differ {dict(stages)}", flush=True)
            for x in bad[:5]:
                print("  " + x[:600])
            failed |= bool(bad)
    wrong += [f"went one way only, {x}" for x in one_way(went, WATCHED, NEVER)]
    for x in wrong:
        print(x)
    return failed or bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
