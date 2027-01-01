# Gustave Doré's Bible plates (1866)

The 243 plates Gustave Doré (1832–1883) drew for *La Sainte Bible selon la Vulgate* (Tours: Alfred Mame et fils,
1866), in andcross's own versions: **straightened and cropped**, and **colourized**. Every plate is linked to the
verses it shows. Andcross's app shows them beside those verses.

## Licence

- **The plates are in the public domain.** Doré died in 1883, and the engravings were published in 1866. Faithful
  photographic reproductions of them carry no new copyright (Wikimedia Commons PD-Art; EU Directive 2019/790 art. 14).
- **Our edits are CC0-1.0.** The straightening, cropping, tone levels, colourization and thumbnails, together with
  this table and this code, are dedicated to the public domain under
  [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/). Every row of `plates.json` states this
  (`license: {plate: "Public Domain", edits: "CC0-1.0"}`), and so does every release archive (`NOTICE.txt`).
- **The colour model's licence doesn't pass to the images.** The colour step uses DDColor
  ([piddnad/DDColor](https://github.com/piddnad/DDColor), Apache-2.0) with the `ddcolor_modelscope` weights
  (Apache-2.0 per the model card). The model is a tool; its code and weights are not part of any archive.

## Sources

Each plate's scan is pinned by URL, sha256 and size in `plates.json` (`source`):

- **159 Old Testament and Apocrypha plates** come from Wikimedia Commons, Category:Doré's English Bible. Each is the
  original file at the recorded revision, with its Commons file page, timestamp, sha1 and licence template.
- **84 plates** (the New Testament and the rest) come from the Bibliothèque nationale de France's scan of the 1866
  edition (Gallica `bpt6k1044316d`, `bpt6k10443187`), one JP2 leaf each, via the Internet Archive.
- **Every Commons plate also names its BnF leaf** (`source.bnf`): the same engraving in the 1866 scan, checked by eye.

The plate list follows the 1866 "Sujets des gravures": each caption line is kept (`caption_1866`), with the Vulgate
reference and ours. `verses` gives the OSIS anchor, the start and end, `vk`
(book × 1,000,000 + chapter × 1,000 + verse), and `hk`, the verse-hub key (vk × 100, the hub's whole-verse unit).
`conversion`, `flags` and `agreement` record how the Vulgate reference was reconciled.

## The versions

| variant | what | archive |
|---|---|---|
| originals | the scans exactly as downloaded (`<id>.jpg` or `.jp2`) | `dore-1866-<tag>-originals.tar.gz` |
| processed | rectified from the border's four corners (a mesh for bowed pages), cut inside the border, levelled (8-bit grayscale PNG) | `…-processed.tar.gz` |
| colourized | the processed plate coloured; lightness is the processed plate's own (RGB PNG) | `…-colourized.tar.gz` |
| thumbnails | 512 px JPEGs of both (`<id>.jpg`, `<id>-colour.jpg`) | `…-thumbnails.tar.gz` |

Images never go into git. They are GitHub Release assets, deterministic `.tar.gz` files (sorted, mtime 0), and each
archive holds `MANIFEST.json` (every file's sha256), `NOTICE.txt`, `plates.json` and this README. `release.json`
pins each archive's sha256. In `plates.json`, `files` pins every image's sha256 and size.

## Geometry: straightened and cropped

The scans are keystoned and some pages bow, so a single rotation cannot level them. `rectify.py` holds the method,
which the iOS Doré lane proved on dore-007 and dore-201 before the full run:

1. **Find the border.** The picture's rough box is the largest region of ink once the hatching is closed. Each side
   of the engraved border (the neatline) is then fitted on its own: 32 segments, each taking the outermost position
   where the ink reaches half the picture's level just inside. A robust line goes through those positions, and the
   four lines meet at the four corners.
2. **Rectify.** A perspective transform maps the corners onto a true rectangle. It is refined on its own output: per
   column and row, the gap from the crop edge to the border line is fitted again, re-intersected and mapped back,
   until each side is within 0.02°.
3. **Bowed pages.** Where a side still fails, per-side quadratics of the remaining gap are Coons-blended across the
   plate and composed with the homography into one Pillow `MESH` transform (24 × 24 cells). Up to six passes run,
   and the best is kept.
4. **Crop A, inside the border** (the owner's pick, 2026-12-03). The rectangle moves in by max(3 px, 0.3 % of the
   scan's short side), so no paper and no rule line is left.
5. **Levels** from the cut plate's own tones.
6. **The last cut** (`edges.py`, from `dore-1866-v3`). Some edges still showed a pale line 1–3 px wide, too thin for the
   bar below. Each side is compared, in 24 stretches, with its own plate 10–45 px in, and gives up the fewest px (8 at
   most) that leave nothing paler than the engraving's own white lines. Where a name is engraved right up to the edge
   (`signed_edges`, marked by eye) it gives up 2 px at most. `trim` records it, and it is a plain crop: no pixel changes.

**What `plates.json` stores.** Each plate's `geometry` holds: `rotate90` (the quarter turn for plates printed
sideways), `crop` (the coarse crop, used only when the border can't be fitted: `method: "bbox"`), `method`,
`corners` (`tl`, `tr`, `br`, `bl` in the scan's pixels), `wh`, `mesh` (per-side quadratics, or null), `mesh_grid`,
`pad` (negative: inside), `levels`, `trim` and `signed_edges` (the last cut), `override` (any value set by hand, which wins), `size`, `aspect`, and `checks`.

**Measuring never moves a pixel.** Measuring uses NumPy and OpenCV. Applying (`rectify.apply`) uses Pillow and plain
Python only: one bicubic resample, then the levels table. So the published pixels depend only on Pillow 10.4.0 and
the stored numbers, and `dore1866.py render` reproduces them from `plates.json` alone.

**The acceptance bars** (the owner's, 2026-12-03; `recipe.json` `acceptance`) are measured on every plate:

- every edge level or plumb to ≤ 0.05° along its full length;
- the crop-edge-to-border gap changing by ≤ 1 px end to end;
- no edge residue in black and white or in colour: the outer 2 px against the band 2.5–5 % in (paper share, near-black
  share, a flat strip, colour), and each edge in 10 segments for a continuous light sliver (a run of ≥ 2 lines more than
  30 levels lighter than the plate 10–24 px in, along ≥ 75 % of the segment).

The edges are measured on the outside-rule render of the same warp, where the line is visible. `checks` records the
angles before and after, every refinement pass and the residue numbers. A plate that fails a bar is not published
(`processed-failed/`). A colour plate that fails the residue bar ships in black and white only.

## Colour

`colour.py run` colours each processed plate with DDColor at a pinned commit and pinned weights, both checked by
sha256. The model adds Lab a/b only; the lightness is the processed plate's own.

**The published colour was made on CPU** (Linux x86-64), as `recipe.json` `colour.env` records: torch 2.15.0,
NumPy 2.5.5, OpenCV 5.1.0, weights sha256 `d81711971ec59200da26d5e8a1afae8dd3778d495ea8ad7a7dadc769f403f7e7`.
- Apple MPS with the same versions differs by at most 1/255 per channel, which is invisible.
- **The archive is the pin.** `colour.pixels_sha256` is each plate's pixel hash, and `colour.processed_sha256` is the
  hash of the plate it was made from.
- **Colour made elsewhere** can replace it with `colour.py import`, which checks its size and that its lightness is
  the processed plate's.

**The colour is made before the last cut**, and cropped with its plate. `colour.made_from_sha256` is the plate the model
was given (`dore1866.py render --untrimmed` makes it again), and `colour.processed_sha256` the one published beside it.
The repair boxes below are on the plate before the cut.

**Repaired green streaks.** On bright, nearly colourless sky or water the model sometimes paints a small green streak
that is in no scan, most often along a horizon. All 242 colour plates were searched for them by colour and then by eye;
28 have them
(009, 010, 011, 012, 013, 015, 017, 023, 026, 032, 045, 049, 053, 071, 075, 118, 119, 130, 139, 143, 167, 171, 172,
176, 177, 181, 228, 236).
`repair.py` gives each streak the colour of the ground around it and leaves the lightness alone, so the engraved lines
do not change. `colour.repair.boxes` records where, and `colour.model_pixels_sha256` is the plate before the repair.
`colour.py run` applies the repairs itself; `colour.py repair` applies them to the colour plates of `dore-1866-v1`.

`colour.ok: false` marks a colouring the editors turned down; the app then shows the engraving.

## Reproduce

Python 3.10+ with the dependencies in each script's header (Pillow 10.4.0, NumPy, OpenCV; torch only for colour):

```bash
python3 -I dore1866.py fetch --cache .data/cache
python3 -I dore1866.py process --cache .data/cache --out .data/out     # measure, cut, check the bars
python3 -I dore1866.py merge --cache .data/cache --out .data/out
python3 -I colour.py run --repo DDColor --weights pytorch_model.bin --out .data/out
python3 -I dore1866.py trim --src .data/out --out .data/trimmed       # the last cut
python3 -I dore1866.py thumbs --out .data/trimmed
python3 -I dore1866.py pack --cache .data/cache --out .data/trimmed --dist dist/dore-1866-v3 --tag dore-1866-v3
python3 -I dore1866.py verify dist/dore-1866-v3
```

`.data/` and `dist/` are git-ignored.

## Status

`dore-1866-v3` (2027-01-01) takes the last pale lines off the edges: 581 sides of 229 plates, 8 px at most. Nothing else
changed, so every picture is the one in `dore-1866-v2` without its `trim`.

`dore-1866-v2` (2027-01-01) repairs the 28 plates' green streaks; every other image is the same file as in `dore-1866-v1`.

The 243 plates are measured and cut with crop A, and all 243 pass every bar, including the per-segment sliver check (each edge judged in 10 segments, so a light sliver near one corner cannot hide in a whole-edge mean). 242 are coloured: dore-073 failed the residue bar in colour and ships in black and white. Faint borders use hand-checked seed corners (`override.seed_corners`); pages bowed into an S use a cubic mesh fallback.
the archives until they are fixed, by hand corners in `override` or a better fit.
