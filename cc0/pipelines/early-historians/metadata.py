#!/usr/bin/env python3
"""Standardized Witness Metadata catalog and validation for cc0/pipelines/early-historians.

Strictly enforces the iOS-approved witness taxonomy so Jewish, Greco-Roman, pagan
polemic, and late-antique secular historians are NEVER labeled as Church Fathers
or `proto-orthodox`, and strictly isolates `classical-cc-by-sa` (PerseusDL /
First1KGreek TEI) from pure `pd-classical` resources.

Python 3.9+ standard library only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

VALID_CATEGORIES: Tuple[str, ...] = (
    "jewish-witness",
    "classical-witness",
    "pagan-polemic",
    "secular-history",
)

VALID_TRADITIONS: Tuple[str, ...] = (
    "second-temple-jewish",
    "greco-roman-pagan",
    "imperial-pagan",
    "neoplatonist-pagan",
    "late-antique-secular-christian",
)

VALID_AGE_IDS: Tuple[str, ...] = (
    "pre-nicaea",
    "post-nicaea",
)

VALID_LICENSES: Tuple[str, ...] = (
    "pd-classical",
    "classical-cc-by-sa",
)

CATEGORY_BADGE: Dict[str, str] = {
    "jewish-witness": "Jewish Witness",
    "classical-witness": "Classical Witness",
    "pagan-polemic": "Pagan Polemicist",
    "secular-history": "Secular Historian",
}

FORBIDDEN_LABELS = ("church fathers", "proto-orthodox", "nicene", "apostolic fathers")


@dataclass(frozen=True)
class WorkMeta:
    work_id: str
    work_title: str
    author: str
    author_short: str
    category: str
    tradition: str
    age_id: str
    date_start: int
    date_end: int
    century: int
    language_original: str
    wave: str
    resource_en: str
    resource_orig: Optional[str]
    license_en: str = "pd-classical"
    license_orig: Optional[str] = None
    edition_en: str = ""
    edition_orig: str = ""
    source_url_en: str = ""
    source_url_orig: str = ""

    def validate(self) -> None:
        if self.category not in VALID_CATEGORIES:
            raise ValueError(f"{self.work_id}: invalid category {self.category!r}")
        if self.tradition not in VALID_TRADITIONS:
            raise ValueError(f"{self.work_id}: invalid tradition {self.tradition!r}")
        if self.age_id not in VALID_AGE_IDS:
            raise ValueError(f"{self.work_id}: invalid age_id {self.age_id!r}")
        if self.license_en != "pd-classical":
            raise ValueError(f"{self.work_id}: EN work must be pd-classical, got {self.license_en!r}")
        if self.resource_en.startswith("fathers:"):
            raise ValueError(f"{self.work_id}: resource_en must NOT use fathers:* namespace")
        if self.resource_orig:
            if self.resource_orig.startswith("fathers:"):
                raise ValueError(f"{self.work_id}: resource_orig must NOT use fathers:* namespace")
            if self.license_orig not in VALID_LICENSES:
                raise ValueError(f"{self.work_id}: invalid license_orig {self.license_orig!r}")
            if self.resource_orig.endswith("-cc-by-sa") and self.license_orig != "classical-cc-by-sa":
                raise ValueError(f"{self.work_id}: CC BY-SA resource must carry classical-cc-by-sa")
            if self.resource_orig.endswith("-pd") and self.license_orig != "pd-classical":
                raise ValueError(f"{self.work_id}: PD original resource must carry pd-classical")
        low_cat = self.category.lower()
        low_trad = self.tradition.lower()
        for bad in FORBIDDEN_LABELS:
            if bad in low_cat or bad in low_trad:
                raise ValueError(f"{self.work_id}: forbidden patristic label {bad!r}")


RESOURCE_TITLES: Dict[str, str] = {
    # Wave A (P0) English Worldwide PD
    "history:josephus": "Flavius Josephus — Complete Works (Whiston 1737)",
    "history:philo": "Philo of Alexandria — Works (Yonge 1854–1855)",
    "history:tacitus": "Tacitus — Annals, Histories, Agricola, and Germania (Church & Brodribb)",
    "history:pliny": "Pliny the Younger — Letters (Melmoth–Bosanquet 1878)",
    "history:suetonius": "Suetonius — Lives of the Twelve Caesars (Thomson–Forester)",
    "history:origo-constantini": "Anonymus Valesianus — Origo Constantini Imperatoris",
    "history:pseudepigrapha-charles": "Second Temple Jewish Pseudepigrapha (R. H. Charles, 1913)",
    "history:julian": "Emperor Julian — Against the Galilaeans, Letters, Misopogon, Caesars, and Orations (Wright 1913–1923)",
    "history:ammianus": "Ammianus Marcellinus — Res Gestae (Yonge 1862)",
    # Wave B quick-wins English Worldwide PD
    "history:lucian": "Lucian of Samosata — Passing of Peregrinus and Alexander (Fowler 1905)",
    "history:marcus-aurelius": "Marcus Aurelius — Meditations (Casaubon 1634)",
    "history:procopius": "Procopius of Caesarea — History of the Wars and Secret History",
    "history:zosimus": "Zosimus — New History (Green & Chaplin 1814)",
    "history:eutropius": "Eutropius — Breviarium ab Urbe Condita (Watson 1853)",
    "history:jordanes": "Jordanes — Getica: Origin and Deeds of the Goths (Mierow 1915)",
    # Original languages (strictly license-isolated, D1-only)
    "history:orig-latin-pd": "Early Non-Christian Historians & Witnesses — Original Latin (Public Domain)",
    "history:orig-greek-cc-by-sa": "Early Non-Christian Historians & Witnesses — Original Greek (PerseusDL & First1KGreek, CC BY-SA 4.0)",
}

RESOURCE_AUTHORS: Dict[str, Tuple[str, str]] = {
    "history:josephus": ("Flavius Josephus", "Josephus"),
    "history:philo": ("Philo of Alexandria", "Philo"),
    "history:tacitus": ("Tacitus", "Tacitus"),
    "history:pliny": ("Pliny the Younger", "Pliny"),
    "history:suetonius": ("Suetonius", "Suetonius"),
    "history:origo-constantini": ("Anonymus Valesianus", "Origo Constantini"),
    "history:pseudepigrapha-charles": ("Second Temple Jewish Pseudepigrapha (ed. R. H. Charles)", "Pseudepigrapha"),
    "history:julian": ("Emperor Julian", "Julian"),
    "history:ammianus": ("Ammianus Marcellinus", "Ammianus"),
    "history:lucian": ("Lucian of Samosata", "Lucian"),
    "history:marcus-aurelius": ("Marcus Aurelius", "Marcus Aurelius"),
    "history:procopius": ("Procopius of Caesarea", "Procopius"),
    "history:zosimus": ("Zosimus", "Zosimus"),
    "history:eutropius": ("Eutropius", "Eutropius"),
    "history:jordanes": ("Jordanes", "Jordanes"),
    "history:orig-latin-pd": ("Classical & Late Antique Latin Historians", "Latin Witnesses"),
    "history:orig-greek-cc-by-sa": ("Jewish & Greco-Roman Greek Historians", "Greek Witnesses"),
}


# Philo 45 treatises (EJW book1..book45 -> canonical work_id, title, First1KGreek tlg0018 id if paired)
PHILO_TREATISES: List[Tuple[int, str, str, Optional[str], Optional[int]]] = [
    # (ejw_book_num, slug, title, tlg_work_or_None, tlg_book_num_if_multibook)
    (1, "de-opificio-mundi", "On the Creation (De Opificio Mundi)", "tlg001", None),
    (2, "legum-allegoriae-1", "Allegorical Interpretation, Book I (Legum Allegoriae I)", "tlg002", 1),
    (3, "legum-allegoriae-2", "Allegorical Interpretation, Book II (Legum Allegoriae II)", "tlg002", 2),
    (4, "legum-allegoriae-3", "Allegorical Interpretation, Book III (Legum Allegoriae III)", "tlg002", 3),
    (5, "de-cherubim", "On the Cherubim (De Cherubim)", "tlg003", None),
    (6, "de-sacrificiis", "On the Birth of Abel and the Sacrifices (De Sacrificiis)", "tlg004", None),
    (7, "quod-deterius", "That the Worse Is Wont to Attack the Better (Quod Deterius)", "tlg005", None),
    (8, "de-posteritate-caini", "On the Posterity of Cain and His Exile (De Posteritate Caini)", "tlg006", None),
    (9, "de-gigantibus", "On the Giants (De Gigantibus)", "tlg007", None),
    (10, "quod-deus-sit-immutabilis", "On the Unchangeableness of God (Quod Deus Sit Immutabilis)", "tlg008", None),
    (11, "de-agricultura", "On Husbandry (De Agricultura)", "tlg009", None),
    (12, "de-plantatione", "Concerning Noah's Work as a Planter (De Plantatione)", "tlg010", None),
    (13, "de-ebrietate", "On Drunkenness (De Ebrietate)", "tlg011", None),
    (14, "de-sobrietate", "On Sobriety (De Sobrietate)", "tlg012", None),
    (15, "de-confusione-linguarum", "On the Confusion of Tongues (De Confusione Linguarum)", "tlg013", None),
    (16, "de-migratione-abrahami", "On the Migration of Abraham (De Migratione Abrahami)", "tlg014", None),
    (17, "quis-rerum-divinarum-heres", "Who Is the Heir of Divine Things? (Quis Rerum Divinarum Heres)", "tlg015", None),
    (18, "de-congressu", "On Mating with the Preliminary Studies (De Congressu)", "tlg016", None),
    (19, "de-fuga-et-inventione", "On Flight and Finding (De Fuga et Inventione)", "tlg017", None),
    (20, "de-mutatione-nominum", "On the Change of Names (De Mutatione Nominum)", "tlg018", None),
    (21, "de-somniis", "On Dreams (De Somniis I–II)", "tlg019", None),
    (22, "de-abrahamo", "On Abraham (De Abrahamo)", "tlg020", None),
    (23, "de-iosepho", "On Joseph (De Iosepho)", "tlg021", None),
    (24, "de-vita-mosis-1", "On the Life of Moses, Book I (De Vita Mosis I)", "tlg022", 1),
    (25, "de-vita-mosis-2", "On the Life of Moses, Book II (De Vita Mosis II)", "tlg022", 2),
    (26, "de-decalogo", "On the Decalogue (De Decalogo)", "tlg023", None),
    (27, "de-specialibus-legibus-1", "On the Special Laws, Book I (De Specialibus Legibus I)", "tlg024", 1),
    (28, "de-specialibus-legibus-2", "On the Special Laws, Book II (De Specialibus Legibus II)", "tlg024", 2),
    (29, "de-specialibus-legibus-3", "On the Special Laws, Book III (De Specialibus Legibus III)", "tlg024", 3),
    (30, "de-specialibus-legibus-4", "On the Special Laws, Book IV (De Specialibus Legibus IV)", "tlg024", 4),
    (31, "de-virtutibus", "On the Virtues (De Virtutibus)", "tlg025", None),
    (32, "de-praemiis-et-poenis", "On Rewards and Punishments (De Praemiis et Poenis)", "tlg026", None),
    (33, "quod-omnis-probus-liber-sit", "Every Good Man Is Free (Quod Omnis Probus Liber Sit)", "tlg027", None),
    (34, "de-vita-contemplativa", "On the Contemplative Life (De Vita Contemplativa)", "tlg028", None),
    (35, "de-aeternitate-mundi", "On the Eternity of the World (De Aeternitate Mundi)", "tlg029", None),
    (36, "in-flaccum", "Flaccus (In Flaccum)", "tlg030", None),
    (37, "hypothetica", "Hypothetica: Apology for the Jews", None, None),
    (38, "de-providentia-1", "On Providence, Fragment I (De Providentia)", None, None),
    (39, "de-providentia-2", "On Providence, Fragment II (De Providentia)", None, None),
    (40, "legatio-ad-gaium", "On the Embassy to Gaius (Legatio ad Gaium)", "tlg031", None),
    (41, "quaestiones-in-genesim-1", "Questions and Answers on Genesis, Book I", None, None),
    (42, "quaestiones-in-genesim-2", "Questions and Answers on Genesis, Book II", None, None),
    (43, "quaestiones-in-genesim-3", "Questions and Answers on Genesis, Book III", None, None),
    (44, "de-mundo", "Concerning the World (De Mundo)", None, None),
    (45, "fragments", "Fragments of Philo", None, None),
]


def build_work_catalog() -> Dict[str, WorkMeta]:
    works: List[WorkMeta] = [
        # --- 1. Flavius Josephus (Wave A) ---
        WorkMeta(
            work_id="josephus/antiquities-of-the-jews",
            work_title="Antiquities of the Jews",
            author="Flavius Josephus",
            author_short="Josephus",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=93,
            date_end=94,
            century=1,
            language_original="grc",
            wave="A",
            resource_en="history:josephus",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="William Whiston (1737), Project Gutenberg #2848",
            edition_orig="Benedikt Niese (1885–1895), PerseusDL tlg0526.tlg001 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/2848",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0526/tlg001",
        ),
        WorkMeta(
            work_id="josephus/the-jewish-war",
            work_title="The Jewish War",
            author="Flavius Josephus",
            author_short="Josephus",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=75,
            date_end=79,
            century=1,
            language_original="grc",
            wave="A",
            resource_en="history:josephus",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="William Whiston (1737), Project Gutenberg #2850",
            edition_orig="Benedikt Niese (1894), PerseusDL tlg0526.tlg004 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/2850",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0526/tlg004",
        ),
        WorkMeta(
            work_id="josephus/against-apion",
            work_title="Against Apion",
            author="Flavius Josephus",
            author_short="Josephus",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=94,
            date_end=97,
            century=1,
            language_original="grc",
            wave="A",
            resource_en="history:josephus",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="William Whiston (1737), Project Gutenberg #2849",
            edition_orig="Benedikt Niese (1889), PerseusDL tlg0526.tlg003 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/2849",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0526/tlg003",
        ),
        WorkMeta(
            work_id="josephus/life",
            work_title="The Life of Flavius Josephus",
            author="Flavius Josephus",
            author_short="Josephus",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=94,
            date_end=99,
            century=1,
            language_original="grc",
            wave="A",
            resource_en="history:josephus",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="William Whiston (1737), Project Gutenberg #2846",
            edition_orig="Benedikt Niese (1890), PerseusDL tlg0526.tlg002 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/2846",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0526/tlg002",
        ),
        # --- 3. Tacitus (Wave A) ---
        WorkMeta(
            work_id="tacitus/annals",
            work_title="Annals",
            author="Tacitus",
            author_short="Tacitus",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=115,
            date_end=117,
            century=2,
            language_original="la",
            wave="A",
            resource_en="history:tacitus",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="Alfred John Church & William Jackson Brodribb (1876)",
            edition_orig="Tacitus, Annales (The Latin Library, PD)",
            source_url_en="https://classics.mit.edu/Tacitus/annals.mb.txt",
            source_url_orig="https://www.thelatinlibrary.com/tac.html",
        ),
        WorkMeta(
            work_id="tacitus/histories",
            work_title="Histories",
            author="Tacitus",
            author_short="Tacitus",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=105,
            date_end=109,
            century=2,
            language_original="la",
            wave="A",
            resource_en="history:tacitus",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="Alfred John Church & William Jackson Brodribb (1864/1888)",
            edition_orig="Tacitus, Historiae (The Latin Library, PD)",
            source_url_en="https://classics.mit.edu/Tacitus/histories.mb.txt",
            source_url_orig="https://www.thelatinlibrary.com/tac.html",
        ),
        WorkMeta(
            work_id="tacitus/agricola",
            work_title="Agricola",
            author="Tacitus",
            author_short="Tacitus",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=98,
            date_end=98,
            century=1,
            language_original="la",
            wave="A",
            resource_en="history:tacitus",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="Alfred John Church & William Jackson Brodribb (1877), PG #7524",
            edition_orig="Tacitus, De Vita Iulii Agricolae (The Latin Library, PD)",
            source_url_en="https://www.gutenberg.org/ebooks/7524",
            source_url_orig="https://www.thelatinlibrary.com/tacitus/tac.agri.shtml",
        ),
        WorkMeta(
            work_id="tacitus/germania",
            work_title="Germania",
            author="Tacitus",
            author_short="Tacitus",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=98,
            date_end=98,
            century=1,
            language_original="la",
            wave="A",
            resource_en="history:tacitus",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="Alfred John Church & William Jackson Brodribb (1877), PG #7524",
            edition_orig="Tacitus, De Origine et Situ Germanorum (The Latin Library, PD)",
            source_url_en="https://www.gutenberg.org/ebooks/7524",
            source_url_orig="https://www.thelatinlibrary.com/tacitus/tac.ger.shtml",
        ),
        # --- 4. Pliny the Younger (Wave A) ---
        WorkMeta(
            work_id="pliny/letters",
            work_title="Letters (Epistulae)",
            author="Pliny the Younger",
            author_short="Pliny",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=97,
            date_end=112,
            century=2,
            language_original="la",
            wave="A",
            resource_en="history:pliny",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="William Melmoth, rev. F. C. T. Bosanquet (1878), PG #2811",
            edition_orig="Pliny the Younger, Epistulae Books I–X (The Latin Library, PD)",
            source_url_en="https://www.gutenberg.org/ebooks/2811",
            source_url_orig="https://www.thelatinlibrary.com/pliny.html",
        ),
        # --- 5. Suetonius (Wave A) ---
        WorkMeta(
            work_id="suetonius/lives-of-the-twelve-caesars",
            work_title="Lives of the Twelve Caesars",
            author="Suetonius",
            author_short="Suetonius",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=119,
            date_end=122,
            century=2,
            language_original="la",
            wave="A",
            resource_en="history:suetonius",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="Alexander Thomson, rev. T. Forester (1855/1890), PG #6400",
            edition_orig="Suetonius, De Vita Caesarum (The Latin Library, PD)",
            source_url_en="https://www.gutenberg.org/ebooks/6400",
            source_url_orig="https://www.thelatinlibrary.com/suet.html",
        ),
        # --- 6. Origo Constantini (Wave A) ---
        WorkMeta(
            work_id="anonymus-valesianus/origo-constantini",
            work_title="Origo Constantini Imperatoris (Anonymus Valesianus, Part 1)",
            author="Anonymus Valesianus",
            author_short="Origo Constantini",
            category="secular-history",
            tradition="late-antique-secular-christian",
            age_id="post-nicaea",
            date_start=337,
            date_end=390,
            century=4,
            language_original="la",
            wave="A",
            resource_en="history:origo-constantini",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="J. C. Rolfe (1939, Loeb Vol. III, verified unrenewed US PD via LacusCurtius)",
            edition_orig="Theodor Mommsen (1892, MGH), Excerpta Valesiana I (The Latin Library, PD)",
            source_url_en="https://penelope.uchicago.edu/Thayer/E/Roman/Texts/Excerpta_Valesiana/1*.html",
            source_url_orig="https://www.thelatinlibrary.com/valesianus1.html",
        ),
        # --- 7. Second Temple Jewish Pseudepigrapha (R. H. Charles 1913, Wave A) ---
        WorkMeta(
            work_id="pseudepigrapha/1-enoch",
            work_title="1 Enoch (The Ethiopic Book of Enoch)",
            author="Second Temple Jewish Pseudepigrapha (tr. R. H. Charles)",
            author_short="1 Enoch",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=-200,
            date_end=50,
            century=1,
            language_original="gez",
            wave="A",
            resource_en="history:pseudepigrapha-charles",
            resource_orig=None,
            edition_en="R. H. Charles (1913), Apocrypha and Pseudepigrapha of the OT Vol. II, CCEL PD",
            source_url_en="https://www.ccel.org/c/charles/otpseudepig/enoch/index.htm",
        ),
        WorkMeta(
            work_id="pseudepigrapha/jubilees",
            work_title="The Book of Jubilees",
            author="Second Temple Jewish Pseudepigrapha (tr. R. H. Charles)",
            author_short="Jubilees",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=-160,
            date_end=-100,
            century=1,
            language_original="gez",
            wave="A",
            resource_en="history:pseudepigrapha-charles",
            resource_orig=None,
            edition_en="R. H. Charles (1913), Apocrypha and Pseudepigrapha of the OT Vol. II, CCEL PD",
            source_url_en="https://www.ccel.org/c/charles/otpseudepig/jubilee/index.htm",
        ),
        WorkMeta(
            work_id="pseudepigrapha/2-baruch",
            work_title="2 Baruch (The Syriac Apocalypse of Baruch)",
            author="Second Temple Jewish Pseudepigrapha (tr. R. H. Charles)",
            author_short="2 Baruch",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=70,
            date_end=130,
            century=1,
            language_original="syr",
            wave="A",
            resource_en="history:pseudepigrapha-charles",
            resource_orig=None,
            edition_en="R. H. Charles (1913), Apocrypha and Pseudepigrapha of the OT Vol. II (Clarendon Press)",
            source_url_en="https://archive.org/details/apocryphapseudep02charuoft",
        ),
        WorkMeta(
            work_id="pseudepigrapha/psalms-of-solomon",
            work_title="Psalms of Solomon",
            author="Second Temple Jewish Pseudepigrapha (tr. G. Buchanan Gray in R. H. Charles)",
            author_short="Psalms of Solomon",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=-63,
            date_end=-30,
            century=1,
            language_original="grc",
            wave="A",
            resource_en="history:pseudepigrapha-charles",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="G. Buchanan Gray in R. H. Charles (1913), Apocrypha and Pseudepigrapha of the OT Vol. II (Clarendon Press)",
            edition_orig="H. B. Swete (1894), Psalmi Salomonis, First1KGreek tlg0527.tlg035 (CC BY-SA 4.0)",
            source_url_en="https://archive.org/details/apocryphapseudep02charuoft",
            source_url_orig="https://github.com/OpenGreekAndLatin/First1KGreek/tree/master/data/tlg0527/tlg035",
        ),
        WorkMeta(
            work_id="pseudepigrapha/letter-of-aristeas",
            work_title="The Letter of Aristeas",
            author="Second Temple Jewish Pseudepigrapha (tr. H. T. Andrews in R. H. Charles)",
            author_short="Letter of Aristeas",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=-170,
            date_end=-100,
            century=1,
            language_original="grc",
            wave="A",
            resource_en="history:pseudepigrapha-charles",
            resource_orig=None,
            edition_en="H. T. Andrews in R. H. Charles (1913), Apocrypha and Pseudepigrapha of the OT Vol. II, CCEL PD",
            source_url_en="https://www.ccel.org/c/charles/otpseudepig/aristeas.htm",
        ),
        WorkMeta(
            work_id="pseudepigrapha/assumption-of-moses",
            work_title="The Assumption of Moses (Testament of Moses)",
            author="Second Temple Jewish Pseudepigrapha (tr. R. H. Charles)",
            author_short="Assumption of Moses",
            category="jewish-witness",
            tradition="second-temple-jewish",
            age_id="pre-nicaea",
            date_start=7,
            date_end=30,
            century=1,
            language_original="la",
            wave="A",
            resource_en="history:pseudepigrapha-charles",
            resource_orig=None,
            edition_en="R. H. Charles (1913), Apocrypha and Pseudepigrapha of the OT Vol. II (Clarendon Press)",
            source_url_en="https://archive.org/details/apocryphapseudep02charuoft",
        ),
        # --- 8. Emperor Julian (Wave A) ---
        WorkMeta(
            work_id="julian/against-the-galilaeans",
            work_title="Against the Galilaeans",
            author="Emperor Julian",
            author_short="Julian",
            category="pagan-polemic",
            tradition="imperial-pagan",
            age_id="post-nicaea",
            date_start=362,
            date_end=363,
            century=4,
            language_original="grc",
            wave="A",
            resource_en="history:julian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Wilmer Cave Wright (1923, Loeb Vol. 3), Tertullian Project PD",
            edition_orig="Emperor Julian, Contra Galilaeos, PerseusDL tlg2003.tlg017 (CC BY-SA 4.0)",
            source_url_en="https://www.tertullian.org/fathers/julian_apostate_galileans_1_text.htm",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg2003/tlg017",
        ),
        WorkMeta(
            work_id="julian/letters",
            work_title="Letters of Emperor Julian",
            author="Emperor Julian",
            author_short="Julian",
            category="pagan-polemic",
            tradition="imperial-pagan",
            age_id="post-nicaea",
            date_start=358,
            date_end=363,
            century=4,
            language_original="grc",
            wave="A",
            resource_en="history:julian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Wilmer Cave Wright (1923, Loeb Vol. 3), Tertullian Project PD",
            edition_orig="Emperor Julian, Epistolae, PerseusDL tlg2003.tlg013 (CC BY-SA 4.0)",
            source_url_en="https://www.tertullian.org/fathers/julian_apostate_letters_1_trans.htm",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg2003/tlg013",
        ),
        WorkMeta(
            work_id="julian/misopogon",
            work_title="Misopogon (Beard-Hater)",
            author="Emperor Julian",
            author_short="Julian",
            category="pagan-polemic",
            tradition="imperial-pagan",
            age_id="post-nicaea",
            date_start=363,
            date_end=363,
            century=4,
            language_original="grc",
            wave="A",
            resource_en="history:julian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Wilmer Cave Wright (1913, Loeb Vol. 2), PG #48768",
            edition_orig="Emperor Julian, Misopogon, PerseusDL tlg2003.tlg012 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/48768",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg2003/tlg012",
        ),
        WorkMeta(
            work_id="julian/caesars",
            work_title="The Caesars",
            author="Emperor Julian",
            author_short="Julian",
            category="pagan-polemic",
            tradition="imperial-pagan",
            age_id="post-nicaea",
            date_start=361,
            date_end=362,
            century=4,
            language_original="grc",
            wave="A",
            resource_en="history:julian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Wilmer Cave Wright (1913, Loeb Vol. 2), PG #48768",
            edition_orig="Emperor Julian, Caesars, PerseusDL tlg2003.tlg010 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/48768",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg2003/tlg010",
        ),
        WorkMeta(
            work_id="julian/orations",
            work_title="Orations and Addresses of Emperor Julian",
            author="Emperor Julian",
            author_short="Julian",
            category="pagan-polemic",
            tradition="imperial-pagan",
            age_id="post-nicaea",
            date_start=355,
            date_end=362,
            century=4,
            language_original="grc",
            wave="A",
            resource_en="history:julian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Wilmer Cave Wright (1913, Loeb Vols. 1–2), PG #48664 & #48768",
            edition_orig="Emperor Julian, Orations & Letters to Themistius/Athenians, PerseusDL tlg2003 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/48664",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg2003",
        ),
        # --- 9. Ammianus Marcellinus (Wave A) ---
        WorkMeta(
            work_id="ammianus/res-gestae",
            work_title="Res Gestae (Roman History, Books XIV–XXXI)",
            author="Ammianus Marcellinus",
            author_short="Ammianus",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="post-nicaea",
            date_start=380,
            date_end=392,
            century=4,
            language_original="la",
            wave="A",
            resource_en="history:ammianus",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="C. D. Yonge (1862, Bohn), Project Gutenberg #28587",
            edition_orig="Ammianus Marcellinus, Res Gestae Books XIV–XXXI (The Latin Library, PD)",
            source_url_en="https://www.gutenberg.org/ebooks/28587",
            source_url_orig="https://www.thelatinlibrary.com/ammianus.html",
        ),
        # --- 10. Lucian of Samosata (Wave B quick-win — Fowler 1905 PD!) ---
        WorkMeta(
            work_id="lucian/passing-of-peregrinus",
            work_title="The Death of Peregrine (Passing of Peregrinus)",
            author="Lucian of Samosata",
            author_short="Lucian",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=165,
            date_end=170,
            century=2,
            language_original="grc",
            wave="B",
            resource_en="history:lucian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="H. W. Fowler & F. G. Fowler (1905, Oxford), Works of Lucian Vol. 4, PG #47242",
            edition_orig="Lucian, De Morte Peregrini, PerseusDL tlg0062.tlg042 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/47242",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0062/tlg042",
        ),
        WorkMeta(
            work_id="lucian/alexander-the-false-prophet",
            work_title="Alexander the Oracle-Monger (Alexander the False Prophet)",
            author="Lucian of Samosata",
            author_short="Lucian",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=180,
            date_end=180,
            century=2,
            language_original="grc",
            wave="B",
            resource_en="history:lucian",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="H. W. Fowler & F. G. Fowler (1905, Oxford), Works of Lucian Vol. 2, PG #6585",
            edition_orig="Lucian, Alexander, PerseusDL tlg0062.tlg041 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/6585",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0062/tlg041",
        ),
        # --- 11. Marcus Aurelius (Wave B quick-win) ---
        WorkMeta(
            work_id="marcus-aurelius/meditations",
            work_title="Meditations",
            author="Marcus Aurelius",
            author_short="Marcus Aurelius",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="pre-nicaea",
            date_start=170,
            date_end=180,
            century=2,
            language_original="grc",
            wave="B",
            resource_en="history:marcus-aurelius",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Meric Casaubon (1634), Project Gutenberg #2680",
            edition_orig="Marcus Aurelius, Ta eis heauton, PerseusDL tlg0562.tlg001 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/2680",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg0562/tlg001",
        ),
        # --- 12. Procopius of Caesarea (Wave B quick-win) ---
        WorkMeta(
            work_id="procopius/history-of-the-wars",
            work_title="History of the Wars",
            author="Procopius of Caesarea",
            author_short="Procopius",
            category="secular-history",
            tradition="late-antique-secular-christian",
            age_id="post-nicaea",
            date_start=545,
            date_end=553,
            century=6,
            language_original="grc",
            wave="B",
            resource_en="history:procopius",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="H. B. Dewing (1914–1919, Loeb Vols. 1–3), PG #16764, #16765, #20298",
            edition_orig="Jakob Haury (1905–1913), Procopius De Bellis, PerseusDL tlg4029.tlg001 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/16764",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg4029/tlg001",
        ),
        WorkMeta(
            work_id="procopius/secret-history",
            work_title="Secret History (Anecdota)",
            author="Procopius of Caesarea",
            author_short="Procopius",
            category="secular-history",
            tradition="late-antique-secular-christian",
            age_id="post-nicaea",
            date_start=550,
            date_end=558,
            century=6,
            language_original="grc",
            wave="B",
            resource_en="history:procopius",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Athenian Society (1896), Project Gutenberg #12916",
            edition_orig="Jakob Haury (1906), Procopius Historia Arcana, PerseusDL tlg4029.tlg002 (CC BY-SA 4.0)",
            source_url_en="https://www.gutenberg.org/ebooks/12916",
            source_url_orig="https://github.com/PerseusDL/canonical-greekLit/tree/master/data/tlg4029/tlg002",
        ),
        # --- 13. Zosimus (Wave B quick-win) ---
        WorkMeta(
            work_id="zosimus/new-history",
            work_title="New History (Historia Nova)",
            author="Zosimus",
            author_short="Zosimus",
            category="pagan-polemic",
            tradition="imperial-pagan",
            age_id="post-nicaea",
            date_start=498,
            date_end=518,
            century=6,
            language_original="grc",
            wave="B",
            resource_en="history:zosimus",
            resource_orig="history:orig-greek-cc-by-sa",
            license_orig="classical-cc-by-sa",
            edition_en="Green & Chaplin (1814), Tertullian Project PD",
            edition_orig="Ludwig Mendelssohn (1887), Zosimus Historia Nova, First1KGreek tlg4084.tlg001 (CC BY-SA 4.0)",
            source_url_en="https://www.tertullian.org/fathers/zosimus01_book1.htm",
            source_url_orig="https://github.com/OpenGreekAndLatin/First1KGreek/tree/master/data/tlg4084/tlg001",
        ),
        # --- 14. Eutropius (Wave B quick-win) ---
        WorkMeta(
            work_id="eutropius/breviarium",
            work_title="Breviarium ab Urbe Condita (Abridgement of Roman History)",
            author="Eutropius",
            author_short="Eutropius",
            category="classical-witness",
            tradition="greco-roman-pagan",
            age_id="post-nicaea",
            date_start=369,
            date_end=370,
            century=4,
            language_original="la",
            wave="B",
            resource_en="history:eutropius",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="J. S. Watson (1853, Bohn), Tertullian Project PD",
            edition_orig="Eutropius, Breviarium Books I–X (The Latin Library, PD)",
            source_url_en="https://www.tertullian.org/fathers/eutropius_breviarium_2_text.htm",
            source_url_orig="https://www.thelatinlibrary.com/eutropius.html",
        ),
        # --- 15. Jordanes (Wave B quick-win) ---
        WorkMeta(
            work_id="jordanes/getica",
            work_title="Getica (The Origin and Deeds of the Goths)",
            author="Jordanes",
            author_short="Jordanes",
            category="secular-history",
            tradition="late-antique-secular-christian",
            age_id="post-nicaea",
            date_start=551,
            date_end=551,
            century=6,
            language_original="la",
            wave="B",
            resource_en="history:jordanes",
            resource_orig="history:orig-latin-pd",
            license_orig="pd-classical",
            edition_en="Charles C. Mierow (1915, Princeton), Project Gutenberg #14809",
            edition_orig="Theodor Mommsen (1882, MGH AA 5.1), Jordanes Getica (The Latin Library, PD)",
            source_url_en="https://www.gutenberg.org/ebooks/14809",
            source_url_orig="https://www.thelatinlibrary.com/iordanes1.html",
        ),
    ]

    # Add all 45 Philo of Alexandria treatises
    for book_num, slug, title, tlg_work, _tlg_bk in PHILO_TREATISES:
        has_grc = tlg_work is not None
        works.append(
            WorkMeta(
                work_id=f"philo/{slug}",
                work_title=title,
                author="Philo of Alexandria",
                author_short="Philo",
                category="jewish-witness",
                tradition="second-temple-jewish",
                age_id="pre-nicaea",
                date_start=-20,
                date_end=50,
                century=1,
                language_original="grc",
                wave="A",
                resource_en="history:philo",
                resource_orig="history:orig-greek-cc-by-sa" if has_grc else None,
                license_orig="classical-cc-by-sa" if has_grc else None,
                edition_en="C. D. Yonge (1854–1855, Bohn), Works of Philo Judaeus",
                edition_orig=(
                    f"Leopold Cohn & Paul Wendland (1896–1915), First1KGreek tlg0018.{tlg_work} (CC BY-SA 4.0)"
                    if has_grc
                    else ""
                ),
                source_url_en=f"https://www.earlyjewishwritings.com/text/philo/book{book_num}.html",
                source_url_orig=(
                    f"https://github.com/OpenGreekAndLatin/First1KGreek/tree/master/data/tlg0018/{tlg_work}"
                    if has_grc
                    else ""
                ),
            )
        )

    catalog: Dict[str, WorkMeta] = {}
    for w in works:
        w.validate()
        if w.work_id in catalog:
            raise ValueError(f"duplicate work_id {w.work_id!r}")
        catalog[w.work_id] = w
    return catalog


WORK_CATALOG: Dict[str, WorkMeta] = build_work_catalog()


def format_century_badge(century: int) -> str:
    if century == 1:
        return "1st c."
    if century == 2:
        return "2nd c."
    if century == 3:
        return "3rd c."
    return f"{century}th c."


def format_witness_label(work: WorkMeta, section_ref: str, max_len: int = 200) -> str:
    """Build iOS-approved citation label with witness badge (never Church Fathers)."""
    badge = CATEGORY_BADGE[work.category]
    cent = format_century_badge(work.century)
    base = f"{work.author} [{badge} \u00b7 {cent}] \u00b7 {work.work_title}"
    cand = f"{base} ({section_ref})" if section_ref else base
    if len(cand) <= max_len:
        return cand
    short = f"{work.author_short} [{badge}] \u00b7 {work.work_title} ({section_ref})" if section_ref else base
    if len(short) <= max_len:
        return short
    return short[: max_len - 1].rstrip() + "\u2026"
