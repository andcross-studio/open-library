#!/usr/bin/env python3
"""syriac_norm.py and the Blood, line for line.

  python3 -I blood/syriac/compare_norm.py PROGRAM [FILE…]

Reads the published Peshitta and lexicon tables, any FILE of lines, 40,000 made-up lines of Syriac letters, marks and strays, and for the
composing in blood/nfc every character that comes apart, every mark, and 20,000 mixtures of them."""
import collections
import glob
import os
import random
import subprocess
import sys
import tempfile
import unicodedata

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT + "/pipelines/syriac-peshitta")
import syriac_norm as sn  # noqa: E402


def forms(line):
    n = sn.parse_syriac_numeral(line)
    return "\t".join([sn.normalize_syriac(line), sn.strip_diacritics(line), sn.consonantal_key(line), sn.transliterate_syriac(line, ascii_only=True), sn.transliterate_syriac(line),
                      sn.transliterate_syriac(line, mark_spirants=True), "" if n is None else str(n), " ".join(sn.tokenize_syriac_words(line))])


def made_up(count):
    r = random.Random(1887)
    letters = [chr(c) for c in range(0x710, 0x730)]
    marks = [chr(c) for c in range(0x730, 0x74B)] + list("\u0711\u0308\u0307\u0323\u0304\u0331\u0324\u032e\u0303\u0330")
    strays = [chr(c) for c in range(0x700, 0x710)] + list(" \u00a0\u200f\u200e\u200d.,;:?!-()[]*+'\"\u05d0\u03b1ab1")
    for _ in range(count):
        yield "".join(r.choice(letters if x < .5 else marks if x < .85 else strays) for x in (r.random() for _ in range(r.randrange(1, 24))))


def unicode_lines(count):
    r = random.Random(16)
    apart = [chr(c) for c in range(0x110000) if unicodedata.decomposition(chr(c)) and not unicodedata.decomposition(chr(c)).startswith("<")]
    marks = [chr(c) for c in range(0x110000) if unicodedata.combining(chr(c))]
    yield from apart
    yield from (unicodedata.normalize("NFD", c) for c in apart)
    yield from ("x" + m for m in marks)
    few = [c for c in apart if ord(c) < 0x3000]
    parts = list({p for c in few for p in unicodedata.normalize("NFD", c)})
    for _ in range(count):
        yield "".join(r.choice(few if x < .2 else parts if x < .6 else marks if x < .9 else apart) for x in (r.random() for _ in range(r.randrange(2, 9))))


def main():
    program, *files = sys.argv[1:]
    lines = [*made_up(40000), *unicode_lines(20000)]
    for p in glob.glob(ROOT + "/cc0/scripture/syriac-peshitta/*.tsv") + glob.glob(ROOT + "/data/scripture/*pesh*.tsv") + glob.glob(ROOT + "/data/lexicon/syriac/*.tsv"):
        for line in open(p, encoding="utf-8").read().split("\n"):
            lines += line.split("\t")
    for p in files:
        lines += open(p, encoding="utf-8").read().split("\n")
    lines = [x for x in dict.fromkeys(lines) if x and "\r" not in x]
    with tempfile.TemporaryDirectory() as tmp:
        with open(tmp + "/lines", "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        out = subprocess.run([program, "forms", tmp + "/lines"], capture_output=True, text=True).stdout.split("\n")
    kinds, shown = collections.Counter(), 0
    for line, got in zip(lines, out):
        kind = "same" if got == forms(line) else "different"
        kinds[kind] += 1
        if kind == "different" and shown < 6:
            shown += 1
            for name, a, b in zip(("order", "bare", "key", "ascii", "academic", "spirants", "number", "words"), forms(line).split("\t"), got.split("\t")):
                if a != b:
                    print(repr(line), name, "python", ascii(a), "blood", ascii(b))
    print(len(lines), dict(kinds))
    return 1 if kinds["different"] or len(out) != len(lines) + 1 else 0


if __name__ == "__main__":
    sys.exit(main())
