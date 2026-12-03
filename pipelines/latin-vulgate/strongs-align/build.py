#!/usr/bin/env python3
"""Build the Strong's → Latin map: align, gather the evidence, decide, write the files.

    nice -n 19 python3 -I pipelines/latin-vulgate/strongs-align/build.py               # both testaments (about 5 min)
    nice -n 19 python3 -I pipelines/latin-vulgate/strongs-align/build.py --reuse       # re-decide from the last alignment
    python3 -I pipelines/latin-vulgate/strongs-align/build.py --probe G26              # one number's evidence and decision

Needs the pinned inputs (fetch.py) and the Latin lexicon's inputs and build (pipelines/latin-vulgate/lexicon:
fetch.py, build.py), whose `links.tsv` carries the Lewis & Short / Lewis 1890 → LiLa links.
Writes pipelines/latin-vulgate/strongs-align/.data/out/ (git-ignored; or $STRLAT_OUT). The file contract is
docs/data/strongs-latin.md.
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import align as AL  # noqa: E402
import bible as B  # noqa: E402
import decide as DC  # noqa: E402
import fetch  # noqa: E402
import gloss as GL  # noqa: E402
import latin as LT  # noqa: E402
import whitaker as W  # noqa: E402

LATLEX = HERE.parent / "lexicon"
LATLEX_RAW = Path(os.environ.get("LATLEX_RAW", LATLEX / ".data/raw"))
LATLEX_OUT = Path(os.environ.get("LATLEX_OUT", LATLEX / ".data/out"))
OUT = Path(os.environ.get("STRLAT_OUT", HERE / ".data/out"))
SCHEMA_VERSION = 1
LICENSE = "CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/)"
ATTRIBUTION = [
    "Strong's-tagged Greek NT and Hebrew OT, glosses and versification: STEPBible TAGNT, TAHOT, TBESG, TBESH (gloss column only) and TVTMS, Tyndale House Cambridge and STEPBible.org, CC BY 4.0, https://STEPBible.github.io/STEPBible-Data (changes: Strong's numbers folded from STEPBible's disambiguated numbers; verses re-keyed to the Vulgate)",
    "Clementine Vulgate: eBible.org latVUC, public domain",
    "Latin morphology: William Whitaker's WORDS (DICTLINE, INFLECTS, UNIQUES), free for any use",
    "Strong's Greek Dictionary (1890) XML by Ulrik Sandborg-Petersen, CC0",
    "Strong's Hebrew Dictionary and Brown-Driver-Briggs (public domain texts), Open Scriptures Hebrew Bible Project HebrewLexicon, CC BY 4.0",
    "Lewis & Short (1879) and Lewis, Elementary Latin Dictionary (1890): Perseus Digital Library, http://www.perseus.tufts.edu/, https://github.com/PerseusDL/lexica, CC BY-SA 4.0",
    "LiLa Lemma Bank (CIRCSE, Università Cattolica del Sacro Cuore), CC BY-SA 4.0; Mambrini & Passarotti 2023, JOHD, doi:10.5334/johd.145",
]
TESTAMENTS = {"NT": ("tagnt", ["tagnt-mat-jhn", "tagnt-act-rev"]),
              "OT": ("tahot", ["tahot-gen-deu", "tahot-jos-est", "tahot-job-sng", "tahot-isa-mal"])}


# --- loading ------------------------------------------------------------------------------------


def load_latin() -> tuple[W.Analyzer, LT.Lexicon]:
    analyzer = W.Analyzer.load(fetch.path_of("whitaker-dictline"), fetch.path_of("whitaker-inflects"), fetch.path_of("whitaker-uniques"))
    links = LATLEX_OUT / "links.tsv"
    if not links.exists():
        sys.exit(f"missing {links}: run python3 -I pipelines/latin-vulgate/lexicon/fetch.py && python3 -I pipelines/latin-vulgate/lexicon/build.py")
    lexicon = LT.Lexicon.load(LATLEX_RAW / "LiLa_Lemma-Bank-V1.2.zip", LATLEX_RAW / "lat.ls.perseus-eng2.xml",
                              LATLEX_RAW / "viaf2845558.viaf001.xml", links)
    return analyzer, lexicon


def load_numbers() -> dict[str, B.Number]:
    nums = B.read_lexicon_greek(fetch.path_of("strongs-greek"), fetch.path_of("tbesg"))
    bdb = B.read_bdb(fetch.path_of("bdb"), fetch.path_of("bdb-index"))
    nums.update(B.read_lexicon_hebrew(fetch.path_of("strongs-hebrew"), fetch.path_of("tbesh"), bdb))
    return nums


def build_units(testament: str, numbers: dict[str, B.Number]) -> list[B.Unit]:
    kind, ids = TESTAMENTS[testament]
    B.use_form_numbers({sid: n.lemma for sid, n in numbers.items() if sid.startswith("G")})
    tagged = B.read_tagged([fetch.path_of(i) for i in ids], kind)
    return B.merge_short(B.units(tagged, B.read_vulgate(fetch.path_of("vulgate")), B.read_tvtms(fetch.path_of("tvtms")), testament))


# --- the corpus, with inseparable nodes grouped -------------------------------------------------


def make_corpus(units: list[B.Unit], analyzer: W.Analyzer, lexicon: LT.Lexicon) -> tuple[AL.Corpus, dict[str, tuple[str, ...]]]:
    """Units as the aligner wants them. Nodes that are candidates of exactly the same word forms
    (LiLa's qui and quis; its two ut records) cannot be told apart by any alignment, so they are one
    *group*; the gloss check picks among a group's members afterwards."""
    by_type: dict[str, list[tuple[str, ...]]] = {}
    for u in units:
        for w in u.words:
            if w not in by_type:
                by_type[w] = lexicon.word_nodes(analyzer.lemmas(w), w)
    keys: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for w, parts in by_type.items():
        for k, cands in enumerate(parts):
            for n in cands:
                keys[n].append((w, k))
    by_sig: dict[tuple, list[str]] = defaultdict(list)
    for n, ks in keys.items():
        by_sig[tuple(sorted(ks))].append(n)
    group_of: dict[str, str] = {}
    groups: dict[str, tuple[str, ...]] = {}
    for members in by_sig.values():
        members = sorted(members)
        name = "+".join(members)
        groups[name] = tuple(members)
        for n in members:
            group_of[n] = name
    c = AL.Corpus()
    for u in units:
        tgt, forms = [], []
        for w in u.words:
            for k, cands in enumerate(by_type[w]):
                tgt.append(tuple(dict.fromkeys(group_of[n] for n in cands)))
                forms.append(f"{LT.norm(w)}#{k}")
        c.add(u.ref, u.tokens, tgt, forms)
    return c, groups


# --- the Latin side's English, for the gloss check ----------------------------------------------


def latin_english(lexicon: LT.Lexicon, meanings: dict[str, list[str]], node: str) -> str:
    """The node's dictionary entries' text, then WORDS' meanings of the lines that map to it alone."""
    parts = list(meanings.get(node, ()))
    for e in lexicon.entries(node)[:3]:
        parts.append(lexicon.texts.get(e, "")[:800])
        see = lexicon.ls[e].see if e in lexicon.ls else None
        if see:  # a cross-reference (ūnusquisque, v. unus): the entry it points to
            parts += [lexicon.texts.get(x, "")[:800] for x in lexicon.ls_by_norm.get(see, ())[:2]]
    return " ".join(parts)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true", help="decide again from the last alignment (.data/out/align-*.pkl)")
    ap.add_argument("--testament", choices=["NT", "OT", "both"], default="both")
    ap.add_argument("--probe", help="print one Strong's number's evidence and decision")
    args = ap.parse_args(argv)
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    analyzer, lexicon = load_latin()
    numbers = load_numbers()
    vocab = GL.Vocabulary.from_meanings([e.meaning for e in analyzer.entries], [n.english for n in numbers.values()])
    meanings: dict[str, list[str]] = defaultdict(list)
    shared_meanings: dict[str, list[str]] = defaultdict(list)
    for e in analyzer.entries:
        ns = lexicon.nodes_of(e)
        for n in ns:  # a line that maps to several records would lend its meaning to the wrong homograph,
            (meanings if len(ns) == 1 else shared_meanings)[n].append(e.meaning)
    for n, ms in shared_meanings.items():  # so it counts only for a record no line maps to alone
        if n not in meanings:
            meanings[n] = ms
    print(f"loaded WORDS, LiLa, Lewis & Short, Lewis 1890 and {len(numbers)} Strong's numbers ({time.time() - t0:.0f} s)")
    testaments = ["NT", "OT"] if args.testament == "both" else [args.testament]
    if args.probe:
        testaments = ["NT" if args.probe.startswith("G") else "OT"]
        args.reuse = True
    evidence: list[DC.Candidate] = []
    occ: dict[str, int] = {}
    for t in testaments:
        cache = OUT / f"align-{t}.pkl"
        if args.reuse and cache.exists():
            with open(cache, "rb") as f:
                corpus, groups, res = pickle.load(f)
        else:
            units = build_units(t, numbers)
            corpus, groups = make_corpus(units, analyzer, lexicon)
            t1 = time.time()
            res = AL.align(corpus)
            print(f"{t}: {len(units)} units, {len(corpus.node_names)} Latin node groups, aligned in {time.time() - t1:.0f} s")
            with open(cache, "wb") as f:
                pickle.dump((corpus, groups, res), f)
        evidence += DC.candidates(res, groups, numbers, lexicon, vocab, lambda n: latin_english(lexicon, meanings, n))
        occ.update({corpus.src_names[s]: c for s, c in res.src_count.items()})
    decisions = DC.decide_all(numbers, evidence, occ, DC.load_overrides(HERE / "data/overrides.tsv"), lexicon,
                              prefixes=[t[0] for t in ("G", "H") if (t == "G" and "NT" in testaments) or (t == "H" and "OT" in testaments)])
    DC.mark_unresolved(decisions, HERE / "data/council.tsv")
    if args.probe:
        DC.probe(args.probe, numbers, evidence, decisions)
        return 0
    files = DC.write_all(OUT, numbers, evidence, decisions, lexicon)
    st = DC.stats(numbers, decisions)
    (OUT / "stats.json").write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    files["stats.json"] = None
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "gitSha": git_sha(),
        "license": LICENSE,
        "attribution": ATTRIBUTION,
        "inputs": {s["id"]: s["sha256"] for s in fetch.sources()},
        "latinLexicon": {"links.tsv": fetch.sha256(LATLEX_OUT / "links.tsv")},
        "outputs": {name: {"bytes": (OUT / name).stat().st_size, "sha256": fetch.sha256(OUT / name), "rows": rows} for name, rows in files.items()},
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for p, s in st.items():
        print(f"{p}: {s['numbers']} numbers; mapped {s['mapped']} (one-to-many {s['oneToMany']}), review {s['review']}, none {s['none']}")
        print(f"   none reasons: {s['noneReasons']}")
    print(f"wrote {OUT} ({time.time() - t0:.0f} s)")
    return 0


def git_sha() -> str:
    try:
        return subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
