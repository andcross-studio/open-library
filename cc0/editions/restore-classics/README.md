# Restored classics

Ten Christian classics whose app packs andcross withdrew on 2026-12-04, because the translations they were built from
were not proven public domain. They return here in translations whose rights are proven, normalized to
`andcross-book/1`. The texts are published as a release archive. Git holds the pins, the rights evidence, the
death-year table and the recorded corrections.

| Work | Edition | Rights basis |
|---|---|---|
| Luther, *The Ninety-five Theses* | Wace & Buchheim, *First Principles of the Reformation* (London: Murray, 1883); tr. R. S. Grignon (1822–1885) | author-death |
| Luther, *Concerning Christian Liberty* | the same | author-death |
| Luther, *On the Babylonish Captivity of the Church* | the same | author-death |
| Brother Lawrence, *The Practice of the Presence of God* | Revell, copyright 1895, "Translated from the French", with Hannah Whitall Smith's introduction (d. 1911); the c. 1906 printing, IA `cihm_05552` | anonymous-70-from-publication |
| Teresa of Ávila, *The Interior Castle* (with letters) | tr. John Dalton, London: T. Jones, 1852 | presumed-dead-printed-<=1870 |
| Teresa of Ávila, *The Way of Perfection* and *Conceptions of Divine Love* | tr. John Dalton, London, 1852 | presumed-dead-printed-<=1870 |
| van Braght, *The Bloody Theatre, or Martyrs' Mirror* | tr. I. Daniel Rupp (d. 1878), Lampeter Square, Pa., 1837 | author-death |
| Bullinger, *The Second Helvetic Confession* (English) | Schaff, *Creeds of Christendom* III, 3rd ed. 1882 (Schaff d. 1893) | author-death |
| Procopius, *Of the Buildings of Justinian* | tr. Aubrey Stewart (d. 1918), Palestine Pilgrims' Text Society, 1888 | author-death |
| Bernard of Clairvaux, *Sermons on the Song of Songs* | tr. Samuel J. Eales (d. 1896), London: Elliot Stock, 1895 | author-death |

**Release:** [restore-classics-r4-proofread-bernard-lawrence-r20261204T172304Z](https://github.com/future-church-company/open-library/releases/tag/restore-classics-r4-proofread-bernard-lawrence-r20261204T172304Z), one `cc0-pd` archive,
SHA-256 `8d5d7619b1db2f79e300ace9dada10f827c2ed7a19810c91aca7484c9d3c3298`. It supersedes
[restore-classics-r2-r20261204T170723Z](https://github.com/future-church-company/open-library/releases/tag/restore-classics-r2-r20261204T170723Z)
(and r1, kept for the record; r1's Lawrence text was Project Gutenberg #13871, the Revell translation in a setting no
dated scan reproduces).

**Proofread against the scans.** Five texts were proofread page by page against their scans, starting from the
Internet Archive's OCR: every line read against the page image, printed spelling and punctuation kept with typographic
quotes, printed misprints kept as printed and recorded with their reading, and the heads, summaries and footnotes the
OCR dropped or ran into the text restored.

| Text | Pages | Corrections | Printed misprints |
|---|---|---|---|
| Lawrence (Revell, `cihm_05552`, with H. W. Smith's introduction) | 42 | 725 | 0 |
| Teresa, *The Interior Castle* (1852) | 275 | 2,933 | 28 |
| Teresa, *The Way of Perfection* (1852) | 277 | 6,053 | 23 |
| Procopius, *Buildings* (1888) | 182 | 3,981 | 25 |
| Bernard, *Sermons on the Song of Songs* (1895), with the Introductory Essay and Mabillon's Preface | 544 | 10,397 | 53 |

Each work's [`proofread/<work>/`](proofread/) holds the CC0 corrections ledger (rows apply in order to the OCR text of
each page of the item's `_djvu.xml`; kind `ocr` a misreading, kind `print` a printed misprint kept), its `source.json`
(pins, method, the OCR's error rates) and `uncertain.md`, the per-page list of uncertain readings.

**Uncorrected OCR.** One text, Martyrs' Mirror, is still the Internet Archive's own OCR of a library scan, uncorrected
apart from recorded fixes to printed heads; its archive items carry the flags `uncorrected` and `unproofread`. The
Luther and Helvetic texts are CCEL ThML.

**Files**
- [`sources_restore_classics.json`](sources_restore_classics.json) pins every source by URL, SHA-256 and bytes, with
  each work's edition, contributors and `rights {basis, evidence}`.
- [`rights_evidence.json`](rights_evidence.json) (CC0) holds the evidence per work:
  - the title pages, read from the scans;
  - the printings, pinned by Internet Archive id and text SHA-256;
  - death years, by Wikidata QID and revision or by Library of Congress authority;
  - the identity search for the anonymous Lawrence translation;
  - the text match that dates the Helvetic version to Schaff's 1882 edition (80 % of sampled passages; the 1878
    printing has none).
- [`deaths.json`](deaths.json) (CC0) lists the death years the producer's gates look up.
- [`corrections.jsonl`](corrections.jsonl) (CC0) records OCR fixes to printed heads as exact-match ops, each keeping the
  OCR reading in its `changes`; empty now, since the proofread texts' fixes are in their page ledgers.
- [`proofread/`](proofread/) (CC0): one folder per proofread work — `corrections.jsonl`, `source.json`, `uncertain.md`.

**Why they were withdrawn, and what changed.** The Grignon and Eales authority records were read as undated. Grignon's
Library of Congress record (no2019157047) gives 1822–1885 in a citation note, and Eales's (no95035001) records his
death in 1896. The earlier copies of the other works used translations whose rights could not be proven: the Stanbrook
Teresa, Sohm's 1886 Martyrs Mirror, Dewing's Procopius (Dewing d. 1956), and the unattributed Helvetic appendix. This
release uses other translations. Jordanes stays out: his only English translation from before the cut-off is Mierow's
(Mierow d. 1961).

Producer: `tools/restore-classics` (with `tools/ccel-pd/produce.py`) in the andcross books repository. Licence: the
texts are public domain; the andcross normalization, pins, evidence and tables are CC0-1.0.
