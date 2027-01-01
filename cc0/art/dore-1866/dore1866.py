# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow==10.4.0", "numpy==2.5.5", "opencv-python-headless==5.1.0.95"]
# ///
"""Gustave Doré's 1866 Bible plates: from the pinned public-domain scans to andcross's straightened, cropped versions,
their thumbnails, and the release archives.

Everything is driven by two files beside this script:

  plates.json   one row per plate: the 1866 caption, the verses, the pinned source scan (URL, sha256, bytes), the
                geometry (rectify.py: quarter turn, the border's corners, the rectangle, the mesh for bowed pages, the
                crop pad, the levels, and a hand `override` that wins over every measured value), the acceptance
                results, the colour step's reference, and the sha256 of every published file
  recipe.json   the fixed settings: the detector's parameters, the owner's acceptance bars, the encoders, and the colour
                step's pins

Commands (Python 3.10+, Pillow, NumPy and OpenCV at the versions above; nothing is read from the network except
`fetch`):

  fetch    download every pinned scan into --cache (by sha256) and check it; a mismatch stops
  process  measure each plate's border (rectify.py: four lines, refinement, a mesh for bowed pages), cut inside it
           (crop rule A), check the owner's acceptance bars, and write processed/<id>.png (8-bit grayscale PNG) or,
           when a bar fails, processed-failed/<id>.png, plus geometry/<id>.json; `--shard K/N` runs in parallel
  merge    fold geometry/<id>.json into plates.json
  render   reproduce processed/<id>.png from the stored parameters alone (Pillow only)
  trim     the last cut (edges.py): measure both versions of each plate in --src, record `trim`, and write them cropped
           to --out; the colour is made before this step, on `render --untrimmed`'s plates
  thumbs   write thumbnails/<id>.jpg (and <id>-colour.jpg once colourized/<id>.png exists), 512 px wide
  sheet    a contact sheet of every processed plate (for review; never published)
  pack     the release archives, one per variant (originals, processed, colourized, thumbnails), each a deterministic
           .tar.gz with MANIFEST.json and NOTICE.txt; writes each file's sha256 into plates.json and the archives'
           into release.json, plus SHA256SUMS.txt
  verify   check a packed directory against SHA256SUMS.txt, release.json and plates.json

  python3 dore1866.py fetch --cache .data/cache
  python3 dore1866.py process --cache .data/cache --out .data/out
  python3 dore1866.py merge --out .data/out
  python3 colour.py --out .data/out ...            (the colour step, see colour.py)
  python3 dore1866.py trim --src .data/out --out .data/trimmed
  python3 dore1866.py thumbs --out .data/trimmed
  python3 dore1866.py pack --cache .data/cache --out .data/trimmed --dist dist/dore-1866-v3 --tag dore-1866-v3
  python3 dore1866.py verify dist/dore-1866-v3

The same inputs give the same bytes: fixed encoder settings, no metadata or timestamps, sorted archives with mtime 0.
Downloads are data: nothing in them is executed, and archive members are plain files only.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # rectify.py beside this file
PLATES = HERE / "plates.json"
RECIPE = HERE / "recipe.json"
RELEASE = HERE / "release.json"
UA = "andcross-open-library/1.0 (public-domain art pinning)"
VARIANTS = ("originals", "processed", "colourized", "thumbnails")
MAX_PART_BYTES = 1_900_000_000  # input bytes per archive part, under GitHub's 2 GiB release-asset limit
LICENSE_NOTE = (
    "The plates: Gustave Doré (1832-1883), La Sainte Bible selon la Vulgate (Tours: Alfred Mame et fils, 1866). The "
    "engravings and faithful photographic reproductions of them are in the public domain. andcross's edits (the "
    "straightening, cropping, tone levels, colourization and thumbnails) are dedicated to the public domain under CC0 "
    "1.0 Universal (https://creativecommons.org/publicdomain/zero/1.0/).")


# ------------------------------------------------------------------------------------------------ files and hashing

def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(p: Path) -> Any:
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def dump_json(p: Path, obj: Any) -> None:
    data = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    tmp = p.with_name(p.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, p)


def write_atomic(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, p)


def http_get(url: str, tries: int = 6) -> bytes:
    last: Optional[Exception] = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read()
        except Exception as e:  # network or rate limit: back off and retry
            last = e
            time.sleep(min(60, 5 * (i + 1)))
    raise SystemExit("%s: %s" % (url, last))


class Cache:
    """Pinned scans by sha256: each downloaded once and checked."""

    def __init__(self, root: Path):
        self.root = root

    def path(self, src: Dict[str, Any]) -> Path:
        return self.root / src["sha256"]

    def get(self, pid: str, src: Dict[str, Any]) -> bytes:
        p = self.path(src)
        if p.exists():
            data = p.read_bytes()
            if sha256_bytes(data) == src["sha256"]:
                return data
        data = http_get(src["url"])
        got = sha256_bytes(data)
        if got != src["sha256"] or len(data) != src["bytes"]:
            raise SystemExit("%s %s: %d bytes sha256 %s, pinned %d %s" % (pid, src["url"], len(data), got, src["bytes"], src["sha256"]))
        write_atomic(p, data)
        return data


def plates() -> List[Dict[str, Any]]:
    return load_json(PLATES)["plates"]


def select(rows: List[Dict[str, Any]], only: Optional[str]) -> List[Dict[str, Any]]:
    if not only:
        return rows
    want = set(only.split(","))
    return [r for r in rows if r["id"] in want]


# ------------------------------------------------------------------------------------------------ image steps

def open_scan(data: bytes, quarter_turns: int):
    """The scan as 8-bit grayscale, turned by the plate's quarter turn (counter-clockwise degrees: 0, 90, 180, 270)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    im = im.convert("L")
    if quarter_turns:
        im = im.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
                           270: Image.Transpose.ROTATE_270}[quarter_turns])
    return im


def level_lut(black: int, white: int, gamma: float) -> List[int]:
    lut = []
    for i in range(256):
        x = (i - black) / float(white - black)
        x = 0.0 if x < 0 else 1.0 if x > 1 else x
        if gamma != 1.0:
            x = x ** (1.0 / gamma)
        lut.append(int(x * 255 + 0.5))
    return lut


def jpeg_bytes(im, quality: int, subsampling: int) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, progressive=True, optimize=True, subsampling=subsampling)
    return buf.getvalue()


def bars() -> Dict[str, Any]:
    return load_json(RECIPE)["acceptance"]


def cmd_fetch(a: argparse.Namespace) -> int:
    cache = Cache(Path(a.cache))
    for row in select(plates(), a.only):
        cache.get(row["id"], row["source"])
    print("ok")
    return 0


def cmd_process(a: argparse.Namespace) -> int:
    """Measure each plate (rectify.measure) and write what ships: <out>/processed/<id>.png when it passes the bars,
    <out>/processed-failed/<id>.png when it does not; its new geometry goes to <out>/geometry/<id>.json (merged into
    plates.json by `merge`, so several shards can run at once)."""
    import rectify
    b = bars()
    cache = Cache(Path(a.cache))
    out = Path(a.out)
    rows = select(plates(), a.only)
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        rows = [r for i, r in enumerate(rows) if i % n == k]
    for row in rows:
        pid = row["id"]
        gfile = out / "geometry" / ("%s.json" % pid)
        if a.skip_done and gfile.exists():
            continue
        t = time.time()
        geo = row["geometry"]
        if geo.get("method") == "locked":
            continue
        scan = open_scan(cache.get(pid, row["source"]), int(geo.get("rotate90", 0)))
        g = rectify.measure(scan, geo, b)
        shipped = rectify.apply(scan, g)
        buf = io.BytesIO()
        shipped.save(buf, "PNG", compress_level=9)
        good, bad = out / "processed" / ("%s.png" % pid), out / "processed-failed" / ("%s.png" % pid)
        write_atomic(good if g["checks"]["pass"] else bad, buf.getvalue())
        (bad if g["checks"]["pass"] else good).unlink(missing_ok=True)
        write_atomic(gfile, (json.dumps(g, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        e = g["checks"]["edges"]
        print("%s %s%s %dx%d %s %.0fs  max|deg| %s  max gap %s" % (
            pid, g["method"], "+mesh" if g.get("mesh") else "", shipped.width, shipped.height,
            "pass" if g["checks"]["pass"] else "FAIL " + ",".join(g["checks"]["fail"]), time.time() - t,
            max((abs(v["angle_deg"]) for v in e.values() if v), default=None),
            max((v["gap_end_to_end_px"] for v in e.values() if v), default=None)), flush=True)
    return 0


def cmd_merge(a: argparse.Namespace) -> int:
    doc = load_json(PLATES)
    out = Path(a.out)
    n = 0
    cache = Cache(Path(a.cache))
    for row in doc["plates"]:
        f = out / "geometry" / ("%s.json" % row["id"])
        if f.exists():
            signed = row["geometry"].get("signed_edges")
            row["geometry"] = load_json(f)  # measured again: `trim` is for the old cut, so it goes
            if signed:
                row["geometry"]["signed_edges"] = signed
            n += 1
            c = row["geometry"].get("checks", {})
            if "paper" not in c:  # the scan's paper level, for the colour plate's residue check
                import numpy as np
                import rectify
                scan = open_scan(cache.get(row["id"], row["source"]), int(row["geometry"].get("rotate90", 0)))
                c["paper"] = rectify.paper_level(np.asarray(scan)[::4, ::4])
    dump_json(PLATES, doc)
    failed = [r["id"] for r in doc["plates"] if not r["geometry"].get("checks", {}).get("pass")]
    print("merged %d; %d not passing: %s" % (n, len(failed), " ".join(failed)))
    return 0


def cmd_render(a: argparse.Namespace) -> int:
    """Reproduce the processed plates from the stored parameters alone (Pillow only), and compare with --check DIR."""
    import rectify
    cache = Cache(Path(a.cache))
    out = Path(a.out) / "processed"
    bad = 0
    for row in select(plates(), a.only):
        g = row["geometry"]
        if not g.get("checks", {}).get("pass"):
            continue
        scan = open_scan(cache.get(row["id"], row["source"]), int(g.get("rotate90", 0)))
        im = rectify.apply(scan, {**g, "trim": None} if a.untrimmed else g)
        buf = io.BytesIO()
        im.save(buf, "PNG", compress_level=9)
        data = buf.getvalue()
        want = (row["colour"].get("made_from_sha256") if a.untrimmed else
                row.get("files", {}).get("processed", {}).get("sha256"))
        if want and sha256_bytes(data) != want:
            bad += 1
            print("%s: differs from the published sha256" % row["id"])
        write_atomic(out / ("%s.png" % row["id"]), data)
    print("ok" if not bad else "%d differ" % bad)
    return 1 if bad else 0


def trim_one(job: Tuple[Dict[str, Any], str, str]) -> Tuple[str, Dict[str, Any], Dict[str, Any], List[str]]:
    """One plate's last cut: its geometry and colour records, and what is wrong with it."""
    import cv2
    import edges
    import rectify
    from PIL import Image
    row, src, out = job
    pid, g, c, bad = row["id"], dict(row["geometry"]), dict(row["colour"]), []
    grey = Path(src) / "processed" / ("%s.png" % pid)
    tint = Path(src) / "colourized" / ("%s.png" % pid)
    made_from = c.get("made_from_sha256") or c.get("processed_sha256")
    if tint.exists() and made_from != sha256_file(grey):
        raise SystemExit("%s: --src holds no untrimmed plate (see `render --untrimmed`)" % pid)
    im = Image.open(grey)
    bgr = cv2.imread(str(tint), cv2.IMREAD_COLOR) if tint.exists() else None
    both = [im] + ([Image.fromarray(bgr[:, :, ::-1].copy(), "RGB")] if bgr is not None else [])
    paper = g["checks"]["paper"]

    def fails(trim: List[int]) -> List[str]:
        return [side for x in both for side, e in rectify.edge_residue(rectify.trimmed(x, trim), paper)["edges"].items()
                if not e["pass"]]

    g["trim"] = edges.plan(both, g.get("signed_edges", ()), fails)
    cut = [rectify.trimmed(x, g["trim"]) for x in both]
    g["size"] = list(cut[0].size)
    g["aspect"] = round(cut[0].width / float(cut[0].height), 4)
    g["checks"] = {**g["checks"], "residue": rectify.edge_residue(cut[0], paper)}
    if not g["checks"]["residue"]["pass"]:
        bad.append("%s: edge residue in black and white" % pid)
    buf = io.BytesIO()
    cut[0].save(buf, "PNG", compress_level=9)
    write_atomic(Path(out) / "processed" / ("%s.png" % pid), buf.getvalue())
    if bgr is not None:
        l, t, r, b = g["trim"]
        o = bgr[t:bgr.shape[0] - b, l:bgr.shape[1] - r].copy()
        write_atomic(Path(out) / "colourized" / ("%s.png" % pid),
                     cv2.imencode(".png", o, [cv2.IMWRITE_PNG_COMPRESSION, 9])[1].tobytes())
        res = rectify.edge_residue(cut[1], paper)
        c.update({"made_from_sha256": made_from, "processed_sha256": sha256_bytes(buf.getvalue()),
                  "pixels_sha256": sha256_bytes(o.tobytes()), "checks": {"residue": res, "pass": res["pass"]}})
        if not res["pass"]:
            bad.append("%s: edge residue in colour" % pid)
    return pid, g, c, bad


def cmd_trim(a: argparse.Namespace) -> int:
    from concurrent.futures import ProcessPoolExecutor
    if Path(a.src).resolve() == Path(a.out).resolve():
        raise SystemExit("--out must not be --src: the untrimmed plates are needed again")
    doc = load_json(PLATES)
    rows = {r["id"]: r for r in select(doc["plates"], a.only) if r["geometry"].get("checks", {}).get("pass")}
    bad: List[str] = []
    with ProcessPoolExecutor(int(a.jobs)) as ex:
        for pid, g, c, b in ex.map(trim_one, [(r, a.src, a.out) for r in rows.values()]):
            rows[pid]["geometry"], rows[pid]["colour"] = g, c
            bad += b
            print(pid, *g["trim"], flush=True)
    dump_json(PLATES, doc)
    print("\n".join(bad) if bad else "ok")
    return 1 if bad else 0


def cmd_thumbs(a: argparse.Namespace) -> int:
    from PIL import Image
    enc = load_json(RECIPE)["encode"]["thumbnails"]
    out = Path(a.out)
    for row in select(plates(), a.only):
        for kind, src, suffix in (("bw", out / "processed", ""), ("colour", out / "colourized", "-colour")):
            f = src / ("%s.png" % row["id"])
            if not f.exists():
                continue  # not cut (it failed a bar), or no colour that passed
            im = Image.open(f)
            im.load()
            im = im.convert("RGB" if kind == "colour" else "L")
            w = int(enc["width"])
            h = max(1, int(round(im.height * w / float(im.width))))
            im = im.resize((w, h), Image.Resampling.LANCZOS)
            write_atomic(out / "thumbnails" / ("%s%s.jpg" % (row["id"], suffix)),
                         jpeg_bytes(im, int(enc["quality"]), 2 if kind == "colour" else 0))
    print("ok")
    return 0


def cmd_sheet(a: argparse.Namespace) -> int:
    """Before/after contact sheets for review (never published): per plate the quarter-turned scan and the plate as
    cut (colour beside it when made), flagged plates first, then by the largest border angle measured before
    correction. Pages of --per plates, written as <file>-NN.jpg."""
    from PIL import Image, ImageDraw, ImageFont
    out = Path(a.out)
    cache = Cache(Path(a.cache))
    rows = [r for r in select(plates(), a.only) if r["geometry"].get("checks")]

    def skew(r):
        b = r["geometry"]["checks"].get("angles_before") or {}
        return max((abs(v) for v in b.values() if v is not None), default=0.0)

    rows.sort(key=lambda r: (r["geometry"]["checks"]["pass"], -skew(r)))
    cell, cols, per = int(a.cell), int(a.cols), int(a.per)
    font = ImageFont.load_default(size=14)
    pages = [rows[i:i + per] for i in range(0, len(rows), per)]
    for n, page in enumerate(pages, 1):
        rws = (len(page) + cols - 1) // cols
        cw, ch = cell * 3 + 20, cell + 64
        sheet = Image.new("RGB", (cols * cw, rws * ch + 30), "white")
        d = ImageDraw.Draw(sheet)
        d.text((8, 6), "Doré 1866, before / after (crop A) / colour; flagged first, then by skew before. Page %d of %d"
               % (n, len(pages)), fill="black", font=font)
        for i, r in enumerate(page):
            x0, y0 = (i % cols) * cw + 6, (i // cols) * ch + 30
            g = r["geometry"]
            ims = [open_scan(cache.get(r["id"], r["source"]), int(g.get("rotate90", 0)))]
            for folder in (("processed", "processed-failed"), ("colourized",)):
                f = next((out / fd / ("%s.png" % r["id"]) for fd in folder if (out / fd / ("%s.png" % r["id"])).exists()), None)
                ims.append(Image.open(f) if f else None)
            for j, im in enumerate(ims):
                if im is None:
                    continue
                im = im.convert("RGB")
                im.thumbnail((cell, cell))
                sheet.paste(im, (x0 + j * (cell + 4), y0))
            c = g["checks"]
            e = c["edges"]
            worst = max((abs(v["angle_deg"]) for v in e.values() if v), default=float("nan"))
            gap = max((v["gap_end_to_end_px"] for v in e.values() if v), default=float("nan"))
            col = "black" if c["pass"] else "red"
            d.text((x0, y0 + cell + 2), "%s  before %.2f°  after %.3f°  gap %.2f px  %s%s" % (
                r["id"], skew(r), worst, gap, g["method"], "+mesh" if g.get("mesh") else ""), fill=col, font=font)
            d.text((x0, y0 + cell + 20), "PASS" if c["pass"] else "FLAGGED: " + " ".join(c["fail"]), fill=col, font=font)
        f = "%s-%02d.jpg" % (a.file, n)
        sheet.save(f, quality=82)
        print(f, flush=True)
    return 0


def _tar_member(tf: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    tf.addfile(info, io.BytesIO(data))


def write_targz(dest: Path, members: Sequence[Tuple[str, Path]], extra: Sequence[Tuple[str, bytes]]) -> None:
    """A deterministic .tar.gz: members sorted, mtime 0, owner 0, no gzip name or time."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with open(tmp, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
                for name, data in sorted(extra):
                    _tar_member(tf, name, data)
                for name, path in sorted(members):
                    _tar_member(tf, name, path.read_bytes())
    os.replace(tmp, dest)


def scan_ext(src: Dict[str, Any]) -> str:
    u = src["url"].lower()
    for ext in (".jpg", ".jpeg", ".jp2", ".png", ".tif", ".tiff"):
        if u.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    raise SystemExit("unknown scan type: %s" % src["url"])


def cmd_pack(a: argparse.Namespace) -> int:
    doc = load_json(PLATES)
    cache = Cache(Path(a.cache))
    out, dist, tag = Path(a.out), Path(a.dist), a.tag
    files: Dict[str, List[Tuple[str, Path]]] = {v: [] for v in VARIANTS}
    missing: List[str] = []
    for row in doc["plates"]:
        pid = row["id"]
        cache.get(pid, row["source"])
        rec: Dict[str, Dict[str, Any]] = {}
        cand = {
            "original": ("originals", "originals/%s%s" % (pid, scan_ext(row["source"])), cache.path(row["source"])),
            "processed": ("processed", "processed/%s.png" % pid, out / "processed" / ("%s.png" % pid)),
            "colourized": ("colourized", "colourized/%s.png" % pid, out / "colourized" / ("%s.png" % pid)),
            "thumbnail": ("thumbnails", "thumbnails/%s.jpg" % pid, out / "thumbnails" / ("%s.jpg" % pid)),
            "thumbnail_colour": ("thumbnails", "thumbnails/%s-colour.jpg" % pid, out / "thumbnails" / ("%s-colour.jpg" % pid)),
        }
        if cand["colourized"][2].exists():
            # a colour plate ships only if it was made from exactly the processed plate that ships
            proc = cand["processed"][2]
            from PIL import Image
            if (not proc.exists() or row["colour"].get("processed_sha256") != sha256_file(proc)
                    or Image.open(proc).size != Image.open(cand["colourized"][2]).size):
                raise SystemExit("%s: colourized/%s.png was not made from processed/%s.png (re-run colour.py --only %s)"
                                 % (pid, pid, pid, pid))
        for key, (variant, name, path) in cand.items():
            if not path.exists():
                missing.append("%s %s" % (pid, key))
                continue
            rec[key] = {"path": name, "sha256": sha256_file(path), "bytes": path.stat().st_size}
            files[variant].append((name, path))
        row["files"] = rec
        row["thumbnail"] = "thumbnails/%s.jpg" % pid
    if missing and not a.allow_missing:
        raise SystemExit("%d files missing, e.g. %s" % (len(missing), ", ".join(missing[:5])))
    dump_json(PLATES, doc)
    table = PLATES.read_bytes()
    readme = (HERE / "README.md").read_bytes()
    assets: Dict[str, Dict[str, Any]] = {}
    for variant in VARIANTS:
        if not files[variant]:
            continue
        # one archive per variant, split into numbered parts where it would pass GitHub's 2 GiB asset limit
        parts: List[List[Tuple[str, Path]]] = [[]]
        size = 0
        for n, pth in sorted(files[variant]):
            b = pth.stat().st_size
            if parts[-1] and size + b > MAX_PART_BYTES:
                parts.append([])
                size = 0
            parts[-1].append((n, pth))
            size += b
        for i, members in enumerate(parts, 1):
            key = variant if len(parts) == 1 else "%s-%d" % (variant, i)
            name = "dore-1866-%s-%s.tar.gz" % (tag.replace("dore-1866-", ""), key)
            manifest = {"format": "andcross-open-release/1", "collection": "dore-1866", "tag": tag, "variant": variant,
                        "part": i, "parts": len(parts),
                        "license": "Public Domain (plates) / CC0-1.0 (andcross edits)",
                        "files": [{"path": n, "sha256": sha256_file(pth), "bytes": pth.stat().st_size}
                                  for n, pth in members]}
            extra = [("MANIFEST.json", (json.dumps(manifest, ensure_ascii=False, indent=1) + "\n").encode("utf-8")),
                     ("NOTICE.txt", (LICENSE_NOTE + "\n").encode("utf-8")),
                     ("plates.json", table), ("README.md", readme)]
            dest = dist / name
            write_targz(dest, members, extra)
            assets[key] = {"name": name, "variant": variant, "part": i, "parts": len(parts),
                           "sha256": sha256_file(dest), "bytes": dest.stat().st_size, "files": len(members)}
            print("%s %d files %d bytes" % (name, len(members), assets[key]["bytes"]), flush=True)
    (dist / "plates.json").write_bytes(table)
    assets["table"] = {"name": "plates.json", "variant": "table", "part": 1, "parts": 1, "sha256": sha256_bytes(table),
                       "bytes": len(table), "files": 1}
    sums = "".join("%s  %s\n" % (v["sha256"], v["name"]) for v in sorted(assets.values(), key=lambda v: v["name"]))
    (dist / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    rel = {"format": "andcross-open-release/1", "collection": "dore-1866", "repo": "andcross-studio/open-library",
           "tag": tag, "license": "Public Domain (plates) / CC0-1.0 (andcross edits)",
           "plates": len(doc["plates"]), "assets": {k: assets[k] for k in sorted(assets)}}
    dump_json(RELEASE, rel)
    print("release.json: %s" % ", ".join("%s %s" % (k, v["sha256"][:12]) for k, v in sorted(assets.items())))
    return 0


def safe_members(tf: tarfile.TarFile) -> Iterable[tarfile.TarInfo]:
    for m in tf.getmembers():
        if not m.isfile() or m.name.startswith("/") or ".." in m.name.split("/"):
            raise SystemExit("unsafe archive member: %r" % m.name)
        yield m


def cmd_verify(a: argparse.Namespace) -> int:
    dist = Path(a.dist)
    rel = load_json(RELEASE)
    errors: List[str] = []
    sums = {}
    for line in (dist / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        sha, name = line.split("  ", 1)
        sums[name] = sha
    for key, asset in rel["assets"].items():
        p = dist / asset["name"]
        got = sha256_file(p)
        if got != asset["sha256"] or sums.get(asset["name"]) != got or p.stat().st_size != asset["bytes"]:
            errors.append("%s: sha256/bytes differ from release.json or SHA256SUMS.txt" % asset["name"])
    table = load_json(dist / "plates.json")
    want = {}
    for row in table["plates"]:
        for f in row.get("files", {}).values():
            want[f["path"]] = f["sha256"]
    seen = set()
    for key, asset in sorted(rel["assets"].items()):
        if asset.get("variant") not in VARIANTS:
            continue
        with tarfile.open(dist / asset["name"], "r:gz") as tf:
            for m in safe_members(tf):
                if m.name in ("MANIFEST.json", "NOTICE.txt", "plates.json", "README.md"):
                    continue
                data = tf.extractfile(m).read()  # type: ignore[union-attr]
                if want.get(m.name) != sha256_bytes(data):
                    errors.append("%s: not the sha256 plates.json records" % m.name)
                seen.add(m.name)
    for name in sorted(set(want) - seen):
        errors.append("%s: in plates.json, in no archive" % name)
    for e in errors:
        print(e)
    print("ok" if not errors else "%d problems" % len(errors))
    return 1 if errors else 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    cache = os.environ.get("DORE_CACHE", str(HERE / ".data" / "cache"))
    outd = os.environ.get("DORE_OUT", str(HERE / ".data" / "out"))
    for name in ("fetch", "process", "merge", "render", "trim", "thumbs", "sheet"):
        p = sub.add_parser(name)
        p.add_argument("--cache", default=cache)
        p.add_argument("--out", default=outd)
        p.add_argument("--only", help="comma-separated plate ids")
        if name == "process":
            p.add_argument("--shard", help="K/N: every Nth plate from the Kth (run N at once, then merge)")
            p.add_argument("--skip-done", action="store_true")
        if name == "render":
            p.add_argument("--untrimmed", action="store_true", help="before the last cut: what the colour is made from")
        if name == "trim":
            p.add_argument("--src", required=True, help="the untrimmed processed/ and colourized/")
            p.add_argument("--jobs", default="4")
        if name == "sheet":
            p.add_argument("--file", required=True, help="path prefix; pages are <file>-NN.jpg")
            p.add_argument("--cols", default="4")
            p.add_argument("--per", default="32")
            p.add_argument("--cell", default="300")
    p = sub.add_parser("pack")
    p.add_argument("--cache", default=cache)
    p.add_argument("--out", default=outd)
    p.add_argument("--dist", required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("--allow-missing", action="store_true")
    p = sub.add_parser("verify")
    p.add_argument("dist")
    a = ap.parse_args(argv)
    return {"fetch": cmd_fetch, "process": cmd_process, "merge": cmd_merge, "render": cmd_render, "trim": cmd_trim, "thumbs": cmd_thumbs,
            "sheet": cmd_sheet, "pack": cmd_pack, "verify": cmd_verify}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
