"""Find an entry in the printed dictionaries: the Internet Archive scans of Lewis & Short (1879)
and Lewis, Elementary Latin Dictionary (1890). Evidence only: used to cite the leaf and page of a
correction and to show reviewers the printed entry; nothing from the scans is committed or shipped.

Each scan comes with its OCR text, a page index (character offsets per physical leaf) and a page
map (the viewer's page `n{k}` → physical leaf → printed page number). A page's first OCR line is
its running guide word ("INTE" in Lewis & Short, "lucubratio" in Lewis 1890), so an entry is
located alphabetically by the guides and confirmed by its headword among the page's words.

    python3 -I pipelines/latin-vulgate/lexicon/scans.py ls interlido     # → page, image URL, OCR snippet
"""

from __future__ import annotations

import bisect
import gzip
import json
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402
from normalize import norm, strip_marks  # noqa: E402

ITEMS = {"ls": "latindictionaryf00andr", "elem": "lewis-an-elementary-latin-dictionary-1890"}
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)?")
_TOKENS: dict[int, set[str]] = {}  # per Page object (pages() is cached, so the objects live on)
_BREAK = re.compile(r"([^\W\d_])-\s+([^\W\d_])")


@dataclass(frozen=True)
class Page:
    n: int  # the viewer's page index: https://archive.org/details/<item>/page/n<n>
    leaf: int  # the physical leaf
    printed: str  # the printed page number
    guide: str  # the running guide word, normalized
    text: str  # the page's OCR text

    def joined(self) -> str:
        """The OCR text with words broken across lines joined again ("lu- culente")."""
        return _BREAK.sub(r"\1\2", self.text)

    def tokens(self) -> set[str]:
        got = _TOKENS.get(id(self))
        if got is None:
            got = _TOKENS[id(self)] = {norm(w) for w in _WORD.findall(self.joined())}
        return got


@dataclass(frozen=True)
class Hit:
    source: str
    page: Page
    confirmed: bool  # the headword itself was found among the page's words
    snippet: str

    @property
    def item(self) -> str:
        return ITEMS[self.source]

    @property
    def viewer(self) -> str:
        return f"https://archive.org/details/{self.item}/page/n{self.page.n}"

    @property
    def image(self) -> str:
        return f"https://archive.org/download/{self.item}/page/n{self.page.n}_w1600.jpg"

    def cite(self) -> str:
        """The evidence string for corrections and overrides."""
        return f"scan {self.item} n{self.page.n} (leaf {self.page.leaf}), p. {self.page.printed}"


@lru_cache(maxsize=2)
def pages(source: str) -> list[Page]:
    """The scan's dictionary pages (printed page numbers only), in order."""
    with gzip.open(fetch.path_of(f"scan-{source}-text"), "rt", encoding="utf-8") as f:
        text = f.read()
    with gzip.open(fetch.path_of(f"scan-{source}-index"), "rt") as f:
        index = json.load(f)
    with open(fetch.path_of(f"scan-{source}-pages"), encoding="utf-8") as f:
        page_map = json.load(f)["pages"]
    out = []
    for n, p in enumerate(page_map):
        if not str(p["pageNumber"]).isdigit():
            continue
        a, b = index[p["leafNum"]][0], index[p["leafNum"]][1]
        body = text[a:b]
        first = body.split("\n", 1)[0]
        out.append(Page(n, p["leafNum"], p["pageNumber"], order_key(first), body))
    return out


def order_key(s: str) -> str:
    """The dictionaries' alphabetical order: marks stripped, lower case, letters only, with i/j
    and u/v kept apart (Lewis & Short 1879 prints J and V as letters of their own)."""
    s = strip_marks(s).casefold().replace("æ", "ae").replace("œ", "oe")
    return re.sub(r"[^a-z]", "", s)


@lru_cache(maxsize=2)
def _spine(source: str) -> tuple[list[int], list[str]]:
    """The pages whose guides form the longest non-decreasing run: OCR noise in a guide ("lOKO",
    a stray letter) drops that page out of the alphabetical search instead of misleading it."""
    gs = [p.guide for p in pages(source)]
    tails: list[str] = []
    tail_idx: list[int] = []
    prev = [-1] * len(gs)
    for i, g in enumerate(gs):
        if not g:
            continue
        k = bisect.bisect_right(tails, g)
        if k == len(tails):
            tails.append(g)
            tail_idx.append(i)
        else:
            tails[k] = g
            tail_idx[k] = i
        prev[i] = tail_idx[k - 1] if k else -1
    seq, i = [], tail_idx[-1] if tail_idx else -1
    while i != -1:
        seq.append(i)
        i = prev[i]
    seq.reverse()
    return seq, [gs[i] for i in seq]


def locate(source: str, headword: str) -> Hit | None:
    """The page an entry is printed on, or None when no page fits."""
    key = norm(headword)
    okey = order_key(headword)
    if not key or not okey:
        return None
    ps = pages(source)
    spine, guides = _spine(source)
    # the last spine page whose guide does not come after the headword (Lewis & Short's guides
    # are four letters, so compare that many), then that page and its neighbours
    probe = [okey[: len(g)] if source == "ls" else okey for g in guides]
    before = [j for j, (g, pr) in enumerate(zip(guides, probe)) if g < pr]
    same = [j for j, (g, pr) in enumerate(zip(guides, probe)) if g == pr]
    first = min(same) if same else (max(before) if before else 0)
    last = max(same) if same else first
    a = spine[max(0, first - 1)]
    b = spine[min(len(spine) - 1, last + 1)]
    window = range(max(0, a), min(len(ps), b + 1))
    for i in window:
        if key in ps[i].tokens():
            return Hit(source, ps[i], True, _snippet(ps[i].joined(), key))
    lo = spine[first]
    return Hit(source, ps[lo], False, ps[lo].text[:200])


def _snippet(text: str, key: str, width: int = 260) -> str:
    for m in _WORD.finditer(text):
        if norm(m.group(0)) == key:
            a = max(0, m.start() - 20)
            return " ".join(text[a : a + width].split())
    return ""


if __name__ == "__main__":
    src, word = sys.argv[1], sys.argv[2]
    hit = locate(src, word)
    if hit is None:
        sys.exit("not found")
    print(f"{hit.cite()}  confirmed={hit.confirmed}\n{hit.viewer}\n{hit.image}\n{hit.snippet}")
