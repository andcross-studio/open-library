#!/usr/bin/env python3
"""Standalone helpers for `cc0/pipelines/pre800-wave3/`.

Provides clean-room implementations of:
  - `detect_latin_in_greek_script`: guards against First1KGreek Latin-as-Greek beta-code corruption
  - `AuthorShortResolver`: reads `data/chronology/chronology.json` with clean fallback
  - `compute_age_id`, `build_ref`, `build_label`, `MAX_PAYLOAD_BYTES`, `ExportError`

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CHRONOLOGY_PATH = REPO / "data" / "chronology" / "chronology.json"

MAX_PAYLOAD_BYTES = 1_500_000
MAX_REF_LEN = 160
MAX_LABEL_LEN = 200


class ExportError(Exception):
    pass


# ---------------------------------------------------------------------------
# Beta-code Latin-in-Greek-script corruption detector
# ---------------------------------------------------------------------------

_STRONG_LATIN_IN_GREEK_RE = re.compile(
    r"#3υ"
    r"|\b("
    r"ξονφιδο|μισι|αυτεμ|ενιμ|εσσε|ϝος|ϝιργινες|ϝερο|ϝοβις|ϝεστρα|ϝεστρις|ϝιτα"
    r"|δομινυς|δομινυμ|δομινο|δομινε|ιγιτυρ|παενιτεντια[εμ]?|μανδατα|μανδατις"
    r"|ξονϝερσατ\w*|ξομμενδ\w*|θυονιαμ|θυιξυμ\w*|ατθυε|ηυιυσμοδι|ηαεξ|ηοξ|ηυιυς"
    r"|νιηιλ|παστορ|παστορι|παστορεμ|ομνιβυς|ομνια|ομνες|πραεξιπ\w*|σξριπτ\w*"
    r"|σπιριτυμ|τυρρις|φυλλονι|ρεμεδιατε|ξοντριστατυς|πρεσβψτερ|ινξολυμες"
    r"|εχερξιτατος|σαξρις|λιτερις|λατετ|ηαβιτεντ|τεξυμ"
    r")\b"
)

_WEAK_LATIN_FUNC_RE = re.compile(
    r"\b(ετ|ιν|αδ|νον|υτ|σεδ|ξυμ|εστ|συντ|εραντ|κυι|κυοδ|κυια|ϝελ|αυτ)\b"
)


def detect_latin_in_greek_script(text: str) -> List[str]:
    """Return a list of flagged Latin-as-Greek beta-code tokens (empty when clean)."""
    if not text:
        return []
    hits: List[str] = []
    seen = set()
    for m in _STRONG_LATIN_IN_GREEK_RE.finditer(text):
        tok = m.group(0)
        if tok not in seen:
            seen.add(tok)
            hits.append(tok)
    weak_matches = _WEAK_LATIN_FUNC_RE.findall(text)
    if len(set(weak_matches)) >= 4 and len(weak_matches) >= 6:
        for tok in weak_matches:
            if tok not in seen:
                seen.add(tok)
                hits.append(tok)
    return hits


# ---------------------------------------------------------------------------
# Author short name, age classification, ref & label helpers
# ---------------------------------------------------------------------------


def _norm_key(s: str) -> str:
    s = s.strip().lower()
    s = s.replace("\u00e6", "ae").replace("\u0153", "oe").replace("\u2019", "'")
    return re.sub(r"\s+", " ", s)


def _truncate(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _slug(s: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return out or "work"


def load_chronology_shorts(path: Path = CHRONOLOGY_PATH) -> Dict[str, str]:
    shorts: Dict[str, str] = {}
    if not path.is_file():
        return shorts
    data = json.loads(path.read_text(encoding="utf-8"))
    for entry in data.get("entries", []):
        if entry.get("kind") != "person":
            continue
        short = entry.get("short")
        if not isinstance(short, str) or not short.strip():
            continue
        short = short.strip()
        name = entry.get("name")
        if isinstance(name, str) and name.strip():
            shorts.setdefault(_norm_key(name), short)
        for alias in entry.get("aliases") or []:
            if isinstance(alias, str) and alias.strip():
                shorts.setdefault(_norm_key(alias), short)
    return shorts


class AuthorShortResolver:
    def __init__(self, chronology_path: Path = CHRONOLOGY_PATH):
        self._chronology = load_chronology_shorts(chronology_path)

    def resolve(self, author: Optional[str]) -> str:
        if not isinstance(author, str) or not author.strip():
            return "Anonymous"
        raw = author.strip()
        return self._chronology.get(_norm_key(raw), raw)


def compute_age_id(payload: Dict[str, Any]) -> str:
    """Canonical Church History age id: pre-nicaea (<325), post-nicaea (325..680), dark-ages (681..799)."""
    ds = payload.get("date_start")
    de = payload.get("date_end")
    ds_i = ds if isinstance(ds, int) and not isinstance(ds, bool) else None
    de_i = de if isinstance(de, int) and not isinstance(de, bool) else None
    cent = payload.get("century")
    cent_i = cent if isinstance(cent, int) and not isinstance(cent, bool) else None

    year: Optional[int] = None
    if ds_i is not None and de_i is not None:
        year = (ds_i + de_i) // 2
    elif ds_i is not None:
        year = ds_i
    elif de_i is not None:
        year = de_i

    if (year is None or year < 33) and cent_i is not None and 1 <= cent_i <= 8:
        year = (cent_i - 1) * 100 + 50

    if year is not None and year >= 800 and ds_i is not None and ds_i < 800 and (cent_i is None or cent_i <= 8):
        year = ds_i

    if year is None:
        return "post-nicaea"
    if year < 325:
        return "pre-nicaea"
    if year <= 680:
        return "post-nicaea"
    return "dark-ages"


def build_ref(pid: str, resource_id: str, payload: Dict[str, Any]) -> str:
    ccel_id = payload.get("ccel_id")
    if isinstance(ccel_id, str) and ccel_id.strip():
        return _truncate(ccel_id.strip(), MAX_REF_LEN)

    work_id = payload.get("work_id")
    work_key = work_id.strip() if isinstance(work_id, str) and work_id.strip() else None
    if not work_key:
        wt = payload.get("work_title")
        work_key = _slug(wt) if isinstance(wt, str) and wt.strip() else resource_id

    section_ref = payload.get("section_ref")
    if isinstance(section_ref, str) and section_ref.strip():
        return _truncate(f"{work_key}:{section_ref.strip()}", MAX_REF_LEN)

    chunk_index = payload.get("chunk_index")
    if isinstance(chunk_index, int) and not isinstance(chunk_index, bool):
        return _truncate(f"{work_key}#{chunk_index}", MAX_REF_LEN)

    seq = payload.get("seq")
    if isinstance(seq, int) and not isinstance(seq, bool):
        return _truncate(f"{work_key}#{seq}", MAX_REF_LEN)

    return _truncate(f"{work_key}#{pid}", MAX_REF_LEN)


def build_label(payload: Dict[str, Any], is_note: bool = False) -> str:
    author = (payload.get("author") or "").strip() or "Anonymous"
    wid = payload.get("work_id")
    work_title = (
        (payload.get("work_title") or "").strip()
        or (payload.get("volume_title") or "").strip()
        or (wid.strip() if isinstance(wid, str) and wid.strip() else "")
        or "Untitled"
    )
    sub_work = (payload.get("sub_work") or "").strip()
    section_ref = (payload.get("section_ref") or "").strip()

    parts = [f"{author} \u00b7 {work_title}"]
    if sub_work and sub_work.lower() != work_title.lower():
        parts.append(f"\u2014 {sub_work}")
    if section_ref and not section_ref.lower().startswith(work_title.lower()):
        parts.append(f"({section_ref})")
    elif is_note and payload.get("note_n") is not None:
        parts.append(f"(note {payload['note_n']})")
    return _truncate(" ".join(parts), MAX_LABEL_LEN)
