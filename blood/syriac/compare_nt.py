#!/usr/bin/env python3
"""The New Testament's parser in Python and in Blood, on the OCR's own pages and on damaged copies of them.

  python3 -I blood/syriac/compare_nt.py PROGRAM PAGES SCRATCH [ROUNDS]

PAGES holds the OCR's page files (p0013.json to p0438.json). The table and the report must be the same to the byte, the undamaged table must be the
published one, and every decision the parser knows must have been made at least once: one that never is could be dead in either."""
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
PARSER = ROOT + "/pipelines/syriac-peshitta/parse_mosul_nt.py"
FIXES = ROOT + "/pipelines/syriac-peshitta/data/mosul-nt-fixes.json"
LETTERS = [chr(c) for c in range(0x710, 0x72D)]
OPENERS = ["ܐ: ", "ܒ: ", "ܓ: ", "ܕ: ", "ܝ. ", ": ", "ܝܐ ", "ܝܒ ", "ܩܦܠܐܘܢ: ܒ.", "ܩܦܠܐܘܢ", "ܦܠܐܘܢ ܓ", "ܩܦܠܐܘܢ : ܢ", "ܫܠܡܬ ", "ܫܠܡ.", "ܓܠܝܢܐ ܕ ܩܦܠܐܘܢ", "9: ", "ܝو: ", "x ", ""]


def damage(pages, r, much):
    out = {}
    for name, v in pages.items():
        v = json.loads(json.dumps(v))
        lines = []
        for o in v.get("lines", []):
            x = r.random() / much
            t = o["text"]
            if x < .10:
                continue
            if x < .20:
                t = re.sub(r"^[^:.\s]{1,6}\s*[:.]\s*", "", t)            # the number and its colon lost
            elif x < .30:
                t = r.choice(OPENERS) + t
            elif x < .36:
                t = r.choice(OPENERS)
            elif x < .46 and t:
                k = r.randrange(min(len(t), 4))
                t = t[:k] + r.choice(LETTERS) + t[k + 1:]
            elif x < .52:
                t = t.replace(":", r.choice([".", "", " ", "܃"]), 1)
            elif x < .56:
                o["y"] = o.get("y", 0) + r.choice([-300, 260, 400])
            elif x < .60:
                t = t + r.choice([" abc", " ١٢", " .", "\u0301", " жж"])
            elif x < .63:
                lines.append(dict(o, text=t))
            o["text"] = t
            lines.append(o)
        v["lines"] = lines
        out[name] = v
    return out


def main():
    program, source, scratch = (os.path.abspath(p) for p in sys.argv[1:4])
    rounds = int(sys.argv[4]) if len(sys.argv) > 4 else 12
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    pages = {f"p{n:04d}.json": json.load(open(f"{source}/p{n:04d}.json", encoding="utf-8")) for n in range(13, 439)}

    def run(i):
        d = f"{scratch}/{i}"
        os.makedirs(d + "/pages")
        for name, v in (damage(pages, random.Random(i), [.15, .4, 1][i % 3]) if i else pages).items():
            with open(f"{d}/pages/{name}", "w", encoding="utf-8") as f:
                json.dump(v, f, ensure_ascii=False)
        said = []
        for argv in ([sys.executable, "-B", "-I", PARSER, "--pages-dir", d + "/pages", "--out", d + "/a.tsv", "--report", d + "/a.json"],
                     [program, "nt", "--pages", d + "/pages", "--fixes", FIXES, "--out", d + "/b.tsv", "--report", d + "/b.json"]):
            p = subprocess.run(argv, capture_output=True, text=True)
            said.append((p.returncode, p.stderr.strip().split("\n")[-1]))
        if any(rc for rc, _ in said):
            result = "neither" if all(rc for rc, _ in said) else f"only one failed: {said}"
            kinds = {}
        else:
            read = lambda n: open(f"{d}/{n}", "rb").read()
            result = "same" if read("a.tsv") == read("b.tsv") and read("a.json") == read("b.json") else "different"
            kinds = json.loads(read("a.json"))["event_counts"]
            if not i and read("b.tsv") != open(ROOT + "/data/scripture/peshitta-nt-mosul1891.tsv", "rb").read():
                result = "not the published table"
        if result == "same":
            shutil.rmtree(d)
        return i, result, kinds

    with ThreadPoolExecutor(3) as ex:
        done = list(ex.map(run, range(rounds + 1)))
    made = collections.Counter()
    for _, _, kinds in done:
        made.update(kinds)
    known = set(re.findall(r'"kind": "(\w+)"', open(PARSER, encoding="utf-8").read()))
    print(collections.Counter(r for _, r, _ in done), "decisions:", dict(made))
    bad = [x for x in done if x[1] != "same"]
    for i, r, _ in bad:
        print(f"round {i}: {r}")
    for k in sorted(known - set(made)):
        print(f"never made: {k}")
    return bool(bad or known - set(made))


if __name__ == "__main__":
    sys.exit(main())
