# The library's tools in Blood

| Path | What it is |
|---|---|
| `library/` | reads the index, release archives and points files; it is handed bytes and opens nothing |
| `openlib/` | the `./openlib` command: files, downloads (through `curl`) and messages |
| `toolchain.tsv`, `blood` | the pinned compiler and its checksums; `blood` fetches it once, checks it and runs it |

```sh
cd blood
./blood test library      # the tests
./blood check && ./blood lint openlib library
```

A points file (`andcross-points-tsv/1`) is gzipped lines of five tab-separated fields, in order of id:

| Field | What it is |
|---|---|
| `id` | the record's own id |
| `h` | sha256 of the payload's bytes |
| `hv` | sha256 over each vector in order of name: the name, a zero byte, then the vector's bytes; of nothing when there are none |
| payload | the record, as JSON |
| vectors | `{"name": "base64 of 32-bit little-endian floats"}`, or `{}` |

A resource's `content_hash` in the index is the sha256 over `id`, tab, `h`, tab, `hv`, line feed for every line. So a file can be proved
against the index alone, wherever it came from.
