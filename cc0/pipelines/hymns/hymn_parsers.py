"""Source parsers for the hymn producer: CCEL ThML `<hymn>` markup and EEBO/Evans-TCP TEI psalters.

Each parser yields "raw hymns": plain dicts that hymns.py turns into §22 records. Standard library only, Python 3.9.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Dict, Iterator, List, Optional, Tuple

from hymnlib import clean, extract_scripture_refs, osis_from_attr, roman, strip_line_end, to_roman

TEI = "{http://www.tei-c.org/ns/1.0}"
CC0 = "creativecommons.org/publicdomain/zero/1.0"
REFRAIN_TYPES = {"refrain": "refrain", "chorus": "chorus", "doxology": "doxology", "amen": "amen"}
SECTION_SKIP = re.compile(r"^(index|indexes|indices|title ?page|preface|contents|table of contents|addendum)", re.I)


class SourceError(Exception):
    pass


def text_of(node: Optional[ET.Element], skip: Tuple[str, ...] = ("note", "index", "pb")) -> str:
    if node is None:
        return ""
    out: List[str] = []

    def walk(n: ET.Element) -> None:
        tag = n.tag.rsplit("}", 1)[-1]
        if tag in skip:
            out.append(n.tail or "")
            return
        if tag == "br":
            out.append(" ")
        out.append(n.text or "")
        for c in n:
            walk(c)
        out.append(n.tail or "")

    out.append(node.text or "")
    for c in node:
        walk(c)
    return clean("".join(out))


# --------------------------------------------------------------------------------------------- CCEL ThML


def ccel_rights(root: ET.Element) -> Tuple[str, Optional[int]]:
    """DC.Rights and the print source's year (the first four-digit year in <published>: the printing; a later
    facsimile or reprint year follows it), for the rights gate."""
    rights = clean(text_of(root.find(".//DC.Rights")))
    pub = text_of(root.find(".//printSourceInfo/published"))
    years = [int(y) for y in re.findall(r"\b(1[5-9]\d\d)\b", pub)]
    return rights, (years[0] if years else None)


def _indent(cls: Optional[str]) -> int:
    m = re.fullmatch(r"t(\d+)", cls or "")
    return min(int(m.group(1)), 4) if m else 0


HEAD_NUMBER = re.compile(r"^(?:hymn|psalm|song|ps\.?)?\s*([0-9]+|[IVXLCDM]+)\.?$", re.I)


def _is_number_only(s: str) -> bool:
    return bool(HEAD_NUMBER.match(clean(s)))


def _title_text(s: str) -> str:
    s = clean(s)
    s = re.sub(r"^(?:hymn\s+)?([0-9]+|[IVXLCDM]+)\.\s*", "", s, flags=re.I)
    return s.strip(" .")


def parse_ccel(path: str, cfg: Dict) -> Tuple[Dict, List[Dict]]:
    """Read one CCEL ThML file. cfg: select (div attribute n to keep), number (n|seq|psalm-title), book_prefix,
    pages (bool), tier, tune_from_p (bool)."""
    root = ET.parse(path).getroot()
    rights, year = ccel_rights(root)
    info = {"rights": rights, "print_year": year}
    body = root.find(".//ThML.body")
    if body is None:
        raise SourceError("%s: no ThML.body" % path)
    # how many hymns each div holds, to find a hymn's section (its nearest div holding two or more)
    counts: Dict[int, int] = {}

    def count(n: ET.Element) -> int:
        c = 1 if n.tag == "hymn" else 0
        for ch in n:
            c += count(ch)
        counts[id(n)] = c
        return c

    count(body)
    raws: List[Dict] = []
    state = {"page": None}
    select = cfg.get("select")

    def walk(n: ET.Element, divs: List[ET.Element], selected: bool) -> None:
        if n.tag == "pb":
            state["page"] = n.get("n")
            return
        if n.tag.startswith("div"):
            if select and n.get("n") == select:
                selected = True
            title = n.get("title") or ""
            if SECTION_SKIP.match(title) and not (select and selected):
                if not (select and n.get("n") == select):
                    return
            divs = divs + [n]
        if n.tag == "hymn":
            if selected or not select:
                raws.append(_ccel_hymn(n, divs, counts, state["page"], cfg))
            return
        for ch in n:
            walk(ch, divs, selected)

    walk(body, [], False)
    return info, [r for r in raws if r is not None]


def _ccel_hymn(h: ET.Element, divs: List[ET.Element], counts: Dict[int, int], page: Optional[str], cfg: Dict) -> Optional[Dict]:
    if not h.get("n") and any(re.match(r"introduction", d.get("title") or "", re.I) for d in divs):
        return None     # verse quoted in an editor's introduction (Neale's Greek), not a numbered hymn
    section = None
    book = None
    for d in reversed(divs):
        wrapper = counts.get(id(d), 0) == 1 and (d.get("type") or d.get("class") or "").lower() in ("hymn", "psalm", "song", "")
        if section is None and not wrapper and not (cfg.get("select") and d.get("n") == cfg.get("select")):
            section = clean(d.get("title") or d.get("shorttitle") or "") or None
        if book is None and (d.get("type") or "").lower() == "book":
            book = d.get("n")
    head = {k: text_of(h.find(k)) for k in ("h2", "h3", "h4", "h5", "argument", "meter", "author", "source")}
    stanzas: List[Dict] = []
    refs: List[Tuple[str, str, Optional[Dict]]] = []
    for sr in list(h.findall("scripRef")) + list(h.findall("scripCom")):
        for o in osis_from_attr(sr.get("osisRef")):
            refs.append((o, clean(sr.get("passage") or text_of(sr)), None))
    for v in h.iter("verse"):
        kind = REFRAIN_TYPES.get((v.get("type") or "").lower(), "stanza")
        n = clean(v.get("n") or "") or str(len([s for s in stanzas if s["kind"] == "stanza"]) + 1)
        cur = {"n": n, "kind": kind, "lines": []}
        for el in v:
            if el.tag == "scripRef":
                for o in osis_from_attr(el.get("osisRef")):
                    refs.append((o, clean(el.get("passage") or text_of(el)), {"stanza": cur["n"], "line": len(cur["lines"]) + 1}))
                continue
            if el.tag != "l":
                continue
            cls = el.get("class")
            t = text_of(el)
            if cls in ("versehead", "vn", "vno"):
                r = roman(t.strip(" .")) or (int(t.strip(" .")) if t.strip(" .").isdigit() else None)
                if cur["lines"]:
                    stanzas.append(cur)
                cur = {"n": str(r) if r else t, "kind": "stanza", "lines": []}
                continue
            for sr in el.iter("scripRef"):
                for o in osis_from_attr(sr.get("osisRef")):
                    refs.append((o, clean(sr.get("passage") or text_of(sr)), {"stanza": cur["n"], "line": len(cur["lines"]) + 1}))
            if not t:
                continue
            line: Dict = {"text": t}
            ind = _indent(cls)
            if ind:
                line["indent"] = ind
            cur["lines"].append(line)
        if cur["lines"]:
            # a stanza number printed at the start of its first line ("1 Now the crucible is breaking;")
            first = cur["lines"][0]["text"]
            m = re.match(r"^(\d+)\.?\s+(\S.*)$", first)
            if m and m.group(1) == cur["n"]:
                cur["lines"][0]["text"] = m.group(2)
            stanzas.append(cur)
    if not stanzas:
        return None
    attr_title = clean(h.get("title") or "")
    first_line = clean(h.get("firstline") or "") or strip_line_end(stanzas[0]["lines"][0]["text"])
    title = None
    for cand in (head["h5"], attr_title, head["argument"], head["h3"], head["h4"], head["h2"]):
        t = _title_text(cand) if cand else ""
        if t and not _is_number_only(cand) and not re.match(r"^(by|tr\.)\s", t, re.I) and not re.fullmatch(r"psalm \d+.*", t, re.I):
            title = t
            break
    tunes: List[str] = []
    if cfg.get("tune_from_p"):
        for p in h.findall("p"):
            t = text_of(p)
            if t.endswith(":") and len(t) < 40:
                tunes.append(t.rstrip(":").strip())
                break
    for tn in h.findall("tune"):
        t = text_of(tn)
        if t and not re.search(r"\d", t):
            tunes.append(t)
    return {
        "n_attr": clean(h.get("n") or ""), "attr_title": attr_title, "head": head, "title": title or first_line,
        "first_line": first_line, "section": section, "book": book, "page": page if cfg.get("pages", True) else None,
        "meter": head["meter"] or None, "author": head["author"] or None, "tunes": tunes, "refs": refs,
        "stanzas": stanzas,
    }


def ccel_numbers(raws: List[Dict], cfg: Dict) -> None:
    """Assign each raw hymn its printed number (a string), unique within the hymnal."""
    mode = cfg.get("number", "n")
    seen: Dict[str, int] = {}
    psalm_versions: Dict[str, int] = {}
    for i, r in enumerate(raws, 1):
        num = None
        if mode == "psalm-title":
            m = re.search(r"psalm\s+(\d+)", r["attr_title"] or r["head"].get("h3") or "", re.I)
            if m:
                ps = m.group(1)
                psalm_versions[ps] = psalm_versions.get(ps, 0) + 1
                num = ps if psalm_versions[ps] == 1 else "%s.%d" % (ps, psalm_versions[ps])
        elif mode == "n":
            m = re.search(r"([0-9]+[a-z]?)$", r["n_attr"])
            if m and m.group(1).lstrip("0"):
                num = m.group(1).lstrip("0")
            else:
                for k in ("h3", "h4", "h2"):
                    hm = re.match(r"^(?:hymn|song)?\s*([0-9]+|[IVXLCDM]+)\b", r["head"].get(k) or "", re.I)
                    if hm:
                        g = hm.group(1)
                        num = g if g.isdigit() else str(roman(g) or g)
                        break
        if num is None:
            num = str(i)
        if cfg.get("book_prefix") and r.get("book"):
            b = r["book"]
            num = "%s.%s" % (b.upper() if roman(b) else to_roman(int(b)) if b.isdigit() else b, num)
        if num in seen:
            seen[num] += 1
            num = "%s.%d" % (num, seen[num])
        else:
            seen[num] = 1
        r["number"] = num


# --------------------------------------------------------------------------------------------- TCP TEI psalters


def _t(n: ET.Element) -> str:
    return n.tag.rsplit("}", 1)[-1]


def tei_inline(node: ET.Element, milestones: List[str]) -> str:
    out: List[str] = [node.text or ""]
    for c in node:
        name = _t(c)
        if name in ("note", "pb", "fw", "figure"):
            pass
        elif name == "label" and c.get("type") == "milestone":
            milestones.append(clean("".join(c.itertext())).replace("verse", "").strip())
        elif name == "gap":
            if c.get("reason") != "music":     # the singing notes printed with the words: not text
                out.append("[…]")
        elif name == "lb":
            out.append("" if c.get("break") == "no" else " ")
        elif name == "g" and (c.get("ref") or "").endswith(":EOLhyphen"):
            pass
        elif name == "choice":
            pref = next((x for x in c if _t(x) in ("orig", "sic", "abbr")), None)
            if pref is not None:
                out.append(tei_inline(pref, milestones))
        else:
            out.append(tei_inline(c, milestones))
        out.append(c.tail or "")
    return "".join(out)


def tei_check_cc0(root: ET.Element, path: str) -> None:
    avail = root.find(TEI + "teiHeader/" + TEI + "fileDesc/" + TEI + "publicationStmt/" + TEI + "availability")
    if avail is None or not any(CC0 in (n.get("target") or "") for n in avail.iter()):
        raise SourceError("%s: no explicit TCP CC0 dedication in the TEI header" % path)


def parse_tcp_psalter(path: str, cfg: Dict) -> Tuple[Dict, List[Dict]]:
    """A TCP psalter: div[type=psalm] (n = the psalm), optional div[type=version] inside; div[type=song] after."""
    root = ET.parse(path).getroot()
    tei_check_cc0(root, path)
    text = root.find(TEI + "text")
    raws: List[Dict] = []
    state = {"page": None, "songs": 0, "first_pb": None, "lines": 0}

    def see_pb(n: Optional[str]) -> None:
        state["page"] = n
        if state["first_pb"] is None and state["lines"] == 0:
            state["first_pb"] = n

    def stanzas_of(div: ET.Element) -> List[Dict]:
        out: List[Dict] = []
        loose: List[Dict] = []
        loose_n: List[Optional[str]] = [None]

        def flush_loose() -> None:
            if loose:
                out.append({"n": loose_n[0] or str(len(out) + 1), "kind": "stanza", "lines": list(loose)})
                loose.clear()

        def lines_of(container: ET.Element, sink: List[Dict], split: bool) -> None:
            for c in container:
                name = _t(c)
                if name == "pb":
                    see_pb(c.get("n"))
                elif name == "l":
                    ms: List[str] = []
                    t = clean(tei_inline(c, ms))
                    if split and ms:
                        flush_loose()
                        loose_n[0] = ms[0]
                    if t:
                        sink.append({"text": t})
                        state["lines"] += 1
                elif name in ("div",):
                    continue
                elif name not in ("head", "lg", "note", "trailer", "p", "argument", "epigraph"):
                    lines_of(c, sink, split)

        for c in div:
            name = _t(c)
            if name == "lg":
                flush_loose()
                lines: List[Dict] = []
                lines_of(c, lines, False)
                if lines:
                    out.append({"n": str(len(out) + 1), "kind": "stanza", "lines": lines})
            elif name == "l":
                ms: List[str] = []
                t = clean(tei_inline(c, ms))
                if ms:
                    flush_loose()
                    loose_n[0] = ms[0]
                if t:
                    loose.append({"text": t})
                    state["lines"] += 1
            elif name == "div" and (c.get("type") or "").lower() == "part":
                flush_loose()
                out.extend(stanzas_of(c))
            elif name == "pb":
                see_pb(c.get("n"))
        flush_loose()
        # renumber stanzas in order unless milestones gave them
        if not any(s["n"] != str(i) for i, s in enumerate(out, 1)):
            for i, s in enumerate(out, 1):
                s["n"] = str(i)
        return out

    def head_of(div: ET.Element) -> str:
        h = div.find(TEI + "head")
        return clean(tei_inline(h, [])) if h is not None else ""

    def emit(div: ET.Element, number: str, kind: str, psalm: Optional[int], heading: str) -> None:
        before = state["page"]
        state["first_pb"], state["lines"] = None, 0
        st = stanzas_of(div)
        page = state["first_pb"] or before
        if not st:
            return
        refs = [(o, heading, None) for o in extract_scripture_refs(heading)] if heading and psalm is None else []
        for stz in st:
            m = re.match(r"^(\d+)\.?\s+(\S.*)$", stz["lines"][0]["text"])
            if m and m.group(1) == stz["n"]:
                stz["lines"][0]["text"] = m.group(2)
        raws.append({"number": number, "kind": kind, "psalm": psalm, "title": heading, "page": page, "refs": refs,
                     "first_line": strip_line_end(st[0]["lines"][0]["text"]), "stanzas": st})

    def walk(n: ET.Element) -> None:
        name = _t(n)
        if name == "pb":
            state["page"] = n.get("n")
            return
        if name == "div":
            typ = (n.get("type") or "").lower()
            if typ == "psalm" and (n.get("n") or "").isdigit():
                ps = int(n.get("n"))
                versions = [c for c in n if _t(c) == "div" and (c.get("type") or "").lower() == "version"]
                if versions:
                    for i, v in enumerate(versions, 1):
                        emit(v, str(ps) if i == 1 else "%d.%d" % (ps, i), "psalm", ps, head_of(v) or head_of(n))
                else:
                    emit(n, str(ps), "psalm", ps, head_of(n))
                return
            if typ in ("song", "hymn") and cfg.get("songs", True):
                state["songs"] += 1
                num = n.get("n") or ""
                psalter = cfg.get("kind") == "psalm"
                if num.isdigit() and not psalter:
                    number = num
                elif num.isdigit():
                    number = "%s.%s" % (typ, num)
                elif typ == "hymn" and not psalter:
                    state["hymns"] = state.get("hymns", 0) + 1
                    number = "hymn.%d" % state["hymns"]
                else:
                    number = "song.%d" % (state["songs"] - state.get("hymns", 0))
                emit(n, number, "song" if number.startswith("song.") or psalter else "hymn", None, head_of(n))
                return
            if typ in ("prayer", "index", "title_page", "license", "errata", "preface", "to_the_reader", "table_of_contents"):
                return
        for c in n:
            walk(c)

    walk(text)
    return {"rights": "CC0 1.0 (TCP)", "print_year": cfg.get("year")}, raws


# --------------------------------------------------------------------------------------------- Project Gutenberg HTML

import html as _html
from html.parser import HTMLParser

VOID = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "wbr"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: Dict[str, str], parent: Optional["Node"]):
        self.tag, self.attrs, self.children, self.parent = tag, attrs, [], parent

    def cls(self) -> List[str]:
        return (self.attrs.get("class") or "").split()

    def text(self, skip_cls: Tuple[str, ...] = ("pagenum", "xnum", "vn")) -> str:
        out: List[str] = []
        for c in self.children:
            if isinstance(c, str):
                out.append(c)
            elif c.tag == "br":
                out.append(" ")
            elif not set(c.cls()) & set(skip_cls) and c.tag not in ("script", "style"):
                out.append(c.text(skip_cls))
        return "".join(out)

    def find_all(self, pred) -> Iterator["Node"]:
        for c in self.children:
            if isinstance(c, Node):
                if pred(c):
                    yield c
                yield from c.find_all(pred)

    def first(self, pred) -> Optional["Node"]:
        return next(self.find_all(pred), None)


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag, {k: v or "" for k, v in attrs}, self.cur)
        self.cur.children.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, {k: v or "" for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


def parse_html(path: str) -> Node:
    b = _Builder()
    with open(path, encoding="utf-8", errors="replace") as f:
        b.feed(f.read())
    return b.root


METER_TAIL = re.compile(r"((?:\d+s?,?\s*(?:&amp;|&|and)?\s*)+(?:\s*(?:D|M|P\. ?M|lines?|double|peculiar)\.?)*|[CLS]\.\s*[PM]\.\s*(?:[MD]\.?)?\s*(?:D\.?|Double\.?)?|P\.\s*M\.|H\.\s*M\.|7s\.\s*M\.)\s*\.?$", re.I)
SKIP_SECTION = re.compile(r"^(preface|contents|index|general index|particular index|table)", re.I)


def _lines_of(container: Node, line_cls: Dict[str, int]) -> List[Dict]:
    out = []
    for c in container.find_all(lambda n: bool(set(n.cls()) & set(line_cls)) or (n.tag == "div" and "verse" in n.cls() and any(x.startswith("indent") for x in n.cls()))):
        t = clean(c.text())
        if not t:
            continue
        ind = 0
        for k in c.cls():
            if k in line_cls:
                ind = line_cls[k]
            m = re.fullmatch(r"indent(\d+)", k)
            if m:
                ind = int(m.group(1)) // 2
        line: Dict = {"text": t}
        if ind:
            line["indent"] = ind
        out.append(line)
    return out


def _strip_stanza_no(st: Dict) -> None:
    m = re.match(r"^(\d+)\.?\s+(\S.*)$", st["lines"][0]["text"])
    if m:
        st["n"] = m.group(1)
        st["lines"][0]["text"] = m.group(2)


def parse_pg_html(path: str, cfg: Dict) -> Tuple[Dict, List[Dict]]:
    """Project Gutenberg HTML hymnals. cfg['layout']: 'hymn-div' (div.hymn > h3, p.argument, div.verse > p|div.l/t,
    p.author or h3 span.sc) or 'poetry' (h3 number, p.meter, div.poetry-container > div.stanza > div.verse indentN,
    p.right author)."""
    root = parse_html(path)
    body = root.first(lambda n: n.tag == "body") or root
    raws: List[Dict] = []
    section = None
    started = cfg.get("start_after") is None
    flat: List[Node] = list(body.find_all(lambda n: n.tag in ("h2", "h3", "h4") or "hymn" in n.cls() or "poetry-container" in n.cls() or "meter" in n.cls() or "right" in n.cls()))
    if cfg.get("layout") == "hymn-div":
        for n in flat:
            if n.tag == "h2":
                t = clean(n.text())
                skip = SKIP_SECTION.match(t) or t.upper().rstrip(".") in [x.upper() for x in cfg.get("skip_sections", [])]
                section = None if skip else t.rstrip(".")
            elif "hymn" in n.cls() and n.tag == "div":
                h3 = n.first(lambda x: x.tag == "h3")
                if h3 is None:
                    continue
                num_el = h3.first(lambda x: "num" in x.cls())
                head = clean(h3.text(("pagenum", "num", "meter", "sc")))
                number = clean(num_el.text()) if num_el else None
                if not number:
                    m = re.match(r"^(\d+)\.?\s*", clean(h3.text(("pagenum",))))
                    number = m.group(1) if m else str(len(raws) + 1)
                    head = re.sub(r"^\d+\.?\s*", "", head)
                meter_el = h3.first(lambda x: "meter" in x.cls())
                meter_txt = clean(meter_el.text()) if meter_el else None
                tunes: List[str] = []
                if not meter_txt and head:
                    m = METER_TAIL.search(head)
                    if m and m.start() > 0:
                        meter_txt = m.group(0).strip(" .") + ("." if m.group(0).strip().endswith(".") else "")
                        head = head[: m.start()].strip(" .,")
                    if head and not re.fullmatch(r"(gloria patri|doxology|chant|anthem)\.?", head, re.I):
                        tunes = [head]
                sc = h3.first(lambda x: "sc" in x.cls())
                arg = n.first(lambda x: "argument" in x.cls())
                arg_t = clean(arg.text()) if arg else ""
                au = n.first(lambda x: "author" in x.cls())
                author = clean(au.text()) if au else (clean(sc.text()) if sc else None)
                refs = []
                for ref_el in n.find_all(lambda x: "scripRef" in x.cls()):
                    for o in extract_scripture_refs(clean(ref_el.text())):
                        refs.append((o, clean(ref_el.text()), None))
                if arg is not None:
                    for i_el in arg.find_all(lambda x: x.tag == "i"):
                        for o in extract_scripture_refs(clean(i_el.text())):
                            refs.append((o, clean(i_el.text()), None))
                stanzas = []
                for v in n.find_all(lambda x: x.tag == "div" and "verse" in x.cls()):
                    lines = _lines_of(v, {"l": 0, "t": 1, "t2": 2, "t3": 3, "t4": 4, "tw": 0, "tr": 0, "tb": 0})
                    if not lines:
                        continue
                    vn = v.first(lambda x: "vn" in x.cls())
                    st = {"n": clean(vn.text()) if vn else str(sum(1 for x in stanzas if x["kind"] == "stanza") + 1), "kind": "chorus" if "chorus" in v.cls() else "stanza", "lines": lines}
                    cm = re.match(r"^(?:CHO(?:RUS)?|REF(?:RAIN)?)\.?\s*[-—–:]*\s*(\S.*)$", lines[0]["text"])
                    if cm:
                        st["kind"] = "chorus"
                        st["n"] = "C%d" % (sum(1 for x in stanzas if x["kind"] == "chorus") + 1)
                        lines[0]["text"] = cm.group(1)
                        stanzas.append(st)
                        continue
                    if not vn:
                        m = re.match(r"^(\d+)\s+(\S.*)$", lines[0]["text"])
                        if m and int(m.group(1)) == sum(1 for x in stanzas if x["kind"] == "stanza") + 1:
                            lines[0]["text"] = m.group(2)
                            st["n"] = m.group(1)
                    stanzas.append(st)
                if not stanzas:
                    continue
                title = arg_t if arg_t and not re.fullmatch(r"(\(\d+\)\s*)?(psalm|ps\.)\s*\d+\.?", arg_t, re.I) else None
                raws.append({"number": number, "title": re.sub(r"^\(\d+\)\s*", "", title) if title else None,
                             "first_line": strip_line_end(stanzas[0]["lines"][0]["text"]), "section": section,
                             "meter": meter_txt, "author": author, "tunes": tunes, "refs": refs, "stanzas": stanzas, "page": None})
    elif cfg.get("layout") == "poetry":
        cur: Optional[Dict] = None
        for n in flat:
            if n.tag == "h2":
                t = clean(n.text())
                if cfg.get("start_after") and t.upper() == cfg["start_after"].upper():
                    started = True
                    continue
                if started:
                    section = None if SKIP_SECTION.match(t) else t.rstrip(".").title() if t.isupper() else t.rstrip(".")
            elif not started:
                continue
            elif n.tag in ("h3", "h4") and (n.attrs.get("id") or "").startswith("hymn_") and re.fullmatch(r"\d+[a-z]?", clean(n.text())):
                cur = {"number": clean(n.text()), "title": None, "section": section, "meter": None, "author": None,
                       "tunes": [], "refs": [], "stanzas": [], "page": None}
                raws.append(cur)
            elif cur is None:
                continue
            elif "meter" in n.cls() and n.tag == "p":
                cur["meter"] = clean(n.text())
            elif "poetry-container" in n.cls():
                for s_el in n.find_all(lambda x: "stanza" in x.cls()):
                    lines = _lines_of(s_el, {})
                    if lines:
                        st = {"n": str(len(cur["stanzas"]) + 1), "kind": "stanza", "lines": lines}
                        if cur["stanzas"]:
                            _strip_stanza_no(st)
                        cur["stanzas"].append(st)
            elif "right" in n.cls() and n.tag == "p" and cur["author"] is None and cur["stanzas"]:
                cur["author"] = clean(n.text())
        raws = [r for r in raws if r["stanzas"]]
        for r in raws:
            r["first_line"] = strip_line_end(r["stanzas"][0]["lines"][0]["text"])
    else:
        raise SourceError("%s: unknown Gutenberg layout %r" % (path, cfg.get("layout")))
    return {"rights": "Public domain in the USA (Project Gutenberg)", "print_year": cfg.get("print_year")}, raws
