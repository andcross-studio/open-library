#!/usr/bin/env python3
"""Historical Heresies Primary Sources & Ecumenical Refutation Cross-Links Wave.

Reuses `cc0/pipelines/historic-books/` conventions (licensing, scripture, parsers, normalize) to
ingest strictly Worldwide Public Domain (US pub <= 1930 AND EU/UK author/translator/editor
death <= 1955) primary texts & preserved ancient fragments across all major historical
heresies, explicitly badged:
  - stream_id: "historical-heresy"
  - streams: ["historical-heresy"]
  - category: "historical-heresy"
  - heresy_family: arianism | monarchianism | marcionism | gnosticism | montanism |
                   manichaeism | donatism | pelagianism | nestorianism | eutychianism |
                   socinianism
  - condemned_by: structured conciliar/treatise condemnations
  - orthodox_refutations: stable cross-reference pointers to existing ANF/NPNF resources

Subcommands:
  verify   --manifest FILE [--require-pinned]
  fetch    --manifest FILE --sources-dir DIR [--only ID ...] [--force]
  pin      --manifest FILE --sources-dir DIR [--only ID ...] [--force]
  build    --manifest FILE --sources-dir DIR --out-dir DIR [--only ID ...]

Python 3.9+, standard library only. Built outputs always stay outside git.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ingest import git_head_info, http_get_bytes, sha256_file  # noqa: E402
from licensing import (  # noqa: E402
    CANONICAL_HERESY_FAMILIES,
    LicensingError,
    assert_clean_heresy_manifest,
)
from normalize import (  # noqa: E402
    build_andcross_book_records,
    build_early_christian_points,
    write_jsonl_gz,
)
from parsers import parse_source  # noqa: E402

DEFAULT_MANIFEST = HERE / "sources_historical_heresies.json"
DEFAULT_SOURCES_DIR = Path(
    os.environ.get(
        "ANDCROSS_HERESY_SOURCES",
        str(HERE / ".data" / "sources" / "historical-heresies"),
    )
)
DEFAULT_OUT_DIR = Path(
    os.environ.get(
        "ANDCROSS_HERESY_OUT",
        str(HERE / ".data" / "inputs" / "historical-heresies"),
    )
)
LEDGER_PATH = REPO / "series-data" / "content" / "ledger.json"

DOSSIER_TITLES: Dict[str, str] = {
    "arianism": "Arianism — Primary Letters, Thalia Fragments & Anomoean Witnesses",
    "monarchianism": "Monarchianism & Sabellianism — Noetus, Praxeas, Sabellius & Paul of Samosata",
    "marcionism": "Marcionism — Antitheses, Gospel & Apostolikon Witnesses",
    "gnosticism": "Early Gnosticism — Ptolemy, Valentinus, Basilides, Heracleon, Pistis Sophia & Bardaisan",
    "montanism": "Montanism — Preserved Oracles of Montanus, Priscilla & Maximilla",
    "manichaeism": "Manichaeism — Mani's Fundamental Epistle, Faustus, Fortunatus & Acta Archelai",
    "donatism": "Donatism — Primary Conciliar/Imperial Acts (Optatus) & Letters of Petilian",
    "pelagianism": "Pelagianism — Pelagius (Demetrias, On Nature, Libellus Fidei), Caelestius & Julian",
    "nestorianism": "Nestorianism — Ephesus Acts, Nestorius's Letters & Loofs's Nestoriana Fragments",
    "eutychianism": "Eutychianism — Eutyches's Admissions (448) & Chalcedon Acts (451)",
    "socinianism": "Socinianism — The Racovian Catechism (tr. Thomas Rees, 1818)",
}


def load_known_ledger_resources(ledger_path: Path = LEDGER_PATH) -> Optional[frozenset[str]]:
    if not ledger_path.exists():
        return None
    data = json.loads(ledger_path.read_text("utf-8"))
    return frozenset(data.get("resources", {}).keys())


def fetch_sacred_texts_bundle(
    index_url: str,
    page_href_regex: str,
    *,
    start_page: Optional[str] = None,
    end_page: Optional[str] = None,
) -> bytes:
    """Fetch a deterministic JSON bundle of HTML chapters from archive.sacred-texts.com."""
    index_html = http_get_bytes(index_url, timeout=45).decode("utf-8", "replace")
    base_url = index_url.rsplit("/", 1)[0] + "/"
    raw_pairs = re.findall(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', index_html, re.S | re.I)
    href_rx = re.compile(page_href_regex, re.I)

    seen: Set[str] = set()
    targets: List[Tuple[str, str]] = []
    started = start_page is None
    for href, label in raw_pairs:
        if not href_rx.fullmatch(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        if not started:
            if href == start_page:
                started = True
            else:
                continue
        clean_lbl = re.sub(r"<[^>]+>|\s+", " ", label).strip() or href
        targets.append((href, clean_lbl))
        if end_page and href == end_page:
            break

    if not targets:
        raise ValueError(f"No matching chapter links found at {index_url} for {page_href_regex!r}")

    def fetch_one(pair: Tuple[str, str]) -> Dict[str, str]:
        href, title = pair
        full_url = urllib.parse.urljoin(base_url, href)
        page_html = http_get_bytes(full_url, timeout=45).decode("utf-8", "replace")
        return {"href": href, "url": full_url, "title": title, "html": page_html}

    pages: List[Dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for item in ex.map(fetch_one, targets):
            pages.append(item)

    bundle = {
        "bundle_type": "sacred_texts_html",
        "index_url": index_url,
        "pages": pages,
    }
    return (json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode("utf-8")


def fetch_tertullian_bundle(pages_spec: List[Dict[str, str]]) -> bytes:
    """Fetch a deterministic JSON bundle of Tertullian Project HTML pages."""

    def fetch_one(spec: Dict[str, str]) -> Dict[str, str]:
        url = spec["url"]
        title = spec["title"]
        page_html = http_get_bytes(url, timeout=45).decode("utf-8", "replace")
        return {"url": url, "title": title, "html": page_html}

    pages: List[Dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for item in ex.map(fetch_one, pages_spec):
            pages.append(item)

    bundle = {
        "bundle_type": "tertullian_project_html",
        "pages": pages,
    }
    return (json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode("utf-8")


def download_heresy_entry(sources_dir: Path, entry: Dict[str, Any], *, force: bool = False) -> Path:
    dest = sources_dir / entry["local_file"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 100 and not force:
        return dest
    fmt = entry["format"]
    if fmt == "sacred_texts_bundle":
        fc = entry["fetch_config"]
        data = fetch_sacred_texts_bundle(
            entry["url"],
            fc["page_href_regex"],
            start_page=fc.get("start_page"),
            end_page=fc.get("end_page"),
        )
        dest.write_bytes(data)
    elif fmt == "tertullian_bundle":
        fc = entry["fetch_config"]
        data = fetch_tertullian_bundle(fc["pages"])
        dest.write_bytes(data)
    else:
        data = http_get_bytes(entry["url"], timeout=90)
        dest.write_bytes(data)
    return dest


def load_manifest(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def _dedupe_dicts(items: List[Dict[str, Any]], key_fields: Tuple[str, ...]) -> List[Dict[str, Any]]:
    seen: Set[Tuple[Any, ...]] = set()
    out: List[Dict[str, Any]] = []
    for item in items:
        k = tuple(item.get(f) for f in key_fields)
        if k not in seen:
            seen.add(k)
            out.append(item)
    return out


def build_aggregated_volume_points(
    works_by_resource: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]]
) -> List[Dict[str, Any]]:
    """Build one clean `record: "volume"` point per resource_id for combined wave exports."""
    vol_points: List[Dict[str, Any]] = []
    for resource_id in sorted(works_by_resource):
        items = works_by_resource[resource_id]
        entries = [e for e, _ in items]
        stats_list = [s for _, s in items]

        families = sorted({e["heresy_family"] for e in entries})
        primary_family = families[0]
        ages = sorted({e["age_id"] for e in entries})
        langs = sorted({e.get("language", "en") for e in entries})
        is_orig = all(bool(e.get("is_original", False)) for e in entries)
        lics = sorted({e["license"] for e in entries})
        min_start = min(int(e["date_start"]) for e in entries)
        max_end = max(int(e["date_end"]) for e in entries)
        min_cent = min(int(e["century"]) for e in entries)

        total_passages = sum(s["passages"] for s in stats_list)
        total_notes = sum(s["notes"] for s in stats_list)
        total_refs = sum(s["scripture_refs"] for s in stats_list)

        all_condemned = _dedupe_dicts(
            [c for e in entries for c in e["condemned_by"]],
            ("authority", "year"),
        )
        all_refutations = _dedupe_dicts(
            [r for e in entries for r in e["orthodox_refutations"]],
            ("resource", "title", "section"),
        )
        works_summaries = [
            {
                "work_id": e["work_id"],
                "work_title": e["title"],
                "author": e["author"],
                "author_short": e["author_short"],
                "age_id": e["age_id"],
                "date_start": int(e["date_start"]),
                "date_end": int(e["date_end"]),
                "century": int(e["century"]),
                "language": e.get("language", "en"),
                "stream_id": e["stream_id"],
                "streams": list(e["streams"]),
                "category": e["category"],
                "heresy_family": e["heresy_family"],
                "witness_source": e["witness_source"],
                "condemned_by": e["condemned_by"],
                "orthodox_refutations": e["orthodox_refutations"],
                "passages": s["passages"],
                "notes": s["notes"],
                "scripture_refs": s["scripture_refs"],
            }
            for e, s in items
        ]

        if resource_id == "heresy:orig-greek-cc-by-sa":
            title = "Historical Heresies — Original Greek Primary Texts (Epiphanius Panarion 33: Ptolemy to Flora)"
        else:
            title = DOSSIER_TITLES.get(primary_family, f"Historical Heresy Dossier: {primary_family}")

        meta_payload: Dict[str, Any] = {
            "record": "volume",
            "resource": resource_id,
            "kind": "volume",
            "ref": resource_id,
            "label": title,
            "title": title,
            "author": ", ".join(sorted({e["author_short"] for e in entries})),
            "author_short": primary_family.title(),
            "age_id": ages[0],
            "age_ids": ages,
            "date_start": min_start,
            "date_end": max_end,
            "century": min_cent,
            "language": langs[0] if len(langs) == 1 else "mul",
            "languages": langs,
            "is_original": is_orig,
            "license": lics[0] if len(lics) == 1 else "pd",
            "stream_id": "historical-heresy",
            "streams": ["historical-heresy"],
            "category": "historical-heresy",
            "heresy_family": primary_family,
            "heresy_families": families,
            "condemned_by": all_condemned,
            "orthodox_refutations": all_refutations,
            "counts": {
                "total": total_passages + total_notes,
                "passages": total_passages,
                "notes": total_notes,
                "scripture_refs": total_refs,
                "works": len(works_summaries),
                "vectors": 0,
            },
            "works": works_summaries,
        }
        vol_points.append({"id": f"meta:{resource_id}", "payload": meta_payload, "vectors": {}})
    return vol_points


def cmd_verify(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    known_res = load_known_ledger_resources()
    assert_clean_heresy_manifest(manifest, known_resources=known_res)
    sources = manifest.get("sources", [])

    # Ensure every canonical heresy family is covered
    covered = {s["heresy_family"] for s in sources}
    missing_families = sorted(CANONICAL_HERESY_FAMILIES - covered)
    if missing_families:
        print(f"ERROR: missing canonical heresy families: {missing_families}", file=sys.stderr)
        return 1

    missing_hashes = [s["id"] for s in sources if not s.get("sha256") or not s.get("bytes")]
    if args.require_pinned and missing_hashes:
        print(f"ERROR: unpinned sources without sha256/bytes: {missing_hashes}", file=sys.stderr)
        return 1

    print(
        f"OK: {len(sources)} historical-heresy works across {len(covered)} families "
        f"verified against dual-jurisdiction Worldwide PD, badging, and ANF/NPNF refutation rules"
    )
    return 0


def cmd_fetch(args: argparse.Namespace, *, pin: bool = False) -> int:
    manifest_path = Path(args.manifest)
    manifest = load_manifest(manifest_path)
    known_res = load_known_ledger_resources()
    assert_clean_heresy_manifest(manifest, known_resources=known_res)
    sources_dir = Path(args.sources_dir)
    only = set(args.only or [])

    fetched_files: Dict[str, Tuple[int, str]] = {}
    for entry in manifest["sources"]:
        if only and entry["id"] not in only and entry["work_id"] not in only:
            continue
        lf = entry["local_file"]
        if lf not in fetched_files:
            dest = download_heresy_entry(sources_dir, entry, force=bool(getattr(args, "force", False)))
            sz = dest.stat().st_size
            digest = sha256_file(dest)
            fetched_files[lf] = (sz, digest)
            print(f"  [{entry['id']:42s}] {sz:>10,d} B  sha256={digest[:16]}...  ({lf})")
        else:
            sz, digest = fetched_files[lf]

        if pin:
            entry["bytes"] = sz
            entry["sha256"] = digest
        else:
            exp_hash = entry.get("sha256")
            exp_bytes = entry.get("bytes")
            if exp_hash and exp_hash != digest:
                raise SystemExit(f"SHA-256 mismatch for {entry['id']} ({lf}): expected {exp_hash}, got {digest}")
            if exp_bytes and exp_bytes != sz:
                raise SystemExit(f"Byte-length mismatch for {entry['id']} ({lf}): expected {exp_bytes}, got {sz}")

    if pin:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Pinned {len(fetched_files)} unique raw source files into {manifest_path}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    known_res = load_known_ledger_resources()
    assert_clean_heresy_manifest(manifest, known_resources=known_res)
    sources_dir = Path(args.sources_dir)
    out_dir = Path(args.out_dir)
    only = set(args.only or [])
    commit, dirty = git_head_info()

    points_dir = out_dir / "points"
    books_dir = out_dir / "andcross-book"
    points_dir.mkdir(parents=True, exist_ok=True)
    books_dir.mkdir(parents=True, exist_ok=True)

    pd_content_points: List[Dict[str, Any]] = []
    ccbysa_content_points: List[Dict[str, Any]] = []
    pd_by_resource: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = collections.defaultdict(list)
    ccbysa_by_resource: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = collections.defaultdict(list)

    report_works: List[Dict[str, Any]] = []
    dossier_summary: Dict[str, Dict[str, Any]] = {}
    refutations_index: Dict[str, Any] = {
        "wave": manifest.get("wave", "historical-heresies-wave1"),
        "stream_id": "historical-heresy",
        "category": "historical-heresy",
        "dossiers": {},
        "works": {},
    }

    total_passages = 0
    total_notes = 0
    total_refs = 0
    total_refutation_links = 0

    for entry in manifest["sources"]:
        if only and entry["id"] not in only and entry["work_id"] not in only:
            continue
        raw_path = sources_dir / entry["local_file"]
        if not raw_path.exists():
            raise SystemExit(f"Missing cached source {raw_path}; run fetch first.")

        if entry.get("sha256"):
            got_hash = sha256_file(raw_path)
            if got_hash != entry["sha256"]:
                raise SystemExit(f"SHA-256 mismatch on {raw_path}: expected {entry['sha256']}, got {got_hash}")

        blocks = parse_source(raw_path, entry)
        if not blocks:
            raise SystemExit(f"Parser returned 0 blocks for {entry['id']} ({raw_path})")

        points, stats = build_early_christian_points(entry, blocks, strict_hygiene=True)
        book_records, book_meta = build_andcross_book_records(entry, blocks, commit=commit, dirty=dirty)

        # Runtime guard: assert every emitted point carries explicit historical-heresy badging & orthodox_refutations
        for pt in points:
            pl = pt["payload"]
            if pl.get("stream_id") != "historical-heresy" or pl.get("category") != "historical-heresy":
                raise LicensingError(f"{entry['work_id']}: emitted point {pt['id']} missing historical-heresy badge")
            if not pl.get("orthodox_refutations"):
                raise LicensingError(f"{entry['work_id']}: emitted point {pt['id']} missing orthodox_refutations")

        p_out = points_dir / f"{entry['work_id']}.points.jsonl.gz"
        p_bytes, p_sha = write_jsonl_gz(p_out, points)

        b_out = books_dir / f"{entry['work_id']}.content.jsonl.gz"
        b_bytes, b_sha = write_jsonl_gz(b_out, book_records)
        (books_dir / f"{entry['work_id']}.meta.json").write_text(
            json.dumps(book_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        stats["points_file"] = str(p_out.name)
        stats["points_bytes"] = p_bytes
        stats["points_sha256"] = p_sha
        stats["book_file"] = str(b_out.name)
        stats["book_bytes"] = b_bytes
        stats["book_sha256"] = b_sha
        stats["pub_year"] = int(entry["pub_year"])
        stats["death_year"] = int(entry["death_year"])
        report_works.append(stats)

        # Route content points (excluding per-work volume meta, which is aggregated per resource below)
        content_only = [r for r in points if r["payload"].get("record") != "volume"]
        is_ccbysa = str(entry["license"]).startswith("cc-by-sa")
        res_id = entry["resource_id"]
        if is_ccbysa:
            ccbysa_content_points.extend(content_only)
            ccbysa_by_resource[res_id].append((entry, stats))
        else:
            pd_content_points.extend(content_only)
            pd_by_resource[res_id].append((entry, stats))

        total_passages += stats["passages"]
        total_notes += stats["notes"]
        total_refs += stats["scripture_refs"]
        total_refutation_links += len(entry["orthodox_refutations"])

        fam = entry["heresy_family"]
        ds = dossier_summary.setdefault(
            fam,
            {
                "heresy_family": fam,
                "title": DOSSIER_TITLES.get(fam, fam),
                "works_count": 0,
                "passages": 0,
                "notes": 0,
                "scripture_refs": 0,
                "orthodox_refutation_links": 0,
                "orthodox_refutation_resources": set(),
                "work_ids": [],
            },
        )
        ds["works_count"] += 1
        ds["passages"] += stats["passages"]
        ds["notes"] += stats["notes"]
        ds["scripture_refs"] += stats["scripture_refs"]
        ds["orthodox_refutation_links"] += len(entry["orthodox_refutations"])
        ds["orthodox_refutation_resources"].update(r["resource"] for r in entry["orthodox_refutations"])
        ds["work_ids"].append(entry["work_id"])

        refutations_index["works"][entry["work_id"]] = {
            "resource_id": res_id,
            "title": entry["title"],
            "author": entry["author"],
            "heresy_family": fam,
            "stream_id": entry["stream_id"],
            "category": entry["category"],
            "condemned_by": entry["condemned_by"],
            "orthodox_refutations": entry["orthodox_refutations"],
        }

        print(
            f"  OK {entry['work_id']:44s} [{fam:13s}] lang={stats['language']:3s} "
            f"passages={stats['passages']:5,d} notes={stats['notes']:4,d} "
            f"refs={stats['scripture_refs']:5,d} xrefs={len(entry['orthodox_refutations'])}"
        )

    # Finalize dossier summaries & refutation index
    for fam in sorted(dossier_summary):
        ds = dossier_summary[fam]
        ds["orthodox_refutation_resources"] = sorted(ds["orthodox_refutation_resources"])
        fam_entries = [e for e in manifest["sources"] if e["heresy_family"] == fam and (not only or e["id"] in only or e["work_id"] in only)]
        refutations_index["dossiers"][fam] = {
            "title": DOSSIER_TITLES.get(fam, fam),
            "work_ids": ds["work_ids"],
            "condemned_by": _dedupe_dicts(
                [c for e in fam_entries for c in e["condemned_by"]],
                ("authority", "year"),
            ),
            "orthodox_refutations": _dedupe_dicts(
                [r for e in fam_entries for r in e["orthodox_refutations"]],
                ("resource", "title", "section"),
            ),
        }

    # Combined deterministic wave bundles (strict license isolation: PD vs CC BY-SA)
    pd_combined_name = None
    pd_combined_bytes = 0
    pd_combined_sha = ""
    ccbysa_combined_name = None
    ccbysa_combined_bytes = 0
    ccbysa_combined_sha = ""

    if not only:
        pd_all = pd_content_points + build_aggregated_volume_points(pd_by_resource)
        pd_all.sort(key=lambda r: r["id"])
        # Verify zero duplicate point IDs
        pd_ids = [r["id"] for r in pd_all]
        if len(pd_ids) != len(set(pd_ids)):
            raise SystemExit("Duplicate point IDs detected in PD combined bundle")
        pd_path = out_dir / "historical-heresies-pd.points.jsonl.gz"
        pd_combined_bytes, pd_combined_sha = write_jsonl_gz(pd_path, pd_all)
        pd_combined_name = pd_path.name

        if ccbysa_content_points:
            cc_all = ccbysa_content_points + build_aggregated_volume_points(ccbysa_by_resource)
            cc_all.sort(key=lambda r: r["id"])
            cc_ids = [r["id"] for r in cc_all]
            if len(cc_ids) != len(set(cc_ids)):
                raise SystemExit("Duplicate point IDs detected in CC BY-SA combined bundle")
            cc_path = out_dir / "historical-heresies-orig-cc-by-sa.points.jsonl.gz"
            ccbysa_combined_bytes, ccbysa_combined_sha = write_jsonl_gz(cc_path, cc_all)
            ccbysa_combined_name = cc_path.name

    xref_path = out_dir / "orthodox_refutations_index.json"
    xref_path.write_text(json.dumps(refutations_index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    unique_refutation_targets = sorted(
        {
            (r["resource"], r["title"], r["section"])
            for w in refutations_index["works"].values()
            for r in w["orthodox_refutations"]
        }
    )
    unique_refutation_resources = sorted({t[0] for t in unique_refutation_targets})

    report = {
        "wave": manifest.get("wave", "historical-heresies-wave1"),
        "stream_id": "historical-heresy",
        "category": "historical-heresy",
        "dossiers_count": len(dossier_summary),
        "works_count": len(report_works),
        "total_passages": total_passages,
        "total_notes": total_notes,
        "total_blocks": total_passages + total_notes,
        "total_scripture_refs": total_refs,
        "total_orthodox_refutation_links": total_refutation_links,
        "unique_orthodox_refutation_targets": len(unique_refutation_targets),
        "unique_orthodox_refutation_resources": unique_refutation_resources,
        "combined_pd_file": pd_combined_name,
        "combined_pd_bytes": pd_combined_bytes,
        "combined_pd_sha256": pd_combined_sha,
        "combined_ccbysa_file": ccbysa_combined_name,
        "combined_ccbysa_bytes": ccbysa_combined_bytes,
        "combined_ccbysa_sha256": ccbysa_combined_sha,
        "refutations_index_file": xref_path.name,
        "dossiers": [dossier_summary[k] for k in sorted(dossier_summary)],
        "works": report_works,
    }
    report_path = out_dir / "ingest_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nBUILT {len(dossier_summary)} heresy dossiers / {len(report_works)} works: "
        f"{total_passages:,d} passages, {total_notes:,d} notes, {total_refs:,d} Scripture refs, "
        f"{total_refutation_links:,d} orthodox refutation links ({len(unique_refutation_targets)} unique targets "
        f"across {len(unique_refutation_resources)} ANF/NPNF resources) -> {report_path}"
    )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Historical Heresies Primary Sources & Ecumenical Refutation Cross-Links Wave"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ver = sub.add_parser("verify", help="Verify manifest Worldwide PD gate, badging, and ANF/NPNF cross-links offline")
    p_ver.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_ver.add_argument("--require-pinned", action="store_true")

    p_fetch = sub.add_parser("fetch", help="Download pinned raw sources and verify SHA-256")
    p_fetch.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_fetch.add_argument("--sources-dir", default=str(DEFAULT_SOURCES_DIR))
    p_fetch.add_argument("--only", nargs="*")
    p_fetch.add_argument("--force", action="store_true")

    p_pin = sub.add_parser("pin", help="Download raw sources and pin exact bytes/sha256 into manifest")
    p_pin.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_pin.add_argument("--sources-dir", default=str(DEFAULT_SOURCES_DIR))
    p_pin.add_argument("--only", nargs="*")
    p_pin.add_argument("--force", action="store_true")

    p_build = sub.add_parser("build", help="Parse, hygiene-check, and emit normalized outputs")
    p_build.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_build.add_argument("--sources-dir", default=str(DEFAULT_SOURCES_DIR))
    p_build.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_build.add_argument("--only", nargs="*")

    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return cmd_verify(args)
    if args.cmd == "fetch":
        return cmd_fetch(args, pin=False)
    if args.cmd == "pin":
        return cmd_fetch(args, pin=True)
    if args.cmd == "build":
        return cmd_build(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
