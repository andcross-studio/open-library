#!/usr/bin/env python3
"""tools/hymns: the hymnal producer (content contract §22, `andcross-hymns/1`).

  fetch   download every pinned source in sources.json into --sources-dir and check its sha256
  build   parse the sources and write the `hymns` file collection's points (hymns.points.jsonl) plus a summary:
          one `hymnal:<slug>` resource per hymnal (a header + one `hymn` record per printing), `hymntexts:index`
          (one `hymntext` per text, deduped across hymnals) and `crossrefs:hymns` (one `hymn_ref` per scripture place)

Release with tools/content-release (build --from-file hymns=OUT/hymns.points.jsonl). This tool only stages;
it never loads anything. Standard library only, Python 3.9. Run with `python3 -I`.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import hashlib
import json
import os
import re
import sys
import urllib.request
from typing import Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from hymnlib import Scripture, clean, first_line_key, meter, number_spoken, pron_spans, slug, strip_line_end  # noqa: E402
from hymn_parsers import SourceError, ccel_numbers, parse_ccel, parse_pg_html, parse_tcp_psalter  # noqa: E402

SOURCES = os.path.join(HERE, "sources.json")
CORRECTIONS = os.path.join(HERE, "corrections")
FORMAT = "andcross-hymns/1"
USER_AGENT = "andcross-content-producer/1 (public-domain hymnal ingest)"
RIGHTS_YEAR_LIMIT = 1930
TIER_ORDER = {"paraphrase": 0, "quote": 1, "allusion": 2, "theme": 3}
USE_OPEN = {"tts_allowed": True, "ai_allowed": True, "display_in_ai_results": True}
CREDITS = {   # one credit line per source family; a provider without one fails the build
    "ccel": "Text from the Christian Classics Ethereal Library (public domain).",
    "eebo-tcp": "Text Creation Partnership transcription, CC0 1.0.",
    "evans-tcp": "Text Creation Partnership transcription, CC0 1.0.",
    "gutenberg": "Text from Project Gutenberg (public domain in the USA; printed before 1931).",
}
RIGHTS_STATUSES = ("cleared", "pending")


class HymnError(Exception):
    pass


def load_sources(path: str = SOURCES) -> Dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------------------------------- fetch


def fetch(sources: Dict, sources_dir: str, only: Optional[List[str]] = None) -> List[str]:
    os.makedirs(sources_dir, exist_ok=True)
    problems = []
    for h in sources["hymnals"]:
        if only and h["slug"] not in only:
            continue
        dest = os.path.join(sources_dir, h["file"])
        if not os.path.exists(dest):
            req = urllib.request.Request(h["url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=120) as r, open(dest + ".part", "wb") as f:
                f.write(r.read())
            os.replace(dest + ".part", dest)
        got = sha256_file(dest)
        if got != h["sha256"]:
            problems.append("%s: %s has sha256 %s, pinned %s" % (h["slug"], h["file"], got, h["sha256"]))
    return problems


# --------------------------------------------------------------------------------------------- authors

YEARS = re.compile(r"\(?\b(c\.\s*)?(1[0-9]{3}|[3-9][0-9]{2})\s*[-–]\s*(c\.\s*)?(1[0-9]{3}|[3-9][0-9]{2})\b\)?\.?")


def parse_author(text: Optional[str]) -> List[Dict]:
    """The hymnal's printed ascription -> §22.3 authors[]: name, role, years, printed. Several people separated by
    ';' ("T. Clausnitzer, 1663; C. Winkworth, tr., 1858.") are each their own entry."""
    t = clean(text)
    if ";" in t:
        out: List[Dict] = []
        for part in t.split(";"):
            out.extend(parse_author(part))
        return out
    m = re.match(r"^(.*?),?\s+tr\.,?\s*(.*)$", t)
    if m and m.group(1) and not re.match(r"^(tr\.|trans)", t, re.I):
        got = parse_author(m.group(1) + (", " + m.group(2) if m.group(2) else ""))
        for a in got:
            a["role"] = "translator"
            a["printed"] = t
        return got
    if not t or re.fullmatch(r"(anon\.?|anonymous|unknown)", t, re.I):
        return []
    printed = t
    role = "author"
    m = re.match(r"^(tr\.?,?|trans\.?,?|translated by|transl\.?)\s+", t, re.I)
    if m:
        role, t = "translator", t[m.end():]
    m = re.match(r"^(after|altered from|alt\. from|arr\.? by|paraphrased by)\s+", t, re.I)
    if m:
        role, t = ("alterer" if m.group(1).lower().startswith("alt") else "paraphrast"), t[m.end():]
    t = re.sub(r"^(by)\s+", "", t, flags=re.I).lstrip("*† ")
    t = re.sub(r"(,\s*(a|alt)\.?|\s*[-—]+\s*alt(ered|\.)?)$", "", t)
    years = None
    ym = YEARS.search(t)
    if ym:
        years = "%s%s–%s%s" % (ym.group(1) or "", ym.group(2), ym.group(3) or "", ym.group(4))
        t = t[: ym.start()] + t[ym.end():]
    t = re.sub(r"[,.]?\s*(cir\.|circa|about|born|died|d\.|b\.|†)?\s*\(?\b1[0-9]{3}\)?\.?\s*$", "", t, flags=re.I)
    t = re.sub(r"[\s,.;:]+$", "", t).strip()
    if not t:
        return []
    if t.isupper() and len(t) > 3:
        t = " ".join(w.capitalize() if len(w) > 2 else w for w in t.split())
    out = {"name": t, "role": role, "years": years}
    if printed != t:
        out["printed"] = printed
    return [out]


# --------------------------------------------------------------------------------------------- build


def _section_list(hymns: List[Dict]) -> List[Dict]:
    sections: List[Dict] = []
    for h in hymns:
        title = h.get("section")
        if not title:
            continue
        if not sections or sections[-1]["title"] != title:
            sections.append({"n": str(len(sections) + 1), "title": title, "from": h["number"], "to": h["number"]})
        else:
            sections[-1]["to"] = h["number"]
    return sections


def _refrain(stanzas: List[Dict], header_text: str, chorus_each: bool = False) -> Tuple[List[Dict], List[Dict]]:
    """Refrains stored once (id r1, r2, …, printed once|each) and the refrain_after markers (§22.3). `chorus_each`:
    the hymnal's convention (gospel hymnals) that a chorus printed once, after the first stanza, is sung after every
    stanza."""
    out: List[Dict] = []
    markers: List[Dict] = []
    refrains: Dict[str, str] = {}
    every_rid = None
    every = bool(re.search(r"\bevery (stanza|verse)\b", header_text, re.I))
    if chorus_each and sum(1 for s in stanzas if s["kind"] in ("refrain", "chorus")) == 1:
        every = True
    last_stanza: Optional[str] = None
    for s in stanzas:
        if s["kind"] in ("refrain", "chorus"):
            key = "\n".join(l["text"] for l in s["lines"])
            if key in refrains:      # written out again: one more marker, and the refrain is printed each time
                markers.append({"after": last_stanza, "of": refrains[key]})
                for o in out:
                    if o.get("id") == refrains[key]:
                        o["printed"] = "each"
                continue
            rid = "r%d" % (len(refrains) + 1)
            refrains[key] = rid
            out.append(dict(s, id=rid, printed="once"))
            if every:
                markers.extend({"after": x["n"], "of": rid} for x in out if x["kind"] == "stanza")
                every_rid = rid
            else:
                markers.append({"after": last_stanza, "of": rid})
            continue
        if s["kind"] == "stanza":
            last_stanza = s["n"]
            if every and chorus_each and refrains:      # stanzas after the chorus's one printing sing it too
                markers.append({"after": s["n"], "of": every_rid})
        out.append(s)
    return out, markers


def build_hymnal(h: Dict, src_path: str, scripture: Scripture, licenses: Dict[str, str]) -> Tuple[Dict, List[Dict]]:
    slug_ = h["slug"]
    kind = h.get("kind", "hymn")
    if h["parser"] == "ccel":
        info, raws = parse_ccel(src_path, h)
        low = info["rights"].lower()
        year = h.get("print_year") or info["print_year"]
        if "public domain" not in low:
            raise HymnError("%s: CCEL rights %r is not public domain" % (slug_, info["rights"]))
        if year is None or year > RIGHTS_YEAR_LIMIT:
            raise HymnError("%s: print source year %s is not before %d" % (slug_, year, RIGHTS_YEAR_LIMIT + 1))
        ccel_numbers(raws, h)
    elif h["parser"] == "tcp-psalter":
        info, raws = parse_tcp_psalter(src_path, h)
    elif h["parser"] == "gutenberg-html":
        info, raws = parse_pg_html(src_path, h)
        if not h.get("print_year") or h["print_year"] > RIGHTS_YEAR_LIMIT:
            raise HymnError("%s: Gutenberg print year %s is not before %d" % (slug_, h.get("print_year"), RIGHTS_YEAR_LIMIT + 1))
    else:
        raise HymnError("%s: unknown parser %s" % (slug_, h["parser"]))
    seen_numbers: Dict[str, int] = {}
    for r in raws:      # a number printed twice (a psalm's second version in its own div): 60, 60.2
        n = r["number"]
        if n in seen_numbers:
            seen_numbers[n] += 1
            r["number"] = "%s.%d" % (n, seen_numbers[n])
            while r["number"] in seen_numbers:
                seen_numbers[n] += 1
                r["number"] = "%s.%d" % (n, seen_numbers[n])
        seen_numbers.setdefault(r["number"], 1)
    hymnal_id = "hymnal:" + slug_
    license_key = h.get("license") or licenses[h["provider"]]
    hymns: List[Dict] = []
    for seq, r in enumerate(raws, 1):
        number = r["number"]
        spoken_kind = "psalm" if kind == "psalm" else ("song" if r.get("kind") == "song" else "hymn")
        stanzas, markers = _refrain(r["stanzas"], " ".join(v for v in (r.get("head") or {}).values() if v), bool(h.get("chorus_each")))
        first_line = strip_line_end(r["first_line"])
        refrain_first = next((strip_line_end(s["lines"][0]["text"]) for s in stanzas if s["kind"] in ("refrain", "chorus")), None)
        authors = parse_author(r.get("author")) or [dict(a) for a in (h.get("default_authors") or [])]
        if h.get("translator") and not any(a["role"] == "translator" for a in authors):
            authors.append(dict(h["translator"]))
        scr: List[Dict] = []
        seen = set()
        tier = h.get("tier", "theme")
        if r.get("psalm"):
            e = scripture.entry("Ps.%d" % r["psalm"], r.get("title") or "Psalm %d" % r["psalm"], "paraphrase", "hymnal")
            if e:
                scr.append(e)
                seen.add(e["osis"])
        for osis, printed, line in r.get("refs") or []:
            if osis in seen:
                continue
            if kind == "psalm" and (re.fullmatch(r"Ps\.\d+", osis) or (line is None and h["parser"] == "tcp-psalter")):
                t = "paraphrase"      # a psalter's psalm, or a canticle it versifies ("The Song of Moses, Exod. 15")
            elif line is not None:
                t = "quote" if tier == "quote" else "allusion"
            else:
                t = tier
            e = scripture.entry(osis, printed, t, "hymnal", line)
            if e:
                scr.append(e)
                seen.add(osis)
        title = clean(r.get("title")) or first_line
        hymns.append({
            "record": "hymn", "format": FORMAT, "resource": hymnal_id,
            "id": "hymn:%s:%s" % (slug_, number), "hymnal": hymnal_id, "number": number,
            "number_spoken": number_spoken(number, spoken_kind),
            "seq": seq, "ref": first_line_key(first_line), "section": None, "section_title": r.get("section"),
            "title": title, "first_line": first_line, "refrain_first_line": refrain_first, "authors": authors,
            "meter": meter(r.get("meter")), "tunes": r.get("tunes") or [], "scripture": scr,
            "stanzas": stanzas, "refrain_after": markers, "page": r.get("page"), "text_id": None,
            "license": license_key, "words_available": True, "copyright": None, "notice_required": False,
            "first_line_quotable": True, "use": dict(USE_OPEN),
        })
    if not hymns:
        raise HymnError("%s: no hymns parsed" % slug_)
    apply_corrections(slug_, hymns)
    if h.get("pron"):            # the pronunciation pilot (§22.3 lines[].pron), hymnal by hymnal
        for x in hymns:
            for st in x["stanzas"]:
                for line in st["lines"]:
                    spans = pron_spans(line["text"])
                    if spans:
                        line["pron"] = spans
    sections = _section_list([{"number": x["number"], "section": x["section_title"]} for x in hymns])
    for x in hymns:
        title = x.pop("section_title")
        x["section"] = next((s["n"] for s in sections if s["title"] == title and
                             hymns.index(x) >= _seq_of(hymns, s["from"]) and hymns.index(x) <= _seq_of(hymns, s["to"])), None)
    known = {c["name"]: c.get("years") for c in (h.get("compilers") or []) + (h.get("default_authors") or [])}
    for x in hymns:
        for a in x["authors"]:
            if not a.get("years") and known.get(a["name"]):
                a["years"] = known[a["name"]]
    header = {
        "record": "hymnal", "format": FORMAT, "resource": hymnal_id, "id": hymnal_id, "seq": 0,
        "title": h["title"], "short_title": h["short_title"], "abbrev": h["abbrev"],
        "compilers": h.get("compilers") or [], "year": h["year"],
        "edition": h.get("edition") or "CCEL ThML %s" % h["id"],
        "place": h.get("place"), "publisher": h.get("publisher"), "language": h.get("language", "en"),
        "numbering": {"scheme": h.get("numbering", "sequential"), "sections": sections}, "topics": [],
        "hymn_count": len(hymns), "size_bytes": None,
        "source": [{"provider": h["provider"], "id": h["id"], "url": h["url"], "sha256": h["sha256"],
                    "rights": info["rights"], "print_year": info.get("print_year")}],
        "license": license_key,
        "credit": CREDITS[h["provider"]],
        "cover": {"title": h["short_title"], "subtitle": None,
                  "author": ", ".join(c["name"] for c in (h.get("compilers") or [])[:2]) or None,
                  "year": h["year"], "shelf": "hymnals"},
    }
    return header, hymns


def apply_corrections(slug_: str, hymns: List[Dict], corrections_dir: Optional[str] = None) -> int:
    """Apply tools/hymns/corrections/<slug>.corrections.jsonl (CC0): each op names a printing and a field, with the
    exact text it replaces. The corrected value is the record's; the original and the change are kept beside it in
    `changes[]` (§22.3). A `before` that no longer matches fails the build (zero silent misses)."""
    path = os.path.join(corrections_dir or CORRECTIONS, slug_ + ".corrections.jsonl")
    if not os.path.exists(path):
        return 0
    by_id = {x["id"]: x for x in hymns}
    n = 0
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            op = json.loads(line)
            x = by_id.get(op["hymn"])
            if x is None:
                raise HymnError("%s:%d: no printing %s" % (path, line_no, op["hymn"]))
            if op["op"] != "retitle" or op["field"] != "title":
                raise HymnError("%s:%d: unknown op %s/%s" % (path, line_no, op["op"], op["field"]))
            if x["title"] != op["before"]:
                raise HymnError("%s:%d: %s title is %r, the op expects %r" % (path, line_no, op["hymn"], x["title"], op["before"]))
            x["title"] = op["after"]
            if op.get("aka"):
                x["aka"] = sorted(set(x.get("aka", [])) | set(op["aka"]))
            x.setdefault("changes", []).append({"field": "title", "before": op["before"], "after": op["after"],
                                                "kind": op["kind"], "note": op["note"]})
            n += 1
    return n


def _seq_of(hymns: List[Dict], number: str) -> int:
    for i, x in enumerate(hymns):
        if x["number"] == number:
            return i
    return -1


def _slug_key(base: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    if len(s) > 56:
        s = s[:56].rsplit("-", 1)[0]
    return s or "untitled"


def load_previous(paths: Optional[List[str]]) -> Dict[str, str]:
    """hymn id -> its released text id, from earlier releases' points (hymns.points.jsonl[.gz]): a text id, once
    released, is never re-derived (§22.4)."""
    out: Dict[str, str] = {}
    for path in paths or []:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as f:
            for line in f:
                p = json.loads(line)["payload"]
                if p.get("record") == "hymntext":
                    for m in p["members"]:
                        out[m["hymn"]] = p["id"]
    return out


def cluster(hymnals: List[Tuple[Dict, List[Dict]]], previous: Optional[Dict[str, str]] = None) -> List[Dict]:
    """§22.4: group printings into texts by normalized first line, authors not conflicting; psalms also by psalm.
    A group holding a printing released before keeps that release's text id."""
    previous = previous or {}
    members: List[Tuple[int, str, Dict, Dict]] = []
    for header, hymns in hymnals:
        for x in hymns:
            members.append((header["year"], header["id"], header, x))
    members.sort(key=lambda m: (m[0], m[1], m[3]["seq"]))
    groups: Dict[str, List[Dict]] = {}
    for year, hid, header, x in members:
        key = x["ref"] or first_line_key(x["title"]) or "untitled-" + x["id"].split(":", 1)[1].replace(":", "-").lower()
        ps = next((s["osis"] for s in x["scripture"] if s["tier"] == "paraphrase" and re.fullmatch(r"Ps\.\d+", s["osis"])), None)
        if ps:
            key += "~ps" + ps.split(".")[1]
        names = {a["name"].split()[-1].lower() for a in x["authors"] if a["role"] in ("author", "paraphrast") and a["name"].split()}
        cands = groups.setdefault(key, [])
        target = None
        for g in cands:
            if not names or not g["names"] or names & g["names"]:
                target = g
                break
        if target is None:
            target = {"names": set(names), "members": [], "first": x, "lang": header["language"]}
            cands.append(target)
        elif names and not target["names"]:
            target["names"] |= names
        target["members"].append((year, hid, x))
    texts: List[Dict] = []
    used: Dict[str, int] = {}
    kept = {g_id: True for g_id in previous.values()}
    pinned: Dict[int, str] = {}
    claims: List[Tuple[int, str, int, Dict]] = []
    for cands in groups.values():
        for g in cands:
            held: Dict[str, int] = {}
            for _, _, x in g["members"]:
                if x["id"] in previous:
                    held[previous[x["id"]]] = held.get(previous[x["id"]], 0) + 1
            for tid_old, count in held.items():
                claims.append((-count, tid_old, len(claims), g))
    for _, tid_old, _, g in sorted(claims, key=lambda c: c[:3]):
        # the group holding most of a released text's printings keeps its id; a split-off group gets a new one
        if id(g) not in pinned and tid_old not in used:
            pinned[id(g)] = tid_old
            used[tid_old] = 1
    for key in sorted(groups):
        cands = groups[key]
        base, _, ps = key.partition("~ps")
        for g in cands:
            if id(g) in pinned:
                tid = pinned[id(g)]
            else:
                tid = "hymntext:" + _slug_key(base) + ("~ps" + ps if ps else "")
                if len(cands) > 1 or tid in kept:
                    who = sorted(g["names"])[0] if g["names"] else "anon"
                    tid += "~" + _slug_key(who)
            if id(g) in pinned:
                pass
            elif tid in used:
                used[tid] += 1
                tid = "%s~%d" % (tid, used[tid])
            else:
                used[tid] = 1
            first = g["first"]
            for _, _, x in g["members"]:
                x["text_id"] = tid
            texts.append({
                "record": "hymntext", "format": FORMAT, "resource": "hymntexts:index", "id": tid,
                "first_line": first["first_line"], "authors": first["authors"], "language": g["lang"],
                "original_text": None, "ref": base,
                "members": [{"hymn": x["id"], "hymnal": hid, "number": x["number"], "year": y} for y, hid, x in g["members"]],
                "stanza_count": max(sum(1 for s in x["stanzas"] if s["kind"] == "stanza") for _, _, x in g["members"]),
            })
    return texts


def crossrefs(hymnals: List[Tuple[Dict, List[Dict]]]) -> List[Dict]:
    out = []
    for header, hymns in hymnals:
        for x in hymns:
            for n, s in enumerate(x["scripture"], 1):
                rec = {"record": "hymn_ref", "format": FORMAT, "resource": "crossrefs:hymns",
                       "id": "hymnref:%s:%s:%d" % (header["id"].split(":", 1)[1], x["number"], n),
                       "hymn": x["id"], "hymnal": header["id"], "number": x["number"], "title": x["title"],
                       "first_line": x["first_line"], "text_id": x["text_id"], "osis": s["osis"], "range": s["range"],
                       "tier": s["tier"], "tier_order": TIER_ORDER[s["tier"]], "year": header["year"]}
                if "hk" in s:
                    rec["from_hk"], rec["to_hk"] = s["hk"][0], s["hk"][1]
                out.append(rec)
    return out


def build(sources: Dict, sources_dir: str, out_dir: str, hub: Optional[List[str]], batch: Optional[int],
          only: Optional[List[str]], previous: Optional[List[str]] = None) -> Dict:
    os.makedirs(out_dir, exist_ok=True)
    scripture = Scripture(hub)
    built: List[Tuple[Dict, List[Dict]]] = []
    for h in sources["hymnals"]:
        if only and h["slug"] not in only:
            continue
        if batch is not None and h.get("batch", 1) > batch:
            continue
        rights = h.get("rights") or {}
        if rights.get("status") not in RIGHTS_STATUSES:
            raise HymnError("%s: no rights status (cleared|pending) in sources.json" % h["slug"])
        if rights["status"] == "pending":     # not released anywhere, nor in the index or the verse lookup
            continue
        if h["provider"] not in CREDITS:
            raise HymnError("%s: no credit line for provider %s" % (h["slug"], h["provider"]))
        path = os.path.join(sources_dir, h["file"])
        if not os.path.exists(path):
            raise HymnError("%s: %s missing (run fetch)" % (h["slug"], path))
        got = sha256_file(path)
        if got != h["sha256"]:
            raise HymnError("%s: %s sha256 %s is not the pinned %s" % (h["slug"], h["file"], got, h["sha256"]))
        try:
            built.append(build_hymnal(h, path, scripture, sources["license_keys"]))
        except SourceError as e:
            raise HymnError(str(e))
    texts = cluster(built, load_previous(previous))
    refs = crossrefs(built)
    points: List[Tuple[str, Dict]] = []
    for header, hymns in built:
        header["size_bytes"] = sum(len(json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) for x in hymns)
        points.append((header["id"], header))
        points.extend((x["id"], x) for x in hymns)
    points.extend((t["id"], t) for t in texts)
    points.extend((r["id"], r) for r in refs)
    points.sort(key=lambda p: p[0])
    for a, b in zip(points, points[1:]):
        if a[0] == b[0]:
            raise HymnError("duplicate point id %s" % a[0])
    out = os.path.join(out_dir, "hymns.points.jsonl")
    total = 0
    with open(out + ".part", "w", encoding="utf-8") as f:
        for pid, payload in points:
            line = json.dumps({"id": pid, "payload": payload}, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            total += len(line.encode("utf-8")) + 1
            f.write(line + "\n")
    os.replace(out + ".part", out)
    summary = {
        "format": "andcross-hymns-summary/1", "built": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hymnals": len(built), "hymns": sum(len(hy) for _, hy in built), "hymntexts": len(texts),
        "shared_texts": sum(1 for t in texts if len({m["hymnal"] for m in t["members"]}) > 1),
        "hymn_refs": len(refs), "points": len(points), "points_bytes": total,
        "line_text_bytes": sum(len(l["text"].encode("utf-8")) for _, hy in built for x in hy for s in x["stanzas"] for l in s["lines"]),
        "lines": sum(len(s["lines"]) for _, hy in built for x in hy for s in x["stanzas"]),
        "with_meter": sum(1 for _, hy in built for x in hy if x["meter"]),
        "with_scripture": sum(1 for _, hy in built for x in hy if x["scripture"]),
        "with_hub_keys": sum(1 for r in refs if "from_hk" in r),
        "unresolved_scripture": sorted(set(scripture.unresolved))[:50],
        "per_hymnal": [{"id": hd["id"], "hymns": len(hy), "bytes": hd["size_bytes"], "sections": len(hd["numbering"]["sections"])} for hd, hy in built],
    }
    with open(os.path.join(out_dir, "hymns.summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--sources-dir", required=True)
    f.add_argument("--only", action="append")
    b = sub.add_parser("build")
    b.add_argument("--sources-dir", required=True)
    b.add_argument("--out-dir", required=True)
    b.add_argument("--hub", action="append", help="verse-hub points or artifacts (versification_hub@vN, versification_hub-kjv@vN)")
    b.add_argument("--batch", type=int, help="build every hymnal of this batch and the ones before it")
    b.add_argument("--previous", action="append", help="earlier releases' hymns.points.jsonl[.gz]: keep their text ids")
    b.add_argument("--only", action="append")
    a = ap.parse_args(argv)
    try:
        src = load_sources()
        if a.cmd == "fetch":
            problems = fetch(src, a.sources_dir, a.only)
            for p in problems:
                print("hymns: %s" % p, file=sys.stderr)
            return 1 if problems else 0
        s = build(src, a.sources_dir, a.out_dir, a.hub, a.batch, a.only, a.previous)
        print(json.dumps({k: v for k, v in s.items() if k != "per_hymnal"}, ensure_ascii=False))
        return 0
    except HymnError as e:
        print("hymns: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
