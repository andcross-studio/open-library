# Live andcross content: index

Every resource the andcross app serves under an open licence is published here as GitHub release archives, in batches,
by theology-books `tools/open-library/ol_publish.py` (daily). One JSON line per resource, at its latest published
version, in `<kind>.jsonl`, or for a kind with more than 2,000 resources in `<kind>/<h>.jsonl`, where `<h>` is the first
hex digit of the sha256 of the resource id:

- `id`: the andcross resource id (`book:…`, `bible:…`, `fathers:…`, …)
- `version`, `content_hash`: the live version and its content hash when published
- `release_id`: the andcross content release it came from
- `license`: `pd`, `cc0`, `cc-by` or `cc-by-sa`; `bucket`: the archive's licence bucket
- `tag`, `archive`: the GitHub release and the archive in it holding `files/<item>/<artifact>` and its `*.meta.json`

`./openlib get <id>`, at the top of this repository, fetches a resource and checks it against this index.

The artifacts are `andcross-points-tsv/1`: gzip, one line per point in order of id, five tab-separated fields (`id`, `h` =
sha256 of the payload JSON bytes, `hv` = sha256 over each vector by name: the name, a zero byte, the vector's bytes, or of
nothing when there are none, `payload_json`, `vectors_json`). `content_hash` is the sha256 over `id`, tab, `h`, tab, `hv`,
line feed for every line. The payload is the point exactly as the app reads it.
CC BY and CC BY-SA resources keep their attribution (each archive's NOTICE.txt and the item's metadata); share-alike
applies to those resources only. Never published: licensed Bibles, NC/ND data, anything a rights file marks pending
or withheld.
