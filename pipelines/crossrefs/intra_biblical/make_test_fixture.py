#!/usr/bin/env python3
"""Cut the small links file the app's tests use (committed, a few KB) from the built one: the
chapters the tests and screenshots read (Matt 2, Hos 11, Heb 1, Ps 2, Jer 7, Deut 28, John 1, Gen 1, Heb 10, Ps 40).

    python3 -I pipelines/crossrefs/intra_biblical/make_test_fixture.py
"""
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402
import sources as S  # noqa: E402

CHAPTERS = ["Matt.2", "Hos.11", "Heb.1", "Ps.2", "Jer.7", "Deut.28", "John.1", "Gen.1", "Heb.10", "Ps.40"]
DEST = HERE.parents[1] / "apps/ios/Packages/AndcrossContent/Tests/AndcrossContentTests/Fixtures/intra-biblical-refs-test.sqlite"


def main():
    src = sqlite3.connect(f"file:{B.OUT / 'intra-biblical-refs.sqlite'}?mode=ro", uri=True)
    if DEST.exists():
        DEST.unlink()
    db = sqlite3.connect(DEST)
    db.executescript(B.SQLITE_SCHEMA)
    db.executemany("INSERT INTO meta VALUES (?, ?)", src.execute("SELECT key, value FROM meta"))
    db.executemany("INSERT INTO books VALUES (?, ?)", src.execute("SELECT id, osis FROM books"))
    for ch in CHAPTERS:
        b, c = ch.split(".")
        lo = S.vk(S.BY_OSIS[b].n, int(c), 0)
        hi = lo + 999
        rows = src.execute("SELECT * FROM links WHERE (from_vk BETWEEN ? AND ?) OR (to_vk BETWEEN ? AND ?)", (lo, hi, lo, hi))
        db.executemany("INSERT OR IGNORE INTO links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()
    db.execute("VACUUM")
    n = db.execute("SELECT count(*), sum(mark) FROM links").fetchone()
    db.close()
    print(f"{DEST.name}: {n[0]} links, {n[1]} marks, {DEST.stat().st_size} bytes")


if __name__ == "__main__":
    main()
