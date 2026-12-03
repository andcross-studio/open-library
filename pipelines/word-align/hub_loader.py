"""Universal verse-hub (`hk`) loader and Original-Language (`original.sqlite`) corpus loader.

Pairs every Bible verse (across all 37 translations) to its exact original-language
verse(s) (`hb` TAHOT, `gnt` TAGNT, `lxx` Swete) strictly via `versification:hub` +
`versification:hub-<scheme>` — never pivoting on KJV `vk`.

Pure Python 3.9+ stdlib, deterministic, offline.
"""
from __future__ import annotations

import collections
import dataclasses
import gzip
import json
import pathlib
import sqlite3
import zlib
from typing import Iterable

from text_spans import (
    extract_gloss_terms,
    greek_coarse_pos,
    greek_skeleton,
    hebrew_coarse_pos,
    hebrew_skeleton,
    role_for_pos,
    strongs_base,
)

# Translations whose OT follows the Septuagint (`lxx`) rather than the Masoretic Text (`hb`).
LXX_OT_BIBLES = frozenset({"brenton", "abp"})

# Preferred Swete edition ordering when multiple editions cover the same `hk`.
_LXX_EDITION_RANK = {
    "Swete": 0,
    "Swete (Theodotion)": 1,
    "Swete (Old Greek)": 2,
}


def hk_book_no(hk: int) -> int:
    """Extract corpus book number from `hk = (book * 1_000_000 + ch * 1000 + v) * 100 + sub`."""
    return hk // 100_000_000


def hk_testament(hk: int) -> str:
    """Return 'ot' (1..39), 'nt' (40..66), or 'ap' (>66)."""
    b = hk_book_no(hk)
    if b <= 39:
        return "ot"
    if b <= 66:
        return "nt"
    return "ap"


# ----------------------------------------------------------------------------- Universal Hub (hk)

class VerseHub:
    """Resolves any Bible scheme's `(ref)` to ordered universal hub `hk` values."""

    def __init__(
        self,
        hub_ref_to_hk: dict[str, int],
        hk_to_ref: dict[int, str],
        key_moved: dict[str, list[int]],
        scheme_maps: dict[str, dict[str, list[tuple[int, str | None, str]]]],
        scheme_absent: dict[str, set[int]],
    ):
        self.hub_ref_to_hk = hub_ref_to_hk
        self.hk_to_ref = hk_to_ref
        self.key_moved = key_moved
        self.scheme_maps = scheme_maps
        self.scheme_absent = scheme_absent

    @classmethod
    def from_releases(
        cls,
        releases_dir: pathlib.Path,
        ledger_path: pathlib.Path,
        schemes: Iterable[str] | None = None,
        which: str = "latest",
    ) -> "VerseHub":
        """Load `versification:hub` and `versification:hub-<scheme>` directly from content releases."""
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))["resources"]
        manifests: dict[str, dict] = {}

        def load_payloads(rid: str) -> list[dict]:
            led = ledger.get(rid)
            if not led:
                raise FileNotFoundError(f"resource {rid!r} not in ledger {ledger_path}")
            rel = led.get(f"{which}_release") or led.get("latest_release")
            ver = led.get(f"{which}_version") if led.get(f"{which}_release") else led.get("latest_version")
            if rel not in manifests:
                manifests[rel] = json.loads((releases_dir / rel / "manifest.json").read_text(encoding="utf-8"))
            entry = next(
                r for r in manifests[rel]["resources"]
                if r["resource_id"] == rid and r["version"] == ver
            )
            art_path = releases_dir / rel / entry["artifacts"][0]["uri"]
            raw = art_path.read_bytes()
            text = gzip.decompress(raw).decode("utf-8") if art_path.suffix == ".gz" else raw.decode("utf-8")
            return [json.loads(line.split("\t", 4)[3]) for line in text.splitlines() if line]

        hub_records = load_payloads("versification:hub")
        hub_ref_to_hk: dict[str, int] = {}
        hk_to_ref: dict[int, str] = {}
        key_moved: dict[str, list[int]] = {}
        hub_meta = None
        for rec in hub_records:
            if rec.get("record") == "hub_verse":
                ref = rec["ref"]
                hk = int(rec["hk"])
                hub_ref_to_hk[ref] = hk
                hk_to_ref[hk] = ref
            elif rec.get("record") == "hub_meta":
                hub_meta = rec
        if hub_meta:
            for m in hub_meta.get("key_moved") or []:
                hks = []
                for h in m["hub"]:
                    href = h.split(":", 1)[0]
                    if href in hub_ref_to_hk:
                        hks.append(hub_ref_to_hk[href])
                if hks:
                    key_moved[m["key"]] = hks

        wanted_schemes: list[str]
        if schemes is None:
            wanted_schemes = sorted(
                rid[len("versification:hub-"):]
                for rid in ledger
                if rid.startswith("versification:hub-")
            )
        else:
            wanted_schemes = sorted(set(schemes))

        scheme_maps: dict[str, dict[str, list[tuple[int, str | None, str]]]] = {}
        scheme_absent: dict[str, set[int]] = {}
        for sc in wanted_schemes:
            rid = f"versification:hub-{sc}"
            if rid not in ledger:
                continue
            by_ref: dict[str, list[tuple[int, int, str | None, str]]] = collections.defaultdict(list)
            absent: set[int] = set()
            for rec in load_payloads(rid):
                if rec.get("record") != "scheme_map":
                    continue
                if rec.get("relation") == "absent" or rec.get("ref") is None:
                    absent.add(int(rec["hk"]))
                else:
                    by_ref[rec["ref"]].append((int(rec["ord"]), int(rec["hk"]), rec.get("part"), rec["relation"]))
            scheme_maps[sc] = {
                ref: [(hk, part, rel) for _, hk, part, rel in sorted(items, key=lambda x: x[0])]
                for ref, items in by_ref.items()
            }
            scheme_absent[sc] = absent

        return cls(hub_ref_to_hk, hk_to_ref, key_moved, scheme_maps, scheme_absent)

    @classmethod
    def from_sqlite(cls, path: pathlib.Path) -> "VerseHub":
        """Load from a built `versification.sqlite` (handy for offline tests and packs)."""
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            hub_ref_to_hk: dict[str, int] = {}
            hk_to_ref: dict[int, str] = {}
            for hk, ref in db.execute("SELECT hk, ref FROM hub_verse"):
                hub_ref_to_hk[ref] = int(hk)
                hk_to_ref[int(hk)] = ref
            key_moved_raw: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)
            for key, ordn, hk in db.execute("SELECT key, ord, hk FROM key_moved"):
                key_moved_raw[key].append((int(ordn), int(hk)))
            key_moved = {k: [hk for _, hk in sorted(v)] for k, v in key_moved_raw.items()}
            by_scheme: dict[str, dict[str, list[tuple[int, int, str | None, str]]]] = collections.defaultdict(
                lambda: collections.defaultdict(list)
            )
            scheme_absent: dict[str, set[int]] = collections.defaultdict(set)
            for sc, ref, hk, part, rel, ordn in db.execute(
                "SELECT scheme, ref, hk, part, relation, ord FROM scheme_map"
            ):
                if rel == "absent" or ref is None:
                    scheme_absent[sc].add(int(hk))
                else:
                    by_scheme[sc][ref].append((int(ordn), int(hk), part, rel))
            scheme_maps = {
                sc: {
                    ref: [(hk, part, rel) for _, hk, part, rel in sorted(items, key=lambda x: x[0])]
                    for ref, items in rmap.items()
                }
                for sc, rmap in by_scheme.items()
            }
            return cls(hub_ref_to_hk, hk_to_ref, key_moved, scheme_maps, dict(scheme_absent))
        finally:
            db.close()

    def resolve_ref(self, scheme: str, ref: str) -> list[int]:
        """Resolve a Bible's `(scheme, ref)` -> ordered list of unique `hk` values (contract §18)."""
        rows = self.scheme_maps.get(scheme, {}).get(ref)
        if rows:
            seen: list[int] = []
            for hk, _part, _rel in rows:
                if hk not in seen:
                    seen.append(hk)
            return seen
        hk = self.hub_ref_to_hk.get(ref)
        if hk is not None:
            return [hk]
        moved = self.key_moved.get(ref)
        if moved:
            return list(moved)
        return []

    def resolve_key_ref(self, key_ref: str) -> list[int]:
        """Resolve a KJV/pack `key_ref` -> ordered list of `hk` values."""
        hk = self.hub_ref_to_hk.get(key_ref)
        if hk is not None:
            return [hk]
        moved = self.key_moved.get(key_ref)
        if moved:
            return list(moved)
        return []


# ----------------------------------------------------------------------------- Original-language pack loader

@dataclasses.dataclass(slots=True)
class OrigWord:
    hk: int
    layer: str          # 'hb' | 'gnt' | 'lxx'
    orig_pos: int       # 0-based index in original.sqlite verse.words
    verse_id: int
    surface: str
    lex_id: int | None
    strongs: str        # canonical base Strong's ('H1697', 'G3056', 'XG...') or '' if NULL in lexicon
    coarse_pos: str     # NOUN, PROPN, VERB, ...
    role: str           # 'content' | 'function'
    gloss_terms: frozenset[str]
    skeleton: str       # consonant skeleton for proper-name matching
    gnt_in_na: bool     # True for all hb/lxx and NA27/28 gnt words; False for TR-only TAGNT words


@dataclasses.dataclass(slots=True)
class LexEntry:
    lex_id: int
    lang: str
    strongs: str
    lemma: str
    pos: str | None
    gloss_terms: frozenset[str]
    skeleton: str


class OriginalCorpus:
    """In-memory index of `original.sqlite` (`hb`, `gnt`, `lxx`) keyed by universal `(layer, hk)`."""

    def __init__(self, orig_db: pathlib.Path, hub: VerseHub):
        self.db_path = orig_db
        self.hub = hub
        db = sqlite3.connect(f"file:{orig_db}?mode=ro", uri=True)
        try:
            self.meta = dict(db.execute("SELECT key, value FROM meta"))
            morph = {int(mid): code for mid, code in db.execute("SELECT id, code FROM morph")}
            gloss_tbl = {int(gid): txt for gid, txt in db.execute("SELECT id, text FROM gloss")}

            self.lex: dict[int, LexEntry] = {}
            self.strongs_gloss: dict[str, set[str]] = collections.defaultdict(set)
            self.strongs_skeleton: dict[str, str] = {}
            for lid, lang, strongs, lemma, pos, gloss, defn in db.execute(
                "SELECT id, lang, strongs, lemma, pos, gloss, definition FROM lexicon"
            ):
                sb = strongs_base(strongs) or ""
                terms = extract_gloss_terms(gloss, max_lines=2) | extract_gloss_terms(defn, max_lines=1)
                skel = hebrew_skeleton(lemma) if lang in ("hbo", "arc") else greek_skeleton(lemma)
                entry = LexEntry(
                    lex_id=int(lid),
                    lang=lang,
                    strongs=sb,
                    lemma=lemma or "",
                    pos=pos,
                    gloss_terms=frozenset(terms),
                    skeleton=skel,
                )
                self.lex[int(lid)] = entry
                if sb:
                    self.strongs_gloss[sb].update(terms)
                    if skel and sb not in self.strongs_skeleton:
                        self.strongs_skeleton[sb] = skel

            # Map original.sqlite verse_id -> verse metadata
            verse_info: dict[int, tuple[str, str, str, bytes]] = {}
            ref_counts_lxx: collections.Counter = collections.Counter()
            for vid, layer, ref, edition, words_blob in db.execute(
                "SELECT id, layer, ref, edition, words FROM verse WHERE layer IN ('hb', 'gnt', 'lxx')"
            ):
                vid = int(vid)
                ed = edition or ""
                verse_info[vid] = (layer, ref, ed, words_blob)
                if layer == "lxx" and ed in ("Swete", "Swete (Theodotion)"):
                    ref_counts_lxx[ref] += 1

            # Build (layer, hk) -> list[verse_id]
            # For hb and gnt: verse_key.key_ref -> hub hk gives 100% exact mapping (including Ps.23.0 vs Ps.23.1).
            # For lxx: prefer versification:hub-swete on unique Swete/Theodotion refs, falling back to verse_key.
            vk_by_vid: dict[int, list[tuple[int, str, str]]] = collections.defaultdict(list)
            for key_ref, vid, rel, ordn in db.execute(
                "SELECT key_ref, verse_id, relation, ord FROM verse_key ORDER BY key_ref, ord, verse_id"
            ):
                vid = int(vid)
                if vid in verse_info:
                    vk_by_vid[vid].append((int(ordn), key_ref, rel))

            # (layer, hk) -> list of (ed_rank, vid)
            hk_vids_raw: dict[tuple[str, int], list[tuple[int, int]]] = collections.defaultdict(list)
            for vid, (layer, ref, ed, _blob) in verse_info.items():
                if layer in ("hb", "gnt"):
                    for _ord, kref, _rel in vk_by_vid.get(vid, ()):
                        for hk in hub.resolve_key_ref(kref):
                            hk_vids_raw[(layer, hk)].append((0, vid))
                else:
                    # lxx
                    ed_rank = _LXX_EDITION_RANK.get(ed, 3)
                    placed_hks: list[int] = []
                    if ed in ("Swete", "Swete (Theodotion)") and ref_counts_lxx[ref] == 1:
                        placed_hks = hub.resolve_ref("swete", ref)
                    elif ed == "Swete (Old Greek)":
                        placed_hks = hub.resolve_ref("swete-og", ref)
                    if not placed_hks:
                        for _ord, kref, _rel in vk_by_vid.get(vid, ()):
                            for hk in hub.resolve_key_ref(kref):
                                if hk not in placed_hks:
                                    placed_hks.append(hk)
                    for hk in placed_hks:
                        hk_vids_raw[(layer, hk)].append((ed_rank, vid))

            # Pick best edition per (layer, hk) (never mix Swete Theodotion with Swete Old Greek!)
            self.hk_to_vids: dict[tuple[str, int], list[int]] = {}
            self.vid_to_hks: dict[tuple[str, int], list[int]] = collections.defaultdict(list)
            for key, cand in hk_vids_raw.items():
                min_rank = min(r for r, _ in cand)
                vids = sorted({vid for r, vid in cand if r == min_rank})
                self.hk_to_vids[key] = vids
                layer, hk = key
                for vid in vids:
                    self.vid_to_hks[(layer, vid)].append(hk)
            for k in self.vid_to_hks:
                self.vid_to_hks[k].sort()

            # Decompress words lazily (all hb+gnt+lxx is ~60k verses; lazy cache keeps memory tiny!)
            self._verse_blobs = {vid: (layer, blob) for vid, (layer, _ref, _ed, blob) in verse_info.items()}
            self._morph = morph
            self._gloss_tbl = gloss_tbl
            self._verse_cache: dict[int, list[OrigWord]] = {}
            self._split_cache: dict[tuple[int, tuple[int, ...]], list[int]] = {}
            # Cache KJV tagged_english keyed by hk for gold KJV aligner
            self.kjv_tagged: dict[int, list[tuple[str, list[str]]]] = {}
            for key_ref, blob in db.execute(
                "SELECT key_ref, words FROM tagged_english WHERE translation = 'kjv'"
            ):
                hks = hub.resolve_key_ref(key_ref)
                if not hks:
                    continue
                words: list[tuple[str, list[str]]] = []
                for line in zlib.decompress(blob, -15).decode("utf-8").split("\n"):
                    f = line.split("\t")
                    if len(f) >= 2 and f[0].strip():
                        nums = [b for b in (strongs_base(s) for s in f[1].replace(",", " ").split()) if b]
                        words.append((f[0].strip(), nums))
                if words:
                    for hk in hks:
                        if hk not in self.kjv_tagged:
                            self.kjv_tagged[hk] = words
        finally:
            db.close()

    def _decode_verse(self, vid: int, hk: int) -> list[OrigWord]:
        cached = self._verse_cache.get(vid)
        if cached is not None:
            # Rebind hk if a merged Swete verse (e.g. Ps.22.1) is queried under multiple hks
            if cached and cached[0].hk == hk:
                return cached
            return [
                OrigWord(
                    hk=hk, layer=w.layer, orig_pos=w.orig_pos, verse_id=w.verse_id,
                    surface=w.surface, lex_id=w.lex_id, strongs=w.strongs,
                    coarse_pos=w.coarse_pos, role=w.role, gloss_terms=w.gloss_terms,
                    skeleton=w.skeleton, gnt_in_na=w.gnt_in_na,
                )
                for w in cached
            ]
        layer, blob = self._verse_blobs[vid]
        raw_lines = zlib.decompress(blob, -15).decode("utf-8").split("\n")
        words: list[OrigWord] = []
        for pos, line in enumerate(raw_lines):
            if not line:
                continue
            f = line.split("\t")
            surface = f[0] if len(f) > 0 else ""
            lid = int(f[2]) if len(f) > 2 and f[2] else None
            mid = int(f[3]) if len(f) > 3 and f[3] else None
            gid = int(f[4]) if len(f) > 4 and f[4] else None
            flags = f[5] if len(f) > 5 else ""
            morph_code = self._morph.get(mid, "") if mid is not None else ""
            lex_e = self.lex.get(lid) if lid is not None else None
            strongs = lex_e.strongs if lex_e else ""
            lex_pos = lex_e.pos if lex_e else None
            if layer == "hb":
                cpos = hebrew_coarse_pos(morph_code, lex_pos, strongs)
            else:
                cpos = greek_coarse_pos(morph_code, lex_pos, strongs)
            role = role_for_pos(cpos, strongs)
            g_terms = set(lex_e.gloss_terms) if lex_e else set()
            if gid is not None:
                gt = self._gloss_tbl.get(gid)
                if gt:
                    g_terms.update(extract_gloss_terms(gt, max_lines=1))
            skel = lex_e.skeleton if lex_e and lex_e.skeleton else (
                hebrew_skeleton(surface) if layer == "hb" else greek_skeleton(surface)
            )
            in_na = True if layer != "gnt" else (flags == "" or "N" in flags)
            words.append(
                OrigWord(
                    hk=hk,
                    layer=layer,
                    orig_pos=pos,
                    verse_id=vid,
                    surface=surface,
                    lex_id=lid,
                    strongs=strongs,
                    coarse_pos=cpos,
                    role=role,
                    gloss_terms=frozenset(g_terms),
                    skeleton=skel,
                    gnt_in_na=in_na,
                )
            )
        self._verse_cache[vid] = words
        return words

    def target_layer(self, bible_code: str, hk: int) -> str | None:
        """Select the canonical original-language layer ('hb' | 'gnt' | 'lxx') for `(bible_code, hk)`."""
        t = hk_testament(hk)
        if t == "nt":
            return "gnt" if ("gnt", hk) in self.hk_to_vids else None
        if t == "ap" or bible_code in LXX_OT_BIBLES:
            return "lxx" if ("lxx", hk) in self.hk_to_vids else None
        # Standard MT-based OT translation
        if ("hb", hk) in self.hk_to_vids:
            return "hb"
        if ("lxx", hk) in self.hk_to_vids:
            return "lxx"
        return None

    def _assign_merged_hks(self, vid: int, words: list[OrigWord], hks: list[int]) -> list[OrigWord]:
        """When one original verse (e.g. Swete `Ps.22.1`) spans multiple `hk`s (e.g. `[Ps.23.0, Ps.23.1]`),
        assign each word its exact `hk` by finding the optimal monotone split against the Hebrew `hb`
        verses for those `hk`s (falling back to proportional word-count split)."""
        if len(hks) <= 1 or not words:
            return words
        cache_key = (vid, tuple(hks))
        assigned = self._split_cache.get(cache_key)
        if assigned is None:
            n = len(words)
            # Gather Hebrew gloss & skeleton sets per hk (when available)
            hb_sets: list[tuple[set[str], list[str], int]] = []
            has_hb = True
            for hk in hks:
                hw = self.words_for_layer_hk("hb", hk)
                if not hw:
                    has_hb = False
                    break
                terms: set[str] = set()
                skels: list[str] = []
                for w in hw:
                    terms.update(w.gloss_terms)
                    if w.skeleton and len(w.skeleton) >= 2:
                        skels.append(w.skeleton)
                hb_sets.append((terms, skels, max(1, len(hw))))

            if has_hb and len(hks) == 2:
                from text_spans import skeleton_sim
                t0, sk0, n0 = hb_sets[0]
                t1, sk1, n1 = hb_sets[1]
                # Precompute per-word affinity for hk0 vs hk1
                aff0 = [0.0] * n
                aff1 = [0.0] * n
                for i, w in enumerate(words):
                    if w.gloss_terms & t0:
                        aff0[i] += 2.0
                    if w.gloss_terms & t1:
                        aff1[i] += 2.0
                    if w.skeleton and len(w.skeleton) >= 2:
                        if any(skeleton_sim(w.skeleton, s) >= 0.8 for s in sk0):
                            aff0[i] += 2.5
                        if any(skeleton_sim(w.skeleton, s) >= 0.8 for s in sk1):
                            aff1[i] += 2.5
                prior_k = max(1, min(n - 1, round(n * n0 / (n0 + n1))))
                best_k, best_sc = prior_k, -1e9
                for k in range(1, n):
                    sc = sum(aff0[:k]) + sum(aff1[k:]) - 0.15 * abs(k - prior_k)
                    # Bonus when word k starts with an uppercase letter (e.g. Psalm v.1 opening after title)
                    if words[k].surface and words[k].surface[0].isupper():
                        sc += 0.6
                    if sc > best_sc:
                        best_sc = sc
                        best_k = k
                assigned = [hks[0]] * best_k + [hks[1]] * (n - best_k)
            else:
                # Proportional fallback for >= 2 hks without hb
                weights = [hb_sets[i][2] for i in range(len(hks))] if has_hb else [1] * len(hks)
                tot_w = sum(weights)
                assigned = []
                acc = 0
                for idx, wgt in enumerate(weights):
                    end = n if idx == len(weights) - 1 else max(acc, min(n, round(n * sum(weights[:idx + 1]) / tot_w)))
                    assigned.extend([hks[idx]] * (end - acc))
                    acc = end
                while len(assigned) < n:
                    assigned.append(hks[-1])
            self._split_cache[cache_key] = assigned

        return [
            OrigWord(
                hk=assigned[i], layer=w.layer, orig_pos=w.orig_pos, verse_id=w.verse_id,
                surface=w.surface, lex_id=w.lex_id, strongs=w.strongs,
                coarse_pos=w.coarse_pos, role=w.role, gloss_terms=w.gloss_terms,
                skeleton=w.skeleton, gnt_in_na=w.gnt_in_na,
            )
            for i, w in enumerate(words)
        ]

    def words_for_hks(self, bible_code: str, hks: list[int]) -> list[OrigWord]:
        """Return ordered `OrigWord` tokens covering all `hks` of a passage, splitting
        merged original verses (e.g. Swete `Ps.22.1` spanning `[Ps.23.0, Ps.23.1]`) so every
        word carries its exact `hk`."""
        # Group requested hks by (layer, vid) in reading order
        vid_order: list[tuple[str, int]] = []
        vid_hks: dict[tuple[str, int], list[int]] = {}
        for hk in hks:
            layer = self.target_layer(bible_code, hk)
            if layer is None:
                continue
            for vid in self.hk_to_vids.get((layer, hk), ()):
                k = (layer, vid)
                if k not in vid_hks:
                    vid_order.append(k)
                    vid_hks[k] = [hk]
                elif hk not in vid_hks[k]:
                    vid_hks[k].append(hk)

        out: list[OrigWord] = []
        for layer, vid in vid_order:
            uhks = vid_hks[(layer, vid)]
            words = self._decode_verse(vid, uhks[0])
            if len(uhks) > 1:
                words = self._assign_merged_hks(vid, words, uhks)
            out.extend(words)
        return out

    def words_for_layer_hk(self, layer: str, hk: int) -> list[OrigWord]:
        """Return `OrigWord` tokens for an explicit `(layer, hk)` pair."""
        out: list[OrigWord] = []
        for vid in self.hk_to_vids.get((layer, hk), ()):
            out.extend(self._decode_verse(vid, hk))
        return out
