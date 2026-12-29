# gigaxml-native-spike (D7)

Time-boxed feasibility prototype for the D7 compiled streaming core. It is **not**
part of the product, is not wired into `gigaxml`, and adds no runtime dependency to
the Python package. See `docs/rd-native-spike-report.md` for measurements,
equivalence evidence, capability boundaries and the go/no-go recommendation.

## Scope

- Standard-library-only Rust (no crates), single binary.
- Fixed six-field audit config shape (`docs/audit/configs/six_fields.yaml`):
  record `/catalog/products/product`; fields `id` (`@id`), `type` (`@type`),
  `name`, `category`, `price` (`float`), `manufacturer/name`.
- Streaming input (`BufReader`, 1 MiB) and output (`BufWriter`, 1 MiB); memory is
  flat across input sizes. Output is written to a sibling temp file and renamed on
  success (not crash-atomic on Windows; existing output is removed first).
- CSV header `id,type,name,category,price,manufacturer`, CRLF rows, Python-style
  quoting and float formatting for normal magnitudes (append `.0` when Rust Display
  omits it, matching Python `str(float)` for the audit data).
- Exit 0 on success; exit 1 with `error:` on stderr and no output file for missing
  source, malformed XML, unmatched record path or invalid numeric field; exit 2 for
  usage errors.

## Build and run

```bash
cd spikes/native-extractor
cargo build --release --offline
./target/release/gigaxml-native-spike.exe \
  --source E:/Openoutland.com/_env/gigaxml-revamp/data/s100.xml \
  --output out.csv --stats
```

`--stats` prints one JSON line to stderr with `records`, `bytes_read`,
`output_bytes`, `elapsed_seconds`, `records_per_second`, `peak_memory_bytes` and
`peak_memory_source`. `--record-path PATH` overrides the simple root-anchored
record path; `--help` and `--version` are also available.

## Capability boundaries

This prototype intentionally supports only the six-field audit shape:

- No generic YAML config loader; field paths are fixed relative to the record.
- No namespaces, `//`/`*`/predicates in paths, gzip or stdin input; UTF-8 only.
- DTD/entity declarations are rejected; only `amp`, `lt`, `gt`, `quot`, `apos`
  and numeric character references are decoded.
- No quarantine/on-error log, checkpoint/resume, progress output or JSON summary
  on stdout; malformed input or a bad numeric value fails fast.
- Error message wording differs from the Python CLI (exit codes and no-output
  behaviour match the four checked fixtures); the missing-source message includes
  the localized OS error text.
- Extreme-magnitude float formatting can differ from Python's exponent thresholds;
  normal-range values in `s100`/`s400` match byte-for-byte.
- Not built or tested in CI; `target/` is ignored.
