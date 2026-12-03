#!/usr/bin/env python3
"""Wave 1A Builder: `app-pack:manuscripts` (`manuscripts.sqlite` + `.xz`).

Builds the strictly commercial-safe, ShareAlike-free manuscripts, textual variants,
folio index, and Canon Journey pack (`CC0-1.0` / `PD` / `CC-BY-4.0` ONLY).

Inputs (cached in `$ANDCROSS_CONTENT_DIR/sources/manuscripts/`):
  * SBLGNT (`LogosBible/SBLGNT`, CC-BY-4.0)
  * CNTR SR (`Center-for-New-Testament-Restoration/SR`, CC-BY-4.0)
  * CNTR KJTR (`Center-for-New-Testament-Restoration/KJTR`, CC-BY-4.0)
  * Robinson–Pierpont Byzantine Majority Text (`byztxt/byzantine-majority-text`, CC0-1.0)
  * Tischendorf 8th Edition (`morphgnt/tischendorf-data`, PD)
  * STEPBible TAHOT (`STEPBible/STEPBible-Data`, CC-BY-4.0)
  * Live-verified Chester Beatty Goobi IIIF manifest index (`cbl_manifests.json`, CC-BY-4.0)
  * Curated in-house datasets (`cc0/pipelines/manuscripts/data/curated_nt_variants.jsonl` &
    `canon_journey.jsonl`, CC0-1.0)

STRICT LEGAL ISOLATION:
  * NEVER reads `cntr-transcriptions` (`CC-BY-SA-4.0`).
  * NEVER embeds Tier B institutional NC/ARR IIIF URLs (`iiif_manifest_url = NULL`).
  * NEVER includes Henry Arthur Sanders's 1912 Codex W facsimile (`facsimileofwashi01sand`,
    EU/UK copyright hold until 2027-01-01).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import difflib
import hashlib
import json
import lzma
import pathlib
import re
import sqlite3
import sys
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from common import (
    ALLOWED_MANUSCRIPTS_LICENSES,
    BYZ_TISCH_BOOK_TO_OSIS,
    DATA_DIR,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_SOURCES_DIR,
    NT_OSIS,
    STEP_OSIS,
    USER_AGENT,
    assert_manuscripts_pack_license,
    assert_no_blocked_source,
    assert_safe_tier_a_iiif,
    bbcccvvv_to_osis,
    canon_index,
    load_pack_schema,
    normalize_greek_word,
    ortho_canonical_tokens,
    transliterate_greek,
)

SCHEMA_VERSION = 1

# =============================================================================
# Primary Source Provenance Table (ZERO CC-BY-SA / ZERO NC / ZERO ND)
# =============================================================================

SOURCES: List[Dict[str, Any]] = [
    {
        "id": "andcross-tc-curated",
        "title": "andcross Curated NT Textual Variants & Canon Journey",
        "edition": "Wave 1 (2026)",
        "url": "https://andcross.studio/",
        "license": "CC0-1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "license_statement": "Original educational textual-criticism notes, witness summaries, and canon-journey metadata authored for andcross, dedicated to the public domain under CC0 1.0.",
        "credit": "andcross (CC0 1.0)",
    },
    {
        "id": "andcross-nt5-matrix",
        "title": "andcross 5-Family Greek NT Automated Textual Variant Matrix",
        "edition": "SR / SBLGNT / Tischendorf 8th / RP2018-2023 / KJTR",
        "url": "https://andcross.studio/",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_statement": "Computed across SBLGNT (CC BY 4.0), CNTR Statistical Restoration SR (CC BY 4.0), CNTR KJTR (CC BY 4.0), Robinson–Pierpont Byzantine Majority Text (CC0-1.0), and Tischendorf 8th Edition (Public Domain).",
        "credit": "SBLGNT (Michael W. Holmes, CC BY 4.0); CNTR SR & KJTR (Alan Bunning, CC BY 4.0); Robinson–Pierpont (CC0); Tischendorf 8th (PD).",
    },
    {
        "id": "sblgnt",
        "title": "The Greek New Testament: SBL Edition (SBLGNT)",
        "edition": "Michael W. Holmes (2010)",
        "url": "https://github.com/LogosBible/SBLGNT",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_statement": "Copyright 2010 by the Society of Biblical Literature and Logos Bible Software; licensed under CC BY 4.0.",
        "credit": "SBLGNT, ed. Michael W. Holmes (SBL & Logos Bible Software, CC BY 4.0)",
    },
    {
        "id": "cntr-sr",
        "title": "CNTR Statistical Restoration Greek New Testament (SR)",
        "edition": "Alan Bunning (Center for New Testament Restoration)",
        "url": "https://github.com/Center-for-New-Testament-Restoration/SR",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_statement": "Statistical Restoration Greek New Testament by Alan Bunning (Center for New Testament Restoration), licensed under CC BY 4.0.",
        "credit": "Center for New Testament Restoration — SR (Alan Bunning, CC BY 4.0)",
    },
    {
        "id": "cntr-kjtr",
        "title": "CNTR King James Textus Receptus Greek New Testament (KJTR)",
        "edition": "Alan Bunning (Center for New Testament Restoration)",
        "url": "https://github.com/Center-for-New-Testament-Restoration/KJTR",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_statement": "KJTR Greek New Testament reconstruction by Alan Bunning (Center for New Testament Restoration), licensed under CC BY 4.0.",
        "credit": "Center for New Testament Restoration — KJTR (Alan Bunning, CC BY 4.0)",
    },
    {
        "id": "rp-byz",
        "title": "Robinson–Pierpont Byzantine Majority Textform",
        "edition": "RP2018–2023",
        "url": "https://github.com/byztxt/byzantine-majority-text",
        "license": "CC0-1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "license_statement": "The New Testament in the Original Greek: Byzantine Textform, Maurice A. Robinson & William G. Pierpont; released into the Public Domain / CC0 1.0.",
        "credit": "Maurice A. Robinson & William G. Pierpont (Public Domain / CC0 1.0)",
    },
    {
        "id": "tischendorf-8th",
        "title": "Tischendorf Novum Testamentum Graece (Editio Octava Critica Maior)",
        "edition": "1869–1872 (morphgnt/tischendorf-data v2.8)",
        "url": "https://github.com/morphgnt/tischendorf-data",
        "license": "PD",
        "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
        "license_statement": "Constantin von Tischendorf (d. 1874), 8th edition text (Public Domain); digitized by G. Clint Yale and Ulrik Sandborg-Petersen (Public Domain).",
        "credit": "Constantin von Tischendorf, 8th ed. (1869–1872, Public Domain)",
    },
    {
        "id": "stepbible-tahot",
        "title": "STEPBible Translators Amalgamated Hebrew OT (TAHOT)",
        "edition": "STEPBible-Data@5de0a47f",
        "url": "https://github.com/STEPBible/STEPBible-Data",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_statement": "TAHOT Hebrew OT text and apparatus tags by Tyndale House Cambridge and STEPBible.org, licensed under CC BY 4.0.",
        "credit": "Tyndale House Cambridge & STEPBible.org (CC BY 4.0)",
    },
    {
        "id": "cbl-iiif",
        "title": "Chester Beatty Biblical Papyri Digital Collections (IIIF)",
        "edition": "BP I (P45), BP II (P46), BP III (P47)",
        "url": "https://viewer.cbl.ie/",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "license_statement": "Chester Beatty, Dublin open-access manuscript photography via IIIF Presentation & Image API, CC BY 4.0.",
        "credit": "Chester Beatty, Dublin (CC BY 4.0)",
    },
    {
        "id": "smithsonian-freer",
        "title": "Smithsonian National Museum of Asian Art Open Access (Freer Gospels F1906.274)",
        "edition": "F1906.274 (Codex Washingtonianus W / 032)",
        "url": "https://asia.si.edu/explore-art-culture/collections/search/edanmdm:fsg_F1906.274/",
        "license": "CC0-1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "license_statement": "Smithsonian Open Access metadata and photography for F1906.274 (Freer Gallery of Art), CC0 1.0.",
        "credit": "Freer Gallery of Art, Smithsonian Institution (CC0 1.0)",
    },
    {
        "id": "ia-pd-facsimiles",
        "title": "Pre-1927 Public-Domain Manuscript Photographic Facsimiles (Internet Archive IIIF)",
        "edition": "Lake 1911/1922 (Sinaiticus), BM 1909 (Alexandrinus), Cambridge 1899 (Bezae), Mosul 1891 & BFBS 1905 (Syriac)",
        "url": "https://iiif.archive.org/",
        "license": "PD",
        "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
        "license_statement": "Verified worldwide public-domain photographic facsimiles (1891–1922) served via Internet Archive IIIF.",
        "credit": "Internet Archive Public-Domain Facsimile Scans (Public Domain)",
    },
]

# =============================================================================
# Manuscripts Catalog (Tier A IIIF + Tier B Link-Only + Canon Journey Witnesses)
# =============================================================================

LAKE_NT_IIIF = "https://iiif.archive.org/iiif/per_the-ancient-biblical-manuscripts_codex-sinaiticus-new-te_helen-and-kirsopp-lake/manifest.json"
LAKE_OT_IIIF = "https://iiif.archive.org/iiif/per_the-ancient-biblical-manuscripts_codex-sinaiticus-the-ol_helen-and-kirsopp-lake/manifest.json"
BM_A_NT_IIIF = "https://iiif.archive.org/iiif/codexalexandrinu01unse/manifest.json"
CAM_D_V1_IIIF = "https://iiif.archive.org/iiif/codexbezaecantab01univ/manifest.json"
CAM_D_V2_IIIF = "https://iiif.archive.org/iiif/codexbezaecantab02univ/manifest.json"
MOSUL_NT_IIIF = "https://iiif.archive.org/iiif/bibliasacrajuxta03unse/manifest.json"
BFBS_NT_IIIF = "https://iiif.archive.org/iiif/newtestamentinsy00lond/manifest.json"


def _ms(
    mid: str, siglum: str, catalog_id: str, name: str, lang: str, script: str,
    dmin: int, dmax: int, clabel: str, family: str, prov: str, repo: str,
    iiif_url: Optional[str], iiif_lic: Optional[str], ext_url: Optional[str],
    trans_src: Optional[str], summary: str,
) -> Dict[str, Any]:
    return {
        "id": mid, "siglum": siglum, "ga_or_catalog_id": catalog_id, "name": name,
        "language": lang, "script": script, "date_min": dmin, "date_max": dmax,
        "century_label": clabel, "text_family": family, "provenance": prov,
        "repository": repo, "iiif_manifest_url": iiif_url, "iiif_license": iiif_lic,
        "external_viewer_url": ext_url, "transcription_source": trans_src, "summary": summary,
    }


MANUSCRIPTS_CATALOG: List[Dict[str, Any]] = [
    # --- TIER A: COMMERCIAL-SAFE IN-APP IIIF CROWN JEWELS ---
    _ms("P45", "𝔓45", "CBL BP I", "Papyrus 45 (Chester Beatty I — Gospels & Acts)", "grc", "Greek Papyrus",
        200, 250, "Early 3rd c.", "Early-Papyrus", "Egypt (Fayum / Aphroditopolis)", "Chester Beatty, Dublin",
        "https://viewer.cbl.ie/viewer/api/v1/records/BP_I_f_24/manifest/", "CC-BY-4.0",
        "https://viewer.cbl.ie/viewer/search/-/BP_I/", "app-pack:cntr-witnesses",
        "Earliest surviving codex uniting all four Gospels and Acts (30 extant leaves; 16 live Chester Beatty IIIF folio manifests covering Matthew, Mark, Luke, John, and Acts)."),
    _ms("P46", "𝔓46", "CBL BP II / P.Mich.inv. 6238", "Papyrus 46 (Chester Beatty II — Pauline Epistles)", "grc", "Greek Papyrus",
        175, 225, "c. AD 200", "Early-Papyrus", "Egypt (Fayum)", "Chester Beatty, Dublin & Univ. of Michigan",
        "https://viewer.cbl.ie/viewer/api/v1/records/BP_II_f_57/manifest/", "CC-BY-4.0",
        "https://viewer.cbl.ie/viewer/search/-/BP_II/", "app-pack:cntr-witnesses",
        "Oldest substantial manuscript of Paul's letters (86 surviving leaves across Dublin and Michigan), placing Hebrews immediately after Romans and omitting 'in Ephesus' at Eph 1:1."),
    _ms("P47", "𝔓47", "CBL BP III", "Papyrus 47 (Chester Beatty III — Revelation)", "grc", "Greek Papyrus",
        250, 300, "Late 3rd c.", "Early-Papyrus", "Egypt (Fayum)", "Chester Beatty, Dublin",
        "https://viewer.cbl.ie/viewer/api/v1/records/BP_III_f_8/manifest/", "CC-BY-4.0",
        "https://viewer.cbl.ie/viewer/search/-/BP_III/", "app-pack:cntr-witnesses",
        "Earliest extensive manuscript of Revelation (10 consecutive leaves covering Rev 9:10–17:2, including Rev 13:18 '666'), all 10 indexed with full-color CC BY 4.0 IIIF manifests."),
    _ms("ga-032", "W", "F1906.274", "Codex Washingtonianus (Freer Gospels, 032)", "grc", "Greek Uncial",
        375, 450, "Late 4th–Early 5th c.", "Western", "Egypt (White Monastery / Akhmim)", "Freer Gallery of Art, Smithsonian Institution",
        None, "CC0-1.0",
        "https://asia.si.edu/explore-art-culture/collections/search/edanmdm:fsg_F1906.274/", "app-pack:cntr-witnesses",
        "Complete Four Gospels in Western order (Mt, Jn, Lk, Mk), famous for preserving the unique Freer Logion after Mark 16:14. Cataloged under Smithsonian Open Access CC0-1.0 (F1906.274); 1912 Sanders facsimile intentionally held until 2027-01-01."),
    _ms("ga-01", "א", "01", "Codex Sinaiticus (Aleph / 01)", "grc", "Greek Uncial",
        330, 360, "Mid-4th c.", "Alexandrian", "Caesarea / Alexandria? (St. Catherine's, Sinai)", "British Library / Leipzig UB / NLR / St. Catherine's",
        LAKE_NT_IIIF, "PD",
        "https://archive.org/details/per_the-ancient-biblical-manuscripts_codex-sinaiticus-new-te_helen-and-kirsopp-lake", "app-pack:cntr-witnesses",
        "Oldest complete New Testament codex (plus substantial Greek OT, Epistle of Barnabas, and Shepherd of Hermas). Served in-app via Helen & Kirsopp Lake's verified public-domain 1911/1922 Oxford photographic facsimiles (337 NT + 527 OT plates)."),
    _ms("ga-02", "A", "02", "Codex Alexandrinus (02)", "grc", "Greek Uncial",
        400, 440, "5th c.", "Alexandrian", "Alexandria, Egypt (Constantinople -> London)", "British Library, London",
        BM_A_NT_IIIF, "PD",
        "https://archive.org/details/codexalexandrinu01unse", "app-pack:cntr-witnesses",
        "Great 5th-century Bible codex (OT + NT + 1–2 Clement); premier textual witness to Revelation and early Byzantine Gospels. Served via British Museum's 1909 public-domain photographic facsimile (304 NT plates)."),
    _ms("ga-05", "D", "05 / Bezae", "Codex Bezae Cantabrigiensis (05 / d)", "grc", "Greek Uncial",
        400, 450, "5th c.", "Western", "Beirut / Southern Gaul (Lyons -> Cambridge)", "Cambridge University Library (Nn.2.41)",
        CAM_D_V1_IIIF, "PD",
        "https://cudl.lib.cam.ac.uk/view/MS-NN-00002-00041/1", "app-pack:cntr-witnesses",
        "Premier bilingual Greek-Latin uncial of the Gospels and Acts, famous for its ~8.5% longer Western text of Acts and first Greek attestation of John 7:53–8:11. Served via Cambridge's 1899 public-domain photogravure facsimile (888 plates across 2 vols); color viewer linked externally."),
    _ms("syr-mosul1891", "syrᵖ", "Mosul 1887–91", "Syriac Peshitta (Dominican Press Mosul Edition)", "syc", "East Syriac",
        400, 450, "5th c. (1891 print)", "Peshitta", "Edessa / Mesopotamia (Mosul Dominican Press)", "Internet Archive (Public Domain)",
        MOSUL_NT_IIIF, "PD",
        "https://archive.org/details/bibliasacrajuxta03unse", "pd-mosul-1891",
        "Classic vocalized East Syriac Peshitta New Testament (444 IIIF page scans), representing the 5th-century standard Syriac Bible of Eastern Christianity."),
    _ms("syr-bfbs1905", "syrᵖ (BFBS)", "BFBS 1905", "Syriac Peshitta NT (Gwilliam–Pusey Critical Edition)", "syc", "Estrangela",
        400, 450, "5th c. (1905 print)", "Peshitta", "Oxford / London (British & Foreign Bible Society)", "Internet Archive (Public Domain)",
        BFBS_NT_IIIF, "PD",
        "https://archive.org/details/newtestamentinsy00lond", "pd-bfbs-1905",
        "Pusey & Gwilliam critical Estrangela Peshitta New Testament (372 IIIF page scans) collated from 40+ ancient Syriac manuscripts."),

    # --- TIER B: INSTITUTIONAL LINK-ONLY (STRICTLY iiif_manifest_url = NULL!) ---
    _ms("ga-03", "B", "Vat.gr.1209", "Codex Vaticanus (03)", "grc", "Greek Uncial",
        300, 350, "Early 4th c.", "Alexandrian", "Alexandria / Caesarea", "Biblioteca Apostolica Vaticana",
        None, None, "https://digi.vatlib.it/view/MSS_Vat.gr.1209", "app-pack:cntr-witnesses",
        "Oldest nearly complete Greek Bible (OT + NT through Heb 9:14) and cornerstone of Alexandrian textual criticism. Full NT transcription available in-app via CNTR; inspect color folios directly at the Vatican Library."),
    _ms("P75", "𝔓75", "Pap.Hanna.1 (Bodmer XIV–XV)", "Papyrus 75 (Hanna Papyrus 1 — Luke & John)", "grc", "Greek Papyrus",
        175, 225, "Late 2nd–Early 3rd c.", "Early-Papyrus", "Egypt (Dishna Papers)", "Biblioteca Apostolica Vaticana",
        None, None, "https://digi.vatlib.it/view/MSS_Pap.Hanna.1(Mater.Verbi)/0001", "app-pack:cntr-witnesses",
        "Remarkably accurate early codex of Luke 3–24 and John 1–15 showing extraordinarily close agreement with 4th-c. Codex Vaticanus (B). Full transcription in-app via CNTR; inspect folios at the Vatican Library."),
    _ms("P52", "𝔓52", "P.Ryl.Gr. 457", "Papyrus 52 (Rylands Library Papyrus — John 18)", "grc", "Greek Papyrus",
        125, 150, "2nd c. (c. AD 125–150)", "Early-Papyrus", "Egypt (Oxyrhynchus / Fayum)", "John Rylands Library, Univ. of Manchester",
        None, None, "https://www.digitalcollections.manchester.ac.uk/view/PY-GREEK-00457", "app-pack:cntr-witnesses",
        "Oldest surviving fragment of any New Testament writing (credit-card-sized recto/verso preserving John 18:31–33, 37–38). Transcription in-app via CNTR; view color photography at Manchester."),
    _ms("P66", "𝔓66", "P.Bodmer II", "Papyrus 66 (Bodmer II — Gospel of John)", "grc", "Greek Papyrus",
        175, 225, "c. AD 200", "Early-Papyrus", "Egypt (Dishna Papers)", "Fondation Martin Bodmer, Cologny",
        None, None, "https://bodmerlab.unige.ch/constellations/papyri/barcode/1072205366", "app-pack:cntr-witnesses",
        "Nearly complete early papyrus codex of the Gospel of John (omitting John 7:53–8:11 and reading 'only begotten God' at 1:18), rich in contemporary scribal corrections. Full transcription via CNTR; inspect color folios at Bodmer Lab."),
    _ms("vulg-amiat", "A (Vulg)", "Amiat. 1", "Codex Amiatinus (Oldest Complete Latin Vulgate)", "lat", "Latin Uncial",
        692, 716, "c. AD 700", "Vulgate", "Wearmouth–Jarrow, Northumbria (England)", "Biblioteca Medicea Laurenziana, Florence",
        None, None, "https://www.bmlonline.it/en/codex-amiatinus/", None,
        "Monumental 1,029-leaf pandect copied in Bede's monastery in Northumbria and gifted to Rome; the finest surviving witness to Jerome's Latin Vulgate (and notably lacking the Comma Johanneum at 1 John 5:7!)."),
    _ms("1QIsaa", "1QIsaᵃ", "1QIsaᵃ", "Great Isaiah Scroll (Qumran Cave 1)", "hbo", "Square Hebrew",
        -150, -100, "c. 125 BC", "Qumran-Independent", "Qumran Cave 1, Judean Desert", "Shrine of the Book, Israel Museum, Jerusalem",
        None, None, "https://dss.collections.imj.org.il/isaiah", None,
        "Complete 24-foot leather scroll preserving all 66 chapters of Isaiah a full millennium earlier than the Aleppo and Leningrad codices. Inspect interactive zoom at the Israel Museum."),

    # --- ADDITIONAL KEY HISTORICAL WITNESSES (REFERENCED BY VARIANTS & CANON JOURNEY) ---
    _ms("ga-04", "C", "04 / Grec 9", "Codex Ephraemi Rescriptus (04)", "grc", "Greek Uncial",
        400, 450, "5th c.", "Alexandrian", "Egypt / Syria", "Bibliothèque nationale de France, Paris",
        None, None, "https://gallica.bnf.fr/ark:/12148/btv1b8470433r", "app-pack:cntr-witnesses",
        "5th-century palimpsest whose biblical text was erased in the 12th century to copy sermons of Ephrem the Syrian; famously reads '616' at Rev 13:18 and survives across nearly every NT book."),
    _ms("P72", "𝔓72", "P.Bodmer VII–VIII", "Papyrus 72 (Bodmer VII–VIII — 1–2 Peter & Jude)", "grc", "Greek Papyrus",
        250, 325, "3rd–4th c.", "Early-Papyrus", "Egypt (Dishna Papers)", "Biblioteca Apostolica Vaticana",
        None, None, "https://digi.vatlib.it/view/MSS_Pap.Bodmer.VIII", "app-pack:cntr-witnesses",
        "Oldest complete witness to 1 Peter, 2 Peter, and Jude, bound in a miscellaneous personal anthology alongside the Nativity of Mary and Melito's Paschal Homily."),
    _ms("P98", "𝔓98", "P.IFAO inv. 237b", "Papyrus 98 (Revelation 1)", "grc", "Greek Papyrus",
        150, 200, "Late 2nd c.", "Early-Papyrus", "Egypt", "Institut Français d'Archéologie Orientale, Cairo",
        None, None, None, "app-pack:cntr-witnesses",
        "Earliest surviving papyrus fragment of the Book of Revelation (Rev 1:13–2:1), written on the verso of a reused 2nd-century documentary roll."),
    _ms("P104", "𝔓104", "P.Oxy. 4404", "Papyrus 104 (Oxyrhynchus — Matthew 21)", "grc", "Greek Papyrus",
        150, 200, "Late 2nd c.", "Early-Papyrus", "Oxyrhynchus, Egypt", "Sackler Library, Oxford",
        None, None, None, "app-pack:cntr-witnesses",
        "One of the earliest surviving fragments of the Gospel of Matthew (Matt 21:34–37, 43, 45), notably omitting the Western non-interpolation of Matt 21:44."),
    _ms("P115", "𝔓115", "P.Oxy. 4499", "Papyrus 115 (Oxyrhynchus — Revelation)", "grc", "Greek Papyrus",
        250, 325, "Late 3rd–Early 4th c.", "Early-Papyrus", "Oxyrhynchus, Egypt", "Ashmolean Museum, Oxford",
        None, None, None, "app-pack:cntr-witnesses",
        "Substantial 3rd/4th-century papyrus of Revelation closely aligned with Codices Alexandrinus (A) and Ephraemi (C), famously preserving the number '616' (χις) at Rev 13:18!"),
    _ms("P30", "𝔓30", "P.Oxy. 1598", "Papyrus 30 (1–2 Thessalonians)", "grc", "Greek Papyrus",
        200, 250, "3rd c.", "Early-Papyrus", "Oxyrhynchus, Egypt", "Ghent University Library",
        None, None, None, "app-pack:cntr-witnesses",
        "Earliest surviving fragment of 2 Thessalonians (1 Thess 4–5; 2 Thess 1:1–2), demonstrating early circulation of Paul's Thessalonian correspondence."),
    _ms("P32", "𝔓32", "P.Ryl.Gr. 5", "Papyrus 32 (Rylands — Titus)", "grc", "Greek Papyrus",
        175, 225, "c. AD 200", "Early-Papyrus", "Oxyrhynchus, Egypt", "John Rylands Library, Univ. of Manchester",
        None, None, None, "app-pack:cntr-witnesses",
        "Earliest surviving manuscript witness to the Pastoral Epistles (Titus 1:11–15; 2:3–8), dating around AD 200."),
    _ms("P87", "𝔓87", "P.Köln IV 170", "Papyrus 87 (Cologne — Philemon)", "grc", "Greek Papyrus",
        200, 250, "Early 3rd c.", "Early-Papyrus", "Egypt", "University of Cologne",
        None, None, None, "app-pack:cntr-witnesses",
        "Oldest surviving manuscript of Paul's letter to Philemon (vv. 13–15, 24–25)."),
    _ms("P23", "𝔓23", "P.Oxy. 1229", "Papyrus 23 (Oxyrhynchus — James 1)", "grc", "Greek Papyrus",
        200, 225, "Early 3rd c.", "Early-Papyrus", "Oxyrhynchus, Egypt", "University of Illinois, Urbana",
        None, None, None, "app-pack:cntr-witnesses",
        "Earliest surviving witness to the Epistle of James (Jas 1:10–12, 15–18)."),
    _ms("P9", "𝔓9", "P.Oxy. 402", "Papyrus 9 (Oxyrhynchus — 1 John 4)", "grc", "Greek Papyrus",
        225, 275, "3rd c.", "Early-Papyrus", "Oxyrhynchus, Egypt", "Houghton Library, Harvard University",
        None, None, None, "app-pack:cntr-witnesses",
        "Earliest surviving witness to 1 John (1 John 4:11–12, 14–17)."),
    _ms("syr-s", "syrˢ", "Sin. Syr. 30", "Sinaitic Syriac Palimpsest (Old Syriac Gospels)", "syc", "Estrangela",
        350, 425, "Late 4th c.", "Old-Syriac", "Syria / St. Catherine's, Sinai", "St. Catherine's Monastery, Sinai",
        None, None, None, None,
        "Earliest surviving Syriac witness to the Four Gospels (discovered by Agnes Smith Lewis in 1892), famously ending Mark at 16:8 and omitting John 7:53–8:11."),
    _ms("vl-k", "VL k", "Codex Bobiensis (G.VII.15)", "Codex Bobiensis (Old Latin African Gospels)", "lat", "Latin Uncial",
        375, 425, "4th–5th c.", "Old-Latin", "North Africa (Carthage -> Bobbio -> Turin)", "Biblioteca Nazionale Universitaria, Turin",
        None, None, None, None,
        "Most important witness to the early African Old Latin Gospel text (Mark 8–16; Matt 1–15), uniquely preserving the Shorter Ending of Mark alone after 16:8."),
    _ms("vl-a", "VL a", "Codex Vercellensis", "Codex Vercellensis (Old Latin European Gospels)", "lat", "Latin Uncial",
        350, 380, "4th c.", "Old-Latin", "Northern Italy (Vercelli)", "Cathedral Treasury, Vercelli",
        None, None, None, None,
        "Oldest surviving Old Latin Gospel codex (traditionally ascribed to Bishop Eusebius of Vercelli, d. 371), representing the pre-Vulgate European Latin text."),
    _ms("aleppo", "A (MT)", "Aleppo Codex", "Aleppo Codex (Keter Aram Tzova)", "hbo", "Square Hebrew",
        920, 935, "c. AD 930", "Masoretic", "Tiberias, Israel (vocalized by Aaron ben Asher)", "Shrine of the Book, Israel Museum, Jerusalem",
        None, None, "https://www.aleppocodex.org/", None,
        "Most authoritative Tiberian Masoretic Hebrew Bible manuscript (proofread by Aaron ben Asher and endorsed by Maimonides); about two-thirds survives today (most of the Torah was lost in 1947)."),
    _ms("leningrad", "L (MT)", "Firkovich B 19 A", "Leningrad Codex (Codex Leningradensis)", "hbo", "Square Hebrew",
        1008, 1009, "AD 1008", "Masoretic", "Cairo, Egypt (copied from Aaron ben Asher's tradition)", "National Library of Russia, St. Petersburg",
        None, None, None, "stepbible-tahot",
        "Oldest complete manuscript of the Hebrew Bible in the world (dated AD 1008), forming the base text of Biblia Hebraica (BHK, BHS, BHQ) and STEPBible TAHOT."),
    _ms("cairensis", "C (MT)", "Codex Cairensis", "Codex Cairensis (Cairo Codex of the Prophets)", "hbo", "Square Hebrew",
        895, 896, "AD 895", "Masoretic", "Tiberias, Israel (Moses ben Asher)", "Karaite Synagogue, Cairo",
        None, None, None, None,
        "Oldest dated Masoretic codex of the Former and Latter Prophets (AD 895), copied and vocalized by Moses ben Asher."),
    # Qumran & Second Temple OT witnesses referenced in canon_journey
    _ms("4QGen-Exoda", "4QGen-Exodᵃ", "4Q1", "4QGen-Exodᵃ (Qumran Genesis–Exodus Scroll)", "hbo", "Square Hebrew", -125, -75, "2nd–1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Early Qumran scroll preserving passages of Genesis and Exodus in proto-Masoretic Hebrew."),
    _ms("4QExod-Levf", "4QExod-Levᶠ", "4Q17", "4QExod-Levᶠ (Oldest Qumran Pentateuch Scroll)", "hbo", "Square Hebrew", -250, -200, "Mid-3rd c. BC", "Pre-Samaritan", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "One of the oldest surviving biblical Dead Sea Scrolls (c. 250 BC), preserving Exodus 38–40 and Leviticus 1–2."),
    _ms("4QNumb", "4QNumᵇ", "4Q27", "4QNumᵇ (Qumran Numbers Scroll)", "hbo", "Square Hebrew", -50, 0, "1st c. BC", "Pre-Samaritan", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Extensive Qumran scroll of Numbers notable for harmonistic expansions shared with the Samaritan Pentateuch and occasional agreements with the Septuagint."),
    _ms("P.Ryl.458", "Rahlfs 957", "P.Ryl.Gr. 458", "Rylands Papyrus 458 (Oldest Greek LXX Deuteronomy)", "grc", "Greek Papyrus", -175, -125, "2nd c. BC", "LXX-Vorlage", "Egypt (Fayum)", "John Rylands Library, Manchester", None, None, None, None, "Oldest known manuscript of the Greek Septuagint (2nd c. BC), preserving portions of Deuteronomy 23–28."),
    _ms("4QJosha", "4QJoshᵃ", "4Q47", "4QJoshᵃ (Qumran Joshua Scroll)", "hbo", "Square Hebrew", -150, -50, "2nd–1st c. BC", "Qumran-Independent", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Early Qumran Joshua scroll placing the Mount Ebal altar ceremony immediately after crossing the Jordan (matching Josephus)."),
    _ms("4QJudga", "4QJudgᵃ", "4Q49", "4QJudgᵃ (Qumran Judges Scroll)", "hbo", "Square Hebrew", -75, -25, "1st c. BC", "Qumran-Independent", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Qumran Judges fragment preserving a shorter literary edition lacking Judges 6:7–10."),
    _ms("4QRutha", "4QRuthᵃ", "4Q104", "4QRuthᵃ (Qumran Ruth Scroll)", "hbo", "Square Hebrew", -100, -50, "1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Earliest surviving Hebrew witness to the Book of Ruth."),
    _ms("4QSama", "4QSamᵃ", "4Q51", "4QSamᵃ (Qumran Samuel Scroll)", "hbo", "Square Hebrew", -50, -25, "1st c. BC", "LXX-Vorlage", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Extensive scroll of 1–2 Samuel showing close kinship with the Hebrew Vorlage of the Septuagint and preserving the Nahash introduction before 1 Sam 11:1."),
    _ms("4QKgs", "4QKgs", "4Q54", "4QKgs (Qumran Kings Scroll)", "hbo", "Square Hebrew", -75, -25, "1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Early Qumran scroll preserving fragments of 1 Kings 7–8."),
    _ms("6QpapKgs", "6QpapKgs", "6Q4", "6QpapKgs (Qumran Papyrus of Kings)", "hbo", "Square Hebrew", -150, -100, "2nd c. BC", "Masoretic", "Qumran Cave 6", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Rare biblical papyrus scroll from Qumran Cave 6 preserving portions of 1–2 Kings."),
    _ms("4QChr", "4QChr", "4Q118", "4QChr (Qumran Chronicles Fragment)", "hbo", "Square Hebrew", -50, 0, "1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Sole surviving Dead Sea Scroll fragment of the Books of Chronicles."),
    _ms("4QEzra", "4QEzra", "4Q117", "4QEzra (Qumran Ezra Scroll)", "hbo", "Square Hebrew", -75, -25, "1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Earliest surviving manuscript of Ezra (preserving Hebrew and Aramaic portions of Ezra 4–6)."),
    _ms("4QpaleoJobc", "4QpaleoJobᶜ", "4Q101", "4QpaleoJobᶜ (Paleo-Hebrew Job Scroll)", "hbo", "Paleo-Hebrew", -225, -150, "2nd c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Early Job scroll written in archaic paleo-Hebrew script (a script usually reserved for the Torah)."),
    _ms("11QPsa", "11QPsᵃ", "11Q5", "11QPsᵃ (Great Qumran Psalms Scroll)", "hbo", "Square Hebrew", 1, 50, "1st c. AD", "Qumran-Independent", "Qumran Cave 11", "Israel Museum, Jerusalem", None, None, "https://www.deadseascrolls.org.il/", None, "Celebrated liturgical Psalms scroll containing 41 canonical psalms (in distinct order in Books IV–V) plus Psalm 151 and paleo-Hebrew Tetragrammaton."),
    _ms("4QProva", "4QProvᵃ", "4Q102", "4QProvᵃ (Qumran Proverbs Scroll)", "hbo", "Square Hebrew", -50, 0, "1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Earliest surviving Hebrew witness to Proverbs, formatted stichometrically."),
    _ms("4QQoha", "4QQohᵃ", "4Q109", "4QQohᵃ (Qumran Ecclesiastes Scroll)", "hbo", "Square Hebrew", -175, -150, "2nd c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Mid-2nd-century BC scroll of Qoheleth/Ecclesiastes closely matching the later Masoretic text."),
    _ms("4QCanta", "4QCantᵃ", "4Q106", "4QCantᵃ (Qumran Song of Songs Scroll)", "hbo", "Square Hebrew", -50, 0, "1st c. BC", "Qumran-Independent", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Early excerpted scroll of Song of Songs."),
    _ms("4QJera", "4QJerᵃ", "4Q70", "4QJerᵃ (Qumran Jeremiah Scroll)", "hbo", "Square Hebrew", -225, -175, "c. 200 BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Very early proto-Masoretic Jeremiah scroll, sitting alongside 4QJerᵇ,ᵈ which attest the shorter Septuagint Hebrew Vorlage!"),
    _ms("4QLam", "4QLam", "4Q111", "4QLam (Qumran Lamentations Scroll)", "hbo", "Square Hebrew", -50, 0, "1st c. BC", "Qumran-Independent", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Earliest surviving Hebrew witness to the Book of Lamentations."),
    _ms("4QEzeka", "4QEzekᵃ", "4Q73", "4QEzekᵃ (Qumran Ezekiel Scroll)", "hbo", "Square Hebrew", -75, -25, "1st c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Early proto-Masoretic Ezekiel scroll from Qumran Cave 4."),
    _ms("4QDanc", "4QDanᶜ", "4Q114", "4QDanᶜ (Qumran Daniel Scroll)", "hbo", "Square Hebrew", -125, -100, "Late 2nd c. BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Earliest surviving witness to Daniel, written within decades of the Maccabean era and preserving the Hebrew-to-Aramaic transition."),
    _ms("4QXIIa", "4QXIIᵃ", "4Q76", "4QXIIᵃ (Qumran Twelve Minor Prophets Scroll)", "hbo", "Square Hebrew", -150, -125, "c. 150 BC", "Masoretic", "Qumran Cave 4", "Israel Antiquities Authority", None, None, "https://www.deadseascrolls.org.il/", None, "Oldest Qumran scroll of the Book of the Twelve Minor Prophets (notably placing Jonah after Malachi)."),
]

# =============================================================================
# Folio Mapping Builders (Live-Verified Tier A IIIF + Tier B Link-Only)
# =============================================================================

_CBL_BOOK_MAP = {
    "Matthew": "Matt", "Mark": "Mark", "Luke": "Luke", "John": "John", "Acts": "Acts",
    "Romans": "Rom", "1 Corinthians": "1Cor", "2 Corinthians": "2Cor", "Galatians": "Gal",
    "Ephesians": "Eph", "Philippians": "Phil", "Colossians": "Col",
    "1 Thessalonians": "1Thess", "2 Thessalonians": "2Thess", "Hebrews": "Heb",
    "Revelation": "Rev",
}


def parse_cbl_label_range(label: str) -> Optional[Tuple[str, str]]:
    """Parse a Chester Beatty Goobi manifest label like 'Luke 9.26-41; 9.45-10.1' into (vk_from, vk_to)."""
    book_name = None
    for full in sorted(_CBL_BOOK_MAP.keys(), key=len, reverse=True):
        if full.lower() in label.lower():
            book_name = _CBL_BOOK_MAP[full]
            break
    if not book_name:
        return None
    # Find all chapter.verse patterns like 9.26 or 10.1
    # Also handle ranges like '10.31-41' -> start (10,31), end (10,41)
    pairs: List[Tuple[int, int]] = []
    cur_ch: Optional[int] = None
    for tok in re.finditer(r"(\d+)\.(\d+)(?:\s*[-–]\s*(?:(\d+)\.(\d+)|(\d+)))?", label):
        c1, v1 = int(tok.group(1)), int(tok.group(2))
        cur_ch = c1
        pairs.append((c1, v1))
        if tok.group(3) and tok.group(4):
            c2, v2 = int(tok.group(3)), int(tok.group(4))
            cur_ch = c2
            pairs.append((c2, v2))
        elif tok.group(5):
            pairs.append((cur_ch, int(tok.group(5))))
    if not pairs:
        return None
    pairs.sort()
    c_start, v_start = pairs[0]
    c_end, v_end = pairs[-1]
    return f"{book_name}.{c_start}.{v_start}", f"{book_name}.{c_end}.{v_end}"


def build_folio_rows(sources_dir: pathlib.Path) -> List[Dict[str, Any]]:
    """Build all Tier A IIIF folio rows and Tier B LINK-ONLY folio rows."""
    rows: List[Dict[str, Any]] = []

    def add_folio(
        ms_id: str, label: str, vk_from: str, vk_to: str,
        iiif_manifest: Optional[str], canvas_idx: Optional[int],
        iiif_svc: Optional[str], ext_url: Optional[str], lic: str,
        region: Optional[str] = None,
    ) -> None:
        assert_safe_tier_a_iiif(iiif_manifest, f"folio {ms_id}:{label}")
        assert_safe_tier_a_iiif(iiif_svc, f"folio service {ms_id}:{label}")
        if lic == "LINK-ONLY":
            assert iiif_manifest is None and iiif_svc is None, f"Tier B folio must not have IIIF URL: {ms_id}:{label}"
        c_from = canon_index(vk_from)
        c_to = canon_index(vk_to)
        if c_to < c_from:
            c_from, c_to = c_to, c_from
            vk_from, vk_to = vk_to, vk_from
        rows.append({
            "manuscript_id": ms_id, "folio_label": label,
            "vk_from": vk_from, "vk_to": vk_to, "canon_from": c_from, "canon_to": c_to,
            "iiif_manifest_url": iiif_manifest, "canvas_index": canvas_idx,
            "iiif_image_service": iiif_svc, "region_xywh": region,
            "external_page_url": ext_url, "license": lic,
        })

    # 1. Live-verified Chester Beatty P45, P46, P47 manifests (`CC-BY-4.0`)
    cbl_cache = sources_dir / "cbl_manifests.json"
    if cbl_cache.exists():
        cbl = json.loads(cbl_cache.read_text(encoding="utf-8"))
        for rec_id in sorted(cbl.keys()):
            info = cbl[rec_id]
            if rec_id.startswith("BP_I_"):
                ms_id = "P45"
            elif rec_id.startswith("BP_II_"):
                ms_id = "P46"
            elif rec_id.startswith("BP_III_"):
                ms_id = "P47"
            else:
                continue
            parsed = parse_cbl_label_range(info.get("label", ""))
            if not parsed:
                continue
            vk_from, vk_to = parsed
            svcs = info.get("services") or []
            svc = svcs[0] if svcs else None
            add_folio(
                ms_id, f"{rec_id} ({info['label']})", vk_from, vk_to,
                info["manifest"], 0, svc,
                f"https://viewer.cbl.ie/viewer/image/{rec_id}/1/", "CC-BY-4.0",
            )

    # 2. Tier A PD Photographic Facsimiles (Lake 1911/1922 Sinaiticus, BM 1909 Alexandrinus, Cambridge 1899 Bezae, Mosul 1891 & BFBS 1905 Syriac)
    # Sinaiticus Lake 1911 NT (337 plates, PD IA IIIF) — book opening plates
    sin_nt_books = [
        ("Matt", "Matt.1.1", "Matt.28.20", 38, "Lake 1911 NT: Matthew (f. 1r–19v)"),
        ("Mark", "Mark.1.1", "Mark.16.8", 76, "Lake 1911 NT: Mark (ends at 16:8, f. 19v–30r)"),
        ("Luke", "Luke.1.1", "Luke.24.53", 98, "Lake 1911 NT: Luke (f. 30v–48v)"),
        ("John", "John.1.1", "John.21.25", 134, "Lake 1911 NT: John (omits 7:53–8:11, f. 48v–62r)"),
        ("Rom", "Rom.1.1", "Rom.16.27", 162, "Lake 1911 NT: Romans (f. 62v–69v)"),
        ("1Cor", "1Cor.1.1", "1Cor.16.24", 176, "Lake 1911 NT: 1 Corinthians"),
        ("2Cor", "2Cor.1.1", "2Cor.13.14", 189, "Lake 1911 NT: 2 Corinthians"),
        ("Gal", "Gal.1.1", "Gal.6.18", 198, "Lake 1911 NT: Galatians"),
        ("Eph", "Eph.1.1", "Eph.6.24", 203, "Lake 1911 NT: Ephesians (omits 'in Ephesus' 1:1)"),
        ("Phil", "Phil.1.1", "Phil.4.23", 208, "Lake 1911 NT: Philippians"),
        ("Col", "Col.1.1", "Col.4.18", 212, "Lake 1911 NT: Colossians"),
        ("1Thess", "1Thess.1.1", "1Thess.5.28", 215, "Lake 1911 NT: 1 Thessalonians"),
        ("2Thess", "2Thess.1.1", "2Thess.3.18", 218, "Lake 1911 NT: 2 Thessalonians"),
        ("Heb", "Heb.1.1", "Heb.13.25", 220, "Lake 1911 NT: Hebrews"),
        ("1Tim", "1Tim.1.1", "1Tim.6.21", 231, "Lake 1911 NT: 1 Timothy (3:16 reads ΟΣ)"),
        ("2Tim", "2Tim.1.1", "2Tim.4.22", 235, "Lake 1911 NT: 2 Timothy"),
        ("Titus", "Titus.1.1", "Titus.3.15", 238, "Lake 1911 NT: Titus"),
        ("Phlm", "Phlm.1.1", "Phlm.1.25", 240, "Lake 1911 NT: Philemon"),
        ("Acts", "Acts.1.1", "Acts.28.31", 242, "Lake 1911 NT: Acts"),
        ("Jas", "Jas.1.1", "Jas.5.20", 274, "Lake 1911 NT: James"),
        ("1Pet", "1Pet.1.1", "1Pet.5.14", 278, "Lake 1911 NT: 1 Peter"),
        ("2Pet", "2Pet.1.1", "2Pet.3.18", 282, "Lake 1911 NT: 2 Peter (3:10 'will be found')"),
        ("1John", "1John.1.1", "1John.5.21", 285, "Lake 1911 NT: 1 John (no Comma Johanneum)"),
        ("2John", "2John.1.1", "2John.1.13", 289, "Lake 1911 NT: 2 John"),
        ("3John", "3John.1.1", "3John.1.14", 290, "Lake 1911 NT: 3 John"),
        ("Jude", "Jude.1.1", "Jude.1.25", 291, "Lake 1911 NT: Jude"),
        ("Rev", "Rev.1.1", "Rev.22.21", 293, "Lake 1911 NT: Revelation (666 at 13:18)"),
    ]
    for _, vf, vt, cidx, lbl in sin_nt_books:
        add_folio("ga-01", lbl, vf, vt, LAKE_NT_IIIF, cidx, None,
                  "https://archive.org/details/per_the-ancient-biblical-manuscripts_codex-sinaiticus-new-te_helen-and-kirsopp-lake", "PD")

    # Sinaiticus Lake 1922 OT (527 plates, PD IA IIIF) — key extant OT books
    for lbl, vf, vt, cidx in [
        ("Lake 1922 OT: Isaiah", "Isa.1.1", "Isa.66.24", 120),
        ("Lake 1922 OT: Psalms", "Ps.1.1", "Ps.150.6", 290),
        ("Lake 1922 OT: Tobit (Long Greek GII)", "Tob.1.1", "Tob.14.15", 80),
        ("Lake 1922 OT: 1 Maccabees", "1Macc.1.1", "1Macc.16.24", 100),
    ]:
        add_folio("ga-01", lbl, vf, vt, LAKE_OT_IIIF, cidx, None,
                  "https://archive.org/details/per_the-ancient-biblical-manuscripts_codex-sinaiticus-the-ol_helen-and-kirsopp-lake", "PD")

    # Alexandrinus BM 1909 NT (304 plates, PD IA IIIF)
    for lbl, vf, vt, cidx in [
        ("BM 1909 NT: Matthew (extant from 25:6)", "Matt.25.6", "Matt.28.20", 14),
        ("BM 1909 NT: Mark (incl. 16:9–20)", "Mark.1.1", "Mark.16.20", 22),
        ("BM 1909 NT: Luke", "Luke.1.1", "Luke.24.53", 58),
        ("BM 1909 NT: John (extant 1:1–6:50; 8:52–21:25)", "John.1.1", "John.21.25", 116),
        ("BM 1909 NT: Acts", "Acts.1.1", "Acts.28.31", 150),
        ("BM 1909 NT: Catholic Epistles (Jude 5 'Jesus')", "Jas.1.1", "Jude.1.25", 198),
        ("BM 1909 NT: Pauline Epistles (1 Tim 3:16)", "Rom.1.1", "Phlm.1.25", 214),
        ("BM 1909 NT: Revelation (premier witness)", "Rev.1.1", "Rev.22.21", 268),
    ]:
        add_folio("ga-02", lbl, vf, vt, BM_A_NT_IIIF, cidx, None,
                  "https://archive.org/details/codexalexandrinu01unse", "PD")

    # Bezae Cambridge 1899 Photogravure Vols. 1–2 (348 + 540 plates, PD IA IIIF)
    for lbl, vf, vt, manifest, cidx in [
        ("Cambridge 1899 Vol. 1: Matthew (Greek/Latin facing)", "Matt.1.20", "Matt.28.20", CAM_D_V1_IIIF, 24),
        ("Cambridge 1899 Vol. 1: John (incl. John 7:53–8:11!)", "John.1.1", "John.21.25", CAM_D_V1_IIIF, 180),
        ("Cambridge 1899 Vol. 2: Luke (Western order & Luke 6:4)", "Luke.1.1", "Luke.24.53", CAM_D_V2_IIIF, 20),
        ("Cambridge 1899 Vol. 2: Mark (1:41 'angry' & 16:9–15)", "Mark.1.1", "Mark.16.15", CAM_D_V2_IIIF, 210),
        ("Cambridge 1899 Vol. 2: Acts (Western text, ~8.5% longer)", "Acts.1.1", "Acts.22.29", CAM_D_V2_IIIF, 340),
    ]:
        add_folio("ga-05", lbl, vf, vt, manifest, cidx, None,
                  "https://cudl.lib.cam.ac.uk/view/MS-NN-00002-00041/1", "PD")

    # Mosul 1891 & BFBS 1905 Syriac Peshitta NT (PD IA IIIF)
    add_folio("syr-mosul1891", "Mosul 1891 Peshitta NT (444 plates)", "Matt.1.1", "Rev.22.21",
              MOSUL_NT_IIIF, 10, None, "https://archive.org/details/bibliasacrajuxta03unse", "PD")
    add_folio("syr-bfbs1905", "BFBS 1905 Critical Peshitta NT (372 plates)", "Matt.1.1", "Rev.22.21",
              BFBS_NT_IIIF, 12, None, "https://archive.org/details/newtestamentinsy00lond", "PD")

    # 3. Codex W (Smithsonian Freer F1906.274 CC0-1.0 — link-only until live Smithsonian IIIF manifest; NEVER Sanders 1912!)
    add_folio("ga-032", "Freer Gospels F1906.274 — Four Gospels (incl. Freer Logion at Mark 16:14)",
              "Matt.1.1", "John.21.25", None, None, None,
              "https://asia.si.edu/explore-art-culture/collections/search/edanmdm:fsg_F1906.274/", "LINK-ONLY")

    # 4. Tier B Institutional Link-Only Folios (STRICTLY iiif_manifest_url = NULL, license = 'LINK-ONLY'!)
    tier_b_folios = [
        ("ga-03", "Vat.gr.1209 p. 1303 — Mark 16:8 blank column (Vatican Library)", "Mark.16.1", "Mark.16.20",
         "https://digi.vatlib.it/view/MSS_Vat.gr.1209/1307"),
        ("ga-03", "Vat.gr.1209 p. 1349 — John 1:1–18 ('only begotten God')", "John.1.1", "John.1.18",
         "https://digi.vatlib.it/view/MSS_Vat.gr.1209/1353"),
        ("ga-03", "Vat.gr.1209 — Gospels, Acts, Catholic & Pauline Epistles to Heb 9:14", "Matt.1.1", "Heb.9.14",
         "https://digi.vatlib.it/view/MSS_Vat.gr.1209"),
        ("P75", "Pap.Hanna.1 — Luke 3:18–24:53 & John 1:1–15:8 (Vatican Library)", "Luke.3.18", "John.15.8",
         "https://digi.vatlib.it/view/MSS_Pap.Hanna.1(Mater.Verbi)/0001"),
        ("P52", "P.Ryl.Gr. 457 (Recto & Verso) — John 18:31–33, 37–38 (Manchester)", "John.18.31", "John.18.38",
         "https://www.digitalcollections.manchester.ac.uk/view/PY-GREEK-00457"),
        ("P66", "P.Bodmer II — Gospel of John 1:1–21:9 (Bodmer Lab)", "John.1.1", "John.21.9",
         "https://bodmerlab.unige.ch/constellations/papyri/barcode/1072205366"),
        ("vulg-amiat", "Codex Amiatinus (Amiat. 1) — Complete Latin Vulgate (Laurenziana)", "Gen.1.1", "Rev.22.21",
         "https://www.bmlonline.it/en/codex-amiatinus/"),
        ("1QIsaa", "Great Isaiah Scroll (1QIsaᵃ) — Complete Isaiah 1–66 (Israel Museum)", "Isa.1.1", "Isa.66.24",
         "https://dss.collections.imj.org.il/isaiah"),
    ]
    for ms_id, lbl, vf, vt, ext_url in tier_b_folios:
        add_folio(ms_id, lbl, vf, vt, None, None, None, ext_url, "LINK-ONLY")

    return rows


# =============================================================================
# 5-Family Greek NT Text Loaders (SR, SBLGNT, Tischendorf 8th, RP, KJTR)
# =============================================================================

_SBL_APP_MARKS = re.compile(r"[⸀⸁⸂⸃⸄⸅¶˚†]")


def load_cntr_edition(path: pathlib.Path) -> Dict[str, str]:
    """Load CNTR SR.txt or KJTR.txt (`BBCCCVVV <greek>`)."""
    verses: Dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(" ", 1)
        if len(parts) != 2 or len(parts[0]) != 8 or not parts[0].isdigit():
            continue
        vk, _ = bbcccvvv_to_osis(parts[0])
        text = _SBL_APP_MARKS.sub("", parts[1]).strip()
        verses[vk] = re.sub(r"\s+", " ", text)
    return verses


def load_sblgnt(sbl_dir: pathlib.Path) -> Dict[str, str]:
    """Load LogosBible/SBLGNT (`data/sblgnt/text/*.txt`)."""
    verses: Dict[str, str] = {}
    txt_dir = sbl_dir / "data" / "sblgnt" / "text"
    for p in sorted(txt_dir.glob("*.txt")):
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if "\t" not in line:
                continue
            ref_str, text = line.split("\t", 1)
            m = re.fullmatch(r"([1-3]?[A-Za-z]+)\s+(\d+):(\d+)", ref_str.strip())
            if not m:
                continue
            book, ch, vs = m.group(1), m.group(2), m.group(3)
            if book not in NT_OSIS:
                continue
            vk = f"{book}.{ch}.{vs}"
            cleaned = _SBL_APP_MARKS.sub("", text).strip()
            verses[vk] = re.sub(r"\s+", " ", cleaned)
    return verses


def load_rp_byz(rp_dir: pathlib.Path) -> Dict[str, str]:
    """Load Robinson–Pierpont `editions/rp2018-2023/csv/accented/no-variants/*.csv`."""
    verses: Dict[str, str] = {}
    csv_dir = rp_dir / "editions" / "rp2018-2023" / "csv" / "accented" / "no-variants"
    if not csv_dir.exists():
        csv_dir = rp_dir / "editions" / "rp2018" / "csv" / "accented" / "no-variants"
    for p in sorted(csv_dir.glob("*.csv")):
        code = p.stem.upper()
        book = BYZ_TISCH_BOOK_TO_OSIS.get(code)
        if not book:
            continue
        with p.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                ch = row.get("chapter", "").strip()
                vs = row.get("verse", "").strip()
                txt = _SBL_APP_MARKS.sub("", row.get("text", "")).strip()
                if ch.isdigit() and vs.isdigit():
                    verses[f"{book}.{int(ch)}.{int(vs)}"] = re.sub(r"\s+", " ", txt)
    return verses


def load_tischendorf(tisch_dir: pathlib.Path) -> Dict[str, str]:
    """Load morphgnt/tischendorf-data `word-per-line/2.8/Unicode/*.txt`."""
    words_by_vk: Dict[str, List[str]] = {}
    u_dir = tisch_dir / "word-per-line" / "2.8" / "Unicode"
    for p in sorted(u_dir.glob("*.txt")):
        code = p.stem.upper()
        book = BYZ_TISCH_BOOK_TO_OSIS.get(code)
        if not book:
            continue
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            m = re.match(r"(\d+):(\d+)\.", parts[1])
            if not m:
                continue
            vk = f"{book}.{int(m.group(1))}.{int(m.group(2))}"
            words_by_vk.setdefault(vk, []).append(parts[3])
    return {vk: " ".join(ws) for vk, ws in words_by_vk.items()}


# =============================================================================
# Automated 5-Family NT Textual Variant Matrix Classifier
# =============================================================================

EDITION_META = {
    "SR": ("Early Critical (CNTR SR)", 2, "Early-Papyrus"),
    "SBLGNT": ("Modern Critical (SBLGNT)", 3, "Alexandrian"),
    "Tischendorf": ("19th-c. Critical (Tischendorf 8th)", 4, "Alexandrian"),
    "RP": ("Byzantine Majority (RP)", 5, "Byzantine"),
    "KJTR": ("Textus Receptus (KJTR)", 16, "Byzantine"),
}


def _display_tokens(text: str) -> List[str]:
    cleaned = re.sub(r"[\.,;·:!?\"'’ʼ‘«»()\[\]⸀⸁⸂⸃⸄⸅¶˚†—–\-]+", " ", text).strip()
    return [t for t in cleaned.split() if t]


def _extract_diff_excerpt(base_toks: List[str], alt_toks: List[str]) -> Tuple[str, str, int, int, str]:
    """Use SequenceMatcher to extract the minimal differing span between two Greek token lists."""
    base_norm = [normalize_greek_word(t) for t in base_toks]
    alt_norm = [normalize_greek_word(t) for t in alt_toks]
    sm = difflib.SequenceMatcher(None, base_norm, alt_norm, autojunk=False)
    diff_blocks = [op for op in sm.get_opcodes() if op[0] != "equal"]
    if not diff_blocks:
        return " ".join(base_toks), " ".join(alt_toks), 1, max(1, len(base_toks)), "spelling"

    i1 = diff_blocks[0][1]
    i2 = diff_blocks[-1][2]
    j1 = diff_blocks[0][3]
    j2 = diff_blocks[-1][4]

    b_span = base_toks[i1:i2]
    a_span = alt_toks[j1:j2]

    # Classify category from token-level change
    b_set = [normalize_greek_word(t) for t in b_span]
    a_set = [normalize_greek_word(t) for t in a_span]
    if not b_span and a_span:
        cat = "addition"
    elif b_span and not a_span:
        cat = "omission"
    elif sorted(b_set) == sorted(a_set) and b_set != a_set:
        cat = "transposition"
    else:
        cat = "substitution"

    # Keep concise reading display (cap at 14 words with ellipsis if very long)
    def fmt(toks: List[str]) -> str:
        if not toks:
            return ""
        if len(toks) > 14:
            return " ".join(toks[:12]) + " … " + toks[-1]
        return " ".join(toks)

    return fmt(b_span), fmt(a_span), i1 + 1, max(i1 + 1, i2), cat


def compute_nt5_variants(
    editions: Dict[str, Dict[str, str]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """Compare SR, SBLGNT, Tischendorf, RP, and KJTR across all NT verses."""
    all_vks = sorted(
        set().union(*(ed.keys() for ed in editions.values())),
        key=canon_index,
    )
    ed_order = ["SR", "SBLGNT", "Tischendorf", "RP", "KJTR"]

    units: List[Dict[str, Any]] = []
    readings: List[Dict[str, Any]] = []
    stats = {"total_verses": len(all_vks), "unanimous": 0, "orthographic": 0, "meaningful": 0, "whole_verse_omissions": 0}

    for vk in all_vks:
        raw_texts = {e: editions[e].get(vk, "") for e in ed_order}
        # Exact normalized word lists
        norm_exact = {e: tuple(normalize_greek_word(t) for t in _display_tokens(raw_texts[e])) for e in ed_order}
        if len(set(norm_exact.values())) == 1:
            stats["unanimous"] += 1
            continue

        # Orthographic-canonical comparison
        ortho_forms = {e: tuple(ortho_canonical_tokens(raw_texts[e])) for e in ed_order}
        is_ortho_only = len(set(ortho_forms.values())) == 1

        # Group editions by their form (orthographic-canonical if meaningful, else exact normalized)
        grouping = norm_exact if is_ortho_only else ortho_forms
        groups: Dict[Tuple[str, ...], List[str]] = {}
        for e in ed_order:
            groups.setdefault(grouping[e], []).append(e)

        # Primary reading: prefer SBLGNT / SR group
        primary_key = grouping["SBLGNT"] if raw_texts["SBLGNT"] else grouping["SR"]
        ordered_keys = [primary_key] + [k for k in groups.keys() if k != primary_key]
        primary_eds = groups[primary_key]
        primary_rep = primary_eds[0]
        primary_toks = _display_tokens(raw_texts[primary_rep])

        any_empty = any(not raw_texts[e] for e in ed_order)
        if any_empty:
            stats["whole_verse_omissions"] += 1

        if is_ortho_only:
            stats["orthographic"] += 1
            significance = "orthographic"
            category = "spelling"
            scribal_cause = "orthography"
            w_start, w_end = 1, max(1, len(primary_toks))
            # Find the first differing token for concise display
            alt_rep = groups[ordered_keys[1]][0]
            alt_toks = _display_tokens(raw_texts[alt_rep])
            ex_p, ex_a, w_start, w_end, _ = _extract_diff_excerpt(primary_toks, alt_toks)
            title = f"Orthographic / movable-nu variation ({ex_p or '—'} vs. {ex_a or '—'})"
            note = (
                f"5-family Greek NT automated comparison at {vk}: editions agree lexically and differ only "
                f"in Greek orthography, movable-nu (ν), elision, or proper-name spelling "
                f"({', '.join(primary_eds)} vs. {', '.join(groups[ordered_keys[1]])})."
            )
        else:
            stats["meaningful"] += 1
            alt_rep = groups[ordered_keys[1]][0]
            alt_toks = _display_tokens(raw_texts[alt_rep])
            ex_p, ex_a, w_start, w_end, category = _extract_diff_excerpt(primary_toks, alt_toks)
            if any_empty:
                significance = "major"
                category = "omission" if not raw_texts[primary_rep] else "addition"
                scribal_cause = "harmonization"
                title = f"Whole-verse textual difference across 5 Greek NT families ({vk})"
            else:
                # Distinguish meaning vs minor by token delta & major-family split
                delta_words = abs(len(primary_toks) - len(alt_toks))
                crit_vs_byz = ("SBLGNT" in primary_eds and "SR" in primary_eds) and ("RP" not in primary_eds and "KJTR" not in primary_eds)
                significance = "meaning" if (crit_vs_byz or delta_words >= 2) else "minor"
                scribal_cause = "textual-tradition"
                p_lbl = ex_p if ex_p else "(omits)"
                a_lbl = ex_a if ex_a else "(omits)"
                title = f"5-family NT variant: {p_lbl} vs. {a_lbl}"
            note = (
                f"Automated 5-family Greek NT collation comparing Early Critical (SR), Modern Critical (SBLGNT), "
                f"19th-c. Critical (Tischendorf 8th), Byzantine Majority (RP), and Textus Receptus (KJTR) at {vk}. "
                f"{', '.join(primary_eds)} diverge from {', '.join(groups[ordered_keys[1]])} ({category})."
            )

        uid = f"var:nt5:{vk}:1"
        units.append({
            "id": uid,
            "vk": vk,
            "vk_end": None,
            "canon": canon_index(vk),
            "layer": "gnt",
            "word_ord_start": w_start,
            "word_ord_end": w_end,
            "significance": significance,
            "category": category,
            "scribal_cause": scribal_cause,
            "title": title[:220],
            "educational_note": note,
            "source": "andcross-nt5-matrix",
            "license": "CC-BY-4.0",
        })

        for r_ord, gkey in enumerate(ordered_keys, 1):
            eds = groups[gkey]
            rep_ed = eds[0]
            rep_toks = _display_tokens(raw_texts[rep_ed])
            if not rep_toks:
                excerpt = ""
                gloss = "(omits verse)"
            elif r_ord == 1:
                alt_toks = _display_tokens(raw_texts[groups[ordered_keys[1]][0]])
                ex1, _, _, _, _ = _extract_diff_excerpt(rep_toks, alt_toks)
                excerpt = ex1
                gloss = "(omits)" if not excerpt else f"Primary critical reading ({', '.join(eds)})"
            else:
                _, ex2, _, _, _ = _extract_diff_excerpt(primary_toks, rep_toks)
                excerpt = ex2
                gloss = "(omits)" if not excerpt else f"Competing reading ({', '.join(eds)})"

            ed_buckets: Dict[str, List[str]] = {}
            wits = []
            earliest_c = 16
            for e in eds:
                _, cent, fam = EDITION_META[e]
                earliest_c = min(earliest_c, cent)
                wits.append({"ms_id": e.lower(), "hand": "*", "century": cent, "family": fam})
                if e in ("SBLGNT", "SR"):
                    ed_buckets.setdefault("critical", []).append(e)
                elif e == "Tischendorf":
                    ed_buckets.setdefault("nineteenth", []).append(e)
                elif e == "RP":
                    ed_buckets.setdefault("majority", []).append(e)
                elif e == "KJTR":
                    ed_buckets.setdefault("tr", []).append(e)

            readings.append({
                "id": f"{uid}:r{r_ord}",
                "unit_id": uid,
                "ord": r_ord,
                "reading_orig": excerpt,
                "reading_translit": transliterate_greek(excerpt),
                "reading_gloss": gloss,
                "witness_summary": " · ".join(eds),
                "witnesses_json": json.dumps(wits, ensure_ascii=False),
                "editions_json": json.dumps(ed_buckets, ensure_ascii=False),
                "earliest_century": earliest_c,
                "is_critical_preferred": 1 if r_ord == 1 else 0,
            })

    return units, readings, stats


# =============================================================================
# STEPBible TAHOT Hebrew OT Apparatus Parser (CC-BY-4.0)
# =============================================================================

TAHOT_WITNESS_MAP: Dict[str, Tuple[str, str, int, str]] = {
    "L": ("leningrad", "Leningrad Codex (L)", 11, "Masoretic"),
    "A": ("aleppo", "Aleppo Codex (A)", 10, "Masoretic"),
    "B": ("bhs", "BHS Edition (B)", 20, "Masoretic"),
    "C": ("cairensis", "Codex Cairensis (C)", 9, "Masoretic"),
    "D": ("dss", "Dead Sea Scrolls (D)", -1, "Qumran-Independent"),
    "E": ("emendation", "Scholarly Emendation (E)", 19, "Masoretic"),
    "F": ("formatting", "Pointing / Word-Division (F)", 10, "Masoretic"),
    "H": ("ben-chayyim", "Ben Chayyim 1525 (H)", 16, "Masoretic"),
    "P": ("punctuation", "Masoretic Punctuation (P)", 10, "Masoretic"),
    "S": ("scribal", "Scribal Tradition / Tiqqune Sopherim (S)", 2, "Masoretic"),
    "V": ("mss", "Other Hebrew MSS (V)", 11, "Masoretic"),
    "X": ("lxx-retro", "LXX Hebrew Retroversion (X)", -2, "LXX-Vorlage"),
    "K": ("ketiv", "Ketiv — Written Consonants (K)", 10, "Masoretic"),
    "Q": ("qere", "Qere — Traditional Reading (Q)", 10, "Masoretic"),
}

_TAHOT_REF_RE = re.compile(r"^([1-3][A-Za-z]{2}|[A-Za-z]{3})\.(\d+)\.(\d+)(?:\([^)]+\))?#(\d+)=([A-Za-z]+)(?:\(([^)]+)\))?")
_TAHOT_ENTRY_RE = re.compile(r"([A-Za-z]+)=\s*([^¦;]+)")


def _clean_hebrew(s: str) -> str:
    return s.replace("/", "").replace("\\", "").strip()


def parse_tahot_variants(tahot_dir: pathlib.Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """Parse STEPBible TAHOT apparatus variants (Ketiv/Qere, Aleppo, Cairensis, DSS, LXX-retro, etc.)."""
    units: List[Dict[str, Any]] = []
    readings: List[Dict[str, Any]] = []
    stats = {"tahot_units": 0, "ketiv": 0, "lxx_retro": 0, "meaning": 0, "spelling": 0, "punctuation": 0}
    if not tahot_dir.exists():
        return units, readings, stats

    seen_units: set[str] = set()
    for p in sorted(tahot_dir.glob("TAHOT*.txt")):
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            parts = line.split("\t")
            if len(parts) < 9:
                continue
            m = _TAHOT_REF_RE.match(parts[0].strip())
            if not m:
                continue
            step_bk, ch, vs, w_ord_str, base_type, var_letters = m.groups()
            osis_bk = STEP_OSIS.get(step_bk)
            if not osis_bk:
                continue
            if not var_letters and base_type not in ("X", "V"):
                continue

            vk = f"{osis_bk}.{int(ch)}.{int(vs)}"
            w_ord = int(w_ord_str)
            base_heb = _clean_hebrew(parts[1])
            base_translit = parts[2].replace("/", "").replace("\\", "").strip()
            base_gloss = parts[3].replace("/", " ").strip()
            meaning_col = parts[6].strip() if len(parts) > 6 else ""
            spelling_col = parts[7].strip() if len(parts) > 7 else ""

            # Determine significance, category, cause
            if base_type == "X":
                sig, cat, cause = "meaning", "addition", "lxx-vorlage"
                stats["lxx_retro"] += 1
            elif var_letters and "K" in var_letters:
                sig, cat, cause = "meaning", "ketiv", "masoretic-qere-ketiv"
                stats["ketiv"] += 1
            elif var_letters and any(c in "ABCDEFHSV" for c in var_letters):
                sig, cat, cause = "meaning", "substitution", "textual-tradition"
                stats["meaning"] += 1
            elif base_type == "V":
                sig, cat, cause = "meaning", "substitution", "textual-tradition"
                stats["meaning"] += 1
            elif var_letters and any(c in "Pp" for c in var_letters):
                sig, cat, cause = "orthographic", "punctuation", "word-division"
                stats["punctuation"] += 1
            else:
                sig, cat, cause = "orthographic", "spelling", "orthography"
                stats["spelling"] += 1

            uid = f"var:tahot:{vk}:{w_ord}"
            if uid in seen_units:
                continue
            seen_units.add(uid)
            stats["tahot_units"] += 1

            # Build competing readings from Meaning Variants and Spelling Variants columns
            competing: List[Tuple[str, str, str, str, List[Dict[str, Any]], int]] = []
            if base_type == "X":
                competing.append((
                    base_heb, base_translit, f"LXX-retroverted Hebrew plus: {base_gloss}",
                    "LXX-Vorlage (X)", [{"ms_id": "lxx-retro", "hand": "*", "century": -2, "family": "LXX-Vorlage"}], -2
                ))
            else:
                for col_text in (meaning_col, spelling_col):
                    if not col_text:
                        continue
                    for em in _TAHOT_ENTRY_RE.finditer(col_text):
                        sigla = em.group(1).strip()
                        body = em.group(2).strip()
                        if not body:
                            continue
                        # Parse TAHOT entry like: tzei.dah (צֵידָה\׃) "food" (H6720=...) OR plain Hebrew
                        m_detail = re.match(r'^([^()"]+?)\s*\(([^)]+)\)\s*"([^"]*)"', body)
                        if m_detail:
                            r_tr = m_detail.group(1).replace("/", "").strip()
                            r_heb = _clean_hebrew(m_detail.group(2))
                            r_gl = m_detail.group(3).replace("/", " ").strip()
                        else:
                            r_heb = _clean_hebrew(body.split("(")[0])
                            r_tr = ""
                            r_gl = f"Alternate Masoretic form ({sigla})"
                        wits = []
                        labels = []
                        min_c = 11
                        for ch_s in sigla.upper():
                            if ch_s in TAHOT_WITNESS_MAP:
                                mid, wlbl, cent, fam = TAHOT_WITNESS_MAP[ch_s]
                                wits.append({"ms_id": mid, "hand": "*", "century": cent, "family": fam})
                                labels.append(wlbl)
                                min_c = min(min_c, cent)
                        if r_heb or r_gl:
                            competing.append((r_heb, r_tr, r_gl, ", ".join(labels) or sigla, wits, min_c))

            if not competing:
                continue

            title = (
                f"LXX Hebrew Vorlage addition ({base_heb})"
                if base_type == "X"
                else f"Masoretic apparatus ({base_type} vs. {var_letters or 'L'}): {base_heb}"
            )
            raw_note = " | ".join(x for x in (meaning_col, spelling_col) if x) or f"{parts[0]} {base_heb} ({base_gloss})"
            edu_note = (
                f"STEPBible TAHOT Hebrew OT apparatus at {vk} word #{w_ord} ({parts[0]}). "
                f"Base WLC/Qere: {base_heb} ({base_gloss}). Apparatus: {raw_note}"
            )

            units.append({
                "id": uid,
                "vk": vk,
                "vk_end": None,
                "canon": canon_index(vk),
                "layer": "hb",
                "word_ord_start": w_ord,
                "word_ord_end": w_ord,
                "significance": sig,
                "category": cat,
                "scribal_cause": cause,
                "title": title[:220],
                "educational_note": edu_note[:600],
                "source": "stepbible-tahot",
                "license": "CC-BY-4.0",
            })

            # Reading 1: Printed WLC / Qere (or MT omission if X)
            if base_type == "X":
                readings.append({
                    "id": f"{uid}:r1", "unit_id": uid, "ord": 1,
                    "reading_orig": "", "reading_translit": "",
                    "reading_gloss": "(absent in Masoretic Text)",
                    "witness_summary": "Masoretic Text (Leningrad Codex)",
                    "witnesses_json": json.dumps([{"ms_id": "leningrad", "hand": "*", "century": 11, "family": "Masoretic"}]),
                    "editions_json": json.dumps({"masoretic": ["WLC", "TAHOT"]}),
                    "earliest_century": 11, "is_critical_preferred": 1,
                })
            else:
                readings.append({
                    "id": f"{uid}:r1", "unit_id": uid, "ord": 1,
                    "reading_orig": base_heb, "reading_translit": base_translit,
                    "reading_gloss": base_gloss or base_heb,
                    "witness_summary": f"WLC / TAHOT ({base_type})",
                    "witnesses_json": json.dumps([{"ms_id": "leningrad", "hand": "*", "century": 11, "family": "Masoretic"}]),
                    "editions_json": json.dumps({"masoretic": ["WLC", "TAHOT"]}),
                    "earliest_century": 11, "is_critical_preferred": 1,
                })

            for idx_c, (r_heb, r_tr, r_gl, w_sum, wits, min_c) in enumerate(competing, 2):
                readings.append({
                    "id": f"{uid}:r{idx_c}", "unit_id": uid, "ord": idx_c,
                    "reading_orig": r_heb, "reading_translit": r_tr,
                    "reading_gloss": r_gl,
                    "witness_summary": w_sum,
                    "witnesses_json": json.dumps(wits, ensure_ascii=False),
                    "editions_json": json.dumps({"apparatus": ["TAHOT"]}),
                    "earliest_century": min_c, "is_critical_preferred": 0,
                })

    return units, readings, stats


# =============================================================================
# SQLite Pack Builder & Strict Self-Audit Gate
# =============================================================================

def audit_manuscripts_db(conn: sqlite3.Connection) -> None:
    """Enforce zero CC-BY-SA, zero NC/ND/ARR, and strict Tier A/B IIIF isolation on built DB."""
    # 1. Zero disallowed licenses in source & variant_units
    for tbl, col in [("source", "license"), ("variant_units", "license")]:
        bad = conn.execute(f"SELECT id, {col} FROM {tbl} WHERE {col} NOT IN ('CC0-1.0', 'CC-BY-4.0', 'PD')").fetchall()
        if bad:
            raise RuntimeError(f"LEGAL GATE FAILURE: disallowed license in {tbl}: {bad[:5]}")

    # 2. Strict Tier A IIIF check on manuscripts & manuscript_folios
    for mid, url, lic in conn.execute("SELECT id, iiif_manifest_url, iiif_license FROM manuscripts"):
        assert_safe_tier_a_iiif(url, f"manuscripts.{mid}")
        if url and lic not in ALLOWED_MANUSCRIPTS_LICENSES:
            raise RuntimeError(f"LEGAL GATE FAILURE: manuscript {mid} has IIIF URL with bad license {lic}")
    for fid, mid, url, svc, lic in conn.execute(
        "SELECT id, manuscript_id, iiif_manifest_url, iiif_image_service, license FROM manuscript_folios"
    ):
        assert_safe_tier_a_iiif(url, f"folio.{fid}.{mid}")
        assert_safe_tier_a_iiif(svc, f"folio_svc.{fid}.{mid}")
        if lic == "LINK-ONLY" and (url is not None or svc is not None):
            raise RuntimeError(f"LEGAL GATE FAILURE: LINK-ONLY folio {fid} ({mid}) has IIIF URL")

    # 3. Scan source URLs/titles for blocked sources
    for sid, title, url, stmt in conn.execute("SELECT id, title, url, license_statement FROM source"):
        assert_no_blocked_source(f"{sid} {title} {url} {stmt}", f"source.{sid}")
        if "by-sa" in stmt.lower() or "sharealike" in stmt.lower():
            raise RuntimeError(f"LEGAL GATE FAILURE: ShareAlike wording found in manuscripts.sqlite source.{sid}")


def verify_sample_iiif_live(urls: Sequence[str]) -> Dict[str, int]:
    """Verify HTTP 200 on sample Tier A IIIF manifests sequentially (avoids IA concurrency throttling)."""
    import time

    results: Dict[str, int] = {}
    for u in urls:
        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(u, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=25) as r:
                    _ = r.read(128)
                    if r.status != 200:
                        raise RuntimeError(f"Tier A IIIF manifest returned HTTP {r.status}: {u}")
                    results[u] = r.status
                    print(f"  [IIIF OK {r.status}] {u}", file=sys.stderr, flush=True)
                last_err = None
                break
            except Exception as e:
                last_err = e
                time.sleep(1.0 * (attempt + 1))
        if last_err is not None:
            raise RuntimeError(f"Tier A IIIF manifest probe failed for {u}: {last_err}") from last_err
    return results


def build_manuscripts_pack(
    sources_dir: pathlib.Path = DEFAULT_SOURCES_DIR,
    output_dir: pathlib.Path = DEFAULT_OUTPUT_DIR,
    verify_iiif: bool = False,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    db_path = output_dir / "manuscripts.sqlite"
    if db_path.exists():
        db_path.unlink()

    if verify_iiif:
        sample_urls = [
            "https://viewer.cbl.ie/viewer/api/v1/records/BP_I_f_24/manifest/",
            "https://viewer.cbl.ie/viewer/api/v1/records/BP_II_f_57/manifest/",
            "https://viewer.cbl.ie/viewer/api/v1/records/BP_III_f_8/manifest/",
            LAKE_NT_IIIF,
            BM_A_NT_IIIF,
            CAM_D_V1_IIIF,
            MOSUL_NT_IIIF,
        ]
        verify_sample_iiif_live(sample_urls)

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.executescript(load_pack_schema("manuscripts"))

    # 1. Sources
    for s in SOURCES:
        assert_manuscripts_pack_license(s["license"], s["id"])
        assert_no_blocked_source(f"{s['id']} {s['url']} {s['license_statement']}", s["id"])
        conn.execute(
            "INSERT INTO source(id, title, edition, url, license, license_url, license_statement, credit) "
            "VALUES (:id, :title, :edition, :url, :license, :license_url, :license_statement, :credit)",
            s,
        )

    # 2. Manuscripts catalog
    for m in MANUSCRIPTS_CATALOG:
        assert_safe_tier_a_iiif(m["iiif_manifest_url"], m["id"])
        conn.execute(
            "INSERT INTO manuscripts(id, siglum, ga_or_catalog_id, name, language, script, date_min, date_max, "
            "century_label, text_family, provenance, repository, iiif_manifest_url, iiif_license, "
            "external_viewer_url, transcription_source, summary) "
            "VALUES (:id, :siglum, :ga_or_catalog_id, :name, :language, :script, :date_min, :date_max, "
            ":century_label, :text_family, :provenance, :repository, :iiif_manifest_url, :iiif_license, "
            ":external_viewer_url, :transcription_source, :summary)",
            m,
        )

    # 3. Manuscript folios
    folios = build_folio_rows(sources_dir)
    for frow in folios:
        conn.execute(
            "INSERT INTO manuscript_folios(manuscript_id, folio_label, vk_from, vk_to, canon_from, canon_to, "
            "iiif_manifest_url, canvas_index, iiif_image_service, region_xywh, external_page_url, license) "
            "VALUES (:manuscript_id, :folio_label, :vk_from, :vk_to, :canon_from, :canon_to, "
            ":iiif_manifest_url, :canvas_index, :iiif_image_service, :region_xywh, :external_page_url, :license)",
            frow,
        )

    # 4. Curated NT textual variants (`CC0-1.0`)
    curated_path = DATA_DIR / "curated_nt_variants.jsonl"
    curated_count = 0
    curated_readings = 0
    for line in curated_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        v = json.loads(line)
        curated_count += 1
        conn.execute(
            "INSERT INTO variant_units(id, vk, vk_end, canon, layer, word_ord_start, word_ord_end, "
            "significance, category, scribal_cause, title, educational_note, source, license) "
            "VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, 'andcross-tc-curated', 'CC0-1.0')",
            (
                v["id"], v["vk"], v.get("vk_end"), v["canon"], v["layer"],
                v["significance"], v["category"], v["scribal_cause"],
                v["title"], v["educational_note"],
            ),
        )
        for r_ord, r in enumerate(v["readings"], 1):
            curated_readings += 1
            conn.execute(
                "INSERT INTO variant_readings(id, unit_id, ord, reading_orig, reading_translit, reading_gloss, "
                "witness_summary, witnesses_json, editions_json, earliest_century, is_critical_preferred) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"{v['id']}:r{r_ord}", v["id"], r_ord,
                    r["reading_orig"], r.get("reading_translit", ""),
                    r["reading_gloss"], r["witness_summary"],
                    json.dumps(r["witnesses"], ensure_ascii=False),
                    json.dumps(r["editions"], ensure_ascii=False),
                    r["earliest_century"], r["is_critical_preferred"],
                ),
            )

    # 5. Automated 5-family NT variant matrix (`CC-BY-4.0`)
    editions = {
        "SR": load_cntr_edition(sources_dir / "SR" / "SR.txt"),
        "SBLGNT": load_sblgnt(sources_dir / "SBLGNT"),
        "Tischendorf": load_tischendorf(sources_dir / "tischendorf-data"),
        "RP": load_rp_byz(sources_dir / "RP"),
        "KJTR": load_cntr_edition(sources_dir / "KJTR" / "KJTR.txt"),
    }
    nt5_units, nt5_readings, nt5_stats = compute_nt5_variants(editions)
    conn.executemany(
        "INSERT INTO variant_units(id, vk, vk_end, canon, layer, word_ord_start, word_ord_end, "
        "significance, category, scribal_cause, title, educational_note, source, license) "
        "VALUES (:id, :vk, :vk_end, :canon, :layer, :word_ord_start, :word_ord_end, "
        ":significance, :category, :scribal_cause, :title, :educational_note, :source, :license)",
        nt5_units,
    )
    conn.executemany(
        "INSERT INTO variant_readings(id, unit_id, ord, reading_orig, reading_translit, reading_gloss, "
        "witness_summary, witnesses_json, editions_json, earliest_century, is_critical_preferred) "
        "VALUES (:id, :unit_id, :ord, :reading_orig, :reading_translit, :reading_gloss, "
        ":witness_summary, :witnesses_json, :editions_json, :earliest_century, :is_critical_preferred)",
        nt5_readings,
    )

    # 6. STEPBible TAHOT Hebrew OT apparatus (`CC-BY-4.0`)
    tahot_units, tahot_readings, tahot_stats = parse_tahot_variants(sources_dir / "tahot")
    conn.executemany(
        "INSERT INTO variant_units(id, vk, vk_end, canon, layer, word_ord_start, word_ord_end, "
        "significance, category, scribal_cause, title, educational_note, source, license) "
        "VALUES (:id, :vk, :vk_end, :canon, :layer, :word_ord_start, :word_ord_end, "
        ":significance, :category, :scribal_cause, :title, :educational_note, :source, :license)",
        tahot_units,
    )
    conn.executemany(
        "INSERT INTO variant_readings(id, unit_id, ord, reading_orig, reading_translit, reading_gloss, "
        "witness_summary, witnesses_json, editions_json, earliest_century, is_critical_preferred) "
        "VALUES (:id, :unit_id, :ord, :reading_orig, :reading_translit, :reading_gloss, "
        ":witness_summary, :witnesses_json, :editions_json, :earliest_century, :is_critical_preferred)",
        tahot_readings,
    )

    # 7. Canon Journey (`CC0-1.0`)
    cj_path = DATA_DIR / "canon_journey.jsonl"
    cj_count = 0
    for line in cj_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        cj_count += 1
        conn.execute(
            "INSERT INTO canon_journey(book_osis, testament, original_lang, composed_range, earliest_ms_id, "
            "earliest_ms_note, canon_attestations_json, transmission_chain_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                c["book_osis"], c["testament"], c["original_lang"], c["composed_range"],
                c["earliest_ms_id"], c["earliest_ms_note"],
                json.dumps(c["canon_attestations"], ensure_ascii=False),
                json.dumps(c["transmission_chain"], ensure_ascii=False),
            ),
        )

    # 8. Metadata
    built_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    total_units = curated_count + len(nt5_units) + len(tahot_units)
    total_readings = curated_readings + len(nt5_readings) + len(tahot_readings)
    meta_rows = {
        "schemaVersion": str(SCHEMA_VERSION),
        "packId": "app-pack:manuscripts",
        "builtAt": built_at,
        "licensePolicy": "CC0-1.0 / PD / CC-BY-4.0 ONLY (zero CC-BY-SA, zero NC/ND/ARR)",
        "manuscriptsCount": str(len(MANUSCRIPTS_CATALOG)),
        "foliosCount": str(len(folios)),
        "variantUnitsCount": str(total_units),
        "variantReadingsCount": str(total_readings),
        "curatedNtVariantsCount": str(curated_count),
        "nt5MatrixUnitsCount": str(len(nt5_units)),
        "tahotOtUnitsCount": str(len(tahot_units)),
        "canonJourneyCount": str(cj_count),
    }
    for k, v in meta_rows.items():
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", (k, v))

    conn.commit()
    audit_manuscripts_db(conn)
    conn.execute("VACUUM")
    conn.execute("ANALYZE")
    conn.commit()
    conn.close()

    # Compress to .xz
    xz_path = output_dir / "manuscripts.sqlite.xz"
    raw_bytes = db_path.read_bytes()
    xz_bytes = lzma.compress(raw_bytes, preset=6)
    xz_path.write_bytes(xz_bytes)

    manifest = {
        "pack_id": "app-pack:manuscripts",
        "schema_version": SCHEMA_VERSION,
        "built_at": built_at,
        "tier": "on-demand",
        "license_kind": "mixed-open",
        "allowed_licenses": sorted(ALLOWED_MANUSCRIPTS_LICENSES),
        "sqlite_file": db_path.name,
        "sqlite_bytes": len(raw_bytes),
        "sqlite_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "xz_file": xz_path.name,
        "xz_bytes": len(xz_bytes),
        "xz_sha256": hashlib.sha256(xz_bytes).hexdigest(),
        "counts": {
            "sources": len(SOURCES),
            "manuscripts": len(MANUSCRIPTS_CATALOG),
            "manuscript_folios": len(folios),
            "variant_units": total_units,
            "variant_readings": total_readings,
            "curated_nt_variants": curated_count,
            "nt5_matrix_units": len(nt5_units),
            "tahot_ot_units": len(tahot_units),
            "canon_journey": cj_count,
        },
        "nt5_stats": nt5_stats,
        "tahot_stats": tahot_stats,
        "edition_verse_counts": {k: len(v) for k, v in editions.items()},
    }
    (output_dir / "manuscripts.manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build app-pack:manuscripts (Wave 1A)")
    ap.add_argument("--sources", type=pathlib.Path, default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUTPUT_DIR)
    ap.add_argument("--verify-iiif", action="store_true", help="Verify HTTP 200 on sample Tier A IIIF manifests")
    args = ap.parse_args(argv)
    manifest = build_manuscripts_pack(args.sources, args.out, verify_iiif=args.verify_iiif)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
