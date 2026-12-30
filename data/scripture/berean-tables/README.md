# Berean translation tables

The publisher’s exact BSB full-Bible and MSB New Testament TSVs are split at
whole-line boundaries. Part 01 contains the original header. Concatenating the
numbered files byte for byte reproduces the publisher originals.

```bash
cat bsb_tables/*.tsv > bsb_tables.tsv
cat msb_nt_tables/*.tsv > msb_nt_tables.tsv
sha256sum -c UPSTREAM-SHA256SUMS
```

The publisher explicitly includes translation tables in its CC0 dedication.
[Terms](https://berean.bible/terms.htm) · [BSB table](https://bereanbible.com/bsb_tables.tsv)
· [MSB table](https://majoritybible.com/msb_nt_tables.tsv) ·
[Compressed release](https://github.com/future-church-company/open-library/releases/tag/berean-translation-tables-v1)
