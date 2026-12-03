#!/usr/bin/env python3
"""Build universal hub-aligned (`hk`) word-level alignments across Bible translations.

Usage:
  python3 -I pipelines/word-align/build_word_align.py \
      --bundle BUNDLE-APP.sqlite --keys KEYS.sqlite \
      --original ORIGINAL.sqlite --study STUDY.sqlite \
      --abp-words ABP-WORDS.tsv \
      --releases RELEASES_DIR --ledger LEDGER.json \
      --out build/word-align \
      [--bibles bsb kjv abp web brenton ylt | --all] \
      [--audit] [--eval-holdout]

Pure Python 3.9+ stdlib, deterministic, offline, bounded memory.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import os
import pathlib
import sqlite3
import sys
import time
from typing import Sequence

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from align_bible import PivotBank, align_bible_universal
from gold_align import AlignRow, align_abp_gold, align_berean_gold, align_kjv_gold
from hub_loader import OriginalCorpus, VerseHub
from text_spans import (
    WORD_ALIGN_DDL,
    WORD_ALIGN_FORMAT,
    build_rendering_summary,
    u16_slice,
    u16_to_cp_map,
    validate_word_align,
)

# 8 canonical visual QA audit verses: (label, hub_ref, [(strongs_options, gloss_hint), ...])
AUDIT_VERSES: list[tuple[str, str, list[tuple[tuple[str, ...], str]]]] = [
    ("Gen 1:1", "Gen.1.1", [
        (("H7225", "G746"), "beginning"),
        (("H1254", "G4160"), "created/made"),
        (("H430", "G2316"), "God"),
        (("H8064", "G3772"), "heavens"),
        (("H776", "G1093"), "earth"),
    ]),
    ("Ps 23:1", "Ps.23.1", [
        (("H3068", "G2962"), "LORD"),
        (("H7462", "G4165"), "shepherd/tends"),
        (("H2637", "G5302"), "want/lack"),
    ]),
    ("Ps 147:19", "Ps.147.19", [
        (("H1697", "G3056"), "word/words"),
        (("H5046", "G518"), "declares/sends"),
        (("H3290", "G2384"), "Jacob"),
    ]),
    ("Isa 7:14", "Isa.7.14", [
        (("H5959", "G3933"), "virgin"),
        (("H6005", "G1694"), "Immanuel"),
    ]),
    ("Joel 2:1", "Joel.2.1", [
        (("H7782", "G4536"), "trumpet/ram's horn"),
        (("H6726", "G4622"), "Zion"),
        (("H3117", "G2250"), "day"),
    ]),
    ("Matt 4:11", "Matt.4.11", [
        (("G1228",), "devil"),
        (("G32",), "angels"),
        (("G1247",), "ministered/served"),
    ]),
    ("John 1:1", "John.1.1", [
        (("G746",), "beginning"),
        (("G3056",), "Word"),
        (("G2316",), "God"),
    ]),
    ("Rom 8:1", "Rom.8.1", [
        (("G2631",), "condemnation"),
        (("G5547",), "Christ"),
        (("G2424",), "Jesus"),
    ]),
]


# ----------------------------------------------------------------------------- Bundle / keys loading

def list_bundle_bibles(bundle_db: pathlib.Path) -> list[str]:
    db = sqlite3.connect(f"file:{bundle_db}?mode=ro", uri=True)
    try:
        return [
            r[0].split(":", 1)[1]
            for r in db.execute("SELECT id FROM collections WHERE id LIKE 'bible:%' ORDER BY id")
        ]
    finally:
        db.close()


def load_bible_passages(
    bundle_db: pathlib.Path,
    keys_db: pathlib.Path | None,
    bible_code: str,
) -> tuple[list[tuple[int, str, str, str]], dict[int, str]]:
    """Return `(passages, pid_to_stable_key)` for `bible:<code>`.

    `passages` is a list of `(passage_id, kind, ref, content)` ordered by `passage_id`.
    """
    db = sqlite3.connect(f"file:{bundle_db}?mode=ro", uri=True)
    try:
        rows = db.execute(
            """SELECT p.id, p.kind, p.ref, p.content
               FROM passages p JOIN texts t ON t.id = p.text_id
               WHERE t.collection_id = ? AND p.kind IN ('verse', 'superscription')
               ORDER BY p.id""",
            (f"bible:{bible_code}",),
        ).fetchall()
    finally:
        db.close()

    pid_to_key: dict[int, str] = {}
    if keys_db is not None and keys_db.is_file():
        kdb = sqlite3.connect(f"file:{keys_db}?mode=ro", uri=True)
        try:
            pids = {r[0] for r in rows}
            for pid, key in kdb.execute("SELECT id, key FROM passage_keys"):
                if pid in pids:
                    pid_to_key[int(pid)] = key
        finally:
            kdb.close()
    else:
        for pid, kind, ref, _c in rows:
            pid_to_key[int(pid)] = f"bible:{bible_code}:{kind}:{ref}:{pid}"

    return [(int(r[0]), r[1], r[2], r[3]) for r in rows], pid_to_key


# ----------------------------------------------------------------------------- Artifact writing & SQLite injection

def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_bible_artifacts(
    out_dir: pathlib.Path,
    bible_code: str,
    tier: str,
    rows: Sequence[AlignRow],
    summary: Sequence[tuple[str, str, int]],
    pid_to_key: dict[int, str],
    orig_meta: dict[str, str],
) -> dict:
    """Write deterministic gzipped TSV artifacts `<bible>.word_align.tsv.gz` and
    `<bible>.rendering_summary.tsv.gz` (mtime=0 for bit-for-bit reproducibility)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    align_path = out_dir / f"{bible_code}.word_align.tsv.gz"
    summ_path = out_dir / f"{bible_code}.rendering_summary.tsv.gz"

    keyed_rows = sorted(
        (pid_to_key[r[0]], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
        for r in rows
        if r[0] in pid_to_key
    )
    header = (
        f"# format={WORD_ALIGN_FORMAT}\tbible={bible_code}\ttier={tier}"
        f"\toriginal_pack={orig_meta.get('packVersion', '')}\n"
    )
    align_lines = [header] + [
        f"{k}\t{hk}\t{su}\t{eu}\t{ly}\t{op}\t{st}\t{rl}\t{cf}\n"
        for k, hk, su, eu, ly, op, st, rl, cf in keyed_rows
    ]
    tmp_a = align_path.with_suffix(".gz.tmp")
    with open(tmp_a, "wb") as raw_f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_f, compresslevel=6, mtime=0) as gz:
            gz.write("".join(align_lines).encode("utf-8"))
    os.replace(tmp_a, align_path)

    summ_lines = [f"{s}\t{r}\t{n}\n" for s, r, n in summary]
    tmp_s = summ_path.with_suffix(".gz.tmp")
    with open(tmp_s, "wb") as raw_f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_f, compresslevel=6, mtime=0) as gz:
            gz.write("".join(summ_lines).encode("utf-8"))
    os.replace(tmp_s, summ_path)

    content_rows = sum(1 for r in rows if r[7] == "content")
    func_rows = len(rows) - content_rows
    return {
        "bible": bible_code,
        "tier": tier,
        "rows": len(rows),
        "content_rows": content_rows,
        "function_rows": func_rows,
        "rendering_summary_rows": len(summary),
        "align_file": align_path.name,
        "align_sha256": sha256_file(align_path),
        "align_bytes_gz": align_path.stat().st_size,
        "summary_file": summ_path.name,
        "summary_sha256": sha256_file(summ_path),
        "summary_bytes_gz": summ_path.stat().st_size,
    }


def inject_word_align_into_sqlite(
    db: sqlite3.Connection,
    align_dir: pathlib.Path,
    bible_code: str,
    *,
    validate: bool = True,
) -> dict[str, int]:
    """Inject `<align_dir>/<bible_code>.word_align.tsv.gz` & `.rendering_summary.tsv.gz`
    into an open Bible SQLite (`bundle-app.sqlite` or `item.sqlite`) keyed by `passages.key`.

    Validates every single UTF-16 span against the database's stored `passages.content`
    before committing. Does NOT touch `passages.content` or any existing table.
    """
    align_path = align_dir / f"{bible_code}.word_align.tsv.gz"
    summ_path = align_dir / f"{bible_code}.rendering_summary.tsv.gz"
    if not align_path.is_file():
        raise FileNotFoundError(f"missing word alignment artifact: {align_path}")

    key_to_pid: dict[str, int] = {}
    content_by_pid: dict[int, str] = {}
    for pid, key, content in db.execute(
        "SELECT id, key, content FROM passages WHERE key IS NOT NULL"
    ):
        key_to_pid[key] = int(pid)
        content_by_pid[int(pid)] = content

    rows: list[AlignRow] = []
    missing_keys = 0
    with gzip.open(align_path, "rt", encoding="utf-8") as gz:
        for line in gz:
            if not line or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            pid = key_to_pid.get(parts[0])
            if pid is None:
                missing_keys += 1
                continue
            rows.append((
                pid,
                int(parts[1]),
                int(parts[2]),
                int(parts[3]),
                parts[4],
                int(parts[5]),
                parts[6],
                parts[7],
                int(parts[8]),
            ))
    if missing_keys:
        raise ValueError(f"{bible_code}: {missing_keys} word_align rows name passage keys absent from this SQLite")

    rows.sort(key=lambda r: (r[0], r[1], r[4], r[5], r[2]))
    if validate:
        errs = validate_word_align(rows, content_by_pid)
        if errs:
            raise ValueError(f"{bible_code}: word_align invariant failures: {errs[:5]}")

    summary: list[tuple[str, str, int]] = []
    if summ_path.is_file():
        with gzip.open(summ_path, "rt", encoding="utf-8") as gz:
            for line in gz:
                if not line:
                    continue
                s, r, n = line.rstrip("\n").split("\t")
                summary.append((s, r, int(n)))
    else:
        summary = build_rendering_summary(rows, content_by_pid)

    db.executescript(WORD_ALIGN_DDL)
    db.execute("DELETE FROM word_align")
    db.execute("DELETE FROM rendering_summary")
    db.executemany("INSERT INTO word_align VALUES (?,?,?,?,?,?,?,?,?)", rows)
    db.executemany("INSERT INTO rendering_summary VALUES (?,?,?)", summary)
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('wordAlign.format', ?)", (WORD_ALIGN_FORMAT,))
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('wordAlign.bible', ?)", (bible_code,))
    return {"word_align": len(rows), "rendering_summary": len(summary)}


# ----------------------------------------------------------------------------- Gold-holdout evaluation

def evaluate_against_gold(
    pred_rows: Sequence[AlignRow],
    gold_rows: Sequence[AlignRow],
    *,
    role_filter: str | None = "content",
) -> dict[str, float]:
    """Compute exact & overlap precision, recall, and F1 against gold `(pid, hk, layer, orig_pos, span)`.

    - **Exact match**: same `(pid, hk, layer, orig_pos)` AND identical `(start_u16, end_u16)`.
    - **Span-overlap match**: same `(pid, hk, layer, orig_pos)` AND overlapping UTF-16 spans
      (handles valid multi-word vs head-word differences like `'ram’s horn'` vs `'horn'`).
    """
    gold_by_key: dict[tuple[int, int, str, int], list[tuple[int, int]]] = collections.defaultdict(list)
    pred_by_key: dict[tuple[int, int, str, int], list[tuple[int, int]]] = collections.defaultdict(list)

    for r in gold_rows:
        if role_filter and r[7] != role_filter:
            continue
        gold_by_key[(r[0], r[1], r[4], r[5])].append((r[2], r[3]))
    for r in pred_rows:
        if role_filter and r[7] != role_filter:
            continue
        pred_by_key[(r[0], r[1], r[4], r[5])].append((r[2], r[3]))

    exact_tp = overlap_tp = 0
    total_pred = sum(len(v) for v in pred_by_key.values())
    total_gold = sum(len(v) for v in gold_by_key.values())

    for k, pspans in pred_by_key.items():
        gspans = gold_by_key.get(k)
        if not gspans:
            continue
        for ps, pe in pspans:
            if any(ps == gs and pe == ge for gs, ge in gspans):
                exact_tp += 1
                overlap_tp += 1
            elif any(max(ps, gs) < min(pe, ge) for gs, ge in gspans):
                overlap_tp += 1

    def prf(tp: int) -> tuple[float, float, float]:
        p = tp / total_pred if total_pred else 0.0
        r = tp / total_gold if total_gold else 0.0
        f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
        return p, r, f1

    ep, er, ef1 = prf(exact_tp)
    op, or_, of1 = prf(overlap_tp)
    return {
        "gold_links": total_gold,
        "pred_links": total_pred,
        "exact_precision": ep,
        "exact_recall": er,
        "exact_f1": ef1,
        "overlap_precision": op,
        "overlap_recall": or_,
        "overlap_f1": of1,
    }


# ----------------------------------------------------------------------------- Visual QA Audit

def highlight_verse(content: str, spans: Sequence[tuple[int, int, str]]) -> str:
    """Insert `[word]{tag}` markers at exact UTF-16 spans into `content` for visual QA."""
    if not spans:
        return content
    mp = u16_to_cp_map(content)
    # Deduplicate overlapping spans (keep longest/first)
    cp_spans: list[tuple[int, int, str]] = []
    for su, eu, tag in sorted(spans, key=lambda x: (x[0], -(x[1] - x[0]), x[2])):
        cs, ce = mp.get(su), mp.get(eu)
        if cs is None or ce is None:
            continue
        if cp_spans and cs < cp_spans[-1][1]:
            # Same span with multiple tags -> combine tag
            prev_s, prev_e, prev_t = cp_spans[-1]
            if cs == prev_s and ce == prev_e and tag not in prev_t.split("/"):
                cp_spans[-1] = (prev_s, prev_e, f"{prev_t}/{tag}")
            continue
        cp_spans.append((cs, ce, tag))

    out: list[str] = []
    cur = 0
    for cs, ce, tag in cp_spans:
        out.append(content[cur:cs])
        out.append(f"[{content[cs:ce]}]({tag})")
        cur = ce
    out.append(content[cur:])
    return "".join(out)


def print_visual_audit(
    bibles_data: dict[str, tuple[list[tuple[int, str, str, str]], list[AlignRow]]],
    hub: VerseHub,
) -> None:
    """Print side-by-side highlighted spans across Bibles for the 8 canonical audit verses."""
    print("\n" + "=" * 92)
    print("VISUAL QA AUDIT — Exact UTF-16 [word] Spans Sliced from Live passages.content")
    print("=" * 92)

    # Index each bible's rows by hk and passage content by pid
    indexed: dict[str, tuple[dict[int, str], dict[int, str], dict[int, list[AlignRow]]]] = {}
    for bcode, (passages, rows) in bibles_data.items():
        c_by_pid = {pid: content for pid, _k, _r, content in passages}
        r_by_pid = {pid: ref for pid, _k, ref, _c in passages}
        by_hk: dict[int, list[AlignRow]] = collections.defaultdict(list)
        for row in rows:
            by_hk[row[1]].append(row)
        indexed[bcode] = (c_by_pid, r_by_pid, by_hk)

    for label, hub_ref, targets in AUDIT_VERSES:
        hk = hub.hub_ref_to_hk.get(hub_ref)
        if hk is None:
            continue
        want_strongs = {s for sgroup, _ in targets for s in sgroup}
        target_desc = ", ".join(f"{'/'.join(sg)} ({hint})" for sg, hint in targets)
        print(f"\n### {label} (hub `{hub_ref}`, hk={hk}) — Targets: {target_desc}")
        for bcode in bibles_data:
            c_by_pid, r_by_pid, by_hk = indexed[bcode]
            hrows = by_hk.get(hk, [])
            if not hrows:
                print(f"  {bcode.upper():8s}: (not in this translation)")
                continue
            # Group by passage_id (usually 1)
            pids = sorted({r[0] for r in hrows})
            for pid in pids:
                content = c_by_pid[pid]
                ref = r_by_pid[pid]
                spans = [
                    (r[2], r[3], r[6])
                    for r in hrows
                    if r[0] == pid and r[6] in want_strongs
                ]
                rendered = highlight_verse(content, spans)
                # Also verify each highlighted slice via u16_slice
                slices = [f"{r[6]}={u16_slice(content, r[2], r[3])!r}@{r[2]}..{r[3]}({r[4]}:{r[5]},c={r[8]})"
                          for r in hrows if r[0] == pid and r[6] in want_strongs]
                print(f"  {bcode.upper():8s} ({ref:10s}): {rendered}")
                print(f"           spans: {', '.join(slices) if slices else '(none matched targets)'}")


# ----------------------------------------------------------------------------- Main orchestration

def align_one_bible(
    bible_code: str,
    passages: Sequence[tuple[int, str, str, str]],
    orig: OriginalCorpus,
    hub: VerseHub,
    pivot_bank: PivotBank,
    study_db: pathlib.Path | None,
    abp_words_tsv: pathlib.Path | None,
) -> tuple[str, list[AlignRow]]:
    """Align a single Bible using its highest-accuracy tier (Gold + clean-room fallback)."""
    rows: list[AlignRow] = []
    covered: set[int] = set()
    tier = "clean-room"

    if bible_code in ("bsb", "msb") and study_db and study_db.is_file():
        rows, covered = align_berean_gold(bible_code, passages, study_db, orig, hub)
        tier = "gold-berean"
    elif bible_code == "abp" and abp_words_tsv and abp_words_tsv.is_file():
        rows, covered = align_abp_gold(passages, abp_words_tsv, orig, hub)
        tier = "gold-abp"
    elif bible_code == "kjv":
        rows, covered = align_kjv_gold(passages, orig, hub)
        tier = "gold-kjv"

    # Run clean-room universal aligner on any uncovered verses (e.g. KJV Apocrypha, or all 33 other Bibles!)
    if len(covered) < len(passages):
        extra = align_bible_universal(
            bible_code, passages, orig, hub, pivot_bank, skip_pids=covered, use_pivot=True
        )
        if extra:
            merged: dict[tuple[int, int, str, int, int], AlignRow] = {
                (r[0], r[1], r[4], r[5], r[2]): r for r in rows
            }
            for r in extra:
                pk = (r[0], r[1], r[4], r[5], r[2])
                if pk not in merged:
                    merged[pk] = r
            rows = sorted(merged.values(), key=lambda r: (r[0], r[1], r[4], r[5], r[2]))
            if tier != "clean-room":
                tier += "+clean-room"

    return tier, rows


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build universal hub-aligned (hk) word alignments across Bibles")
    ap.add_argument("--bundle", required=True, help="bundle-app.sqlite from export_release.py")
    ap.add_argument("--keys", help="keys.sqlite from export_release.py (recommended for §13 stable passage keys)")
    ap.add_argument("--original", required=True, help="original.sqlite (TAHOT hb, TAGNT gnt, Swete lxx)")
    ap.add_argument("--study", help="study.sqlite (Berean gold alignments for BSB & MSB)")
    ap.add_argument("--abp-words", help="abp-words.tsv (gold ABP OT+NT interlinear)")
    ap.add_argument("--releases", help="content releases directory (for versification:hub*)")
    ap.add_argument("--ledger", help="data/ledger.json")
    ap.add_argument("--versification-db", help="alternative: prebuilt versification.sqlite instead of --releases/--ledger")
    ap.add_argument("--out", required=True, help="output directory for <bible>.word_align.tsv.gz artifacts")
    ap.add_argument("--bibles", nargs="*", help="Bible codes to process (default: bsb kjv abp web brenton ylt)")
    ap.add_argument("--all", action="store_true", help="process all Bibles present in --bundle")
    ap.add_argument("--audit", action="store_true", help="print visual QA audit for the 8 canonical verses")
    ap.add_argument("--eval-holdout", action="store_true", help="run gold-holdout F1 evaluation on BSB and KJV")
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    bundle_path = pathlib.Path(args.bundle)
    keys_path = pathlib.Path(args.keys) if args.keys else None
    orig_path = pathlib.Path(args.original)
    study_path = pathlib.Path(args.study) if args.study else None
    abp_path = pathlib.Path(args.abp_words) if args.abp_words else None
    out_dir = pathlib.Path(args.out)

    all_bundle_bibles = list_bundle_bibles(bundle_path)
    if args.all:
        target_bibles = all_bundle_bibles
    elif args.bibles:
        target_bibles = list(args.bibles)
    else:
        target_bibles = ["bsb", "kjv", "abp", "web", "brenton", "ylt"]

    # Always include hub schemes for targets + pivot sources (bsb, kjv) + original layers
    needed_schemes = sorted(set(target_bibles) | {"bsb", "kjv", "hebrew-mt", "gnt", "swete", "swete-og"})
    print(f"[word-align] Loading verse hub ({len(needed_schemes)} schemes)...", flush=True)
    if args.versification_db:
        hub = VerseHub.from_sqlite(pathlib.Path(args.versification_db))
    else:
        if not args.releases or not args.ledger:
            sys.exit("provide either --versification-db or both --releases and --ledger")
        hub = VerseHub.from_releases(pathlib.Path(args.releases), pathlib.Path(args.ledger), schemes=needed_schemes)

    print(f"[word-align] Loading original.sqlite ({orig_path})...", flush=True)
    orig = OriginalCorpus(orig_path, hub)
    print(f"[word-align] Loaded hub ({len(hub.hub_ref_to_hk)} units) + original in {time.monotonic() - t0:.1f}s", flush=True)

    # Build public-domain Gold PivotBank from BSB + KJV (NEVER ABP!)
    pivot_bank = PivotBank()
    gold_cache: dict[str, tuple[list[tuple[int, str, str, str]], dict[int, str], list[AlignRow], set[int]]] = {}

    if "bsb" in all_bundle_bibles and study_path and study_path.is_file():
        ts = time.monotonic()
        bsb_p, bsb_k = load_bible_passages(bundle_path, keys_path, "bsb")
        bsb_rows, bsb_cov = align_berean_gold("bsb", bsb_p, study_path, orig, hub)
        pivot_bank.add_gold_bible("bsb", bsb_p, bsb_rows)
        gold_cache["bsb"] = (bsb_p, bsb_k, bsb_rows, bsb_cov)
        print(f"[word-align] Gold BSB pivot ready: {len(bsb_rows):,} links ({time.monotonic() - ts:.1f}s)", flush=True)

    if "kjv" in all_bundle_bibles:
        ts = time.monotonic()
        kjv_p, kjv_k = load_bible_passages(bundle_path, keys_path, "kjv")
        kjv_rows, kjv_cov = align_kjv_gold(kjv_p, orig, hub)
        pivot_bank.add_gold_bible("kjv", kjv_p, kjv_rows)
        gold_cache["kjv"] = (kjv_p, kjv_k, kjv_rows, kjv_cov)
        print(f"[word-align] Gold KJV pivot ready: {len(kjv_rows):,} links ({time.monotonic() - ts:.1f}s)", flush=True)

    # Optional Gold-Holdout Evaluation (strictly excluding the held-out Bible from PivotBank!)
    eval_results: dict[str, dict] = {}
    if args.eval_holdout:
        print("\n" + "=" * 92)
        print("GOLD-HOLDOUT EVALUATION — Clean-Room Aligner vs Held-Out Gold Labels (Content Words)")
        print("=" * 92)
        for holdout_code in ("bsb", "kjv"):
            if holdout_code not in gold_cache:
                continue
            hp, _hk, hgold, hcov = gold_cache[holdout_code]
            # Restrict to passages covered by gold
            eval_passages = [p for p in hp if p[0] in hcov]
            # 1. Dual-signal (using ONLY the OTHER gold Bible as pivot — strict holdout!)
            t_ev = time.monotonic()
            pred_dual = align_bible_universal(
                holdout_code, eval_passages, orig, hub, pivot_bank,
                exclude_pivots={holdout_code}, use_pivot=True,
            )
            m_dual = evaluate_against_gold(pred_dual, hgold, role_filter="content")
            m_dual["seconds"] = round(time.monotonic() - t_ev, 2)
            # 2. Pure zero-pivot (lexicon + phonetic + FastAlign EM ONLY, zero English pivot!)
            t_ev0 = time.monotonic()
            pred_zero = align_bible_universal(
                holdout_code, eval_passages, orig, hub, None,
                use_pivot=False,
            )
            m_zero = evaluate_against_gold(pred_zero, hgold, role_filter="content")
            m_zero["seconds"] = round(time.monotonic() - t_ev0, 2)
            eval_results[holdout_code] = {"dual_signal_holdout": m_dual, "zero_pivot_em_only": m_zero}
            print(
                f"  Holdout {holdout_code.upper()} (dual-signal, excluding {holdout_code.upper()}): "
                f"Overlap P={m_dual['overlap_precision']:.3f} R={m_dual['overlap_recall']:.3f} F1={m_dual['overlap_f1']:.3f} | "
                f"Exact P={m_dual['exact_precision']:.3f} R={m_dual['exact_recall']:.3f} F1={m_dual['exact_f1']:.3f} ({m_dual['seconds']}s)"
            )
            print(
                f"  Holdout {holdout_code.upper()} (zero-pivot EM+lexicon only):     "
                f"Overlap P={m_zero['overlap_precision']:.3f} R={m_zero['overlap_recall']:.3f} F1={m_zero['overlap_f1']:.3f} | "
                f"Exact P={m_zero['exact_precision']:.3f} R={m_zero['exact_recall']:.3f} F1={m_zero['exact_f1']:.3f} ({m_zero['seconds']}s)"
            )

    # Process all requested Bibles
    manifest_bibles: dict[str, dict] = {}
    audit_data: dict[str, tuple[list[tuple[int, str, str, str]], list[AlignRow]]] = {}
    audit_set = {"bsb", "web", "brenton", "abp", "kjv", "ylt"}

    for bcode in target_bibles:
        tb = time.monotonic()
        if bcode in gold_cache:
            passages, pid_to_key, g_rows, g_cov = gold_cache[bcode]
            if len(g_cov) < len(passages):
                tier, rows = align_one_bible(bcode, passages, orig, hub, pivot_bank, study_path, abp_path)
            else:
                tier = "gold-berean" if bcode == "bsb" else "gold-kjv"
                rows = g_rows
        else:
            passages, pid_to_key = load_bible_passages(bundle_path, keys_path, bcode)
            tier, rows = align_one_bible(bcode, passages, orig, hub, pivot_bank, study_path, abp_path)

        content_by_pid = {pid: content for pid, _k, _r, content in passages}
        errs = validate_word_align(rows, content_by_pid)
        if errs:
            sys.exit(f"FATAL invariant violation in {bcode}: {errs[:5]}")

        summary = build_rendering_summary(rows, content_by_pid)
        info = write_bible_artifacts(out_dir, bcode, tier, rows, summary, pid_to_key, orig.meta)
        info["seconds"] = round(time.monotonic() - tb, 2)
        info["passages"] = len(passages)
        info["aligned_passages"] = len({r[0] for r in rows})
        manifest_bibles[bcode] = info

        if args.audit and (bcode in audit_set or len(target_bibles) <= 8):
            audit_data[bcode] = (passages, rows)

        print(
            f"[word-align] {bcode:8s} ({tier:22s}): "
            f"{info['aligned_passages']:5d}/{info['passages']:5d} passages, "
            f"{info['rows']:7,d} links ({info['content_rows']:,d} content), "
            f"{info['rendering_summary_rows']:6,d} renderings, "
            f"{(info['align_bytes_gz'] + info['summary_bytes_gz']) / 1e6:.2f} MB gz ({info['seconds']:.1f}s)",
            flush=True,
        )

    manifest = {
        "format": WORD_ALIGN_FORMAT,
        "original_meta": orig.meta,
        "total_seconds": round(time.monotonic() - t0, 2),
        "bibles": manifest_bibles,
        "eval_holdout": eval_results,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.audit and audit_data:
        ordered_audit = {b: audit_data[b] for b in ("bsb", "web", "brenton", "abp", "kjv", "ylt") if b in audit_data}
        for b in audit_data:
            if b not in ordered_audit:
                ordered_audit[b] = audit_data[b]
        print_visual_audit(ordered_audit, hub)

    print(f"\n[word-align] Done in {time.monotonic() - t0:.1f}s -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
