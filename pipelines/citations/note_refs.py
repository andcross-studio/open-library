"""The Scripture references in a footnote's text, from the sources' own tags (stdlib only): the pack's `footnote_refs`
rows, which the app's footnote sheet links (no reading of note prose in the app; content-contract.md, the lead
2026-11-25: ScriptureMentions was interim).

- **A book's notes:** the export's note `refs` (contract 0.8: osis, range and UTF-16 offsets into the note's `text`),
  carried on the paragraph by andcross_book.py.
- **The BSB's notes:** the publisher's USFM tags each reference in a note, `\\ref 2 Corinthians 4:6|2CO 4:6\\ref*`: its
  printed words and its target. Read once per build from bsb_usfm.zip (`BsbRefs`).
- **The other Bibles' notes (MSB, BLB, WEB, KJV), and the BSB's untagged ones:** the publisher tags only the first
  reference of a list ("Cited in \\ref Matthew 5:43…\\ref*, Matthew 19:19, …") and the other sources tag none. A note
  whose text is a BSB note's, word for word, takes that note's tags; every other reference the note prints is read
  once here (`read_printed`, house rule `note-refs-read`), with the rules and book names the app's interim
  ScriptureMentions used, so the links the reader shows stay the same while the app reads them from the pack. A book's
  notes are never read this way: their references are the export's.

Offsets are UTF-16 code units into the note's text, as every offset in the pack.
"""
from __future__ import annotations

import re
import zipfile

ONE_CHAPTER = {"Obad", "Phlm", "2John", "3John", "Jude"}


def u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def usfm_target(target: str, books: dict) -> str | None:
    """A \\ref target ("2CO 4:6", "PSA 22:1-3", "GEN 1:1-2:3", "JUD 3-4", "GEN 5") as OSIS; None if unreadable."""
    m = re.fullmatch(r"\s*([1-4]?[A-Z]{2,3})\s+(\d+)(?::(\d+))?(?:-(\d+)(?::(\d+))?)?\s*", target)
    if not m or m.group(1) not in books:
        return None
    b, c1, v1, x, v2 = books[m.group(1)], m.group(2), m.group(3), m.group(4), m.group(5)
    if v1 is None and b in ONE_CHAPTER:          # "JUD 3-4": verses of the book's one chapter
        c1, v1, x, v2 = "1", c1, ("1" if x else None), x
    start = f"{b}.{c1}" + (f".{v1}" if v1 else "")
    if x is None:
        return start
    if v1 is None:                               # a chapter range "GEN 1-2"
        return f"{start}-{b}.{x}"
    end = f"{b}.{x}.{v2}" if v2 else f"{b}.{c1}.{x}"
    return f"{start}-{end}"


def place(text: str, tagged: list[tuple[str, str]]) -> list[tuple[int, int, str]]:
    """Each (printed words, OSIS) found in `text`, in order, as (UTF-16 start, end, OSIS)."""
    out, pos = [], 0
    for label, osis in tagged:
        i = text.find(label, pos)
        if i < 0:
            i = text.find(label)
        if i < 0:
            continue
        out.append((u16(text[:i]), u16(text[:i + len(label)]), osis))
        pos = i + len(label)
    return sorted(set(out))


# The app's book names (canonical Bible book aliases): OSIS, name, aliases. Lower-cased names, OSIS ids and aliases name
# a book; nothing else does.
BOOKS = [
    ('Gen', 'Genesis', ['gen', 'ge', 'gn']), ('Exod', 'Exodus', ['exod', 'exo', 'ex']),
    ('Lev', 'Leviticus', ['lev', 'le', 'lv']), ('Num', 'Numbers', ['num', 'nu', 'nm']),
    ('Deut', 'Deuteronomy', ['deut', 'deu', 'dt']), ('Josh', 'Joshua', ['josh', 'jos']),
    ('Judg', 'Judges', ['judg', 'jdg', 'jg']), ('Ruth', 'Ruth', ['ruth', 'ru', 'rth']),
    ('1Sam', '1 Samuel', ['1sam', '1sa', '1 sam', '1 samuel', 'i samuel']),
    ('2Sam', '2 Samuel', ['2sam', '2sa', '2 sam', '2 samuel', 'ii samuel']),
    ('1Kgs', '1 Kings', ['1kgs', '1ki', '1 kgs', '1 kings', 'i kings']),
    ('2Kgs', '2 Kings', ['2kgs', '2ki', '2 kgs', '2 kings', 'ii kings']),
    ('1Chr', '1 Chronicles', ['1chr', '1ch', '1 chr', '1 chronicles']),
    ('2Chr', '2 Chronicles', ['2chr', '2ch', '2 chr', '2 chronicles']), ('Ezra', 'Ezra', ['ezra', 'ezr']),
    ('Neh', 'Nehemiah', ['neh', 'ne']), ('Esth', 'Esther', ['esth', 'est', 'es']), ('Job', 'Job', ['job', 'jb']),
    ('Ps', 'Psalms', ['ps', 'psa', 'psalm', 'pss', 'psalms']), ('Prov', 'Proverbs', ['prov', 'pro', 'pr', 'prv']),
    ('Eccl', 'Ecclesiastes', ['eccl', 'ecc', 'ec', 'qoh']),
    ('Song', 'Song of Songs', ['song', 'sng', 'song of solomon', 'song of songs', 'sos']),
    ('Isa', 'Isaiah', ['isa', 'is']), ('Jer', 'Jeremiah', ['jer', 'je', 'jr']),
    ('Lam', 'Lamentations', ['lam', 'la']), ('Ezek', 'Ezekiel', ['ezek', 'eze', 'ezk']),
    ('Dan', 'Daniel', ['dan', 'da', 'dn']), ('Hos', 'Hosea', ['hos', 'ho']), ('Joel', 'Joel', ['joel', 'jl']),
    ('Amos', 'Amos', ['amos', 'am']), ('Obad', 'Obadiah', ['obad', 'ob']),
    ('Jonah', 'Jonah', ['jonah', 'jon', 'jnh']), ('Mic', 'Micah', ['mic', 'mc']), ('Nah', 'Nahum', ['nah', 'na']),
    ('Hab', 'Habakkuk', ['hab', 'hb']), ('Zeph', 'Zephaniah', ['zeph', 'zep', 'zp']),
    ('Hag', 'Haggai', ['hag', 'hg']), ('Zech', 'Zechariah', ['zech', 'zec', 'zc']), ('Mal', 'Malachi', ['mal', 'ml']),
    ('Matt', 'Matthew', ['matt', 'mt', 'mat']), ('Mark', 'Mark', ['mark', 'mk', 'mrk']),
    ('Luke', 'Luke', ['luke', 'lk', 'luk']), ('John', 'John', ['john', 'jn', 'jhn']),
    ('Acts', 'Acts', ['acts', 'ac']), ('Rom', 'Romans', ['rom', 'ro', 'rm']),
    ('1Cor', '1 Corinthians', ['1cor', '1co', '1 cor', '1 corinthians', 'i corinthians']),
    ('2Cor', '2 Corinthians', ['2cor', '2co', '2 cor', '2 corinthians', 'ii corinthians']),
    ('Gal', 'Galatians', ['gal', 'ga']), ('Eph', 'Ephesians', ['eph', 'ephes']),
    ('Phil', 'Philippians', ['phil', 'php', 'pp']), ('Col', 'Colossians', ['col', 'co']),
    ('1Thess', '1 Thessalonians', ['1thess', '1th', '1 thess', '1 thessalonians']),
    ('2Thess', '2 Thessalonians', ['2thess', '2th', '2 thess', '2 thessalonians']),
    ('1Tim', '1 Timothy', ['1tim', '1ti', '1 tim', '1 timothy']),
    ('2Tim', '2 Timothy', ['2tim', '2ti', '2 tim', '2 timothy']), ('Titus', 'Titus', ['titus', 'tit']),
    ('Phlm', 'Philemon', ['phlm', 'phm', 'philem']), ('Heb', 'Hebrews', ['heb']), ('Jas', 'James', ['jas', 'jm']),
    ('1Pet', '1 Peter', ['1pet', '1pe', '1 pet', '1 peter']),
    ('2Pet', '2 Peter', ['2pet', '2pe', '2 pet', '2 peter']), ('1John', '1 John', ['1john', '1jn', '1 jn', '1 john']),
    ('2John', '2 John', ['2john', '2jn', '2 jn', '2 john']), ('3John', '3 John', ['3john', '3jn', '3 jn', '3 john']),
    ('Jude', 'Jude', ['jude', 'jud']), ('Rev', 'Revelation', ['rev', 're', 'rv', 'revelation', 'apocalypse']),
    ('Tob', 'Tobit', ['tob', 'tobit']), ('Jdt', 'Judith', ['jdt', 'judith']),
    ('AddEsth', 'Additions to Esther', ['addesth', 'esg']), ('Wis', 'Wisdom', ['wis', 'wisdom']),
    ('Sir', 'Sirach', ['sir', 'sirach', 'ecclesiasticus']), ('Bar', 'Baruch', ['bar', 'baruch']),
    ('PrAzar', 'Prayer of Azariah', ['prazar']), ('Sus', 'Susanna', ['sus', 'susanna']),
    ('Bel', 'Bel and the Dragon', ['bel']), ('1Macc', '1 Maccabees', ['1macc', '1ma', '1 macc', '1 maccabees']),
    ('2Macc', '2 Maccabees', ['2macc', '2ma', '2 macc', '2 maccabees']), ('1Esd', '1 Esdras', ['1esd', '1 esdras']),
    ('PrMan', 'Prayer of Manasseh', ['prman']), ('2Esd', '2 Esdras', ['2esd', '2 esdras']),
    ('EsthGr', 'Esther (Greek)', ['esthgr', 'greek esther', 'esther greek']),
    ('DanGr', 'Daniel (Greek)', ['dangr', 'greek daniel', 'daniel greek']),
    ('AddPs', 'Psalm 151', ['addps', 'ps151']), ('3Macc', '3 Maccabees', ['3macc', '3ma', '3 macc', '3 maccabees']),
    ('4Macc', '4 Maccabees', ['4macc', '4ma', '4 macc', '4 maccabees']),
    ('PssSol', 'Psalms of Solomon', ['psssol', 'pss sol', 'ps sol', 'pssol', 'psalms of solomon', 'ps of sol']),
    ('1En', '1 Enoch', ['1en', '1 en', '1 enoch', 'i enoch', 'enoch', 'book of enoch']), ('Odes', 'Odes', ['odes']),
]

BY_ALIAS = {}
for _o, _n, _a in BOOKS:
    BY_ALIAS[_n.lower()] = _o
    BY_ALIAS[_o.lower()] = _o
    for _x in _a:
        BY_ALIAS[_x] = _o
SINGLE_CHAPTER = {"Obad", "Phlm", "2John", "3John", "Jude", "PrMan", "AddPs"}
# a book (an optional 1/2/3 or I/II/III and one or two words, the first capitalised), an optional full stop, then chapter
# and verse: "40:3", "40.3", "xxxiv. 12", "13:4-7", "13:4–7"
PRINTED = re.compile(r"\b((?:[123]|I{1,3})\s?)?([A-Z][a-z]+(?:\s(?:of\s)?[A-Z][a-z]+)?)\.?\s+(\d{1,3}|[ivxlc]{1,8})"
                     r"\s?[:.,]\s?(\d{1,3})(?:\s?[-–]\s?(\d{1,3}))?\b")


def roman(s: str) -> int | None:
    v = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    total = prev = 0
    for ch in reversed(s):
        if ch not in v:
            return None
        n = v[ch]
        total += -n if n < prev else n
        prev = max(prev, n)
    return total


def _book(name: str, chapter: int, verse: int):
    key = name.lower().replace(".", "").strip()
    osis = BY_ALIAS.get(key) or BY_ALIAS.get(key.replace(" ", ""))
    if osis is None:
        return None
    if osis == "Ps" and chapter == 151:
        return "AddPs", 1, verse
    return osis, chapter, verse


def read_printed(text: str) -> list[tuple[int, int, str]]:
    """The references a note prints, as the app's ScriptureMentions read them: (UTF-16 start, end, OSIS)."""
    out = []
    for m in PRINTED.finditer(text):
        number, name, chapter_text, verse_text, end_text = m.groups()
        verse = int(verse_text)
        if number is not None:
            number = {"I": "1", "II": "2", "III": "3"}.get(number.strip(), number.strip())
        chapter = int(chapter_text) if chapter_text.isdigit() else roman(chapter_text)
        if not chapter or chapter <= 0 or verse <= 0:
            continue
        start = m.start()
        parsed = _book(" ".join(x for x in (number, name) if x), chapter, verse)
        if parsed is None and " " in name:
            last = name[name.rindex(" ") + 1:]
            parsed = _book(last, chapter, verse)
            start = m.start(2) + len(name) - len(last)
        if parsed is None:
            continue
        book, ch, v = parsed
        osis = f"{book}.{ch}.{v}"
        if end_text and int(end_text) > v:
            osis += f"-{book}.{ch}.{end_text}"
        out.append((u16(text[:start]), u16(text[:m.end()]), osis))
    return out


class BsbRefs:
    """A Bible note's references: the BSB's tags, where the note is a BSB note, and the rest read from its text."""

    def __init__(self, path, note_text, books: dict):
        """`note_text(raw)`: a USFM note body as the pack's plain text (build_corpus.usfm_note's text)."""
        self.by_text: dict[str, list] = {}
        z = zipfile.ZipFile(path)
        for n in z.namelist():
            if not n.lower().endswith(".usfm") or n.startswith("00-"):
                continue
            for body in re.findall(r"\\f (.*?)\\f\*", z.read(n).decode("utf-8-sig"), re.S):
                tagged = [(" ".join(w.split()), o) for w, t in re.findall(r"\\ref\s+([^|\\]*)\|([^\\]*)\\ref\*", body)
                          if (o := usfm_target(t, books))]
                if tagged:
                    text = note_text(body)
                    self.by_text.setdefault(text, place(text, tagged))

    def refs(self, text: str) -> list[tuple[int, int, str, str]]:
        """(UTF-16 start, end, OSIS, how): `tag` the publisher's, `read` read from the text (`note-refs-read`)."""
        tagged = [(a, b, o, "tag") for a, b, o in self.by_text.get(text, [])]
        read = [(a, b, o, "read") for a, b, o in read_printed(text)
                if all(b <= x or a >= y for x, y, *_ in tagged)]
        return sorted(set(tagged + read))
