"""Strict dual-jurisdiction Worldwide Public Domain licensing guard and contamination scanner.

Policy (enforced with zero exceptions):
  - US Public Domain: published <= 1930 (pub_year <= 1930)
  - EU/UK Public Domain (life+70 as of 2026): translator/editor death_year <= 1955,
    OR anonymous/collective translation published <= 1925 (70 years post-publication expired <= 1995),
    OR original-language text authored before 1900.
  - Scoped CC BY-SA 4.0 is permitted ONLY for Wikisource original-language transcriptions of PD texts.
  - Zero NC (NonCommercial) and zero ND (NoDerivatives) licenses.
  - Explicit hard denylist of modern copyrighted editions, translations, and publishers.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

MAX_US_PUB_YEAR = 1930
MAX_EU_DEATH_YEAR = 1955
MAX_ANON_PUB_YEAR = 1925

ALLOWED_LICENSES = frozenset({
    "pd",
    "pd-gutenberg",
    "pd-ccel-verified",
    "pd-archive",
    "cc-by-sa-4.0-wikisource",
})

# Explicit red-line denylist of copyrighted editions, translators, and publishers.
# Every tuple is (rule_id, regex_pattern, reason).
FORBIDDEN_EDITION_PATTERNS: Tuple[Tuple[str, str, str], ...] = (
    ("deny/battles-calvin", r"\bFord\s+Lewis\s+Battles\b|\bBattles\b.*\b1960\b", "Battles Calvin Institutes (1960) is copyrighted"),
    ("deny/luthers-works-ae", r"\bLuther'?s\s+Works\b.*\bAmerican\s+Edition\b|\bFortress\s+Press\b.*\bLuther\b", "Luther's Works American Edition (1955-86) is copyrighted"),
    ("deny/packer-bondage", r"\bJ\.?\s*I\.?\s*Packer\b|\bPacker\s*(?:&|and)\s*Johnston\b", "J. I. Packer (d. 2020) Bondage of the Will / Owen intro is copyrighted"),
    ("deny/banner-of-truth", r"\bBanner\s+of\s+Truth\b", "Banner of Truth paperbacks/modernizations are forbidden"),
    ("deny/herald-press", r"\bHerald\s+Press\b|\bClassics\s+of\s+the\s+Radical\s+Reformation\b|\bJohn\s+Howard\s+Yoder\b|\bJ\.?\s*C\.?\s*Wenger\b", "Herald Press Anabaptist translations are copyrighted"),
    ("deny/gameo", r"\bGAMEO\b|gameo\.org|Global\s+Anabaptist\s+Mennonite\s+Encyclopedia", "GAMEO institutional/NC terms are forbidden"),
    ("deny/krailsheimer-pascal", r"\bKrailsheimer\b|\bRoger\s+Ariew\b|\bHonor\s+Levi\b|\bLouis\s+Lafuma\b", "Modern Pascal translations & Lafuma (d. 1964) are copyrighted"),
    ("deny/ryan-desales", r"\bJohn\s+K\.?\s*Ryan\b|\bImage\s+Books\b.*\b1950\b|\bMichael\s+Day\b.*\b1956\b", "John K. Ryan (1950) / Michael Day Francis de Sales is copyrighted"),
    ("deny/stillman-fenelon", r"\bMildred\s+Whitney\s+Stillman\b", "Stillman Fénelon (1947) is copyrighted"),
    ("deny/tappert-spener", r"\bTheodore\s+G\.?\s*Tappert\b|\bKolb[-–]Wengert\b", "Tappert (1959/1964) & Kolb-Wengert Book of Concord / Spener are copyrighted"),
    ("deny/giger-turretin", r"\bGeorge\s+Musgrave\s+Giger\b|\bJames\s+T\.?\s*Dennison\b|\bP&R\s+Publishing\b", "Giger/Dennison Turretin (1992-97) is copyrighted"),
    ("deny/kavanaugh-rodriguez", r"\bKieran\s+Kavanaugh\b|\bOtilio\s+Rodriguez\b|\bICS\s+Publications\b", "Kavanaugh/Rodriguez Teresa & John of the Cross are copyrighted"),
    ("deny/allison-peers", r"\bE\.?\s*Allison\s+Peers\b|\bSilverio\s+de\s+Santa\s+Teresa\b", "E. Allison Peers (1946-53) Teresa & John of the Cross are US copyrighted"),
    ("deny/graebner-galatians", r"\bTheodore\s+Graebner\b|\bZondervan\b.*\b1939\b", "Theodore Graebner (1939) Luther on Galatians is US copyrighted"),
    ("deny/robert-smith-smallcat", r"\bRobert\s+E\.?\s*Smith\b.*\b1957\b|\bLuther'?s\s+Little\s+Instruction\s+Book\b", "Robert E. Smith Small Catechism is modern copyrighted"),
    ("deny/reeves-1689", r"\bStan\s+Reeves\b|\bFounders\s+Press\b.*\b2017\b", "Modernized 1689 Baptist Confession is copyrighted"),
    ("deny/nc-nd-license", r"\bCC\s+BY-(?:NC|ND)\b|\bNonCommercial\b|\bNoDerivatives\b", "NC/ND licenses are strictly forbidden"),
)

# Boilerplate markers that must NEVER leak into ingested passage text.
BOILERPLATE_LEAK_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("leak/gutenberg-start", r"\*\*\*\s*START\s+OF\s+(?:THE|THIS)\s+PROJECT\s+GUTENBERG"),
    ("leak/gutenberg-end", r"\*\*\*\s*END\s+OF\s+(?:THE|THIS)\s+PROJECT\s+GUTENBERG"),
    ("leak/gutenberg-license", r"Project\s+Gutenberg(?:\s+License|-tm\s+License|\s+Literary\s+Archive\s+Foundation)"),
    ("leak/gutenberg-transcriber", r"(?:^|\s)\[?\s*Transcriber'?s?\s+Note\s*[:\]]"),
    ("leak/gutenberg-produced-by", r"(?:^|\n)\s*Produced\s+by\s+[A-Z].{0,120}(?:Online\s+Distributed\s+Proofreading|pgdp\.net)"),
    ("leak/gutenberg-pg131-note", r"This\s+is\s+['\"]Part\s+1['\"]\s+of\s+the\s+work"),
    ("leak/ccel-logos", r"This\s+text\s+was\s+prepared\s+by\s+Logos\s+Research\s+Systems"),
    ("leak/google-books-cover", r"This\s+is\s+a\s+digital\s+copy\s+of\s+a\s+book\s+that\s+was\s+preserved\s+for\s+generations"),
    ("leak/ia-digitized", r"Digitized\s+by\s+the\s+Internet\s+Archive\s+in\s+20\d\d"),
    ("leak/ages-software", r"AGES\s+Software"),
)

_COMPILED_FORBIDDEN = [(rid, re.compile(pat, re.I), reason) for rid, pat, reason in FORBIDDEN_EDITION_PATTERNS]
_COMPILED_LEAKS = [(rid, re.compile(pat, re.I)) for rid, pat in BOILERPLATE_LEAK_PATTERNS]


class LicensingError(ValueError):
    """Raised when a source or text violates dual-jurisdiction PD or hygiene rules."""


def validate_source_entry(entry: Dict[str, Any]) -> List[str]:
    """Validate one pinned source entry from sources_reformation.json. Returns list of errors."""
    errs: List[str] = []
    sid = str(entry.get("id", "<unknown>"))

    lic = entry.get("license")
    if lic not in ALLOWED_LICENSES:
        errs.append(f"{sid}: disallowed license {lic!r}")

    pub_year = entry.get("pub_year")
    if not isinstance(pub_year, int) or isinstance(pub_year, bool):
        errs.append(f"{sid}: missing integer pub_year")
    elif pub_year > MAX_US_PUB_YEAR:
        errs.append(f"{sid}: pub_year {pub_year} > {MAX_US_PUB_YEAR} (US PD cutoff)")

    death_year = entry.get("death_year")
    is_original = bool(entry.get("is_original"))
    is_anon = bool(entry.get("anonymous_translator"))
    if death_year is not None:
        if not isinstance(death_year, int) or isinstance(death_year, bool):
            errs.append(f"{sid}: death_year must be integer or null")
        elif death_year > MAX_EU_DEATH_YEAR:
            errs.append(f"{sid}: death_year {death_year} > {MAX_EU_DEATH_YEAR} (EU/UK life+70 cutoff)")
    else:
        # Allowed only for anonymous/collective pre-1925 publications or pre-1900 originals
        if not is_original and not (is_anon and isinstance(pub_year, int) and pub_year <= MAX_ANON_PUB_YEAR):
            errs.append(
                f"{sid}: missing translator/editor death_year (must be <= {MAX_EU_DEATH_YEAR} "
                f"unless original text or verified anonymous translation published <= {MAX_ANON_PUB_YEAR})"
            )

    # Check provenance metadata strings against the forbidden-edition denylist
    meta_blob = " | ".join(
        str(entry.get(k, ""))
        for k in ("title", "edition", "translator", "editor", "url", "author")
    )
    for rid, rx, reason in _COMPILED_FORBIDDEN:
        if rx.search(meta_blob):
            errs.append(f"{sid}: matched {rid} ({reason})")

    # Validate chronological fields
    age_id = entry.get("age_id")
    if age_id != "reformation":
        errs.append(f"{sid}: expected age_id='reformation', got {age_id!r}")
    century = entry.get("century")
    if century not in (16, 17):
        errs.append(f"{sid}: expected century in (16, 17), got {century!r}")
    date_start = entry.get("date_start")
    date_end = entry.get("date_end")
    if not isinstance(date_start, int) or not isinstance(date_end, int):
        errs.append(f"{sid}: date_start and date_end must be integers")
    elif not (1453 <= date_start <= date_end <= 1730):
        errs.append(f"{sid}: date range {date_start}-{date_end} outside Reformation age [1453, 1730]")

    track = entry.get("track")
    if track is not None and track != "anabaptist":
        errs.append(f"{sid}: unexpected track {track!r} (expected null or 'anabaptist')")

    return errs


def scan_text_contamination(text: str, *, check_forbidden_editions: bool = True) -> List[Tuple[str, str]]:
    """Scan a passage or document text for boilerplate leakage or copyrighted-edition contamination."""
    hits: List[Tuple[str, str]] = []
    for rid, rx in _COMPILED_LEAKS:
        m = rx.search(text)
        if m:
            hits.append((rid, m.group(0)[:80]))
    if check_forbidden_editions:
        for rid, rx, reason in _COMPILED_FORBIDDEN:
            m = rx.search(text)
            if m:
                hits.append((rid, f"{m.group(0)[:60]} ({reason})"))
    return hits


def assert_clean_manifest(manifest: Dict[str, Any]) -> None:
    """Raise LicensingError if any source in a manifest violates licensing rules."""
    all_errs: List[str] = []
    for entry in manifest.get("sources", []):
        all_errs.extend(validate_source_entry(entry))
    if all_errs:
        raise LicensingError("Manifest licensing violations:\n  " + "\n  ".join(all_errs))
