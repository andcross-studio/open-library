#!/usr/bin/env python3
"""The lexicons' parser in Python and in Blood, on the OCR's own pages and on damaged copies: as compare_nt.py.

  python3 -I blood/syriac/compare_lexicon.py PROGRAM OCR SCRATCH [ROUNDS]

OCR holds jennings-1926/pages and payne-smith-1903/pages. The tables must be the same to the byte, Jennings with its ledger must be the published
one, and every pattern the English is read by must have been found somewhere in what was read: one that never is could be dead in either."""
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT + "/pipelines/syriac-peshitta")
import parse_lexicon as pl  # noqa: E402

BOOKS = {"jennings": "jennings-1926", "payne-smith": "payne-smith-1903"}
PUBLISHED = ROOT + "/data/lexicon/syriac/"
OPENERS = ["m. a ", "wide   gap ", "f. the ", "adj. ", "adv. ", "prep. with ", "conj. ", "pron. ", "interj. oh! ", "a numeral, ", "fut. xx, to go ", "act. part. as subst. m. ", "APHEL to send, ", "Pael of x. ", "rt. abc. ", "Abraham, son of ", "Lord, the ",
           "came, ", "pl. xx m. ", "a) first b) second ", "1. to eat ", "from abc def. ", "(see under x) ", "£ @ stone", "f, m, ", "hus- band ", "Jn. iii 4 ", "word Mt. ii 1; ", "e.g. St. Paul. x", "fooBar ABCd J3#x 12a ", "a, b , c ;", "(open ", "étude naïve ", "~/ | {x} "]


def damage(pages, r, much):
    out = []
    for v in json.loads(json.dumps(pages)):
        for c in v["columns"]:
            lines = []
            for o in c["lines"]:
                x = r.random() / much
                if x < .06:
                    continue
                if x < .14:
                    o["is_entry_start"] = not o["is_entry_start"]
                elif x < .30:
                    o["eng_rest"] = r.choice(OPENERS) + r.choice([o["eng_rest"], ""])
                elif x < .38:
                    o["eng_full"] = o["eng_full"] + " " + r.choice(OPENERS)
                elif x < .46 and o["headwords"]:
                    h = r.randrange(len(o["headwords"]))
                    w = o["headwords"][h]
                    k = r.randrange(len(w)) if w else 0
                    o["headwords"][h] = r.choice([w[:k] + chr(r.randrange(0x710, 0x72D)) + w[k + 1:], w[:k] + " " + w[k:], "ܕ" + w, w + " ܓ", "ܒܪ " + w, "", "."])
                elif x < .50 and o["headwords"]:
                    o["headwords"].append(r.choice(o["headwords"]) + r.choice(["", "ܐ", "ܬܐ"]))
                elif x < .53:
                    lines.append(o)
                lines.append(o)
            c["lines"] = lines
        out.append(v)
    return out


def main():
    program, ocr, scratch = (os.path.abspath(p) for p in sys.argv[1:4])
    rounds = int(sys.argv[4]) if len(sys.argv) > 4 else 4
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    real = {b: {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(ocr, d, "pages").glob("p*.json"))} for b, d in BOOKS.items()}
    read = set()

    def run(job):
        i, book = job
        d = f"{scratch}/{i}-{book}"
        os.makedirs(f"{d}/ocr/ocr-out/{BOOKS[book]}/pages")
        pages = list(real[book].values())
        if i:
            pages = damage(pages, random.Random(f"{i}{book}"), [1, .3][i % 2])
        for name, v in zip(real[book], pages):
            with open(f"{d}/ocr/ocr-out/{BOOKS[book]}/pages/{name}", "w", encoding="utf-8") as f:
                json.dump(v, f, ensure_ascii=False)
            read.update(o[k] for c in v["columns"] for o in c["lines"] for k in ("eng_rest", "eng_full"))
        ledger = PUBLISHED + BOOKS[book] + ".corrections.jsonl"
        fix = not i and book == "jennings"
        said = [subprocess.run(a, capture_output=True, text=True) for a in (
            [sys.executable, "-B", "-I", ROOT + "/pipelines/syriac-peshitta/parse_lexicon.py", "--source", book, "--data-dir", d + "/ocr", "--out-dir", d + "/a", "--ledger-dir", PUBLISHED if fix else d],
            [program, "lexicon", "--book", book, "--pages", f"{d}/ocr/ocr-out/{BOOKS[book]}/pages", "--out", d + "/b"] + (["--ledger", ledger] if fix else []))]
        if any(p.returncode for p in said):
            return i, book, "failed: " + " | ".join(p.stderr.strip().split("\n")[-1] for p in said), 0
        a, b = (open(f"{d}/{x}/{BOOKS[book]}.tsv", encoding="utf-8").read() for x in "ab")
        result = "same" if a == b else "different"
        if fix and b != open(PUBLISHED + "jennings-1926.tsv", encoding="utf-8").read():
            result = "not the published table"
        if result == "same":
            shutil.rmtree(d)
        return i, book, result, a.count("\n")

    with ThreadPoolExecutor(2) as ex:
        done = list(ex.map(run, [(i, b) for i in range(rounds + 1) for b in BOOKS]))
    print(collections.Counter(r for _, _, r, _ in done), sum(n for *_, n in done), "rows")
    source = open(os.path.dirname(os.path.abspath(__file__)) + "/patterns.blood", encoding="utf-8").read()
    # a pattern is looked for in the text as read and as cleaned, in small letters too
    texts = [x for t in list(read)[:60000] for x in (t, pl.clean_english_text(t))] + OPENERS + [t for t in OPENERS for t in (t.strip(), t.lower())]
    silent = []
    for name, p in re.findall(r'\("([^"]+)", r"(.*)"\)', source):
        rx = re.compile(p.replace(r"\p{L}", r"[^\W\d_]"))
        if not any(rx.search(t) or rx.search(t.lower()) for t in texts):
            silent.append(name)
    for i, book, r, _ in done:
        if r != "same":
            print(f"round {i} {book}: {r}")
    for name in silent:
        print(f"never found: {name}")
    return bool(silent or any(r != "same" for _, _, r, _ in done))


if __name__ == "__main__":
    sys.exit(main())
