#!/usr/bin/env python3
"""Writes table.blood from the Unicode data in this Python: python3 -I blood/nfc/make_table.py. Run it again for a newer Unicode."""
import os
import unicodedata as u

ALL = [c for c in range(0x110000) if not 0xAC00 <= c <= 0xD7A3]   # Hangul syllables are worked out, not listed


def rows(name, about, items):
    out = [f"/// {about}", f"pub const {name}: [u32; {len(items) * 3}] = ["]
    for i in range(0, len(items), 6):
        out.append("    " + ", ".join(", ".join(f"0x{x:X}" for x in t) for t in items[i:i + 6]))
    return out + ["]", ""]


def flat(name, about, items):
    out = [f"/// {about}", f"pub const {name}: [u32; {len(items)}] = ["]
    for i in range(0, len(items), 16):
        out.append("    " + ", ".join(f"0x{x:X}" for x in items[i:i + 16]))
    return out + ["]", ""]


def main():
    apart, joined, classes, compat_idx, compat_parts = [], [], [], [], []
    for c in ALL:
        d = u.decomposition(chr(c))
        if d and d[0] != "<":
            a, b = ([int(x, 16) for x in d.split()] + [0])[:2]
            apart.append((c, a, b))
            if b and u.normalize("NFC", chr(c)) == chr(c):
                joined.append((a, b, c))
        elif d and d[0] == "<":
            parts = [int(x, 16) for x in d.split()[1:]]
            compat_idx.append((c, len(compat_parts), len(parts)))
            compat_parts.extend(parts)
        k = u.combining(chr(c))
        if k and classes and classes[-1][1] == c - 1 and classes[-1][2] == k:
            classes[-1] = (classes[-1][0], c, k)
        elif k:
            classes.append((c, c, k))
    text = [f"/// Unicode {u.unidata_version}, by make_table.py. Don't edit it by hand. Unicode data: © 1991-2026 Unicode, Inc., under UNICODE-LICENSE.txt.", "namespace nfc.table", "",
            f'pub const VERSION: str = "{u.unidata_version}"', ""]
    text += rows("APART", "Each character that comes apart, and its one or two parts.", apart)
    text += rows("JOINED", "Each pair that joins, and what it makes, in order of the pair.", sorted(joined))
    text += rows("CLASSES", "The first and last of each run of marks, and their combining class.", classes)
    text += rows("COMPAT_IDX", "Compatibility decompositions: (scalar, offset in COMPAT_PARTS, length).", compat_idx)
    text += flat("COMPAT_PARTS", "Flattened compatibility decomposition target scalars.", compat_parts)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "table.blood"), "w", encoding="utf-8") as f:
        f.write("\n".join(text))


if __name__ == "__main__":
    main()
