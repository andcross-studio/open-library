# `cc0/pipelines/world-bibles`

Deterministic, stdlib-only ingestion pipeline for **Wave 1 World-Language Open-Licensed Bibles** across 16 clean Tier 1 languages (`es`, `de`, `fr`, `pt`, `zh-Hans`, `zh-Hant`, `ar`, `ru`, `it`, `nl`, `sw`, `tl`, `vi`, `hi`, `pl`, `uk`), dedicated to the Public Domain (`CC0-1.0`).

See [`docs/world-bibles-catalog.md`](../../../docs/world-bibles-catalog.md) for the complete forensic license audit, SHA-256 verification matrix, and rejected/held editions log.

## Licensing Gates

- **Allowed licenses ONLY:** `pd` (Public Domain), `cc0` (`CC0-1.0`), `cc-by` (`CC BY 4.0` / `3.0`), and strictly isolated `cc-by-sa` (`CC BY-SA 4.0`, scoped per standalone on-demand Bible pack so Share-Alike never mixes into PD/CC0/CC-BY archives).
- **Strictly rejected:** `CC BY-NC`, `CC BY-ND`, `GPL`, `GFDL`, `All Rights Reserved`, and held languages with unresolved URAA/EU copyright or incomplete upstream text (`ko`, `ja`, `id`, `ro`).

## Files

| File | Purpose |
|---|---|
| `ingest_world_bibles.py` | SHA-256 verified USFM zip ingester, UTF-8 NFC & RTL BiDi sanitizer, Universal Verse Hub (`hk`) mapper, poetic line projector, standalone SQLite + `.xz` pack builder, and governance gate validator |
| `usfm_support.py` | Clean standalone USFM parser, canonical OSIS book maps, `\wj` Words-of-Jesus UTF-16 range tracker, and SQLite schema |
| `project_poetry.py` | Hub-aligned (`hk`) multilingual poetic line projector reading [`data/scripture/poetic-structure.tsv`](../../../data/scripture/poetic-structure.tsv) |
| `hub_points.py` | Universal Verse Hub (`versification:hub`) scheme builder backed by [`pipelines/crossrefs/versification/tvtms.py`](../../../pipelines/crossrefs/versification/tvtms.py) |
| `test_world_bibles.py` | Offline unit test suite (LTR, Arabic RTL, Chinese CJK trigram FTS5, poetic projection, governance gates) |

## Usage

```bash
# Offline catalog & license governance check
python3 -I cc0/pipelines/world-bibles/ingest_world_bibles.py --check

# Run offline unit tests (stdlib only, zero network)
python3 -I -m unittest discover -s cc0/pipelines/world-bibles -p 'test_*.py' -v

# Ingest verified local USFM archives outside git
python3 -I cc0/pipelines/world-bibles/ingest_world_bibles.py \
  --usfm-dir "$ANDCROSS_WORLD_BIBLES_DIR/usfm" \
  --out "$ANDCROSS_WORLD_BIBLES_OUT"
```
