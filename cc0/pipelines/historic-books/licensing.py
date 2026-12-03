"""Strict dual-jurisdiction Worldwide Public Domain licensing guard and contamination scanner.

Policy (enforced with zero exceptions):
  - US Public Domain: published <= 1930 (pub_year <= 1930)
  - EU/UK Public Domain (life+70 as of 2026): author/translator/editor death_year <= 1955,
    OR anonymous/collective translation published <= 1925 (70 years post-publication expired <= 1995),
    OR original-language text authored before 1900.
  - Scoped CC BY-SA 4.0 is permitted ONLY for Wikisource transcriptions of PD texts.
  - Zero NC (NonCommercial) and zero ND (NoDerivatives) licenses.
  - Explicit hard denylist of modern copyrighted editions, translations, and publishers.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

MAX_US_PUB_YEAR = 1930
MAX_EU_DEATH_YEAR = 1955
MAX_ANON_PUB_YEAR = 1925

# Canonical age slugs & half-open [start, end) ranges from packages/andcross-ages/src/ages.ts
CANONICAL_AGES: Dict[str, Tuple[int, Optional[int]]] = {
    "pre-nicaea": (33, 325),
    "post-nicaea": (325, 681),
    "dark-ages": (681, 1453),
    "reformation": (1453, 1730),
    "awakenings": (1730, 1867),
    "pentecostal": (1867, None),
}

# Alias preserved for Track 3B callers/tests
AGE_DATE_SPANS: Dict[str, Tuple[int, Optional[int]]] = CANONICAL_AGES

# Canonical Medieval Tradition / Stream slugs (US-06.10 dual-field stream_id + streams[])
CANONICAL_STREAMS = frozenset({
    "catholic",
    "eastern-orthodox",
    "oriental-orthodox",
    "reformed",
    "lutheran",
    "anglican",
    "anabaptist",
    "moravian",
    "baptist",
    "methodist",
    "pentecostal",
})

ALLOWED_LICENSES = frozenset({
    "pd",
    "pd-gutenberg",
    "pd-ccel-verified",
    "pd-archive",
    "pd-docsouth",
    "pd-tertullian",
    "pd-sacred-texts",
    "cc-by-sa-4.0-wikisource",
    "cc-by-sa-4.0-first1k",
})

CANONICAL_HERESY_FAMILIES = frozenset({
    "arianism",
    "monarchianism",
    "marcionism",
    "gnosticism",
    "montanism",
    "manichaeism",
    "donatism",
    "pelagianism",
    "nestorianism",
    "eutychianism",
    "socinianism",
})

VALID_AGE_IDS = frozenset({
    "pre-nicaea",
    "post-nicaea",
    "dark-ages",
    "reformation",
    "awakenings",
    "pentecostal",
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
    # 18th-20th century dual-jurisdiction copyright traps (Track 3B)
    ("deny/chambers-estate", r"\bMy\s+Utmost\s+for\s+His\s+Highest\b|\bBiddy\s+Chambers\b|\bOswald\s+Chambers\s+Publications\b", "Oswald Chambers posthumous estate compilations (Biddy Chambers d. 1966) are copyrighted"),
    ("deny/cs-lewis", r"\bC\.?\s*S\.?\s*Lewis\b", "C. S. Lewis (d. 1963) is copyrighted in EU/UK until 2034"),
    ("deny/bonhoeffer", r"\bDietrich\s+Bonhoeffer\b", "Dietrich Bonhoeffer (post-1930 works/translations) is copyrighted"),
    ("deny/watchman-nee", r"\bWatchman\s+Nee\b|\bNi\s+Tuosheng\b", "Watchman Nee (d. 1972) is copyrighted in EU/UK and US"),
    ("deny/kierkegaard-en", r"\bWalter\s+Lowrie\b|\bHoward\s+V\.?\s*Hong\b|\bEdna\s+H\.?\s*Hong\b|\bDavid\s+F\.?\s*Swenson\b|\bLee\s+M\.?\s*Hollander\b|\bAlexander\s+Dru\b", "Post-1930 / post-1955 Kierkegaard English translations are copyrighted"),
    ("deny/barth-bavinck-en", r"\bKarl\s+Barth\b|\bJohn\s+Bolt\b|\bJohn\s+Vriend\b|\bWilliam\s+Hendriksen\b|\bHenry\s+Zylstra\b|\bG\.?\s*W\.?\s*Bromiley\b", "Karl Barth (d. 1968) and modern Bavinck English translations are copyrighted"),
    ("deny/therese-taylor", r"\bT\.?\s*N\.?\s*Taylor\b|\bThomas\s+(?:N\.?|Nimmo)\s+Taylor\b|\bJohn\s+Beevers\b|\bRonald\s+Knox\b|\bJohn\s+Clarke\b|\bFran(?:ç|c)ois\s+de\s+Sainte[- ]Marie\b", "T. N. Taylor (d. 1963) & modern Thérèse translations/editions are copyrighted in EU/UK"),
    ("deny/way-of-pilgrim-french", r"\bR\.?\s*M\.?\s*French\b", "R. M. French (d. 1969) Way of a Pilgrim is copyrighted in EU/UK until 2040"),
    ("deny/schleiermacher-stewart", r"\bJames\s+S\.?\s*Stewart\b|\bMackintosh\s*(?:&|and)\s*Stewart\b", "Mackintosh & Stewart (d. 1990) Schleiermacher is copyrighted in EU/UK until 2061"),
    ("deny/yale-edwards", r"\bYale\s+University\s+Press\b.*\bEdwards\b|\bJonathan\s+Edwards\s+Center\b", "Yale University Press Works of Jonathan Edwards (1957+) is copyrighted"),
    ("deny/outler-wesley", r"\bAlbert\s+C\.?\s*Outler\b|\bBicentennial\s+Edition\b.*\bWesley\b", "Albert C. Outler (d. 1989) & Bicentennial Wesley are copyrighted"),
    ("deny/philokalia-en", r"\bKallistos\s+Ware\b|\bPhilip\s+Sherrard\b|\bKadloubovsky\b", "English Philokalia translations are copyrighted"),
    ("deny/forell-zinzendorf", r"\bGeorge\s+W\.?\s*Forell\b", "George W. Forell (d. 2011) Zinzendorf translation is copyrighted"),
    ("deny/iain-murray", r"\bIain\s+(?:H\.?\s*)?Murray\b|\bWhitaker\s+House\b|\bMoody\s+Classics\b", "Modernized evangelical editions (Iain Murray / Whitaker / Moody Classics) are copyrighted"),
    ("deny/craig-warfield", r"\bSamuel\s+G\.?\s*Craig\b", "Samuel G. Craig (1948, d. 1960) Warfield compilation is copyrighted"),
    ("deny/post1955-authors", r"\bLouis\s+Berkhof\b|\bMrs\.?\s*Charles\s+E\.?\s*Cowman\b|\bPaul\s+E\.?\s*Kretzmann\b", "Post-1955 authors (Berkhof d.1957, Cowman d.1960, Kretzmann d.1965) are EU/UK copyrighted"),
    # Medieval (9th-15th c.) red-line copyright & NC traps (Track 3C)
    ("deny/corpus-thomisticum", r"corpusthomisticum\.org|Corpus\s+Thomisticum|Fundaci[oó]n\s+Tom[aá]s\s+de\s+Aquino|Enrique\s+Alarc[oó]n", "Corpus Thomisticum modern digital Latin edition is copyrighted"),
    ("deny/aquinas-modern", r"aquinas\.cc|\bAquinas\s+Institute\b|\bBlackfriars\b.*\bSumma\b|\bThomas\s+Gilby\b|\bAnton\s+C\.?\s*Pegis\b", "Modern copyrighted Aquinas editions (Blackfriars/Pegis/aquinas.cc) are forbidden"),
    ("deny/salter-eu-trap", r"\bEmma\s+Gurney\s+Salter\b|\bE\.?\s*Gurney\s+Salter\b", "Emma Gurney Salter died 1967 (EU/UK copyrighted until 2038)"),
    ("deny/boas-bonaventure", r"\bGeorge\s+Boas\b|\bPhilotheus\s+Boehner\b|\bJos[eé]\s+de\s+Vinck\b|\bJames\s+O'?Mahony\b", "Modern Bonaventure translations (Boas 1953/Boehner/de Vinck) are copyrighted"),
    ("deny/schmitt-anselm", r"\bF\.?\s*S\.?\s*Schmitt\b|\bBenedicta\s+Ward\b|\bJasper\s+Hopkins\b|\bThomas\s+Williams\b.*\bHackett\b", "Modern Anselm critical/English editions (Schmitt d. 1972, Ward 1973, Hopkins) are copyrighted"),
    ("deny/cistercian-paulist", r"\bCistercian\s+Publications\b|\bClassics\s+of\s+Western\s+Spirituality\b|\bPaulist\s+Press\b|\bKillian\s+Walsh\b|\bIrene\s+Edmonds\b", "Cistercian Publications & Paulist Press modern translations are copyrighted"),
    ("deny/medieval-mystics-modern", r"\bSuzanne\s+Noffke\b|\bClifton\s+Wolters\b|\bColledge\s*(?:&|and)\s*Walsh\b|\bEdmund\s+Colledge\b|\bWalter\s+Shewring\b", "Modern Catherine/Julian/Cloud/William translations (Noffke/Wolters/Colledge/Shewring d. 1990) are copyrighted"),
    ("deny/hus-modern", r"\bS\.?\s*Harrison\s+Thomson\b|\bMatthew\s+Spinka\b", "Modern Hus critical/English editions (Thomson 1956, Spinka 1953/1972) are copyrighted"),
    ("deny/rpc-1953-revision", r"\bSherbowitz[-–]Wetzor\b", "Cross & Sherbowitz-Wetzor 1953 revision of Russian Primary Chronicle is copyrighted; use Cross 1930 1st ed."),
    ("deny/emerton-gregory7", r"\bEphraim\s+Emerton\b.*\b(?:1932|Gregory\s+VII)\b|\b(?:1932|Gregory\s+VII)\b.*\bEphraim\s+Emerton\b", "Emerton 1932 Gregory VII correspondence had renewed US copyright"),
    ("deny/tanner-councils", r"\bNorman\s+(?:P\.?\s*)?Tanner\b", "Norman Tanner (1990) Decrees of the Ecumenical Councils is copyrighted"),
    ("deny/palamas-modern", r"\bJohn\s+Meyendorff\b|\bNicholas\s+Gendle\b|\bRobert\s+E\.?\s*Sinkewicz\b|\bChrysostom\s+Press\b|\bChristopher\s+Stade\b", "Modern Palamas & Theophylact translations/editions are copyrighted"),
    ("deny/fordham-imsb", r"fordham\.edu/halsall|Internet\s+Medieval\s+Sourcebook|Paul\s+Halsall", "Fordham IMSB electronic editions carry non-commercial/educational restrictions"),
    ("deny/corpus-corporum-nc", r"mlat\.uzh\.ch|\bCorpus\s+Corporum\b", "Corpus Corporum direct downloads carry non-commercial restrictions"),
    ("deny/nc-nd-license", r"\bCC\s+BY-(?:NC|ND)\b|\bNonCommercial\b|\bNoDerivatives\b", "NC/ND licenses are strictly forbidden"),
    # Historical Heresies strict Worldwide-PD hard blocks (zero exceptions)
    ("deny/nag-hammadi-modern", r"\bNag\s+Hammadi\b|\bJames\s+M\.?\s*Robinson\b|\bMarvin\s+(?:W\.?\s*)?Meyer\b|\bBentley\s+Layton\b|\bThomas\s+O\.?\s*Lambdin\b|\bStephen\s+J\.?\s*Patterson\b", "Nag Hammadi (discovered 1945) & modern translations (Robinson/Meyer/Layton/Lambdin) are strictly forbidden"),
    ("deny/driver-hodgson-nestorius", r"\bDriver\s*(?:&|and)\s*Hodgson\b|\bG\.?\s*R\.?\s*Driver\b|\bLeonard\s+Hodgson\b|\bBazaar\s+of\s+Heracleides\b", "Driver (d. 1975) & Hodgson (d. 1969) Bazaar of Heracleides (1925) is EU/UK copyrighted"),
    ("deny/frank-williams-panarion", r"\bFrank\s+Williams\b.*\bPanarion\b|\bPanarion\b.*\bFrank\s+Williams\b|\bBrill\b.*\bPanarion\b", "Frank Williams Panarion translation (1987/1994) is copyrighted"),
    ("deny/br-rees-pelagius", r"\bB\.?\s*R\.?\s*Rees\b|\bLetters\s+of\s+Pelagius\s+and\s+His\s+Followers\b", "B. R. Rees Pelagius translation (1991) is copyrighted"),
    ("deny/heine-montanist", r"\bRonald\s+E\.?\s*Heine\b|\bMontanist\s+Oracles\s+and\s+Testimonia\b", "Ronald E. Heine Montanist Oracles (1989) is copyrighted"),
    ("deny/grant-gnosticism", r"\bRobert\s+M\.?\s*Grant\b.*\b(?:Gnosticism|Flora)\b|\bGnosticism:\s*A\s+Source\s+Book\b", "Robert M. Grant (d. 2014) Gnosticism Source Book (1961) is copyrighted"),
    ("deny/quispel-flora", r"\bGilles\s+Quispel\b|\bSources\s+Chr[eé]tiennes\s+24\b", "Gilles Quispel (d. 2006) Lettre à Flora (1949/1966) is copyrighted"),
    ("deny/macdermot-pistis", r"\bViolet\s+MacDermot\b|\bCarl\s+Schmidt\b.*\b1978\b", "MacDermot/Schmidt Pistis Sophia (1978) is copyrighted"),
    ("deny/gardner-lieu-mani", r"\bIain\s+Gardner\b|\bSamuel\s+N\.?\s*C\.?\s*Lieu\b|\bManichaean\s+Texts\s+from\s+the\s+Roman\s+Empire\b", "Gardner & Lieu Manichaean Texts (2004) is copyrighted"),
    ("deny/tilley-donatist", r"\bMaureen\s+(?:A\.?\s*)?Tilley\b|\bDonatist\s+Martyr\s+Stories\b", "Maureen Tilley Donatist Martyr Stories (1996) is copyrighted"),
    ("deny/vaggione-eunomius", r"\bRichard\s+(?:P\.?\s*|Paul\s+)?Vaggione\b|\bEunomius:\s*The\s+Extant\s+Works\b", "R. P. Vaggione Eunomius (1987) is copyrighted"),
    ("deny/steely-bierma-marcion", r"\bJohn\s+E\.?\s*Steely\b|\bLyle\s+D\.?\s*Bierma\b|\bMarcion:\s*The\s+Gospel\s+of\s+the\s+Alien\s+God\b", "Steely & Bierma English translation of Harnack Marcion (1990) is copyrighted"),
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
    ("leak/ccel-benziger-1947", r"Benziger\s+Bros\.?\s+edition,\s*1947|kindness\s+of\s+Sandra\s+K\.?\s+Perry"),
    ("leak/google-books-cover", r"This\s+is\s+a\s+digital\s+copy\s+of\s+a\s+book\s+that\s+was\s+preserved\s+for\s+generations"),
    ("leak/google-digitized", r"\bDigitized\s+by\s+Google\b"),
    ("leak/ia-digitized", r"Digitized\s+by\s+the\s+Internet\s+Archive\s+in\s+20\d\d"),
    ("leak/ages-software", r"AGES\s+Software"),
)

_COMPILED_FORBIDDEN = [(rid, re.compile(pat, re.I), reason) for rid, pat, reason in FORBIDDEN_EDITION_PATTERNS]
_COMPILED_LEAKS = [(rid, re.compile(pat, re.I)) for rid, pat in BOILERPLATE_LEAK_PATTERNS]


class LicensingError(ValueError):
    """Raised when a source or text violates dual-jurisdiction PD or hygiene rules."""


def validate_source_entry(
    entry: Dict[str, Any],
    *,
    require_explicit_pd_fields: bool = False,
    allowed_ages: Optional[Tuple[str, ...]] = None,
    allowed_centuries: Optional[Tuple[int, ...]] = None,
    require_streams: bool = False,
    enforce_canonical_streams: bool = False,
    require_author_death_year: bool = False,
) -> List[str]:
    """Validate one pinned source entry against dual-jurisdiction Worldwide PD & schema rules."""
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

    orig_pub_year = entry.get("orig_pub_year")
    if orig_pub_year is not None:
        if not isinstance(orig_pub_year, int) or isinstance(orig_pub_year, bool):
            errs.append(f"{sid}: orig_pub_year must be integer")
        elif orig_pub_year > MAX_US_PUB_YEAR:
            errs.append(f"{sid}: orig_pub_year {orig_pub_year} > {MAX_US_PUB_YEAR} (US PD cutoff)")
    elif require_explicit_pd_fields:
        errs.append(f"{sid}: missing required orig_pub_year")

    # Enforce <= 1955 EU/UK 70 p.m.a. cutoff across author, translator, editor, and aggregate death_year
    for dfield in ("death_year", "author_death_year", "translator_death_year", "editor_death_year"):
        val = entry.get(dfield)
        if val is not None:
            if not isinstance(val, int) or isinstance(val, bool):
                errs.append(f"{sid}: {dfield} must be integer or null")
            elif val > MAX_EU_DEATH_YEAR:
                errs.append(f"{sid}: {dfield} {val} > {MAX_EU_DEATH_YEAR} (EU/UK life+70 cutoff)")

    death_year = entry.get("death_year")
    author_death_year = entry.get("author_death_year")
    translator_death_year = entry.get("translator_death_year")
    is_original = bool(entry.get("is_original"))
    is_anon = bool(entry.get("anonymous_translator"))

    if require_explicit_pd_fields or require_author_death_year:
        if not isinstance(author_death_year, int) or isinstance(author_death_year, bool):
            errs.append(f"{sid}: missing required integer author_death_year")

    if require_explicit_pd_fields:
        if entry.get("translator") and translator_death_year is None:
            errs.append(f"{sid}: translator {entry['translator']!r} specified without translator_death_year")
        if not entry.get("stream_id") or not isinstance(entry.get("stream_id"), str):
            errs.append(f"{sid}: missing required stream_id")
        streams_val = entry.get("streams")
        if not isinstance(streams_val, list) or not streams_val or not all(isinstance(s, str) and s for s in streams_val):
            errs.append(f"{sid}: missing required non-empty streams list")

    if require_author_death_year and translator_death_year is None and not is_original and not (
        is_anon and isinstance(pub_year, int) and pub_year <= MAX_ANON_PUB_YEAR
    ):
        errs.append(
            f"{sid}: missing translator_death_year (must be <= {MAX_EU_DEATH_YEAR} for non-original translations)"
        )

    if death_year is None:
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

    # Validate chronological fields against canonical packages/andcross-ages/src/ages.ts spans
    age_id = entry.get("age_id")
    valid_ages = allowed_ages if allowed_ages is not None else tuple(CANONICAL_AGES.keys())
    if age_id not in CANONICAL_AGES or age_id not in valid_ages:
        errs.append(f"{sid}: invalid age_id {age_id!r} (expected one of {valid_ages})")

    century = entry.get("century")
    if not isinstance(century, int) or isinstance(century, bool) or not (1 <= century <= 21):
        errs.append(f"{sid}: invalid century {century!r}")
    elif allowed_centuries is not None and century not in allowed_centuries:
        errs.append(f"{sid}: century {century!r} not in allowed {allowed_centuries}")

    date_start = entry.get("date_start")
    date_end = entry.get("date_end")
    if not isinstance(date_start, int) or not isinstance(date_end, int):
        errs.append(f"{sid}: date_start and date_end must be integers")
    elif date_start > date_end or date_end > MAX_US_PUB_YEAR:
        errs.append(
            f"{sid}: invalid date range {date_start}-{date_end} "
            f"(must satisfy date_start <= date_end <= {MAX_US_PUB_YEAR})"
        )
    elif age_id in CANONICAL_AGES:
        lo, hi = CANONICAL_AGES[age_id]
        if date_start < lo or (hi is not None and date_start >= hi):
            errs.append(f"{sid}: date_start {date_start} outside canonical {age_id!r} range [{lo}, {hi})")

    track = entry.get("track")
    if track is not None and track != "anabaptist":
        errs.append(f"{sid}: unexpected track {track!r} (expected null or 'anabaptist')")

    stream_id = entry.get("stream_id")
    streams = entry.get("streams")
    if stream_id is not None:
        if not isinstance(stream_id, str) or not stream_id.strip():
            errs.append(f"{sid}: stream_id must be a non-empty string")
        elif enforce_canonical_streams and stream_id not in CANONICAL_STREAMS:
            errs.append(f"{sid}: unknown stream_id {stream_id!r}")
    elif require_streams:
        errs.append(f"{sid}: missing required stream_id")

    if streams is not None:
        if not isinstance(streams, list) or not streams or not all(isinstance(s, str) and s.strip() for s in streams):
            errs.append(f"{sid}: streams must be a non-empty list of strings")
        elif enforce_canonical_streams:
            bad = [s for s in streams if s not in CANONICAL_STREAMS]
            if bad:
                errs.append(f"{sid}: unknown stream slugs in streams: {bad}")
            if stream_id is not None and stream_id not in streams:
                errs.append(f"{sid}: stream_id {stream_id!r} must appear in streams {streams!r}")
    elif require_streams:
        errs.append(f"{sid}: missing required streams list")

    return errs


def validate_medieval_entry(entry: Dict[str, Any]) -> List[str]:
    """Strict Track 3C validator for 9th-15th century medieval works."""
    errs = validate_source_entry(
        entry,
        allowed_ages=("dark-ages", "reformation"),
        allowed_centuries=(9, 10, 11, 12, 13, 14, 15),
        require_streams=True,
        enforce_canonical_streams=True,
        require_author_death_year=True,
    )
    sid = str(entry.get("id", "<unknown>"))
    ds = entry.get("date_start")
    de = entry.get("date_end")
    if isinstance(ds, int) and isinstance(de, int):
        if not (801 <= ds <= de <= 1500):
            errs.append(f"{sid}: date range {ds}-{de} outside 9th-15th century window [801, 1500]")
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


def assert_clean_manifest(manifest: Dict[str, Any], *, require_explicit_pd_fields: bool = False) -> None:
    """Raise LicensingError if any source in a manifest violates licensing rules."""
    wave = str(manifest.get("wave", ""))
    is_medieval = wave.startswith("medieval-")
    all_errs: List[str] = []
    for entry in manifest.get("sources", []):
        if is_medieval:
            all_errs.extend(validate_medieval_entry(entry))
        else:
            all_errs.extend(validate_source_entry(entry, require_explicit_pd_fields=require_explicit_pd_fields))
    if all_errs:
        raise LicensingError("Manifest licensing violations:\n  " + "\n  ".join(all_errs))


_AGE_RANGES: Dict[str, Tuple[int, int]] = {
    "pre-nicaea": (33, 330),
    "post-nicaea": (310, 681),
    "dark-ages": (681, 1453),
    "reformation": (1453, 1730),
    "awakenings": (1730, 1867),
    "pentecostal": (1867, 2100),
}


def validate_heresy_source_entry(
    entry: Dict[str, Any],
    *,
    known_resources: Optional[frozenset[str]] = None,
) -> List[str]:
    """Validate one pinned historical-heresy source entry.

    Enforces ZERO-EXCEPTION Worldwide Public Domain (US pub_year <= 1930 AND EU/UK
    author/editor/translator death_year <= 1955), hard-block denylist (Nag Hammadi modern
    translations, Driver & Hodgson 1925, etc.), explicit `stream_id: "historical-heresy"`
    & `category: "historical-heresy"` badging, `heresy_family`, `condemned_by`, and
    non-empty `orthodox_refutations` cross-reference pointers.
    """
    errs: List[str] = []
    sid = str(entry.get("id", "<unknown>"))

    lic = entry.get("license")
    if lic not in ALLOWED_LICENSES:
        errs.append(f"{sid}: disallowed license {lic!r}")

    # Strict dual-jurisdiction Worldwide PD gate: BOTH pub_year <= 1930 AND death_year <= 1955
    pub_year = entry.get("pub_year")
    if not isinstance(pub_year, int) or isinstance(pub_year, bool):
        errs.append(f"{sid}: missing integer pub_year")
    elif pub_year > MAX_US_PUB_YEAR:
        errs.append(f"{sid}: pub_year {pub_year} > {MAX_US_PUB_YEAR} (US PD cutoff)")

    death_year = entry.get("death_year")
    if not isinstance(death_year, int) or isinstance(death_year, bool):
        errs.append(f"{sid}: missing integer translator/editor death_year (strict Worldwide PD requires <= {MAX_EU_DEATH_YEAR})")
    elif death_year > MAX_EU_DEATH_YEAR:
        errs.append(f"{sid}: death_year {death_year} > {MAX_EU_DEATH_YEAR} (EU/UK life+70 cutoff)")

    # If multiple translators/editors death years are recorded, verify every single one <= 1955
    contributor_deaths = entry.get("contributor_death_years")
    if contributor_deaths is not None:
        if not isinstance(contributor_deaths, dict) or not contributor_deaths:
            errs.append(f"{sid}: contributor_death_years must be a non-empty object mapping name -> death year")
        else:
            for name, dy in contributor_deaths.items():
                if not isinstance(dy, int) or isinstance(dy, bool):
                    errs.append(f"{sid}: contributor {name!r} death year must be integer")
                elif dy > MAX_EU_DEATH_YEAR:
                    errs.append(f"{sid}: contributor {name!r} death_year {dy} > {MAX_EU_DEATH_YEAR} (EU/UK life+70 cutoff)")

    author_death_year = entry.get("author_death_year")
    if author_death_year is not None:
        if not isinstance(author_death_year, int) or isinstance(author_death_year, bool):
            errs.append(f"{sid}: author_death_year must be integer")
        elif author_death_year > MAX_EU_DEATH_YEAR:
            errs.append(f"{sid}: author_death_year {author_death_year} > {MAX_EU_DEATH_YEAR}")

    # Forbidden-edition denylist scan across all provenance fields
    meta_blob = " | ".join(
        str(entry.get(k, ""))
        for k in ("title", "edition", "translator", "editor", "url", "author", "witness_source", "notes")
    )
    for rid, rx, reason in _COMPILED_FORBIDDEN:
        if rx.search(meta_blob):
            errs.append(f"{sid}: matched {rid} ({reason})")

    # Mandatory explicit badging
    if entry.get("stream_id") != "historical-heresy":
        errs.append(f"{sid}: stream_id must be 'historical-heresy', got {entry.get('stream_id')!r}")
    streams = entry.get("streams")
    if not isinstance(streams, list) or "historical-heresy" not in streams:
        errs.append(f"{sid}: streams must be a list containing 'historical-heresy', got {streams!r}")
    if entry.get("category") != "historical-heresy":
        errs.append(f"{sid}: category must be 'historical-heresy', got {entry.get('category')!r}")

    family = entry.get("heresy_family")
    if family not in CANONICAL_HERESY_FAMILIES:
        errs.append(f"{sid}: invalid heresy_family {family!r}")

    witness = entry.get("witness_source")
    if not isinstance(witness, str) or not witness.strip():
        errs.append(f"{sid}: missing witness_source provenance description")

    # Condemnation metadata
    condemned = entry.get("condemned_by")
    if not isinstance(condemned, list) or len(condemned) == 0:
        errs.append(f"{sid}: condemned_by must be a non-empty list")
    else:
        for idx, c in enumerate(condemned):
            if not isinstance(c, dict) or not c.get("authority") or not isinstance(c.get("year"), int):
                errs.append(f"{sid}: condemned_by[{idx}] requires 'authority' (str) and 'year' (int)")

    # Orthodox refutation cross-links to existing ANF/NPNF resources
    refutations = entry.get("orthodox_refutations")
    if not isinstance(refutations, list) or len(refutations) == 0:
        errs.append(f"{sid}: orthodox_refutations must be a non-empty list of ANF/NPNF cross-links")
    else:
        for idx, ref in enumerate(refutations):
            if not isinstance(ref, dict):
                errs.append(f"{sid}: orthodox_refutations[{idx}] must be an object")
                continue
            res_id = ref.get("resource")
            if not isinstance(res_id, str) or not res_id.startswith("fathers:"):
                errs.append(f"{sid}: orthodox_refutations[{idx}].resource must start with 'fathers:', got {res_id!r}")
            elif known_resources is not None and res_id not in known_resources:
                errs.append(f"{sid}: orthodox_refutations[{idx}].resource {res_id!r} not found in library ledger")
            for req_key in ("author", "title", "section", "relationship"):
                if not ref.get(req_key):
                    errs.append(f"{sid}: orthodox_refutations[{idx}] missing {req_key!r}")

    # Chronology & age_id validation
    age_id = entry.get("age_id")
    if age_id not in VALID_AGE_IDS:
        errs.append(f"{sid}: invalid age_id {age_id!r}")
    date_start = entry.get("date_start")
    date_end = entry.get("date_end")
    century = entry.get("century")
    if not isinstance(date_start, int) or not isinstance(date_end, int) or date_start > date_end:
        errs.append(f"{sid}: invalid date_start/date_end ({date_start!r}, {date_end!r})")
    elif age_id in _AGE_RANGES:
        lo, hi = _AGE_RANGES[age_id]
        if not (lo <= date_start <= hi):
            errs.append(f"{sid}: date_start {date_start} outside age_id={age_id!r} range [{lo}, {hi}]")
    if not isinstance(century, int) or not (1 <= century <= 20):
        errs.append(f"{sid}: invalid century {century!r}")

    return errs


def assert_clean_heresy_manifest(
    manifest: Dict[str, Any],
    *,
    known_resources: Optional[frozenset[str]] = None,
) -> None:
    """Raise LicensingError if any source in a historical-heresies manifest violates rules."""
    all_errs: List[str] = []
    for entry in manifest.get("sources", []):
        all_errs.extend(validate_heresy_source_entry(entry, known_resources=known_resources))
    if all_errs:
        raise LicensingError("Historical heresies manifest violations:\n  " + "\n  ".join(all_errs))
