# /// script
# requires-python = ">=3.10"
# dependencies = ["torch==2.15.0", "numpy==2.5.5", "opencv-python-headless==5.1.0.95", "pillow==10.4.0"]
# ///
"""The colour step for Doré's plates: DDColor (modelscope weights) over each processed plate, after straightening and
cropping. The published colourized archive is the pin: each plate's pixel sha256 is recorded in plates.json
(`colour.pixels_sha256`), and recipe.json (`colour`) records the code, weights, settings and the device and versions
the pins were made with.

Three ways in:

  run     colour <out>/processed/<id>.png into <out>/colourized/<id>.png here (needs a DDColor checkout at the pinned
          commit and the pinned weights; both are checked)
  import  take colour PNGs made elsewhere with the same recipe (for example on Apple MPS, the only device that
          reproduced the 2026-12-01 pins bit for bit) together with that run's run.json; each must be the processed
          plate's size and its lightness must match the processed plate's, or it is refused

  repair  take colour PNGs already made by this recipe without the repairs (an earlier release's colourized/ folder) and
          give the recorded green streaks the colour of the ground around them (repair.py). Each must be the model's own
          output (`colour.model_pixels_sha256`), or it is refused. `run` applies the same repairs itself.

`run` and `import` record each plate's pixels_sha256 (of the BGR uint8 buffer, as OpenCV holds it) in plates.json and write
<out>/colourized/run.json. `run` checks every colour plate against the edge-residue bar again (rectify.edge_residue,
with the colour test); a plate that fails goes to colourized-failed/ and ships in black and white only.

The recipe, per plate:
  1. read the processed plate as BGR uint8 (gray in all three channels) -> float32 / 255
  2. L = Lab(full size)[..., 0]                         OpenCV float Lab, L in 0..100
  3. downscale to 512 x 512 with INTER_AREA
  4. grey = Lab->RGB of (L512, 0, 0); model input 1x3x512x512 float32 RGB 0..1
  5. ab = DDColor(grey)                                 1x2x512x512, under torch.inference_mode()
  6. ab -> full size, bilinear, align_corners=False
  7. out = Lab->BGR(L full size, ab); clip 0..1; x255; round; uint8
  8. where the plate has `colour.repair.boxes`: repair.repair, chroma only
The model adds chroma only: the lightness is the processed plate's own.

  python3 colour.py run --repo DDCOLOR_CHECKOUT --weights pytorch_model.bin --out .data/out [--device cpu] [--only ids]
  python3 colour.py repair --from DIR --out .data/out [--only ids]
  python3 colour.py import --from DIR --run DIR/run.json --out .data/out
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLATES = HERE / "plates.json"
RECIPE = HERE / "recipe.json"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_head(repo: Path) -> str:
    head = (repo / ".git" / "HEAD").read_text().strip()
    if head.startswith("ref: "):
        return (repo / ".git" / head[5:]).read_text().strip()
    return head


def save_plates(doc) -> None:
    tmp = PLATES.with_name("plates.json.part")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, PLATES)


def ids_of(doc, only):
    ids = [r["id"] for r in doc["plates"]]
    if only:
        want = set(only.split(","))
        ids = [i for i in ids if i in want]
    return ids


def cmd_run(a) -> int:
    rec = json.loads(RECIPE.read_text(encoding="utf-8"))["colour"]
    repo = Path(a.repo)
    if git_head(repo) != rec["code"]["commit"]:
        raise SystemExit("DDColor checkout at %s, the recipe pins %s" % (git_head(repo), rec["code"]["commit"]))
    if sha256_file(Path(a.weights)) != rec["weights"]["sha256"]:
        raise SystemExit("weights do not match the recipe's sha256")
    sys.path.append(str(repo))  # appended, so the checkout cannot shadow installed modules
    import cv2
    import numpy as np
    import torch
    import torch.nn.functional as F
    from ddcolor.model import DDColor
    from PIL import Image
    sys.path.insert(0, str(HERE))
    import rectify
    import repair

    size = int(rec["settings"]["input_size"])
    torch.manual_seed(0)
    np.random.seed(0)
    torch.use_deterministic_algorithms(True, warn_only=True)
    torch.set_num_threads(int(rec["settings"]["torch_threads"]))
    cv2.setNumThreads(int(rec["settings"]["cv2_threads"]))
    dev = torch.device(a.device or rec["env"]["device"])
    model = DDColor(**rec["model_args"])
    sd = torch.load(a.weights, map_location="cpu", weights_only=True)
    sd = sd.get("params", sd)
    missing, unexpected = model.load_state_dict(sd, strict=False)
    if missing or unexpected:
        raise SystemExit("weights: %d missing, %d unexpected keys" % (len(missing), len(unexpected)))
    model = model.to(dev).eval()

    doc = json.loads(PLATES.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in doc["plates"]}
    out = Path(a.out)
    cdir = out / "colourized"
    cdir.mkdir(parents=True, exist_ok=True)
    log, t0, bad = [], time.time(), []
    for pid in ids_of(doc, a.only):
        src = out / "processed" / ("%s.png" % pid)
        if not src.exists():
            continue  # not rendered, or failed the acceptance bars
        t = time.time()
        bgr = cv2.imread(str(src), cv2.IMREAD_COLOR)
        h, w = bgr.shape[:2]
        img = (bgr / 255.0).astype(np.float32)
        L = cv2.cvtColor(img, cv2.COLOR_BGR2Lab)[:, :, :1]
        r = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
        l512 = cv2.cvtColor(r, cv2.COLOR_BGR2Lab)[:, :, :1]
        g = cv2.cvtColor(np.concatenate([l512, 0 * l512, 0 * l512], -1), cv2.COLOR_LAB2RGB)
        with torch.inference_mode():
            ab = model(torch.from_numpy(g.transpose(2, 0, 1)).float().unsqueeze(0).to(dev)).float().cpu()
        ab = F.interpolate(ab, size=(h, w), mode="bilinear", align_corners=False)[0].numpy().transpose(1, 2, 0)
        o = cv2.cvtColor(np.concatenate([L, ab], -1), cv2.COLOR_LAB2BGR)
        o8 = (np.clip(o, 0, 1) * 255).round().astype(np.uint8)
        model_digest = hashlib.sha256(o8.tobytes()).hexdigest()
        boxes = rows[pid]["colour"].get("repair", {}).get("boxes")
        if boxes:
            o8 = repair.repair(o8, boxes)
        digest = hashlib.sha256(o8.tobytes()).hexdigest()
        # the residue bar again, on the colour plate (a model painting the margin, a coloured strip)
        res = rectify.edge_residue(Image.fromarray(o8[:, :, ::-1].copy(), "RGB"),
                                   int(rows[pid]["geometry"].get("checks", {}).get("paper", 245)))
        good, bad_dir = cdir / ("%s.png" % pid), out / "colourized-failed" / ("%s.png" % pid)
        dest = good if res["pass"] else bad_dir
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name("%s.part.png" % pid)
        cv2.imwrite(str(tmp), o8, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        os.replace(tmp, dest)
        (bad_dir if res["pass"] else good).unlink(missing_ok=True)
        c = rows[pid]["colour"]
        c["checks"] = {"residue": res, "pass": res["pass"]}
        if res["pass"]:
            c["pixels_sha256"] = digest
            if boxes:
                c["model_pixels_sha256"] = model_digest
            c["processed_sha256"] = sha256_file(src)
        else:
            c.pop("pixels_sha256", None)
            c.pop("processed_sha256", None)
            bad.append(pid)
        log.append({"id": pid, "w": w, "h": h, "pixels_sha256": digest, "s": round(time.time() - t, 2)})
        print("%s %dx%d %.1fs %s" % (pid, w, h, time.time() - t, digest[:12]), flush=True)
        save_plates(doc)
    run = {"device": str(dev), "torch": torch.__version__, "cv2": cv2.__version__, "numpy": np.__version__,
           "python": platform.python_version(), "machine": platform.machine(), "wall_s": round(time.time() - t0, 1),
           "rows": log}
    (cdir / "run.json").write_text(json.dumps(run, indent=1) + "\n", encoding="utf-8")
    print("%d plates failed the residue bar in colour (shipped in black and white only): %s" % (len(bad), " ".join(bad)))
    return 0


def cmd_repair(a) -> int:
    """Apply the recorded repairs to the model's own output, from an earlier release's colour plates."""
    import cv2
    sys.path.insert(0, str(HERE))
    import repair
    doc = json.loads(PLATES.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in doc["plates"]}
    cdir = Path(a.out) / "colourized"
    cdir.mkdir(parents=True, exist_ok=True)
    for pid in ids_of(doc, a.only):
        c = rows[pid]["colour"]
        if not c.get("repair"):
            continue
        im = cv2.imread(str(Path(a.src) / ("%s.png" % pid)), cv2.IMREAD_COLOR)
        if im is None or hashlib.sha256(im.tobytes()).hexdigest() != c["model_pixels_sha256"]:
            raise SystemExit("%s: not the colour the model made (model_pixels_sha256)" % pid)
        fixed = repair.repair(im, c["repair"]["boxes"])
        tmp = cdir / ("%s.part.png" % pid)
        cv2.imwrite(str(tmp), fixed, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        os.replace(tmp, cdir / ("%s.png" % pid))
        c["pixels_sha256"] = hashlib.sha256(fixed.tobytes()).hexdigest()
        print("%s %d repaired, %.2f%% of its pixels" % (pid, len(c["repair"]["boxes"]), 100 * (fixed != im).any(-1).mean()), flush=True)
    save_plates(doc)
    return 0


def cmd_import(a) -> int:
    """Pin colour made elsewhere: same size as the processed plate, and the lightness the processed plate's own."""
    import cv2
    import numpy as np
    run = json.loads(Path(a.run).read_text(encoding="utf-8"))
    doc = json.loads(PLATES.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in doc["plates"]}
    out = Path(a.out)
    cdir = out / "colourized"
    cdir.mkdir(parents=True, exist_ok=True)
    bad = []
    for pid in ids_of(doc, a.only):
        src = Path(a.src) / ("%s.png" % pid)
        proc = out / "processed" / ("%s.png" % pid)
        if not src.exists() or not proc.exists():
            continue
        c = cv2.imread(str(src), cv2.IMREAD_COLOR)
        g = cv2.imread(str(proc), cv2.IMREAD_GRAYSCALE)
        if c is None or g is None or c.shape[:2] != g.shape[:2]:
            bad.append("%s: size differs from the processed plate" % pid)
            continue
        Lc = cv2.cvtColor((c / 255.0).astype(np.float32), cv2.COLOR_BGR2Lab)[:, :, 0]
        Lg = cv2.cvtColor((cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) / 255.0).astype(np.float32), cv2.COLOR_BGR2Lab)[:, :, 0]
        if float(np.abs(Lc - Lg).mean()) > float(a.max_l_diff):
            bad.append("%s: lightness differs from the processed plate (mean |dL| %.2f)" % (pid, float(np.abs(Lc - Lg).mean())))
            continue
        shutil.copyfile(src, cdir / ("%s.png" % pid))
        rows[pid]["colour"]["pixels_sha256"] = hashlib.sha256(c.tobytes()).hexdigest()
        rows[pid]["colour"]["processed_sha256"] = sha256_file(proc)
    save_plates(doc)
    (cdir / "run.json").write_text(json.dumps(run, indent=1) + "\n", encoding="utf-8")
    for b in bad:
        print(b)
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    outd = os.environ.get("DORE_OUT", str(HERE / ".data" / "out"))
    r = sub.add_parser("run")
    r.add_argument("--repo", required=True)
    r.add_argument("--weights", required=True)
    r.add_argument("--out", default=outd)
    r.add_argument("--device")
    r.add_argument("--only")
    f = sub.add_parser("repair")
    f.add_argument("--from", dest="src", required=True)
    f.add_argument("--out", default=outd)
    f.add_argument("--only")
    i = sub.add_parser("import")
    i.add_argument("--from", dest="src", required=True)
    i.add_argument("--run", required=True)
    i.add_argument("--out", default=outd)
    i.add_argument("--only")
    i.add_argument("--max-l-diff", default="1.0", help="largest mean |L| difference allowed (Lab L, 0..100)")
    a = ap.parse_args(argv)
    return {"run": cmd_run, "repair": cmd_repair, "import": cmd_import}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
