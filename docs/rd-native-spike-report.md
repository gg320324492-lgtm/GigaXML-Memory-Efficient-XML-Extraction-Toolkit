# D7 native-extractor spike report

Status: **spike complete (2026-12-29)**. Prototype lives in `spikes/native-extractor/`
only; no `src/`, default CLI, threshold or dependency changes were made. Raw
measurements: `docs/audit/d7-native-spike-benchmark.json`. Plan record: §15.4 of
`docs/gigaxml-improvement-plan.md`.

Recommendation in one line: **technical feasibility GO as a spike; product
integration of an opt-in `--engine native` is NO-GO for now** (see
[Go/no-go recommendation](#gono-go-recommendation)).

## Prototype

- `spikes/native-extractor/Cargo.toml`, `Cargo.lock`, `.gitignore`, `src/main.rs`
  (1,041 lines), `README.md`.
- Standard-library-only Rust, no crates; release build is
  `cargo build --release --offline` (~2s on this machine).
- Release binary: 225,792 bytes, sha256
  `c8bc470803225a2e9c09ddbe4695c873e8db927fc604b6e7ef9a37a6e0c85f48`.
- CLI: `--source XML --output CSV [--record-path PATH] [--stats]`; `--stats`
  prints one JSON line to stderr (`records`, `bytes_read`, `output_bytes`,
  `elapsed_seconds`, `records_per_second`, `peak_memory_bytes`,
  `peak_memory_source`).
- Supported shape: the fixed six-field audit config
  (`docs/audit/configs/six_fields.yaml`): record `/catalog/products/product`;
  `id` (`@id`), `type` (`@type`), `name`, `category`, `price` (float),
  `manufacturer/name`. Streaming `BufReader`/`BufWriter` (1 MiB each), reusable
  buffers and tag-name pool; flat memory. Output uses the exact header
  `id,type,name,category,price,manufacturer`, CRLF rows, Python-compatible CSV
  quoting and Python-compatible normal-range float formatting (Rust Display
  prints `1` for `1.0`, so `.0` is appended when no decimal/exponent is present).
- Output is written to a sibling temp file and renamed on success; on failure the
  temp file is removed and the destination is not created. The replace sequence
  (remove existing + rename) is not crash-atomic on Windows.

## Environment and method

- Windows 11 (`Windows-11-10.0.26300-SP0`, AMD64), 16 physical / 32 logical CPUs,
  134,904,762,368 bytes RAM (~125.64 GiB), Python 3.12.10, lxml 6.2.1, rustc
  1.96.0 (`ac68faa20`), cargo 1.96.0 (`30a34c682`).
- Data: `s100.xml` 105,544,518 bytes sha256
  `c2ca01aa9da30724ec30da95f0045e0139b10b6eed90be73855db78596f8d6b4`
  (291,200 records); `s400.xml` 423,048,772 bytes (1,164,800 records);
  `s10.xml` 10,513,833 bytes (29,120 records).
- Reference outputs: `data/audit_out.csv` (s100, 18,928,233 bytes, sha256
  `7a7e080d2eaa7fbeb68a7973be59fa9a4f3d9a9a052348e7c8ed9f61a05ffb0d`) and
  `data/audit_s400.csv` (s400, 76,215,553 bytes, sha256
  `312ec55b542713c6e310071b54b0d81173361fc869e068f70f433a008c64b55c`).
- Benchmark harness: scratch script running the release binary and the Python
  `gigaxml extract -c docs/audit/configs/six_fields.yaml` CLI, redirecting
  stdout/stderr to files (not pipes). Wall time is measured around the process;
  native internal time comes from `--stats`. Native peak memory is self-read via
  Windows `GetProcessMemoryInfo` (`PeakWorkingSetSize`) and externally sampled
  at 2 ms across the process tree with psutil; the Python venv launcher spawns a
  child interpreter, so the tree sum is used for Python.
- **Not a quiet machine**: GROMACS was running during the spike; no process was
  paused for D7. CPU load was 58.9–62.6% around the native harness and
  55–77% during the concurrent WS9 benchmark window; ~74.5 GiB RAM was
  available. Absolute times are therefore conservative, and the Python baseline
  is only two runs.

## Output equivalence

- **s100**: every native run (3 benchmark runs plus the plateau run) produced
  291,200 data rows (291,201 lines with header), 18,928,233 bytes, and sha256
  `7a7e080d…` — byte-identical to `data/audit_out.csv` (3/3 benchmark runs
  matched; plateau run matched too).
- **s400**: produced 1,164,800 records, 76,215,553 bytes, and sha256
  `312ec55b…` — byte-identical to `data/audit_s400.csv`.
- The exact match confirms header, field order, CRLF endings, string values,
  manufacturer nesting, and Python `str(float)` formatting for the audit data
  (including whole-number floats such as `1.0`).

### Error and exit-code comparison

Fixtures under the scratch benchmark directory: missing source, malformed XML
(`<root><unclosed></root>`), valid XML with unmatched record path `/catalog/nope`,
and an invalid float (`<price>abc</price>`). Both engines were run with fresh
output paths.

| Fixture | Native exit / output | Python exit / output | Native stderr first line | Python stderr first line |
|---|---|---|---|---|
| missing source | 1 / no file | 1 / no file | `error: cannot open source "...missing.xml": <localized OS message> (os error 2)` | `error: [Errno 2] No such file or directory: '...'` |
| malformed XML | 1 / no file | 1 / no file | `error: malformed XML at byte 23: mismatched closing tag: expected </unclosed>, found </root>` | `error: Opening and ending tag mismatch: unclosed line 1 and root, line 1, column 24 (...)` |
| unmatched record path | 1 / no file | 1 / no file | `error: record path "/catalog/nope" matched no records` | `error: record_path '/catalog/nope' matched 0 elements in ...` |
| invalid float | 1 / no file | 1 / no file | `error: field "price" value "abc" is not a decimal number` | `error: field 'price' has type 'float' but its text is not convertible: expected a decimal number; raw value 'abc'` |

Exit codes and the no-output-on-failure guarantee match on all four fixtures.
Message wording does not; the native missing-source message is OS-localized
(Chinese locale here) while Python prints an English `Errno` message. A
productized engine would need stable English error mapping, structured error
codes and a cross-engine error/parity fixture suite.

## Performance and memory

### s100 (105.5 MB, 291,200 records)

| Engine | Runs (wall seconds) | Median wall | Median internal | Records/s (median) | Peak memory |
|---|---|---:|---:|---:|---:|
| Native spike (3 runs) | 0.4668 / 0.3675 / 0.4526 | **0.4526s** | 0.4359s | **668,062** (range 642,855–837,816) | **6,270,976 B (5.98 MiB)** self = external |
| Python `gigaxml extract` (2 runs) | 7.6788 / 7.2858 | **7.6788s** | n/a | ~37,922 | 40,996,864 B tree (39.1 MiB); single process peak 36,724,736 B (35.0 MiB) |

- Median wall speedup vs the Python extract CLI: **16.97x**; native peak memory is
  about **6.5x lower** than the Python process-tree working set (and ~5.8x lower
  than the Python single-process peak).
- Native peak memory self-read (`PeakWorkingSetSize`) matched the external 2 ms
  psutil tree sample on every s100 run.

### Memory plateau across sizes (native, one run each)

| Source | Input bytes | Records | Wall seconds | Internal seconds | Records/s | Peak WSET |
|---|---:|---:|---:|---:|---:|---:|
| s10 | 10,513,833 | 29,120 | 0.0721 | 0.0507 | 574,445 | 6,258,688 B (5.97 MiB) |
| s100 | 105,544,518 | 291,200 | 0.3234 | 0.3041 | 957,444 | 6,270,976 B (5.98 MiB) |
| s400 | 423,048,772 | 1,164,800 | 1.5762 | 1.5602 | 746,567 | 6,262,784 B (5.97 MiB) |

Peak working set stays within a 16 KiB band (~0.26% spread across all native
runs) while input grows 40x and record count grows 40x, confirming bounded
streaming memory. Throughput remains above 570k records/s even on the smallest
file (startup overhead) and ~750k records/s on s400.

### Against the D7 prototype gates

| Gate | Target | Measured | Result |
|---|---|---|---|
| Throughput on s100 | ≥300,000 records/s | median 668,062; minimum 642,855 | pass (~2.1–2.8x margin) |
| Peak memory | ≤35 MiB | ~5.98 MiB, flat across s10–s400 | pass (~5.8x headroom) |
| Output equivalence | identical bytes/sha and row count | s100 3/3 + plateau, 291,200 rows, sha `7a7e080d…`; s400 1,164,800 rows, sha `312ec55b…` | pass |
| Error semantics | reproducible exit code/output behaviour | 4 fixtures: exit 1 and no output file match Python; wording differs | pass on exit/output; wording alignment needed |

## Build-chain and packaging assessment

Current product state (read from `pyproject.toml`, `.github/workflows/test.yml`,
`.github/workflows/package.yml`):

- Python package `gigaxml` 2.0.0, `requires-python >=3.11,<3.14`, no Rust in
  dependencies; CI runs Python 3.11/3.12/3.13 on Ubuntu plus Windows and macOS
  jobs; release packaging builds three PyInstaller GUI artifacts on
  `windows-latest`, `macos-15` (arm64) and `ubuntu-22.04` (x64). No workflow
  installs Rust or builds/tests a native binary.
- This spike builds in ~2s offline with a 225 KiB stripped binary and no crates,
  but it links Windows `psapi`/`kernel32` for peak-memory reporting; the Linux
  `/proc/self/status` path and macOS fallback (`null` memory reading) were not
  built or tested here.
- Turning the spike into a product backend would require:
  - a Rust toolchain in CI and a per-target build matrix (Windows MSVC,
    macOS arm64, Linux x86_64) matching the three release artifacts, plus
    signing/notarization/checksums/SBOM updates;
  - packaging a sidecar binary with PyInstaller (or a PyO3 extension, which adds
    crates/maturin and conflicts with the no-new-dependency constraint);
  - a cross-engine parity suite covering generic configs, namespaces, field
    types, quarantine/on-error, checkpoint/resume, gzip/stdin, structured errors
    and memory bounds;
  - security review of FFI/unsafe usage and parser robustness/fuzzing;
  - long-term maintenance of two implementations (Python + Rust) for every
    config/feature change.
- The prototype also lacks generic config loading, namespaces, `//`/predicates,
  gzip/stdin, UTF-8-only input restrictions beyond the six-field shape, DTD/entity
  support, quarantine/checkpoint, progress/UI integration, and Python-identical
  error text.

## Capability boundaries (prototype)

- Fixed six-field config only; no YAML config parser or arbitrary field paths.
- Simple root-anchored record path only; no `//`, `*`, predicates or namespaces.
- UTF-8 only; no gzip/stdin; DTD/entity declarations rejected; only predefined
  and numeric character references decoded.
- No quarantine/on-error log, checkpoint/resume, progress output or JSON summary
  on stdout; fails fast with exit 1 and no output file.
- Error wording differs from Python (see table); OS error text is localized.
- Float formatting matches Python for the normal audit range; extreme-magnitude
  exponent formatting can differ from Python's thresholds.
- Not built or tested in CI; `target/` is ignored; no cross-platform build
  verification; no fuzzing or security audit.

## Go/no-go recommendation

- **Technical spike: GO.** On the s100 workload the prototype met every technical
  gate with margin: byte-identical output (also on s400), exact row counts,
  668k records/s median vs 300k target, ~6 MiB flat peak vs 35 MiB budget, and
  matching exit-code/no-output semantics on four error fixtures.
- **Product integration (`--engine native`): NO-GO for now.** Do not wire this
  into the product in this cycle. The remaining cost is not parser speed; it is
  the three-platform native build/signing/packaging chain, absence of Rust in CI,
  security review of FFI/parser, and dual-engine parity maintenance. Existing
  product budgets are met by the Python path (WS2 desktop flow 8.48s with one
  inspect; WS1 write 5.15s; WS8 opt-in parallel 279k records/s), and there is no
  user-demand evidence that raw extraction throughput is the limiting factor.
- **Revisit trigger:** raw throughput becomes a core selling point, or a real
  workload misses the Python path's latency/memory budget while the parallel
  opt-in path is unsuitable. If triggered, fund a separate implementation
  project covering CI/build matrix, sidecar packaging, parity suite, security
  review and generic-config coverage; keep this spike as the reference prototype
  only. No code from `spikes/` is imported by `src/`.

## Risks and unverified items

- Windows-only measurements; Linux/macOS builds and memory reporting paths were
  not compiled or run.
- Benchmark environment was not quiet (GROMACS active; CPU load ~59–63% around
  the native harness, 55–77% in the concurrent WS9 window); Python baseline has
  only two runs; external memory polling at 2 ms can miss sub-2 ms peaks, though
  native self-read agrees exactly.
- Synthetic audit datasets only; real-world namespaces, encodings, DTDs, mixed
  content, huge single text nodes and adversarial XML are untested; no fuzzing.
- Error messages/localization differ; only four error fixtures were compared.
- The output replace sequence is not crash-atomic on Windows and removes an
  existing destination before rename.
- `spikes/` is outside product tests/CI and is not part of the wheel or GUI
  artifacts.

## Artifacts and commands

```bash
cd spikes/native-extractor
cargo build --release --offline
./target/release/gigaxml-native-spike.exe \
  --source E:/Openoutland.com/_env/gigaxml-revamp/data/s100.xml \
  --output C:/Users/pc/.capy/work/native-spike-out/s100.csv --stats
```

- Prototype: `spikes/native-extractor/` (README, Cargo.toml, Cargo.lock,
  `.gitignore`, `src/main.rs`).
- Raw measurements: `docs/audit/d7-native-spike-benchmark.json` (includes
  per-run wall/internal/peak, plateau, error comparison, binary sha, reference
  shas and environment).
- Scratch harness (not committed): `~/.capy/work/native_spike_bench.py`.
