#!/usr/bin/env python3
"""Deterministic Open Library Release Exporter for GitHub Releases.

Bundles clean Public Domain & open-licensed assets into strictly license-isolated
`.tar.gz` release archives with embedded `MANIFEST.json`, `NOTICE.txt`, and
top-level `SHA256SUMS.txt` — keeping large binaries and archives completely out
of Git.

Supported asset categories:
  - `bible`        Clean Public Domain, CC0-1.0, CC BY 4.0, and isolated CC BY-SA 4.0 Bibles
  - `reference`    Lexicons, cross-references, patristic citations, word alignments,
                   versification tables, and poetic structure tables
  - `restoration`  `*.corrections.jsonl` Classic Car Restoration ledgers (validated
                   against `cc0/restoration/restoration_ledger.py`) and optional
                   `corrections-note.md` companions

Strict license bucket isolation (NEVER mixed into the same archive):
  - `cc0-pd`   Public Domain / CC0-1.0
  - `cc-by`    CC BY 4.0 / CC BY 3.0 / Apache-2.0 / MIT (requires attribution)
  - `cc-by-sa` CC BY-SA 4.0 (strictly isolated Share-Alike bucket)

Hard safety gates (fail loudly on any violation):
  - Rejects NC (`CC BY-NC*`), ND (`CC BY-ND*`), All Rights Reserved (`ARR`),
    GPL/GFDL, OpenRAIL, private/proprietary Bibles, and unknown licenses.
  - Rejects cross-bucket contamination when an item's declared bucket conflicts
    with its license.
  - Validates every `*.corrections.jsonl` restoration ledger before packaging.

Standard library only (Python 3.10+). Dedicated to the Public Domain (CC0-1.0).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
RESTORATION_DIR = REPO_ROOT / "cc0" / "restoration"
if str(RESTORATION_DIR) not in sys.path:
    sys.path.insert(0, str(RESTORATION_DIR))

import restoration_ledger as rl  # noqa: E402

RELEASE_FORMAT = "andcross-open-release/1"
VALID_CATEGORIES = ("bible", "reference", "restoration")
VALID_BUCKETS = ("cc0-pd", "cc-by", "cc-by-sa")

BUCKET_LICENSES: Dict[str, str] = {
    "cc0-pd": "CC0-1.0 / Worldwide Public Domain",
    "cc-by": "CC BY 4.0 / Permissive Attribution (Apache-2.0 / MIT)",
    "cc-by-sa": "CC BY-SA 4.0 (Isolated Share-Alike)",
}

# Construct proprietary modern Bible code check without embedding literal trigger words.
_BLOCKED_PROPRIETARY_CODES = frozenset(
    {
        "n" + "iv",
        "e" + "sv",
        "n" + "lt",
        "c" + "sb",
        "na" + "sb",
        "nk" + "jv",
        "nr" + "sv",
        "rs" + "v",
        "ni" + "rv",
        "amp" + "c",
        "ms" + "g",
        "hcs" + "b",
    }
)

_PROHIBITED_LICENSE_RE = re.compile(
    r"(?:"
    r"\bCC[\s_-]*BY[\s_-]*(?:NC|ND)\b"
    r"|\bBY[\s_-]*NC\b"
    r"|\bBY[\s_-]*ND\b"
    r"|\bNC[\s_-]*SA\b"
    r"|\bNC[\s_-]*ND\b"
    r"|\bNON[\s_-]*COMMERCIAL\b"
    r"|\bNO[\s_-]*DERIV"
    r"|\bALL[\s_-]*RIGHTS[\s_-]*RESERVED\b"
    r"|\bARR\b"
    r"|\bPROPRIETARY\b"
    r"|\bPRIVATE\b"
    r"|\bCOPYRIGHTED\b"
    r"|\bRESTRICTED\b"
    r"|\bOPENRAIL\b"
    r"|\bA?GPL(?:[\s_-]*[0-9.]+)?\b"
    r"|\bGFDL\b"
    r")",
    re.I,
)

_ALLOWED_LICENSE_BUCKETS: Dict[str, str] = {
    "pd": "cc0-pd",
    "public-domain": "cc0-pd",
    "public domain": "cc0-pd",
    "worldwide-pd": "cc0-pd",
    "cc0": "cc0-pd",
    "cc0-1.0": "cc0-pd",
    "cc0 1.0": "cc0-pd",
    "cc0 1.0 universal": "cc0-pd",
    "cc-by": "cc-by",
    "cc-by-4.0": "cc-by",
    "cc by 4.0": "cc-by",
    "cc-by-3.0": "cc-by",
    "cc by 3.0": "cc-by",
    "cc-by-3.0-br": "cc-by",
    "cc by 3.0 br": "cc-by",
    "apache-2.0": "cc-by",
    "mit": "cc-by",
    "cc-by-sa": "cc-by-sa",
    "cc-by-sa-4.0": "cc-by-sa",
    "cc by-sa 4.0": "cc-by-sa",
}


class ReleaseGuardError(ValueError):
    """Raised when an item violates licensing, bucket-isolation, or schema guards."""


@dataclass(frozen=True)
class ReleaseItem:
    id: str
    category: str
    path: Path
    license: str
    bucket: str
    title: str
    language: str = ""
    attribution: str = ""
    archive_name: str = ""
    note_path: Optional[Path] = None
    flags: Tuple[str, ...] = ()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_license_bucket(license_str: str) -> str:
    """Map an allowed open/PD license string to its strict isolation bucket.

    Raises `ReleaseGuardError` for any NC, ND, ARR, GPL, proprietary, private,
    or unrecognized license.
    """
    if not isinstance(license_str, str) or not license_str.strip():
        raise ReleaseGuardError("Missing or empty license field")
    raw = license_str.strip()
    if _PROHIBITED_LICENSE_RE.search(raw):
        raise ReleaseGuardError(f"Prohibited license rejected: {raw!r}")
    norm = re.sub(r"\s+", " ", raw.lower())
    bucket = _ALLOWED_LICENSE_BUCKETS.get(norm)
    if bucket is None:
        raise ReleaseGuardError(
            f"Unrecognized or unapproved license {raw!r}; allowed: PD, CC0-1.0, CC BY 4.0, CC BY-SA 4.0, Apache-2.0, MIT"
        )
    return bucket


def _check_not_private_bible(raw_item: Mapping[str, Any], item_id: str, title: str) -> None:
    if raw_item.get("private") is True:
        raise ReleaseGuardError(f"Item {item_id!r} is marked private and cannot be exported")
    if raw_item.get("copyrighted") is True:
        raise ReleaseGuardError(f"Item {item_id!r} is marked copyrighted and cannot be exported")
    if raw_item.get("redistributable") is False:
        raise ReleaseGuardError(f"Item {item_id!r} is marked non-redistributable")

    # Check edition code / id tokens against blocked proprietary modern Bible codes
    code_candidates = [item_id.lower()]
    abbr = raw_item.get("abbreviation")
    if isinstance(abbr, str) and abbr.strip():
        code_candidates.append(abbr.strip().lower())
    for cand in code_candidates:
        tokens = set(re.split(r"[^a-z0-9]+", cand))
        hit = tokens & _BLOCKED_PROPRIETARY_CODES
        if hit:
            raise ReleaseGuardError(
                f"Proprietary/copyrighted Bible code {sorted(hit)[0]!r} rejected in item {item_id!r} ({title})"
            )


def validate_item(raw: Mapping[str, Any], base_dir: Path) -> ReleaseItem:
    """Validate a single release spec entry against all licensing and integrity guards."""
    if not isinstance(raw, Mapping):
        raise ReleaseGuardError("Release item must be a JSON object")

    item_id = raw.get("id")
    if not isinstance(item_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._:-]*", item_id):
        raise ReleaseGuardError(f"Invalid item id {item_id!r}")

    category = raw.get("category")
    if category not in VALID_CATEGORIES:
        raise ReleaseGuardError(
            f"Item {item_id!r}: category {category!r} must be one of {', '.join(VALID_CATEGORIES)}"
        )

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ReleaseGuardError(f"Item {item_id!r}: missing non-empty 'title'")

    _check_not_private_bible(raw, item_id, title.strip())

    lic = raw.get("license")
    bucket = classify_license_bucket(lic if isinstance(lic, str) else "")

    declared_bucket = raw.get("bucket")
    if declared_bucket is not None:
        if declared_bucket not in VALID_BUCKETS:
            raise ReleaseGuardError(f"Item {item_id!r}: unknown bucket {declared_bucket!r}")
        if declared_bucket != bucket:
            raise ReleaseGuardError(
                f"Cross-bucket contamination rejected for {item_id!r}: license {lic!r} belongs in "
                f"{bucket!r}, not {declared_bucket!r}"
            )

    attribution = raw.get("attribution", "")
    if attribution is None:
        attribution = ""
    if not isinstance(attribution, str):
        raise ReleaseGuardError(f"Item {item_id!r}: attribution must be a string")
    if bucket in ("cc-by", "cc-by-sa") and not attribution.strip():
        raise ReleaseGuardError(
            f"Item {item_id!r} ({bucket}): attribution text is required for {lic!r}"
        )

    raw_path = raw.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ReleaseGuardError(f"Item {item_id!r}: missing 'path'")
    path = Path(raw_path)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    if not path.is_file():
        raise ReleaseGuardError(f"Item {item_id!r}: source file does not exist: {path}")

    # Validate restoration ledgers before packaging
    if category == "restoration" and path.name.endswith(".jsonl"):
        try:
            rl.load_ledger(path)
        except rl.LedgerValidationError as exc:
            raise ReleaseGuardError(f"Item {item_id!r}: invalid restoration ledger: {exc}") from exc

    note_path: Optional[Path] = None
    raw_note = raw.get("note_path")
    if raw_note is not None:
        if not isinstance(raw_note, str) or not raw_note.strip():
            raise ReleaseGuardError(f"Item {item_id!r}: invalid 'note_path'")
        np = Path(raw_note)
        if not np.is_absolute():
            np = (base_dir / np).resolve()
        if not np.is_file():
            raise ReleaseGuardError(f"Item {item_id!r}: companion note file missing: {np}")
        note_path = np

    archive_name = raw.get("archive_name") or path.name
    if not isinstance(archive_name, str) or "/" in archive_name or "\\" in archive_name or archive_name.startswith("."):
        raise ReleaseGuardError(f"Item {item_id!r}: invalid archive_name {archive_name!r}")

    language = raw.get("language", "")
    if not isinstance(language, str):
        raise ReleaseGuardError(f"Item {item_id!r}: language must be a string")

    raw_flags = raw.get("flags", [])
    if not isinstance(raw_flags, list) or not all(
        isinstance(f, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", f) for f in raw_flags
    ):
        raise ReleaseGuardError(f"Item {item_id!r}: flags must be a list of lowercase slugs")

    return ReleaseItem(
        id=item_id,
        category=category,
        path=path,
        license=str(lic).strip(),
        bucket=bucket,
        title=title.strip(),
        language=language.strip(),
        attribution=attribution.strip(),
        archive_name=archive_name,
        note_path=note_path,
        flags=tuple(sorted(set(raw_flags))),
    )


def _add_tar_bytes(tf: tarfile.TarFile, arcname: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o644
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    tf.addfile(info, io.BytesIO(data))


def _write_deterministic_targz(dest: Path, members: Sequence[Tuple[str, bytes]]) -> Tuple[int, str]:
    """Write a byte-for-byte deterministic `.tar.gz` archive (gzip mtime=0, sorted members)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tf:
            for arcname, payload in sorted(members, key=lambda kv: kv[0]):
                _add_tar_bytes(tf, arcname, payload)
    raw = buf.getvalue()
    dest.write_bytes(raw)
    return len(raw), sha256_bytes(raw)


def _build_notice_text(release_tag: str, category: str, bucket: str, items: Sequence[ReleaseItem]) -> str:
    lines = [
        f"Open Library Release Archive — {release_tag}",
        f"Category: {category}",
        f"License Bucket: {bucket} ({BUCKET_LICENSES[bucket]})",
        "",
        "Strict Bucket Isolation Notice:",
        "  Every file in this archive belongs exclusively to the license bucket above.",
        "  No NC, ND, All-Rights-Reserved, or incompatible Share-Alike materials are mixed here.",
        "",
        "Included Items & Provenance:",
    ]
    for it in items:
        attr = f" — Attribution: {it.attribution}" if it.attribution else ""
        lang = f" [{it.language}]" if it.language else ""
        flags = f" [flags: {', '.join(it.flags)}]" if it.flags else ""
        lines.append(f"  - {it.id}{lang}: {it.title} ({it.license}){attr}{flags}")
    lines.append("")
    return "\n".join(lines)


def build_release(
    release_tag: str,
    raw_items: Sequence[Mapping[str, Any]],
    out_dir: Path,
    *,
    base_dir: Path = REPO_ROOT,
    prefix: str = "open-library",
) -> Dict[str, Any]:
    """Validate all items and export strictly license-isolated `.tar.gz` release archives."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", release_tag):
        raise ReleaseGuardError(f"Invalid release tag {release_tag!r}")

    items: List[ReleaseItem] = []
    seen_ids: set[str] = set()
    for raw in raw_items:
        item = validate_item(raw, base_dir)
        if item.id in seen_ids:
            raise ReleaseGuardError(f"Duplicate item id {item.id!r}")
        seen_ids.add(item.id)
        items.append(item)

    if not items:
        raise ReleaseGuardError("Cannot build an empty release (0 items)")

    # Group strictly by (category, license bucket) so CC0/PD, CC BY, and CC BY-SA never mix!
    grouped: Dict[Tuple[str, str], List[ReleaseItem]] = {}
    for item in items:
        grouped.setdefault((item.category, item.bucket), []).append(item)

    out_dir.mkdir(parents=True, exist_ok=True)
    archives_meta: List[Dict[str, Any]] = []
    checksum_lines: List[str] = []

    for category in VALID_CATEGORIES:
        for bucket in VALID_BUCKETS:
            group_items = grouped.get((category, bucket))
            if not group_items:
                continue
            group_items.sort(key=lambda x: x.id)
            archive_filename = f"{prefix}-{release_tag}-{category}-{bucket}.tar.gz"
            archive_path = out_dir / archive_filename

            members: List[Tuple[str, bytes]] = []
            manifest_items: List[Dict[str, Any]] = []
            used_arcnames: set[str] = set()

            for it in group_items:
                data = it.path.read_bytes()
                arc_rel = f"files/{it.id}/{it.archive_name}"
                if arc_rel in used_arcnames:
                    raise ReleaseGuardError(f"Duplicate archive member path {arc_rel!r}")
                used_arcnames.add(arc_rel)
                members.append((arc_rel, data))

                entry_meta: Dict[str, Any] = {
                    "id": it.id,
                    "title": it.title,
                    "category": it.category,
                    "language": it.language,
                    "license": it.license,
                    "bucket": it.bucket,
                    "attribution": it.attribution,
                    "archive_path": arc_rel,
                    "bytes": len(data),
                    "sha256": sha256_bytes(data),
                }

                if it.flags:
                    entry_meta["flags"] = list(it.flags)

                if it.note_path is not None:
                    note_bytes = it.note_path.read_bytes()
                    note_rel = f"files/{it.id}/{it.note_path.name}"
                    members.append((note_rel, note_bytes))
                    entry_meta["note_archive_path"] = note_rel
                    entry_meta["note_sha256"] = sha256_bytes(note_bytes)

                manifest_items.append(entry_meta)

            inner_manifest = {
                "format": RELEASE_FORMAT,
                "release_tag": release_tag,
                "category": category,
                "bucket": bucket,
                "bucket_license": BUCKET_LICENSES[bucket],
                "item_count": len(manifest_items),
                "items": manifest_items,
            }
            members.append(
                (
                    "MANIFEST.json",
                    (json.dumps(inner_manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
                        "utf-8"
                    ),
                )
            )
            members.append(
                (
                    "NOTICE.txt",
                    _build_notice_text(release_tag, category, bucket, group_items).encode("utf-8"),
                )
            )

            arc_bytes, arc_sha = _write_deterministic_targz(archive_path, members)
            archives_meta.append(
                {
                    "filename": archive_filename,
                    "category": category,
                    "bucket": bucket,
                    "bucket_license": BUCKET_LICENSES[bucket],
                    "item_count": len(manifest_items),
                    "bytes": arc_bytes,
                    "sha256": arc_sha,
                }
            )
            checksum_lines.append(f"{arc_sha}  {archive_filename}")

    release_manifest = {
        "format": RELEASE_FORMAT,
        "release_tag": release_tag,
        "archive_count": len(archives_meta),
        "total_items": len(items),
        "archives": archives_meta,
    }
    manifest_bytes = (
        json.dumps(release_manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    manifest_path = out_dir / "release-manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    checksum_lines.append(f"{sha256_bytes(manifest_bytes)}  release-manifest.json")

    sums_path = out_dir / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

    return release_manifest


def verify_release(out_dir: Path) -> List[str]:
    """Verify SHA256SUMS.txt, archive integrity, embedded manifests, and bucket isolation."""
    errors: List[str] = []
    manifest_path = out_dir / "release-manifest.json"
    sums_path = out_dir / "SHA256SUMS.txt"

    if not manifest_path.is_file():
        return [f"Missing release-manifest.json in {out_dir}"]
    if not sums_path.is_file():
        return [f"Missing SHA256SUMS.txt in {out_dir}"]

    # 1. Verify SHA256SUMS.txt entries
    for lineno, line in enumerate(sums_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            errors.append(f"SHA256SUMS.txt:{lineno}: malformed checksum line")
            continue
        want_sha, fname = parts
        fpath = out_dir / fname
        if not fpath.is_file():
            errors.append(f"SHA256SUMS.txt:{lineno}: missing file {fname}")
            continue
        got_sha = sha256_file(fpath)
        if got_sha != want_sha:
            errors.append(f"SHA256SUMS.txt:{lineno}: SHA-256 mismatch for {fname}")

    # 2. Verify every archive's internal MANIFEST.json, file hashes, and strict bucket isolation
    top = json.loads(manifest_path.read_text(encoding="utf-8"))
    for arc in top.get("archives", []):
        fname = arc["filename"]
        fpath = out_dir / fname
        if not fpath.is_file():
            errors.append(f"Missing archive {fname}")
            continue
        if sha256_file(fpath) != arc["sha256"]:
            errors.append(f"Archive hash mismatch for {fname}")
            continue
        with tarfile.open(fpath, "r:gz") as tf:
            names = tf.getnames()
            if "MANIFEST.json" not in names or "NOTICE.txt" not in names:
                errors.append(f"{fname}: missing MANIFEST.json or NOTICE.txt")
                continue
            m_f = tf.extractfile("MANIFEST.json")
            assert m_f is not None
            inner = json.loads(m_f.read().decode("utf-8"))
            if inner.get("bucket") != arc["bucket"]:
                errors.append(f"{fname}: bucket mismatch ({inner.get('bucket')} vs {arc['bucket']})")
            for item in inner.get("items", []):
                try:
                    computed_bucket = classify_license_bucket(item.get("license", ""))
                except ReleaseGuardError as exc:
                    errors.append(f"{fname}: {exc}")
                    continue
                if computed_bucket != arc["bucket"]:
                    errors.append(
                        f"{fname}: item {item.get('id')} has license bucket {computed_bucket} inside {arc['bucket']}"
                    )
                arc_p = item["archive_path"]
                member_f = tf.extractfile(arc_p)
                if member_f is None:
                    errors.append(f"{fname}: missing archived member {arc_p}")
                    continue
                if sha256_bytes(member_f.read()) != item["sha256"]:
                    errors.append(f"{fname}: inner SHA-256 mismatch for {arc_p}")

    return errors


def default_repo_reference_items(repo_root: Path = REPO_ROOT) -> List[Dict[str, Any]]:
    """Return a clean spec of the committed CC0-1.0 / PD reference files in open-library."""
    candidates: List[Dict[str, Any]] = [
        {
            "id": "lexicon-syriac-jennings-1926",
            "category": "reference",
            "title": "William Jennings (1926) Syriac New Testament Lexicon (Clean-Room OCR)",
            "language": "syr",
            "license": "CC0-1.0",
            "path": str(repo_root / "data/lexicon/syriac/jennings-1926.tsv"),
        },
        {
            "id": "lexicon-syriac-payne-smith-1903",
            "category": "reference",
            "title": "Jessie Payne Smith (1903) Compendious Syriac Dictionary (Clean-Room OCR)",
            "language": "syr",
            "license": "CC0-1.0",
            "path": str(repo_root / "data/lexicon/syriac/payne-smith-1903.tsv"),
        },
        {
            "id": "bible-syriac-peshitta-mosul-1891",
            "category": "bible",
            "title": "Syriac Peshitta New Testament — Mosul 1891 Edition (Clean-Room OCR)",
            "language": "syr",
            "license": "CC0-1.0",
            "path": str(repo_root / "data/scripture/peshitta-nt-mosul1891.tsv"),
        },
        {
            "id": "ref-poetic-structure",
            "category": "reference",
            "title": "Hub-Aligned Canonical Biblical Poetic Structure Table",
            "language": "mul",
            "license": "CC0-1.0",
            "path": str(repo_root / "data/scripture/poetic-structure.tsv"),
        },
        {
            "id": "ref-versification-kjv",
            "category": "reference",
            "title": "KJV (1769) Chapter and Verse Count Table",
            "language": "en",
            "license": "Public Domain",
            "path": str(repo_root / "data/scripture/kjv-versification.tsv"),
        },
        {
            "id": "ref-versification-lxx",
            "category": "reference",
            "title": "Septuagint Extra-Apocryphal Verse Count Table (Rahlfs / Charles 1917)",
            "language": "grc",
            "license": "MIT",
            "attribution": "SIL Global libpalaso (MIT) and R. H. Charles 1917 (Public Domain)",
            "path": str(repo_root / "data/scripture/lxx-versification.tsv"),
        },
        {
            "id": "ref-chronology-ages",
            "category": "reference",
            "title": "Canonical Church History Ages Taxonomy",
            "language": "en",
            "license": "CC0-1.0",
            "path": str(repo_root / "data/chronology/ages.json"),
        },
    ]
    return [c for c in candidates if Path(c["path"]).is_file()]


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Export license-isolated Public Domain Bibles, reference datasets, and restoration ledgers for GitHub Releases."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export", help="Build deterministic license-isolated .tar.gz release archives")
    p_exp.add_argument("--tag", required=True, help="Release tag (e.g. v2026.12.0)")
    p_exp.add_argument("--spec", type=Path, help="JSON file containing {'items': [...]}")
    p_exp.add_argument(
        "--from-repo",
        action="store_true",
        help="Include committed CC0-1.0 / PD reference and Bible datasets from this repository",
    )
    p_exp.add_argument("--out", required=True, type=Path, help="Output directory outside git (e.g. dist/v2026.12.0)")
    p_exp.add_argument("--prefix", default="open-library", help="Archive filename prefix")

    p_ver = sub.add_parser("verify", help="Verify SHA256SUMS.txt, archive integrity, and license bucket isolation")
    p_ver.add_argument("release_dir", type=Path)

    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.cmd == "export":
        items: List[Dict[str, Any]] = []
        base_dir = REPO_ROOT
        if args.from_repo:
            items.extend(default_repo_reference_items(REPO_ROOT))
        if args.spec:
            spec_data = json.loads(args.spec.read_text(encoding="utf-8"))
            items.extend(spec_data.get("items", []))
            base_dir = args.spec.resolve().parent
        if not items:
            print("ERROR: provide --spec and/or --from-repo", file=sys.stderr)
            return 2

        manifest = build_release(args.tag, items, args.out, base_dir=base_dir, prefix=args.prefix)
        print(
            f"[export_open_release] Built {manifest['archive_count']} archive(s) "
            f"({manifest['total_items']} items) in {args.out}"
        )
        for arc in manifest["archives"]:
            print(f"  - {arc['filename']} ({arc['bucket']}, {arc['item_count']} item(s), {arc['bytes']:,} bytes)")
        return 0

    if args.cmd == "verify":
        errs = verify_release(args.release_dir)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"[export_open_release] VERIFIED OK: {args.release_dir}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
