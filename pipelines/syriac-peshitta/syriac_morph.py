#!/usr/bin/env python3
"""Clean-room Classical Syriac morphological analyzer & lemmatizer for the Peshitta NT.

Pure Python 3.9+ standard library. Uses ONLY our pure public-domain lexicons
(Jennings 1926 & Payne Smith 1903 in `data/lexicon/syriac/`) and standard
published Classical Syriac grammar (proclitics, possessive/object suffixes,
nominal states/plurals/seyame, Peal/Pael/Aphel/Ethpeel/Ethpaal/Ettaphal/Shaphel
verbal inflection, weak-root restoration, and optional read-only parallel Greek NT
gloss disambiguation from `original.sqlite`).

ZERO SEDRA / ETCBC / CAL / NC / ND data.

Usage:
    python3 -I pipelines/syriac-peshitta/syriac_morph.py \\
      --corpus data/scripture/peshitta-nt-mosul1891.tsv \\
      --lexicon-dir data/lexicon/syriac \\
      --verses Matt.1.1,Matt.4.11,Mark.1.1,John.1.1,John.3.16,Rom.8.1,1Cor.13.4,Heb.1.1
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import json
import re
import sqlite3
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import syriac_norm as sn  # noqa: E402

# ---------------------------------------------------------------------------
# Clean-room Classical Syriac grammar tables
# ---------------------------------------------------------------------------

# Proclitic prefixes in canonical Syriac order (W + D + B/L, plus B/L + D)
PROCLITICS: Tuple[Tuple[str, str], ...] = (
    ("ܘܕܒ", "conj+rel+prep:in"),
    ("ܘܕܠ", "conj+rel+prep:to"),
    ("ܘܒܕ", "conj+prep:in+rel"),
    ("ܘܠܕ", "conj+prep:to+rel"),
    ("ܘܒ", "conj+prep:in"),
    ("ܘܠ", "conj+prep:to"),
    ("ܘܕ", "conj+rel"),
    ("ܕܒ", "rel+prep:in"),
    ("ܕܠ", "rel+prep:to"),
    ("ܒܕ", "prep:in+rel"),
    ("ܠܕ", "prep:to+rel"),
    ("ܘ", "conj"),
    ("ܕ", "rel"),
    ("ܒ", "prep:in"),
    ("ܠ", "prep:to"),
)

# Preposition + pronominal suffix forms (single-letter ܒ/ܠ and short prepositions)
# Maps consonantal form -> (lemma_consonantal_key, morph_tag)
PREP_SUFFIX_FORMS: Dict[str, Tuple[str, str]] = {
    # ܒ (in, by, with)
    "ܒܝ": ("ܒ", "prep+1s"),
    "ܒܟ": ("ܒ", "prep+2ms"),
    "ܒܟܝ": ("ܒ", "prep+2fs"),
    "ܒܗ": ("ܒ", "prep+3s"),
    "ܒܢ": ("ܒ", "prep+1p"),
    "ܒܟܘܢ": ("ܒ", "prep+2mp"),
    "ܒܟܝܢ": ("ܒ", "prep+2fp"),
    "ܒܗܘܢ": ("ܒ", "prep+3mp"),
    "ܒܗܝܢ": ("ܒ", "prep+3fp"),
    # ܠ (to, for, direct object)
    "ܠܝ": ("ܠ", "prep+1s"),
    "ܠܟ": ("ܠ", "prep+2ms"),
    "ܠܟܝ": ("ܠ", "prep+2fs"),
    "ܠܗ": ("ܠ", "prep+3s"),
    "ܠܢ": ("ܠ", "prep+1p"),
    "ܠܟܘܢ": ("ܠ", "prep+2mp"),
    "ܠܟܝܢ": ("ܠ", "prep+2fp"),
    "ܠܗܘܢ": ("ܠ", "prep+3mp"),
    "ܠܗܝܢ": ("ܠ", "prep+3fp"),
    # ܡܢ (from)
    "ܡܢܝ": ("ܡܢ", "prep+1s"),
    "ܡܢܟ": ("ܡܢ", "prep+2ms"),
    "ܡܢܟܝ": ("ܡܢ", "prep+2fs"),
    "ܡܢܗ": ("ܡܢ", "prep+3s"),
    "ܡܢܢ": ("ܡܢ", "prep+1p"),
    "ܡܢܟܘܢ": ("ܡܢ", "prep+2mp"),
    "ܡܢܗܘܢ": ("ܡܢ", "prep+3mp"),
    "ܡܢܗܝܢ": ("ܡܢ", "prep+3fp"),
    # ܥܠ (upon, over, about)
    "ܥܠܝ": ("ܥܠ", "prep+1s"),
    "ܥܠܝܟ": ("ܥܠ", "prep+2ms"),
    "ܥܠܝܟܝ": ("ܥܠ", "prep+2fs"),
    "ܥܠܘܗܝ": ("ܥܠ", "prep+3ms"),
    "ܥܠܝܗ": ("ܥܠ", "prep+3fs"),
    "ܥܠܝܢ": ("ܥܠ", "prep+1p"),
    "ܥܠܝܟܘܢ": ("ܥܠ", "prep+2mp"),
    "ܥܠܝܗܘܢ": ("ܥܠ", "prep+3mp"),
    "ܥܠܝܗܝܢ": ("ܥܠ", "prep+3fp"),
    # ܥܡ (with)
    "ܥܡܝ": ("ܥܡ", "prep+1s"),
    "ܥܡܟ": ("ܥܡ", "prep+2ms"),
    "ܥܡܟܝ": ("ܥܡ", "prep+2fs"),
    "ܥܡܗ": ("ܥܡ", "prep+3s"),
    "ܥܡܢ": ("ܥܡ", "prep+1p"),
    "ܥܡܟܘܢ": ("ܥܡ", "prep+2mp"),
    "ܥܡܗܘܢ": ("ܥܡ", "prep+3mp"),
    "ܥܡܗܝܢ": ("ܥܡ", "prep+3fp"),
    # ܠܘܬ (to, toward, with)
    "ܠܘܬܝ": ("ܠܘܬ", "prep+1s"),
    "ܠܘܬܟ": ("ܠܘܬ", "prep+2ms"),
    "ܠܘܬܗ": ("ܠܘܬ", "prep+3s"),
    "ܠܘܬܢ": ("ܠܘܬ", "prep+1p"),
    "ܠܘܬܟܘܢ": ("ܠܘܬ", "prep+2mp"),
    "ܠܘܬܗܘܢ": ("ܠܘܬ", "prep+3mp"),
    # ܩܕܡ (before)
    "ܩܕܡܝ": ("ܩܕܡ", "prep+1s"),
    "ܩܕܡܝܟ": ("ܩܕܡ", "prep+2ms"),
    "ܩܕܡܘܗܝ": ("ܩܕܡ", "prep+3ms"),
    "ܩܕܡܝܗ": ("ܩܕܡ", "prep+3fs"),
    "ܩܕܡܝܢ": ("ܩܕܡ", "prep+1p"),
    "ܩܕܡܝܟܘܢ": ("ܩܕܡ", "prep+2mp"),
    "ܩܕܡܝܗܘܢ": ("ܩܕܡ", "prep+3mp"),
    # ܒܬܪ (after)
    "ܒܬܪܝ": ("ܒܬܪ", "prep+1s"),
    "ܒܬܪܟ": ("ܒܬܪ", "prep+2ms"),
    "ܒܬܪܗ": ("ܒܬܪ", "prep+3s"),
    "ܒܬܪܢ": ("ܒܬܪ", "prep+1p"),
    "ܒܬܪܟܘܢ": ("ܒܬܪ", "prep+2mp"),
    "ܒܬܪܗܘܢ": ("ܒܬܪ", "prep+3mp"),
    # ܕܝܠ (possessive particle "of, belonging to")
    "ܕܝܠܝ": ("ܕܝܠ", "poss+1s"),
    "ܕܝܠܟ": ("ܕܝܠ", "poss+2ms"),
    "ܕܝܠܟܝ": ("ܕܝܠ", "poss+2fs"),
    "ܕܝܠܗ": ("ܕܝܠ", "poss+3s"),
    "ܕܝܠܢ": ("ܕܝܠ", "poss+1p"),
    "ܕܝܠܟܘܢ": ("ܕܝܠ", "poss+2mp"),
    "ܕܝܠܗܘܢ": ("ܕܝܠ", "poss+3mp"),
    "ܕܝܠܗܝܢ": ("ܕܝܠ", "poss+3fp"),
    # ܐܝܬ / ܠܝܬ (existential particle + suffixes)
    "ܐܝܬܝ": ("ܐܝܬ", "exist+1s"),
    "ܐܝܬܝܟ": ("ܐܝܬ", "exist+2ms"),
    "ܐܝܬܘܗܝ": ("ܐܝܬ", "exist+3ms"),
    "ܐܝܬܝܗ": ("ܐܝܬ", "exist+3fs"),
    "ܐܝܬܝܢ": ("ܐܝܬ", "exist+1p"),
    "ܐܝܬܝܟܘܢ": ("ܐܝܬ", "exist+2mp"),
    "ܐܝܬܝܗܘܢ": ("ܐܝܬ", "exist+3mp"),
    "ܐܝܬܝܗܝܢ": ("ܐܝܬ", "exist+3fp"),
    "ܠܝܬܘܗܝ": ("ܠܝܬ", "neg.exist+3ms"),
    "ܠܝܬܝܗ": ("ܠܝܬ", "neg.exist+3fs"),
    "ܠܝܬܝܗܘܢ": ("ܠܝܬ", "neg.exist+3mp"),
    # ܟܠ (all + suffixes)
    "ܟܠܗ": ("ܟܠ", "quant+3s"),
    "ܟܠܗܘܢ": ("ܟܠ", "quant+3mp"),
    "ܟܠܗܝܢ": ("ܟܠ", "quant+3fp"),
    "ܟܠܢ": ("ܟܠ", "quant+1p"),
    "ܟܠܟܘܢ": ("ܟܠ", "quant+2mp"),
    "ܟܠܡܕܡ": ("ܟܠ", "quant+pron:everything"),
    "ܟܠܢܫ": ("ܟܠ", "quant+noun:everyone"),
    # ܡܛܠ (because of)
    "ܡܛܠܬܝ": ("ܡܛܠ", "prep+1s"),
    "ܡܛܠܬܟ": ("ܡܛܠ", "prep+2ms"),
    "ܡܛܠܬܗ": ("ܡܛܠ", "prep+3s"),
    "ܡܛܠܬܢ": ("ܡܛܠ", "prep+1p"),
    "ܡܛܠܬܟܘܢ": ("ܡܛܠ", "prep+2mp"),
    "ܡܛܠܬܗܘܢ": ("ܡܛܠ", "prep+3mp"),
    # ܐܟܘܬ (like)
    "ܐܟܘܬܝ": ("ܐܝܟ", "prep+1s"),
    "ܐܟܘܬܟ": ("ܐܝܟ", "prep+2ms"),
    "ܐܟܘܬܗ": ("ܐܝܟ", "prep+3s"),
    "ܐܟܘܬܢ": ("ܐܝܟ", "prep+1p"),
    "ܐܟܘܬܟܘܢ": ("ܐܝܟ", "prep+2mp"),
    "ܐܟܘܬܗܘܢ": ("ܐܝܟ", "prep+3mp"),
    # ܒܝܢܬ (between)
    "ܒܝܢܬܗܘܢ": ("ܒܝܢܬ", "prep+3mp"),
    "ܒܝܢܬܟܘܢ": ("ܒܝܢܬ", "prep+2mp"),
    "ܒܝܢܬܢ": ("ܒܝܢܬ", "prep+1p"),
    # ܚܠܦ (instead of, for)
    "ܚܠܦܝ": ("ܚܠܦ", "prep+1s"),
    "ܚܠܦܝܟ": ("ܚܠܦ", "prep+2ms"),
    "ܚܠܦܘܗܝ": ("ܚܠܦ", "prep+3ms"),
    "ܚܠܦܝܢ": ("ܚܠܦ", "prep+1p"),
    "ܚܠܦܝܟܘܢ": ("ܚܠܦ", "prep+2mp"),
    "ܚܠܦܝܗܘܢ": ("ܚܠܦ", "prep+3mp"),
}

# Suppletive / irregular high-frequency Classical Syriac stems -> canonical citation key(s)
IRREGULAR_STEMS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    # Irregular nouns
    "ܒܪ": (("ܒܪܐ", "ܒܪ"), "noun.constr.sg"),
    "ܒܪܗ": (("ܒܪܐ", "ܒܪ"), "noun.sg+3ms"),
    "ܒܪܝ": (("ܒܪܐ", "ܒܪ"), "noun.sg+1s"),
    "ܒܪܟ": (("ܒܪܐ", "ܒܪ"), "noun.sg+2ms"),
    "ܒܪܢ": (("ܒܪܐ", "ܒܪ"), "noun.sg+1p"),
    "ܒܪܗܘܢ": (("ܒܪܐ", "ܒܪ"), "noun.sg+3mp"),
    "ܒܢܝܐ": (("ܒܪܐ", "ܒܪ"), "noun.pl.emph"),
    "ܒܢܝ": (("ܒܪܐ", "ܒܪ"), "noun.pl.constr"),
    "ܒܢܝܢ": (("ܒܪܐ", "ܒܪ"), "noun.pl.abs"),
    "ܒܢܘܗܝ": (("ܒܪܐ", "ܒܪ"), "noun.pl+3ms"),
    "ܒܢܝܗ": (("ܒܪܐ", "ܒܪ"), "noun.pl+3fs"),
    "ܒܢܝܟ": (("ܒܪܐ", "ܒܪ"), "noun.pl+2ms"),
    "ܒܢܝܟܘܢ": (("ܒܪܐ", "ܒܪ"), "noun.pl+2mp"),
    "ܒܢܝܗܘܢ": (("ܒܪܐ", "ܒܪ"), "noun.pl+3mp"),
    "ܒܪܬ": (("ܒܪܬܐ", "ܒܪܐ"), "noun.f.constr"),
    "ܒܪܬܗ": (("ܒܪܬܐ", "ܒܪܐ"), "noun.f+3s"),
    "ܒܪܬܝ": (("ܒܪܬܐ", "ܒܪܐ"), "noun.f+1s"),
    "ܒܢܬ": (("ܒܪܬܐ", "ܒܪܐ"), "noun.f.pl.constr"),
    "ܒܢܬܐ": (("ܒܪܬܐ", "ܒܪܐ"), "noun.f.pl.emph"),
    "ܐܒܘܗܝ": (("ܐܒܐ", "ܐܒ"), "noun.sg+3ms"),
    "ܐܒܘܟ": (("ܐܒܐ", "ܐܒ"), "noun.sg+2ms"),
    "ܐܒܘܢ": (("ܐܒܐ", "ܐܒ"), "noun.sg+1p"),
    "ܐܒܘܟܘܢ": (("ܐܒܐ", "ܐܒ"), "noun.sg+2mp"),
    "ܐܒܘܗܘܢ": (("ܐܒܐ", "ܐܒ"), "noun.sg+3mp"),
    "ܐܒܝ": (("ܐܒܐ", "ܐܒ"), "noun.sg+1s"),
    "ܐܒܗܬܐ": (("ܐܒܐ", "ܐܒ"), "noun.pl.emph"),
    "ܐܒܗܝ": (("ܐܒܐ", "ܐܒ"), "noun.pl+1s"),
    "ܐܒܗܝܢ": (("ܐܒܐ", "ܐܒ"), "noun.pl+1p"),
    "ܐܒܗܝܟܘܢ": (("ܐܒܐ", "ܐܒ"), "noun.pl+2mp"),
    "ܐܒܗܝܗܘܢ": (("ܐܒܐ", "ܐܒ"), "noun.pl+3mp"),
    "ܐܚܘܗܝ": (("ܐܚܐ",), "noun.sg/pl+3ms"),
    "ܐܚܘܟ": (("ܐܚܐ",), "noun.sg+2ms"),
    "ܐܚܘܢ": (("ܐܚܐ",), "noun.sg+1p"),
    "ܐܚܘܟܘܢ": (("ܐܚܐ",), "noun.sg+2mp"),
    "ܐܚܘܗܘܢ": (("ܐܚܐ",), "noun.sg+3mp"),
    "ܐܚܝ": (("ܐܚܐ",), "noun.sg/pl+1s"),
    "ܐܚܝܟ": (("ܐܚܐ",), "noun.pl+2ms"),
    "ܐܚܝܢ": (("ܐܚܐ",), "noun.pl+1p"),
    "ܐܚܝܟܘܢ": (("ܐܚܐ",), "noun.pl+2mp"),
    "ܐܚܝܗܘܢ": (("ܐܚܐ",), "noun.pl+3mp"),
    "ܢܫܐ": (("ܐܢܬܬܐ", "ܢܫܐ"), "noun.f.pl.emph"),
    "ܢܫܝܗܘܢ": (("ܐܢܬܬܐ", "ܢܫܐ"), "noun.f.pl+3mp"),
    "ܢܫܝܟܘܢ": (("ܐܢܬܬܐ", "ܢܫܐ"), "noun.f.pl+2mp"),
    "ܒܬܐ": (("ܒܝܬܐ",), "noun.pl.emph"),
    "ܒܬܝ": (("ܒܝܬܐ",), "noun.pl.constr"),
    "ܒܬܝܗܘܢ": (("ܒܝܬܐ",), "noun.pl+3mp"),
    "ܒܬܝܟܘܢ": (("ܒܝܬܐ",), "noun.pl+2mp"),
    "ܫܡܗܐ": (("ܫܡܐ",), "noun.pl.emph"),
    "ܫܡܗܝܗܘܢ": (("ܫܡܐ",), "noun.pl+3mp"),
    "ܡܪܝܐ": (("ܡܪܝܐ", "ܡܪܐ"), "noun.emph"),
    "ܡܪܢ": (("ܡܪܐ", "ܡܪܝܐ"), "noun.sg+1p"),
    "ܡܪܝ": (("ܡܪܐ", "ܡܪܝܐ"), "noun.sg+1s"),
    "ܡܪܗ": (("ܡܪܐ", "ܡܪܝܐ"), "noun.sg+3s"),
    "ܡܪܟ": (("ܡܪܐ", "ܡܪܝܐ"), "noun.sg+2ms"),
    "ܡܪܗܘܢ": (("ܡܪܐ", "ܡܪܝܐ"), "noun.sg+3mp"),
    "ܡܪܟܘܢ": (("ܡܪܐ", "ܡܪܝܐ"), "noun.sg+2mp"),
    "ܐܢܫ": (("ܐܢܫܐ", "ܐܢܫ"), "noun.abs"),
    "ܢܫ": (("ܐܢܫܐ", "ܐܢܫ"), "noun.abs"),
    "ܒܪܢܫܐ": (("ܒܪܢܫܐ", "ܐܢܫܐ", "ܐܢܫ"), "noun.comp"),
    "ܒܢܝܢܫܐ": (("ܒܪܢܫܐ", "ܐܢܫܐ", "ܐܢܫ"), "noun.comp.pl"),
    "ܟܠܡܢ": (("ܟܠܡܢ", "ܟܠ"), "pron.comp:whoever"),
    "ܟܠܡܐ": (("ܟܠܡܐ", "ܟܠ"), "pron.comp:whatever"),
    "ܟܠܡܕܡ": (("ܟܠܡܕܡ", "ܟܠ"), "pron.comp:everything"),
    "ܟܠܢܫ": (("ܟܠܢܫ", "ܟܠ"), "pron.comp:everyone"),
    "ܟܠ": (("ܟܠ",), "quant"),
    "ܟܠܙܒܢ": (("ܙܒܢܐ", "ܙܒܢ"), "quant+noun:always"),
    "ܟܠܝܘܡ": (("ܝܘܡܐ", "ܝܘܡ"), "quant+noun:daily"),
    "ܡܛܠܗܢܐ": (("ܡܛܠ", "ܗܢܐ"), "conj.comp:therefore"),
    "ܒܠܚܘܕ": (("ܒܠܚܘܕ", "ܠܚܘܕ"), "adv:alone"),
    "ܒܠܚܘܕܘܗܝ": (("ܒܠܚܘܕ", "ܠܚܘܕ"), "adv+3ms:alone"),
    "ܒܠܚܘܕܝܗܘܢ": (("ܒܠܚܘܕ", "ܠܚܘܕ"), "adv+3mp:alone"),
    "ܒܠܥܕ": (("ܒܠܥܕ",), "prep"),
    "ܒܠܥܕܘܗܝ": (("ܒܠܥܕ",), "prep+3ms"),
    "ܪܫܝܬ": (("ܪܫܝܬܐ", "ܪܝܫܝܬܐ", "ܪܫܐ"), "noun.f.constr"),
    "ܡܢܘܢ": (("ܡܢܬܐ", "ܡܢܬ"), "noun.f.pl.abs"),
    "ܕܡܘܢ": (("ܕܡܘܬܐ", "ܕܡܘ"), "noun.f.pl.abs"),
    "ܝܘܡܬܐ": (("ܝܘܡܐ",), "noun.pl.emph"),
    "ܥܡܡܐ": (("ܥܡܡܐ", "ܥܡܐ"), "noun.pl.emph"),
    "ܡܠܐ": (("ܡܠܬܐ", "ܡܠܐ"), "noun.f.pl/verb"),
    "ܐܝܕܗ": (("ܐܝܕܐ",), "noun.f.sg+3s"),
    "ܐܝܕܟ": (("ܐܝܕܐ",), "noun.f.sg+2ms"),
    "ܐܝܕܝ": (("ܐܝܕܐ",), "noun.f.sg+1s"),
    "ܐܝܕܝܗܘܢ": (("ܐܝܕܐ",), "noun.f.pl+3mp"),
    "ܐܝܕܝܟܘܢ": (("ܐܝܕܐ",), "noun.f.pl+2mp"),
    "ܐܝܕܘܗܝ": (("ܐܝܕܐ",), "noun.f.pl+3ms"),
    "ܐܝܕܝܐ": (("ܐܝܕܐ",), "noun.f.pl.emph"),
    "ܐܡܗ": (("ܐܡܐ",), "noun.f.sg+3s"),
    "ܐܡܟ": (("ܐܡܐ",), "noun.f.sg+2ms"),
    "ܐܡܝ": (("ܐܡܐ",), "noun.f.sg+1s"),
    "ܐܦܘܗܝ": (("ܐܦܝܐ",), "noun.f.pl+3ms"),
    "ܐܦܝܗܘܢ": (("ܐܦܝܐ",), "noun.f.pl+3mp"),
    "ܐܦܝܟ": (("ܐܦܝܐ",), "noun.f.pl+2ms"),
    "ܫܢܝܢ": (("ܫܢܬܐ",), "noun.f.pl.abs"),
    "ܐܝܠܝܢ": (("ܐܝܠܝܢ", "ܐܝܢܐ"), "pron.rel.pl"),
    "ܗܝܕܝܢ": (("ܗܝܕܝܢ",), "adv"),
    "ܡܟܝܠ": (("ܡܟܝܠ",), "adv"),
    "ܥܕܟܝܠ": (("ܥܕܟܝܠ",), "adv"),
    "ܟܕܘ": (("ܟܕܘ",), "adv"),
    "ܠܥܠ": (("ܠܥܠ",), "adv"),
    "ܠܥܠܡ": (("ܠܥܠܡ", "ܥܠܡܐ"), "adv"),
    "ܠܝܬ": (("ܠܝܬ",), "neg.exist"),
    "ܩܕܝܡ": (("ܩܕܝܡ", "ܩܕܡ"), "adv"),
    "ܐܟܚܕܐ": (("ܐܟܚܕܐ",), "adv"),
    "ܡܚܕܐ": (("ܡܚܕܐ",), "adv"),
    "ܬܪܥܣܪ": (("ܬܪܥܣܪ",), "num"),
    "ܬܪܬܥܣܪܐ": (("ܬܪܬܥܣܪܐ", "ܬܪܥܣܪ"), "num.f"),
    "ܬܪܥܣܪܬܗ": (("ܬܪܥܣܪ",), "num+3ms"),
    "ܐܪܒܥܣܪܐ": (("ܐܪܒܥܣܪܐ",), "num"),
    "ܪܒܟܗܢܐ": (("ܪܒܟܗܢܐ",), "noun.comp"),
    "ܪܒܟܘܡܪܐ": (("ܪܒܟܘܡܪܐ",), "noun.comp"),
    "ܐܟܠܩܪܨܐ": (("ܐܟܠܩܪܨܐ",), "noun.comp"),
    "ܒܥܠܕܒܒܐ": (("ܒܥܠܕܒܒܐ",), "noun.comp"),
    "ܒܥܠܕܒܒܘܬܐ": (("ܒܥܠܕܒܒܐ",), "noun.f.abstr"),
    "ܒܝܬ": (("ܒܝܬ", "ܒܝܬܐ"), "noun.constr.sg"),
    # Irregular / defective verbs (ܝܗܒ give -> ܢܬܠ; ܐܙܠ go; ܐܬܐ come; ܗܘܐ be; ܣܠܩ go up; ܝܕܥ know; ܚܙܐ see; ܝܠܕ bear)
    "ܢܬܠ": (("ܝܗܒ",), "verb.peal.impf.3ms"),
    "ܬܬܠ": (("ܝܗܒ",), "verb.peal.impf.2ms/3fs"),
    "ܐܬܠ": (("ܝܗܒ",), "verb.peal.impf.1s"),
    "ܢܬܠܘܢ": (("ܝܗܒ",), "verb.peal.impf.3mp"),
    "ܬܬܠܘܢ": (("ܝܗܒ",), "verb.peal.impf.2mp"),
    "ܡܬܠ": (("ܝܗܒ",), "verb.peal.inf"),
    "ܗܒ": (("ܝܗܒ",), "verb.peal.imp.ms"),
    "ܗܒܘ": (("ܝܗܒ",), "verb.peal.imp.mp"),
    "ܗܒܝ": (("ܝܗܒ",), "verb.peal.imp.fs"),
    "ܐܬܝܗܒ": (("ܝܗܒ",), "verb.ethpe.perf.3ms"),
    "ܐܬܝܗܒܬ": (("ܝܗܒ",), "verb.ethpe.perf.3fs/1s"),
    "ܢܬܝܗܒ": (("ܝܗܒ",), "verb.ethpe.impf.3ms"),
    "ܡܬܝܗܒ": (("ܝܗܒ",), "verb.ethpe.part"),
    "ܗܘܐ": (("ܗܘܐ",), "verb.peal.perf.3ms"),
    "ܗܘܬ": (("ܗܘܐ",), "verb.peal.perf.3fs"),
    "ܗܘܘ": (("ܗܘܐ",), "verb.peal.perf.3mp"),
    "ܗܘܝܬ": (("ܗܘܐ",), "verb.peal.perf.1s/2ms"),
    "ܗܘܝܢ": (("ܗܘܐ",), "verb.peal.perf.1p"),
    "ܗܘܝܬܘܢ": (("ܗܘܐ",), "verb.peal.perf.2mp"),
    "ܢܗܘܐ": (("ܗܘܐ",), "verb.peal.impf.3ms"),
    "ܬܗܘܐ": (("ܗܘܐ",), "verb.peal.impf.2ms/3fs"),
    "ܐܗܘܐ": (("ܗܘܐ",), "verb.peal.impf.1s"),
    "ܢܗܘܘܢ": (("ܗܘܐ",), "verb.peal.impf.3mp"),
    "ܬܗܘܘܢ": (("ܗܘܐ",), "verb.peal.impf.2mp"),
    "ܗܘܝ": (("ܗܘܐ",), "verb.peal.imp"),
    "ܢܐܙܠ": (("ܐܙܠ",), "verb.peal.impf.3ms"),
    "ܬܐܙܠ": (("ܐܙܠ",), "verb.peal.impf.2ms/3fs"),
    "ܐܙܠ": (("ܐܙܠ",), "verb.peal.perf/impf"),
    "ܢܐܙܠܘܢ": (("ܐܙܠ",), "verb.peal.impf.3mp"),
    "ܬܐܙܠܘܢ": (("ܐܙܠ",), "verb.peal.impf.2mp"),
    "ܙܠ": (("ܐܙܠ",), "verb.peal.imp.ms"),
    "ܙܠܘ": (("ܐܙܠ",), "verb.peal.imp.mp"),
    "ܙܠܝ": (("ܐܙܠ",), "verb.peal.imp.fs"),
    "ܢܐܬܐ": (("ܐܬܐ",), "verb.peal.impf.3ms"),
    "ܬܐܬܐ": (("ܐܬܐ",), "verb.peal.impf.2ms/3fs"),
    "ܐܬܐ": (("ܐܬܐ",), "verb.peal.perf.3ms"),
    "ܐܬܬ": (("ܐܬܐ",), "verb.peal.perf.3fs"),
    "ܐܬܘ": (("ܐܬܐ",), "verb.peal.perf.3mp"),
    "ܐܬܝܬ": (("ܐܬܐ",), "verb.peal.perf.1s/2ms"),
    "ܐܬܝܢ": (("ܐܬܐ",), "verb.peal.part.mp"),
    "ܐܬܝܐ": (("ܐܬܐ",), "verb.peal.part.fs"),
    "ܬܐ": (("ܐܬܐ",), "verb.peal.imp.ms"),
    "ܬܘ": (("ܐܬܐ",), "verb.peal.imp.mp"),
    "ܐܝܬܝ": (("ܐܬܐ",), "verb.aphel.perf.3ms"),
    "ܐܝܬܝܘ": (("ܐܬܐ",), "verb.aphel.perf.3mp"),
    "ܚܙܐ": (("ܚܙܐ",), "verb.peal.perf.3ms"),
    "ܚܙܘ": (("ܚܙܐ",), "verb.peal.perf.3mp"),
    "ܚܙܬ": (("ܚܙܐ",), "verb.peal.perf.3fs"),
    "ܚܙܝܬ": (("ܚܙܐ",), "verb.peal.perf.1s/2ms"),
    "ܚܙܝܬܘܢ": (("ܚܙܐ",), "verb.peal.perf.2mp"),
    "ܚܙܝܢ": (("ܚܙܐ",), "verb.peal.part.mp"),
    "ܚܙܝܗܝ": (("ܚܙܐ",), "verb.peal.perf.3ms+3ms"),
    "ܚܙܝܘܗܝ": (("ܚܙܐ",), "verb.peal.perf.3mp+3ms"),
    "ܢܚܙܐ": (("ܚܙܐ",), "verb.peal.impf.3ms"),
    "ܬܚܙܐ": (("ܚܙܐ",), "verb.peal.impf.2ms/3fs"),
    "ܐܚܙܐ": (("ܚܙܐ",), "verb.peal.impf.1s"),
    "ܢܚܙܘܢ": (("ܚܙܐ",), "verb.peal.impf.3mp"),
    "ܬܚܙܘܢ": (("ܚܙܐ",), "verb.peal.impf.2mp"),
    "ܬܚܙܘܢܢܝ": (("ܚܙܐ",), "verb.peal.impf.2mp+1s"),
    "ܚܙܝ": (("ܚܙܐ",), "verb.peal.imp.ms"),
    "ܐܬܚܙܝ": (("ܚܙܐ",), "verb.ethpe.perf.3ms"),
    "ܐܬܚܙܝܬ": (("ܚܙܐ",), "verb.ethpe.perf.3fs/1s"),
    "ܐܬܚܙܝܘ": (("ܚܙܐ",), "verb.ethpe.perf.3mp"),
    "ܡܬܚܙܐ": (("ܚܙܐ",), "verb.ethpe.part.ms"),
    "ܡܬܚܙܝܐ": (("ܚܙܐ",), "verb.ethpe.part.fs"),
    "ܡܬܚܙܝܢ": (("ܚܙܐ",), "verb.ethpe.part.mp"),
    "ܢܬܚܙܐ": (("ܚܙܐ",), "verb.ethpe.impf.3ms"),
    "ܬܬܚܙܐ": (("ܚܙܐ",), "verb.ethpe.impf.2ms/3fs"),
    "ܢܣܩ": (("ܣܠܩ",), "verb.peal.impf.3ms"),
    "ܬܣܩ": (("ܣܠܩ",), "verb.peal.impf.2ms/3fs"),
    "ܐܣܩ": (("ܣܠܩ",), "verb.aphel.perf/impf"),
    "ܢܣܩܘܢ": (("ܣܠܩ",), "verb.peal.impf.3mp"),
    "ܡܣܩ": (("ܣܠܩ",), "verb.peal.inf"),
    "ܢܕܥ": (("ܝܕܥ",), "verb.peal.impf.3ms"),
    "ܬܕܥ": (("ܝܕܥ",), "verb.peal.impf.2ms/3fs"),
    "ܐܕܥ": (("ܝܕܥ",), "verb.peal.impf.1s"),
    "ܢܕܥܘܢ": (("ܝܕܥ",), "verb.peal.impf.3mp"),
    "ܬܕܥܘܢ": (("ܝܕܥ",), "verb.peal.impf.2mp"),
    "ܡܕܥ": (("ܝܕܥ",), "verb.peal.inf"),
    "ܕܥ": (("ܝܕܥ",), "verb.peal.imp.ms"),
    "ܕܥܘ": (("ܝܕܥ",), "verb.peal.imp.mp"),
    "ܐܘܕܥ": (("ܝܕܥ",), "verb.aphel.perf.3ms"),
    "ܐܬܝܕܥ": (("ܝܕܥ",), "verb.ethpe.perf.3ms"),
    "ܐܬܝܕܥܬ": (("ܝܕܥ",), "verb.ethpe.perf.3fs"),
    "ܬܬܝܕܥ": (("ܝܕܥ",), "verb.ethpe.impf.3fs/2ms"),
    "ܢܬܝܕܥ": (("ܝܕܥ",), "verb.ethpe.impf.3ms"),
    "ܝܕܝܥ": (("ܝܕܥ",), "verb.peal.pass.part"),
    "ܝܕܝܥܝܢ": (("ܝܕܥ",), "verb.peal.pass.part.mp"),
    "ܐܘܠܕ": (("ܝܠܕ",), "verb.aphel.perf.3ms"),
    "ܐܘܠܕܬ": (("ܝܠܕ",), "verb.aphel.perf.3fs/1s"),
    "ܢܘܠܕ": (("ܝܠܕ",), "verb.aphel.impf.3ms"),
    "ܐܬܝܠܕ": (("ܝܠܕ",), "verb.ethpe.perf.3ms"),
    "ܐܬܝܠܕܬ": (("ܝܠܕ",), "verb.ethpe.perf.3fs/1s"),
    "ܐܬܝܠܕܘ": (("ܝܠܕ",), "verb.ethpe.perf.3mp"),
    "ܡܬܝܠܕ": (("ܝܠܕ",), "verb.ethpe.part"),
    "ܢܬܝܠܕ": (("ܝܠܕ",), "verb.ethpe.impf.3ms"),
    "ܝܠܝܕ": (("ܝܠܕ",), "verb.peal.pass.part"),
    "ܡܝܨܠܐ": (("ܨܠܐ",), "verb.pael.part"),
    "ܡܝܨܠܝܢ": (("ܨܠܐ",), "verb.pael.part.mp"),
    "ܡܝܨܠܝܘ": (("ܨܠܐ",), "verb.pael.inf"),
    "ܡܨܠܐ": (("ܨܠܐ",), "verb.pael.part"),
    "ܡܨܠܝܢ": (("ܨܠܐ",), "verb.pael.part.mp"),
    "ܨܠܘ": (("ܨܠܐ",), "verb.pael.imp.mp"),
    "ܢܐܡܪ": (("ܐܡܪ",), "verb.peal.impf.3ms"),
    "ܬܐܡܪ": (("ܐܡܪ",), "verb.peal.impf.2ms/3fs"),
    "ܐܡܪ": (("ܐܡܪ",), "verb.peal.perf.3ms"),
    "ܐܡܪܬ": (("ܐܡܪ",), "verb.peal.perf.1s/2ms/3fs"),
    "ܐܡܪܘ": (("ܐܡܪ",), "verb.peal.perf.3mp"),
    "ܐܡܪܝܢ": (("ܐܡܪ",), "verb.peal.part.mp"),
    "ܐܡܪܐ": (("ܐܡܪ",), "verb.peal.part.fs"),
    "ܢܐܡܪܘܢ": (("ܐܡܪ",), "verb.peal.impf.3mp"),
    "ܬܐܡܪܘܢ": (("ܐܡܪ",), "verb.peal.impf.2mp"),
    "ܠܡܐܡܪ": (("ܐܡܪ",), "prep+verb.peal.inf"),
    "ܡܐܡܪ": (("ܐܡܪ",), "verb.peal.inf"),
    "ܢܣܒ": (("ܢܣܒ",), "verb.peal.perf/impf"),
    "ܣܒ": (("ܢܣܒ",), "verb.peal.imp.ms"),
    "ܣܒܘ": (("ܢܣܒ",), "verb.peal.imp.mp"),
    "ܐܦܩ": (("ܢܦܩ",), "verb.aphel.perf.3ms"),
    "ܢܦܩ": (("ܢܦܩ",), "verb.peal.perf.3ms"),
    "ܢܦܘܩ": (("ܢܦܩ",), "verb.peal.impf.3ms"),
    "ܦܘܩ": (("ܢܦܩ",), "verb.peal.imp.ms"),
    "ܐܚܬ": (("ܢܚܬ",), "verb.aphel.perf.3ms"),
    "ܢܚܬ": (("ܢܚܬ",), "verb.peal.perf.3ms"),
    "ܢܚܘܬ": (("ܢܚܬ",), "verb.peal.impf.3ms"),
    "ܢܦܠ": (("ܢܦܠ",), "verb.peal.perf.3ms"),
    "ܢܦܘܠ": (("ܢܦܠ",), "verb.peal.impf.3ms"),
    "ܐܫܟܚ": (("ܫܟܚ",), "verb.aphel.perf.3ms"),
    "ܢܫܟܚ": (("ܫܟܚ",), "verb.aphel.impf.3ms"),
    "ܬܫܟܚ": (("ܫܟܚ",), "verb.aphel.impf.2ms/3fs"),
    "ܡܫܟܚ": (("ܫܟܚ",), "verb.aphel.part"),
    "ܡܫܟܚܝܢ": (("ܫܟܚ",), "verb.aphel.part.mp"),
    "ܐܫܟܚܘ": (("ܫܟܚ",), "verb.aphel.perf.3mp"),
    "ܡܙܕܕܩ": (("ܙܕܩ",), "verb.ethpa.part"),
    "ܢܙܕܕܩ": (("ܙܕܩ",), "verb.ethpa.impf.3ms"),
    "ܐܙܕܕܩ": (("ܙܕܩ",), "verb.ethpa.perf.3ms"),
    "ܐܚܝܬܟܝ": (("ܚܝܐ",), "verb.aphel.perf.3fs+2fs"),
    "ܢܐܒܕ": (("ܐܒܕ",), "verb.peal.impf.3ms"),
    "ܬܐܨܦܘܢ": (("ܝܨܦ",), "verb.peal.impf.2mp"),
    "ܢܐܨܦ": (("ܝܨܦ",), "verb.peal.impf.3ms"),
    "ܢܫܬܒܩ": (("ܫܒܩ",), "verb.ethpe.impf.3ms"),
    "ܐܫܬܒܩ": (("ܫܒܩ",), "verb.ethpe.perf.3ms"),
    "ܫܒܘܩ": (("ܫܒܩ",), "verb.peal.imp.ms"),
    "ܫܒܘܩܘ": (("ܫܒܩ",), "verb.peal.imp.mp"),
    "ܡܣܝܒܪ": (("ܣܝܒܪ",), "verb.part"),
    "ܡܣܝܒܪܝܢ": (("ܣܝܒܪ",), "verb.part.mp"),
    "ܣܝܒܪ": (("ܣܝܒܪ",), "verb.perf.3ms"),
    "ܩܡ": (("ܩܘܡ",), "verb.peal.perf.3ms"),
    "ܩܡܘ": (("ܩܘܡ",), "verb.peal.perf.3mp"),
    "ܩܡܬ": (("ܩܘܡ",), "verb.peal.perf.3fs"),
    "ܩܐܡ": (("ܩܘܡ",), "verb.peal.part.ms"),
    "ܩܝܡ": (("ܩܘܡ",), "verb.peal.part.ms"),
    "ܩܝܡܝܢ": (("ܩܘܡ",), "verb.peal.part.mp"),
    "ܩܝܡܐ": (("ܩܘܡ",), "verb.peal.part.fs"),
    "ܢܩܘܡ": (("ܩܘܡ",), "verb.peal.impf.3ms"),
    "ܬܩܘܡ": (("ܩܘܡ",), "verb.peal.impf.2ms/3fs"),
    "ܬܩܘܡܘܢ": (("ܩܘܡ",), "verb.peal.impf.2mp"),
    "ܢܩܘܡܘܢ": (("ܩܘܡ",), "verb.peal.impf.3mp"),
    "ܩܘܡ": (("ܩܘܡ",), "verb.peal.imp.ms"),
    "ܩܘܡܘ": (("ܩܘܡ",), "verb.peal.imp.mp"),
    "ܐܩܝܡ": (("ܩܘܡ",), "verb.aphel.perf.3ms"),
    "ܐܩܝܡܗ": (("ܩܘܡ",), "verb.aphel.perf.3ms+3ms"),
    "ܣܡ": (("ܣܝܡ",), "verb.peal.perf.3ms"),
    "ܣܡܘ": (("ܣܝܡ",), "verb.peal.perf.3mp"),
    "ܣܡܬ": (("ܣܝܡ",), "verb.peal.perf.3fs"),
    "ܢܣܝܡ": (("ܣܝܡ",), "verb.peal.impf.3ms"),
    "ܬܣܝܡ": (("ܣܝܡ",), "verb.peal.impf.2ms/3fs"),
    "ܣܝܡ": (("ܣܝܡ",), "verb.peal.pass.part"),
    "ܢܩܘܘܢ": (("ܩܘܐ",), "verb.pael.impf.3mp"),
    "ܨܠܘܒܝܗܝ": (("ܨܠܒ",), "verb.peal.imp.ms+3ms"),
    "ܗܪܛܘ": (("ܪܗܛ",), "verb.peal.perf.3mp"),
    "ܡܫܬܥܒܕܐ": (("ܫܥܒܕ",), "verb.eshtaph.part.fs"),
    "ܐܫܬܥܒܕܘ": (("ܫܥܒܕ",), "verb.eshtaph.perf.3mp"),
    "ܡܗܝܡܢܬܐ": (("ܗܝܡܢ",), "verb.pass.part.fs"),
    "ܠܘܩܒܠܗܘܢ": (("ܠܘܩܒܠ",), "prep+3mp"),
    "ܠܘܩܒܠܗ": (("ܠܘܩܒܠ",), "prep+3s"),
    "ܠܘܩܒܠܟܘܢ": (("ܠܘܩܒܠ",), "prep+2mp"),
    "ܒܥܐ": (("ܒܥܐ",), "verb.peal.perf.3ms"),
    "ܒܥܝܢ": (("ܒܥܐ",), "verb.peal.part.mp"),
    "ܒܥܘ": (("ܒܥܐ",), "verb.peal.perf.3mp"),
    "ܢܒܥܐ": (("ܒܥܐ",), "verb.peal.impf.3ms"),
    # Pronouns & function words (ensure canonical mapping even if spelled with East Syriac matres)
    "ܐܢܐ": (("ܐܢܐ",), "pron.1s"),
    "ܐܢܬ": (("ܐܢܬ",), "pron.2ms"),
    "ܐܢܬܝ": (("ܐܢܬܝ", "ܐܢܬ"), "pron.2fs"),
    "ܗܘ": (("ܗܘ",), "pron.3ms"),
    "ܗܝ": (("ܗܝ",), "pron.3fs"),
    "ܚܢܢ": (("ܚܢܢ",), "pron.1p"),
    "ܐܢܬܘܢ": (("ܐܢܬܘܢ", "ܐܢܬ"), "pron.2mp"),
    "ܐܢܬܝܢ": (("ܐܢܬܝܢ", "ܐܢܬ"), "pron.2fp"),
    "ܗܢܘܢ": (("ܗܢܘܢ",), "pron.3mp"),
    "ܗܢܝܢ": (("ܗܢܝܢ",), "pron.3fp"),
    "ܐܢܘܢ": (("ܐܢܘܢ", "ܗܢܘܢ"), "pron.3mp.encl"),
    "ܐܢܝܢ": (("ܐܢܝܢ", "ܗܢܝܢ"), "pron.3fp.encl"),
    "ܗܢܐ": (("ܗܢܐ",), "dem.ms"),
    "ܗܕܐ": (("ܗܕܐ",), "dem.fs"),
    "ܗܠܝܢ": (("ܗܠܝܢ",), "dem.pl"),
    "ܗܢܘ": (("ܗܢܘ", "ܗܢܐ"), "dem.ms+cop"),
    "ܗܘܝܘ": (("ܗܘ",), "pron.3ms+cop"),
    "ܗܝܝ": (("ܗܝ",), "pron.3fs+cop"),
    "ܕܝܢ": (("ܕܝܢ",), "conj"),
    "ܓܝܪ": (("ܓܝܪ",), "conj"),
    "ܐܠܐ": (("ܐܠܐ",), "conj"),
    "ܐܢ": (("ܐܢ",), "conj"),
    "ܐܦ": (("ܐܦ",), "conj"),
    "ܐܦܢ": (("ܐܦܢ", "ܐܦ"), "conj"),
    "ܐܦܠܐ": (("ܐܦܠܐ", "ܠܐ"), "conj.neg"),
    "ܠܐ": (("ܠܐ",), "neg"),
    "ܟܕ": (("ܟܕ",), "conj"),
    "ܡܢ": (("ܡܢ",), "prep"),
    "ܥܠ": (("ܥܠ",), "prep"),
    "ܥܡ": (("ܥܡ",), "prep"),
    "ܐܝܟ": (("ܐܝܟ",), "prep"),
    "ܡܛܠ": (("ܡܛܠ",), "prep"),
    "ܥܕܡܐ": (("ܥܕܡܐ",), "prep"),
    "ܒܬܪ": (("ܒܬܪ",), "prep"),
    "ܠܘܩܒܠ": (("ܠܘܩܒܠ",), "prep"),
    "ܠܘܩܒܠܝ": (("ܠܘܩܒܠ",), "prep+1s"),
    "ܡܢܘ": (("ܡܢܘ", "ܡܢ"), "interrog:who"),
    "ܡܢܐ": (("ܡܢܐ",), "interrog:what"),
    "ܗܟܢܐ": (("ܗܟܢܐ",), "adv"),
    "ܗܟܝܠ": (("ܗܟܝܠ",), "conj"),
    "ܗܫܐ": (("ܗܫܐ",), "adv"),
    "ܬܘܒ": (("ܬܘܒ",), "adv"),
    "ܬܡܢ": (("ܬܡܢ",), "adv"),
    "ܗܪܟܐ": (("ܗܪܟܐ",), "adv"),
    "ܝܫܘܥ": (("ܝܫܘܥ",), "proper"),
    "ܕܘܝܕ": (("ܕܘܝܕ",), "proper"),
    "ܕܘܘܝܕ": (("ܕܘܝܕ",), "proper"),
    "ܐܒܪܗܡ": (("ܐܒܪܗܡ",), "proper"),
    "ܦܘܠܘܣ": (("ܦܘܠܘܣ",), "proper"),
    "ܦܛܪܘܣ": (("ܦܛܪܘܣ",), "proper"),
    "ܝܘܚܢܢ": (("ܝܘܚܢܢ",), "proper"),
    "ܝܥܩܘܒ": (("ܝܥܩܘܒ",), "proper"),
    "ܗܪܘܕܣ": (("ܗܪܘܕܣ",), "proper"),
    "ܒܪܢܒܐ": (("ܒܪܢܒܐ",), "proper"),
    "ܣܟܪܝܘܛܐ": (("ܣܟܪܝܘܛܐ",), "proper"),
    "ܐܝܣܪܝܠ": (("ܐܝܣܪܐܝܠ", "ܐܝܣܪܝܠ"), "proper"),
    "ܐܝܣܪܐܝܠ": (("ܐܝܣܪܐܝܠ", "ܐܝܣܪܝܠ"), "proper"),
    "ܝܣܪܝܠ": (("ܐܝܣܪܐܝܠ", "ܐܝܣܪܝܠ"), "proper"),
    "ܐܘܪܫܠܡ": (("ܐܘܪܫܠܡ",), "proper"),
    "ܡܘܫܐ": (("ܡܘܫܐ",), "proper"),
    "ܡܪܝܡ": (("ܡܪܝܡ",), "proper"),
    "ܦܝܠܛܘܣ": (("ܦܝܠܛܘܣ",), "proper"),
    "ܓܠܝܠܐ": (("ܓܠܝܠܐ",), "proper"),
    "ܢܨܪܬ": (("ܢܨܪܬ",), "proper"),
    "ܙܟܪܝܐ": (("ܙܟܪܝܐ",), "proper"),
    "ܐܠܝܫܒܥ": (("ܐܠܝܫܒܥ",), "proper"),
    "ܠܥܙܪ": (("ܠܥܙܪ",), "proper"),
    "ܢܝܩܕܡܘܣ": (("ܢܝܩܕܡܘܣ",), "proper"),
    "ܐܦܣܘܣ": (("ܐܦܣܘܣ",), "proper"),
    "ܐܢܛܝܘܟܝ": (("ܐܢܛܝܘܟܝ",), "proper"),
    "ܟܦܪܢܚܘܡ": (("ܟܦܪܢܚܘܡ",), "proper"),
    "ܝܘܪܕܢܢ": (("ܝܘܪܕܢܢ",), "proper"),
    "ܐܓܪܦܘܣ": (("ܐܓܪܦܘܣ",), "proper"),
}

# Nominal pronominal suffixes (longest first): (suffix, morph_tag, possible_stem_endings_to_try)
NOMINAL_SUFFIXES: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    # Plural suffixes
    ("ܝܗܘܢ", "pl+3mp", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܝܗܝܢ", "pl+3fp", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܝܟܘܢ", "pl+2mp", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܝܟܝܢ", "pl+2fp", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܘܗܝ", "pl+3ms", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܝܟܝ", "pl+2fs", ("ܐ", "ܝܐ", "")),
    ("ܝܟ", "pl+2ms", ("ܐ", "ܝܐ", "")),
    ("ܝܗ", "pl+3fs", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܝܢ", "pl.abs/pl+1p", ("ܐ", "ܝܐ", "ܬܐ", "")),
    # Feminine abstract -ܘܬܐ + suffixes (e.g. ܝܠܝܕܘܬܗ -> ܝܠܝܕܘܬܐ)
    ("ܘܬܗܘܢ", "f.abstr+3mp", ("ܘܬܐ",)),
    ("ܘܬܗܝܢ", "f.abstr+3fp", ("ܘܬܐ",)),
    ("ܘܬܟܘܢ", "f.abstr+2mp", ("ܘܬܐ",)),
    ("ܘܬܟܝܢ", "f.abstr+2fp", ("ܘܬܐ",)),
    ("ܘܬܗ", "f.abstr+3s", ("ܘܬܐ",)),
    ("ܘܬܟ", "f.abstr+2ms", ("ܘܬܐ",)),
    ("ܘܬܟܝ", "f.abstr+2fs", ("ܘܬܐ",)),
    ("ܘܬܝ", "f.abstr+1s", ("ܘܬܐ",)),
    ("ܘܬܢ", "f.abstr+1p", ("ܘܬܐ",)),
    # Feminine -ܬܐ + suffixes (e.g. ܡܠܬܗ -> ܡܠܬܐ)
    ("ܬܗܘܢ", "f+3mp", ("ܬܐ", "ܐ")),
    ("ܬܗܝܢ", "f+3fp", ("ܬܐ", "ܐ")),
    ("ܬܟܘܢ", "f+2mp", ("ܬܐ", "ܐ")),
    ("ܬܟܝܢ", "f+2fp", ("ܬܐ", "ܐ")),
    ("ܬܗ", "f+3s", ("ܬܐ", "ܐ")),
    ("ܬܟ", "f+2ms", ("ܬܐ", "ܐ")),
    ("ܬܟܝ", "f+2fs", ("ܬܐ", "ܐ")),
    ("ܬܝ", "f+1s", ("ܬܐ", "ܐ")),
    ("ܬܢ", "f+1p", ("ܬܐ", "ܐ")),
    # Singular suffixes
    ("ܗܘܢ", "sg+3mp", ("ܐ", "ܬܐ", "")),
    ("ܗܝܢ", "sg+3fp", ("ܐ", "ܬܐ", "")),
    ("ܟܘܢ", "sg+2mp", ("ܐ", "ܬܐ", "")),
    ("ܟܝܢ", "sg+2fp", ("ܐ", "ܬܐ", "")),
    ("ܟܝ", "sg+2fs", ("ܐ", "")),
    ("ܗ", "sg+3s", ("ܐ", "ܬܐ", "")),
    ("ܟ", "sg+2ms", ("ܐ", "ܬܐ", "")),
    ("ܝ", "sg+1s/pl.constr", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܢ", "sg+1p", ("ܐ", "ܬܐ", "")),
)

# Nominal state/number/gender alternations (without possessive suffix)
NOMINAL_ENDINGS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("ܐܝܬ", "adv", ("ܐ", "ܝܐ", "ܐܝܬ")),
    ("ܘܬܐ", "noun.f.abstr", ("ܘܬܐ", "ܐ", "ܝܐ")),
    ("ܝܬܐ", "noun/adj.f.emph", ("ܝܐ", "ܝܬܐ", "ܐ")),
    ("ܬܐ", "noun/adj.f.emph", ("ܬܐ", "ܐ", "")),
    ("ܬ", "noun.f.constr", ("ܬܐ", "ܐ")),
    ("ܝܐ", "noun/adj.emph", ("ܝܐ", "ܐ", "")),
    ("ܢܐ", "noun/adj.emph", ("ܢܐ", "ܐ", "")),
    ("ܐ", "noun.emph", ("ܐ", "", "ܬܐ")),
    ("ܝ", "noun.pl.constr", ("ܐ", "ܝܐ", "")),
    ("ܝܢ", "noun/adj.pl.abs", ("ܐ", "ܝܐ", "ܬܐ", "")),
    ("ܢ", "noun.f.pl.abs", ("ܬܐ", "ܐ")),
)

# Verbal stem prefixes: (prefix, binyan_tag, restore_initial_or_none)
VERB_PREFIXES: Tuple[Tuple[str, str, Optional[str]], ...] = (
    # Ettaphal
    ("ܡܬܬ", "ettaph.part", None),
    ("ܢܬܬ", "ettaph.impf", None),
    ("ܬܬܬ", "ettaph.impf", None),
    ("ܐܬܬ", "ettaph.perf", None),
    # Ethpeel / Ethpaal (including sibilant metathesis!)
    ("ܡܬ", "ethpe/ethpa.part", None),
    ("ܢܬ", "ethpe/ethpa.impf", None),
    ("ܬܬ", "ethpe/ethpa.impf", None),
    ("ܐܬ", "ethpe/ethpa.perf", None),
    ("ܡܫܬ", "ethpe/ethpa.part", "ܫ"),
    ("ܢܫܬ", "ethpe/ethpa.impf", "ܫ"),
    ("ܬܫܬ", "ethpe/ethpa.impf", "ܫ"),
    ("ܐܫܬ", "ethpe/ethpa.perf", "ܫ"),
    ("ܡܣܬ", "ethpe/ethpa.part", "ܣ"),
    ("ܢܣܬ", "ethpe/ethpa.impf", "ܣ"),
    ("ܬܣܬ", "ethpe/ethpa.impf", "ܣ"),
    ("ܐܣܬ", "ethpe/ethpa.perf", "ܣ"),
    ("ܡܙܕ", "ethpe/ethpa.part", "ܙ"),
    ("ܢܙܕ", "ethpe/ethpa.impf", "ܙ"),
    ("ܬܙܕ", "ethpe/ethpa.impf", "ܙ"),
    ("ܐܙܕ", "ethpe/ethpa.perf", "ܙ"),
    ("ܡܨܛ", "ethpe/ethpa.part", "ܨ"),
    ("ܢܨܛ", "ethpe/ethpa.impf", "ܨ"),
    ("ܬܨܛ", "ethpe/ethpa.impf", "ܨ"),
    ("ܐܨܛ", "ethpe/ethpa.perf", "ܨ"),
    # Shaphel / Eshtaphal
    ("ܡܫ", "shaph.part", None),
    ("ܢܫ", "shaph.impf", None),
    ("ܬܫ", "shaph.impf", None),
    ("ܐܫ", "shaph.perf", None),
    # Aphel I-Yudh / I-Alaph (ܐܘ- / ܡܘ- / ܢܘ- / ܬܘ-)
    ("ܡܘ", "aphel.part", "ܝ"),
    ("ܢܘ", "aphel.impf", "ܝ"),
    ("ܬܘ", "aphel.impf", "ܝ"),
    ("ܐܘ", "aphel.perf", "ܝ"),
    ("ܡܘ", "aphel.part", "ܐ"),
    ("ܢܘ", "aphel.impf", "ܐ"),
    ("ܬܘ", "aphel.impf", "ܐ"),
    ("ܐܘ", "aphel.perf", "ܐ"),
    # Standard Peal / Pael / Aphel single-letter prefixes
    ("ܡ", "part/inf", None),
    ("ܢ", "impf.3m/1p", None),
    ("ܬ", "impf.2/3f", None),
    ("ܐ", "aphel.perf/impf.1s", None),
    ("", "perf/part", None),
)

# Verbal subject & object suffixes (longest first)
VERB_SUFFIXES: Tuple[Tuple[str, str], ...] = (
    ("ܘܢܝܗܝ", "impf.3mp+3ms"),
    ("ܘܢܗܘܢ", "impf.3mp+3mp"),
    ("ܘܢܟܘܢ", "impf.3mp+2mp"),
    ("ܝܢܝܗܝ", "part.mp+3ms"),
    ("ܬܘܢܢܝ", "2mp+1s"),
    ("ܬܘܢܗ", "2mp+3s"),
    ("ܘܢܢܝ", "impf.3mp+1s"),
    ("ܘܢܗ", "impf.3mp+3s"),
    ("ܘܢܟ", "impf.3mp+2ms"),
    ("ܝܘܗܝ", "3mp+3ms"),
    ("ܝܬܘܢ", "perf.2mp"),
    ("ܝܬܗ", "perf+3s"),
    ("ܝܬܟ", "perf+2ms"),
    ("ܬܘܢ", "2mp"),
    ("ܬܝܢ", "2fp"),
    ("ܘܗܝ", "3mp+3ms"),
    ("ܝܗܝ", "+3ms"),
    ("ܘܢܝ", "3mp+1s"),
    ("ܘܢܢ", "3mp+1p"),
    ("ܘܟܘܢ", "3mp+2mp"),
    ("ܘܗܘܢ", "3mp+3mp"),
    ("ܘܗ", "3mp+3s"),
    ("ܘܟ", "3mp+2ms"),
    ("ܬܢܝ", "perf+1s"),
    ("ܬܗ", "perf+3s"),
    ("ܬܟܝ", "perf+2fs"),
    ("ܬܟ", "perf+2ms"),
    ("ܬܟܘܢ", "perf+2mp"),
    ("ܬܗܘܢ", "perf+3mp"),
    ("ܗܘܢ", "+3mp"),
    ("ܗܝܢ", "+3fp"),
    ("ܟܘܢ", "+2mp"),
    ("ܟܝܢ", "+2fp"),
    ("ܝܘܢ", "impf.mp"),
    ("ܢܢܝ", "1p+1s"),
    ("ܘܢ", "impf.3mp/2mp"),
    ("ܝܢ", "part.mp/2fs"),
    ("ܝܘ", "perf.3mp"),
    ("ܢܝ", "+1s"),
    ("ܢܢ", "+1p"),
    ("ܢܗ", "+3s"),
    ("ܢܟ", "+2ms"),
    ("ܝܬ", "perf.1s/2ms"),
    ("ܬܝ", "perf.2fs"),
    ("ܬ", "perf.3fs/1s/2ms"),
    ("ܘ", "perf.3mp/imp.mp"),
    ("ܝ", "perf.3fp/imp.fs"),
    ("ܢ", "perf.1p/impf.fp"),
    ("ܐ", "part.fs/inf"),
    ("ܗ", "+3s"),
    ("ܟ", "+2ms"),
    ("", ""),
)

# English stop words excluded from contextual Greek-Syriac gloss overlap scoring
_GLOSS_STOP = {
    "a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "from", "with", "into",
    "out", "up", "down", "as", "or", "and", "but", "not", "no", "is", "are", "was", "were",
    "be", "been", "being", "have", "has", "had", "do", "does", "did", "it", "its", "he",
    "him", "his", "she", "her", "they", "them", "their", "we", "us", "our", "you", "your",
    "i", "me", "my", "this", "that", "these", "those", "one", "any", "some", "also", "very",
    "more", "most", "used", "same", "esp", "lit", "metaph", "usu", "gen", "pl", "sg", "obj",
}


DEFAULT_OVERRIDES = HERE / "data" / "syriac-lexicon-overrides.tsv"

# Common OCR slips in Jennings 1926 / Payne Smith 1903 English glosses
_OCR_GLOSS_FIXES: Tuple[Tuple[str, str], ...] = (
    (r"\bpertshed\b", "perished"),
    (r"\bfruiz\b", "fruit"),
    (r"\balfar\b", "altar"),
    (r"\bfruth\b", "truth"),
    (r"/ruth\b", "truth"),
    (r"\bspiri[eé]\b", "spirit"),
    (r"\bgnuashed\b", "gnashed"),
    (r"\badjwration\b", "adjuration"),
    (r"\bstmiltiude\b", "similitude"),
    (r"\bewisting\b", "existing"),
    (r"\bcall te mind\b", "call to mind"),
    (r"\bdoor-heeper\b", "door-keeper"),
    (r"\bfarried\b", "tarried"),
    (r"\bwas[eé]e\b", "waste"),
    (r"\baffichon\b", "affliction"),
    (r"\blability\b", "liability"),
    (r"\bprofiiablie\b", "profitable"),
    (r"\bshe people\b", "people"),
    (r"\bshe head\b", "head"),
    (r"\bthe eve\b", "eye"),
    (r"\bfill down\b", "fall down"),
    (r"\bthe atr\b", "the air"),
    (r"\banp,\s*", ""),
    (r"\bdnp,\s*", ""),
    (r"\bZo or for\b", "to, for"),
    (r"\bfor\s+Sor\b", "for"),
    (r"\bSor,\s*", "for, "),
)

_GARBLE_EXACT = {
    "rt", "constr", "cstr", "suff", "infin", "pl", "ps", "inl", "pas", "see", "oo", "io",
    "ae", "imp", "fut", "perf", "part", "act", "pass", "f", "m", "n", "v", "adj", "adv",
    "prep", "conj", "pron", "interj", "pers", "rom", "mt", "mk", "lk", "jn", "cor", "gal",
    "eph", "heb", "rev", "act", "tim", "pet", "thess", "col", "phil", "jas",
}

_ALPHABET_LETTER_RE = re.compile(
    r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|"
    r"twenty-first|twenty-second)\s+letter\s+of\s+the\s+(?:syriac\s+)?alphabet\b",
    re.IGNORECASE,
)


def is_alphabet_letter_entry(ent: "LexiconEntry") -> bool:
    """True for dictionary headwords describing a Syriac letter name rather than a lexical word."""
    txt = (ent.short_gloss + " " + ent.definition[:120])
    return bool(_ALPHABET_LETTER_RE.search(txt))


def _looks_like_ocr_garble_token(tok: str) -> bool:
    """Detect OCR-garbled Syriac glyphs misread as Latin tokens (e.g. 'J$o', 'o>/', 'JUIN', 'wola2', 'Jixs')."""
    t = tok.strip(".,;:!?()[]'\"`“”‘’")
    if not t:
        return False
    if any(ch in t for ch in ("$", "\\", "|", "~", "^", "=", "@", "£", "§", "<", ">", "/", "_")):
        return True
    if any(ch.isdigit() for ch in t) and any(ch.isalpha() for ch in t):
        return True
    # All-caps 3+ letter nonsense other than Roman numerals/OT/NT/LXX/Heb/Gk
    if len(t) >= 3 and t.isupper() and t not in ("GOD", "LORD", "NT", "OT", "LXX", "KJV", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"):
        return True
    # Mixed weird case like 'Jixs', 'Juco', 'oS', 'aN'
    if len(t) >= 2 and any(c.isupper() for c in t[1:]) and any(c.islower() for c in t):
        return True
    # Unusual consonant clusters or impossible English bigrams typical of OCR Syriac->Latin
    low = t.lower()
    if re.search(r"[bcdfghjklmnpqrstvwxz]{5,}", low) and low not in ("strength", "lengths", "twelfth", "eighths", "world"):
        return True
    if re.search(r"(?:xs\b|jx|zx|jq|qj|vx|xj|jix|juco|bdao|jct\b)", low):
        return True
    return False


def clean_short_gloss(raw_gloss: str, definition: str = "", pos: str = "") -> str:
    """Clean residual OCR noise/preambles from a Jennings/Payne Smith short gloss so interlinear
    glosses are concise, readable English (1-3 words, zero OCR garble)."""
    def _clean_candidate(s: str) -> str:
        s = s.strip()
        if not s:
            return ""
        for pat, rep in _OCR_GLOSS_FIXES:
            s = re.sub(pat, rep, s)
        # Strip leading OCR markers, numbering, and dictionary preamble phrases
        s = re.sub(r"^[\s@*#_/\\|\"'`“”‘’.,;:!?()\[\]\d-]+", "", s)
        s = re.sub(r"^(?:[a-z]\)|[a-z]\.|m\.|f\.|pl\.|sg\.|sf\)|cf\.|lit\.|metaph\.|esp\.|usu\.|gen\.|orig\.|prop\.|fig\.|eccl\.|abs\.|constr\.|emph\.|rt\.?)\s+", "", s, flags=re.I)
        s = re.sub(r"^(?:of\s+(?:place|time|persons|things|men|anger|manner)[^:,;]*[:,;]\s*)", "", s, flags=re.I)
        s = re.sub(r"^(?:inseparable\s+prefix|adverb|preposition|conjunction|interjection|particle|defective\s+verb|indeclinable)[^,;:.]*[,;:.]\s*", "", s, flags=re.I)
        # Drop trailing grammatical/reference stubs ("... with S or", "... opp", "... fut", "... Mt. v 4")
        s = re.sub(r"\s+(?:with|opp\.?|esp\.?|fut\.?|impf\.?|perf\.?|inf\.?|infin\.?|constr\.?|pl\.?|sg\.?|cf\.?|see\s+.*)$", "", s, flags=re.I)
        s = re.sub(r",\s*(?:fut|constr|pl|sg|opp|esp|infin|suff|emph|abs|rt|trs|intrans)\.?$", "", s, flags=re.I)
        s = re.sub(r"\s*\([^)]*\)\s*", " ", s)
        s = re.sub(r"\s+", " ", s).strip(" ,;:.!?\"'`“”‘’/-")

        # Keep clean comma-separated clauses (max 2 short phrases, <= 34 chars)
        clauses = [c.strip(" ,;:.!?\"'`“”‘’/-") for c in re.split(r"[;,]", s) if c.strip()]
        kept: List[str] = []
        total_len = 0
        for cl in clauses:
            # Strip leading English articles on single/short noun glosses
            cl_clean = re.sub(r"^(?:a|an|the)\s+", "", cl, flags=re.I) if pos in ("noun", "noun:m", "noun:f", "") else cl
            cl_clean = re.sub(r"^to\s+", "", cl_clean, flags=re.I) if pos == "verb" and len(cl_clean.split()) <= 3 else cl_clean
            toks = cl_clean.split()
            if not toks or len(toks) > 5:
                continue
            if any(_looks_like_ocr_garble_token(t) for t in toks):
                continue
            low = cl_clean.lower()
            if low in _GARBLE_EXACT:
                continue
            if re.fullmatch(r"(?:[ivxlcdm]+\s*\d+|\d+\s*[a-z]?|[a-z]{1,2})", low):
                continue
            if low.startswith(("see ", "pl ", "fem ", "f of ", "formed from ", "compound of ", "used at ", "much used ", "the same")):
                continue
            # Require at least one normal English word (>= 2 lowercase letters)
            if not re.search(r"[a-z]{2,}", cl_clean):
                continue
            if kept and total_len + len(cl_clean) + 2 > 32:
                break
            kept.append(cl_clean)
            total_len += len(cl_clean) + (2 if kept else 0)
            if len(kept) >= 2:
                break
        return ", ".join(kept)

    got = _clean_candidate(raw_gloss)
    if got:
        return got
    # Fallback: mine first clean English phrase from `definition`
    if definition:
        for seg in re.split(r"[.;:]", definition[:240]):
            cand = _clean_candidate(seg)
            if cand and len(cand) >= 3:
                return cand
    return ""


# ---------------------------------------------------------------------------
# Data models & loaders
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class LexiconEntry:
    id: str
    lemma: str
    consonantal_key: str
    pos: str
    short_gloss: str
    definition: str
    source: str
    page: str
    gloss_words: frozenset[str] = dataclasses.field(default_factory=frozenset, compare=False)
    is_override: bool = False
    jennings_id: str = ""
    ps_id: str = ""


@dataclasses.dataclass(frozen=True)
class MorphAnalysis:
    surface: str
    lemma: str
    consonantal_key: str
    morph: str
    short_gloss: str
    source: str
    lexicon_id: str
    match_kind: str  # exact | irregular | morph | fuzzy | unmapped
    score: float
    pos: str = ""
    jennings_id: str = ""
    ps_id: str = ""


def _content_words(text: str) -> frozenset[str]:
    words = re.findall(r"[a-z]{3,}", text.lower())
    return frozenset(w for w in words if w not in _GLOSS_STOP)


class SyriacLexicon:
    """In-memory index over Jennings 1926, Payne Smith 1903, and curated overrides."""

    def __init__(
        self,
        entries: Sequence[LexiconEntry],
        *,
        raw_by_id: Optional[Dict[str, LexiconEntry]] = None,
        override_keys: Optional[Set[str]] = None,
    ) -> None:
        self.entries: List[LexiconEntry] = list(entries)
        self.raw_by_id: Dict[str, LexiconEntry] = dict(raw_by_id or {e.id: e for e in self.entries})
        self.override_keys: Set[str] = set(override_keys or set())
        self.by_key: Dict[str, List[LexiconEntry]] = {}
        self.by_compact: Dict[str, List[LexiconEntry]] = {}
        # Index stripped of medial ܘ / ܝ for plene/defective East-vs-West Syriac matching
        self.by_skeleton: Dict[str, List[LexiconEntry]] = {}
        # Also keep raw Jennings/PS by consonantal_key for article lookup
        self.raw_by_key: Dict[str, List[LexiconEntry]] = {}
        for ent in self.raw_by_id.values():
            if not ent.is_override:
                self.raw_by_key.setdefault(ent.consonantal_key, []).append(ent)

        for ent in self.entries:
            ck = ent.consonantal_key
            # When curated overrides exist for this exact key, suppress raw OCR homographs from active lemmatization
            if not ent.is_override and ck in self.override_keys:
                continue
            if not ent.is_override and is_alphabet_letter_entry(ent):
                continue
            self.by_key.setdefault(ck, []).append(ent)
            comp = ck.replace(" ", "")
            self.by_compact.setdefault(comp, []).append(ent)
            skel = _medial_mater_skeleton(comp)
            if len(skel) >= 2:
                self.by_skeleton.setdefault(skel, []).append(ent)

    @classmethod
    def load_dir(
        cls,
        lexicon_dir: Path,
        *,
        overrides_path: Optional[Path] = None,
        load_overrides: Optional[bool] = None,
    ) -> "SyriacLexicon":
        entries: List[LexiconEntry] = []
        raw_by_id: Dict[str, LexiconEntry] = {}
        tsv_files = sorted(lexicon_dir.glob("*.tsv"))
        if not tsv_files:
            raise FileNotFoundError(f"No .tsv lexicon files found in {lexicon_dir}")
        for tsv in tsv_files:
            with tsv.open("r", encoding="utf-8") as fh:
                header_seen = False
                for line in fh:
                    if not line.strip() or line.startswith("#"):
                        continue
                    if not header_seen and line.startswith("id\t"):
                        header_seen = True
                        continue
                    cols = line.rstrip("\r\n").split("\t")
                    if len(cols) < 8:
                        continue
                    eid, lemma, ck, pos, sgloss, defn, src, page = cols[:8]
                    cleaned = clean_short_gloss(sgloss, defn, pos) or sgloss
                    gw = _content_words(cleaned + " " + sgloss + " " + defn[:160])
                    ent = LexiconEntry(
                        id=eid,
                        lemma=lemma,
                        consonantal_key=ck,
                        pos=pos,
                        short_gloss=cleaned,
                        definition=defn,
                        source=src,
                        page=page,
                        gloss_words=gw,
                        is_override=False,
                        jennings_id=eid if src == "jennings-1926" else "",
                        ps_id=eid if src == "payne-smith-1903" else "",
                    )
                    entries.append(ent)
                    raw_by_id[eid] = ent

        default_lex_dir = (REPO_ROOT / "data" / "lexicon" / "syriac").resolve()
        use_ov = (
            True if overrides_path is not None
            else (load_overrides if load_overrides is not None else lexicon_dir.resolve() == default_lex_dir)
        )
        ov_path = (overrides_path or DEFAULT_OVERRIDES) if use_ov else None
        override_keys: Set[str] = set()
        if ov_path and ov_path.is_file():
            with ov_path.open("r", encoding="utf-8") as fh:
                header_seen = False
                ov_idx = 0
                for line in fh:
                    if not line.strip() or line.startswith("#"):
                        continue
                    if not header_seen and line.startswith("consonantal_key\t"):
                        header_seen = True
                        continue
                    cols = line.rstrip("\r\n").split("\t")
                    if len(cols) < 5:
                        continue
                    ck = cols[0].strip()
                    lemma = sn.normalize_syriac(cols[1].strip())
                    pos = cols[2].strip()
                    sgloss = cols[3].strip()
                    defn = cols[4].strip()
                    jid = cols[5].strip() if len(cols) > 5 else ""
                    pid = cols[6].strip() if len(cols) > 6 else ""
                    if not ck or not lemma:
                        continue
                    ov_idx += 1
                    eid = f"syr:ov:{ov_idx:04d}"
                    src = "jennings-1926" if jid else ("payne-smith-1903" if pid else "curated")
                    page = raw_by_id[jid].page if jid in raw_by_id else (raw_by_id[pid].page if pid in raw_by_id else "")
                    gw = _content_words(sgloss + " " + defn)
                    ent = LexiconEntry(
                        id=eid,
                        lemma=lemma,
                        consonantal_key=ck,
                        pos=pos,
                        short_gloss=sgloss,
                        definition=defn,
                        source=src,
                        page=page,
                        gloss_words=gw,
                        is_override=True,
                        jennings_id=jid,
                        ps_id=pid,
                    )
                    entries.append(ent)
                    raw_by_id[eid] = ent
                    override_keys.add(ck)

        return cls(entries, raw_by_id=raw_by_id, override_keys=override_keys)

    def lookup(self, key: str) -> List[LexiconEntry]:
        res = self.by_key.get(key)
        if res:
            return res
        comp = key.replace(" ", "")
        return self.by_compact.get(comp, [])


def _medial_mater_skeleton(ck: str) -> str:
    """Keep first and last consonant, stripping medial matres lectionis ܘ and ܝ."""
    if len(ck) <= 2:
        return ck
    mid = "".join(ch for ch in ck[1:-1] if ch not in ("ܘ", "ܝ"))
    return ck[0] + mid + ck[-1]


class GreekContextIndex:
    """Read-only parallel Greek NT (`gnt`) gloss extractor from `original.sqlite`
    for contextual homograph disambiguation."""

    def __init__(self, sqlite_path: Path) -> None:
        self._verse_words: Dict[str, frozenset[str]] = {}
        if not sqlite_path.is_file():
            return
        con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
        try:
            gloss_map = dict(con.execute("SELECT id, text FROM gloss").fetchall())
            lex_gloss = dict(
                con.execute("SELECT id, gloss FROM lexicon WHERE lang = 'grc' AND gloss IS NOT NULL").fetchall()
            )
            for ref, blob in con.execute("SELECT ref, words FROM verse WHERE layer = 'gnt'"):
                raw = zlib.decompress(blob, -15).decode("utf-8", "ignore")
                bag: Set[str] = set()
                for row in raw.splitlines():
                    cols = row.split("\t")
                    if len(cols) < 5:
                        continue
                    try:
                        lex_id = int(cols[2])
                        gloss_id = int(cols[4])
                    except ValueError:
                        continue
                    g1 = gloss_map.get(gloss_id, "")
                    g2 = lex_gloss.get(lex_id, "")
                    if g1:
                        bag.update(_content_words(g1))
                    if g2:
                        bag.update(_content_words(g2))
                if bag:
                    self._verse_words[ref] = frozenset(bag)
        finally:
            con.close()

    def verse_gloss_words(self, osis: Optional[str]) -> frozenset[str]:
        if not osis:
            return frozenset()
        return self._verse_words.get(osis, frozenset())


# ---------------------------------------------------------------------------
# Morphological analyzer & lemmatizer
# ---------------------------------------------------------------------------

class SyriacMorphAnalyzer:
    """Clean-room Classical Syriac morphological analyzer backed by Jennings + Payne Smith."""

    def __init__(
        self,
        lexicon: SyriacLexicon,
        greek_ctx: Optional[GreekContextIndex] = None,
    ) -> None:
        self.lexicon = lexicon
        self.greek_ctx = greek_ctx

    def _entry_quality_bonus(self, ent: LexiconEntry) -> float:
        """Rank curated overrides highest, then Jennings 1926 for NT Peshitta glosses."""
        bonus = 0.0
        if ent.is_override:
            bonus += 2.6
        elif ent.source == "jennings-1926":
            bonus += 1.4
        else:
            bonus += 0.8
        # Prefer entries with concise, non-cross-ref glosses
        gl = ent.short_gloss.lower()
        if not gl:
            bonus -= 2.0
        elif gl.startswith(("see ", "see under", "pl. of", "fem. of", "f. of")):
            bonus -= 1.2
        if 2 <= len(ent.short_gloss) <= 36:
            bonus += 0.3
        # Slight penalty for noisy OCR characters in short_gloss
        if any(ch in ent.short_gloss for ch in ("?", "\\", "|", "~", "@", "_")):
            bonus -= 0.8
        return bonus

    def _vocalization_bonus(self, norm_surface: str, ck: str, pref_tag: str, ent: LexiconEntry) -> float:
        """East Syriac vocalization disambiguation for high-frequency homographs."""
        base_pos = ent.pos.split(":")[0]
        gl = ent.short_gloss.lower()
        # ܘܠܵܐ ("and not") vs ܘܵܠܹܐ ("it is fitting")
        if ck == "ܘܠܐ":
            # Zqapha on initial ܘ (ܘܵ...) marks verb ܘܵܠܹܐ; Zqapha on ܠ (ܘܠܵܐ) marks conj+neg
            has_w_zqapha = bool(re.search(r"ܘ[\u0730-\u074a]*\u0735", norm_surface))
            if pref_tag == "conj" and ent.consonantal_key == "ܠܐ":
                return -6.0 if has_w_zqapha else 6.0
            if ent.consonantal_key == "ܘܠܐ":
                return 6.0 if has_w_zqapha else -6.0
        # ܕܠܵܐ ("without / that not") -> always rel + ܠܐ
        if ck == "ܕܠܐ":
            if pref_tag == "rel" and ent.consonantal_key == "ܠܐ":
                return 6.0
            if ent.consonantal_key == "ܕܠܐ":
                return -6.0
        # ܚܘܼܒܵܐ ("love", hbasa/esasa) vs ܚܵܘܒܵܐ ("debt, sin", zqapha/pthaha on ܚ)
        if ent.consonantal_key == "ܚܘܒܐ":
            has_u = any(m in norm_surface for m in ("\u073c", "\u073d", "\u073e"))
            has_aw = bool(re.search(r"ܚ[\u0730-\u074a]*[\u0730\u0731\u0732\u0733\u0734\u0735]", norm_surface))
            if has_u and not has_aw:
                return 4.5 if "love" in gl else -3.0
            if has_aw and not has_u:
                return 4.5 if "debt" in gl else -3.0
        # ܗܘܼ ("he", esasa) vs ܗܵܘ ("that", zqapha)
        if ent.consonantal_key == "ܗܘ":
            has_zq = "\u0735" in norm_surface or "\u0733" in norm_surface
            has_u = any(m in norm_surface for m in ("\u073c", "\u073d", "\u073e"))
            if has_zq and not has_u:
                return 3.5 if base_pos == "dem" else -2.0
            if has_u:
                return 3.5 if base_pos == "pron" else -2.0
        # ܗܝܼ ("she") vs ܗܵܝ ("that", f.)
        if ent.consonantal_key == "ܗܝ":
            has_zq = "\u0735" in norm_surface or "\u0733" in norm_surface
            if has_zq:
                return 3.5 if base_pos == "dem" else -2.0
            return 2.0 if base_pos == "pron" else 0.0
        # ܡ̣ܢ ("from", dot below / zlama) vs ܡܲܢ ("who?", pthaha)
        if ent.consonantal_key == "ܡܢ":
            has_pth = "\u0732" in norm_surface or "\u0730" in norm_surface or "\u0731" in norm_surface
            if has_pth:
                return 4.0 if base_pos == "interrog" else -2.5
            return 3.5 if base_pos == "prep" else -1.5
        # ܥܲܒ݂ܕܵܐ ("servant", pthaha on ܥ) vs ܥܒ݂ܵܕ݂ܵܐ ("work, deed", zqapha on ܒ)
        if ent.consonantal_key == "ܥܒܕܐ":
            has_ayin_pth = bool(re.search(r"ܥ[\u0730-\u074a]*[\u0730\u0731\u0732]", norm_surface))
            has_beth_zq = bool(re.search(r"ܒ[\u0730-\u074a]*[\u0733\u0734\u0735]", norm_surface))
            if has_ayin_pth and not has_beth_zq:
                return 4.0 if "servant" in gl else -2.5
            if has_beth_zq:
                return 4.0 if "work" in gl else -2.5
        # ܫܠܵܡܵܐ ("peace", zqapha on ܠ) vs ܫܲܠܡܵܐ ("whole", pthaha on ܫ)
        if ent.consonantal_key == "ܫܠܡܐ":
            has_sh_pth = bool(re.search(r"ܫ[\u0730-\u074a]*[\u0730\u0731\u0732]", norm_surface))
            if has_sh_pth:
                return 3.5 if "whole" in gl else -2.0
            return 2.5 if "peace" in gl else -1.0
        # ܬܘܼܒ݂ ("again", adv) vs ܬܵܒ݂ ("repent", verb)
        if ent.consonantal_key == "ܬܘܒ":
            if ck.endswith("ܬܘܒ") and not any(m in norm_surface for m in ("\u0735",)):
                return 3.0 if base_pos == "adv" else -1.5
        # ܡܸܠܹ̈ܐ ("words", seyame or zlama on ܡ) vs ܡܠܵܐ ("be full", verb)
        if ck.endswith("ܡܠܐ"):
            if "\u0308" in norm_surface or bool(re.search(r"ܡ[\u0730-\u074a]*[\u0736\u0737\u0738\u0739]", norm_surface)):
                if ent.consonantal_key == "ܡܠܬܐ":
                    return 4.5
        # ܚܕ݂ܵܐ ("one (f.)", num) vs ܚܕ݂ܝܼ ("rejoice", verb)
        if ent.consonantal_key == "ܚܕܐ":
            if ck.endswith("ܚܕܐ"):
                return 4.0 if base_pos == "num" else -2.5
            return 3.0 if base_pos == "verb" else -1.5
        # ܩܕ݂ܵܡ ("before", prep) vs ܩܲܕܸܡ ("precede", verb)
        if ent.consonantal_key == "ܩܕܡ":
            has_q_pth = bool(re.search(r"ܩ[\u0730-\u074a]*[\u0730\u0731\u0732]", norm_surface))
            if has_q_pth:
                return 3.5 if base_pos == "verb" else -2.0
            if ck in ("ܩܕܡ", "ܒܩܕܡ", "ܡܢܩܕܡ") or ck.startswith("ܩܕܡܝ") or ck.startswith("ܩܕܡܘ"):
                return 3.5 if base_pos == "prep" else -2.0
        # ܐܵܘ ("or", conj) vs ܐܘܿ ("O!", interj)
        if ent.consonantal_key == "ܐܘ":
            if "\u073f" in norm_surface:
                return 3.5 if base_pos == "interj" else -2.0
            return 2.5 if base_pos == "conj" else -1.0
        return 0.0

    def _score_candidate(
        self,
        ent: LexiconEntry,
        base_score: float,
        expected_pos_hint: Optional[str],
        gnt_words: frozenset[str],
        *,
        norm_surface: str = "",
        ck: str = "",
        pref_tag: str = "",
    ) -> float:
        score = base_score + self._entry_quality_bonus(ent)
        if norm_surface:
            score += self._vocalization_bonus(norm_surface, ck, pref_tag, ent)
        base_pos = ent.pos.split(":")[0]
        if expected_pos_hint:
            if expected_pos_hint == "verb" and base_pos == "verb":
                score += 1.5
            elif expected_pos_hint == "noun" and base_pos in ("noun", "adj", "proper"):
                score += 1.0
            elif expected_pos_hint == "prep" and base_pos in ("prep", "conj", "adv", "neg", "part"):
                score += 2.2
            elif expected_pos_hint == "proper" and base_pos == "proper":
                score += 1.4
            elif expected_pos_hint == "pron" and base_pos in ("pron", "dem", "interrog"):
                score += 1.4
        if gnt_words and ent.gloss_words:
            overlap = len(gnt_words & ent.gloss_words)
            if overlap > 0:
                # Strong contextual disambiguation boost (capped so spurious morph matches don't beat exact!)
                score += min(4.5, 2.5 + 0.8 * (overlap - 1))
        return score

    def _generate_weak_roots(self, stem: str) -> List[Tuple[str, str]]:
        """Given a 2- or 3-consonant verbal stem, yield plausible Classical Syriac roots."""
        out: List[Tuple[str, str]] = [(stem, "")]
        n = len(stem)
        if n == 2:
            # III-Alaph / III-Yudh (e.g. ܚܙ -> ܚܙܐ, ܒܥ -> ܒܥܐ)
            out.append((stem + "ܐ", "III-alaph"))
            # Hollow verbs (ܥ״ܘ / ܥ״ܝ: e.g. ܩܡ -> ܩܘܡ, ܣܡ -> ܣܝܡ)
            out.append((stem[0] + "ܘ" + stem[1], "hollow-w"))
            out.append((stem[0] + "ܝ" + stem[1], "hollow-y"))
            # I-Nun assimilation (ܦ״ܢ: e.g. ܦܩ -> ܢܦܩ, ܣܒ -> ܢܣܒ)
            out.append(("ܢ" + stem, "I-nun"))
            # I-Yudh (ܦ״ܝ: e.g. ܠܕ -> ܝܠܕ, ܕܥ -> ܝܕܥ)
            out.append(("ܝ" + stem, "I-yudh"))
            # I-Alaph (ܦ״ܐ: e.g. ܟܠ -> ܐܟܠ)
            out.append(("ܐ" + stem, "I-alaph"))
            # Geminate (ܥ״ܥ: e.g. ܥܠ -> ܥܠܠ, ܡܠ -> ܡܠܠ)
            out.append((stem + stem[1], "geminate"))
        elif n == 3:
            # III-Alaph written with ܝ (e.g. ܚܙܝ -> ܚܙܐ)
            if stem.endswith("ܝ"):
                out.append((stem[:-1] + "ܐ", "III-alaph"))
            # Passive participle Peal C1C2ܝC3 -> C1C2C3 (e.g. ܟܬܝܒ -> ܟܬܒ, ܡܫܝܚ -> ܡܫܚ)
            if stem[2] != "ܝ" and "ܝ" in stem[1:]:
                pass
            # Hollow imperfect/participle C1ܘC3 or C1ܝC3 or C1ܐC3 -> C1C3 or C1ܘC3
            if stem[1] == "ܐ":
                out.append((stem[0] + stem[2], "act.part.hollow"))
                out.append((stem[0] + "ܘ" + stem[2], "act.part.hollow-w"))
                out.append((stem[0] + "ܝ" + stem[2], "act.part.hollow-y"))
            elif stem[1] == "ܘ":
                out.append((stem[0] + stem[2], "hollow-short"))
            elif stem[1] == "ܝ":
                out.append((stem[0] + stem[2], "hollow-short"))
                out.append((stem[0] + "ܘ" + stem[2], "aphel.hollow"))
        elif n == 4:
            # Peal passive participle C1 C2 ܝ C3 (e.g. ܟܬܝܒ -> ܟܬܒ, ܩܛܝܠ -> ܩܛܠ, ܝܠܝܕ -> ܝܠܕ)
            if stem[2] == "ܝ":
                out.append((stem[0] + stem[1] + stem[3], "pass.part"))
            # Active participle / imperfect with plene ܘ (C1 C2 ܘ C3 -> C1 C2 C3, e.g. ܢܦܘܩ -> ܢܦܩ)
            if stem[2] == "ܘ":
                out.append((stem[0] + stem[1] + stem[3], "plene-w"))
            # Active participle with medial ܐ (C1 ܐ C2 C3 -> C1 C2 C3)
            if stem[1] == "ܐ":
                out.append((stem[0] + stem[2] + stem[3], "part-a"))
            # Quadriliteral / III-alaph with ܝ
            if stem.endswith("ܝ"):
                out.append((stem[:-1] + "ܐ", "III-alaph"))
        return out

    def _collect_stem_candidates(
        self,
        stem: str,
        pref_tag: str,
        has_seyame: bool,
        gnt_words: frozenset[str],
        *,
        norm_surface: str = "",
        full_ck: str = "",
    ) -> List[Tuple[float, str, str, LexiconEntry]]:
        """Return list of (score, morph_tag, match_kind, entry) for a proclitic-stripped stem."""
        cands: List[Tuple[float, str, str, LexiconEntry]] = []
        pfx = f"{pref_tag}+" if pref_tag else ""
        pl_hint = ".pl" if has_seyame else ""

        def _is_nominal(ent: LexiconEntry) -> bool:
            return ent.pos.split(":")[0] in ("noun", "adj", "proper", "num", "")

        def add_entries(
            entries: Sequence[LexiconEntry],
            base_score: float,
            morph: str,
            kind: str,
            pos_hint: Optional[str] = None,
        ) -> None:
            for ent in entries:
                sc = self._score_candidate(
                    ent,
                    base_score,
                    pos_hint,
                    gnt_words,
                    norm_surface=norm_surface,
                    ck=full_ck or stem,
                    pref_tag=pref_tag,
                )
                cands.append((sc, morph, kind, ent))

        # 1. Exact direct lexicon match on stem
        direct = self.lexicon.lookup(stem)
        if direct:
            kind = "exact" if not pref_tag else "morph"
            base = 20.0 if not pref_tag else 17.5
            morph = f"{pfx}exact{pl_hint}" if not pref_tag else f"{pfx}stem{pl_hint}"
            add_entries(direct, base, morph, kind, "noun" if has_seyame else None)

        # 2. Preposition + pronominal suffix table (closed class)
        if stem in PREP_SUFFIX_FORMS:
            target_k, mtag = PREP_SUFFIX_FORMS[stem]
            ents = self.lexicon.lookup(target_k)
            if ents:
                # Closed-class preposition+suffix forms (e.g. ܠܗ, ܒܗ, ܠܟ, ܡܢܗ) outrank spurious exact homographs
                add_entries(ents, 21.0 if not pref_tag else 18.4, f"{pfx}{mtag}", "morph", "prep")

        # 3. Irregular / suppletive Classical Syriac paradigm table
        if stem in IRREGULAR_STEMS:
            target_keys, mtag = IRREGULAR_STEMS[stem]
            pos_h = (
                "verb" if mtag.startswith("verb")
                else ("proper" if mtag == "proper"
                      else ("pron" if mtag.startswith(("pron", "dem", "interrog"))
                            else ("prep" if mtag in ("prep", "conj", "adv", "neg", "neg.exist", "quant")
                                  else ("noun" if mtag.startswith("noun") else None))))
            )
            matched_irreg: List[LexiconEntry] = []
            for tk in target_keys:
                hits = self.lexicon.lookup(tk)
                if hits:
                    matched_irreg.extend(hits)
                    break
            if matched_irreg:
                add_entries(matched_irreg, 20.6 if not pref_tag else 18.0, f"{pfx}{mtag}", "irregular", pos_h)

        # 4. Nominal state / ending alternations (only matching nominal/adjectival entries!)
        if len(stem) >= 2:
            for add_end, mtag in (("ܐ", "noun.abs/constr"), ("ܬܐ", "noun.f.abs"), ("ܝܐ", "adj.abs")):
                # Avoid turning 2-letter function words like ܟܠ into unrelated 3-letter feminine nouns (ܟܠܬܐ)
                if add_end == "ܬܐ" and len(stem) < 3:
                    continue
                ents = [e for e in self.lexicon.lookup(stem + add_end) if _is_nominal(e)]
                if ents:
                    # Emphatic <-> absolute (-ܐ <-> ∅) is the same lexeme; keep close to exact so GNT context can disambiguate!
                    b_em = (18.2 if not pref_tag else 16.4) if add_end == "ܐ" else (15.8 if not pref_tag else 14.5)
                    add_entries(ents, b_em, f"{pfx}{mtag}{pl_hint}", "morph", "noun")

            for suf, mtag, repls in NOMINAL_ENDINGS:
                if suf and stem.endswith(suf) and len(stem) - len(suf) >= 2:
                    base = stem[: -len(suf)]
                    for rep in repls:
                        cand_k = base + rep
                        if cand_k == stem:
                            continue
                        ents = [e for e in self.lexicon.lookup(cand_k) if _is_nominal(e)]
                        if ents:
                            # Stripping emphatic -ܐ -> bare noun lemma (e.g. ܚܘܒܐ -> ܚܘܒ) is the same lexeme!
                            b_em = (18.2 if not pref_tag else 16.4) if (suf == "ܐ" and rep == "") else (15.2 if not pref_tag else 14.0)
                            add_entries(ents, b_em, f"{pfx}{mtag}{pl_hint}", "morph", "noun")

        # 5. Nominal possessive suffixes (only matching nominal/adjectival entries!)
        for suf, stag, repls in NOMINAL_SUFFIXES:
            if stem.endswith(suf) and len(stem) - len(suf) >= 2:
                base = stem[: -len(suf)]
                for rep_idx, rep in enumerate(repls):
                    cand_k = base + rep
                    ents = [e for e in self.lexicon.lookup(cand_k) if _is_nominal(e)]
                    if ents:
                        sbonus = min(0.8, len(suf) * 0.15)
                        # Prefer emphatic citation form (-ܐ / -ܬܐ / -ܘܬܐ) over bare stem when both exist (e.g. ܪܘܚܗ -> ܪܘܚܐ)
                        emph_bonus = 0.7 if rep in ("ܐ", "ܬܐ", "ܘܬܐ") else 0.0
                        add_entries(
                            ents,
                            (15.0 if not pref_tag else 13.8) + sbonus + emph_bonus,
                            f"{pfx}noun.{stag}",
                            "morph",
                            "noun",
                        )

        # 6. Verbal inflection across Peal / Pael / Aphel / Ethpeel / Ethpaal / Ettaphal / Shaphel
        if len(stem) >= 3:
            seen_vkeys: Set[Tuple[str, str]] = set()
            for vpref, binyan, restore_c in VERB_PREFIXES:
                if vpref and not stem.startswith(vpref):
                    continue
                after_p = (restore_c or "") + stem[len(vpref):]
                if len(after_p) < 2:
                    continue
                for vsuf, vstag in VERB_SUFFIXES:
                    if vsuf and not after_p.endswith(vsuf):
                        continue
                    core = after_p[: len(after_p) - len(vsuf)] if vsuf else after_p
                    if len(core) < 2 or len(core) > 5:
                        continue
                    if not vpref and not vsuf and len(core) == len(stem):
                        weak_list = self._generate_weak_roots(core)[1:]
                    else:
                        weak_list = self._generate_weak_roots(core)
                    for root_k, wtag in weak_list:
                        if len(root_k) < 2:
                            continue
                        if len(root_k) == 2 and vpref and vsuf:
                            continue
                        ents = self.lexicon.lookup(root_k)
                        if not ents:
                            continue
                        # Match explicit verbs, OR untagged >=3-letter entries (catching verbs like ܗܝܡܢ whose POS was blank)
                        verb_ents = [e for e in ents if e.pos.split(":")[0] == "verb"]
                        if not verb_ents and len(root_k) >= 3:
                            verb_ents = [e for e in ents if e.pos == ""]
                        if not verb_ents:
                            continue
                        m_parts = ["verb", binyan]
                        if vstag:
                            m_parts.append(vstag)
                        if wtag:
                            m_parts.append(wtag)
                        mtag = f"{pfx}{'.'.join(m_parts)}"
                        vk = (root_k, mtag)
                        if vk in seen_vkeys:
                            continue
                        seen_vkeys.add(vk)
                        bscore = 15.2 if not pref_tag else 14.0
                        if not any(e.pos.split(":")[0] == "verb" for e in verb_ents):
                            bscore -= 0.7
                        if wtag:
                            bscore -= 0.9
                        if len(core) == 2:
                            bscore -= 0.8
                        add_entries(verb_ents, bscore, mtag, "morph", "verb")

        return cands

    def _fuzzy_fallback(
        self,
        stem: str,
        pref_tag: str,
        gnt_words: frozenset[str],
    ) -> List[Tuple[float, str, str, LexiconEntry]]:
        """Last-resort conservative tolerance for East-vs-West Syriac matres lectionis (ܘ/ܝ)
        and Mosul/Serto OCR 1-char confusions (especially ܕ<->ܪ, ܒ<->ܟ, ܗ<->ܚ)."""
        cands: List[Tuple[float, str, str, LexiconEntry]] = []
        pfx = f"{pref_tag}+" if pref_tag else ""

        # A. Medial mater lectionis skeleton match (e.g. ܕܘܘܝܕ -> ܕܘܝܕ, ܩܕܫܐ -> ܩܕܝܫܐ, ܟܬܒܐ)
        if len(stem) >= 3:
            skel = _medial_mater_skeleton(stem)
            for ent in self.lexicon.by_skeleton.get(skel, []):
                comp = ent.consonantal_key.replace(" ", "")
                if abs(len(comp) - len(stem)) <= 2 and sn.levenshtein(stem, comp) <= 2:
                    sc = self._score_candidate(ent, 11.2, None, gnt_words)
                    cands.append((sc, f"{pfx}orth.mater", "morph", ent))

            # Also check emphatic -ܐ on skeleton
            skel_a = _medial_mater_skeleton(stem + "ܐ")
            for ent in self.lexicon.by_skeleton.get(skel_a, []):
                comp = ent.consonantal_key.replace(" ", "")
                if abs(len(comp) - (len(stem) + 1)) <= 1 and sn.levenshtein(stem + "ܐ", comp) <= 1:
                    sc = self._score_candidate(ent, 10.6, "noun", gnt_words)
                    cands.append((sc, f"{pfx}orth.mater+emph", "morph", ent))

        if cands:
            return cands

        # B. Single-character Dalath/Rish (ܕ<->ܪ) swap — extremely common in Syriac print/OCR!
        if "ܕ" in stem or "ܪ" in stem:
            for i, ch in enumerate(stem):
                if ch in ("ܕ", "ܪ"):
                    alt = stem[:i] + ("ܪ" if ch == "ܕ" else "ܕ") + stem[i + 1:]
                    ents = self.lexicon.lookup(alt)
                    if ents:
                        for ent in ents:
                            sc = self._score_candidate(ent, 9.8, None, gnt_words)
                            cands.append((sc, f"{pfx}ocr.dr-swap", "fuzzy", ent))
                    elif len(alt) >= 3:
                        ents_a = self.lexicon.lookup(alt + "ܐ")
                        for ent in ents_a:
                            sc = self._score_candidate(ent, 9.2, "noun", gnt_words)
                            cands.append((sc, f"{pfx}ocr.dr-swap+emph", "fuzzy", ent))
        return cands

    def analyze_word(
        self,
        surface: str,
        *,
        osis: Optional[str] = None,
        parallel_words: Optional[frozenset[str]] = None,
    ) -> MorphAnalysis:
        """Analyze and lemmatize a single Syriac word token."""
        norm = sn.normalize_syriac(surface)
        has_seyame = "\u0308" in norm
        ck = sn.consonantal_key(norm).replace(" ", "")
        if not ck:
            return MorphAnalysis(surface, "", "", "unmapped", "", "", "", "unmapped", 0.0)

        if parallel_words is not None:
            gnt_words = parallel_words
        elif self.greek_ctx:
            gnt_words = self.greek_ctx.verse_gloss_words(osis)
        else:
            gnt_words = frozenset()
        all_cands: List[Tuple[float, str, str, LexiconEntry]] = []

        # Try full word (no proclitic stripped)
        all_cands.extend(
            self._collect_stem_candidates(ck, "", has_seyame, gnt_words, norm_surface=norm, full_ck=ck)
        )

        # Try stripping valid proclitics (BDWL combinations)
        for pfx_str, pfx_tag in PROCLITICS:
            if ck.startswith(pfx_str) and len(ck) - len(pfx_str) >= 2:
                rem = ck[len(pfx_str):]
                all_cands.extend(
                    self._collect_stem_candidates(rem, pfx_tag, has_seyame, gnt_words, norm_surface=norm, full_ck=ck)
                )

        # If nothing matched cleanly, try conservative orthographic/OCR fallback (full + proclitic-stripped)
        if not all_cands:
            all_cands.extend(self._fuzzy_fallback(ck, "", gnt_words))
            for pfx_str, pfx_tag in PROCLITICS:
                if ck.startswith(pfx_str) and len(ck) - len(pfx_str) >= 3:
                    rem = ck[len(pfx_str):]
                    all_cands.extend(self._fuzzy_fallback(rem, pfx_tag, gnt_words))
                    # Also try stripping single possessive suffix after ܕ<->ܪ swap
                    for suf, stag, repls in NOMINAL_SUFFIXES[:22]:
                        if rem.endswith(suf) and len(rem) - len(suf) >= 3:
                            base = rem[: -len(suf)]
                            for rep in repls[:1]:
                                all_cands.extend(
                                    self._fuzzy_fallback(base + rep, f"{pfx_tag}+{stag}", gnt_words)
                                )

        if not all_cands:
            return MorphAnalysis(
                surface=norm,
                lemma="",
                consonantal_key=ck,
                morph="unmapped",
                short_gloss="",
                source="",
                lexicon_id="",
                match_kind="unmapped",
                score=0.0,
            )

        # Pick highest-scoring candidate deterministically (tie-break by override, source, then ID)
        all_cands.sort(
            key=lambda it: (
                -it[0],
                0 if it[3].is_override else 1,
                0 if it[3].source == "jennings-1926" else 1,
                it[3].id,
            )
        )
        best_score, best_morph, best_kind, best_ent = all_cands[0]
        return MorphAnalysis(
            surface=norm,
            lemma=best_ent.lemma,
            consonantal_key=best_ent.consonantal_key,
            morph=best_morph,
            short_gloss=best_ent.short_gloss,
            source=best_ent.source,
            lexicon_id=best_ent.id,
            match_kind=best_kind,
            score=round(best_score, 3),
            pos=best_ent.pos,
            jennings_id=best_ent.jennings_id,
            ps_id=best_ent.ps_id,
        )

    def analyze_verse(
        self,
        verse_text: str,
        *,
        osis: Optional[str] = None,
        parallel_words: Optional[frozenset[str]] = None,
    ) -> List[MorphAnalysis]:
        tokens = sn.tokenize_syriac_words(verse_text)
        return [self.analyze_word(tok, osis=osis, parallel_words=parallel_words) for tok in tokens]


# ---------------------------------------------------------------------------
# Corpus evaluation & QA report CLI
# ---------------------------------------------------------------------------

def load_peshitta_tsv(path: Path) -> List[Tuple[str, str]]:
    verses: List[Tuple[str, str]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) >= 2:
                verses.append((cols[0], cols[1]))
    return verses


def evaluate_corpus(
    analyzer: SyriacMorphAnalyzer,
    verses: Sequence[Tuple[str, str]],
    qa_refs: Sequence[str],
    *,
    top_n: int = 50,
) -> Dict[str, Any]:
    total_tokens = 0
    counts: collections.Counter[str] = collections.Counter()
    source_counts: collections.Counter[str] = collections.Counter()
    unmapped_freq: collections.Counter[str] = collections.Counter()
    unmapped_examples: Dict[str, str] = {}
    qa_tables: Dict[str, List[Dict[str, str]]] = {}
    qa_set = set(qa_refs)

    for osis, text in verses:
        analyses = analyzer.analyze_verse(text, osis=osis)
        if osis in qa_set:
            qa_tables[osis] = [
                {
                    "surface": a.surface,
                    "lemma": a.lemma,
                    "consonantal_key": a.consonantal_key,
                    "morph": a.morph,
                    "short_gloss": a.short_gloss,
                    "source": a.source,
                    "match_kind": a.match_kind,
                }
                for a in analyses
            ]
        for a in analyses:
            total_tokens += 1
            counts[a.match_kind] += 1
            if a.source:
                source_counts[a.source] += 1
            if a.match_kind == "unmapped":
                unmapped_freq[a.consonantal_key] += 1
                unmapped_examples.setdefault(a.consonantal_key, f"{a.surface} ({osis})")

    matched = total_tokens - counts["unmapped"]
    return {
        "verses": len(verses),
        "total_tokens": total_tokens,
        "matched_tokens": matched,
        "coverage_pct": round(100.0 * matched / max(1, total_tokens), 2),
        "by_match_kind": dict(counts),
        "by_source": dict(source_counts),
        "top_unmapped": [
            {"consonantal_key": k, "count": c, "example": unmapped_examples[k]}
            for k, c in unmapped_freq.most_common(top_n)
        ],
        "qa_verses": qa_tables,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Clean-room Syriac morphological analyzer & corpus evaluator.")
    ap.add_argument(
        "--corpus",
        type=Path,
        default=REPO_ROOT / "data" / "scripture" / "peshitta-nt-mosul1891.tsv",
    )
    ap.add_argument(
        "--lexicon-dir",
        type=Path,
        default=REPO_ROOT / "data" / "lexicon" / "syriac",
    )
    ap.add_argument(
        "--sqlite",
        type=Path,
        default=None,
        help="Optional read-only original.sqlite for parallel Greek NT (gnt) gloss disambiguation",
    )
    ap.add_argument(
        "--verses",
        type=str,
        default="Matt.1.1,Matt.4.11,Mark.1.1,John.1.1,John.3.16,Rom.8.1,1Cor.13.4,Heb.1.1",
        help="Comma-separated OSIS refs for per-word QA tables",
    )
    ap.add_argument("--top-residuals", type=int, default=50)
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args(argv)

    lexicon = SyriacLexicon.load_dir(args.lexicon_dir)
    gctx = GreekContextIndex(args.sqlite) if args.sqlite and args.sqlite.is_file() else None
    analyzer = SyriacMorphAnalyzer(lexicon, greek_ctx=gctx)
    verses = load_peshitta_tsv(args.corpus)
    qa_refs = [v.strip() for v in args.verses.split(",") if v.strip()]

    report = evaluate_corpus(analyzer, verses, qa_refs, top_n=args.top_residuals)

    # Print readable summary
    by_src_lex = collections.Counter(e.source for e in lexicon.entries)
    print("=== Syriac Lexicon & Morphological Lemmatizer Evaluation ===")
    print(f"Lexicon entries: {len(lexicon.entries)} ({dict(by_src_lex)})")
    print(f"Unique consonantal keys: {len(lexicon.by_key)}")
    print(f"Corpus verses: {report['verses']} | Total tokens: {report['total_tokens']}")
    print(
        f"Matched: {report['matched_tokens']}/{report['total_tokens']} ({report['coverage_pct']}%)"
    )
    print(f"By match kind: {report['by_match_kind']}")
    print(f"By lexicon source: {report['by_source']}")

    for ref in qa_refs:
        rows = report["qa_verses"].get(ref, [])
        print(f"\n### {ref} ({len(rows)} tokens)")
        print("| surface | lemma | consonantal_key | morph | short_gloss | source |")
        print("|---|---|---|---|---|---|")
        for r in rows:
            print(
                f"| {r['surface']} | {r['lemma']} | {r['consonantal_key']} | "
                f"{r['morph']} | {r['short_gloss']} | {r['source']} |"
            )

    print(f"\n### Top {len(report['top_unmapped'])} Unmapped Residuals")
    for item in report["top_unmapped"]:
        print(f"  {item['count']:4d}x  {item['consonantal_key']:16s}  e.g. {item['example']}")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
