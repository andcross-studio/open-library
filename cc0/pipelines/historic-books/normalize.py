"""Deterministic normalizers & emitters for cc0/pipelines/historic-books/.

Produces two contract-compliant outputs per work:
  1. Normalized points JSONL(.gz) with `age_id`, optional `track`, `date_start`,
     `date_end`, `century`, `author`, `author_short`, `scripture_refs`, and a
     `record: "volume"` metadata summary point.
  2. `andcross-book/1` normalized JSONL(.gz), including exact canonical SHA-256
     `h` and `h_corrected` hashes.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from licensing import LicensingError, scan_text_contamination
from parsers import ParsedBlock

CONTRACT = "andcross-book/1"
MAX_PAYLOAD_BYTES = 1_500_000
MAX_LABEL_LEN = 200
MAX_REF_LEN = 160

H_DROP = frozenset({"build", "h"})
HC_DROP = frozenset({"build", "h", "original", "changes", "house_rules", "ops_omitted", "margin_notes", "h_corrected"})


def _truncate(s: str, limit: int) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    return s[: limit - 1].rstrip() + "\u2026"


def _canonical_json_bytes(obj: Any) -> bytes:
    """Compact canonical JSON matching JS JSON.stringify(canonical(o)) / serde_json."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def compute_andcross_book_hashes(rec: Dict[str, Any]) -> Tuple[str, str]:
    """Compute (h_corrected, h) identically to scripts/check-content-contract.ts."""
    hc_obj = {k: v for k, v in rec.items() if k not in HC_DROP}
    h_corrected = hashlib.sha256(_canonical_json_bytes(hc_obj)).hexdigest()
    rec_with_hc = dict(rec)
    rec_with_hc["h_corrected"] = h_corrected
    h_obj = {k: v for k, v in rec_with_hc.items() if k not in H_DROP}
    h = hashlib.sha256(_canonical_json_bytes(h_obj)).hexdigest()
    return h_corrected, h


def _build_label(entry: Dict[str, Any], block: ParsedBlock) -> str:
    author = entry["author"]
    title = entry["title"]
    sec = block.section_ref.strip()
    base = f"{author} \u00b7 {title}"
    if sec and sec.lower() != title.lower():
        cand = f"{base} ({sec})"
        return _truncate(cand, MAX_LABEL_LEN)
    return _truncate(base, MAX_LABEL_LEN)


def build_early_christian_points(
    entry: Dict[str, Any],
    blocks: List[ParsedBlock],
    *,
    strict_hygiene: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Build deterministic `early_christian`-dialect points + volume meta point.

    Returns (sorted_records, stats_dict).
    """
    resource_id = entry.get("resource_id") or f"book:{entry['work_id']}"
    work_id = entry["work_id"]
    work_title = entry["title"]
    author = entry["author"]
    author_short = entry["author_short"]
    age_id = entry["age_id"]
    track = entry.get("track")
    date_start = int(entry["date_start"])
    date_end = int(entry["date_end"])
    century = int(entry["century"])
    lang = entry.get("language", "en")
    is_original = bool(entry.get("is_original", False))
    edition = entry["edition"]
    translator = entry.get("translator")
    pub_year = int(entry["pub_year"])
    lic = entry["license"]
    source_url = entry["url"]
    parallel_of = entry.get("parallel_of")

    records: List[Dict[str, Any]] = []
    passages = 0
    notes = 0
    scripture_total = 0

    for idx, blk in enumerate(blocks, start=1):
        if strict_hygiene:
            leaks = scan_text_contamination(blk.text, check_forbidden_editions=True)
            if leaks:
                raise LicensingError(
                    f"{work_id} block {blk.block_id}: contamination detected: {leaks[0]}"
                )

        is_note = blk.is_editorial or blk.block_type == "note"
        kind = "note" if is_note else "passage"
        if is_note:
            notes += 1
        else:
            passages += 1
        scripture_total += len(blk.scripture_refs)

        pid = f"{work_id}:{blk.block_id}"
        ref = _truncate(f"{work_id}:{blk.block_id}", MAX_REF_LEN)
        label = _build_label(entry, blk)

        payload: Dict[str, Any] = {
            "resource": resource_id,
            "kind": kind,
            "ref": ref,
            "label": label,
            "age_id": age_id,
            "date_start": date_start,
            "date_end": date_end,
            "century": century,
            "author": author,
            "author_short": author_short,
            "work_id": work_id,
            "work_title": work_title,
            "section_ref": blk.section_ref or work_title,
            "div_path": blk.div_path,
            "div_titles": blk.div_titles,
            "seq": idx,
            "chunk_index": idx,
            "block_type": blk.block_type,
            "text": blk.text,
            "scripture_refs": blk.scripture_refs,
            "language": blk.language or lang,
            "is_original": is_original,
            "is_editorial": is_note,
            "edition": edition,
            "pub_year": pub_year,
            "license": lic,
            "source_url": source_url,
        }
        if track:
            payload["track"] = track
        if translator:
            payload["translator"] = translator
        if parallel_of:
            payload["parallel_of"] = parallel_of
        if blk.level is not None:
            payload["level"] = blk.level
        if blk.note_n is not None:
            payload["note_n"] = blk.note_n
        if blk.note_anchor:
            payload["note_anchor"] = blk.note_anchor

        encoded_size = len(_canonical_json_bytes(payload))
        if encoded_size > MAX_PAYLOAD_BYTES:
            raise ValueError(f"{pid}: payload size {encoded_size} exceeds {MAX_PAYLOAD_BYTES}")

        records.append({"id": pid, "payload": payload, "vectors": {}})

    # Volume metadata point
    meta_payload: Dict[str, Any] = {
        "record": "volume",
        "resource": resource_id,
        "kind": "volume",
        "ref": resource_id,
        "label": work_title,
        "title": work_title,
        "author": author,
        "author_short": author_short,
        "age_id": age_id,
        "age_ids": [age_id],
        "date_start": date_start,
        "date_end": date_end,
        "century": century,
        "language": lang,
        "is_original": is_original,
        "edition": edition,
        "pub_year": pub_year,
        "license": lic,
        "source_url": source_url,
        "counts": {
            "total": passages + notes,
            "passages": passages,
            "notes": notes,
            "scripture_refs": scripture_total,
            "vectors": 0,
        },
        "works": [
            {
                "work_id": work_id,
                "work_title": work_title,
                "author": author,
                "author_short": author_short,
                "age_id": age_id,
                "date_start": date_start,
                "date_end": date_end,
                "century": century,
                "passages": passages,
                "notes": notes,
            }
        ],
    }
    if track:
        meta_payload["track"] = track
    if translator:
        meta_payload["translator"] = translator
    if parallel_of:
        meta_payload["parallel_of"] = parallel_of

    records.append({"id": f"meta:{resource_id}", "payload": meta_payload, "vectors": {}})
    records.sort(key=lambda r: r["id"])

    stats = {
        "work_id": work_id,
        "resource_id": resource_id,
        "title": work_title,
        "author": author,
        "author_short": author_short,
        "age_id": age_id,
        "track": track,
        "date_start": date_start,
        "date_end": date_end,
        "century": century,
        "language": lang,
        "is_original": is_original,
        "parallel_of": parallel_of,
        "passages": passages,
        "notes": notes,
        "total_blocks": passages + notes,
        "scripture_refs": scripture_total,
        "edition": edition,
        "license": lic,
    }
    return records, stats


def build_andcross_book_records(
    entry: Dict[str, Any],
    blocks: List[ParsedBlock],
    *,
    commit: str = "0000000000000000000000000000000000000000",
    dirty: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Build schema-valid `andcross-book/1` records matching docs/data/content-contract.schema.json."""
    volume = entry["work_id"]
    date_start = int(entry["date_start"])
    date_end = int(entry["date_end"])
    years_label = f"{date_start}" if date_start == date_end else f"{date_start}\u2013{date_end}"
    work_obj = {
        "id": entry["work_id"],
        "key": f"{volume}:{volume}",
        "kind": "work",
        "abbrev": _truncate(entry["title"], 64),
        "div": volume,
        "title": entry["title"],
        "running": _truncate(entry["title"], 64),
        "author": {
            "name": entry["author"],
            "role": None,
            "chron": None,
            "years": None,
        },
        "years": {
            "from": date_start,
            "to": date_end,
            "label": years_label,
            "reliability": None,
        },
        "recension": entry["edition"],
        "authenticity": None,
        "order": 1,
        "introduces": None,
        "attached_to": None,
    }

    records: List[Dict[str, Any]] = []
    for seq, blk in enumerate(blocks, start=1):
        btype = blk.block_type if blk.block_type in ("heading", "paragraph", "verse", "note") else "paragraph"
        c_nodes: List[Any] = [blk.text] if blk.text else []
        orig_obj = {
            "from": [blk.block_id],
            "type": btype,
            "level": blk.level if btype == "heading" else None,
            "cls": None,
            "div_path": list(blk.div_path),
            "div_titles": list(blk.div_titles),
            "page1885": None,
            "text": blk.text,
            "c": list(c_nodes),
        }
        note_obj = None
        if btype == "note":
            anchor_id = f"{volume}:{blk.note_anchor}" if blk.note_anchor else None
            note_obj = {
                "n": blk.note_n if blk.note_n is not None else 1,
                "anchor": anchor_id,
                "title": False,
                "remark": False,
                "editorial": bool(blk.is_editorial),
            }
        rec: Dict[str, Any] = {
            "contract": CONTRACT,
            "id": f"{volume}:{blk.block_id}",
            "volume": volume,
            "ccel_id": blk.block_id,
            "seq": seq,
            "type": btype,
            "role": ("chapter" if btype == "heading" and (blk.level or 2) <= 2 else ("minor" if btype == "heading" else None)),
            "level": blk.level if btype == "heading" else None,
            "plain": blk.text if btype == "heading" else None,
            "cls": None,
            "ordered": None,
            "front": False,
            "rule": False,
            "recension": None,
            "work": work_obj,
            "div_path": list(blk.div_path),
            "div_titles": list(blk.div_titles),
            "chapter": None,
            "division": ({"title": blk.text, "label": _truncate(blk.text, 64)} if btype == "heading" else None),
            "page1885": None,
            "text": blk.text,
            "c": c_nodes,
            "notes": [],
            "note": note_obj,
            "refs": list(blk.scripture_refs),
            "original": orig_obj,
            "changes": [],
            "house_rules": [],
            "ops_omitted": {},
            "margin_notes": [],
            "dropped": None,
            "build": {
                "commit": commit,
                "dirty": dirty,
                "revision": None,
                "exact": False,
            },
        }
        h_corrected, h = compute_andcross_book_hashes(rec)
        rec["h_corrected"] = h_corrected
        rec["h"] = h
        records.append(rec)

    meta = {
        "contract": CONTRACT,
        "volume": volume,
        "title": entry["title"],
        "author": entry["author"],
        "author_short": entry["author_short"],
        "age_id": entry["age_id"],
        "track": entry.get("track"),
        "date_start": date_start,
        "date_end": date_end,
        "century": int(entry["century"]),
        "language": entry.get("language", "en"),
        "is_original": bool(entry.get("is_original", False)),
        "edition": entry["edition"],
        "translator": entry.get("translator"),
        "pub_year": int(entry["pub_year"]),
        "license": entry["license"],
        "source_url": entry["url"],
        "records": len(records),
    }
    return records, meta


def write_jsonl_gz(path: Path, records: Iterable[Dict[str, Any]]) -> Tuple[int, str]:
    """Deterministically write UTF-8 JSONL gzipped with mtime=0. Returns (bytes, sha256)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        for rec in records:
            line = (json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
            gz.write(line)
    raw = buf.getvalue()
    path.write_bytes(raw)
    return len(raw), hashlib.sha256(raw).hexdigest()
