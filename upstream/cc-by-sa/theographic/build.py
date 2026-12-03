"""Build a license-scoped, verse-linked Theographic catalogue from pinned JSON."""

import argparse
import collections
import gzip
import hashlib
import json
import re
import sqlite3
import urllib.request
from pathlib import Path

SOURCE = Path(__file__).with_name("sources.json")
TYPES = {"people": ("person", "displayTitle"), "places": ("place", "displayTitle"),
         "events": ("event", "title"), "peopleGroups": ("group", "groupName"),
         "easton": ("dictionary", "termLabel")}
LINKS = {
    "people": {"father": "people", "mother": "people", "children": "people", "siblings": "people",
               "partners": "people", "memberOf": "peopleGroups", "birthPlace": "places",
               "deathPlace": "places", "eastons": "easton"},
    "places": {"partOf": "places", "canonicalPlace": "places", "eastons": "easton"},
    "events": {"participants": "people", "locations": "places", "groups": "peopleGroups", "partOf": "events"},
    "peopleGroups": {"members": "people", "partOf": "peopleGroups"},
}
VERSE_LINKS = {"people": "people", "places": "places", "event": "events", "peopleGroups": "peopleGroups"}
VERSE = re.compile(r"[1-3]?[A-Za-z]+\.[1-9][0-9]*\.[1-9][0-9]*")
ATTRIBUTION = (
    "Theographic Bible Metadata by Robert Rouse and contributors (CC BY-SA 4.0), adapted by andcross. "
    "Proper-name and passage research credits STEPBible TIPNR (CC BY 4.0); relationship research references "
    "Marshall Genealogy and Complete Bible Genealogy. Coordinates are OpenBible.info Bible Geocoding (CC BY 4.0). "
    "Dictionary entries are M. G. Easton (1897), CCEL transcription."
)


def source_rows(cache, fetch=False):
    manifest = json.loads(SOURCE.read_text())
    files = {}
    for filename, expected in manifest["files"].items():
        path = cache / filename
        if fetch and not path.exists():
            url = (
                "https://raw.githubusercontent.com/robertrouse/theographic-bible-metadata/"
                f"{manifest['revision']}/json/{filename}"
            )
            with urllib.request.urlopen(url, timeout=45) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"{filename}: unexpected download checksum")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"{filename}: source checksum mismatch")
        files[path.stem] = {row["id"]: row["fields"] for row in json.loads(raw)}
    return manifest, files


def project(files):
    nodes, ids, edges = [], {}, set()
    for table, (kind, title) in TYPES.items():
        for upstream, fields in files[table].items():
            ident = f"theographic:{kind}:{upstream}"
            ids[(table, upstream)] = ident
            row = {"record": "entity", "id": ident, "kind": kind, "title": fields[title]}
            for key in ("slug", "gender", "featureType", "ambiguous"):
                if key in fields:
                    row[key] = fields[key]
            if kind == "place" and "openBibleLat" in fields and "openBibleLong" in fields:
                lat, lon = float(fields["openBibleLat"]), float(fields["openBibleLong"])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    row["coordinates"] = {"latitude": lat, "longitude": lon, "source": "openbible"}
            if kind == "dictionary" and fields.get("dictText"):
                row["markdown"] = fields["dictText"]
            nodes.append(row)

    dangling = collections.Counter()
    for table, fields_map in LINKS.items():
        for upstream, fields in files[table].items():
            for field, target_table in fields_map.items():
                for target in fields.get(field, []):
                    key = (target_table, target)
                    if key in ids:
                        edges.add((ids[(table, upstream)], field, ids[key]))
                    else:
                        dangling[f"{table}.{field}"] += 1

    mentions = set()
    seen_refs = set()
    for fields in files["verses"].values():
        ref = fields["osisRef"]
        if VERSE.fullmatch(ref) is None or ref in seen_refs:
            raise ValueError(f"Invalid or duplicate upstream verse locator: {ref}")
        seen_refs.add(ref)
        for field, table in VERSE_LINKS.items():
            for upstream in fields.get(field, []):
                key = (table, upstream)
                if key in ids:
                    mentions.add((ref, ids[key]))
                else:
                    dangling[f"verses.{field}"] += 1
    return nodes, sorted(edges), sorted(mentions), dict(sorted(dangling.items()))


def build(cache, out, fetch=False):
    manifest, files = source_rows(cache, fetch)
    nodes, edges, mentions, dangling = project(files)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "theographic.sqlite"
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with sqlite3.connect(tmp) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
            CREATE TABLE entity (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, data TEXT NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE relationship (
                source TEXT NOT NULL REFERENCES entity(id), relation TEXT NOT NULL,
                target TEXT NOT NULL REFERENCES entity(id),
                PRIMARY KEY (source, relation, target)
            ) WITHOUT ROWID;
            CREATE INDEX relationship_target ON relationship(target, relation);
            CREATE TABLE verse_entity (
                osis TEXT NOT NULL, entity_id TEXT NOT NULL REFERENCES entity(id),
                PRIMARY KEY (osis, entity_id)
            ) WITHOUT ROWID;
            CREATE INDEX verse_entity_reverse ON verse_entity(entity_id, osis);
        """)
        db.executemany("INSERT INTO entity VALUES (?,?,?,?)", (
            (r["id"], r["kind"], r["title"], json.dumps(r, ensure_ascii=False)) for r in sorted(nodes, key=lambda r: r["id"])
        ))
        db.executemany("INSERT INTO relationship VALUES (?,?,?)", edges)
        db.executemany("INSERT INTO verse_entity VALUES (?,?)", mentions)
        metadata = {"format": "andcross-theographic/1", "revision": manifest["revision"],
                    "license": manifest["license"], "attribution": ATTRIBUTION}
        db.executemany("INSERT INTO meta VALUES (?,?)", sorted(metadata.items()))
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Theographic SQLite verification failed")
    tmp.replace(target)
    with target.open("rb") as raw:
        digest = hashlib.file_digest(raw, "sha256").hexdigest()
    point = {"record": "theographic_graph", **metadata, "sqlite_sha256": digest,
             "entities": dict(collections.Counter(r["kind"] for r in nodes)),
             "relationships": len(edges), "verse_links": len(mentions), "excluded_dangling_links": dangling}
    points = out / "theographic.points.jsonl.gz"
    with points.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
        gz.write((json.dumps({"id": "catalog:theographic", "payload": point}, ensure_ascii=False) + "\n").encode())
    print(json.dumps(point, ensure_ascii=False, indent=2))
    return target, point


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    build(args.sources, args.out, args.fetch)
