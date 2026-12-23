#!/usr/bin/env python3
"""The Old Testament's parser in Python and in Blood, on the OCR's own pages and on damaged copies: as compare_nt.py.

  python3 -I blood/syriac/compare_ot.py PROGRAM PAGES1 PAGES2 SCRATCH [ROUNDS]

PAGES1 and PAGES2 hold the page files of the volumes of 1887 and 1888. Both tables and the report must be the same to the byte, the undamaged tables
must be the published ones, and every decision the parser knows must have been made at least once."""
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_nt  # noqa: E402

ROOT = compare_nt.ROOT
PARSER = ROOT + "/pipelines/syriac-peshitta/parse_mosul_ot.py"
DATA = "cc0/scripture/syriac-peshitta/"
LEDGER = DATA + "peshitta-ot-mosul.corrections.jsonl"
PUBLISHED = [DATA + "peshitta-ot1-mosul1887.tsv", DATA + "peshitta-ot2-mosul1888.tsv"]
compare_nt.OPENERS += ["ܡܙܡܘܪܐ: ܓ.", "ܡܙܡܘܪܐ : ", "ܙܡܘܕܐ ܝ2", "ܡܙܡܘܪܐ ܕܕܘܝܕ", "ܥܠ ܒܝܠ.", "ܩܦܠܐ", ":ܒ", "ܟܟ: ", "ܝܚܚ: ", "ܠe: ", "ܣܦܪܐ ܕ ܩܦܠܐܘܢ", "ܙ: ", "ܛ: "]


def load(folder, first, last):
    return {f"p{n:04d}.json": json.load(open(f"{folder}/p{n:04d}.json", encoding="utf-8")) for n in range(first, last + 1)}


def second_heading(volumes):
    """Volume 1 with Esther 10's number printed again before verse 4, which the parser must pass over. The scan doesn't have it."""
    one = json.loads(json.dumps(volumes[0]))
    lines = one["p0722.json"]["lines"]
    at = next(i for i, o in enumerate(lines) if o["col"] == "right" and o["y"] == 2774)
    lines.insert(at, dict(lines[at], y=2650, text="ܩܦܠܐܘܢ: ܝ."))
    return [one, volumes[1]]


def main():
    program, one, two, scratch = (os.path.abspath(p) for p in sys.argv[1:5])
    rounds = int(sys.argv[5]) if len(sys.argv) > 5 else 9
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    volumes = [load(one, 19, 728), load(two, 13, 691)]

    def run(i):
        d = f"{scratch}/{i}"
        for k, pages in enumerate(second_heading(volumes) if i == 1 else volumes):
            os.makedirs(f"{d}/{k}")
            for name, v in (compare_nt.damage(pages, random.Random(i * 10 + k), [.15, .4, 1][i % 3]) if i > 1 else pages).items():
                with open(f"{d}/{k}/{name}", "w", encoding="utf-8") as f:
                    json.dump(v, f, ensure_ascii=False)
        said = []
        for argv in ([sys.executable, "-B", "-I", PARSER, "--vol1-pages-dir", d + "/0", "--vol2-pages-dir", d + "/1", "--out-vol1", d + "/a1", "--out-vol2", d + "/a2", "--qa-report", d + "/a3"],
                     [program, "ot", "--vol1", d + "/0", "--vol2", d + "/1", "--corrections", LEDGER, "--kjv", "data/scripture/kjv-versification.tsv", "--out1", d + "/b1", "--out2", d + "/b2", "--report", d + "/b3"]):
            p = subprocess.run(argv, capture_output=True, text=True, cwd=ROOT)
            said.append((p.returncode, p.stderr.strip().split("\n")[-1]))
        if any(rc for rc, _ in said):
            return i, f"failed: {said}", {}
        read = lambda n: open(f"{d}/{n}", "rb").read()
        off = [n for n in "123" if read("a" + n) != read("b" + n)]
        result = "different: " + ", ".join({"1": "volume 1", "2": "volume 2", "3": "report"}[n] for n in off) if off else "same"
        if i < 2 and any(read(f"b{k + 1}") != open(f"{ROOT}/{p}", "rb").read() for k, p in enumerate(PUBLISHED)):
            result = "not the published tables"
        report = json.loads(read("a3"))
        kinds = collections.Counter(report["vol1_event_counts"]) + collections.Counter(report["vol2_event_counts"])
        if result == "same":
            shutil.rmtree(d)
        return i, result, kinds

    with ThreadPoolExecutor(2) as ex:
        done = list(ex.map(run, range(rounds + 1)))
    made = collections.Counter()
    for _, _, kinds in done:
        made.update(kinds)
    known = set(re.findall(r'"kind": "(\w+)"', open(PARSER, encoding="utf-8").read()))
    print(collections.Counter(r for _, r, _ in done), "decisions:", dict(made))
    for k in sorted(known - set(made)):
        print(f"never made: {k}")
    for i, r, _ in done:
        if r != "same":
            print(f"round {i}: {r}")
    return bool(known - set(made) or any(r != "same" for _, r, _ in done))


if __name__ == "__main__":
    sys.exit(main())
