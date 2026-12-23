#!/usr/bin/env python3
"""Transparent 'Classic Car Restoration' Ledger validator, applier, and exporter.

Implements the canonical 28-op `*.corrections.jsonl` restoration ledger format:
  - Strict validation of all 28 canonical op types and shared metadata
  - Exact-match `op: "text"` applier (fails loudly on any missed target)
  - Upstream-fix recorder for `op: "listed"`
  - House-rule (`"house"` / `HOUSE_FORM_RULES`) aggregator
  - `andcross-book/1` JSON exporter (`changes[]`, `house_rules[]`, `ops_omitted`,
    `dropped` tombstones, deterministic SHA-256 `h_corrected` and `h`)
  - Reader-facing Markdown Corrections page generator (`corrections-note.md` +
    House Modernisations summary + grouped Text / Original Languages /
    Scripture / Numbering tables)

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

CONTRACT_VERSION = "andcross-book/1"

CANONICAL_OPS: Tuple[str, ...] = (
    "text",
    "listed",
    "osis",
    "not-scripture",
    "note",
    "retitle",
    "voice",
    "merge",
    "retype",
    "drop",
    "drop-div",
    "rule",
    "lift",
    "front",
    "promote-div",
    "move",
    "author",
    "lineate",
    "list",
    "keep-untagged",
    "keep-markup",
    "keep-greek",
    "keep-unreferenced",
    "keep-prose",
    "anchor",
    "class",
    "unresolved",
    "normalize",
)
CANONICAL_OP_SET = frozenset(CANONICAL_OPS)

BOOKKEEPING_OPS = frozenset({"anchor", "class"})
KEEP_OPS = frozenset(
    {
        "keep-untagged",
        "keep-markup",
        "keep-greek",
        "keep-unreferenced",
        "keep-prose",
    }
)

NORMAL_FORMS: Tuple[str, ...] = ("NFC", "NFD", "NFKC", "NFKD")

VALID_GROUPS: Tuple[str, ...] = ("text", "greek", "scripture", "numbering")
GROUP_TITLES: Dict[str, str] = {
    "text": "Text",
    "greek": "Original Languages",
    "scripture": "Scripture",
    "numbering": "Numbering",
}

HOUSE_FORM_RULES = frozenset({"data.part-name", "data.label-dash"})

RULE_NOTES: Dict[str, str] = {
    "data.ref-numeral": "the reference was coded with the wrong chapter; the code now follows the printed numerals",
    "data.ref-untagged": "the reference was printed but not coded; it now is, and takes its margin reference",
    "data.ref-continuation": "a further place in the same book, printed without the book’s name, was not coded; it now is, as the reference before it",
    "data.ref-unmendable": "the printed reference names no verse; it stays as printed, with no margin reference",
    "data.grc-keying": "the transcription keyed the Greek accent or breathing twice; one accent to a vowel, as printed",
}

HOUSE_RULE_DESCRIPTIONS: Dict[str, str] = {
    "unicode-nfc": "Unicode normalised to its composed form (NFC): the same letters and accents, each stored one way.",
    "typography": "Typography made consistent: dashes closed up, curly quotes, spacing, and no-break spaces.",
    "supplied-italic": "Words the translators supplied, bracketed in the source, set in italic.",
    "reporter-voice": "A later author’s narration framing a preserved Father’s words, bracketed in the source, set in reporter voice without brackets.",
    "scripture-form": "Scripture references cited in consistent house form.",
    "scripture-margin": "Standalone Scripture reference notes lifted into the margin beside the words.",
    "gloss": "Transliteration and concise gloss provided for original-language runs.",
    "strongs": "Strong’s lexical numbers attached to original-language words.",
    "latin-lemma": "Canonical Latin lemma links attached to Latin words.",
    "margin-dates": "Historical dates set in the margin.",
    "section-numbers": "Standard scholarly section numbers placed inline.",
    "speaker-names": "Dialogue turns labeled with their speaker in the margin without altering the text.",
    "editor-remark-note": "Whole-paragraph editorial remarks set as notes.",
    "title-case": "Headings harmonized to title case.",
    "title-case-heads": "Division headings harmonized to title case.",
    "part-name": "Part divider names harmonized to house form.",
    "label-dash": "Chapter label em-dashes harmonized to house form.",
    "greek-breathing": "Greek breathings keyed before capital letters placed properly on the capital.",
    "greek-accents": "Greek printed bare in the source edition supplied with standard polytonic accents and breathings.",
    "citation-style": "References to classical and patristic works harmonized to modern citation style.",
    "italic-spans": "Italics marked in plain-text sources set in italic.",
    "title-no-stop": "Work, part, and minor titles set without trailing full stops (preserving abbreviations, questions, and exclamations).",
    "head-case": "All-lowercase headings restored to sentence case with proper nouns and Roman numerals capitalized.",
}

_TAG_RE = re.compile(r"<[^>]*>")
_REFS_RE = re.compile(r'<m?ref\b[^>]*\bosis="([^"]*)"')
_WRAPPED_REF_RE = re.compile(r'<ref\b[^>]*\bosis="[^"]+"[^>]*>(.*?)</ref>')
_WS_RE = re.compile(r"\s+")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


class LedgerValidationError(ValueError):
    """Raised when a restoration ledger op violates the 28-op schema."""


class MissedTargetError(LookupError):
    """Raised when an exact-match `text` op cannot find its block or `wrong` target."""


@dataclass
class LedgerEntry:
    """One validated JSONL operation with its 1-based source line number."""

    line: int
    op: str
    data: Dict[str, Any]
    source_file: str = ""

    @property
    def src(self) -> str:
        return f"{self.source_file}:{self.line}" if self.source_file else f"line:{self.line}"


@dataclass
class Fix:
    """A single reader-visible fix for the Corrections page and export cross-links."""

    n: int
    group: str
    point: str
    was: str
    now: str
    note: str
    src: str
    was_none: bool = False
    now_none: bool = False
    now_added: bool = False
    op: str = ""
    source_line: int = 0
    place: str = ""


@dataclass
class HouseRuleSummary:
    """Aggregated statistics for a single house-wide modernisation rule."""

    rule_id: str
    count: int
    block_ids: List[str] = field(default_factory=list)
    description: str = ""


# ---------------------------------------------------------------------------
# Text & markup helpers (aligned with build/corrections.rs)
# ---------------------------------------------------------------------------


def plain(markup: str) -> str:
    """Convert stored XML-like markup into plain readable text."""
    text = _TAG_RE.sub("", markup)
    text = (
        text.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )
    return _WS_RE.sub(" ", text)


def extract_refs(markup: str) -> List[str]:
    """Return all OSIS reference codes carried by `<ref>` and `<mref>` tags, in order."""
    out: List[str] = []
    for match in _REFS_RE.finditer(markup):
        for code in match.group(1).split():
            if code:
                out.append(code)
    return out


def is_greek(text: str) -> bool:
    """Return True if text contains Greek or Greek Extended characters."""
    for ch in text:
        cp = ord(ch)
        if (0x0370 <= cp <= 0x03FF) or (0x1F00 <= cp <= 0x1FFF):
            return True
    return False


def is_original_language(text: str) -> bool:
    """Return True if text contains Greek, Hebrew, or Syriac characters."""
    for ch in text:
        cp = ord(ch)
        if (
            (0x0370 <= cp <= 0x03FF)  # Greek and Coptic
            or (0x1F00 <= cp <= 0x1FFF)  # Greek Extended
            or (0x0590 <= cp <= 0x05FF)  # Hebrew
            or (0x0700 <= cp <= 0x074F)  # Syriac
        ):
            return True
    return False


def format_osis_list(codes: Sequence[str]) -> str:
    """Format a list of OSIS codes into a readable house-style citation string."""
    cleaned = [c.strip() for c in codes if c and c.strip()]
    if not cleaned:
        return ""
    formatted: List[str] = []
    for code in cleaned:
        if "-" in code:
            left, right = code.split("-", 1)
            lp = left.split(".")
            rp = right.split(".")
            if len(lp) == 3 and len(rp) == 3 and lp[0] == rp[0] and lp[1] == rp[1]:
                formatted.append(f"{lp[0]} {lp[1]}:{lp[2]}–{rp[2]}")
            elif len(lp) == 3 and len(rp) == 3 and lp[0] == rp[0]:
                formatted.append(f"{lp[0]} {lp[1]}:{lp[2]}–{rp[1]}:{rp[2]}")
            else:
                formatted.append(f"{_format_single_osis(left)}–{_format_single_osis(right)}")
        else:
            formatted.append(_format_single_osis(code))
    return "; ".join(formatted)


def _format_single_osis(code: str) -> str:
    parts = code.split(".")
    if len(parts) == 3:
        return f"{parts[0]} {parts[1]}:{parts[2]}"
    if len(parts) == 2:
        return f"{parts[0]} {parts[1]}"
    return code


def diff_window(was: str, now: str) -> Tuple[str, str]:
    """Return the minimal word-bounded differing window between `was` and `now`.

    Widens differing characters to whole words; if only punctuation or spacing
    changed, widens by one additional word on each side for reader clarity.
    """
    p = 0
    limit = min(len(was), len(now))
    while p < limit and was[p] == now[p]:
        p += 1

    s = 0
    max_s = min(len(was) - p, len(now) - p)
    while s < max_s and was[len(was) - 1 - s] == now[len(now) - 1 - s]:
        s += 1

    def widen_words(v: str, lo: int, hi: int, extra: int) -> Tuple[int, int]:
        for k in range(extra + 1):
            if k > 0:
                while lo > 0 and v[lo - 1] == " ":
                    lo -= 1
                while hi < len(v) and v[hi] == " ":
                    hi += 1
            while lo > 0 and v[lo - 1] != " ":
                lo -= 1
            while hi < len(v) and v[hi] != " ":
                hi += 1
        return lo, hi

    changed_a = was[p : len(was) - s]
    changed_b = now[p : len(now) - s]
    has_alnum = any(c.isalnum() for c in changed_a) or any(c.isalnum() for c in changed_b)
    extra = 0 if has_alnum else 1
    alo, ahi = widen_words(was, p, len(was) - s, extra)
    blo, bhi = widen_words(now, p, len(now) - s, extra)
    return was[alo:ahi].strip(), now[blo:bhi].strip()


# ---------------------------------------------------------------------------
# Validation for all 28 canonical ops
# ---------------------------------------------------------------------------


def _require_str(op_obj: Mapping[str, Any], key: str, op_name: str, *, allow_empty: bool = True) -> str:
    val = op_obj.get(key)
    if not isinstance(val, str):
        raise LedgerValidationError(f"op {op_name!r}: missing or non-string required field {key!r}")
    if not allow_empty and not val:
        raise LedgerValidationError(f"op {op_name!r}: field {key!r} must be non-empty")
    return val


def _validate_shared_metadata(op_obj: Mapping[str, Any], op_name: str) -> None:
    for str_field in ("note", "why", "house", "rule", "source", "at", "was", "printed"):
        if str_field in op_obj and op_obj[str_field] is not None:
            if not isinstance(op_obj[str_field], str):
                raise LedgerValidationError(f"op {op_name!r}: metadata {str_field!r} must be a string")

    if "page" in op_obj and op_obj["page"] is not None:
        pg = op_obj["page"]
        if isinstance(pg, bool) or not isinstance(pg, (str, int)):
            raise LedgerValidationError(f"op {op_name!r}: metadata 'page' must be a string or integer")

    if "group" in op_obj and op_obj["group"] is not None:
        g = op_obj["group"]
        if not isinstance(g, str) or g not in VALID_GROUPS:
            raise LedgerValidationError(
                f"op {op_name!r}: group {g!r} must be one of {', '.join(VALID_GROUPS)}"
            )

    if "shows" in op_obj and op_obj["shows"] is not None:
        shows = op_obj["shows"]
        if (
            not isinstance(shows, list)
            or len(shows) != 2
            or not all(isinstance(x, str) for x in shows)
        ):
            raise LedgerValidationError(f"op {op_name!r}: 'shows' must be a 2-element list of strings")

    if "added" in op_obj and op_obj["added"] is not None:
        if not isinstance(op_obj["added"], bool):
            raise LedgerValidationError(f"op {op_name!r}: 'added' must be a boolean")


class _LedgerState:
    """Tracks cross-line uniqueness invariants while validating a ledger."""

    def __init__(self) -> None:
        self.authors: set[str] = set()
        self.retitles: set[str] = set()
        self.note_ids: set[str] = set()
        self.voices: set[Tuple[str, str, str, bool]] = set()


def validate_op(op_obj: Any, state: Optional[_LedgerState] = None) -> str:
    """Validate a single restoration op dict against the 28-op schema.

    Returns the validated `op` name or raises `LedgerValidationError`.
    """
    if not isinstance(op_obj, Mapping):
        raise LedgerValidationError("operation must be a JSON object")

    op_name = op_obj.get("op")
    if not isinstance(op_name, str) or op_name not in CANONICAL_OP_SET:
        raise LedgerValidationError(f"unknown correction op {op_name!r}")

    _validate_shared_metadata(op_obj, op_name)

    if op_name == "osis":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "osis", op_name, allow_empty=False)

    elif op_name == "not-scripture":
        _require_str(op_obj, "id", op_name, allow_empty=False)

    elif op_name == "normalize":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "house", op_name, allow_empty=False)
        form = op_obj.get("form")
        if form not in NORMAL_FORMS:
            raise LedgerValidationError(f"normalize: 'form' {form!r} must be one of {', '.join(NORMAL_FORMS)}")

    elif op_name == "text":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "wrong", op_name, allow_empty=False)
        _require_str(op_obj, "right", op_name, allow_empty=True)

    elif op_name == "listed":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "now", op_name, allow_empty=True)
        _require_str(op_obj, "note", op_name, allow_empty=False)
        for flag in ("was-none", "now-none"):
            if flag in op_obj and not isinstance(op_obj[flag], bool):
                raise LedgerValidationError(f"op 'listed': {flag!r} must be a boolean")
        if "words" in op_obj and not isinstance(op_obj["words"], str):
            raise LedgerValidationError("op 'listed': 'words' must be a string")

    elif op_name == "author":
        bid = _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "why", op_name, allow_empty=False)
        _require_str(op_obj, "was", op_name, allow_empty=True)
        _require_str(op_obj, "author", op_name, allow_empty=False)
        if "." in bid:
            raise LedgerValidationError(
                f"author: {bid!r} is not a top-level part (must be a div1 id without '.')"
            )
        if state is not None:
            if bid in state.authors:
                raise LedgerValidationError(f"author: {bid!r} given twice")
            state.authors.add(bid)

    elif op_name == "retitle":
        bid = _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "was", op_name, allow_empty=False)
        _require_str(op_obj, "title", op_name, allow_empty=False)
        _require_str(op_obj, "note", op_name, allow_empty=False)
        if state is not None:
            if bid in state.retitles:
                raise LedgerValidationError(f"retitle: {bid!r} retitled twice")
            state.retitles.add(bid)

    elif op_name == "note":
        block = _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "after", op_name, allow_empty=False)
        note_id = _require_str(op_obj, "note_id", op_name, allow_empty=False)
        markup = _require_str(op_obj, "markup", op_name, allow_empty=False)
        prefix = f"{block}.ed"
        if not note_id.startswith(prefix):
            raise LedgerValidationError(
                f"note: note_id {note_id!r} must start with {prefix!r}"
            )
        stripped = markup.strip()
        if not (stripped.startswith("[") and stripped.endswith("]")):
            raise LedgerValidationError(
                f"note {note_id!r}: added note markup must stand in editors' brackets '[...]'"
            )
        if state is not None:
            if note_id in state.note_ids:
                raise LedgerValidationError(f"note {note_id!r}: added twice")
            state.note_ids.add(note_id)

    elif op_name == "merge":
        ids = op_obj.get("ids")
        if not isinstance(ids, list) or len(ids) < 2 or not all(isinstance(x, str) and x for x in ids):
            raise LedgerValidationError("merge: 'ids' must be a list of two or more non-empty strings")
        as_val = op_obj.get("as")
        if as_val is not None and as_val not in ("list", "verse"):
            raise LedgerValidationError(f"merge: 'as' {as_val!r} must be 'list' or 'verse'")
        into = op_obj.get("into", ids[0])
        if not isinstance(into, str) or into not in ids:
            raise LedgerValidationError(f"merge: 'into' {into!r} is not among its ids")
        if "sep" in op_obj and not isinstance(op_obj["sep"], str):
            raise LedgerValidationError("merge: 'sep' must be a string")

    elif op_name == "retype":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "block_type", op_name, allow_empty=False)
        if "level" in op_obj and op_obj["level"] is not None:
            lvl = op_obj["level"]
            if isinstance(lvl, bool) or not isinstance(lvl, int):
                raise LedgerValidationError("retype: 'level' must be an integer")

    elif op_name == "class":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        if "class" in op_obj and op_obj["class"] is not None and not isinstance(op_obj["class"], str):
            raise LedgerValidationError("class: 'class' must be a string or null")

    elif op_name == "drop":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        if "carry" in op_obj and not isinstance(op_obj["carry"], bool):
            raise LedgerValidationError("drop: 'carry' must be a boolean")

    elif op_name in ("drop-div", "rule", "lift", "front", "promote-div"):
        _require_str(op_obj, "id", op_name, allow_empty=False)

    elif op_name == "move":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "after", op_name, allow_empty=False)

    elif op_name == "anchor":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "s1", op_name, allow_empty=False)
        for opt in ("s2", "before"):
            if opt in op_obj and op_obj[opt] is not None and not isinstance(op_obj[opt], str):
                raise LedgerValidationError(f"anchor: {opt!r} must be a string")

    elif op_name == "unresolved":
        pass  # Arbitrary editorial judgment record

    elif op_name in ("keep-untagged", "keep-markup", "keep-greek"):
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "printed", op_name, allow_empty=False)
        _require_str(op_obj, "note", op_name, allow_empty=False)

    elif op_name == "voice":
        bid = _require_str(op_obj, "id", op_name, allow_empty=False)
        opens = _require_str(op_obj, "opens", op_name, allow_empty=False)
        who = _require_str(op_obj, "who", op_name, allow_empty=False)
        _require_str(op_obj, "why", op_name, allow_empty=False)
        lost_open = op_obj.get("lost_open", False)
        if not isinstance(lost_open, bool):
            raise LedgerValidationError("voice: 'lost_open' must be a boolean")
        if not opens.strip() or opens.startswith("["):
            raise LedgerValidationError(
                f"voice {bid!r}: 'opens' must give the span's first words without its opening bracket"
            )
        key = (bid, opens, who, lost_open)
        if state is not None:
            if key in state.voices:
                raise LedgerValidationError(f"voice {bid!r}: {opens!r} given twice")
            state.voices.add(key)

    elif op_name in ("keep-unreferenced", "keep-prose"):
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "quote", op_name, allow_empty=False)
        _require_str(op_obj, "why", op_name, allow_empty=False)

    elif op_name == "lineate":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "quote", op_name, allow_empty=False)
        _require_str(op_obj, "why", op_name, allow_empty=False)
        lines = op_obj.get("lines")
        valid_lines = (
            isinstance(lines, list)
            and len(lines) >= 2
            and all(
                isinstance(item, list)
                and len(item) == 2
                and not isinstance(item[0], bool)
                and isinstance(item[0], int)
                and 1 <= item[0] <= 3
                and isinstance(item[1], str)
                for item in lines
            )
        )
        if not valid_lines:
            raise LedgerValidationError("op lineate: lines must be two or more [level 1-3, words]")

    elif op_name == "list":
        _require_str(op_obj, "id", op_name, allow_empty=False)
        _require_str(op_obj, "why", op_name, allow_empty=False)
        items = op_obj.get("items")
        valid_items = (
            isinstance(items, list)
            and len(items) >= 3
            and all(
                isinstance(item, list)
                and len(item) == 2
                and isinstance(item[0], str)
                and isinstance(item[1], str)
                for item in items
            )
        )
        if not valid_items:
            raise LedgerValidationError("op list: items must be three or more [number, words]")

    return op_name


def parse_ledger_text(text: str, source_file: str = "") -> List[LedgerEntry]:
    """Parse and validate a JSONL restoration ledger string."""
    entries: List[LedgerEntry] = []
    state = _LedgerState()
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        loc = f"{source_file}:{lineno}" if source_file else f"line {lineno}"
        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise LedgerValidationError(f"{loc}: invalid JSON: {exc}") from exc
        try:
            op_name = validate_op(obj, state=state)
        except LedgerValidationError as exc:
            raise LedgerValidationError(f"{loc}: {exc}") from exc
        entries.append(LedgerEntry(line=lineno, op=op_name, data=dict(obj), source_file=source_file))
    return entries


def load_ledger(path: Path) -> List[LedgerEntry]:
    """Read, parse, and validate a `*.corrections.jsonl` file from disk."""
    return parse_ledger_text(path.read_text(encoding="utf-8"), source_file=path.name)


# ---------------------------------------------------------------------------
# Exact-match `op: "text"` applier (zero silent misses)
# ---------------------------------------------------------------------------


def apply_text_ops(
    blocks: Mapping[str, str],
    entries: Sequence[LedgerEntry],
) -> Tuple[Dict[str, str], Dict[str, List[LedgerEntry]]]:
    """Apply every `op: "text"` entry in order using exact substring matching, and every
    `op: "normalize"` where it stands among them (`id: "*"` is every block).

    Returns `(updated_blocks, applied_by_id)`.
    Raises `MissedTargetError` loudly if a block id does not exist or if `wrong`
    does not match the block's current markup verbatim (zero silent misses).
    """
    updated: Dict[str, str] = dict(blocks)
    applied: Dict[str, List[LedgerEntry]] = {}

    for entry in entries:
        if entry.op == "normalize":
            target = entry.data["id"]
            if target != "*" and target not in updated:
                raise MissedTargetError(f"{entry.src}: normalize op targets unknown block id {target!r}")
            for bid in list(updated) if target == "*" else [target]:
                normal = unicodedata.normalize(entry.data["form"], updated[bid])
                if normal != updated[bid]:
                    updated[bid] = normal
                    applied.setdefault(bid, []).append(entry)
            continue
        if entry.op != "text":
            continue
        bid = entry.data["id"]
        wrong = entry.data["wrong"]
        right = entry.data["right"]

        if bid not in updated:
            raise MissedTargetError(
                f"{entry.src}: text op targets unknown block id {bid!r}"
            )
        current = updated[bid]
        idx = current.find(wrong)
        if idx < 0:
            raise MissedTargetError(
                f"{entry.src}: text op missed target in block {bid!r}: {wrong!r} not found"
            )
        # Replace exact matched span once (deterministic left-to-right application)
        updated[bid] = current[:idx] + right + current[idx + len(wrong) :]
        applied.setdefault(bid, []).append(entry)

    return updated, applied


# ---------------------------------------------------------------------------
# Upstream-fix recorder (`op: "listed"`)
# ---------------------------------------------------------------------------


def build_listed_op(
    block_id: str,
    *,
    was: str,
    now: str,
    note: str,
    words: str = "",
    was_none: bool = False,
    now_none: bool = False,
    why: Optional[str] = None,
    group: Optional[str] = None,
    source: Optional[str] = None,
    page: Optional[str | int] = None,
) -> Dict[str, Any]:
    """Construct and validate a transparent `op: "listed"` upstream-fix record."""
    record: Dict[str, Any] = {
        "op": "listed",
        "id": block_id,
        "was": was,
        "now": now,
        "note": note,
    }
    if words:
        record["words"] = words
    if was_none:
        record["was-none"] = True
    if now_none:
        record["now-none"] = True
    if why is not None:
        record["why"] = why
    if group is not None:
        record["group"] = group
    if source is not None:
        record["source"] = source
    if page is not None:
        record["page"] = page
    validate_op(record)
    return record


def append_listed_op(ledger_path: Path, record: Mapping[str, Any]) -> None:
    """Validate and append a `listed` op as a compact JSONL line."""
    if record.get("op") != "listed":
        raise LedgerValidationError("append_listed_op requires op == 'listed'")
    validate_op(record)
    line = json.dumps(dict(record), ensure_ascii=False)
    existing = ledger_path.read_text(encoding="utf-8") if ledger_path.exists() else ""
    prefix = "" if (not existing or existing.endswith("\n")) else "\n"
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(f"{prefix}{line}\n")


# ---------------------------------------------------------------------------
# House-rule aggregation & Corrections page fix extraction
# ---------------------------------------------------------------------------


def is_house_op(data: Mapping[str, Any]) -> Optional[str]:
    """Return the house rule id if an op represents a house-wide modernisation."""
    if isinstance(data.get("house"), str) and data["house"]:
        return data["house"]
    rule = data.get("rule")
    if isinstance(rule, str) and rule in HOUSE_FORM_RULES:
        return rule.removeprefix("data.")
    return None


def aggregate_house_rules(entries: Sequence[LedgerEntry]) -> Dict[str, HouseRuleSummary]:
    """Aggregate all house-wide modernisation ops (`house`, `HOUSE_FORM_RULES`, `voice`)."""
    counts: Dict[str, int] = {}
    blocks: Dict[str, List[str]] = {}

    def record(rule_id: str, block_id: Optional[str]) -> None:
        counts[rule_id] = counts.get(rule_id, 0) + 1
        if block_id:
            lst = blocks.setdefault(rule_id, [])
            if block_id not in lst:
                lst.append(block_id)

    for entry in entries:
        bid = entry.data.get("id") if isinstance(entry.data.get("id"), str) else None
        h_rule = is_house_op(entry.data)
        if h_rule:
            record(h_rule, None if bid == "*" else bid)
        elif entry.op == "voice":
            record("reporter-voice", bid)

    out: Dict[str, HouseRuleSummary] = {}
    for rule_id in sorted(counts):
        out[rule_id] = HouseRuleSummary(
            rule_id=rule_id,
            count=counts[rule_id],
            block_ids=blocks.get(rule_id, []),
            description=HOUSE_RULE_DESCRIPTIONS.get(
                rule_id, f"House modernisation rule '{rule_id}'."
            ),
        )
    return out


def resolve_op_note(data: Mapping[str, Any]) -> str:
    """Resolve the reader-facing note (`note` field, else `RULE_NOTES[rule]`)."""
    note = data.get("note")
    if isinstance(note, str) and note:
        return note
    rule = data.get("rule")
    if isinstance(rule, str):
        return RULE_NOTES.get(rule, "")
    return ""


def extract_fixes(
    entries: Sequence[LedgerEntry],
    numbering_fixes: Optional[Sequence[Fix]] = None,
    places: Optional[Mapping[str, str]] = None,
) -> List[Fix]:
    """Convert validated ledger entries into numbered reader-facing `Fix` rows."""
    out: List[Fix] = []
    place_map = places or {}

    for entry in entries:
        data = entry.data
        op = entry.op
        note = resolve_op_note(data)
        fix: Optional[Fix] = None

        if op == "text":
            if is_house_op(data):
                continue
            wrong = data["wrong"]
            right = data["right"]
            pw, pr = plain(wrong), plain(right)
            rw, rr = extract_refs(wrong), extract_refs(right)
            if pw == pr and rw == rr:
                # Markup-only change (tagging/splitting a run): not listed as text change
                continue
            added = [c for c in rr if c not in rw]
            if pw == pr or (
                added and pr.rstrip().endswith(pw.rstrip()) and len(pr) - len(pw) < 4
            ):
                was_str = format_osis_list(rw)
                now_str = format_osis_list(rr)
                coded = ""
                for m in _WRAPPED_REF_RE.finditer(right):
                    if m.group(0) not in wrong:
                        cand = plain(m.group(1)).strip()
                        if cand and cand in pw:
                            coded = cand
                            break
                if coded and not was_str:
                    was_final, was_none = coded, False
                elif not was_str:
                    was_final, was_none = "no reference", True
                else:
                    was_final, was_none = was_str, False
                fix = Fix(
                    n=0,
                    group="scripture",
                    point=data["id"],
                    was=was_final,
                    was_none=was_none,
                    now=now_str if now_str else "no reference",
                    now_none=not bool(now_str),
                    now_added=False,
                    note=note,
                    src=entry.src,
                    op=op,
                    source_line=entry.line,
                )
            else:
                was_w, now_w = diff_window(pw, pr)
                group = "greek" if (is_original_language(was_w) or is_original_language(now_w)) else "text"
                fix = Fix(
                    n=0,
                    group=group,
                    point=data["id"],
                    was=was_w,
                    now=now_w,
                    note=note,
                    src=entry.src,
                    op=op,
                    source_line=entry.line,
                )

        elif op == "retitle":
            fix = Fix(
                n=0,
                group="text",
                point=data["id"],
                was=plain(data["was"]).strip(),
                now=plain(data["title"]).strip(),
                note=note,
                src=entry.src,
                op=op,
                source_line=entry.line,
            )

        elif op == "voice":
            if not (isinstance(data.get("note"), str) and data["note"]):
                continue
            opens = " ".join(data["opens"].split()[:3])
            fix = Fix(
                n=0,
                group="text",
                point=data["id"],
                was=f"[{opens} …]",
                now=f"{opens} …",
                note=note,
                src=entry.src,
                op=op,
                source_line=entry.line,
            )

        elif op == "listed":
            fix = Fix(
                n=0,
                group="text",
                point=data["id"],
                was=data.get("was", ""),
                was_none=bool(data.get("was-none", False)),
                now=data["now"],
                now_none=bool(data.get("now-none", False)),
                now_added=False,
                note=note,
                src=entry.src,
                op=op,
                source_line=entry.line,
            )

        elif op == "note":
            fix = Fix(
                n=0,
                group="text",
                point=data["note_id"],
                was="no note",
                was_none=True,
                now=plain(data["markup"]).strip(),
                now_none=False,
                now_added=True,
                note=note,
                src=entry.src,
                op=op,
                source_line=entry.line,
            )

        elif op in ("osis", "not-scripture"):
            is_not = op == "not-scripture"
            was_codes = data.get("was", "").split() if isinstance(data.get("was"), str) else []
            now_codes = [] if is_not else data["osis"].split()
            printed = data.get("printed", "") if isinstance(data.get("printed"), str) else ""
            was_display = printed if printed else format_osis_list(was_codes)
            point = data.get("at") if isinstance(data.get("at"), str) and data["at"] else data["id"]
            fix = Fix(
                n=0,
                group="scripture",
                point=point,
                was=was_display,
                was_none=False,
                now="not Scripture" if is_not else format_osis_list(now_codes),
                now_none=is_not,
                now_added=False,
                note=note,
                src=entry.src,
                op=op,
                source_line=entry.line,
            )

        if fix is None:
            continue

        if "shows" in data and isinstance(data["shows"], list) and len(data["shows"]) == 2:
            fix.was = data["shows"][0]
            fix.now = data["shows"][1]
            fix.was_none = False
            fix.now_none = False

        fix.now_added = bool(data.get("added", False)) or op == "note"

        if "group" in data and isinstance(data["group"], str):
            fix.group = data["group"]

        fix.place = place_map.get(fix.point, place_map.get(data.get("id", ""), fix.point))
        out.append(fix)

    if numbering_fixes:
        for nf in numbering_fixes:
            cloned = Fix(
                n=0,
                group="numbering",
                point=nf.point,
                was=nf.was,
                now=nf.now,
                note=nf.note,
                src=nf.src,
                was_none=nf.was_none,
                now_none=nf.now_none,
                now_added=nf.now_added,
                op=nf.op or "renumber",
                source_line=nf.source_line,
                place=nf.place or place_map.get(nf.point, nf.point),
            )
            out.append(cloned)

    for idx, f in enumerate(out, 1):
        f.n = idx
    return out


# ---------------------------------------------------------------------------
# `andcross-book/1` JSON exporter
# ---------------------------------------------------------------------------


def canonical_json_sha256(obj: Mapping[str, Any]) -> str:
    """Compute SHA-256 over compact, sorted-key UTF-8 JSON (andcross-book/1)."""
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _change_payload(entry: LedgerEntry, fix_num: Optional[int], at_override: Optional[str] = None) -> Dict[str, Any]:
    op = entry.op
    d = entry.data
    note = resolve_op_note(d) or None
    why = d.get("why")
    rule = d.get("rule")
    before: Any = None
    after: Any = None

    if op == "text":
        pw, pr = plain(d["wrong"]), plain(d["right"])
        if pw == pr:
            before, after = d["wrong"], d["right"]
        else:
            before, after = diff_window(pw, pr)
        if "shows" in d:
            before, after = d["shows"][0], d["shows"][1]
    elif op == "listed":
        before = None if d.get("was-none") else d.get("was")
        after = None if d.get("now-none") else d["now"]
    elif op == "osis":
        before = d.get("was") or d.get("printed")
        after = d["osis"]
    elif op == "not-scripture":
        before = d.get("was") or d.get("printed")
        after = None
    elif op == "note":
        before = None
        after = plain(d["markup"]).strip()
    elif op == "retitle":
        before = d["was"]
        after = d["title"]
    elif op == "merge":
        before = list(d["ids"])
        after = d.get("into", d["ids"][0])
    elif op == "retype":
        before = None
        after = {"type": d["block_type"], "level": d.get("level")}
    elif op in ("drop", "drop-div"):
        before = op
        after = None
    elif op == "move":
        before = d["id"]
        after = {"after": d["after"]}
    elif op == "author":
        before = d["was"]
        after = d["author"]
    elif op == "lineate":
        before = d["quote"]
        after = d["lines"]
    elif op == "list":
        before = None
        after = d["items"]
    elif op in ("keep-untagged", "keep-markup", "keep-greek"):
        before = d["printed"]
        after = d["printed"]
    elif op in ("keep-unreferenced", "keep-prose"):
        before = d["quote"]
        after = d["quote"]
    elif op in ("rule", "lift", "front", "promote-div"):
        before = d["id"]
        after = op

    change: Dict[str, Any] = {
        "op": op,
        "n": fix_num,
        "rule": rule,
        "note": note,
        "why": why,
        "before": before,
        "after": after,
    }
    if at_override:
        change["at"] = at_override
    return change


def export_andcross_book(
    volume: str,
    blocks: Sequence[Mapping[str, Any]],
    entries: Sequence[LedgerEntry],
) -> Dict[str, Any]:
    """Export restored records and volume metadata in `andcross-book/1` JSON shape.

    Args:
        volume: Volume slug (e.g. ``"anf01"``).
        blocks: Ordered sequence of source block dicts, each with at least
            ``id`` and ``markup`` (and optional ``type``, ``level``, ``cls``).
        entries: Validated ledger entries from ``load_ledger`` or ``parse_ledger_text``.

    Returns:
        Dict with keys ``contract``, ``volume``, ``records``, ``house_rules``,
        and ``counts``.
    """
    raw_markup: Dict[str, str] = {str(b["id"]): str(b.get("markup", "")) for b in blocks}
    corrected_markup, applied_by_id = apply_text_ops(raw_markup, entries)

    fixes = extract_fixes(entries)
    fix_by_line: Dict[int, Fix] = {f.source_line: f for f in fixes if f.source_line}

    # Index structural/bookkeeping/house/change metadata per block id
    changes_by_id: Dict[str, List[Dict[str, Any]]] = {}
    house_by_id: Dict[str, set[str]] = {}
    omitted_by_id: Dict[str, Dict[str, int]] = {}
    dropped_by_id: Dict[str, Dict[str, Any]] = {}
    retype_by_id: Dict[str, Tuple[str, Optional[int]]] = {}
    class_by_id: Dict[str, Optional[str]] = {}
    front_ids: set[str] = set()
    rule_ids: set[str] = set()
    added_notes: List[Tuple[LedgerEntry, Optional[int]]] = []

    for entry in entries:
        op = entry.op
        d = entry.data
        fix = fix_by_line.get(entry.line)
        fix_num = fix.n if fix else None

        if op == "unresolved":
            continue

        if op in BOOKKEEPING_OPS:
            bid = d["id"]
            bucket = omitted_by_id.setdefault(bid, {})
            bucket[op] = bucket.get(op, 0) + 1
            if op == "class":
                class_by_id[bid] = d.get("class")
            continue

        h_rule = is_house_op(d)
        if h_rule and op == "normalize":   # only the blocks it changed
            for bid, done in applied_by_id.items():
                if any(e is entry for e in done):
                    house_by_id.setdefault(bid, set()).add(h_rule)
            continue
        if h_rule:
            bid = d.get("id")
            if isinstance(bid, str):
                house_by_id.setdefault(bid, set()).add(h_rule)
            continue

        if op == "voice":
            bid = d["id"]
            house_by_id.setdefault(bid, set()).add("reporter-voice")
            if fix is not None:
                changes_by_id.setdefault(bid, []).append(_change_payload(entry, fix_num))
            continue

        if op == "note":
            added_notes.append((entry, fix_num))
            continue

        if op == "merge":
            into = d.get("into", d["ids"][0])
            changes_by_id.setdefault(into, []).append(_change_payload(entry, fix_num))
            continue

        if op in ("osis", "not-scripture"):
            target_id = d.get("at") if isinstance(d.get("at"), str) and d["at"] else d["id"]
            at_override = d["id"] if target_id != d["id"] else None
            changes_by_id.setdefault(target_id, []).append(
                _change_payload(entry, fix_num, at_override=at_override)
            )
            continue

        bid = d["id"]
        if op in ("drop", "drop-div"):
            dropped_by_id[bid] = {
                "op": op,
                "rule": d.get("rule"),
                "why": d.get("why"),
                "at": bid,
            }
        elif op == "retype":
            retype_by_id[bid] = (d["block_type"], d.get("level"))
        elif op == "front":
            front_ids.add(bid)
        elif op == "rule":
            rule_ids.add(bid)

        changes_by_id.setdefault(bid, []).append(_change_payload(entry, fix_num))

    records: List[Dict[str, Any]] = []
    seq = 0
    notes_by_anchor: Dict[str, List[Tuple[LedgerEntry, Optional[int]]]] = {}
    for entry, fix_num in added_notes:
        notes_by_anchor.setdefault(entry.data["id"], []).append((entry, fix_num))

    for blk in blocks:
        seq += 1
        bid = str(blk["id"])
        orig_type = str(blk.get("type", "paragraph"))
        orig_level = blk.get("level")
        orig_cls = blk.get("cls")
        orig_markup = raw_markup[bid]
        orig_text = plain(orig_markup)

        dropped = dropped_by_id.get(bid)
        if dropped is not None:
            corr_markup = ""
            corr_text = ""
            corr_type = orig_type
            corr_level = orig_level
        else:
            corr_markup = corrected_markup[bid]
            corr_text = plain(corr_markup)
            corr_type, corr_level = retype_by_id.get(bid, (orig_type, orig_level))

        corr_cls = class_by_id.get(bid, orig_cls)
        record_house = sorted(house_by_id.get(bid, set()))
        record_changes = changes_by_id.get(bid, [])
        record_omitted = dict(sorted(omitted_by_id.get(bid, {}).items()))

        core_corrected: Dict[str, Any] = {
            "contract": CONTRACT_VERSION,
            "id": f"{volume}:{bid}",
            "volume": volume,
            "source_id": bid,
            "seq": seq,
            "type": corr_type,
            "level": corr_level,
            "cls": corr_cls,
            "front": bid in front_ids,
            "rule": bid in rule_ids,
            "text": corr_text,
            "markup": corr_markup,
            "dropped": dropped,
        }
        h_corrected = canonical_json_sha256(core_corrected)

        full_record: Dict[str, Any] = {
            **core_corrected,
            "original": {
                "from": [bid],
                "type": orig_type,
                "level": orig_level,
                "cls": orig_cls,
                "text": orig_text,
                "markup": orig_markup,
            },
            "changes": record_changes,
            "house_rules": record_house,
            "ops_omitted": record_omitted,
            "h_corrected": h_corrected,
        }
        full_record["h"] = canonical_json_sha256(full_record)
        records.append(full_record)

        # Emit added editorial notes right after their calling block
        for note_entry, fix_num in notes_by_anchor.get(bid, []):
            seq += 1
            nd = note_entry.data
            nid = nd["note_id"]
            n_markup = nd["markup"]
            n_text = plain(n_markup).strip()
            note_core: Dict[str, Any] = {
                "contract": CONTRACT_VERSION,
                "id": f"{volume}:{nid}",
                "volume": volume,
                "source_id": nid,
                "seq": seq,
                "type": "note",
                "level": None,
                "cls": None,
                "front": False,
                "rule": False,
                "text": n_text,
                "markup": n_markup,
                "note": {"n": None, "anchor": f"{volume}:{bid}", "editorial": True},
                "dropped": None,
            }
            nh_corrected = canonical_json_sha256(note_core)
            note_rec: Dict[str, Any] = {
                **note_core,
                "original": None,
                "changes": [_change_payload(note_entry, fix_num)],
                "house_rules": [],
                "ops_omitted": {},
                "h_corrected": nh_corrected,
            }
            note_rec["h"] = canonical_json_sha256(note_rec)
            records.append(note_rec)

    house_summary = aggregate_house_rules(entries)
    house_meta = {
        rid: {
            "count": summary.count,
            "blocks": len(summary.block_ids),
            "description": summary.description,
        }
        for rid, summary in house_summary.items()
    }

    return {
        "contract": CONTRACT_VERSION,
        "volume": volume,
        "records": records,
        "house_rules": house_meta,
        "counts": {
            "records": len(records),
            "changes": sum(len(r["changes"]) for r in records),
            "dropped": sum(1 for r in records if r["dropped"] is not None),
            "house_rule_applications": sum(s.count for s in house_summary.values()),
            "ops_omitted": sum(sum(r["ops_omitted"].values()) for r in records),
        },
    }


# ---------------------------------------------------------------------------
# Reader-facing Markdown Corrections page generator
# ---------------------------------------------------------------------------


def parse_corrections_note(note_markdown: str) -> List[str]:
    """Strip HTML comments from `corrections-note.md` and return paragraphs."""
    cleaned = _HTML_COMMENT_RE.sub("", note_markdown).strip()
    if not cleaned:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", cleaned) if p.strip()]
    return paragraphs


def _md_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _format_cell(text: str, *, is_none: bool = False, is_added: bool = False) -> str:
    escaped = _md_escape(text)
    if is_none:
        return f"*{escaped}*"
    if is_added:
        return f"{escaped} *(added)*"
    return escaped


def render_corrections_markdown(
    title: str,
    entries: Sequence[LedgerEntry],
    *,
    corrections_note: str = "",
    numbering_fixes: Optional[Sequence[Fix]] = None,
    places: Optional[Mapping[str, str]] = None,
) -> str:
    """Render a reader-facing Markdown Corrections page from a ledger and note."""
    fixes = extract_fixes(entries, numbering_fixes=numbering_fixes, places=places)
    house_summary = aggregate_house_rules(entries)
    intro_paragraphs = parse_corrections_note(corrections_note)

    lines: List[str] = [f"# Corrections — {title}", ""]

    if intro_paragraphs:
        for para in intro_paragraphs:
            lines.append(para)
            lines.append("")

    if house_summary:
        lines.append("## House Modernisations")
        lines.append("")
        lines.append("| Rule | Count | Description |")
        lines.append("|---|---:|---|")
        for rid, summary in house_summary.items():
            lines.append(
                f"| `{_md_escape(rid)}` | {summary.count} | {_md_escape(summary.description)} |"
            )
        lines.append("")

    grouped: Dict[str, List[Fix]] = {g: [] for g in VALID_GROUPS}
    for fix in fixes:
        grouped[fix.group].append(fix)

    any_table = False
    for group_key in VALID_GROUPS:
        rows = grouped[group_key]
        if not rows:
            continue
        any_table = True
        lines.append(f"## {GROUP_TITLES[group_key]}")
        lines.append("")
        lines.append("| # | Place | Source | Edition | Note |")
        lines.append("|---:|---|---|---|---|")
        for f in rows:
            was_cell = _format_cell(f.was, is_none=f.was_none)
            now_cell = _format_cell(f.now, is_none=f.now_none, is_added=f.now_added)
            place_cell = _md_escape(f.place or f.point)
            note_cell = _md_escape(f.note)
            lines.append(f"| {f.n} | {place_cell} | {was_cell} | {now_cell} | {note_cell} |")
        lines.append("")

    if not any_table and not house_summary:
        lines.append("*No reader-visible corrections recorded.*")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Validate, apply, export, and render Classic Car Restoration ledgers (*.corrections.jsonl)."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate one or more *.corrections.jsonl files")
    p_val.add_argument("files", nargs="+", type=Path)

    p_app = sub.add_parser("apply", help="Apply exact-match text ops to a JSON blocks file")
    p_app.add_argument("--ledger", required=True, type=Path)
    p_app.add_argument("--blocks", required=True, type=Path, help="JSON mapping {id: markup}")
    p_app.add_argument("--out", type=Path, help="Write updated JSON mapping to path (default stdout)")

    p_exp = sub.add_parser("export", help="Export restored records in andcross-book/1 JSON format")
    p_exp.add_argument("--volume", required=True)
    p_exp.add_argument("--ledger", required=True, type=Path)
    p_exp.add_argument("--blocks", required=True, type=Path, help="JSON list of {id, type, markup} blocks")
    p_exp.add_argument("--out", type=Path, help="Write export JSON to path (default stdout)")

    p_ren = sub.add_parser("render", help="Render reader-facing Markdown Corrections page")
    p_ren.add_argument("--title", required=True)
    p_ren.add_argument("--ledger", required=True, type=Path)
    p_ren.add_argument("--note", type=Path, help="Optional companion corrections-note.md")
    p_ren.add_argument("--out", type=Path, help="Write Markdown to path (default stdout)")

    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.cmd == "validate":
        total = 0
        for p in args.files:
            entries = load_ledger(p)
            total += len(entries)
            house = aggregate_house_rules(entries)
            fixes = extract_fixes(entries)
            print(
                f"[ok] {p}: {len(entries)} ops ({len(fixes)} listed fixes, "
                f"{sum(h.count for h in house.values())} house ops)"
            )
        print(f"[restoration_ledger] Validated {len(args.files)} file(s), {total} ops total.")
        return 0

    if args.cmd == "apply":
        entries = load_ledger(args.ledger)
        blocks = json.loads(args.blocks.read_text(encoding="utf-8"))
        updated, _ = apply_text_ops(blocks, entries)
        payload = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"
        if args.out:
            args.out.write_text(payload, encoding="utf-8")
        else:
            sys.stdout.write(payload)
        return 0

    if args.cmd == "export":
        entries = load_ledger(args.ledger)
        blocks = json.loads(args.blocks.read_text(encoding="utf-8"))
        result = export_andcross_book(args.volume, blocks, entries)
        payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        if args.out:
            args.out.write_text(payload, encoding="utf-8")
        else:
            sys.stdout.write(payload)
        return 0

    if args.cmd == "render":
        entries = load_ledger(args.ledger)
        note_text = args.note.read_text(encoding="utf-8") if args.note and args.note.exists() else ""
        md = render_corrections_markdown(args.title, entries, corrections_note=note_text)
        if args.out:
            args.out.write_text(md, encoding="utf-8")
        else:
            sys.stdout.write(md)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
