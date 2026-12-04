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

**Release:** [restore-classics-r2-r20261204T170723Z](https://github.com/andcross-studio/open-library/releases/tag/restore-classics-r2-r20261204T170723Z), one `cc0-pd` archive,
SHA-256 `b3dfd3decca8f54c9bce60b90609c204c48aeaabd01b68b0804f7fa0c193180b`. It supersedes [restore-classics-r1-r20261204T143319Z](https://github.com/andcross-studio/open-library/releases/tag/restore-classics-r1-r20261204T143319Z) (kept for the record), whose
Lawrence text was Project Gutenberg #13871: the Revell translation in a setting no dated scan reproduces, so its
printing is unidentified.

**Uncorrected OCR.** Six of the texts (Lawrence, Teresa ×2, Martyrs' Mirror, Procopius, Bernard) are the Internet
Archive's own OCR of a library scan, uncorrected apart from recorded fixes to printed heads; their archive items carry
the flags `uncorrected` and `unproofread`. The Luther and Helvetic texts are CCEL ThML.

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
- [`corrections.jsonl`](corrections.jsonl) (CC0) records the OCR fixes to printed heads as exact-match ops. Each
  record keeps the OCR reading in its `changes`.

**Why they were withdrawn, and what changed.** The Grignon and Eales authority records were read as undated. Grignon's
Library of Congress record (no2019157047) gives 1822–1885 in a citation note, and Eales's (no95035001) records his
death in 1896. The earlier copies of the other works used translations whose rights could not be proven: the Stanbrook
Teresa, Sohm's 1886 Martyrs Mirror, Dewing's Procopius (Dewing d. 1956), and the unattributed Helvetic appendix. This
release uses other translations. Jordanes stays out: his only English translation from before the cut-off is Mierow's
(Mierow d. 1961).

Producer: `tools/restore-classics` (with `tools/ccel-pd/produce.py`) in the andcross books repository. Licence: the
texts are public domain; the andcross normalization, pins, evidence and tables are CC0-1.0.
