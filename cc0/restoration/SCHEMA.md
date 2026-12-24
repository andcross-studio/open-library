# Transparent "Classic Car Restoration" Ledger Schema (`*.corrections.jsonl`)

> **License:** Dedicated to the Worldwide Public Domain ([`CC0-1.0`](../../LICENSE)).
> **Reference implementation:** [`blood/restoration`](../../blood/restoration/), run as `blood/tool restoration`
> **Test suite:** [`restoration_tests.blood`](../../blood/restoration/restoration_tests.blood)

---

## 1. Philosophy: Classic Car Restoration

When digitizing historical Public Domain editions, we treat the source text like a classic car restoration:

1. **Preserve the original intact.** Every record retains its unmodified `original` source text alongside the restored reading. We never modernize an author's translation silently.
2. **Repair manufacturing defects transparently.** OCR misreads, dropped punctuation, garbled Greek accents, and miskeyed Scripture references are recorded line-by-line in an append-only, auditable JSON Lines ledger (`<volume>.corrections.jsonl`, or `corrections.jsonl` in the volume's own folder).
3. **Zero silent misses.** Every exact-match `text` correction must match the live source block verbatim; if the target substring is missing, the applier fails loudly.
4. **Separate editorial fixes from house modernisations.** Individual repairs appear row-by-row on the reader-facing Corrections page; uniform house-wide typography or orthography rules (such as supplying standard accents to an unaccented 1850 Greek print) are tagged with `"house"` and summarized once with exact counts.
5. **Account for upstream repairs.** Fixes performed upstream in an OCR or source-preparation recipe are recorded via `op: "listed"` so readers see every visible textual repair in one unified ledger.

---

## 2. File Format

A restoration ledger is a UTF-8 JSON Lines (`.jsonl`) file:

- One JSON object per line.
- Blank lines and lines beginning with `#` are ignored as comments.
- Every object MUST contain `"op"` set to one of the **28 canonical operation types** below.
- Operations are evaluated in file order.

### Which Shape a Ledger Has

[`ledgers.json`](ledgers.json) lists every ledger in this repository with its shape. A new ledger has the `standard` shape, which is this document, and gets a line there. Six older ledgers name a place in another way (section 7). The repository's gate (`blood/tool gate`) holds each ledger to the shape it is listed with, and refuses one that isn't listed.

### Companion File: `corrections-note.md`

Each volume may include a companion `corrections-note.md` file placed beside its ledger or in its back-matter directory. It holds the editor's reader-facing introduction printed directly above the auto-generated Corrections tables:

- HTML comments (`<!-- ... -->`) are stripped and never printed.
- Blank-line-separated paragraphs are preserved in order as plain prose.
- If the file contains only comments or whitespace, no introduction is printed.
- The generated Corrections tables below it are derived solely from the ledger; nothing in `corrections-note.md` alters the data.

---

## 3. Shared Metadata Fields

Any operation may carry optional metadata fields used for editorial provenance, house-rule aggregation, `andcross-book/1` export, and Corrections page rendering:

| Field | Type | Purpose |
|---|---|---|
| `note` | `string` | **Reader-facing explanation** printed on the Corrections page (concise, plain prose). Required on `retitle`, `listed`, `keep-untagged`, `keep-markup`, `keep-greek`. Overrides `RULE_NOTES[rule]` when both exist. |
| `why` | `string` | **Engineering / scholarly provenance** (scan page number, archive identifier, rationale). Never printed directly to the reader unless copied into `note`. Required on `author`, `voice`, `lineate`, `list`, `keep-unreferenced`, `keep-prose`. |
| `house` | `string` | Marks an op as a **house-wide modernisation** (e.g. `"greek-accents"`, `"title-no-stop"`). Excluded from row-by-row Corrections tables and aggregated once under *House Modernisations* and `house_rules[]`. |
| `group` | `enum` | Overrides the Corrections page table grouping: `"text"` (*Text*), `"greek"` (*Original Languages*), `"scripture"` (*Scripture*), or `"numbering"` (*Numbering*). |
| `shows` | `[string, string]` | Overrides `[was, now]` displayed on the Corrections page when the raw diff window is less clear than a concise human summary (e.g. `["(Phil. iv. 3) in the text", "Phil 4:3 in the margin"]`). |
| `added` | `boolean` | Marks the corrected reading as newly added by this edition (rendered with an italicized *added* tag; always `true` for `op: "note"`). |
| `source` | `string` | Identifies the physical witness or scan consulted (e.g. `"1885 Edinburgh/Buffalo print"`, `"1850 BYU scan"`). |
| `page` | `string \| integer` | Source page number verified during proofreading (also used on `anchor` ops as a page-break target). |
| `rule` | `string` | Lint/audit rule identifier that surfaced the op (e.g. `"data.ref-numeral"`, `"data.part-name"`). |

---

## 4. All 28 Canonical Operation Types

### 4.1 Text & Upstream Transparency Ops

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `text` | `id`, `wrong`, `right` | `note`, `why`, `house`, `group`, `shows`, `added`, `rule`, `source`, `page` | Exact-match substring replacement in block `id`'s stored markup (`wrong` must be non-empty). **Fails loudly** if `id` is missing or `wrong` does not occur in the current markup. Markup-only changes (same plain text and same OSIS refs) are not listed on the Corrections page. |
| `normalize` | `id`, `form`, `house` | `note`, `why`, `kind`, `source`, `page` | Stores the text in one Unicode form: `NFC`, `NFD`, `NFKC` or `NFKD`. `id` is a block, or `"*"` for every block. It takes effect where it stands, so the `text` ops after it match the normalised text. Always a house rule; `house_rules[]` names it on the blocks it changed. |
| `listed` | `id`, `now`, `note` | `was`, `words`, `was-none`, `now-none`, `why`, `group`, `shows`, `added`, `source`, `page` | Records a textual repair already performed upstream (e.g., in an OCR recipe) so it remains visible on the Corrections page and in `changes[]`. Makes no mutation during `text` application. `was-none` / `now-none` booleans italicize placeholder phrases (`*no text*`, etc.). |

### 4.2 Scripture Reference Ops

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `osis` | `id`, `osis` | `at`, `was`, `printed`, `note`, `why`, `group`, `shows`, `rule`, `source`, `page` | Corrects the OSIS target code(s) of a tagged Scripture reference `id` (space-separated OSIS list in `osis`). `at` names the note/block point holding the reference; `was` records the source's erroneous code; `printed` records the words as printed. Listed under **Scripture**. |
| `not-scripture` | `id` | `at`, `was`, `printed`, `note`, `why`, `group`, `shows`, `rule`, `source`, `page` | Removes a false-positive Scripture tag (e.g., `"Ap. i. 23"` referring to Justin's *First Apology*, mis-tagged as Revelation). Listed under **Scripture** with `now = "not Scripture"` (`now_none = true`). |

### 4.3 Editorial Notes, Titles & Attribution Ops

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `note` | `id`, `after`, `note_id`, `markup` | `note`, `why`, `group`, `shows`, `source`, `page` | Inserts a new editorial footnote called from block `id` immediately after `after`. `note_id` MUST begin with `"{id}.ed"` and be unique across the ledger. `markup.strip()` MUST be enclosed in editorial square brackets (`"[...]"`). Always listed with `was = "no note"` (`was_none = true`) and `now_added = true`. |
| `retitle` | `id`, `was`, `title`, `note` | `why`, `group`, `shows`, `source`, `page` | Replaces a work heading's words whole while preserving note calls, page breaks, and index anchors. `was` is checked against the source heading. At most one `retitle` per `id`. |
| `voice` | `id`, `opens`, `who`, `why` | `lost_open` (bool), `note`, `group`, `shows`, `source`, `page` | Marks a reporting author's bracketed narration around a quoted Father (e.g., Eusebius framing Papias) so brackets drop and the span renders in reporter voice (`house_rules: ["reporter-voice"]`). `opens` MUST be non-empty and MUST NOT start with `"["`. Duplicate `(id, opens, who, lost_open)` tuples are rejected. Listed on the Corrections page only when `note` is non-empty. |
| `author` | `id`, `was`, `author`, `why` | `note`, `source`, `page` | Declares the true author of a top-level part (`id` MUST be a `div1` containing no `"."`). At most one `author` op per `id`. |

### 4.4 Structural & Block-Lifecycle Ops

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `merge` | `ids` (array of >= 2 strings) | `into`, `sep` (default `" "`), `as` (`"list"` \| `"verse"`), `why`, `note` | Joins two or more source blocks into one record. If `into` is given, it MUST appear in `ids` (defaults to `ids[0]`). `as`, if given, MUST be `"list"` or `"verse"`. |
| `retype` | `id`, `block_type` | `level` (int), `why`, `note` | Changes a block's structural type (`heading`, `paragraph`, `verse`, `list`, `note`, `table`) and optional heading `level`. The last `retype` for an `id` wins. |
| `drop` | `id` | `carry` (bool), `rule`, `why`, `note` | Retires a source block from the printed edition. In `andcross-book/1`, dropped blocks are **never deleted** — they emit a tombstone record with `dropped` populated and `original` preserved. `carry: true` carries anchors/calls forward. |
| `drop-div` | `id` | `rule`, `why`, `note` | Drops an entire division (e.g., a machine-generated index div) while keeping tombstone provenance. |
| `rule` | `id` | `why`, `note` | Marks a block representing a printed horizontal rule separator. |
| `lift` | `id` | `why`, `note` | Lifts a block up one level in its division hierarchy. |
| `front` | `id` | `why`, `note` | Marks a block as volume front matter (`front: true`). |
| `promote-div` | `id` | `why`, `note` | Promotes a division heading up a level in the outline. |
| `move` | `id`, `after` | `why`, `note` | Relocates block `id` so it follows `after`, keeping its stable `id` and recording its provenance. |

### 4.5 Display Layout Ops (Poetry & Enumerations)

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `lineate` | `id`, `quote`, `why`, `lines` | `note`, `source`, `page` | Sets a run-in Scripture poetry quotation as display verse lines while keeping the underlying paragraph text unchanged. `lines` MUST contain **>= 2** pairs `[level, words]` where `level` is an integer in `1..3` and `words` is a string. |
| `list` | `id`, `why`, `items` | `note`, `source`, `page` | Sets a run-in prose enumeration as a display list while keeping the underlying paragraph text unchanged. `items` MUST contain **>= 3** pairs `[number_label, words]` where both elements are strings. |

### 4.6 Audit & Editorial-Decision "Keep" Ops

These operations change nothing in the text; they document verified editorial rulings so automated lint audits never re-flag intentional source readings:

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `keep-untagged` | `id`, `printed`, `note` | `why`, `source`, `page` | Keeps an old-form reference untagged as printed. |
| `keep-markup` | `id`, `printed`, `note` | `why`, `source`, `page` | Keeps a printed typographic mark (e.g., `"Hist. * * Church"`) as printed. |
| `keep-greek` | `id`, `printed`, `note` | `why`, `source`, `page` | Keeps an unusual or unaccented Greek form exactly as printed in the source. |
| `keep-unreferenced` | `id`, `quote`, `why` | `note`, `source`, `page` | Keeps a Scripture quotation without a margin reference per written editorial rule. |
| `keep-prose` | `id`, `quote`, `why` | `note`, `source`, `page` | Keeps a verse-shaped Scripture quotation run in as prose (e.g., Septuagint wording that does not align to poetic line breaks, or inside a synopsis). |

### 4.7 Bookkeeping & Judgment-Call Ops

| `op` | Required Fields | Optional Fields | Semantics & Validation Rules |
|---|---|---|---|
| `anchor` | `id`, `s1` | `s2`, `before`, `page`, `why` | Attaches a subject-index entry `(s1, s2)` to block `id`, optionally anchored `before` words or at `page`. Counted in `ops_omitted` (not `changes[]`). |
| `class` | `id` | `class` (`string \| null`), `why` | Sets or clears a layout CSS class (e.g., `"Center"`, `"Attribution"`). Last `class` op for an `id` wins. Counted in `ops_omitted` (not `changes[]`). |
| `unresolved` | *(none required)* | `id`, `why`, `note`, `source`, `page` | Records an explicit editorial judgment call or open textual question without mutating the text. Never emitted as a change. |

---

## 5. `andcross-book/1` Export Contract (`changes[]` & `house_rules[]`)

When exporting restored records for downstream readers, search indexes, or study packs, each record preserves **both** its original source and its restored state:

```json
{
  "contract": "andcross-book/1",
  "id": "anf01:v.i-p14",
  "volume": "anf01",
  "source_id": "v.i-p14",
  "type": "paragraph",
  "text": "Dr. T. Smith (1709)",
  "markup": "Dr. T. Smith (1709)",
  "original": {
    "from": ["v.i-p14"],
    "type": "paragraph",
    "text": "Dr. T. Smith (I709)",
    "markup": "Dr. T. Smith (I709)"
  },
  "changes": [
    {
      "op": "text",
      "n": 1,
      "rule": null,
      "note": "the transcription read a capital I for the figure 1",
      "why": "OCR: capital I for 1",
      "before": "(I709)",
      "after": "(1709)"
    }
  ],
  "house_rules": [],
  "ops_omitted": {},
  "dropped": null,
  "h_corrected": "<sha256>",
  "h": "<sha256>"
}
```

### Key Invariants

- **`changes[]`** lists every editorial modification affecting the record (`{op, n, rule, note, why, before, after, at?}`), excluding house-wide modernisations (`house_rules[]`), bookkeeping ops (`ops_omitted`), and `unresolved` notes.
- **`house_rules[]`** lists sorted, unique house-rule IDs that touched the record (e.g., `greek-accents`, `reporter-voice`, `typography`, `title-no-stop`, `head-case`, `supplied-italic`, `scripture-form`, `scripture-margin`). Definitions and volume-wide counts live once in the volume metadata.
- **`ops_omitted`** counts bookkeeping ops (`anchor`, `class`) so nothing applied to a record is invisible.
- **`dropped`** holds `{op, rule, why, at}` on tombstoned blocks while keeping `original` intact and setting `text` / `markup` to `""`.
- **Deterministic hashes:** `h_corrected` hashes the restored reading alone; `h` hashes the full record (original + changes + house rules + tombstones) using compact, key-sorted UTF-8 JSON.

---

## 6. Corrections Page Grouping

The reader-facing Markdown Corrections page organizes listed fixes into four canonical groups:

| Group Key | Section Heading | Typical Contents |
|---|---|---|
| `text` | **Text** | OCR/transcription repairs, punctuation, retitles, upstream `listed` fixes, added editorial notes, reporter-voice notes |
| `greek` | **Original Languages** | Greek/Hebrew/Syriac word repairs, accent/breathing fixes (non-house), transliteration notes |
| `scripture` | **Scripture** | Corrected OSIS references, removed false-positive `not-scripture` tags, margin references added to untagged quotations |
| `numbering` | **Numbering** | Standard chapter/section renumbering, joined or split chapters, approximate section placements |

---

## 7. The Older Shapes

These ledgers were written before the standard shape was held to everywhere, and what reads them names a place their way. Their data stays as it is. The list is closed: a test refuses another. [`ledgers.json`](ledgers.json) gives each field's type; no other field is allowed.

| Shape | Ledger | How it names a place | Operations |
|---|---|---|---|
| `work-blocks` | [`ccel-pd/corrections.jsonl`](../editions/ccel-pd/corrections.jsonl), [`restore-classics/corrections.jsonl`](../editions/restore-classics/corrections.jsonl) (empty) | the work (`work_id`) and its `block`, or a verse `marker` | `text`, `marker` |
| `hymn-titles` | [`olney-1779.corrections.jsonl`](../../cc0/pipelines/hymns/corrections/olney-1779.corrections.jsonl) | the printing (`hymn`) and the field | `retitle` |
| `verses` | [`peshitta-ot-mosul.corrections.jsonl`](../../cc0/scripture/syriac-peshitta/peshitta-ot-mosul.corrections.jsonl) | the verse (`osis`) in a `volume`, with its page in the scan | `text`, `listed` |
| `table-rows` | [`jennings-1926.corrections.jsonl`](../../data/lexicon/syriac/jennings-1926.corrections.jsonl) | the table's file (`collection`) and the row's `id` | `set` |
| `scan-words` | [`odes-solomon-harris-1911.corrections.jsonl`](../../data/ocr/december-2026/odes-solomon-harris-1911.corrections.jsonl) | the scan page, the words' number `n` on it, their OCR lines and box | `text`, `insert`, `delete` |

The restoration tools (`blood/tool restoration`) and release archives take the standard shape only.
