"""Read the Perseus TEI of Lewis & Short (1879, `<entryFree>`) and Lewis's Elementary Latin
Dictionary (1890, `<entry>`) into one shape, `Entry`, with what matching needs: the headword and
its alternative spellings, the homograph number, a coarse part of speech, gender, the declension
or conjugation class, and what the entry points to when it is only a cross-reference.

Grammar is read from the head of the entry (everything before the first `<sense>`), where both
dictionaries put it: `<itype>` (the genitive or the principal parts), `<gen>`, `<pos>`, `<mood>`.
The classes are the same coarse ones `lila.infl_class` gives LiLa's codes (n1–n5, a12, a3, v1–v4,
virr, inv), so the two can be compared directly.
"""

from __future__ import annotations

import html.entities
import io
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import corrections as C
from normalize import expand_alt, norm, split_homograph, strip_marks


@dataclass(frozen=True)
class Entry:
    id: str  # "ls:abactus2", "elem:abalieno" (docs/data/latin-lexicon.md, "IDs")
    source: str  # "ls" or "elem"
    key: str  # the Perseus key
    headword: str  # as printed, marks kept
    homograph: int | None
    pos: str | None  # coarse POS (lila.POS values, plus "participle")
    cls: str | None  # coarse inflection class (n1…n5, a12, a3, v1…v4, virr, inv)
    genders: frozenset[str] = frozenset()
    alts: tuple[str, ...] = ()  # normalized alternative spellings from the head
    deponent: bool = False
    of: str | None = None  # normalized lemma a participle or derived form belongs to ("Part. of abigo")
    see: str | None = None  # normalized target when the entry is only a cross-reference ("= ab, v. ab")
    kind: str = "main"  # Perseus type: main, greek, hapax, gloss, spur, foreign, …
    gloss: str = ""  # the first English rendering, for review (≤ 80 characters)
    bare: bool = False  # no genitive, principal parts, gender or part of speech printed at all
    corrected: tuple[str, ...] = ()  # IDs of the corrections applied (data/corrections.tsv)

    @property
    def norm(self) -> str:
        return norm(self.headword)

    @property
    def proper(self) -> bool:
        h = strip_marks(self.headword).strip()
        return bool(h) and h[0].isupper() and not (len(h) <= 2)


# --- grammar --------------------------------------------------------------------------------------

_POS_WORDS = [
    # (pattern on the <pos> text, lower case, marks stripped; coarse POS)
    (r"^num\.? adj|^adj\. num|^num\b", "numeral"),
    (r"^p\. ?a\b", "adjective"),  # participial adjective
    (r"^adj|^adi", "adjective"),
    (r"^adv", "adverb"),
    (r"^v\b|^verb|^v\.", "verb"),
    (r"^subst|^n\b", "noun"),
    (r"^prep|^praep", "preposition"),
    (r"^conj|^coni", "conjunction"),
    (r"^interj|^interi", "interjection"),
    (r"^pron", "pronoun"),
    (r"^part\b", "particle"),
]


def pos_from_word(text: str) -> str | None:
    t = strip_marks(text).lower().strip()
    for pat, pos in _POS_WORDS:
        if re.search(pat, t):
            return pos
    return None


def genders_from(texts: list[str]) -> frozenset[str]:
    g: set[str] = set()
    for t in texts:
        t = strip_marks(t).lower()
        if re.search(r"\bcomm?\b", t):
            g |= {"m", "f"}
        for letter in "mfn":
            if re.search(rf"(^|[^a-z]){letter}(\.|$|[^a-z])", t):
                g.add(letter)
    return frozenset(g)


_ADJ12 = re.compile(r"^(\w*a|ra|era|fera)\s*,\s*(\w*um)$")  # "a, um", "ĕra, ĕrum", "fĕra, fĕrum"


def classify_itype(itype: str, genders: frozenset[str], pos: str | None, headword: str) -> tuple[str | None, str | None, bool]:
    """(coarse POS, class, deponent) from an `<itype>` like "ae", "a, um", "āvi, ātum, 1"."""
    raw = itype.strip().rstrip(",.;").strip()
    plain = strip_marks(raw).lower().replace("j", "i").replace("v", "u")
    head = norm(headword)
    tokens = [t for t in re.split(r"[\s,]+", plain) if t]
    if not tokens:
        return pos, None, False
    if plain.startswith("indecl"):
        return pos, "inv", False
    # pronouns and pronominal adjectives print their feminine and neuter: is, ea, id; qui, quae,
    # quod; hic, haec, hoc; ille, a, ud
    if len(tokens) == 2 and tokens[1] in {"id", "ud", "od", "quod", "hoc", "oc", "quid", "ipsum", "idem"}:
        return pos or "pronoun", None, False
    # irregular verbs print an irregular infinitive: sum, fui, esse; fio, fieri; fero, ferre
    if any(t.endswith(("esse", "ferre", "uelle", "nolle", "malle", "fieri")) or t in {"ire", "iri"} and head.endswith("eo") for t in tokens):
        return "verb", "virr", False
    # verbs: a conjugation number, or an infinitive among the principal parts
    digit = next((t for t in reversed(tokens) if t in {"1", "2", "3", "4"}), None)
    infinitive = next((t for t in tokens if re.fullmatch(r"\w*(are|ari|ere|eri|ire|iri)", t)), None) if len(tokens) > 1 else None
    verbish = digit is not None or pos == "verb" or (head.endswith(("o", "or")) and infinitive is not None)
    if verbish and (digit or infinitive):
        deponent = head.endswith("or") or any(t.endswith(("ari", "eri", "iri")) for t in tokens)
        if digit:
            return "verb", "v" + digit, deponent
        if infinitive.endswith(("are", "ari")):
            return "verb", "v1", deponent
        if infinitive.endswith(("ire", "iri")):
            return "verb", "v4", deponent
        # ēre (2) against ĕre / ere (3): only the printed quantity tells them apart
        m = re.search(r"(\w*)(ēre|ērī|ēri)\b", raw)
        return "verb", "v2" if m else "v3", deponent
    # adjectives
    if _ADJ12.match(", ".join(tokens[:2])) or plain in {"a um", "a, um"}:
        return pos or "adjective", "a12", False
    if not genders and (tokens[0] in {"e", "is"} or re.fullmatch(r"\w*(antis|entis|cis|ris|tis|is)", tokens[0])):
        if pos in {"adjective", "participle"} or tokens[0] == "e" or tokens[:2] == ["is", "e"] or (
            tokens[0].endswith(("antis", "entis")) and head.endswith(("ans", "ens"))
        ):
            return pos or "adjective", "a3", False
        # a third-declension genitive with no gender in the head (Lewis & Short sometimes gives
        # the gender after the first sense): a noun or an adjective, so a class both can match
        return pos, "x3", False
    # a bare genitive with no gender anywhere early (dĕus, i): still a noun's declension
    if not genders and pos is None and len(tokens) == 1:
        bare = {"ae": "n1", "i": "n2", "ii": "n2", "ei": "n5"}.get(tokens[0])
        if bare:
            return "noun", bare, False
        if tokens[0] == "us" and "ūs" in raw:
            return "noun", "n4", False
    # nouns, by the genitive
    if genders or pos in {"noun", "proper_noun"}:
        g = tokens[0]
        if g in {"ae", "arum", "es"} and (g != "es" or head.endswith(("e", "es", "as"))):
            return pos or "noun", "n1", False
        if g in {"i", "ii", "orum"} or (g.endswith("ri") and head.endswith("er")):  # puer, eri; liber, bri
            return pos or "noun", "n2", False
        if g == "us" and re.search(r"ūs", raw):
            return pos or "noun", "n4", False
        if g in {"ei"}:
            return pos or "noun", "n5", False
        if len(g) > 1 or g == "is":
            return pos or "noun", "n3", False
    return pos, None, False


# --- reading TEI ----------------------------------------------------------------------------------

# Entities the Elementary file uses that HTML5 does not define (or defines otherwise).
_EXTRA_ENTITIES = {"ymacr": "ȳ", "Ymacr": "Ȳ", "cj": "", "acutemacr": "", "ast": "*"}
_ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]*);")
_XML_ENTITIES = {"lt", "gt", "amp", "quot", "apos"}


def resolve_entities(text: str) -> str:
    """Replace named entities (other than XML's five) with their characters, so a DTD-less parser
    can read the file. An entity neither HTML5 nor `_EXTRA_ENTITIES` knows is an error."""

    def sub(m: re.Match[str]) -> str:
        name = m.group(1)
        if name in _XML_ENTITIES:
            return m.group(0)
        if name in _EXTRA_ENTITIES:
            return _EXTRA_ENTITIES[name]
        ch = html.entities.html5.get(name + ";")
        if ch is None:
            raise ValueError(f"unknown entity &{name};")
        return ch

    return _ENTITY.sub(sub, text)


_DOCTYPE = re.compile(r"<!DOCTYPE[^\[>]*(\[.*?\])?\s*>", re.S)


def _text(el: ET.Element | None) -> str:
    return "".join(el.itertext()) if el is not None else ""


def _head_elements(entry: ET.Element) -> list[ET.Element]:
    """Descendants of the entry that come before its first <sense>, in document order."""
    out: list[ET.Element] = []

    def walk(el: ET.Element) -> bool:
        for child in el:
            if child.tag == "sense":
                return True
            out.append(child)
            if walk(child):
                return True
        return False

    walk(entry)
    return out


def _early_elements(entry: ET.Element, budget: int = 500) -> list[ET.Element]:
    """Descendants in document order until the second <sense> begins or about `budget`
    characters of text have gone by."""
    out: list[ET.Element] = []
    state = {"chars": 0, "senses": 0}

    def walk(el: ET.Element) -> bool:
        for child in el:
            if child.tag == "sense":
                state["senses"] += 1
                if state["senses"] > 1:
                    return True
            out.append(child)
            state["chars"] += len(child.text or "")
            if state["chars"] > budget or walk(child):
                return True
            state["chars"] += len(child.tail or "")
            if state["chars"] > budget:
                return True
        return False

    walk(entry)
    return out


def _sense_lead_label(entry: ET.Element) -> str | None:
    """The italic word that opens the first sense, if the sense opens with one."""
    sense = entry.find(".//sense")
    if sense is None or (sense.text or "").strip():
        return None
    first = next(iter(sense), None)
    if first is None or first.tag != "hi":
        return None
    return " ".join(_text(first).split())


def _head_text(entry: ET.Element) -> str:
    """The entry's text before its first <sense>."""
    parts: list[str] = []

    def walk(el: ET.Element) -> bool:
        if el.text:
            parts.append(el.text)
        for child in el:
            if child.tag == "sense":
                return True
            if walk(child):
                return True
            if child.tail:
                parts.append(child.tail)
        return False

    walk(entry)
    return "".join(parts)


_PART_OF = re.compile(r"\b(?:Part|P|part)\.(?:\s*a\.)?,?\s*(?:perf\.\s*|pres\.\s*|fut\.\s*)?(?:of|from)\s+([^\s,.;:()]+)")
_SEE = re.compile(r"(?:^|[\s,(])(?:=\s*|v\.\s+|see\s+)(\d\.\s*)?([A-Za-zĀ-ſ̀-ͯ^_]+)")


def _first_gloss(entry: ET.Element) -> str:
    """The first English rendering: Lewis 1890's first <tr>, or Lewis & Short's first italic
    inside a sense that is not a grammatical label ("masc.", "gen. plur.")."""
    for el in entry.iter("tr"):
        t = " ".join(_text(el).split()).strip(" ,;:")
        if t:
            return t[:80]
    for sense in entry.iter("sense"):
        for el in sense.iter("hi"):
            if el.get("rend") != "ital":
                continue
            t = " ".join(_text(el).split()).strip(" ,;:")
            if t and not re.fullmatch(r"(?:[A-Za-z]{1,6}\.\s*)+", t):
                return t[:80]
    return ""


def entry_from_element(el: ET.Element, source: str, entry_id: str) -> Entry:
    key = el.get("key") or ""
    base_key, num = split_homograph(key)
    n_attr = el.get("n")
    homograph = int(n_attr) if n_attr and n_attr.isdigit() else num
    head = _head_elements(el)
    orths = [o for o in head if o.tag == "orth"]
    if not orths:  # some entries carry the orth inside a <form> after other matter, or none
        orths = list(el.iter("orth"))[:1]
    headword = " ".join(_text(orths[0]).split()) if orths else base_key
    # Lewis 1890 puts alternatives in the orth itself: "approbātiō (adp-)", "carnifex or
    # carnufex", "accendō, or ad - cendō", "(granditer)", "(nūnciō, nūncius)", "sex or VI"
    inline_alts: list[str] = []
    m_whole = re.fullmatch(r"\(([^()]+)\)", headword.strip())
    if m_whole:
        headword = m_whole.group(1)
    if source == "elem" or " or " in headword:
        splitter = r"\s*(?:,\s*or\b|\bor\b|\band\b|,)\s*(?![^()]*\))" if source == "elem" else r"\s+or\s+"
        parts = [p for p in re.split(splitter, headword) if p.strip()]
        if len(parts) > 1:
            headword = parts[0]
            inline_alts = [a for a in parts[1:] if not re.fullmatch(r"[IVXLCDM]+\.?", a.strip())]
        headword = re.sub(r"\s*-\s*", "-", headword)
        if headword.count("(") != headword.count(")"):  # "(accītus" with its ")" outside the orth
            headword = headword.strip("() ")
    headword = headword.strip().rstrip(",;:")
    m_par = re.fullmatch(r"([^()]+?)\s*\(([^()]*)\)\s*", headword)
    if m_par:
        headword = m_par.group(1)
        inline_alts = [a for a in re.split(r"\s*(?:,|\bor\b|\band\b)\s*", m_par.group(2)) if a] + inline_alts
    if not norm(headword):
        headword = base_key
    alts: list[str] = []
    for o in [*inline_alts, *(" ".join(_text(o).split()) for o in orths[1:])]:
        a = expand_alt(headword, o)
        if a and a != norm(headword) and a not in alts:
            alts.append(a)
    if norm(base_key) and norm(base_key) != norm(headword) and norm(base_key) not in alts:
        alts.append(norm(base_key))  # Perseus keys sometimes keep a spelling the orth lost
    # Perseus often opens the first <sense> inside the head's parenthesis ("dĕus, i (<sense>voc.
    # sing. …), m."), so grammar the head lacks is looked for in the entry's early part too.
    early = _early_elements(el)
    itype = next((_text(x) for x in head if x.tag == "itype"), "") or next((_text(x) for x in early if x.tag == "itype"), "")
    gens = genders_from([_text(x) for x in head if x.tag == "gen"]) or genders_from([_text(x) for x in early if x.tag == "gen"])
    pos_texts = [_text(x) for x in head if x.tag == "pos"] or [_text(x) for x in early if x.tag == "pos"]
    pos = next((p for p in map(pos_from_word, pos_texts) if p), None)
    if pos is None:  # an italic part-of-speech word opening the first sense ("ĕt, <sense><hi>conj.</hi>")
        lead = _sense_lead_label(el)
        pos = pos_from_word(lead) if lead and re.fullmatch(r"(?:[A-Za-z]{1,6}\.\s*){1,3}", lead) else None
    bare = not itype and not gens and not pos_texts
    head_text = _head_text(el)
    mood = " ".join(_text(x) for x in head if x.tag == "mood")
    whole = " ".join(_text(el).split())
    of = None
    m = _PART_OF.search(head_text) or _PART_OF.search(whole[:200])
    if m and (re.search(r"\bpart\b", mood.lower()) or m):
        of = norm(m.group(1)) or None
        if pos is None and re.search(r"\bPart\.|\bP\. of\b", (mood + " " + head_text + " " + whole[:120])):
            pos = "participle"
    if pos is None and re.search(r"\bpart\b", strip_marks(mood).lower()):
        pos = "participle"
    proper = (strip_marks(headword).strip()[:1].isupper() and len(norm(headword)) > 2)
    if pos is None and gens and proper:
        pos = "proper_noun"
    pos2, cls, deponent = classify_itype(itype, gens, pos, headword)
    pos = pos2 or pos
    if pos == "noun" and proper:
        pos = "proper_noun"
    if pos is None and gens:
        pos = "noun"
    if pos is None and norm(headword).endswith(("ter", "e")) and not itype and re.search(r"\badv\b", strip_marks(whole[:120]).lower()):
        pos = "adverb"
    see = None
    has_sense_text = any(s.tag == "sense" and len(" ".join(_text(s).split())) > 40 for s in el.iter("sense"))
    if len(whole) < 160 and not has_sense_text:
        m2 = _SEE.search(whole[len(headword):])
        if m2:
            see = norm(m2.group(2)) or None
    deponent = deponent or bool(re.search(r"\bdep\b", " ".join(pos_texts).lower()))
    return Entry(
        id=entry_id,
        source=source,
        key=key,
        headword=headword,
        homograph=homograph,
        pos=pos,
        cls=cls,
        genders=gens,
        alts=tuple(alts),
        deponent=deponent,
        of=of if of != norm(headword) else None,
        see=see if see != norm(headword) else None,
        kind=el.get("type") or "main",
        gloss=_first_gloss(el),
        bare=bare,
    )


def _iter_entries(stream: io.BufferedIOBase | io.BytesIO, tag: str) -> Iterator[ET.Element]:
    for _, el in ET.iterparse(stream, events=("end",)):
        if el.tag == tag:
            yield el
            el.clear()


def read_entries(path: Path, source: str, fixes: list[C.Correction] | None = None, strict: bool = False, texts: dict[str, str] | None = None) -> list[Entry]:
    """Every entry of a Perseus Latin lexicon. `source` is "ls" (<entryFree>) or "elem" (<entry>).
    The corrections (data/corrections.tsv unless given) apply before each entry is read; with
    `strict`, a correction naming an entry that does not exist is an error too. `texts`, when
    given, collects each entry's plain text (corrections applied, at most 1,200 characters)."""
    todo = C.by_record(C.load() if fixes is None else fixes, source)
    used: set[str] = set()
    raw = path.read_text(encoding="utf-8")
    text = resolve_entities(_DOCTYPE.sub("", raw, count=1))
    tag = "entryFree" if source == "ls" else "entry"
    seen: dict[str, int] = {}
    out: list[Entry] = []
    for el in _iter_entries(io.BytesIO(text.encode("utf-8")), tag):
        key = el.get("key") or el.get("id") or f"#{len(out)}"
        seen[key] = seen.get(key, 0) + 1
        entry_id = f"{source}:{key}" + (f"~{seen[key]}" if seen[key] > 1 else "")
        fixes_here = todo.get(entry_id, [])
        if fixes_here:
            C.apply_to_element(el, fixes_here)
            used.add(entry_id)
        e = entry_from_element(el, source, entry_id)
        if texts is not None:
            texts[entry_id] = " ".join("".join(el.itertext()).split())[:1200]
        if fixes_here:
            e = replace(e, corrected=tuple(c.id for c in fixes_here))
        out.append(e)
    missing = sorted(set(todo) - used)
    if strict and missing:
        raise C.StaleCorrection(f"corrections name entries that do not exist: {', '.join(missing)}")
    return out

