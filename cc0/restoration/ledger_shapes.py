#!/usr/bin/env python3
"""Hold every correction ledger in the repository to the shape ledgers.json lists it with.

    python3 cc0/restoration/ledger_shapes.py

`standard` is SCHEMA.md, checked by restoration_ledger.py. Those in CLOSED name a place in another way; their fields are in
ledgers.json. `blood/gate` makes the same checks in the same words. Standard library only. CC0-1.0.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
import restoration_ledger as rl  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
INDEX = "cc0/restoration/ledgers.json"
SKIPPED = {".git", "__pycache__", ".data", ".venv", "venv", "dist", "build", ".blood"}
# The only ledgers that may have a shape of their own. A new ledger is standard.
CLOSED = {
    "cc0/editions/ccel-pd/corrections.jsonl": "work-blocks",
    "cc0/editions/restore-classics/corrections.jsonl": "work-blocks",
    "cc0/pipelines/hymns/corrections/olney-1779.corrections.jsonl": "hymn-titles",
    "cc0/scripture/syriac-peshitta/peshitta-ot-mosul.corrections.jsonl": "verses",
    "data/lexicon/syriac/jennings-1926.corrections.jsonl": "table-rows",
    "data/ocr/december-2026/odes-solomon-harris-1911.corrections.jsonl": "scan-words",
}


def _whole(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


KINDS: Dict[str, Callable[[Any], bool]] = {
    "text": lambda v: isinstance(v, str),
    "words": lambda v: isinstance(v, str) and v != "",
    "whole": _whole,
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "flag": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "texts": lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
    "wholes": lambda v: isinstance(v, list) and all(_whole(x) for x in v),
    "box": lambda v: isinstance(v, list) and len(v) == 4 and all(_whole(x) for x in v),
}


def line_problem(op: Any, shape: Mapping[str, Any]) -> str:
    """What is wrong with one line of a ledger of this shape, or ''."""
    if not isinstance(op, dict):
        return "operation must be a JSON object"
    name = op.get("op")
    fields = shape["ops"].get(name) if isinstance(name, str) else None
    if fields is None:
        return f"unknown op {name!r}"
    for k, kind in fields["required"].items():
        if k not in op:
            return f"op {name!r}: missing field {k!r}"
        if not KINDS[kind](op[k]):
            return f"op {name!r}: field {k!r} must be {kind}"
    for k, v in op.items():
        if k == "op" or k in fields["required"]:
            continue
        if k not in fields["optional"]:
            return f"op {name!r}: unknown field {k!r}"
        if not KINDS[fields["optional"][k]](v):
            return f"op {name!r}: field {k!r} must be {fields['optional'][k]}"
    return ""


def ledger_problem(path: Path, shape: str, shapes: Mapping[str, Any]) -> str:
    """The first thing wrong with a ledger, or ''."""
    text = path.read_text(encoding="utf-8")
    if shape == "standard":
        try:
            rl.parse_ledger_text(text, source_file=path.name)
        except rl.LedgerValidationError as exc:
            return str(exc)
        return ""
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        try:
            op = json.loads(line)
        except ValueError:
            return f"{path.name}:{n}: invalid JSON"
        problem = line_problem(op, shapes[shape])
        if problem:
            return f"{path.name}:{n}: {problem}"
    return ""


def find(root: Path) -> List[str]:
    out: List[str] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIPPED]
        out += [os.path.relpath(os.path.join(folder, f), root).replace(os.sep, "/") for f in files if f == "corrections.jsonl" or f.endswith(".corrections.jsonl")]
    return sorted(out)


def check(root: Path = ROOT) -> List[str]:
    """Everything wrong with the ledgers under `root` and their index."""
    index = json.loads((root / INDEX).read_text(encoding="utf-8"))
    listed, shapes = index["ledgers"], index["shapes"]
    there = find(root)
    out = [f"{INDEX}: {p} isn't listed; a new ledger is standard" for p in there if p not in listed]
    for p, shape in sorted(listed.items()):
        want = CLOSED.get(p, "standard")
        if p not in there:
            out.append(f"{INDEX}: {p} is listed and isn't there")
        elif shape != want:
            out.append(f"{INDEX}: {p} is listed as {shape} and must be {want}")
        elif shape != "standard" and shape not in shapes:
            out.append(f"{INDEX}: no shape {shape}")
        else:
            problem = ledger_problem(root / p, shape, shapes)
            if problem:
                out.append(f"{p}: {problem}")
    return out


def main() -> int:
    problems = check()
    for p in problems:
        print(p, file=sys.stderr)
    if not problems:
        print(f"ledgers: ok ({len(find(ROOT))})")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
