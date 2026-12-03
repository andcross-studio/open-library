#!/usr/bin/env python3
"""Read the Berean translation tables: the BSB's (bereanbible.com/bsb_tables.tsv, OT and NT) and the MSB's
(majoritybible.com/msb_nt_tables.tsv, NT). Stdlib only; tests: test_berean_tables.py.

    python3 -I scripts/berean_tables.py TABLES.tsv [--check TEXT.txt [--encoding cp1252]] [--show Gen.1.1]

Each row of a table is one word of the original (Hebrew, Aramaic or Greek) with the English phrase the
translation renders it by. Two sort columns give the two orders: the original's ("Heb Sort", "Greek Sort")
and the English's ("BSB Sort", "MSB Sort"). What a row's English cell says:

  "In the beginning"   the phrase that renders this word
  "[was] good"         [ ] words the translators supplied for English grammar
  "{do} not"           { } words the English idiom needs ("{}" alone: none)
  "-"                  not rendered by an English word of its own (the object marker אֶת, often δέ)
  ". . ."              rendered together with the word before it in the English (בֵּין … וּבֵין "from";
                       שֵׁשׁ מֵאוֹת אֶלֶף "600,000")
  "vvv"                rendered together with the word after it (זֹרֵעַ זֶרַע "seed-bearing")
  ""                   padding (rows with nothing at all) or a word the table leaves without English

and around it: begQ (opening quotation marks), pnc (punctuation), endQ and End text (closing quotation marks),
footnotes (the translators' note on the phrase, HTML with <i>), Hdg (a section heading before it: hdg,
subhdg), Par (the paragraph or poetry line it starts: reg, indent1, indent2, …), Crossref (the heading's
parallel passages). Joining the English in its order gives the verse as the publisher's text prints it
(`english_text`; --check compares every verse with the publisher's bsb.txt / msb.txt).
"""
from __future__ import annotations

import csv
import html
import re
import sys
from dataclasses import dataclass, field

# The tables' book names -> the app's OSIS ids (build_corpus.USFM_TO_OSIS values), in the tables' order.
BOOKS = dict(zip(
    ["Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua", "Judges", "Ruth", "1 Samuel", "2 Samuel",
     "1 Kings", "2 Kings", "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job", "Psalm", "Proverbs",
     "Ecclesiastes", "Song of Solomon", "Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel",
     "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai", "Zechariah", "Malachi",
     "Matthew", "Mark", "Luke", "John", "Acts", "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians",
     "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon",
     "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude", "Revelation"],
    "Gen Exod Lev Num Deut Josh Judg Ruth 1Sam 2Sam 1Kgs 2Kgs 1Chr 2Chr Ezra Neh Esth Job Ps Prov Eccl Song Isa Jer "
    "Lam Ezek Dan Hos Joel Amos Obad Jonah Mic Nah Hab Zeph Hag Zech Mal Matt Mark Luke John Acts Rom 1Cor 2Cor Gal "
    "Eph Phil Col 1Thess 2Thess 1Tim 2Tim Titus Phlm Heb Jas 1Pet 2Pet 1John 2John 3John Jude Rev".split()))
assert len(BOOKS) == 66  # zip(strict=True) needs Python 3.10; the gate's python3 is 3.9
NAME_OF = {v: k for k, v in BOOKS.items()}

# The cells that are not an English phrase
UNTRANSLATED, JOIN_BACK, JOIN_ON = "-", ". . .", "vvv"
# The marks the tables' Greek column sets around a word printed otherwise in another edition (bsb_tables's
# header: "{TR} ⧼RP⧽ (WH) 〈NE〉 [NA] ‹SBL› [[ECM]]"); an open mark may close on a later word.
VARIANT_MARKS = [("[[", "]]", "ECM"), ("{", "}", "TR"), ("⧼", "⧽", "RP"), ("(", ")", "WH"), ("〈", "〉", "NE"),
                 ("[", "]", "NA"), ("‹", "›", "SBL")]
TAG = re.compile(r"<[^>]*>")
CLASS = re.compile(r"class=\|([A-Za-z0-9]+)\|")


def plain(s: str) -> str:
    """A cell's HTML (with | for "), as plain text."""
    return re.sub(r"\s+", " ", html.unescape(TAG.sub("", s.replace("|", '"')))).strip()


def quote_marks(cell: str) -> str:
    """A begQ / endQ / End text cell as the text prints it. In brackets, a mark the print layout supplies:
    "[“]" re-opens a speech at a new paragraph (printed), "[’’]" closes it where the text does not (dropped)."""
    s = plain(re.sub(r"<span class=\|reftext\|>.*?</span>", "", cell))   # an inline verse number (a psalm's 1)
    s = re.sub(r"\[\s*([“‘])\s*\]", r"\1", s)
    s = re.sub(r"\[\s*[’”]+\s*\]", "", s)
    s = re.sub(r"\[([^\]]*)\]", r"\1", s)          # supplied words in a punctuation cell (Exod 38:28 "of silver")
    return s.strip() if re.search(r"\w", s) else s.replace(" ", "")


def italics(s: str) -> tuple[str, list[list[int]]]:
    """A footnote's HTML as plain text and the UTF-16 [start, end) ranges of its <i> runs."""
    out, spans, start = "", [], None
    for part in re.split(r"(<i>|</i>|<[^>]*>)", s.replace("|", '"')):
        if part == "<i>":
            start = len(out.encode("utf-16-le")) // 2
        elif part == "</i>":
            if start is not None:
                spans.append([start, len(out.encode("utf-16-le")) // 2])
            start = None
        elif not part.startswith("<"):
            out += html.unescape(part)
    # collapse whitespace, keeping the spans on the same characters
    text, mapping, prev_space = "", [], False
    for ch in out:
        u = len(text.encode("utf-16-le")) // 2
        if ch.isspace():
            if prev_space or not text:
                mapping.append(u)
                continue
            ch, prev_space = " ", True
        else:
            prev_space = False
        mapping.extend([u] * (len(ch.encode("utf-16-le")) // 2))
        text += ch
    mapping.append(len(text.encode("utf-16-le")) // 2)
    end = len(text.rstrip().encode("utf-16-le")) // 2
    spans = [[mapping[a], min(mapping[b], end)] for a, b in spans if mapping[a] < min(mapping[b], end)]
    units = text.encode("utf-16-le")
    at = lambda k: units[2 * k:2 * k + 2] == b" \x00"
    for sp_ in spans:   # a run ends at its last letter ("\\fqa a canopy \\ft or": the space is not italic)
        while sp_[0] < sp_[1] and at(sp_[0]):
            sp_[0] += 1
        while sp_[1] > sp_[0] and at(sp_[1] - 1):
            sp_[1] -= 1
    return text.rstrip(), [sp_ for sp_ in spans if sp_[0] < sp_[1]]


@dataclass
class Word:
    """One row of a table that holds something (a word of the original, an English phrase, or both)."""
    orig_sort: int | None        # the original's order (None: English with no original word)
    eng_sort: int                # the English order
    language: str                # Hebrew | Aramaic | Greek
    surface: str                 # the word as printed ("בְּרֵאשִׁ֖ית", "Βίβλος")
    marked: str                  # the same with the edition marks ("‹καὶ›")
    translit: str
    parsing: str                 # "Prep-b | N-fs", "N-NFS"
    parsing_long: str            # "Preposition-b | Noun - feminine singular"
    strongs: str | None          # "H7225", "G976"
    english: str                 # the English cell, trimmed ("[was] good", "-", ". . .", "vvv", "")
    begq: str                    # opening punctuation ("“")
    pnc: str                     # punctuation (",")
    endq: str                    # closing quotation marks ("”"), endQ and End text together
    footnote: str                # HTML
    heading: str                 # HTML (Hdg)
    para: str                    # the Par cell's class ("reg", "indent1", ...), "" when none
    inline_paras: list = field(default_factory=list)   # [(offset in english, class)] for a <p> inside the cell
    verse_start: bool = False    # the English verse 1 starts here (a psalm's title is in the same table verse)
    raw: str = ""                # the table's row as published (its 23 cells, tab-joined): the original form

    @property
    def is_phrase(self) -> bool:
        return self.english not in ("", UNTRANSLATED, JOIN_BACK, JOIN_ON)


@dataclass
class Verse:
    key: str                     # OSIS, the app's key ("Gen.1.1")
    label: str                   # the table's own ("Genesis 1:1")
    words: list[Word]
    padding: int = 0             # the table's empty rows after the verse's (not read: no cell filled)
    label_raw: str = ""          # the row that names the verse, as published (its only row when the verse is left out)

    @property
    def language(self) -> str:
        langs = {w.language for w in self.words if w.surface}
        return "Greek" if "Greek" in langs else "Hebrew"


def osis(label: str) -> str:
    m = re.fullmatch(r"(.+) (\d+):(\d+)", label.strip())
    if not m or m.group(1) not in BOOKS:
        raise ValueError(f"unknown verse label {label!r}")
    return f"{BOOKS[m.group(1)]}.{int(m.group(2))}.{int(m.group(3))}"


def read(path: str) -> list[Verse]:
    """Every verse of a table, in the table's order. Rows with nothing in them are padding and are dropped."""
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    head = [h.strip() for h in rows[0]]
    if len(head) != 23 or head[12] != "VerseId" or not head[18].endswith("version"):
        raise ValueError(f"{path}: not a Berean translation table (header {head})")
    nt_only = head[2].startswith("MSB")
    verses: list[Verse] = []
    for r in rows[1:]:
        if len(r) != 23:
            raise ValueError(f"{path}: a row of {len(r)} cells")
        if r[12].strip():
            label = r[12].strip()
            verses.append(Verse(osis(label), label, [], label_raw="\t".join(r)))
        lang = r[4].strip()
        if lang not in ("Hebrew", "Aramaic", "Greek"):
            continue  # the tables' end-of-file rows ("z", a bare count)
        eng_raw = r[18]
        # the MSB's table: its first "MT Greek" cell is the word's number, the second the Greek; its Translit is
        # in a Greek-font encoding ("qeon" for θεόν), not a transliteration, so it is not read
        surface = (r[6] if nt_only else r[5]).strip()
        if not (surface or eng_raw.strip() or r[17].strip() or r[19].strip() or r[20].strip() or r[22].strip()
                or r[21].strip() or r[13].strip()):
            if verses:
                verses[-1].padding += 1
            continue
        if not verses:
            raise ValueError(f"{path}: a word before the first verse")
        inline = []
        if "<" in eng_raw:   # a paragraph mark inside the phrase (Deut 32:43, 1 Chr 1:17)
            parts = re.split(r"(<p [^>]*>)", eng_raw)
            text = ""
            for p in parts:
                if p.startswith("<p "):
                    m = CLASS.search(p)
                    inline.append((len(text.strip()) if text.strip() else 0, m.group(1) if m else "reg"))
                else:
                    text += p
            eng_raw = text
        english = re.sub(r"\s+", " ", eng_raw).strip()
        # a marker followed by words in the same cell ("- There were …" John 4:8, "vvv He did not know"): the
        # words are the phrase; the marker says nothing more
        english = re.sub(r"^(?:-|vvv) (?=\S)", "", english)
        lead = ""
        m = re.fullmatch(r"\(\s*(-|vvv|\. \. \.)", english)   # "( -" (John 4:8): the parenthesis opens the phrase after
        if m:
            lead, english = "(", m.group(1)
        greek = lang == "Greek"
        num = (r[11] if greek else r[10]).strip()
        strongs = (("G" if greek else "H") + num) if re.fullmatch(r"\d+", num) else None
        sort_col = 1 if (greek or nt_only) else 0
        orig = int(r[sort_col]) if surface and re.fullmatch(r"\d+", r[sort_col]) else None
        para = ""
        m = re.search(r"<p class=\|([A-Za-z0-9]+)\|", r[15])   # a paragraph; "<span class=|red|>" alone only starts red letters
        if m:
            para = m.group(1)
        verse_start = "reftext" in r[17]   # "<span class=|reftext|>…<b>1</b>": the number printed inline
        verses[-1].words.append(Word(
            orig_sort=orig, eng_sort=int(r[2]), language=lang, surface=surface, marked=r[6].strip(),
            translit="" if nt_only else r[7].strip(), parsing=r[8].strip(), parsing_long=r[9].strip(), strongs=strongs,
            english=english, begq=lead + quote_marks(r[17]), pnc=quote_marks(r[19]),
            endq=quote_marks(r[20]) + quote_marks(r[22]), footnote=r[21].strip(), heading=r[13].strip(),
            para=para, inline_paras=inline, verse_start=verse_start, raw="\t".join(r)))
    return [part for v in verses for part in split_title(v)]


def split_title(v: Verse) -> list[Verse]:
    """A psalm whose Hebrew verse 1 is its title: the table keeps title and verse together (the Hebrew
    numbering) and marks where the English verse 1 starts. The app's keys are the English ones: the title is
    verse 0 (build_corpus's superscription), so the verse splits there, English order deciding each row's side."""
    starts = [w for w in v.words if w.verse_start]
    if not starts:
        return [v]
    cut = starts[0].eng_sort
    book, ch, vs = v.key.split(".")
    if vs != "1":
        raise ValueError(f"{v.label}: an inline verse number outside a verse 1")
    title = [w for w in v.words if w.eng_sort < cut]
    rest = [w for w in v.words if w.eng_sort >= cut]
    return [Verse(f"{book}.{ch}.0", f"{v.label} (title)", title, label_raw=v.label_raw),
            Verse(v.key, v.label, rest, v.padding, v.label_raw)]


# The house rules a verse's alignment applies to its rows (the common practice: each record names the rules that
# shaped it, its rows kept as published beside it). Detected from the rows themselves (house_rules).
HOUSE_RULES = {
    "whitespace": "cells trimmed and runs of spaces made one",
    "strongs-prefix": "Strong's numbers written with H or G (\"7225\" -> \"H7225\")",
    "supplied-brackets": "[ ] words the translators supplied are a run of the phrase marked supplied, brackets dropped",
    "idiom-braces": "{ } words the idiom needs are a run marked idiom, braces dropped (\"{}\" alone: nothing)",
    "marker-untranslated": "\"-\": the word has no English of its own (rendering untranslated)",
    "marker-join-back": "\". . .\": the word is rendered with the phrase before it (rendering joined)",
    "marker-join-on": "\"vvv\": the word is rendered with the phrase after it (rendering joined)",
    "marker-prefix": "a marker before words in one cell (\"- There were\"): the words are the phrase",
    "paren-before-marker": "\"( -\": the parenthesis opens the next phrase",
    "bracketed-quotes": "\"[“]\" printed as “ (a speech re-opened at a paragraph); \"[’’]\" dropped (not printed)",
    "html-stripped": "the cells' HTML (paragraph and heading classes, spans, links) read for its text and classes",
    "inline-verse-number": "a psalm's verse number printed in the text (<b>1</b>) dropped",
    "psalm-title-split": "a psalm's title, in the table's verse 1 (the Hebrew numbering), is verse 0 (the English)",
    "edition-marks": "the Greek's edition marks (‹SBL› [NA] (WH) ⧼RP⧽ {TR}) read into `variant`, the word printed without them",
    "font-translit-dropped": "the MSB table's Translit (a Greek-font encoding, \"qeon\") not read",
    "padding-rows-dropped": "the table's empty rows between verses (no cell filled) left out",
    "verse-omitted": "the translation leaves the verse out (in a footnote of the verse before): the table has only its label row",
}


def house_rules(v: "Verse", padding: int = 0) -> list[str]:
    """The house rules (HOUSE_RULES) the alignment of verse `v` applied, read from its rows as published."""
    out = set()
    for w in v.words:
        cells = w.raw.split("\t") if w.raw else []
        if any(c != re.sub(r"\s+", " ", c).strip() for c in cells):
            out.add("whitespace")
        if w.strongs:
            out.add("strongs-prefix")
        e = re.sub(r"\s+", " ", cells[18]).strip() if len(cells) > 18 else w.english
        if "[" in e:
            out.add("supplied-brackets")
        if "{" in e:
            out.add("idiom-braces")
        if w.english == UNTRANSLATED:
            out.add("marker-untranslated")
        if w.english == JOIN_BACK:
            out.add("marker-join-back")
        if w.english == JOIN_ON:
            out.add("marker-join-on")
        if re.match(r"^(?:-|vvv) \S", e):
            out.add("marker-prefix")
        if re.fullmatch(r"\(\s*(-|vvv|\. \. \.)", e):
            out.add("paren-before-marker")
        if any(re.search(r"\[\s*[“‘’”]+\s*\]", c) for c in cells[17:23]):
            out.add("bracketed-quotes")
        if any("<" in c for c in cells[13:23]):
            out.add("html-stripped")
        if w.verse_start:
            out.add("inline-verse-number")
        if w.marked and w.marked != w.surface:
            out.add("edition-marks")
        if len(cells) > 7 and cells[2] and w.language == "Greek" and not w.translit and cells[7].strip():
            out.add("font-translit-dropped")
    if v.key.endswith(".0") or v.label.endswith("(title)") or any(w.verse_start for w in v.words):
        out.add("psalm-title-split")
    if padding:
        out.add("padding-rows-dropped")
    if not v.words:
        out.add("verse-omitted")
    return sorted(out)


def phrase_parts(english: str) -> list[tuple[str, str]]:
    """An English cell as runs: (text, kind), kind rendered | supplied ([ ]) | idiom ({ }). Single spaces, no
    space at the ends; empty braces ("600,000 {}") drop out."""
    out: list[tuple[str, str]] = []
    english = re.sub(r"^(\. \. \.\s*)+|(\s*\. \. \.)+$", "", re.sub(r"\s+", " ", english).strip())  # "… continued"
    for tok in re.split(r"(\[[^\]]*\]|\{[^}]*\})", english):
        kind = {"[": "supplied", "{": "idiom"}.get(tok[:1], "rendered")
        if kind != "rendered":
            tok = tok[1:-1]
        if not tok:
            continue
        if out and out[-1][1] == kind:
            out[-1] = (out[-1][0] + tok, kind)
        else:
            out.append((tok, kind))
    # "600,000 {}" leaves "600,000 ": the phrase keeps no space at its ends
    if out:
        out[0] = (out[0][0].lstrip(" "), out[0][1])
        out[-1] = (out[-1][0].rstrip(" "), out[-1][1])
    return [(t, k) for t, k in out if t]


def align(v: Verse) -> dict:
    """The verse as the alignment the app reads: original words in their order, English phrases in theirs,
    each linked to the other. Punctuation on a row that is not a phrase goes to the phrase next to it."""
    rows = sorted(v.words, key=lambda w: w.eng_sort)
    originals = sorted([w for w in v.words if w.orig_sort is not None], key=lambda w: w.orig_sort)
    oid = {id(w): i for i, w in enumerate(originals)}
    english: list[dict] = []
    links: dict[int, list[int]] = {i: [] for i in range(len(originals))}
    rendering = {i: "untranslated" for i in range(len(originals))}
    pending_lead = ""
    pending_join: list[int] = []   # vvv words waiting for the next phrase
    pending_par: list[str] = []    # paragraph / poetry classes and headings before the next phrase
    pending_hdg: list[str] = []
    for w in rows:
        if w.para:
            pending_par.append(w.para)
        if w.heading:
            pending_hdg.append(w.heading)
        if w.is_phrase:
            e = {"parts": phrase_parts(w.english), "leading": pending_lead + w.begq,
                 "trailing": w.pnc + w.endq, "original": [], "footnote": w.footnote,
                 "par": pending_par, "hdg": pending_hdg, "footnote_raw": [w.footnote] if w.footnote else []}
            pending_lead, pending_par, pending_hdg = "", [], []
            english.append(e)
            ei = len(english) - 1
            if id(w) in oid:
                o = oid[id(w)]
                links[o].append(ei)
                rendering[o] = "translated"
            for o in pending_join:
                links[o].append(ei)
            pending_join = []
            continue
        o = oid.get(id(w))
        if w.english == JOIN_BACK and o is not None:
            if english:
                links[o].append(len(english) - 1)
                rendering[o] = "joined"
            else:
                pending_join.append(o)
                rendering[o] = "joined"
        elif w.english == JOIN_ON and o is not None:
            pending_join.append(o)
            rendering[o] = "joined"
        # punctuation on a row with no phrase of its own
        if w.begq:
            pending_lead += w.begq
        tail = w.pnc + w.endq
        if tail:
            if english:
                english[-1]["trailing"] += tail
            else:
                pending_lead += tail
        if w.footnote:
            if english:
                english[-1]["footnote"] = (english[-1]["footnote"] + " " + w.footnote).strip()
                english[-1]["footnote_raw"].append(w.footnote)
    for o in pending_join:   # vvv / . . . with no phrase after it: back to the last phrase
        if english and len(english) - 1 not in links[o]:
            links[o].append(len(english) - 1)
    for o, es in links.items():
        for ei in es:
            if o not in english[ei]["original"]:
                english[ei]["original"].append(o)
    for e in english:
        e["original"].sort()
        e["footnote"], e["footnote_italics"] = italics(e["footnote"]) if e["footnote"] else ("", [])
    words = []
    open_marks: list[str] = []
    for i, w in enumerate(originals):
        variant = list(open_marks)
        m = w.marked
        for opn, cls, ed in VARIANT_MARKS:
            if m.startswith(opn):
                variant.append(ed)
                m = m[len(opn):]
                if not m.endswith(cls) and ed not in open_marks:
                    open_marks.append(ed)
            if m.endswith(cls) and ed in open_marks:
                open_marks.remove(ed)
                if ed not in variant:
                    variant.append(ed)
            elif m.endswith(cls) and ed in variant:
                pass
        words.append({"surface": w.surface, "translit": w.translit or None, "strongs": w.strongs,
                      "morph": w.parsing or None, "morph_long": w.parsing_long or None,
                      "language": w.language, "rendering": rendering[i], "english": sorted(set(links[i])),
                      "variant": sorted(set(variant), key=[e for _, _, e in VARIANT_MARKS].index)})
    return {"key": v.key, "language": v.language, "original": words, "english": english}


OPENERS = "“‘([—"
# build_corpus.STRAY_SPACE: a space before punctuation the publisher's files carry in places
STRAY_SPACE = re.compile(r"(?<=[\w’”)]) (?=[,;:!?]|\.(?! \.))")
CLOSERS = ",.;:!?’”)]—"


def english_text(a: dict) -> str:
    """The verse as printed: the phrases in order, with their punctuation (the publisher's em dash closed up)."""
    out = ""
    for e in a["english"]:
        trailing = e["trailing"].strip()
        text = "".join(t for t, _ in e["parts"])
        piece = e["leading"].strip() + text + (" " if trailing[:1].isalnum() and text else "") + trailing
        if not piece:
            continue
        if out and not out.endswith(" ") and out[-1] not in OPENERS and piece[0] not in CLOSERS:
            out += " "
        out += piece
    out = re.sub(r"\s+", " ", out).strip()
    out = re.sub(r"(?<=[,.;:!?]) (?=[”’])", "", out)    # “No, ” he said: a closing mark on its own cell
    out = re.sub(r"(?<=[“‘(]) ", "", out)               # saying, ‘ I never: an opening mark on its own cell
    out = re.sub(r"(?<=[\w”’]) (?=\))", "", out)        # (that is, a gift devoted to God )
    return STRAY_SPACE.sub("", out)                     # "Likewise ," (build_corpus.tidy_spacing's rule)


def pieces(a: dict) -> list[str]:
    """Each phrase as english_text prints it: leading punctuation, the words, trailing punctuation."""
    out = []
    for e in a["english"]:
        trailing = e["trailing"].strip()
        text = "".join(t for t, _ in e["parts"])
        out.append(e["leading"].strip() + text + (" " if trailing[:1].isalnum() and text else "") + trailing)
    return out


def phrase_offsets(content: str, a: dict) -> list[tuple[int, int]] | None:
    """Where each phrase of an aligned verse stands in the publisher's text of it: (start, end) UTF-16 offsets,
    found by matching their characters other than spaces in order. None when the characters differ (msb.txt's
    two slips), so nothing is placed by guesswork."""
    starts, i, out = [], 0, []
    chars = [(k, ch) for k, ch in enumerate(content) if not ch.isspace()]
    for piece in pieces(a):
        mine = [ch for ch in piece if not ch.isspace()]
        if not mine:
            out.append(None)
            continue
        if [ch for _, ch in chars[i:i + len(mine)]] != mine:
            return None
        a_, b_ = chars[i][0], chars[i + len(mine) - 1][0] + 1
        i += len(mine)
        u = lambda k: len(content[:k].encode("utf-16-le")) // 2
        out.append((u(a_), u(b_)))
    if i != len(chars):
        return None
    # a phrase with nothing printed (none here) takes the place where the next one starts
    for k in range(len(out) - 1, -1, -1):
        if out[k] is None:
            nxt = out[k + 1][0] if k + 1 < len(out) and out[k + 1] else len(content.encode("utf-16-le")) // 2
            out[k] = (nxt, nxt)
    return out


def tidy(s: str) -> str:
    """The publisher's text, normalised the way english_text joins: em dashes closed up, single spaces."""
    s = re.sub(r"\s*—\s*", "—", s)
    return re.sub(r"\s+", " ", s).strip()


def read_text(path: str, encoding: str = "utf-8-sig") -> dict[str, str]:
    """The publisher's verse-per-line text (bsb.txt, msb.txt, blb.txt): {OSIS: text}; its head lines skipped."""
    out = {}
    with open(path, encoding=encoding, newline="") as f:
        for line in f:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) >= 2 and re.fullmatch(r"[1-3]? ?[A-Za-z ]+ \d+:\d+", parts[0]):
                out[osis(parts[0])] = parts[1]
    return out


def check(verses: list[Verse], text: dict[str, str]) -> tuple[int, list[tuple[str, str, str]]]:
    """english_text against the publisher's verse-per-line text, which prints a psalm's title in its verse 1."""
    same, diff = 0, []
    got_of = {v.key: tidy(english_text(align(v))) for v in verses}
    for v in verses:
        if v.key.endswith(".0"):
            continue
        got, want = got_of[v.key], tidy(text.get(v.key, ""))
        title = v.key.rsplit(".", 1)[0] + ".0"
        if v.key.endswith(".1") and title in got_of:
            got = (got_of[title] + " " + got).strip()
        if got == want:
            same += 1
        else:
            diff.append((v.key, got, want))
    return same, diff


def main() -> int:
    args = sys.argv[1:]
    verses = read(args[0])
    print(f"{args[0]}: {len(verses)} verses, {sum(len(v.words) for v in verses)} rows")
    if "--show" in args:
        import json
        k = args[args.index("--show") + 1]
        v = next(v for v in verses if v.key == k)
        print(json.dumps(align(v), ensure_ascii=False, indent=1))
    if "--check" in args:
        enc = args[args.index("--encoding") + 1] if "--encoding" in args else "utf-8-sig"
        same, diff = check(verses, read_text(args[args.index("--check") + 1], enc))
        print(f"english_text = the publisher's text: {same} verses; differ: {len(diff)}")
        for k, got, want in diff[:20]:
            print(f"  {k}\n    tables: {got}\n    text:   {want}")
        return 1 if diff else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
