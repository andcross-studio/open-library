#!/usr/bin/env python3
"""Exporter for Early Non-Christian Historians & Primary Witnesses (Wave A + Wave B quick-wins).

Reads SHA-256 verified cached primary sources (fetched via fetch.py) and emits:
  1. `early_historians.points.jsonl.gz` — Worldwide-PD English points
  2. `early_historians_orig.points.jsonl.gz` — Original Greek & Latin text-only points (`vectors: {}`),
     strictly isolating `history:orig-latin-pd` (`pd-classical`) from `history:orig-greek-cc-by-sa`
     (`classical-cc-by-sa`)
  3. `books/<slug>.content.jsonl.gz` — `andcross-book/1` normalized book exports (optional `--books-dir`)
  4. `alignment_pairs.jsonl.gz` — EN↔Original `align_key` index (IDs & refs only, zero CC BY-SA text mixing)
  5. `inventory.report.json` — Exact per-resource inventory, passage counts, pairing counts & landmark checks

Python 3.9+ standard library only. Deterministic output (`gzip` `mtime=0`, sorted by `id`).
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from metadata import (  # noqa: E402
    FORBIDDEN_LABELS,
    RESOURCE_AUTHORS,
    RESOURCE_TITLES,
    VALID_AGE_IDS,
    VALID_CATEGORIES,
    VALID_LICENSES,
    VALID_TRADITIONS,
    WORK_CATALOG,
    WorkMeta,
    format_witness_label,
)
from parsers import ParsedPassage, parse_all_sources  # noqa: E402

MAX_PAYLOAD_BYTES = 1_500_000
MAX_REF_LEN = 160
MAX_LABEL_LEN = 200
DEFAULT_SOURCES_DIR = Path(os.environ.get("EARLY_HISTORIANS_SOURCES_DIR", str(HERE / ".data" / "sources")))
DEFAULT_OUT_DIR = Path(os.environ.get("EARLY_HISTORIANS_INPUTS_DIR", str(HERE / ".data" / "inputs")))

SPAM_PATTERNS = (
    "test-king.com",
    "braindumps",
    "actualtests",
    "pass guarantee",
    "exam practice test",
    "isaca training",
)

# Landmark passages required to exist, be non-empty, and pass keyword + pairing verification.
LANDMARKS: List[Dict[str, Any]] = [
    {
        "name": "Josephus Ant. 18.63-64 (Testimonium Flavianum)",
        "work_id": "josephus/antiquities-of-the-jews",
        "section_ref": "18.63-64",
        "niese_probe": ("18", 63),
        "kw_en": "Jesus, a wise man",
        "kw_orig": "Ἰησοῦς",
    },
    {
        "name": "Josephus Ant. 18.116-119 (John the Baptist)",
        "work_id": "josephus/antiquities-of-the-jews",
        "section_ref": "18.116-119",
        "niese_probe": ("18", 116),
        "kw_en": "John, that was called the Baptist",
        "kw_orig": "Ἰωάννου",
    },
    {
        "name": "Josephus Ant. 20.200 (James the brother of Jesus)",
        "work_id": "josephus/antiquities-of-the-jews",
        "section_ref": "20.200",
        "niese_probe": ("20", 200),
        "kw_en": "brother of Jesus, who was called Christ",
        "kw_orig": "Ἰάκωβος",
    },
    {
        "name": "Tacitus Annals 15.44 (Christus / Pontius Pilatus)",
        "work_id": "tacitus/annals",
        "section_ref": "15.44",
        "kw_en": "Christus",
        "kw_orig": "Christus",
    },
    {
        "name": "Tacitus Histories 5.1 (Judea / Siege of Jerusalem)",
        "work_id": "tacitus/histories",
        "section_ref": "5.1",
        "kw_en": "Titus",
        "kw_orig": "Titus",
    },
    {
        "name": "Pliny Ep. 10.96 (Christians in Bithynia)",
        "work_id": "pliny/letters",
        "section_ref": "10.96",
        "kw_en": "Christians",
        "kw_orig": "Christianis",
    },
    {
        "name": "Pliny Ep. 10.97 (Trajan's rescript)",
        "work_id": "pliny/letters",
        "section_ref": "10.97",
        "kw_en": "Christians",
        "kw_orig": "Secunde",
    },
    {
        "name": "Suetonius Claudius 25 (Chrestus)",
        "work_id": "suetonius/lives-of-the-twelve-caesars",
        "section_ref": "claudius.25",
        "kw_en": "Chrestus",
        "kw_orig": "Chresto",
    },
    {
        "name": "Suetonius Nero 16 (Christians)",
        "work_id": "suetonius/lives-of-the-twelve-caesars",
        "section_ref": "nero.16",
        "kw_en": "Christians",
        "kw_orig": "Christiani",
    },
    {
        "name": "Suetonius Vespasian 4 (Judean Messianic prophecy)",
        "work_id": "suetonius/lives-of-the-twelve-caesars",
        "section_ref": "vespasian.4",
        "kw_en": "Judaea",
        "kw_orig": "Iudaea",
    },
    {
        "name": "Suetonius Domitian 15 (Flavius Clemens)",
        "work_id": "suetonius/lives-of-the-twelve-caesars",
        "section_ref": "domitian.15",
        "kw_en": "Flavius Clemens",
        "kw_orig": "Flavium Clementem",
    },
    {
        "name": "Origo Constantini (Anonymus Valesianus Part 1)",
        "work_id": "anonymus-valesianus/origo-constantini",
        "section_ref": "1",
        "kw_en": "Diocletian",
        "kw_orig": "Diocletianus",
    },
    {
        "name": "Emperor Julian Against the Galilaeans",
        "work_id": "julian/against-the-galilaeans",
        "section_ref": "1",
        "kw_en": "Galilaeans",
        "kw_orig": "Γαλιλαίων",
    },
    {
        "name": "Ammianus Marcellinus 15.7 (Athanasius & Pope Liberius)",
        "work_id": "ammianus/res-gestae",
        "section_ref": "15.7",
        "kw_en": "Athanasius",
        "kw_orig": "Athanasium",
    },
    {
        "name": "Ammianus Marcellinus 23.1 (Julian & Jerusalem Temple)",
        "work_id": "ammianus/res-gestae",
        "section_ref": "23.1",
        "kw_en": "Jerusalem",
        "kw_orig": "Hierosolyma",
    },
    {
        "name": "Ammianus Marcellinus 27.3 (Damasus vs. Ursinus)",
        "work_id": "ammianus/res-gestae",
        "section_ref": "27.3",
        "kw_en": "Damasus",
        "kw_orig": "Damasus",
    },
    {
        "name": "Philo On the Creation (De Opificio Mundi 1)",
        "work_id": "philo/de-opificio-mundi",
        "section_ref": "1",
        "kw_en": "lawgivers",
        "kw_orig": "νομοθετῶν",
    },
    {
        "name": "Philo On the Embassy to Gaius (Legatio ad Gaium 1)",
        "work_id": "philo/legatio-ad-gaium",
        "section_ref": "1",
        "kw_en": "aged men",
        "kw_orig": "γέροντες",
    },
    {
        "name": "1 Enoch 1 (quoted in Jude 14-15)",
        "work_id": "pseudepigrapha/1-enoch",
        "section_ref": "1",
        "kw_en": "ten thousands of His holy ones",
        "kw_orig": None,
    },
    {
        "name": "Jubilees 1",
        "work_id": "pseudepigrapha/jubilees",
        "section_ref": "1",
        "kw_en": "Mount Sinai",
        "kw_orig": None,
    },
    {
        "name": "2 Baruch 1",
        "work_id": "pseudepigrapha/2-baruch",
        "section_ref": "1",
        "kw_en": "Baruch",
        "kw_orig": None,
    },
    {
        "name": "Psalms of Solomon 17 (Messiah Son of David)",
        "work_id": "pseudepigrapha/psalms-of-solomon",
        "section_ref": "17",
        "kw_en": "son of David",
        "kw_orig": "Δαυ",
    },
    {
        "name": "Letter of Aristeas 1",
        "work_id": "pseudepigrapha/letter-of-aristeas",
        "section_ref": "1",
        "kw_en": "Philocrates",
        "kw_orig": None,
    },
    {
        "name": "Assumption of Moses 1",
        "work_id": "pseudepigrapha/assumption-of-moses",
        "section_ref": "1",
        "kw_en": "Joshua",
        "kw_orig": None,
    },
    # Wave B quick-win landmarks
    {
        "name": "Lucian Passing of Peregrinus 11 (Fowler 1905 — Christians)",
        "work_id": "lucian/passing-of-peregrinus",
        "section_ref": "11",
        "kw_en": "Christians",
        "kw_orig": "Χριστιανῶν",
        "wave": "B",
    },
    {
        "name": "Marcus Aurelius Meditations 11.3 (Christians)",
        "work_id": "marcus-aurelius/meditations",
        "section_ref": "11.3",
        "kw_en": "Christians",
        "kw_orig": "παράταξιν",
        "wave": "B",
    },
    {
        "name": "Procopius History of the Wars 1.1",
        "work_id": "procopius/history-of-the-wars",
        "section_ref": "1.1",
        "kw_en": "Procopius",
        "kw_orig": "Προκόπιος",
        "wave": "B",
    },
    {
        "name": "Procopius Secret History 1",
        "work_id": "procopius/secret-history",
        "section_ref": "1",
        "kw_en": "Belisarius",
        "kw_orig": "Ῥωμαίων",
        "wave": "B",
    },
    {
        "name": "Zosimus New History 2.29 (Constantine)",
        "work_id": "zosimus/new-history",
        "section_ref": "2.29",
        "kw_en": "Constantine",
        "kw_orig": "Κωσταντ",
        "wave": "B",
    },
    {
        "name": "Eutropius Breviarium 10.1 (Constantine)",
        "work_id": "eutropius/breviarium",
        "section_ref": "10.1",
        "kw_en": "Constantius",
        "kw_orig": "Constantius",
        "wave": "B",
    },
    {
        "name": "Jordanes Getica 1",
        "work_id": "jordanes/getica",
        "section_ref": "1",
        "kw_en": "Ocean",
        "kw_orig": "Oceani",
        "wave": "B",
    },
]


class ExportError(Exception):
    pass


def deterministic_point_id(resource_id: str, work_id: str, language: str, section_ref: str) -> str:
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"andcross:early-historians:{resource_id}:{work_id}:{language}:{section_ref}",
        )
    )


def truncate(s: str, limit: int) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    return s[: limit - 1].rstrip() + "\u2026"


def write_jsonl_gz_deterministic(path: Path, rows: Sequence[Dict[str, Any]]) -> Tuple[int, str]:
    """Write JSONL(.gz) with mtime=0 for byte-identical determinism. Returns (bytes, sha256)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if str(path).endswith(".gz"):
        buf = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
            for row in rows:
                gz.write((json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
        data = buf.getvalue()
        path.write_bytes(data)
    else:
        raw = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            for row in rows
        ).encode("utf-8")
        path.write_bytes(raw)
        data = raw
    return len(data), hashlib.sha256(data).hexdigest()


def build_point_record(
    p: ParsedPassage,
    work: WorkMeta,
    seq: int,
    chunk_index: int,
) -> Dict[str, Any]:
    is_orig = p.language != "en"
    resource_id = work.resource_orig if is_orig else work.resource_en
    if not resource_id:
        raise ExportError(f"{work.work_id}: missing target resource for language {p.language!r}")
    lic = work.license_orig if is_orig else work.license_en
    if lic not in VALID_LICENSES:
        raise ExportError(f"{work.work_id}: invalid license {lic!r}")

    # Strict license isolation guard
    if is_orig and resource_id == "history:orig-greek-cc-by-sa" and lic != "classical-cc-by-sa":
        raise ExportError(f"{work.work_id}: CC BY-SA resource must carry classical-cc-by-sa")
    if is_orig and resource_id == "history:orig-latin-pd" and lic != "pd-classical":
        raise ExportError(f"{work.work_id}: PD Latin resource must carry pd-classical")
    if not is_orig and lic != "pd-classical":
        raise ExportError(f"{work.work_id}: EN resource must carry pd-classical")

    # Witness taxonomy guard — NEVER Church Fathers!
    if work.category not in VALID_CATEGORIES or work.tradition not in VALID_TRADITIONS or work.age_id not in VALID_AGE_IDS:
        raise ExportError(f"{work.work_id}: invalid witness metadata")
    for bad in FORBIDDEN_LABELS:
        if bad in work.category.lower() or bad in work.tradition.lower():
            raise ExportError(f"{work.work_id}: forbidden patristic tag {bad!r}")

    low_text = p.text.lower()
    for sp in SPAM_PATTERNS:
        if sp in low_text:
            raise ExportError(f"{work.work_id} [{p.section_ref}]: spam marker {sp!r} detected in parsed text")

    pid = deterministic_point_id(resource_id, work.work_id, p.language, p.section_ref)
    ref = truncate(f"{work.work_id}:{p.section_ref}", MAX_REF_LEN)
    align_key = f"{work.work_id}|{p.section_ref}"
    label = format_witness_label(work, p.section_ref, max_len=MAX_LABEL_LEN)

    payload: Dict[str, Any] = {
        "resource": resource_id,
        "kind": "passage",
        "ref": ref,
        "label": label,
        "text": p.text,
        "work_id": work.work_id,
        "work_title": work.work_title,
        "section_ref": p.section_ref,
        "align_key": align_key,
        "seq": seq,
        "chunk_index": chunk_index,
        "author": work.author,
        "author_short": work.author_short,
        "category": work.category,
        "tradition": work.tradition,
        "age_id": work.age_id,
        "date_start": work.date_start,
        "date_end": work.date_end,
        "century": work.century,
        "language": p.language,
        "language_original": work.language_original,
        "is_original": is_orig,
        "is_editorial": False,
        "block_type": "paragraph",
        "license": lic,
        "edition": work.edition_orig if is_orig else work.edition_en,
        "source": "early-historians-wave1",
        "source_url": work.source_url_orig if is_orig else work.source_url_en,
        "wave": work.wave,
    }
    if p.sub_work:
        payload["sub_work"] = p.sub_work
    if p.alt_refs:
        for k, v in p.alt_refs.items():
            if v is not None and v != [] and v != "":
                payload[k] = v

    encoded_size = len(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    if encoded_size > MAX_PAYLOAD_BYTES:
        raise ExportError(f"point {pid} ({work.work_id}:{p.section_ref}): payload {encoded_size} > {MAX_PAYLOAD_BYTES}")

    return {"id": pid, "payload": payload, "vectors": {}}


def build_volume_meta(resource_id: str, records: List[Dict[str, Any]]) -> Dict[str, Any]:
    age_counts: collections.Counter = collections.Counter()
    cat_counts: collections.Counter = collections.Counter()
    trad_counts: collections.Counter = collections.Counter()
    lic_set = set()
    works_acc: Dict[str, Dict[str, Any]] = {}

    for rec in records:
        p = rec["payload"]
        age_counts[p["age_id"]] += 1
        cat_counts[p["category"]] += 1
        trad_counts[p["tradition"]] += 1
        lic_set.add(p["license"])
        wid = p["work_id"]
        w = works_acc.get(wid)
        if w is None:
            w = {
                "work_id": wid,
                "work_title": p["work_title"],
                "author": p["author"],
                "author_short": p["author_short"],
                "category": p["category"],
                "tradition": p["tradition"],
                "age_id": p["age_id"],
                "date_start": p["date_start"],
                "date_end": p["date_end"],
                "century": p["century"],
                "language": p["language"],
                "passages": 0,
            }
            works_acc[wid] = w
        w["passages"] += 1

    if len(lic_set) > 1:
        raise ExportError(f"{resource_id}: mixed licenses {sorted(lic_set)} in a single resource!")
    lic = next(iter(lic_set)) if lic_set else ("classical-cc-by-sa" if resource_id.endswith("-cc-by-sa") else "pd-classical")

    age_order = {"pre-nicaea": 0, "post-nicaea": 1}
    age_ids = sorted(age_counts.keys(), key=lambda a: age_order.get(a, 99))
    primary_age = age_counts.most_common(1)[0][0] if age_counts else "pre-nicaea"
    primary_cat = cat_counts.most_common(1)[0][0] if cat_counts else "classical-witness"
    primary_trad = trad_counts.most_common(1)[0][0] if trad_counts else "greco-roman-pagan"
    author, author_short = RESOURCE_AUTHORS.get(resource_id, ("Various", "Witnesses"))
    title = RESOURCE_TITLES.get(resource_id, resource_id)

    payload: Dict[str, Any] = {
        "record": "volume",
        "resource": resource_id,
        "kind": "volume",
        "ref": resource_id,
        "label": title,
        "title": title,
        "author": author,
        "author_short": author_short,
        "category": primary_cat,
        "tradition": primary_trad,
        "age_id": primary_age,
        "age_ids": age_ids,
        "license": lic,
        "counts": {
            "total": len(records),
            "passages": len(records),
            "notes": 0,
            "vectors": 0,
        },
        "works": sorted(works_acc.values(), key=lambda w: w["work_id"]),
    }
    return {"id": f"meta:{resource_id}", "payload": payload, "vectors": {}}


def _git_head() -> str:
    try:
        out = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        sha = out.stdout.strip()
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            return sha
    except Exception:
        pass
    return "0" * 40


def build_andcross_book_records(
    resource_id: str,
    records: List[Dict[str, Any]],
    commit_sha: str,
) -> List[Dict[str, Any]]:
    """Build `andcross-book/1` compatible JSONL records for one resource (ready for app_packs.py cut-books)."""
    vol = resource_id.replace(":", "-")
    out: List[Dict[str, Any]] = []
    work_orders: Dict[str, int] = {}
    for seq_idx, rec in enumerate(sorted(records, key=lambda r: (r["payload"]["work_id"], r["payload"]["chunk_index"])), 1):
        p = rec["payload"]
        wid = p["work_id"]
        if wid not in work_orders:
            work_orders[wid] = len(work_orders) + 1
        sref = p["section_ref"]
        ccel_id = f"{wid.replace('/', '.')}.{sref}"
        block_id = f"{vol}:{ccel_id}"
        text = p["text"]
        c_nodes: List[Any] = [
            {"t": "sec", "n": p["chunk_index"], "ref": sref, "approx": False},
            text,
        ]
        div_path = [wid] + ([f"{wid}/{p['sub_work']}"] if p.get("sub_work") else [])
        div_titles = [p["work_title"]] + ([p["sub_work"]] if p.get("sub_work") else [])
        h_val = hashlib.sha256(f"{block_id}\0{text}".encode("utf-8")).hexdigest()
        work_obj = {
            "id": wid,
            "key": f"{vol}:{wid}",
            "kind": "work",
            "div": wid,
            "title": p["work_title"],
            "running": p["work_title"],
            "abbrev": p["author_short"],
            "authenticity": None,
            "order": work_orders[wid],
            "group": p["category"],
            "part": None,
            "introduces": None,
            "attached_to": None,
            "author": {
                "name": p["author"],
                "short": p["author_short"],
                "role": p["category"],
                "chron": None,
                "years": {
                    "from": p["date_start"],
                    "to": p["date_end"],
                    "display": f"{p['date_start']}–{p['date_end']}",
                    "approx": True,
                },
            },
            "years": {
                "from": p["date_start"],
                "to": p["date_end"],
                "label": f"{p['date_start']}–{p['date_end']}",
                "reliability": None,
            },
            "recension": None,
        }
        out.append(
            {
                "contract": "andcross-book/1",
                "id": block_id,
                "volume": vol,
                "ccel_id": ccel_id,
                "seq": seq_idx,
                "type": "paragraph",
                "role": None,
                "level": None,
                "plain": None,
                "cls": None,
                "ordered": None,
                "front": False,
                "rule": False,
                "recension": None,
                "work": work_obj,
                "div_path": div_path,
                "div_titles": div_titles,
                "chapter": None,
                "division": None,
                "page1885": None,
                "text": text,
                "c": c_nodes,
                "notes": [],
                "note": None,
                "build": {"commit": commit_sha, "dirty": False, "revision": 0, "exact": True},
                "display": None,
                "original": {
                    "from": [ccel_id],
                    "type": "paragraph",
                    "level": None,
                    "cls": None,
                    "div_path": div_path,
                    "div_titles": div_titles,
                    "page1885": None,
                    "text": text,
                    "c": [text],
                },
                "changes": [],
                "margin_notes": [],
                "ops_omitted": {},
                "dropped": None,
                "house_rules": ["section-numbers"],
                "refs": [],
                "h_corrected": h_val,
                "h": h_val,
                # Standardized witness & alignment extensions
                "resource": resource_id,
                "section_ref": sref,
                "align_key": p["align_key"],
                "language": p["language"],
                "category": p["category"],
                "tradition": p["tradition"],
                "age_id": p["age_id"],
                "license": p["license"],
            }
        )
    return out


def verify_landmarks(
    en_records: List[Dict[str, Any]],
    orig_records: List[Dict[str, Any]],
    included_waves: Sequence[str],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    en_by_w: Dict[str, Dict[str, Dict[str, Any]]] = collections.defaultdict(dict)
    orig_by_w: Dict[str, Dict[str, Dict[str, Any]]] = collections.defaultdict(dict)
    for r in en_records:
        p = r["payload"]
        en_by_w[p["work_id"]][p["section_ref"]] = p
    for r in orig_records:
        p = r["payload"]
        orig_by_w[p["work_id"]][p["section_ref"]] = p

    def lookup(d: Dict[str, Dict[str, Any]], ref: str, niese_probe: Optional[Tuple[str, int]]) -> Tuple[str, Optional[Dict[str, Any]]]:
        if ref in d:
            return ref, d[ref]
        if niese_probe:
            bk, num = niese_probe
            for r, p in d.items():
                if r.startswith(f"{bk}.") and num in (p.get("niese_sections") or []):
                    return r, p
        return ref, None

    results: List[Dict[str, Any]] = []
    failures: List[str] = []
    for lm in LANDMARKS:
        lm_wave = lm.get("wave", "A")
        if lm_wave not in included_waves:
            continue
        wid = lm["work_id"]
        nprobe = lm.get("niese_probe")
        er, ep = lookup(en_by_w[wid], lm["section_ref"], nprobe)
        or_, op = lookup(orig_by_w[wid], lm["section_ref"], nprobe)
        en_ok = bool(ep and ep["text"].strip() and lm["kw_en"].lower() in ep["text"].lower())
        orig_ok = (lm["kw_orig"] is None) or bool(op and op["text"].strip() and lm["kw_orig"].lower() in op["text"].lower())
        aligned = (er == or_) if lm["kw_orig"] is not None else True
        ok = en_ok and orig_ok and aligned
        entry = {
            "name": lm["name"],
            "work_id": wid,
            "section_ref": er,
            "en_ok": en_ok,
            "en_chars": len(ep["text"]) if ep else 0,
            "orig_ok": orig_ok,
            "orig_chars": len(op["text"]) if op else 0,
            "aligned": aligned,
            "passed": ok,
        }
        results.append(entry)
        if not ok:
            failures.append(f"{lm['name']} ({wid} {er}): en_ok={en_ok} orig_ok={orig_ok} aligned={aligned}")
    return results, failures


def export_all(
    sources_dir: Path,
    out_dir: Path,
    groups: Optional[Sequence[str]] = None,
    emit_books: bool = True,
    verify: bool = True,
) -> Dict[str, Any]:
    en_passages, orig_passages = parse_all_sources(sources_dir, groups=groups)

    # Group passages by work_id to assign deterministic per-work chunk_index & per-resource seq
    en_by_res: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    orig_by_res: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)

    def convert(passages: List[ParsedPassage], target_by_res: Dict[str, List[Dict[str, Any]]]) -> None:
        by_work: Dict[str, List[ParsedPassage]] = collections.defaultdict(list)
        for p in passages:
            by_work[p.work_id].append(p)
        res_seq: Dict[str, int] = collections.Counter()
        for wid in sorted(by_work):
            work = WORK_CATALOG[wid]
            for c_idx, p in enumerate(by_work[wid], 1):
                rid = work.resource_orig if p.language != "en" else work.resource_en
                assert rid is not None
                res_seq[rid] += 1
                rec = build_point_record(p, work, seq=res_seq[rid], chunk_index=c_idx)
                target_by_res[rid].append(rec)

    convert(en_passages, en_by_res)
    convert(orig_passages, orig_by_res)

    all_en_passages = [r for rs in en_by_res.values() for r in rs]
    all_orig_passages = [r for rs in orig_by_res.values() for r in rs]

    # Compute exact EN <-> Original alignment pairs (keyed by align_key = work_id|section_ref)
    en_by_ak = {r["payload"]["align_key"]: r for r in all_en_passages}
    orig_by_ak = {r["payload"]["align_key"]: r for r in all_orig_passages}
    shared_aks = sorted(set(en_by_ak) & set(orig_by_ak))
    alignment_pairs = [
        {
            "align_key": ak,
            "work_id": en_by_ak[ak]["payload"]["work_id"],
            "section_ref": en_by_ak[ak]["payload"]["section_ref"],
            "en_id": en_by_ak[ak]["id"],
            "orig_id": orig_by_ak[ak]["id"],
            "en_resource": en_by_ak[ak]["payload"]["resource"],
            "orig_resource": orig_by_ak[ak]["payload"]["resource"],
            "language_original": orig_by_ak[ak]["payload"]["language"],
            "license_en": en_by_ak[ak]["payload"]["license"],
            "license_orig": orig_by_ak[ak]["payload"]["license"],
        }
        for ak in shared_aks
    ]

    # Build volume meta records + sort strictly by id for deterministic output
    en_points: List[Dict[str, Any]] = []
    for rid in sorted(en_by_res):
        en_points.append(build_volume_meta(rid, en_by_res[rid]))
        en_points.extend(en_by_res[rid])
    en_points.sort(key=lambda r: r["id"])

    orig_points: List[Dict[str, Any]] = []
    for rid in sorted(orig_by_res):
        orig_points.append(build_volume_meta(rid, orig_by_res[rid]))
        orig_points.extend(orig_by_res[rid])
    orig_points.sort(key=lambda r: r["id"])

    out_dir.mkdir(parents=True, exist_ok=True)
    en_path = out_dir / "early_historians.points.jsonl.gz"
    orig_path = out_dir / "early_historians_orig.points.jsonl.gz"
    align_path = out_dir / "alignment_pairs.jsonl.gz"

    en_bytes, en_sha = write_jsonl_gz_deterministic(en_path, en_points)
    orig_bytes, orig_sha = write_jsonl_gz_deterministic(orig_path, orig_points)
    align_bytes, align_sha = write_jsonl_gz_deterministic(align_path, alignment_pairs)

    book_files: Dict[str, Dict[str, Any]] = {}
    if emit_books:
        books_dir = out_dir / "books"
        commit_sha = _git_head()
        for rid, recs in sorted(list(en_by_res.items()) + list(orig_by_res.items())):
            slug = rid.replace(":", "_")
            b_recs = build_andcross_book_records(rid, recs, commit_sha)
            b_path = books_dir / f"{slug}.content.jsonl.gz"
            b_bytes, b_sha = write_jsonl_gz_deterministic(b_path, b_recs)
            book_files[rid] = {"file": str(b_path.relative_to(out_dir)), "records": len(b_recs), "bytes": b_bytes, "sha256": b_sha}

    # Landmark verification
    included_waves = sorted({WORK_CATALOG[r["payload"]["work_id"]].wave for r in all_en_passages})
    lm_results: List[Dict[str, Any]] = []
    lm_failures: List[str] = []
    if verify and groups is None:
        lm_results, lm_failures = verify_landmarks(all_en_passages, all_orig_passages, included_waves)

    # Per-work and per-resource inventory stats
    paired_by_work: Dict[str, int] = collections.Counter(p["work_id"] for p in alignment_pairs)
    en_count_by_work: Dict[str, int] = collections.Counter(r["payload"]["work_id"] for r in all_en_passages)
    orig_count_by_work: Dict[str, int] = collections.Counter(r["payload"]["work_id"] for r in all_orig_passages)

    works_summary = []
    for wid in sorted(set(en_count_by_work) | set(orig_count_by_work)):
        w = WORK_CATALOG[wid]
        works_summary.append(
            {
                "work_id": wid,
                "work_title": w.work_title,
                "author": w.author,
                "category": w.category,
                "tradition": w.tradition,
                "age_id": w.age_id,
                "century": w.century,
                "wave": w.wave,
                "resource_en": w.resource_en,
                "resource_orig": w.resource_orig,
                "license_en": w.license_en,
                "license_orig": w.license_orig,
                "en_passages": en_count_by_work[wid],
                "orig_passages": orig_count_by_work[wid],
                "paired_en_orig": paired_by_work[wid],
            }
        )

    resources_summary = {}
    for rid, recs in sorted(en_by_res.items()):
        wids = sorted({r["payload"]["work_id"] for r in recs})
        resources_summary[rid] = {
            "collection": "early_historians",
            "license": recs[0]["payload"]["license"],
            "language": "en",
            "works": len(wids),
            "passages": len(recs),
            "paired_with_orig": sum(paired_by_work[w] for w in wids),
        }
    for rid, recs in sorted(orig_by_res.items()):
        wids = sorted({r["payload"]["work_id"] for r in recs})
        resources_summary[rid] = {
            "collection": "early_historians_orig",
            "license": recs[0]["payload"]["license"],
            "language": sorted({r["payload"]["language"] for r in recs}),
            "works": len(wids),
            "passages": len(recs),
            "paired_with_en": sum(paired_by_work[w] for w in wids),
        }

    report: Dict[str, Any] = {
        "format": "andcross-early-historians-report/1",
        "totals": {
            "resources_en": len(en_by_res),
            "resources_orig": len(orig_by_res),
            "works": len(works_summary),
            "en_passages": len(all_en_passages),
            "orig_passages": len(all_orig_passages),
            "paired_en_orig": len(alignment_pairs),
            "en_points_with_meta": len(en_points),
            "orig_points_with_meta": len(orig_points),
        },
        "outputs": {
            "early_historians": {"file": en_path.name, "bytes": en_bytes, "sha256": en_sha},
            "early_historians_orig": {"file": orig_path.name, "bytes": orig_bytes, "sha256": orig_sha},
            "alignment_pairs": {"file": align_path.name, "bytes": align_bytes, "sha256": align_sha},
            "books": book_files,
        },
        "resources": resources_summary,
        "works": works_summary,
        "landmarks": {
            "total": len(lm_results),
            "passed": sum(1 for x in lm_results if x["passed"]),
            "failed": lm_failures,
            "details": lm_results,
        },
    }

    report_path = out_dir / "inventory.report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if lm_failures:
        raise ExportError(f"{len(lm_failures)} landmark check(s) failed:\n  " + "\n  ".join(lm_failures))

    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Export Early Non-Christian Historians Wave A + Wave B quick-wins.")
    ap.add_argument("--sources-dir", type=Path, default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--group", action="append", help="Export only selected source group(s)")
    ap.add_argument("--no-books", action="store_true", help="Skip per-resource andcross-book/1 JSONL exports")
    ap.add_argument("--skip-landmarks", action="store_true", help="Skip landmark verification")
    args = ap.parse_args(argv)

    report = export_all(
        sources_dir=args.sources_dir,
        out_dir=args.out_dir,
        groups=args.group,
        emit_books=not args.no_books,
        verify=not args.skip_landmarks,
    )
    t = report["totals"]
    lm = report["landmarks"]
    print(
        f"Exported {t['works']} works ({t['resources_en']} EN + {t['resources_orig']} orig resources): "
        f"{t['en_passages']} EN passages, {t['orig_passages']} original passages, "
        f"{t['paired_en_orig']} paired EN<->Orig; landmarks {lm['passed']}/{lm['total']} passed."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
