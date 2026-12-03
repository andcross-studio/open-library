#!/usr/bin/env python3
"""End-to-end pilot runner for Track 2C (Patristic & Historical Interlinear + Word Study).

Runs the full alignment + morphological tagging + UTF-16 word-span alignment pipeline
against live Cloudflare releases under `$ANDCROSS_CONTENT_DATA/releases/` and
`$ANDCROSS_CONTENT_DATA/inputs/original-pack/original.sqlite` for 4 flagship pilots:

  1. Apostolic Fathers (en <-> grc): 1 Clement, Didache, Barnabas, Ignatius (7 genuine), Polycarp
  2. Eusebius, Life of Constantine (en <-> grc): fathers:npnf201 <-> fathers:orig-greek-cc-by-sa
  3. Augustine, Confessions (en <-> la): fathers:npnf101 & corpus:pg3296 <-> fathers:orig-latin-pd
  4. Augustine, City of God (en <-> la): fathers:npnf102 <-> fathers:orig-latin-pd

Writes prototype SQLite outputs, JSON quality metrics, original-v9 lexicon-gap reports,
and sample gold passages strictly OUTSIDE git (default:
`$ANDCROSS_CONTENT_DATA/inputs/patristic-interlinear-v1/`).
"""
from __future__ import annotations

import argparse
import collections
import dataclasses
import json
import os
import pathlib
import sqlite3
import sys
import time
from typing import Callable

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from align_sections import (  # noqa: E402
    AlignedPassagePair,
    align_work_passages,
    load_english_work,
    load_original_work,
    parse_int_or_roman,
    resolve_release_artifact,
)
from align_words import (  # noqa: E402
    PATRISTIC_INTERLINEAR_FORMAT,
    align_work_words,
    u16_slice,
    write_interlinear_sqlite,
)
from tag_original import (  # noqa: E402
    OriginalLexiconIndex,
    TaggedToken,
    build_tagger,
    summarize_tagging,
)


@dataclasses.dataclass
class WorkSpec:
    pilot_id: str
    work_id: str
    work_label: str
    orig_lang: str
    en_resource: str
    en_mode: str
    en_filter: Callable[[dict], bool]
    orig_resource: str
    orig_work_id: str
    has_books: bool = False
    epistle_prefix: int | None = None
    book_resolver: Callable[[dict], tuple[int | None, int]] | None = None
    book_only_sequential: bool = False


def _anf_work_filter(wid: str, *, only_shorter: bool = False) -> Callable[[dict], bool]:
    def _pred(pl: dict) -> bool:
        wk = pl.get("work")
        if not isinstance(wk, dict) or wk.get("id") != wid:
            return False
        if only_shorter and pl.get("recension") != "shorter":
            return False
        return True
    return _pred


def _eusebius_vc_filter(pl: dict) -> bool:
    wk = pl.get("work")
    if not isinstance(wk, dict):
        return False
    wid = str(wk.get("id") or "")
    return "the-life-of-constantine-book-" in wid


def _eusebius_vc_book_resolver(pl: dict) -> tuple[int | None, int]:
    wk = pl.get("work") or {}
    wid = str(wk.get("id") or "")
    for suf, bk in (("-book-iv", 4), ("-book-iii", 3), ("-book-ii", 2), ("-book-i", 1)):
        if wid.endswith(suf):
            return bk, 0
    return None, 0


def _npnf101_conf_filter(pl: dict) -> bool:
    if pl.get("work_id") != "ccel/npnf101/vi":
        return False
    dp = pl.get("div_path") or []
    # Skip Translator's Preface ('vi.i') and Opinion of Augustine ('vi.ii')
    if len(dp) < 3 or dp[1] in ("vi.i", "vi.ii"):
        return False
    return True


def _npnf101_conf_book_resolver(pl: dict) -> tuple[int | None, int]:
    dp = pl.get("div_path") or []
    if len(dp) < 2:
        return None, 0
    seg = dp[1].split(".")[-1]
    return parse_int_or_roman(seg), 0


def _npnf102_cog_filter(pl: dict) -> bool:
    if pl.get("work_id") != "ccel/npnf102/iv":
        return False
    dp = pl.get("div_path") or []
    # Skip Translator's Preface ('iv.i') and book-root argument paragraphs
    if len(dp) < 3 or dp[1] == "iv.i":
        return False
    return True


def _npnf102_cog_book_resolver(pl: dict) -> tuple[int | None, int]:
    dp = pl.get("div_path") or []
    if len(dp) < 2:
        return None, 0
    d1 = dp[1]
    # In npnf102, 'iv.ii' is Book I (with 'iv.ii.i' = Preface and 'iv.ii.ii' = Chapter 1 -> offset -1)
    if d1 == "iv.ii":
        return 1, -1
    if d1 == "II_1":
        return 2, 0
    seg = d1.split(".")[-1]
    return parse_int_or_roman(seg), 0


def default_pilot_specs() -> list[WorkSpec]:
    return [
        # Pilot 1: Apostolic Fathers (en <-> grc)
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="1clement",
            work_label="1 Clem",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("1clement"),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="1clement",
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="didache",
            work_label="Didache",
            orig_lang="grc",
            en_resource="fathers:anf07",
            en_mode="anf",
            en_filter=_anf_work_filter("the-teaching-of-the-twelve-apostles/the-teaching-of-the-twelve-apostles"),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="didache",
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="barnabas",
            work_label="Barnabas",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("barnabas"),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="barnabas",
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/ephesians",
            work_label="Ignatius Eph",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/ephesians", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/ephesians",
            epistle_prefix=1,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/magnesians",
            work_label="Ignatius Magn",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/magnesians", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/magnesians",
            epistle_prefix=2,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/trallians",
            work_label="Ignatius Trall",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/trallians", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/trallians",
            epistle_prefix=3,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/romans",
            work_label="Ignatius Rom",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/romans", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/romans",
            epistle_prefix=4,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/philadelphians",
            work_label="Ignatius Phld",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/philadelphians", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/philadelphians",
            epistle_prefix=5,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/smyrnaeans",
            work_label="Ignatius Smyrn",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/smyrnaeans", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/smyrnaeans",
            epistle_prefix=6,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="ignatius/to-polycarp",
            work_label="Ignatius Pol",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("ignatius/to-polycarp", only_shorter=True),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="ignatius/to-polycarp",
            epistle_prefix=7,
        ),
        WorkSpec(
            pilot_id="pilot1_apostolic_fathers",
            work_id="polycarp",
            work_label="Polycarp Phil",
            orig_lang="grc",
            en_resource="fathers:anf01",
            en_mode="anf",
            en_filter=_anf_work_filter("polycarp"),
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="polycarp",
        ),
        # Pilot 2: Eusebius, Life of Constantine (en <-> grc)
        WorkSpec(
            pilot_id="pilot2_eusebius_vc",
            work_id="eusebius/life-of-constantine",
            work_label="Eusebius VC",
            orig_lang="grc",
            en_resource="fathers:npnf201",
            en_mode="anf",
            en_filter=_eusebius_vc_filter,
            orig_resource="fathers:orig-greek-cc-by-sa",
            orig_work_id="eusebius/life-of-constantine",
            has_books=True,
            book_resolver=_eusebius_vc_book_resolver,
        ),
        # Pilot 3a: Augustine, Confessions — NPNF101 (Pilkington, explicit Book.Chapter.Section)
        WorkSpec(
            pilot_id="pilot3_augustine_confessions",
            work_id="augustine/confessions-npnf101",
            work_label="Augustine Conf.",
            orig_lang="la",
            en_resource="fathers:npnf101",
            en_mode="npnf_ccel",
            en_filter=_npnf101_conf_filter,
            orig_resource="fathers:orig-latin-pd",
            orig_work_id="augustine/confessions",
            has_books=True,
            book_resolver=_npnf101_conf_book_resolver,
        ),
        # Pilot 3b: Augustine, Confessions — corpus:pg3296 (Pusey, book-sequential)
        WorkSpec(
            pilot_id="pilot3_augustine_confessions_pg3296",
            work_id="augustine/confessions-pg3296",
            work_label="Augustine Conf. (Pusey)",
            orig_lang="la",
            en_resource="corpus:pg3296",
            en_mode="pg_book",
            en_filter=lambda pl: pl.get("record") == "passage" and pl.get("kind") == "paragraph",
            orig_resource="fathers:orig-latin-pd",
            orig_work_id="augustine/confessions",
            has_books=True,
            book_only_sequential=True,
        ),
        # Pilot 4: Augustine, City of God (en <-> la)
        WorkSpec(
            pilot_id="pilot4_augustine_city_of_god",
            work_id="augustine/city-of-god",
            work_label="Augustine Civ. Dei",
            orig_lang="la",
            en_resource="fathers:npnf102",
            en_mode="npnf_ccel",
            en_filter=_npnf102_cog_filter,
            orig_resource="fathers:orig-latin-pd",
            orig_work_id="augustine/city-of-god",
            has_books=True,
            book_resolver=_npnf102_cog_book_resolver,
        ),
    ]


def _extract_gold_sample(
    pair: AlignedPassagePair,
    orig_toks: list[TaggedToken],
    align_rows: list[tuple],
    original_con: sqlite3.Connection,
    max_tokens: int = 18,
) -> dict:
    """Build a human-verifiable gold sample showing EN text + aligned original tokens + original.sqlite lookup."""
    pid = pair.en.passage_id
    by_orig: dict[int, list[tuple[str, str, int]]] = collections.defaultdict(list)
    for r in align_rows:
        if r[0] == pid:
            span_txt = u16_slice(pair.en.text, r[1], r[2])
            by_orig[r[4]].append((span_txt, r[6], r[7]))

    sample_toks = []
    for pos, t in enumerate(orig_toks[:max_tokens]):
        lex_lookup = None
        if t.in_original_sqlite and t.lexicon_row_id is not None:
            row = original_con.execute(
                "SELECT id, strongs, lemma, gloss, source FROM lexicon WHERE id = ?",
                (t.lexicon_row_id,),
            ).fetchone()
            if row:
                art_kinds = [
                    r[0]
                    for r in original_con.execute(
                        "SELECT DISTINCT kind FROM study_article WHERE strongs = ?",
                        (row[1] or "",),
                    )
                ] if row[1] else []
                lex_lookup = {
                    "lexicon_id": row[0],
                    "lemma_id": row[1] or "",
                    "lemma": row[2],
                    "gloss": row[3],
                    "source": row[4],
                    "study_articles": art_kinds,
                }
        sample_toks.append({
            "orig_pos": pos,
            "wire_6": [t.surface, t.lemma_id, t.lemma, t.morph, t.gloss, t.translit],
            "aligned_en": [{"span": s, "role": rl, "conf": cf} for s, rl, cf in by_orig.get(pos, ())],
            "original_sqlite": lex_lookup,
        })
    return {
        "work_id": pair.en.work_id,
        "canonical_ref": pair.canonical_ref,
        "orig_ref": pair.orig_ref,
        "relation": pair.relation,
        "en_excerpt": pair.en.text[:320],
        "orig_excerpt": pair.orig_text[:320],
        "tokens": sample_toks,
    }


def main() -> int:
    data_root = pathlib.Path(os.environ.get("ANDCROSS_CONTENT_DATA", "build/andcross-content")).expanduser()
    ap = argparse.ArgumentParser(description="Run Track 2C patristic interlinear pilots against live releases.")
    ap.add_argument("--releases", default=str(data_root / "releases"))
    ap.add_argument("--ledger", default=str(data_root / "ledger.json"))
    ap.add_argument("--original", default=str(data_root / "inputs" / "original-pack" / "original.sqlite"))
    ap.add_argument("--latin-sources", default=str(data_root / "scratch" / "original-sources"))
    ap.add_argument("--out", default=str(data_root / "inputs" / "patristic-interlinear-v1"))
    ap.add_argument("--pilots", nargs="*", help="Optional subset of pilot_ids to run")
    args = ap.parse_args()

    releases_dir = pathlib.Path(args.releases).expanduser()
    ledger_path = pathlib.Path(args.ledger).expanduser()
    original_path = pathlib.Path(args.original).expanduser()
    latin_src = pathlib.Path(args.latin_sources).expanduser() if args.latin_sources else None
    out_dir = pathlib.Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    print(f"Loading original.sqlite lexicon index from {original_path}...", flush=True)
    index = OriginalLexiconIndex(
        original_path,
        load_grc_forms=True,
        load_la_forms=not (latin_src and (latin_src / "latin" / "whitaker-DICTLINE.GEN").is_file()),
    )
    print(
        f"  Loaded {len(index.by_id):,} lexicon entries, "
        f"{len(index.grc_exact_forms):,} GNT/LXX exact forms ({time.time() - t0:.1f}s)",
        flush=True,
    )

    taggers: dict[str, object] = {}
    specs = default_pilot_specs()
    if args.pilots:
        want = set(args.pilots)
        specs = [s for s in specs if s.pilot_id in want]

    needed_langs = {s.orig_lang for s in specs}
    for lang in sorted(needed_langs):
        t1 = time.time()
        taggers[lang] = build_tagger(lang, index, latin_sources_dir=latin_src if lang == "la" else None)
        mode = getattr(taggers[lang], "mode", lang)
        print(f"  Initialized {lang} tagger ({mode}) in {time.time() - t1:.1f}s", flush=True)

    # Group works by pilot_id so each pilot writes its own prototype SQLite DB
    by_pilot: dict[str, list[WorkSpec]] = collections.defaultdict(list)
    for sp in specs:
        by_pilot[sp.pilot_id].append(sp)

    orig_con = sqlite3.connect(f"file:{original_path}?mode=ro", uri=True)
    report: dict[str, dict] = {}
    samples_all: list[dict] = []

    try:
        for pilot_id, work_specs in by_pilot.items():
            pt0 = time.time()
            print(f"\n=== Running {pilot_id} ({len(work_specs)} work(s)) ===", flush=True)
            pilot_pairs: list[AlignedPassagePair] = []
            pilot_tagged: list[list[TaggedToken]] = []
            pilot_rows: list[tuple] = []
            work_metrics: dict[str, dict] = {}
            next_pid = 1

            for sp in work_specs:
                en_path = resolve_release_artifact(releases_dir, ledger_path, sp.en_resource)
                or_path = resolve_release_artifact(releases_dir, ledger_path, sp.orig_resource)

                en_passages = load_english_work(
                    en_path,
                    resource_id=sp.en_resource,
                    work_id=sp.work_id,
                    mode=sp.en_mode,
                    work_filter=sp.en_filter,
                    has_books=sp.has_books,
                    book_resolver=sp.book_resolver,
                )
                orig_passages = load_original_work(
                    or_path,
                    resource_id=sp.orig_resource,
                    work_id=sp.orig_work_id,
                    orig_lang=sp.orig_lang,
                    has_books=sp.has_books,
                    epistle_prefix=sp.epistle_prefix,
                )

                aligned, sec_stats = align_work_passages(
                    en_passages,
                    orig_passages,
                    work_label=sp.work_label,
                    book_only_sequential=sp.book_only_sequential,
                )
                # Assign unique passage_ids across works in the same pilot SQLite
                for p in aligned:
                    p.en.passage_id = next_pid
                    next_pid += 1

                tagger = taggers[sp.orig_lang]
                if sp.orig_lang == "la":
                    tagged_list = [
                        tagger.tag_passage(p.orig_text, parallel_glosses=p.en.text.split())
                        for p in aligned
                    ]
                else:
                    tagged_list = [tagger.tag_passage(p.orig_text) for p in aligned]
                tag_stats = summarize_tagging(tagged_list)

                align_rows, word_stats = align_work_words(aligned, tagged_list, index=index)

                pilot_pairs.extend(aligned)
                pilot_tagged.extend(tagged_list)
                pilot_rows.extend(align_rows)

                work_metrics[sp.work_id] = {
                    "section_align": sec_stats,
                    "tagging": tag_stats,
                    "word_align": word_stats,
                }
                print(
                    f"  {sp.work_id:34s} | sec={sec_stats['section_pct']:5.1f}% "
                    f"({sec_stats['en_sections_aligned']}/{sec_stats['en_sections_total']}), "
                    f"en_p={sec_stats['en_pct']:5.1f}% ({sec_stats['en_aligned']}/{sec_stats['en_passages']}) | "
                    f"lem={tag_stats['lemmatized_pct']:5.1f}%, origDB={tag_stats['linked_sqlite_pct']:5.1f}% | "
                    f"en_content={word_stats['en_content_aligned_pct']:5.1f}%",
                    flush=True,
                )

                # Capture first substantive aligned passage as a gold sample for key works
                if aligned and sp.work_id in (
                    "1clement",
                    "didache",
                    "ignatius/ephesians",
                    "eusebius/life-of-constantine",
                    "augustine/confessions-npnf101",
                    "augustine/city-of-god",
                ):
                    pick_idx = 0
                    for idx_cand, cand_p in enumerate(aligned[:5]):
                        if len(cand_p.en.text) >= 120 and len(tagged_list[idx_cand]) >= 12:
                            pick_idx = idx_cand
                            break
                    samples_all.append(
                        _extract_gold_sample(aligned[pick_idx], tagged_list[pick_idx], align_rows, orig_con)
                    )

            # Write prototype additive SQLite DB outside git
            db_path = out_dir / f"{pilot_id}.interlinear.sqlite"
            if db_path.exists():
                db_path.unlink()
            db_counts = write_interlinear_sqlite(
                db_path,
                pilot_pairs,
                pilot_tagged,
                pilot_rows,
                meta={
                    "format": PATRISTIC_INTERLINEAR_FORMAT,
                    "pilot_id": pilot_id,
                    "min_app_pack_schema": "1",
                },
                validate=True,
            )

            # Aggregate pilot totals
            tot_en_p = sum(w["section_align"]["en_passages"] for w in work_metrics.values())
            tot_en_al = sum(w["section_align"]["en_aligned"] for w in work_metrics.values())
            tot_sec = sum(w["section_align"]["en_sections_total"] for w in work_metrics.values())
            tot_sec_al = sum(w["section_align"]["en_sections_aligned"] for w in work_metrics.values())
            agg_tag = summarize_tagging(pilot_tagged)
            tot_ec = sum(w["word_align"]["en_content_tokens"] for w in work_metrics.values())
            tot_ec_al = sum(w["word_align"]["en_content_aligned"] for w in work_metrics.values())
            tot_ea = sum(w["word_align"]["en_total_tokens"] for w in work_metrics.values())
            tot_ea_al = sum(w["word_align"]["en_all_aligned"] for w in work_metrics.values())

            report[pilot_id] = {
                "sqlite_path": str(db_path),
                "sqlite_bytes": db_path.stat().st_size,
                "table_counts": db_counts,
                "elapsed_sec": round(time.time() - pt0, 2),
                "aggregate": {
                    "sections_aligned": tot_sec_al,
                    "sections_total": tot_sec,
                    "section_pct": round(100.0 * tot_sec_al / max(tot_sec, 1), 2),
                    "en_passages_aligned": tot_en_al,
                    "en_passages_total": tot_en_p,
                    "en_passages_pct": round(100.0 * tot_en_al / max(tot_en_p, 1), 2),
                    "orig_tokens_total": agg_tag["total_tokens"],
                    "orig_lemmatized_pct": agg_tag["lemmatized_pct"],
                    "orig_linked_sqlite_pct": agg_tag["linked_sqlite_pct"],
                    "orig_linked_lemma_key_pct": agg_tag["linked_lemma_key_pct"],
                    "en_content_tokens": tot_ec,
                    "en_content_aligned": tot_ec_al,
                    "en_content_aligned_pct": round(100.0 * tot_ec_al / max(tot_ec, 1), 2),
                    "en_all_aligned_pct": round(100.0 * tot_ea_al / max(tot_ea, 1), 2),
                },
                "works": work_metrics,
            }
            agg = report[pilot_id]["aggregate"]
            print(
                f"  ==> {pilot_id} AGG: sec={agg['section_pct']}% ({tot_sec_al}/{tot_sec}), "
                f"passages={agg['en_passages_pct']}% ({tot_en_al}/{tot_en_p}), "
                f"orig_lem={agg['orig_lemmatized_pct']}%, orig_sqlite={agg['orig_linked_sqlite_pct']}%, "
                f"en_content={agg['en_content_aligned_pct']}%, "
                f"db={db_path.stat().st_size / 1024:.1f} KiB ({report[pilot_id]['elapsed_sec']}s)",
                flush=True,
            )
    finally:
        orig_con.close()

    # Export / merge metrics, lexicon gaps for original v9, and gold samples
    metrics_path = out_dir / "pilot_metrics.json"
    gaps_path = out_dir / "lexicon_gaps_v9.json"
    samples_path = out_dir / "gold_samples.json"

    if args.pilots and metrics_path.is_file():
        merged_report = json.loads(metrics_path.read_text(encoding="utf-8"))
        merged_report.update(report)
        report = merged_report

    lexicon_gaps: dict[str, list[dict]] = (
        json.loads(gaps_path.read_text(encoding="utf-8"))
        if (args.pilots and gaps_path.is_file())
        else {}
    )
    for lang, tg in taggers.items():
        gaps = []
        for key_tuple, cnt in tg.missing_lemmas.most_common(100):
            gaps.append({"key": key_tuple[0], "lemma": key_tuple[1], "gloss": key_tuple[2], "count": cnt})
        lexicon_gaps[lang] = gaps

    if args.pilots and samples_path.is_file():
        old_samples = json.loads(samples_path.read_text(encoding="utf-8"))
        new_wids = {s["work_id"] for s in samples_all}
        samples_all = [s for s in old_samples if s["work_id"] not in new_wids] + samples_all

    metrics_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    gaps_path.write_text(json.dumps(lexicon_gaps, indent=2, ensure_ascii=False), encoding="utf-8")
    samples_path.write_text(json.dumps(samples_all, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote pilot artifacts to {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
