#!/usr/bin/env python3
"""Wave 1B Builder: Isolated `app-pack:cntr-witnesses` (`cntr-witnesses.sqlite` + `.xz`).

STRICT LICENSE ISOLATION (`CC-BY-SA-4.0`):
  * Parses all 130 CNTR Class-1 early NT Papyri & Uncials (`P1`–`P141`, `01` א through `0308`)
    from `Center-for-New-Testament-Restoration/transcriptions` (`class 1/*.txt`).
  * Built as a completely separate, isolated `CC-BY-SA-4.0` pack (`tier: "on-demand"`) with
    explicit attribution to Alan Bunning / Center for New Testament Restoration.
  * NEVER merged into `manuscripts.sqlite` or `original.sqlite`! Joins cleanly on `(vk, witness_id)`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import lzma
import pathlib
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from common import (
    DEFAULT_OUTPUT_DIR,
    DEFAULT_SOURCES_DIR,
    bbcccvvv_to_osis,
    load_pack_schema,
)

SCHEMA_VERSION = 1

CNTR_SOURCE = {
    "id": "cntr-transcriptions",
    "title": "Center for New Testament Restoration (CNTR) Electronic Transcriptions",
    "edition": "Class 1 Early NT Papyri & Uncials (MES)",
    "url": "https://github.com/Center-for-New-Testament-Restoration/transcriptions",
    "license": "CC-BY-SA-4.0",
    "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    "license_statement": "Copyright (c) 2020-2026 by Alan Bunning (Center for New Testament Restoration). Released under Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0). Isolated in app-pack:cntr-witnesses.",
    "credit": "Alan Bunning / Center for New Testament Restoration (greekcntr.org), CC BY-SA 4.0",
}

# Known famous Class-1 manuscripts (enriched sigla, names, date ranges)
KNOWN_CLASS1_META: Dict[str, Tuple[str, str, int, int, str]] = {
    "01": ("א", "Codex Sinaiticus (01)", 330, 360, "Mid-4th c."),
    "02": ("A", "Codex Alexandrinus (02)", 400, 440, "5th c."),
    "03": ("B", "Codex Vaticanus (03)", 300, 350, "Early 4th c."),
    "04": ("C", "Codex Ephraemi Rescriptus (04)", 400, 450, "5th c."),
    "05": ("D", "Codex Bezae Cantabrigiensis (05)", 400, 450, "5th c."),
    "06": ("Dᵖ", "Codex Claromontanus (06)", 500, 550, "6th c."),
    "029": ("T", "Codex Borgianus (029)", 400, 499, "5th c."),
    "032": ("W", "Codex Washingtonianus (032)", 375, 450, "Late 4th–Early 5th c."),
    "0162": ("0162", "Uncial 0162 (P.Oxy. 847 — John 2)", 300, 350, "4th c."),
    "0171": ("0171", "Uncial 0171 (PSI 2.124 — Matt 10 & Luke 22)", 275, 325, "Late 3rd–Early 4th c."),
    "0189": ("0189", "Uncial 0189 (P.Berol. 11765 — Acts 5)", 175, 225, "2nd–3rd c."),
    "P1": ("𝔓1", "Papyrus 1 (P.Oxy. 2 — Matthew 1)", 200, 250, "3rd c."),
    "P4": ("𝔓4", "Papyrus 4 (Luke 1–6)", 175, 225, "Late 2nd–Early 3rd c."),
    "P5": ("𝔓5", "Papyrus 5 (P.Oxy. 208 — John)", 200, 250, "3rd c."),
    "P9": ("𝔓9", "Papyrus 9 (P.Oxy. 402 — 1 John 4)", 225, 275, "3rd c."),
    "P13": ("𝔓13", "Papyrus 13 (P.Oxy. 657 — Hebrews)", 225, 250, "3rd c."),
    "P23": ("𝔓23", "Papyrus 23 (P.Oxy. 1229 — James 1)", 200, 225, "Early 3rd c."),
    "P30": ("𝔓30", "Papyrus 30 (P.Oxy. 1598 — 1–2 Thess)", 200, 250, "3rd c."),
    "P32": ("𝔓32", "Papyrus 32 (P.Ryl. 5 — Titus)", 175, 225, "c. AD 200"),
    "P45": ("𝔓45", "Papyrus 45 (Chester Beatty I — Gospels & Acts)", 200, 250, "Early 3rd c."),
    "P46": ("𝔓46", "Papyrus 46 (Chester Beatty II — Pauline Epistles)", 175, 225, "c. AD 200"),
    "P47": ("𝔓47", "Papyrus 47 (Chester Beatty III — Revelation)", 250, 300, "Late 3rd c."),
    "P52": ("𝔓52", "Papyrus 52 (Rylands — John 18)", 125, 150, "c. AD 125–150"),
    "P64": ("𝔓64", "Papyrus 64 (Magdalen Papyrus — Matthew 26)", 175, 225, "c. AD 200"),
    "P66": ("𝔓66", "Papyrus 66 (Bodmer II — Gospel of John)", 175, 225, "c. AD 200"),
    "P72": ("𝔓72", "Papyrus 72 (Bodmer VII–VIII — 1–2 Pet & Jude)", 250, 325, "3rd–4th c."),
    "P75": ("𝔓75", "Papyrus 75 (Hanna Papyrus 1 — Luke & John)", 175, 225, "Late 2nd–Early 3rd c."),
    "P87": ("𝔓87", "Papyrus 87 (P.Köln 170 — Philemon)", 200, 250, "Early 3rd c."),
    "P90": ("𝔓90", "Papyrus 90 (P.Oxy. 3523 — John 18–19)", 150, 200, "2nd c."),
    "P98": ("𝔓98", "Papyrus 98 (P.IFAO 237b — Revelation 1)", 150, 200, "Late 2nd c."),
    "P104": ("𝔓104", "Papyrus 104 (P.Oxy. 4404 — Matthew 21)", 150, 200, "Late 2nd c."),
    "P115": ("𝔓115", "Papyrus 115 (P.Oxy. 4499 — Revelation)", 250, 325, "Late 3rd–Early 4th c."),
    "P137": ("𝔓137", "Papyrus 137 (P.Oxy. 5345 — Mark 1)", 175, 225, "Late 2nd–Early 3rd c."),
    "P141": ("𝔓141", "Papyrus 141 (P.Oxy. 5478 — Luke 2 & 8)", 200, 300, "3rd c."),
}


def witness_meta_for_stem(stem: str) -> Dict[str, Any]:
    """Derive canonical witness_meta fields from a CNTR class 1 filename stem ('P66', '01', '0171')."""
    is_papyrus = stem.startswith("P")
    wid = stem if is_papyrus else f"ga-{stem}"
    ms_type = "papyrus" if is_papyrus else "uncial"
    if stem in KNOWN_CLASS1_META:
        siglum, name, dmin, dmax, clabel = KNOWN_CLASS1_META[stem]
    elif is_papyrus:
        num = stem[1:]
        siglum = f"𝔓{num}"
        name = f"Papyrus {num}"
        dmin, dmax, clabel = 200, 399, "2nd–4th c."
    else:
        siglum = stem
        name = f"Uncial {stem}"
        dmin, dmax, clabel = 300, 499, "4th–5th c."
    return {
        "id": wid,
        "cntr_id": stem,
        "siglum": siglum,
        "name": name,
        "ms_class": 1,
        "ms_type": ms_type,
        "date_min": dmin,
        "date_max": dmax,
        "century_label": clabel,
    }


# =============================================================================
# CNTR MES (Manuscript Encoding Specification) Parser
# =============================================================================

# Matches a full correction group: optional x{...}, primary {...}, optional a{...}/b{...}/c{...}
_CORR_GROUP_RE = re.compile(
    r"(?:(?:[xabc])?\{[^{}]*\}(?:\s+(?:[xabc])?\{[^{}]*\})*)"
)
_SINGLE_EDIT_RE = re.compile(r"([xabc])?\{([^{}]*)\}")
_BREAK_RE = re.compile(r"(?:\\[0-9]*|\|[0-9]*|/[0-9]*|⋄[0-9]+)")
_CONTROL_RE = re.compile(r"[&*+\-~=$^%\[\]_]")
_NOMEN_SACRUM_RE = re.compile(r"=([^\s{}]+)")


def _clean_mes_fragment(frag: str) -> str:
    """Strip MES structural/damage controls from a Greek fragment into clean Unicode Greek."""
    # Remove page/col/line breaks and alternate verse markers (joining split words!)
    s = _BREAK_RE.sub("", frag)
    # Remove condition/attribute/bracketing markers
    s = _CONTROL_RE.sub("", s)
    # Expand kai ligature (ϗ) to και
    s = s.replace("\u03d7", "και")
    # Expand line-end macron (¯) shorthand for final ν
    s = s.replace("\u00af", "ν")
    # Normalize whitespace
    s = re.sub(r"\s+", " ", s).strip()
    # Convert trailing medial sigma (σ) to final sigma (ς) at word boundaries
    s = re.sub(r"σ(?=$|\s)", "ς", s)
    return s


def parse_mes_text(diplomatic: str) -> Tuple[str, List[str], List[Dict[str, str]], int]:
    """Parse one CNTR MES diplomatic verse string.

    Returns:
      (clean_text, nomina_sacra, corrections, has_lacuna)
    """
    raw = diplomatic.strip()
    has_lacuna = 1 if any(ch in raw for ch in ("^", "%", "&", "*")) else 0

    # Handle empty / lacuna-only verse markers (`+`, `-`, `+~`, `-~`)
    if re.fullmatch(r"[+\-]~?", raw):
        return "", [], [], 1 if raw.startswith("-") else has_lacuna

    # 1. Extract nomina sacra across the whole diplomatic string (deduplicated in order)
    nomina_sacra: List[str] = []
    seen_ns: set[str] = set()
    for m in _NOMEN_SACRUM_RE.finditer(raw):
        cleaned_ns = _clean_mes_fragment(m.group(1))
        if cleaned_ns and cleaned_ns not in seen_ns:
            seen_ns.add(cleaned_ns)
            nomina_sacra.append(cleaned_ns)

    # 2. Extract scribal correction layers & build primary reading stream
    corrections: List[Dict[str, str]] = []

    def _replace_corr_group(match: re.Match[str]) -> str:
        group_str = match.group(0)
        edits = list(_SINGLE_EDIT_RE.finditer(group_str))
        chosen: Optional[str] = None
        fallback_x: Optional[str] = None
        for em in edits:
            hand_code = em.group(1) or "corr"
            txt = _clean_mes_fragment(em.group(2))
            corrections.append({"hand": hand_code, "text": txt})
            if hand_code == "corr" and chosen is None:
                chosen = em.group(2)
            elif hand_code == "x" and fallback_x is None:
                fallback_x = em.group(2)
        if chosen is not None:
            return chosen
        if fallback_x is not None:
            return fallback_x
        return edits[0].group(2) if edits else ""

    primary_raw = _CORR_GROUP_RE.sub(_replace_corr_group, raw)
    clean_text = _clean_mes_fragment(primary_raw)
    return clean_text, nomina_sacra, corrections, has_lacuna


# =============================================================================
# Builder & Strict CC-BY-SA-4.0 Isolation Gate
# =============================================================================

def audit_cntr_db(conn: sqlite3.Connection) -> None:
    """Verify strict CC-BY-SA-4.0 license tagging & attribution on cntr-witnesses.sqlite."""
    l_src = conn.execute("SELECT id, license, credit FROM source").fetchall()
    if not l_src or any(lic != "CC-BY-SA-4.0" for _, lic, _ in l_src):
        raise RuntimeError(f"CNTR pack source license mismatch: {l_src}")
    if not any("Alan Bunning" in cred for _, _, cred in l_src):
        raise RuntimeError("CNTR pack missing required Alan Bunning attribution")
    bad_w = conn.execute("SELECT id, license FROM witness_meta WHERE license != 'CC-BY-SA-4.0'").fetchall()
    if bad_w:
        raise RuntimeError(f"CNTR witness_meta license mismatch: {bad_w[:5]}")


def build_cntr_witnesses_pack(
    sources_dir: pathlib.Path = DEFAULT_SOURCES_DIR,
    output_dir: pathlib.Path = DEFAULT_OUTPUT_DIR,
) -> Dict[str, Any]:
    class1_dir = sources_dir / "cntr-transcriptions" / "class 1"
    if not class1_dir.exists():
        raise FileNotFoundError(f"CNTR class 1 directory not found: {class1_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    db_path = output_dir / "cntr-witnesses.sqlite"
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.executescript(load_pack_schema("cntr-witnesses"))

    conn.execute(
        "INSERT INTO source(id, title, edition, url, license, license_url, license_statement, credit) "
        "VALUES (:id, :title, :edition, :url, :license, :license_url, :license_statement, :credit)",
        CNTR_SOURCE,
    )

    files = sorted(class1_dir.glob("*.txt"))
    total_verses = 0
    total_nomina_sacra = 0
    total_corrections = 0
    papyri_count = 0
    uncials_count = 0

    for fp in files:
        stem = fp.stem
        wmeta = witness_meta_for_stem(stem)
        if wmeta["ms_type"] == "papyrus":
            papyri_count += 1
        else:
            uncials_count += 1

        verse_rows: List[Tuple[Any, ...]] = []
        books_seen: List[str] = []
        books_set: set[str] = set()
        seen_vks: set[str] = set()

        for line in fp.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(" ", 1)
            if len(parts[0]) != 8 or not parts[0].isdigit():
                continue
            bbcccvvv = parts[0]
            diplomatic = parts[1].strip() if len(parts) > 1 else ""
            try:
                vk, canon = bbcccvvv_to_osis(bbcccvvv)
            except ValueError:
                continue
            if vk in seen_vks:
                continue
            seen_vks.add(vk)

            book = vk.split(".")[0]
            if book not in books_set:
                books_set.add(book)
                books_seen.append(book)

            clean_text, ns, corrs, has_lacuna = parse_mes_text(diplomatic)
            total_nomina_sacra += len(ns)
            total_corrections += len(corrs)
            verse_rows.append((
                wmeta["id"], vk, bbcccvvv, canon, clean_text, diplomatic,
                json.dumps(ns, ensure_ascii=False),
                json.dumps(corrs, ensure_ascii=False),
                has_lacuna,
            ))

        conn.execute(
            "INSERT INTO witness_meta(id, cntr_id, siglum, name, ms_class, ms_type, date_min, date_max, "
            "century_label, verse_count, books_json, source, license) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'cntr-transcriptions', 'CC-BY-SA-4.0')",
            (
                wmeta["id"], wmeta["cntr_id"], wmeta["siglum"], wmeta["name"],
                wmeta["ms_class"], wmeta["ms_type"], wmeta["date_min"], wmeta["date_max"],
                wmeta["century_label"], len(verse_rows), json.dumps(books_seen, ensure_ascii=False),
            ),
        )
        conn.executemany(
            "INSERT INTO witness_verses(witness_id, vk, bbcccvvv, canon, clean_text, diplomatic_text, "
            "nomina_sacra_json, corrections_json, has_lacuna) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            verse_rows,
        )
        total_verses += len(verse_rows)

    built_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta_rows = {
        "schemaVersion": str(SCHEMA_VERSION),
        "packId": "app-pack:cntr-witnesses",
        "builtAt": built_at,
        "tier": "on-demand",
        "license": "CC-BY-SA-4.0",
        "attribution": CNTR_SOURCE["credit"],
        "witnessCount": str(len(files)),
        "papyriCount": str(papyri_count),
        "uncialsCount": str(uncials_count),
        "verseCount": str(total_verses),
        "nominaSacraInstances": str(total_nomina_sacra),
        "correctionLayersCount": str(total_corrections),
    }
    for k, v in meta_rows.items():
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", (k, v))

    conn.commit()
    audit_cntr_db(conn)
    conn.execute("VACUUM")
    conn.execute("ANALYZE")
    conn.commit()
    conn.close()

    # Compress to .xz
    xz_path = output_dir / "cntr-witnesses.sqlite.xz"
    raw_bytes = db_path.read_bytes()
    xz_bytes = lzma.compress(raw_bytes, preset=6)
    xz_path.write_bytes(xz_bytes)

    manifest = {
        "pack_id": "app-pack:cntr-witnesses",
        "schema_version": SCHEMA_VERSION,
        "built_at": built_at,
        "tier": "on-demand",
        "license_kind": "cc-by-sa",
        "license": "CC-BY-SA-4.0",
        "attribution": CNTR_SOURCE["credit"],
        "sqlite_file": db_path.name,
        "sqlite_bytes": len(raw_bytes),
        "sqlite_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "xz_file": xz_path.name,
        "xz_bytes": len(xz_bytes),
        "xz_sha256": hashlib.sha256(xz_bytes).hexdigest(),
        "counts": {
            "witnesses": len(files),
            "papyri": papyri_count,
            "uncials": uncials_count,
            "witness_verses": total_verses,
            "nomina_sacra_instances": total_nomina_sacra,
            "correction_layers": total_corrections,
        },
    }
    (output_dir / "cntr-witnesses.manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build isolated app-pack:cntr-witnesses (Wave 1B, CC-BY-SA-4.0)")
    ap.add_argument("--sources", type=pathlib.Path, default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUTPUT_DIR)
    args = ap.parse_args(argv)
    manifest = build_cntr_witnesses_pack(args.sources, args.out)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
