# `cc0/pipelines/pre800-wave3`

SHA-256-pinned fetcher, parser, and deterministic emitter for **Wave 3 pre-800s early Christian writings** (`CC0-1.0`) — strictly **Worldwide Public Domain** (US publication ≤ 1930 **and** translator/editor death ≤ 1955; zero NC/ND) plus strictly isolated **CC BY-SA 4.0** digital editions (`First1KGreek`, English Wikisource).

## Outputs & License Isolation

| Collection | Resource ID | License Key | Contents |
|---|---|---|---|
| `early_christian` | `fathers:patristic-wave3-pd` | `pd-patristic` | *Odes of Solomon* (40 Odes, Harris 1909), Bede *Ecclesiastical History* (Sellar 1907), John of Damascus *On Holy Images* & *Assumption* (Allies 1898), *Rule of St. Benedict* (Verheyen 1902), Boethius *Theological Tractates* & *Consolation* (Stewart & Rand 1918; James 1897), Pseudo-Dionysius complete (Parker 1897–99; Rolt 1920), Cyril of Alexandria (*That Christ is One*, *Scholia*, *Five Tomes Against Nestorius*, *Commentary on John* Bks 1–12, *Commentary on Luke* 156 Sermons; Pusey/Randell/Payne Smith), Egeria *Pilgrimage* (McClure & Feltoe 1919), Evagrius Scholasticus *HE* Bks 1–6 (Walford 1846), Cosmas Indicopleustes *Christian Topography* Bks 1–12 (McCrindle 1897), Gregory the Great *Dialogues* Bks 1–4 (Gardner 1911), Salvian *On the Government of God* Bks 1–8 (Sanford 1930), Possidius *Life of St. Augustine* (Weiskotten 1919) |
| `early_christian` | `fathers:patristic-wave3-cc-by-sa` | `patristic-cc-by-sa` | Pseudo-Macarius, *Fifty Spiritual Homilies* (tr. A. J. Mason 1921, proofread English Wikisource edition — isolated CC BY-SA 4.0) |
| `early_christian_orig` | `fathers:wave3-orig-latin-pd` | `pd-patristic` | Bede *Historia Ecclesiastica* (Bks I–V + Preface), *Regula Sancti Benedicti*, Boethius *Opuscula Sacra* & *Consolatio Philosophiae* (Stewart & Rand 1918), Isidore of Seville *Etymologiae* (complete Books I–XX, Lindsay 1911) |
| `early_christian_orig` | `fathers:wave3-orig-greek-cc-by-sa` | `patristic-cc-by-sa` | *Epistle to Diognetus* (`tlg0646.tlg004`, Lake 1913) and Clement of Alexandria *Eclogae Propheticae* (`tlg0555.tlg005`, Stählin 1909) from OpenGreekAndLatin `First1KGreek` — isolated CC BY-SA 4.0 |

## Scan-Only Cloud GPU OCR Queue (`ocr-queue.json`)

Volumes without clean born-digital text (or requiring layout-aware multi-language OCR) are pinned with verified Archive.org PDF URLs and SHA-256 checksums in [`ocr-queue.json`](ocr-queue.json).

## Usage

```bash
# Offline manifest & license validation (no network)
python3 -I cc0/pipelines/pre800-wave3/fetch_wave3.py --check

# Download & SHA-256 verify all pinned files outside git
python3 -I cc0/pipelines/pre800-wave3/fetch_wave3.py --cache-dir "$ANDCROSS_WAVE3_SOURCES"

# Build deterministic JSONL.gz points files + optional andcross-book/1 export + report
python3 -I cc0/pipelines/pre800-wave3/build_wave3.py \
  --cache-dir "$ANDCROSS_WAVE3_SOURCES" \
  --out-dir "$ANDCROSS_WAVE3_INPUTS" \
  --book-out "$ANDCROSS_WAVE3_INPUTS/patristic-wave3.book.jsonl.gz" \
  --report "$ANDCROSS_WAVE3_INPUTS/wave3.report.json"

# Offline unit & integration tests
python3 -I -m unittest discover -s cc0/pipelines/pre800-wave3 -p 'test_*.py' -v
```
