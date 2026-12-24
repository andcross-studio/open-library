#!/usr/bin/env python3
"""The Latin for each Strong's number, in Python and in Blood: the five files the build writes, to the byte.

  python3 -I blood/latin/compare_map.py PROGRAM INPUTS LINKS TEXTS SCRATCH [ROUNDS] [--part]

INPUTS and LINKS are the Latin lexicon's (compare_links.py), TEXTS holds what pipelines/latin-vulgate/strongs-align/fetch.py downloads. First
everything, as published (--part leaves it out: the Python takes twelve minutes); then ROUNDS of a few chapters with damaged lexicons, dictionaries,
verses and rulings; then the similarity of made words. As in compare_links.py, each choice the Python makes must have gone both ways."""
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
HERE = ROOT / "pipelines/latin-vulgate/strongs-align"
sys.path[:0] = [str(HERE), str(ROOT / "blood")]
import align as AL  # noqa: E402
import bible as B  # noqa: E402
import build as BU  # noqa: E402
import decide as DC  # noqa: E402
import gloss as GL  # noqa: E402
import latin as LT  # noqa: E402
import whitaker as W  # noqa: E402
import corrections as C  # noqa: E402  (the Latin lexicon's)
from both_ways import WENT, one_way, watch  # noqa: E402

FILES = ["map.tsv", "review.tsv", "none.tsv", "evidence.tsv", "stats.json"]
WATCHED = [AL.train, AL.align, AL._best, AL._normalize, B.parse_ref, B.strong_id, B._tahot_rows, B._form_number, B._tagnt_rows, B._usfm_verses, B.read_tvtms, B.units, B.merge_short, B.read_stepbible_lexicon, B.morph_pos, B._is_name_morph,
           B.read_lexicon_greek, B.read_bdb, B.read_lexicon_hebrew, GL.stem, GL.Vocabulary.from_meanings.__func__, GL.Vocabulary.stems, GL._content, GL.features, GL.Agreement.label.fget, GL.agree, LT._fit, W.read_dictline, W.read_inflects,
           W.read_uniques, W._gender_ok, W.fits, W._citation_infl, W.tackon, W.citation, W.Analyzer.load.__func__, W.Analyzer.analyze, W.Analyzer._is_form, W.Analyzer.lemmas, W.Analyzer.syncope, BU.make_corpus, BU.latin_english,
           DC.name_key, DC.name_similarity, DC.pos_fit, DC.is_function, DC.Candidate.gloss.fget, DC.Candidate.target.fget, DC.candidates, DC._tied, DC.decide_one, DC._name, DC._rare, DC._none_or_review, DC.mark_unresolved, DC._reason_class] + [
    getattr(LT.Lexicon, n) for n in ("nodes_of", "word_nodes", "unknown_nodes", "entries", "_follow_see", "_entry_rank", "lila_of", "name_like", "pos_of", "label")]
LIGHT = "a word that is linked and yet weighs less than half: no verse here has one, so latin_tests.blood tests it by itself"
# Choices that only the whole texts take both ways, for --part.
WHOLE = {
    "and not (len(glossed) > 1 and _tied(glossed[0], glossed[1])):": (1, "a rare number whose meaning two homographs have"),
    "hit = next((c for c in cands if c.node == o.node), None)": (1, "a ruling for a word the verses give too"),
    "if hit is None:  # a council decision for a node the alignment did not propose": (1, "the same"),
    "rivals = [m for m in best[1:] if _tied(m, lead)]": (1, "a rare number with two homographs"),
    "if rivals:": (1, "the same"),
    "if self.entry_lila.get(t) in group and t not in out[:1]:": (2, "a pointer to a variant of the same word"),
    "return [t] + [x for x in out if x != t]": (1, "the same"),
}
# Choices that can't go the other way, by the line they stand in: how many, and why.
NEVER = {
    "if self.entry_lila.get(t) in group and t not in out[:1]:": (1, "an entry never points to its own spelling"),
    'named = sorted([c for c in cands if c.gloss in ("name", "strong") and c.name_like': (1, LIGHT),
    'if _soft(lead) >= MIN_SOFT and lead.gloss in ("strong", "name") and lead.pos_fit and lead.target:': (1, LIGHT),
    'glossed = sorted([c for c in cands if c.gloss in ("strong", "name") and _soft(c) >= MIN_SOFT / 2 and c.pos_fit and c.target],': (1, LIGHT),
    "if z <= 0:": (1, "some weight is always above nothing"),
    "if z > 0:": (1, "what is counted is above nothing"),
    "if i != NULL and z > 0 and w / z >= KEEP * 10:": (1, "some weight is always above nothing"),
    "if j != NULL and z > 0 and w / z >= KEEP * 10:": (1, "some weight is always above nothing"),
    "if not w or not a:": (1, "a lemma has letters"),
    "see = lexicon.ls[e].see if e in lexicon.ls else None": (1, "entries() gives only entries there are"),
    "if num is None or B.is_filler(sid):": (1, "a mark of STEPBible's own is no number of Strong's, and is out already"),
    "return _member_key(a)[:5] == _member_key(b)[:5] and bool(a.ls) and bool(b.ls) and a.ls[0] != b.ls[0]": (1, "their keys say already that both have one"),
    "if ok and len({m.node for m in best}) > 1 and len({tuple(m.entries[:1]) for m in best}) > 1:": (1, "two are only tied if their entries differ"),
    'm.status = m.status or "rejected"': (1, "a group is judged once"),
    "if primary and not review_reason:": (1, "a reason ends the search"),
    "if accepted and not review_reason:": (1, "a reason comes only before anything is accepted"),
    "if not council_tsv.exists():": (1, "it is always there"),
    "if english is not None:": (1, "the build always gives it"),
    'label = norm(self.bank.items[node].label) if node in self.bank.items else ""': (1, "a name of the bank is in the bank"),
    'if not any(src == "ls" for _, src in got) and node in self.bank.items:': (1, "a name of the bank is in the bank"),
    "if e is None:": (1, "the links name only entries there are"),
    'return self.bank.items[node].pos == "proper_noun" or any(self.ls[e].proper for e in self.entries(node) if e in self.ls)': (1, "entries() gives only entries there are"),
    'if node.startswith("ls:") and node in self.ls:': (1, "a name of Lewis & Short is in the book"),
    "if not fits(i, e, for_citation=True) or not (e.stems[i.key - 1] or e.id == 0):": (1, "esse has its form already"),
    'if i.pos != (e.pos if e.pos != "PACK" else "PRON") or len(f) < 3 or (f[0], f[1]) not in _NOMINAL_ORDER:': (1, "an ending that fits is of the same part of speech"),
    'if e.pos == "V":': (1, "nothing else that is inflected is left"),
    "for form, pos_line, meaning in read_uniques(uniques) if uniques else ():": (1, "the build always gives it"),
    "return cls(entries, infls, dict(by_ending), dict(by_stem), uniques={k: v for k, v in uniq.items() if v},": (1, "a form is only there with a line"),
}


def python(lexicon, links, texts, hand, out):
    """The Python's own build, on other folders."""
    os.makedirs(out)
    os.environ["STRLAT_RAW"] = str(texts)
    BU.fetch.RAW, BU.LATLEX_RAW, BU.LATLEX_OUT, BU.OUT = texts, lexicon, links.parent, out
    BU.HERE = hand.parent
    BU.git_sha = lambda: ""
    sys.stdout = open(os.devnull, "w")
    try:
        BU.main([])
    finally:
        sys.stdout = sys.__stdout__


def blood(program, lexicon, links, texts, hand, decisions, out):
    p = subprocess.run([program, "map", "--inputs", str(lexicon), "--decisions", str(decisions), "--links", str(links), "--texts", str(texts), "--rulings", str(hand), "--out", str(out)], capture_output=True, text=True)
    return p.stderr if p.returncode else ""


def differ(a, b):
    bad = []
    for f in FILES:
        x, y = ((d / f).read_text(encoding="utf-8").split("\n") for d in (a, b))
        bad += [f"{f}: {p}\n    {q}" for p, q in zip(x, y) if p != q] + ([f"{f}: {len(x)} lines in Python, {len(y)} in Blood"] if len(x) != len(y) else [])
    return bad


def everything(job):
    program, lexicon, links, texts, scratch, _ = job
    watch(WATCHED)
    d = Path(scratch, "all")
    os.makedirs(d)
    shutil.copy(links, d / "links.tsv")
    python(lexicon, d / "links.tsv", texts, HERE / "data", d / "a")
    said = blood(program, lexicon, d / "links.tsv", texts, HERE / "data", ROOT / "pipelines/latin-vulgate/lexicon/data", d / "b")
    return "all", [said] if said else differ(d / "a", d / "b"), json.loads((d / "a/stats.json").read_text()), set(WENT)


def damaged(job):
    program, lexicon, _, texts, scratch, i = job
    watch(WATCHED)
    r = random.Random(i)
    d = Path(scratch, f"part-{i}")
    os.makedirs(d / "texts")
    subprocess.run([sys.executable, "-B", "-I", str(ROOT / "blood/latin/compare_links.py"), "make", str(lexicon), str(d), str(100 + i)], check=True)
    C.load = lambda *a: []
    with zipfile.ZipFile(d / "in/LiLa_Lemma-Bank-V1.2.zip", "a") as z:   # two compounds, one a noun there
        name = z.namelist()[0]
        bank = z.read(name).decode("utf-8")
    with zipfile.ZipFile(d / "in/LiLa_Lemma-Bank-V1.2.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, bank + "".join(f'\n\nlilaLemma:{9999990 + k} a lila:Lemma ; rdfs:label "{w}" ; lila:hasPOS lila:{p} ; ontolex:writtenRep "{w}" .' for k, (w, p) in enumerate([("unusquisque", "noun"), ("unusquisque", "pronoun"), ("unaquaeque", "noun")])) + "\n")
    t = d / "texts"
    for f in os.listdir(texts):
        if f.endswith((".md", "LICENCE.txt")):
            continue
        shutil.copy(texts / f, t / f)
    # a few chapters
    books = r.sample([("MAT", "Mat"), ("JHN", "Jhn"), ("ROM", "Rom"), ("PSA", "Psa"), ("GEN", "Gen"), ("LEV", "Lev"), ("DAN", "Dan"), ("NEH", "Neh"), ("JUD", "Jud"), ("1CH", "1Ch")], 6)
    names = "|".join(b for _, b in books)
    for f in sorted(t.glob("ta*.txt")):
        rows = [x for x in f.read_text(encoding="utf-8-sig").split("\n") if re.match(rf"({names})\.\d\.", x)]
        out = []
        for x in rows:
            c = x.split("\t")
            y = r.random()
            if ".3." in c[0] and len(c) > 4:   # a chapter with no numbers
                c[3] = c[4] = ""
            elif y < .02:
                c[0] = r.choice([c[0].replace("=L", "=K"), c[0].replace("=L", "=Q"), c[0].replace("#", "(2.3)#"), c[0].split("#")[0], c[0].replace("=", ""), c[0].replace(".", ":")])
            elif y < .04 and len(c) > 4:
                c[3], c[4] = r.choice([("G0026=N", "{H0430G}"), ("G1722+G3588=x", "H9003/{H7225G}\\H9016"), ("", ""), ("x", "x"), ("G99999=N", "H8999/H9999"), ("G1", "H1")])
            elif y < .06 and len(c) > 12:
                c[1], c[12] = r.choice([("ἐστί (esti)", "G2076"), ("ἵνα (hina)", "G3363"), ("ὑμῖν", "G5213, G5209"), ("τι", "G5213"), ("", "G2076"), ("ἐστίν", "G2076"), ("ἔστω", "G2076"), ("x", "G99999"), ("x", "x"), ("χ", "G3203")])
            elif y < .065:
                c = c[:r.choice([1, 3, 4])]
            out.append("\t".join(c))
        f.write_text("\ufeff" + "\n".join(out) + "\n", encoding="utf-8")
    # their Latin, a verse sometimes gone, cut or run into the next
    with zipfile.ZipFile(texts / "latVUC_usfm.zip") as z:
        usfm = {n: z.read(n).decode("utf-8-sig") for n in z.namelist() if n.endswith(".usfm") and n[3:6] in [b for b, _ in books]}
    with zipfile.ZipFile(t / "latVUC_usfm.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("copr.htm", "x")
        z.writestr("99-XXX.usfm", "no book\n\\c 1\n\\v 1 nihil")
        for n, s in usfm.items():
            first = re.split(r"(?=\\c 1[0-9]\b)", s)[0]
            chapter, dry = [0], r.choice([0, 2])

            def change(m):
                y = r.random()
                w = m[2].split(" ")
                if int(m[1].split()[1]) > 30 or chapter[0] == dry:   # verses with no words
                    return m[1] + "\n"
                if y < .03:
                    return ""
                if y < .06:
                    return m[1] + " ".join(w[:2]) + "\n"
                if y < .08:
                    return m[1] + "\\f + \\ft et deus\\f* \\w " + m[2] + " \\w* verbum\\qs*Sela \\nd Dominus\\nd*\n"
                if y < .2:   # of any length, for the limits a verse is joined to the next by
                    return m[1] + " ".join(r.choice(WORDS + w) for _ in range(r.randrange(1, 50))) + "\n"
                if y < .4:
                    k = r.randrange(len(w))
                    x = r.choice(WORDS)
                    w[k] = x if r.random() < .5 else w[k] + r.choice(["que", "ne", "ve", "cum", "x"])
                    return m[1] + " ".join(w)
                return m[0]
            z.writestr(n, "\ufeff" + "".join(re.sub(r"(\\v \d+ )([^\\]*)", change, x) for x in turned(re.split(r"(?=\\c \d)", first), chapter)))
        z.writestr("98-YYY.usfm", "\\id YYY\n\\c 1\nno verse")
    # numbers, WORDS and rulings
    s = (t / "whitaker-DICTLINE.GEN").read_text(encoding="latin-1").split("\n")
    line = lambda stem, gram, meaning: f"{stem:19}{stem:19}{stem:19}{stem:19}{gram:24}X X X A O {meaning}"
    out = [line("first", "N      1 1 F T", "| of nothing"), line("xenauiss", "N      3 1 F T", "a made word"), line("n", "N", "noun"), line("n", "N      x 1 F", "noun"), line("n", "N      3 1", "noun"), line("n", "N      3 1 M", "noun"),
           line("v", "V      1 1", "verb"), line("aq", "N      1 1 X T", "water"), line("qu", "PRON   1 0 X", "(w/-cumque) not alone"), *(line("qu", "PACK   1 0 INDEF", f"(w/-{x}) any {x}") for x in TACKONS), line("qu", "PACK   8 8 X", "(w/-dam) of no class")]
    for x in s:
        y = r.random()
        if y < .3:
            continue
        if y < .32 and len(x) > 110:
            x = r.choice([x[:110] + "|" + x[110:], x[:76] + "N      9 9 X N        X X X A O " + x[110:], x[:76] + "N      3 1 C P        X X X A O " + x[110:], x[:76] + "ADJ    0 0 X          X X X A O " + x[110:], x[:76] + "ADV    X              X X X A O " + x[110:], x[:76] + "N      2 1 N N        X X X A O " + x[110:],
                          x[:76] + "V      3 1 PERFDEF    X X X A O " + x[110:], x[:76] + "V      1 1 IMPERS     X X X A O " + x[110:], x[:76] + "NUM    1 1 CARD       X X X A O " + x[110:], x[:76] + "INTERJ                X X X A O " + x[110:], x[:76] + "PACK   1 0 INDEF      X X X A O (w/-que) " + x[110:], x[:76] + "XX     X              X X X A O x", x[:100], ""])
        out.append(x)
        if y > .995 and len(x) > 110:
            out.append(x[:110].rstrip("\r") + " | another sense of it")
    (t / "whitaker-DICTLINE.GEN").write_text("\n".join(out), encoding="latin-1")
    with open(t / "whitaker-INFLECTS.LAT", "a", encoding="latin-1") as f:
        f.write("\nX 1\n-- note\nN 2 1 NOM 1 1 zq X A\nN 1 1 NOM S Q 1 1 zz X Z\nADJ 1 1 NOM S M 1 1 zw X Z\nNUM 1 1 NOM S M 1 1 zv X A\nV 1 1 PRES ACTIVE 1 1 zu X A\nV 1 1 PRES ACTIVE IND 0 S 1 1 zt X A\n")
    with open(t / "whitaker-UNIQUES.LAT", "a", encoding="latin-1") as f:
        f.write("-- note\n \nx\nV\nbe\nxyz\nN      3 1 NOM S M T X\nnothing at all\nvolo\nV      9 9 X\nwant\nw\nV x 1\nz\n")
    # what the languages' numbers say of themselves
    for f in ("tbesg.txt", "tbesh.txt"):
        rows = (t / f).read_text(encoding="utf-8-sig").split("\n")
        for k, x in enumerate(rows):
            c = x.split("\t")
            if len(c) > 6 and r.random() < .4:
                c[5] = r.choice(["N:N-M-P", "G:N-F", "H:Adv", "G:V/G:N", "x", "", "G:PREP", "A:DemP", "G:PRT", "G:INJ", "G:A"])
                c[6] = r.choice([c[6], "", "love", "house, king", "who", "sincerity; truth"])
                rows[k] = "\t".join(c if r.random() < .9 else c[:r.choice([6, 7])])
        (t / f).write_text("\ufeff" + "\n".join(rows), encoding="utf-8")
    s = (t / "strongsgreek.xml").read_text(encoding="utf-8")
    (t / "strongsgreek.xml").write_text(re.sub(r"<(greek|kjv_def|strongs_def)\b[^>]*?(/>|>.*?</\1>)", lambda m: "" if r.random() < .02 else m[0], s, flags=re.S), encoding="utf-8")
    s = (t / "oshb-HebrewStrong.xml").read_bytes().decode("utf-8")
    s = re.sub(r' (xlit|xml:lang)="[^"]*"', lambda m: "" if r.random() < .03 else m[0], s)
    s = re.sub(r"(<w pos[^>]*>)[^<]*(</w>)", lambda m: m[1] + m[2] if r.random() < .02 else m[0], s)
    s = re.sub(r"<(w|meaning|usage)\b[^>]*>[^<]*</\1>", lambda m: "" if r.random() < .01 else m[0], s)
    (t / "oshb-HebrewStrong.xml").write_bytes(re.sub(r'<w pos="[^"]*"', lambda m: r.choice(['<w pos="n-pr-m"', "<w", m[0]]) if r.random() < .25 else m[0], s).encode("utf-8"))
    s = (t / "oshb-LexicalIndex.xml").read_text(encoding="utf-8")
    (t / "oshb-LexicalIndex.xml").write_text(re.sub(r'(<xref )([^>]*)(/>)', lambda m: r.choice([m[1] + x + m[3] for x in (m[2], 'strong="430"', 'bdb="a.aa.aa"', 'strong="x7225" bdb="nosuch"')] + [""]) if r.random() < .05 else m[0], s), encoding="utf-8")
    with open(t / "tvtms.txt", encoding="utf-8-sig") as f:
        s = f.read()
    s = s.replace("#DataStart(Expanded)", "#DataStart(Expanded)\nLatin\tGen.1:1\nLatin+x\tnone\tGen.1:2\nLatin\tGen.1:5\tGen.1:6\nLatin2\tGen.1:7\tGen.1:9\nHebrew\tPsa.3:Title\tPsa.3:1.2\nLatin\tMat.2:3\tMat.2:4\nLatin\tMat.2:3\tMat.2:5" + "".join(f"\nLatin\t{b}.2:{v}\t{b}.2:{w}" for _, b in books for v in (6, 7) for w in (6, 7)), 1)
    (t / "tvtms.txt").write_text(s, encoding="utf-8")
    hand = d / "rulings/data"
    os.makedirs(hand)
    entries = [x["entry"] for x in csv.DictReader(open(d / "links.tsv", encoding="utf-8"), delimiter="\t")]
    linked = [x["lila"] for x in csv.DictReader(open(d / "links.tsv", encoding="utf-8"), delimiter="\t") if x["lila"]]
    some = [f"G{r.randrange(1, 5600)}" for _ in range(60)] + [f"H{r.randrange(1, 8600)}" for _ in range(60)]
    hand.joinpath("overrides.tsv").write_text("strongs\tnode\tdecided_by\tnote\n" + "".join(f"{x}\t{r.choice(['-', r.choice(linked), 'form:nosuch', 'ww:rex|noun', r.choice([e for e in entries if e[0] == 'l'])])}\tme\t{r.choice(['', 'a note'])}\n" for x in some for _ in range(r.choice([1, 1, 2]))), encoding="utf-8")
    more = r.sample(some, 20) + [f"H{r.randrange(1, 8600)}" for _ in range(60)] + ["G99999"]
    hand.joinpath("council.tsv").write_text("# note\nstrongs\tkind\tcodex\topus\tstatus\n" + "".join(f"{x}\t{r.choice(['review', 'sample'])}\tls:a\tnone\t{r.choice(['unresolved', 'agreed'])}\n" for x in more), encoding="utf-8")
    python(d / "in", d / "links.tsv", t, hand, d / "a")
    said = blood(program, d / "in", d / "links.tsv", t, hand, d / "hand/data", d / "b")
    st = json.loads((d / "a/stats.json").read_text())
    return f"part {i}", [said] if said else differ(d / "a", d / "b"), {k: {n: v[n] for n in ("mapped", "review", "none")} for k, v in st.items()}, set(WENT)


WORDS = ("Jordanem Abrahæ Isaac Salomonem Jacobum Aaronis Josephi Nabuchodonosor Philippos Thomæ vult vultis nosti abiit audisset amasse amasti portarunt cognorat unusquisque quidam quædam quodcumque quisquam mecum nobiscum tecum idem eadem ejusdem "
         "eumdem deusque estne siccine sive neve quis quibus aliquis sum esse fuit futurus est eamus cælum cælus ait aiunt inquit cœpit odit memini mille centum duo prima xyz a Abel que ne × xenasse unaquæque").split()


TACKONS = [*sorted(W._QUI_TACKONS), "nam", "piam", "que"]
WORDS += [q + x for x in TACKONS for q in ("qui", "quis", "quem")] + ["por" + a for a, _ in W.Analyzer._SYNCOPE]


def tables():
    """The lists and limits in Blood that aren't the Python's."""
    source = {f: Path(__file__).with_name(f + ".blood").read_text(encoding="utf-8") for f in ("words", "nodes", "gloss", "map")}

    def rows(f, name):
        return re.findall(r'"([^"]*)"', re.search(rf"const {name}: [^=]*= \[(.*?)\n?\]\n", source[f], re.S)[1])
    flat = lambda ps: [x for p in ps for x in p]
    endings = re.search(r"for suf, rep in \((.*?)\):\n", open(GL.__file__, encoding="utf-8").read(), re.S)[1]
    want = {
        ("words", "SHORT"): flat(W.Analyzer._SYNCOPE), ("nodes", "NAMES"): flat((a, " ".join(x or "-" for x in b)) for a, b in LT.Lexicon._NAME_ENDINGS), ("map", "FOLDED"): flat(DC._NAME_FOLD),
        ("gloss", "EMPTY"): sorted(GL.STOP), ("gloss", "LATIN"): sorted(GL.LATIN_STOP), ("gloss", "SMALL"): sorted(GL.FUNCTION_STEMS), ("gloss", "LABELS"): flat(GL.FEATURES.items()), ("gloss", "ENDINGS"): re.findall(r'"([^"]*)"', endings)}
    return [f"{n} isn't the Python's" for (f, n), w in want.items() if rows(f, n) != w]


def turned(chapters, at):
    """The chapters, with at[0] the number of the one that is out."""
    for k, x in enumerate(chapters):
        at[0] = k
        yield x


def similar(job):
    """The likeness of made words, by the program's own measure."""
    program, _, _, _, scratch, i = job
    import difflib
    r = random.Random(i)
    pairs = []
    for _ in range(20000):
        a = "".join(r.choice("abcdeαβγ") for _ in range(r.randrange(0, 12)))
        b = "".join(x for x in a if r.random() < .8) + "".join(r.choice("abcα") for _ in range(r.randrange(0, 4))) if r.random() < .6 else "".join(r.choice("abcdα") for _ in range(r.randrange(0, 12)))
        pairs.append((a, b))
    f = Path(scratch, "pairs.txt")
    f.write_text("".join(f"{a}\t{b}\n" for a, b in pairs), encoding="utf-8")
    got = subprocess.run([program, "alike", str(f)], capture_output=True, text=True).stdout.split("\n")[:-1]
    want = [f"{difflib.SequenceMatcher(None, a, b).ratio():.6f}" for a, b in pairs]
    return "likeness", [f"{p}: {x} {y}" for p, x, y in zip(pairs, want, got) if x != y] + ([] if len(got) == len(want) else ["another length"]), {}, set()


def main():
    program, lexicon, links, texts, scratch = (Path(os.path.abspath(p)) for p in sys.argv[1:6])
    rounds = int(sys.argv[6]) if len(sys.argv) > 6 else 6
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    went, failed = set(), False
    # a process for each: the Python keeps the Greek forms in a global
    with ProcessPoolExecutor(3, max_tasks_per_child=1) as ex:
        args = (program, lexicon, links, texts, scratch)
        jobs = [ex.submit(similar, (*args, 0))] + ([] if "--part" in sys.argv else [ex.submit(everything, (*args, 0))]) + [ex.submit(damaged, (*args, i)) for i in range(rounds)]
        for j in jobs:
            name, bad, stats, ways = j.result()
            went |= ways
            print(f"{name}: {len(bad)} differ {stats if name != 'all' else ''}", flush=True)
            for x in bad[:5]:
                print("  " + x[:900])
            failed |= bool(bad)
    wrong = [f"went one way only, {x}" for x in one_way(went, WATCHED, NEVER | (WHOLE if "--part" in sys.argv else {}))]
    wrong += tables()
    for x in wrong:
        print(x)
    return failed or bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
