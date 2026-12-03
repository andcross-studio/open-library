# Publishing Public Domain Bibles, Reference Materials & Restoration Ledgers (GitHub Releases)

> **Policy:** Git tracks compact plain-text code, schemas, manifests, and small canonical tables (`< 5 MiB` per file). Full Bible corpora, multi-volume reference bundles, SQLite/compressed packs, and bulk restoration archives are published as deterministic **GitHub Release** `.tar.gz` assets with embedded `MANIFEST.json`, `NOTICE.txt`, and `SHA256SUMS.txt`—never committed as large binaries to Git.

---

## 1. Strict License Bucket Isolation

Every GitHub Release built by [`scripts/export_open_release.py`](../scripts/export_open_release.py) separates assets into **distinct, non-overlapping archives** by `(category, license_bucket)` so Share-Alike or attribution terms never contaminate pure Public Domain / `CC0-1.0` releases:

| Bucket | Archive Suffix | Allowed Licenses | Rules |
|---|---|---|---|
| **Public Domain / CC0** | `*-cc0-pd.tar.gz` | `Public Domain`, `PD`, `CC0-1.0` | Zero restrictions; zero upstream `CC BY` or `CC BY-SA` contamination. |
| **Permissive Attribution** | `*-cc-by.tar.gz` | `CC BY 4.0`, `CC BY 3.0`, `Apache-2.0`, `MIT` | Commercial-clean; `NOTICE.txt` aggregates every required upstream attribution. |
| **Isolated Share-Alike** | `*-cc-by-sa.tar.gz` | `CC BY-SA 4.0` | Commercial-clean; strictly isolated in its own archive so derivatives remain scoped. |

### Hard Rejection Gates

`scripts/export_open_release.py` fails loudly (`ReleaseGuardError`) on:
- Any `NC` (Non-Commercial), `ND` (No-Derivatives), `All Rights Reserved` (`ARR`), `GPL`, `GFDL`, `OpenRAIL`, or unrecognized license.
- Any item flagged `private: true`, `copyrighted: true`, `redistributable: false`, or matching a proprietary modern Bible edition code.
- Any attempt to place a `CC BY` or `CC BY-SA` item inside a `cc0-pd` bucket (or any cross-bucket mismatch).
- Any `CC BY` or `CC BY-SA` item missing required attribution text.
- Any `*.corrections.jsonl` restoration ledger that fails validation against [`cc0/restoration/restoration_ledger.py`](../cc0/restoration/restoration_ledger.py).

---

## 2. Release Categories

### A. Clean Public Domain & Open-Licensed Bibles (`category: "bible"`)
- **English PD/CC0:** Berean Standard Bible (`BSB`, CC0), Majority Standard Bible (`MSB`, CC0), World English Bible (`WEB`, PD), King James Version (`KJV` 1769, PD outside UK Crown Patent), Brenton Septuagint (`1851`, PD), American Standard Version (`ASV` 1901, PD).
- **Original Languages:** Mosul 1891 Syriac Peshitta NT (`CC0-1.0`, committed at [`data/scripture/peshitta-nt-mosul1891.tsv`](../data/scripture/peshitta-nt-mosul1891.tsv)), Clementine Vulgate (`PD`), STEPBible TAHOT/TAGNT (`CC BY 4.0` → `cc-by` archive), Swete Septuagint morphology (`CC BY-SA 4.0` → isolated `cc-by-sa` archive).
- **World-Language Bibles (16 clean Tier 1 languages):** Built via [`cc0/pipelines/world-bibles/ingest_world_bibles.py`](../cc0/pipelines/world-bibles/ingest_world_bibles.py) per [`docs/world-bibles-catalog.md`](world-bibles-catalog.md):
  - `cc0-pd`: `es-rv1909`, `es-torres1884`, `de-luther1912`, `de-allioli1839`, `fr-lsg1910`, `zh-hans-cuv`, `zh-hant-cuv`, `ar-vd`, `ru-synodal`, `it-riveduta1927`, `nl-sv1917`, `nl-canisius1939`, `vi-cadman1934`, `pl-wujek1911`, `uk-kulish1905`
  - `cc-by`: `es-pddpt` (`CC BY 4.0`), `de-schlachter1951` (`CC BY 4.0`), `pt-blivre` (`CC BY 3.0 BR`)
  - `cc-by-sa` *(isolated)*: `fr-ncl`, `pt-onbv`, `sw-neno`, `tl-ulb`, `hi-ocv`

### B. Public Domain Reference Materials (`category: "reference"`)
- **Lexicons:** Jennings 1926 & Payne Smith 1903 Syriac lexicons (`CC0-1.0`), Lewis & Short 1879 / Whitaker's WORDS (`PD`), LiLa Latin Lemma links (`CC BY-SA 4.0` → `cc-by-sa`).
- **Cross-References & Citations:** Treasury of Scripture Knowledge (`PD`), OpenBible.info (`CC BY 4.0` → `cc-by`), patristic Scripture citations (`CC0-1.0`).
- **Word Alignments & Verse Mappings:** Universal Hub-aligned word alignments (`pipelines/word-align/`), KJV/LXX versification tables (`data/scripture/`), poetic lineation ratios (`data/scripture/poetic-structure.tsv`), and Church History chronology (`data/chronology/`).

### C. Classic Car Restoration Ledgers (`category: "restoration"`)
- Per-volume `*.corrections.jsonl` ledgers (all 27 canonical ops validated before packaging) alongside optional companion `corrections-note.md` editorial introductions (`CC0-1.0`). See [`cc0/restoration/SCHEMA.md`](../cc0/restoration/SCHEMA.md).

---

## 3. Building & Verifying a Release

### Quick Export of Committed Repository Datasets

```bash
python3 -I scripts/export_open_release.py export \
  --tag v2026.12.0 \
  --from-repo \
  --out dist/v2026.12.0

python3 -I scripts/export_open_release.py verify dist/v2026.12.0
```

### Full Multi-Bucket Export Using a Release Spec JSON

Create a release spec JSON (outside Git or in a scratch directory):

```json
{
  "items": [
    {
      "id": "es-rv1909",
      "category": "bible",
      "title": "Spanish Reina-Valera 1909 (USFM)",
      "language": "es",
      "license": "Public Domain",
      "path": "/path/to/builds/es-rv1909.points.jsonl"
    },
    {
      "id": "es-pddpt",
      "category": "bible",
      "title": "Spanish Palabra de Dios para ti (2020)",
      "language": "es",
      "license": "CC BY 4.0",
      "attribution": "Asociacion Biblica Latinoamericana (CC BY 4.0)",
      "path": "/path/to/builds/es-pddpt.points.jsonl"
    },
    {
      "id": "sw-neno",
      "category": "bible",
      "title": "Swahili Open Neno (2015)",
      "language": "sw",
      "license": "CC BY-SA 4.0",
      "attribution": "Biblica, Inc. (CC BY-SA 4.0)",
      "path": "/path/to/builds/sw-neno.points.jsonl"
    },
    {
      "id": "anf01-restoration",
      "category": "restoration",
      "title": "Ante-Nicene Fathers Vol. I Restoration Ledger",
      "language": "en",
      "license": "CC0-1.0",
      "path": "/path/to/ledgers/anf01.corrections.jsonl",
      "note_path": "/path/to/ledgers/corrections-note.md"
    }
  ]
}
```

Build, verify, and upload to GitHub Releases:

```bash
# 1. Build deterministic license-isolated archives into git-ignored dist/
python3 -I scripts/export_open_release.py export \
  --tag v2026.12.0 \
  --from-repo \
  --spec /path/to/release-spec.json \
  --out dist/v2026.12.0

# 2. Verify SHA256SUMS.txt, inner file hashes, and zero cross-bucket mixing
python3 -I scripts/export_open_release.py verify dist/v2026.12.0
(cd dist/v2026.12.0 && sha256sum -c SHA256SUMS.txt)

# 3. Publish to GitHub Releases (never commit dist/ to git)
gh release create v2026.12.0 dist/v2026.12.0/* \
  --title "Open Library v2026.12.0" \
  --notes-file dist/v2026.12.0/release-manifest.json
```

Every archive contains:
- `MANIFEST.json` — machine-readable `andcross-open-release/1` inventory with exact per-file SHA-256 checksums, byte sizes, and license tags.
- `NOTICE.txt` — human-readable bucket license statement and aggregated upstream attributions.
- `files/<id>/...` — deterministic (`mtime=0`, sorted) payload files.

## Browse historical text in Git

[December 2026 historic editions](../cc0/editions/december-2026/) contains the
plain JSONL editions of Matthew Henry, John Wesley, and the four DocSouth
accounts, with source metadata and links to the EEBO, interlinear, and OCR
downloads.
