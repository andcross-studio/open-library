# Standalone Versification Hub Utilities (`pipelines/crossrefs/versification/`)

Pure-stdlib Python 3 helpers (`CC0-1.0`) for universal verse-hub keys and multi-tradition versification mapping:

- **`hub_keys.py`** — Loads universal verse-hub keys (`hk = vk * 100 + sub`) and maps per-scheme verse references (`Ps.23.2`, etc.) onto neutral hub units.
- **`tvtms.py`** — Parser and evaluator for STEPBible's `TVTMS` (*Translators Versification Traditions with Methodology for Standardisation*, `CC BY 4.0`).
- **`versification.py`** — Parser for SIL Global's `libpalaso` `.vrs` versification tables (`eng.vrs`, `org.vrs`, `lxx.vrs`, `vul.vrs`, `MIT`).

See [`../../../ATTRIBUTION.md`](../../../ATTRIBUTION.md) for upstream dataset attributions.
