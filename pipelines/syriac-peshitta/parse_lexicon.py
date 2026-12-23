#!/usr/bin/env python3
"""Parse checkpointed bilingual OCR JSON pages from Jennings (1926) and Payne Smith (1903)
into clean, deduplicated, NFC-normalized structured Syriac->English lexicon TSV files.

The published tables are in `data/lexicon/syriac/`. This writes to `build/lexicon/` unless told otherwise, and applies a table's
correction ledger (`<table>.corrections.jsonl` beside the published one) before writing, so a rebuild never loses a correction.

Pure Python 3.9+ stdlib. Zero SEDRA / ETCBC / CAL / NC / ND data.

Output TSV columns:
    id  lemma  consonantal_key  pos  short_gloss  definition  source  page

Usage:
    SYRPESHITTA_DATA=/path/to/syriac-peshitta-data \\
      python3 -I pipelines/syriac-peshitta/parse_lexicon.py --all
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402

PUBLISHED = (REPO_ROOT / "data" / "lexicon").resolve()

# Standard Syriac abjad order (22 consonants)
SYRIAC_ABJAD = "ܐܒܓܕܗܘܙܚܛܝܟܠܡܢܣܥܦܨܩܪܫܬ"
ABJAD_INDEX = {ch: idx for idx, ch in enumerate(SYRIAC_ABJAD)}

# Visually confusable Serto initial consonant pairs (only repaired when flanked by the same section letter)
CONFUSABLE_INITIALS: Dict[str, set[str]] = {
    "ܐ": {"ܙ", "ܕ", "ܪ", "ܠ"},
    "ܒ": {"ܟ", "ܢ"},
    "ܓ": {"ܠ", "ܥ"},
    "ܕ": {"ܪ", "ܙ", "ܐ"},
    "ܗ": {"ܚ", "ܣ"},
    "ܘ": {"ܙ", "ܕ", "ܪ", "ܝ"},
    "ܙ": {"ܕ", "ܪ", "ܐ", "ܘ"},
    "ܚ": {"ܝ", "ܗ", "ܥ"},
    "ܛ": {"ܨ", "ܬ"},
    "ܝ": {"ܚ", "ܢ", "ܘ"},
    "ܟ": {"ܒ", "ܢ", "ܡ"},
    "ܠ": {"ܐ", "ܥ", "ܓ"},
    "ܡ": {"ܣ", "ܟ"},
    "ܢ": {"ܝ", "ܒ", "ܟ"},
    "ܣ": {"ܡ", "ܩ", "ܦ"},
    "ܥ": {"ܨ", "ܓ", "ܠ"},
    "ܦ": {"ܩ", "ܣ"},
    "ܨ": {"ܥ", "ܛ"},
    "ܩ": {"ܦ", "ܣ"},
    "ܪ": {"ܕ", "ܙ", "ܘ"},
    "ܫ": {"ܣ", "ܬ"},
    "ܬ": {"ܛ", "ܐ"},
}

# Prefixes that legitimate derived forms can start with inside a root section
LEGIT_DERIVED_PREFIXES = ("ܐܬ", "ܡܬ", "ܡܫ", "ܡ", "ܬ")

SOURCE_META = {
    "jennings": {
        "source_id": "jennings-1926",
        "id_prefix": "syr:jennings",
        "ocr_subdir": "jennings-1926",
        "out_stem": "jennings-1926",
        "header": [
            "# Syriac-English Lexicon: William Jennings, Lexicon to the Syriac New Testament (Oxford: Clarendon Press, 1926; Pure Public Domain)",
            "# Source: Internet Archive lexicontosyriacn0000jenn.pdf (sha256 8f816ef06f43d6c14abc1dabe4cb2104b6ed796fdb6e9b1e787e3045c5603d69)",
            "# OCR: Tesseract 5 (Apache-2.0 eng + tessdata_best/syr.traineddata); zero SEDRA/ETCBC/CAL/NC/ND data.",
        ],
    },
    "payne-smith": {
        "source_id": "payne-smith-1903",
        "id_prefix": "syr:ps",
        "ocr_subdir": "payne-smith-1903",
        "out_stem": "payne-smith-1903",
        "header": [
            "# Syriac-English Lexicon: J. Payne Smith (Mrs. Margoliouth), A Compendious Syriac Dictionary (Oxford: Clarendon Press, 1903; Pure Public Domain)",
            "# Source: Internet Archive compendioussyria00payn.pdf (sha256 499e33f120257eab553c80504508132dcb72c26c4042b184225a492d45741ab2)",
            "# OCR: Tesseract 5 (Apache-2.0 eng + tessdata_best/syr.traineddata); zero SEDRA/ETCBC/CAL/NC/ND data.",
        ],
    },
}

# Scripture citation & bibliographic patterns marking the end of a concise short gloss
_BIBLE_REF_RE = re.compile(
    r"(?:(?:^|[\s,;:(])(?:[123I]|II|III|t|r|x)\s+)?"
    r"\b(?:"
    r"Mt|Matt|Mat|Mk|Mark|Lk|Luke|Jn|John|Ac|Acts|Rom|Cor|Gal|Eph|Phil|Col|"
    r"Thess|Tim|Tit|Philem|Phm|Heb|Jas|Pet|Jude|Rev|Apoc|"
    r"Gen|Ex|Exod|Lev|Num|Deut|Josh|Judg|Sam|Kgs|Chron|Ezra|Neh|Esth|"
    r"Job|Ps|Psa|Prov|Eccl|Cant|Isa|Is|Jer|Lam|Ezek|Dan|Hos|Joel|Amos|Obad|"
    r"Jon|Mic|Nah|Hab|Zeph|Hag|Zech|Mal|Wis|Sir|Macc|Bar|Tob|Jdt|"
    r"Sin\.?\s*Palimps|Cureton|Cur\.|Philox|Pesh|LXX|Targ|Onk|Hex|Lexx|BA|BB|"
    r"Chald|Aram|Ar\.|Arab|Assyr|Pers|Lat|Gr\.|Gk\.|cf\.|ib\.|ibid|passim"
    r")\.?\b"
)

# Leading grammatical boilerplate stripped before extracting short_gloss
# NOTE: Always requires an explicit period OR word boundary + whitespace so we never chop
# the first letter of words like "father", "perdition", "grief", "numeral", "Stone"!
_LEADING_GRAM_RE = re.compile(
    r"^(?:"
    r"(?:pl|sg|sing|abs|absol|emph|constr|st|rt|fr|from|denom|verb|part|act|pass|"
    r"pres|past|p|inf|infin|imp|imper|fut|dim|dimin|coll|collect|comp|compos|contr|"
    r"abbrev|irreg|anom|intr|intrans|trans|impers|indef|interrog|refl|rel|dem|pers|"
    r"usu|usually|rarely|properly|lit|metaph|esp|eccl|eccles|gram|prob|perh|gen|"
    r"com|c|m|f|fem|masc|adj|adv|prep|conj|pron|interj|subst|num|peal|pael|aphel|"
    r"ethpe|ethpeel|ethpa|ethpaal|ettaph|ethtaph|shaphel|shaph|eshtaph|esht|palpel|"
    r"pa|aph|pe|e-syr|w-syr|syr|heb|ar|arab|gr|gk|lat|pers|chald|aram|2nd\s+form|"
    r"1st\s+form|as\s+subst|used\s+as|with\s+suff|w\.\s*suff|"
    r"pronounced\s+[A-Za-z'’-]+|see\s+under|see\s+s\.?\s*v\.?)"
    r"(?:\.[\.,:;]*\s*|(?=\s|$)[,:;]*\s+)"
    r"|\([^)]{1,55}\)\s*"
    r"|[a-d1-4]\)\s*"
    r"|[IVX]+\.\s*"
    r")",
    re.IGNORECASE,
)


def default_data_dir() -> Path:
    env = os.environ.get("SYRPESHITTA_DATA")
    if env:
        return Path(env).expanduser()
    return HERE / ".data"


def clean_english_text(text: str) -> str:
    """Clean OCR-produced English definition text while keeping it readable and faithful."""
    if not text:
        return ""
    s = text.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    # De-hyphenate line-break hyphens ("hus- bandman" -> "husbandman")
    s = re.sub(r"([A-Za-z])-\s+([a-z])", r"\1\2", s)
    # Strip garbled inline-Syriac "~/" artifact (never valid English text)
    s = s.replace("~/", " ")
    # Fix very common Tesseract English glyph glitches in Clarendon serif print
    s = re.sub(r"(?:^|(?<=\s))@\s+(?=[a-z])", "a ", s)
    s = re.sub(r"(?:^|(?<=\s))£\s+", "f. ", s)
    s = re.sub(r"(?:^|(?<=\s))f,\s+", "f. ", s)
    s = re.sub(r"(?:^|(?<=\s))m,\s+", "m. ", s)
    s = re.sub(r"\s+([,;:.!?])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def infer_pos(eng_rest: str, full_def: str) -> str:
    """Infer a concise standard part-of-speech tag from the entry opening."""
    head = (eng_rest or full_def)[:120].strip()
    low = head.lower()

    # Explicit grammatical labels near the start of the entry
    if re.search(r"\b(?:denom\.?\s*verb|peal|pael|aphel|ethpe|ethpeel|ethpa|ethpaal|ettaph|shaphel|eshtaph|palpel)\b", low[:65]):
        return "verb"
    if re.match(r"^(?:\([^)]+\)\s*)?(?:fut\.|imp\.|imper\.|inf\.|infin\.|act\.\s*part\.|pass\.\s*part\.|pres\.\s*part\.|p\.\s*part\.|part\.)", low):
        if re.search(r"\b(?:as\s+subst|m\.|f\.)\b", low[:55]) and not re.search(r"\bto\s+[a-z]{2,}\b", low[:80]):
            return "noun"
        if re.search(r"\badj\.", low[:55]):
            return "adj"
        return "verb"
    if re.search(r"(?:^|\s)(?:adv\.|adverb\b)", low[:45]):
        return "adv"
    if re.search(r"(?:^|\s)(?:prep\.|preposition\b)", low[:45]):
        return "prep"
    if re.search(r"(?:^|\s)(?:conj\.|conjunction\b)", low[:45]):
        return "conj"
    if re.search(r"(?:^|\s)(?:pron\.|pronoun\b)", low[:45]):
        return "pron"
    if re.search(r"(?:^|\s)(?:interj\.|interjection\b)", low[:45]) or re.match(r"^(?:oh!|ah!|woe!|lo!|behold!|alas!)", low):
        return "interj"
    if re.search(r"\b(?:as\s+a\s+numeral|numeral|cardinal|ordinal)\b", low[:55]):
        return "num"
    if re.search(r"(?:^|\s)(?:adj\.|verbal\s+adj\.|adjective\b)", low[:55]):
        return "adj"
    if re.search(r"(?:^|\s)(?:m\.|f\.|c\.|com\.\s*gen\.|subst\.|fem\.|masc\.|coll\.)", low[:55]):
        return "noun"
    if re.match(r"^(?:pl\.\s+\S+\s+)?(?:m\.|f\.|c\.)", low):
        return "noun"
    if re.match(r"^(?:to\s+[a-z]{2,}|did\s+[a-z]{2,}|was\s+[a-z]{2,}|has\s+[a-z]{2,})\b", low):
        return "verb"

    # Proper noun heuristic (starts with a capitalized name followed by biographical/geographical note)
    m_prop = re.match(r"^([A-Z][a-z]{2,})(?:,\s|\s+(?:the|a|an|son|daughter|father|mother|wife|king|city|town|village|river|region|province|tribe|mountain|island|ancestor|patronymic|disciple|apostle|prophet|bishop|emperor|brother|sister|in|of|at)\b)", head)
    if m_prop and m_prop.group(1).lower() not in {"god", "lord", "spirit", "christ", "see", "from", "root", "with", "used", "also", "the", "this", "that", "when", "where", "here", "not", "only", "same", "some", "many", "more", "most", "other", "another", "properly", "generally", "usually", "rarely", "literally", "metaphorically"}:
        return "proper"

    # Jennings past-tense verb openings ("came,", "went,", "drew,", "gushed,", "met,", "shewed,")
    if re.match(r"^[a-z]{3,}(?:ed|ew|ame|ent|oke|ook|ought|aid|old|ung|ank|ore|orn)\b", head):
        return "verb"

    # Generic fallback from gloss syntax
    if re.match(r"^(?:a|an|the)\s+[a-z]{2,}", low):
        return "noun"
    return ""


def _strip_garbled_inline_syriac(s: str) -> str:
    """Remove isolated OCR garbage tokens left when English Tesseract scanned inline Syriac."""
    out_toks: List[str] = []
    for tok in s.split():
        core = tok.strip(".,;:!?()[]\"'—–-")
        if not core:
            continue
        # Drop tokens containing backslashes, pipes, braces, or weird mixed punctuation+case
        if any(ch in tok for ch in ("\\", "|", "{", "}", "^", "~", "§", "¥", "£", "»", "«", "°")):
            continue
        # Drop high-symbol-ratio tokens (garbled Syriac like "J3ycuds", "Wess?’", "JN&Sx", "l!s0?")
        alpha = sum(1 for c in core if c.isalpha())
        if len(core) >= 2 and alpha / len(core) < 0.65 and not re.fullmatch(r"\d+[a-z]?", core):
            continue
        # Drop camelCase/weird internal caps like "LaNss", "JNs858", "Mase" (short mixed caps)
        if re.search(r"[a-z][A-Z]", core) or re.search(r"[A-Z]{2,}[a-z]", core):
            continue
        out_toks.append(tok)
    return " ".join(out_toks)


def extract_short_gloss(eng_rest: str, full_def: str, pos: str) -> str:
    """Extract a clean, concise English gloss (1-6 words, max ~68 chars) from the entry."""
    text = clean_english_text(full_def or eng_rest)
    if not text:
        return ""

    cur = text

    # Payne Smith & Jennings grammatical preamble jump:
    # 1. If a verb preamble ("fut. ..., part. ..., APHEL of ...") is followed by "to <verb>" or "a) to <verb>",
    #    jump straight to the English infinitive gloss!
    if pos == "verb" or re.search(r"\b(?:fut\.|act\.\s*part|pass\.\s*part|pres\.\s*part|aphel|pael|ethpe|ethpa|shaphel|eshtaph|peal)\b", cur[:140], re.IGNORECASE):
        m_to = re.search(r"(?:\ba\)\s+|\b1\.\s+|[\.;:,]\s+|\s)(to\s+[a-z]{2,}\b.+)", cur[:280])
        if m_to:
            cur = m_to.group(1).strip()

    # 2. If there is a sense marker "a)" within the first 180 chars after POS/forms preamble, jump there
    m_sense_a = re.search(r"(?:^|[\s\.;:])(?:a\)|1\.)\s+([A-Za-z].+)", cur[:200])
    if m_sense_a and m_sense_a.start() < 160 and not cur.startswith("to "):
        cur = m_sense_a.group(1).strip()
    elif not cur.startswith("to "):
        # 3. Jump past Payne Smith's leading forms/root/POS preamble:
        #    e.g. "pl. <syr> rt. <syr>. m. a loss" or "f. <syr> pl. m. <syr>, f. <syr> adj. from <syr>. fatherly"
        m_pos_end = None
        for m in re.finditer(
            r"(?:^|\s)(?:com\.\s*gen\.|verbal\s+adj\.|adj\.|adv\.|prep\.|conj\.|pron\.|interj\.|subst\.|m\.|f\.|c\.)\s*(?:(?:from|fr\.|rt\.|of)\s+\S+(?:\s+\S+)?[.,;:]?\s*)?",
            cur[:140],
            re.IGNORECASE,
        ):
            tail = cur[m.end():].strip()
            if len(tail) >= 3 and re.search(r"[a-z]{2,}", tail[:40]):
                m_pos_end = m
        if m_pos_end is not None:
            cur = cur[m_pos_end.end():].strip()

    # 4. Strip any remaining leading grammatical tokens iteratively (up to 6 layers)
    for _ in range(6):
        m_rt = re.match(
            r"^(?:rt\.?|from|fr\.?|pl\.?|emph\.?|abs\.?|constr\.?\s*st\.?|dim\.?\s*of|fem\.?\s*of|f\.?\s*of|m\.?\s*of|pass\.?\s*part\.?|act\.?\s*part\.?|pres\.?\s*part\.?|p\.?\s*part\.?|fut\.?|inf\.?|infin\.?|imp\.?|imper\.?|same\s+as)\s+\S+(?:\s+\S+)?[.,;:]*\s*",
            cur,
            re.IGNORECASE,
        )
        if m_rt:
            nxt = cur[m_rt.end():].strip()
            if len(nxt) >= 3:
                cur = nxt
                continue
        m_g = _LEADING_GRAM_RE.match(cur)
        if m_g:
            nxt = cur[m_g.end():].strip()
            if len(nxt) >= 2:
                cur = nxt
                continue
        break

    # Cut at first Bible reference or scholarly note
    m_ref = _BIBLE_REF_RE.search(cur)
    if m_ref and m_ref.start() >= 3:
        cur = cur[: m_ref.start()].strip()

    # Cut at first semicolon or period (unless abbreviation like "e.g." / "i.e." / "S.")
    parts = re.split(r";|\.(?:\s|$)(?<!\be\.g\.\s)(?<!\bi\.e\.\s)(?<!\bSt\.\s)(?<!\bS\.\s)", cur, maxsplit=1)
    gloss = parts[0].strip(" ,;:-—–()")

    # Remove garbled inline Syriac tokens
    gloss = _strip_garbled_inline_syriac(gloss)
    gloss = re.sub(r"\([^)]*$", "", gloss).strip(" ,;:-—–()")
    gloss = re.sub(r"\s+([,;:])", r"\1", gloss)
    gloss = re.sub(r"\s{2,}", " ", gloss).strip(" ,;:-—–")

    # Trim overly long glosses cleanly at comma/word boundary
    if len(gloss) > 68:
        cut = gloss[:68]
        if "," in cut and cut.rfind(",") >= 18:
            gloss = cut[: cut.rfind(",")].strip()
        elif " " in cut:
            gloss = cut[: cut.rfind(" ")].strip(" ,;:")
        else:
            gloss = cut

    # Fallback: if cleaning stripped everything, take first clean English phrase from full_def
    if len(gloss) < 2:
        fallback = _strip_garbled_inline_syriac(clean_english_text(full_def))
        m_ref2 = _BIBLE_REF_RE.search(fallback)
        if m_ref2 and m_ref2.start() >= 3:
            fallback = fallback[: m_ref2.start()]
        gloss = fallback.split(";")[0].split(".")[0].strip(" ,;:-—–()")[:68]

    return gloss


def infer_page_letter_ranges(
    pages_data: Sequence[Dict[str, Any]],
    *,
    is_payne_smith: bool = False,
) -> Tuple[Dict[int, str], Dict[int, Set[str]]]:
    """Infer the primary Syriac alphabetical letter AND the allowed set of initial letters
    for each PDF page via global monotonic dynamic programming (isotonic alignment).

    Unlike a greedy forward pass (which a single noisy page can derail across subsequent
    letters), global DP finds the optimal non-decreasing abjad assignment L[0] <= ... <= L[N-1]
    maximizing total headword-initial agreement across the entire dictionary.
    Payne Smith Addenda pages (pdf_page >= 640) allow all letters.
    """
    n_letters = len(SYRIAC_ABJAD)
    main_pages: List[Tuple[int, collections.Counter[int]]] = []
    addenda_pages: List[int] = []

    for pdata in pages_data:
        pg = int(pdata["pdf_page"])
        if is_payne_smith and pg >= 640:
            addenda_pages.append(pg)
            continue
        counts: collections.Counter[int] = collections.Counter()
        for col in pdata.get("columns", []):
            for ln in col.get("lines", []):
                if ln.get("is_entry_start") and ln.get("headwords"):
                    hw0 = ln["headwords"][0]
                    ck = sn.consonantal_key(hw0).replace(" ", "")
                    if ck and ck[0] in ABJAD_INDEX:
                        counts[ABJAD_INDEX[ck[0]]] += 1
        main_pages.append((pg, counts))

    primary_map: Dict[int, str] = {}
    allowed_map: Dict[int, Set[str]] = {}

    if main_pages:
        m = len(main_pages)
        # dp[i][c] = best score assigning page i to abjad index c (non-decreasing)
        # Tiny transition penalty (-0.1) breaks ties in favor of staying on the same letter
        dp = [[0.0] * n_letters for _ in range(m)]
        back = [[0] * n_letters for _ in range(m)]
        for c in range(n_letters):
            dp[0][c] = float(main_pages[0][1].get(c, 0))
            back[0][c] = c

        for i in range(1, m):
            cnts = main_pages[i][1]
            best_prev_val = -1e18
            best_prev_c = 0
            for c in range(n_letters):
                # Best previous state <= c (staying on c avoids the tiny transition tie-breaker)
                if dp[i - 1][c] > best_prev_val:
                    best_prev_val = dp[i - 1][c]
                    best_prev_c = c
                stay = dp[i - 1][c]
                step = best_prev_val - 0.1
                if stay >= step:
                    dp[i][c] = stay + cnts.get(c, 0)
                    back[i][c] = c
                else:
                    dp[i][c] = step + cnts.get(c, 0)
                    back[i][c] = best_prev_c

        # Backtrack globally optimal monotonic letter sequence
        assigned = [0] * m
        assigned[m - 1] = max(range(n_letters), key=lambda c: dp[m - 1][c])
        for i in range(m - 1, 0, -1):
            assigned[i - 1] = back[i][assigned[i]]

        for i, (pg, _) in enumerate(main_pages):
            c = assigned[i]
            primary_map[pg] = SYRIAC_ABJAD[c]
            lo = assigned[i - 1] if i > 0 else c
            hi = assigned[i + 1] if i + 1 < m else c
            allowed_map[pg] = {SYRIAC_ABJAD[k] for k in range(lo, hi + 1)}

    for pg in addenda_pages:
        primary_map[pg] = "ܐ"
        allowed_map[pg] = set(SYRIAC_ABJAD)

    return primary_map, allowed_map


def _is_allowed_headword_start(
    ck_compact: str,
    allowed_letters: Set[str],
    *,
    is_payne_smith: bool,
) -> bool:
    if not ck_compact:
        return False
    if ck_compact[0] in allowed_letters:
        return True
    # Payne Smith occasionally nests Ethpe/Ethpa/Aphel/Shaphel sub-entries under a root section
    if is_payne_smith:
        for pref in ("ܐܬܬ", "ܡܬܬ", "ܐܫܬ", "ܡܫܬ", "ܐܬ", "ܡܬ", "ܐ", "ܡ", "ܬ"):
            if ck_compact.startswith(pref) and len(ck_compact) > len(pref):
                if ck_compact[len(pref)] in allowed_letters:
                    return True
    return False


def repair_headword(
    raw_hw: str,
    page_letter: str,
    allowed_letters: Set[str],
    prev_letter: Optional[str],
    next_letter: Optional[str],
    *,
    is_primary: bool,
    is_payne_smith: bool = False,
) -> Optional[str]:
    """Normalize and gently repair OCR artifacts on a Syriac headword using the page's
    monotonic alphabetical section (rejecting cross-section OCR garbage)."""
    hw = sn.normalize_syriac(raw_hw)
    if not hw:
        return None

    # Split into whitespace-separated Syriac tokens
    toks = [t for t in hw.split() if sn.syriac_char_count(t) > 0]
    if not toks:
        return None

    # If leading token(s) don't start with an allowed letter, but a subsequent token does
    # (e.g. "ܣܦ ܝ ܡܢ" on a `ܡ` page -> "ܡܢ", or "ܐ ܪܘܚܐ" on a `ܪ` page -> "ܪܘܚܐ"), trim leading noise!
    if len(toks) >= 2:
        ck0 = sn.consonantal_key(toks[0]).replace(" ", "")
        if not _is_allowed_headword_start(ck0, allowed_letters, is_payne_smith=is_payne_smith):
            for k in range(1, len(toks)):
                ckk = sn.consonantal_key(toks[k]).replace(" ", "")
                if _is_allowed_headword_start(ckk, allowed_letters, is_payne_smith=is_payne_smith):
                    toks = toks[k:]
                    break

    # Strip trailing 1-consonant artifact token after a multi-consonant headword
    if len(toks) >= 2:
        ck_last = sn.consonantal_key(toks[-1]).replace(" ", "")
        if len(ck_last) == 1 and ck_last not in {"ܐ", "ܒ", "ܕ", "ܠ"}:
            toks = toks[:-1]

    joined = " ".join(toks)
    ck = sn.consonantal_key(joined).replace(" ", "")
    if not ck:
        return None

    # Reject single-consonant junk unless it matches an allowed page letter
    if len(ck) == 1 and ck not in allowed_letters:
        return None

    # Comma glued onto the front of the first word and misread as ܕ/ܙ (e.g. `ܕܡܶܠܹܐ` on a `ܡ` page!)
    if (
        len(ck) >= 3
        and ck[0] in ("ܕ", "ܙ")
        and ck[0] not in allowed_letters
        and ck[1] in allowed_letters
    ):
        m_lead = re.match(r"^[ܕܙ][\u0730-\u074a\u0304\u0307\u0308\u0323\u0331\u0711]*", joined)
        if m_lead:
            joined = joined[m_lead.end():].strip()
            ck = sn.consonantal_key(joined).replace(" ", "")

    # Collapse accidental Tesseract-syr intra-word space after non-connecting letters
    # (e.g. `ܐܒܪ ܗܡ` -> `ܐܒܪܗܡ`) unless it is a genuine Syriac construct phrase (`ܒܪ ܐܢܫܐ`, `ܒܝܬ ...`).
    MULTI_WORD_PREFIXES = {"ܒܪ", "ܒܪܬ", "ܒܢܝ", "ܒܝܬ", "ܒܥܠ", "ܪܝܫ", "ܠܐ", "ܡܢ", "ܥܠ", "ܟܠ", "ܐܝܟ", "ܩܕܡ", "ܒܬܪ"}
    if " " in joined:
        parts = joined.split()
        ck0_p = sn.consonantal_key(parts[0]).replace(" ", "")
        if len(parts) == 2 and ck0_p not in MULTI_WORD_PREFIXES:
            joined = "".join(parts)
            ck = sn.consonantal_key(joined).replace(" ", "")

    # Single-letter initial glyph confusion repair (ONLY for primary headword flanked by exact page_letter neighbors)
    if (
        is_primary
        and len(ck) >= 2
        and ck[0] not in allowed_letters
        and prev_letter == page_letter
        and next_letter == page_letter
        and not _is_allowed_headword_start(ck, allowed_letters, is_payne_smith=is_payne_smith)
        and ck[0] in CONFUSABLE_INITIALS.get(page_letter, set())
    ):
        for idx_ch, ch in enumerate(joined):
            if ch in sn.SYRIAC_CONSONANTS:
                joined = joined[:idx_ch] + page_letter + joined[idx_ch + 1:]
                ck = sn.consonantal_key(joined).replace(" ", "")
                break

    # Final alphabetical section invariant: reject cross-section OCR garbage on primary headwords!
    if is_primary and not _is_allowed_headword_start(ck, allowed_letters, is_payne_smith=is_payne_smith):
        return None

    return sn.normalize_syriac(joined)


def parse_source_pages(
    source_key: str,
    ocr_dir: Path,
    *,
    max_def_chars: int = 480,
) -> List[Dict[str, Any]]:
    """Reconstruct and clean all dictionary entries from `<ocr_dir>/pages/p*.json`."""
    meta = SOURCE_META[source_key]
    pages_dir = ocr_dir / "pages"
    json_files = sorted(pages_dir.glob("p*.json"))
    if not json_files:
        raise FileNotFoundError(f"No OCR page JSONs found in {pages_dir}")

    is_ps = source_key == "payne-smith"
    pages_data = [json.loads(jf.read_text(encoding="utf-8")) for jf in json_files]
    page_letters, allowed_map = infer_page_letter_ranges(pages_data, is_payne_smith=is_ps)

    # Pass 1: Flatten all columns/lines in reading order and group into raw entries
    raw_entries: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for pdata in pages_data:
        pdf_page = int(pdata["pdf_page"])
        printed_page = int(pdata.get("printed_page", pdf_page))
        for col in pdata.get("columns", []):
            for ln in col.get("lines", []):
                if ln.get("is_entry_start") and ln.get("headwords"):
                    if current is not None:
                        raw_entries.append(current)
                    current = {
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "page_letter": page_letters.get(pdf_page, "ܐ"),
                        "allowed_letters": allowed_map.get(pdf_page, set(SYRIAC_ABJAD)),
                        "headwords": list(ln["headwords"]),
                        "eng_rest": ln.get("eng_rest", ""),
                        "body_lines": [ln.get("eng_rest", "")],
                    }
                elif current is not None:
                    txt = ln.get("eng_full", "").strip()
                    if txt:
                        current["body_lines"].append(txt)

    if current is not None:
        raw_entries.append(current)

    # Pass 2: Repair headwords with neighbor alphabetical context & expand multi-form headwords
    raw_firsts: List[Optional[str]] = []
    for ent in raw_entries:
        ck0 = sn.consonantal_key(ent["headwords"][0]).replace(" ", "")
        raw_firsts.append(ck0[0] if ck0 else None)

    expanded: List[Dict[str, Any]] = []
    for idx, ent in enumerate(raw_entries):
        pg_letter = ent["page_letter"]
        allowed_letters = ent["allowed_letters"]
        prev_l = raw_firsts[idx - 1] if idx > 0 else pg_letter
        next_l = raw_firsts[idx + 1] if idx + 1 < len(raw_entries) else pg_letter

        full_def = clean_english_text(" ".join(ent["body_lines"]))
        eng_rest = clean_english_text(ent["eng_rest"])
        if len(full_def) < 3:
            continue

        pos = infer_pos(eng_rest, full_def)
        short_gloss = extract_short_gloss(eng_rest, full_def, pos)
        if not short_gloss or len(short_gloss) < 2:
            continue

        # Truncate very long definitions cleanly for compact TSV storage
        if len(full_def) > max_def_chars:
            cut = full_def[:max_def_chars]
            if " " in cut:
                cut = cut[: cut.rfind(" ")]
            full_def_out = cut.rstrip(" ,;:") + "…"
        else:
            full_def_out = full_def

        seen_ck_in_entry: List[str] = []   # in order: a set gave another "first" headword, and another table, on every run
        for hw_i, raw_hw in enumerate(ent["headwords"]):
            repaired = repair_headword(
                raw_hw,
                pg_letter,
                allowed_letters,
                prev_l,
                next_l,
                is_primary=(hw_i == 0),
                is_payne_smith=is_ps,
            )
            if not repaired:
                continue
            ck = sn.consonantal_key(repaired)
            ck_compact = ck.replace(" ", "")
            # Filter out obvious OCR noise headwords (and multi-word runs of > 2 space-separated tokens)
            if not ck_compact or len(ck_compact) > 20 or len(ck.split()) > 2:
                continue
            if len(ck_compact) == 1 and pos != "num" and ck_compact not in {"ܐ", "ܒ", "ܕ", "ܘ", "ܠ"}:
                continue
            # Secondary headwords must also obey alphabetical section (or share >=2 consonants with primary
            # AND start with an allowed letter or derived prefix — never emit a second word like `ܪܘܚܐ` on a `ܡ` page!)
            if hw_i > 0:
                if not _is_allowed_headword_start(ck_compact, allowed_letters, is_payne_smith=is_ps):
                    continue
                if seen_ck_in_entry:
                    prim_ck = seen_ck_in_entry[0].replace(" ", "")
                    shared = sum(1 for ch in set(ck_compact) if ch in prim_ck)
                    if shared < 2:
                        continue
            if ck in seen_ck_in_entry:
                continue
            seen_ck_in_entry.append(ck)

            expanded.append(
                {
                    "lemma": repaired,
                    "consonantal_key": ck,
                    "pos": pos,
                    "short_gloss": short_gloss,
                    "definition": full_def_out,
                    "source": meta["source_id"],
                    "page": str(ent["printed_page"]),
                    "_pdf_page": ent["pdf_page"],
                    "_is_primary": hw_i == 0,
                }
            )

    # Pass 3: Deduplicate by (consonantal_key, short_gloss_norm) while allowing true homographs
    # (e.g., ܚܘܒܐ "debt" vs ܚܘܒܐ "love", ܐܬܐ "came" vs ܐܬܐ "sign")!
    deduped: List[Dict[str, Any]] = []
    seen_exact: Dict[Tuple[str, str], int] = {}
    per_key_count: collections.Counter[str] = collections.Counter()

    for row in expanded:
        ck = row["consonantal_key"]
        # Normalize gloss key for near-duplicate detection
        gkey = re.sub(r"[^a-z]+", " ", row["short_gloss"].lower()).strip()[:28]
        pair = (ck, gkey)
        if pair in seen_exact:
            # Keep whichever has the cleaner/richer entry (prefer primary & vocalized lemma)
            prev_idx = seen_exact[pair]
            prev = deduped[prev_idx]
            if (len(row["lemma"]) > len(prev["lemma"]) and row["_is_primary"]) or (
                not prev["_is_primary"] and row["_is_primary"]
            ):
                deduped[prev_idx] = row
            continue
        # Cap homographs per identical consonantal_key at 4 to avoid OCR spam
        if per_key_count[ck] >= 4:
            continue
        seen_exact[pair] = len(deduped)
        per_key_count[ck] += 1
        deduped.append(row)

    # Pass 4: Assign deterministic stable IDs in canonical order (page, consonantal_key, lemma)
    id_prefix = meta["id_prefix"]
    final_rows: List[Dict[str, str]] = []
    for idx, row in enumerate(deduped, 1):
        final_rows.append(
            {
                "id": f"{id_prefix}:{idx:05d}",
                "lemma": row["lemma"],
                "consonantal_key": row["consonantal_key"],
                "pos": row["pos"],
                "short_gloss": row["short_gloss"],
                "definition": row["definition"],
                "source": row["source"],
                "page": row["page"],
            }
        )
    return final_rows


def apply_ledger(rows: List[Dict[str, str]], ledger: Path) -> int:
    """Apply a ledger of `set` operations: fields of the row with this id. A row that isn't there, or that no longer reads as the
    ledger's `before`, stops the build: the ledger was made for another parse. Returns how many were applied."""
    if not ledger.is_file():
        return 0
    by_id = {r["id"]: r for r in rows}
    done = 0
    for n, line in enumerate(ledger.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        op = json.loads(line)
        row = by_id.get(op["id"])
        if op["op"] != "set" or row is None:
            raise ValueError(f"{ledger.name}:{n}: {op['op']} {op['id']}: no such row or operation")
        for field, before in op["before"].items():
            if row.get(field) != before:
                raise ValueError(f"{ledger.name}:{n}: {op['id']} {field} is {row.get(field)!r}, the ledger expects {before!r}")
        row.update(op["after"])
        done += 1
    return done


def refuse_published(out_dir: Path) -> None:
    """Stop before anything is written where published tables are: this repository's lexicon folder, or any folder with a correction
    ledger in it (another checkout's). A published table changes only through its ledger, and its ids never change."""
    real = out_dir.resolve()
    if real == PUBLISHED or PUBLISHED in real.parents or (real.is_dir() and any(real.glob("*.corrections.jsonl"))):
        raise SystemExit(f"parse_lexicon: {out_dir} holds published tables, and this never writes over one. Write to build/lexicon/ and compare.")


def write_lexicon_tsvs(
    source_key: str,
    rows: Sequence[Dict[str, str]],
    out_dir: Path,
    *,
    max_file_bytes: int = 4_200_000,
) -> List[Path]:
    """Write structured lexicon TSV(s), automatically splitting into `-a.tsv`, `-b.tsv`, ...
    if a single file would exceed `max_file_bytes` (keeping well below the 5 MiB OSS gate)."""
    refuse_published(out_dir)
    meta = SOURCE_META[source_key]
    out_dir.mkdir(parents=True, exist_ok=True)
    header_block = "\n".join(meta["header"]) + "\n"
    col_line = "id\tlemma\tconsonantal_key\tpos\tshort_gloss\tdefinition\tsource\tpage\n"

    def fmt_row(r: Dict[str, str]) -> str:
        vals = [
            r["id"],
            r["lemma"],
            r["consonantal_key"],
            r["pos"],
            r["short_gloss"],
            r["definition"],
            r["source"],
            r["page"],
        ]
        # Strip any stray tabs/newlines
        safe = [v.replace("\t", " ").replace("\n", " ").replace("\r", " ") for v in vals]
        return "\t".join(safe) + "\n"

    formatted = [fmt_row(r) for r in rows]
    total_bytes = len((header_block + col_line).encode("utf-8")) + sum(
        len(line.encode("utf-8")) for line in formatted
    )

    # Clean old outputs for this source stem before writing
    stem = meta["out_stem"]
    for old in out_dir.glob(f"{stem}*.tsv"):
        old.unlink()

    written: List[Path] = []
    if total_bytes <= max_file_bytes:
        p = out_dir / f"{stem}.tsv"
        with p.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(header_block)
            fh.write(col_line)
            fh.writelines(formatted)
        written.append(p)
        return written

    # Split cleanly into alphabetical/sequential parts under max_file_bytes
    part_idx = 0
    cur_lines: List[str] = []
    cur_bytes = len((header_block + col_line).encode("utf-8"))

    def flush_part() -> None:
        nonlocal part_idx, cur_lines, cur_bytes
        if not cur_lines:
            return
        suffix = chr(ord("a") + part_idx)
        p = out_dir / f"{stem}-{suffix}.tsv"
        with p.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(header_block)
            fh.write(f"# Part {suffix} (split to remain < 4.5 MiB for OSS repo gate)\n")
            fh.write(col_line)
            fh.writelines(cur_lines)
        written.append(p)
        part_idx += 1
        cur_lines = []
        cur_bytes = len((header_block + col_line).encode("utf-8")) + 80

    for line in formatted:
        lb = len(line.encode("utf-8"))
        if cur_lines and cur_bytes + lb > max_file_bytes:
            flush_part()
        cur_lines.append(line)
        cur_bytes += lb
    flush_part()
    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Parse OCR JSON checkpoints into structured Syriac lexicon TSVs.")
    ap.add_argument("--source", choices=sorted(SOURCE_META.keys()), default=None)
    ap.add_argument("--all", action="store_true", help="Parse both jennings and payne-smith")
    ap.add_argument("--data-dir", type=Path, default=default_data_dir())
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "build" / "lexicon")
    ap.add_argument("--ledger-dir", type=Path, default=REPO_ROOT / "data" / "lexicon" / "syriac")
    ap.add_argument("--max-def-chars", type=int, default=480)
    args = ap.parse_args(argv)

    sources = sorted(SOURCE_META.keys()) if args.all else ([args.source] if args.source else ["jennings"])
    data_dir = args.data_dir.expanduser().resolve()
    refuse_published(args.out_dir)   # before the minutes of parsing

    for src in sources:
        ocr_dir = data_dir / "ocr-out" / SOURCE_META[src]["ocr_subdir"]
        rows = parse_source_pages(src, ocr_dir, max_def_chars=args.max_def_chars)
        if src == "payne-smith":   # numbered by position, and its published ids are fixed: this output is only for comparing
            print("[parse_lexicon] payne-smith: the ids here are not the published ones; its ledger belongs to the published table")
        fixed = 0 if src == "payne-smith" else apply_ledger(rows, args.ledger_dir / f"{SOURCE_META[src]['out_stem']}.corrections.jsonl")
        files = write_lexicon_tsvs(src, rows, args.out_dir)
        uniq_keys = len({r["consonantal_key"] for r in rows})
        sizes = ", ".join(f"{f.name} ({f.stat().st_size / 1024:.1f} KiB)" for f in files)
        print(f"[parse_lexicon] {src}: {len(rows)} entries ({uniq_keys} unique consonantal keys), {fixed} corrections applied -> {sizes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
