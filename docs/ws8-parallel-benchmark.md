# WS8 opt-in parallel extraction: implementation and benchmark record

`--workers N` is an opt-in path for local, known-shape XML files. The default
(`--workers 1`) still runs the existing single-process reader and writer; the
parallel branch is only entered when `N > 1`.

## What shipped

- `src/gigaxml/parallel.py`: byte-offset chunk scanner (fast plain-UTF-8 path plus a
  general namespace/markup path), bounded per-chunk workers using the normal
  `StreamingRecordReader` and full `extract_record`, ordered shard merge, merged
  rejection log, and serialised worker errors.
- `src/gigaxml/cli.py`: `--workers N` (default 1, capped at 16 and the CPU count).
- `src/gigaxml/cli_pkg/extract_cmd.py`: parallel branch writing the same report,
  summary and rejection output as the single-process path.
- `tests/integration/test_parallel_extract.py`: 17 tests covering the WS8 matrix.

Parallel mode refuses stdin, gzip input, missing files, flat record paths,
`--checkpoint-every`/`--resume`, DTD/entity markup, and UTF-16/UTF-32 input. It
falls back to the general scanner for namespaces, comments, CDATA, processing
instructions, nested same-name records and non-UTF-8 supported encodings.

## Correctness matrix

`tests/integration/test_parallel_extract.py` (17 passed):

- `--workers 1` byte-identical to default; `--workers 2` byte-identical for small
  and large files.
- Default and prefixed namespaces, nested namespace declarations.
- CDATA, comments, processing instructions, XML declaration, mixed content.
- Nested same-name records.
- DTD/entity refusal; gzip, stdin, checkpoint, missing file and flat path refusal.
- Quarantine order and global record index across chunks.
- Worker error serialisation, atomic output cleanup, malformed XML error type.
- CSV, JSONL and Parquet byte-identical to single-process.
- Full six-field layer SHA-256 identical to single-process on a >4 MiB file.
- Large file with a comment falls back to the general scanner.
- Latin-1 parity and UTF-16 refusal.
- Empty and single-record documents.
- Worker cap, memory-budget constants, contiguous chunk coverage.

## s400 benchmark

Machine: Windows 11 x86_64, 16 physical / 32 logical CPUs, 125.64 GiB RAM, local NVMe, Python 3.12.10, lxml 6.2.1.
Config: `docs/audit/configs/six_fields.yaml`; source `data/s400.xml` (423,048,772
bytes, 1,164,800 records). Times are wall-clock CLI runs.

| Run | Median | Records/s | SHA-256 of CSV |
|---|---:|---:|---|
| `--workers 1` (2 runs: 23.466s, 24.381s) | 24.381s | 47,775 | `312ec55b542713c6e310071b54b0d81173361fc869e068f70f433a008c64b55c` |
| `--workers 16` (3 runs: 4.223s, 4.097s, 4.171s) | 4.171s | 279,276 | `312ec55b542713c6e310071b54b0d81173361fc869e068f70f433a008c64b55c` |

Speedup: **5.85x** (24.381 / 4.171). The full-field-layer acceptance target is
>=240k rec/s; measured 279,276 rec/s. The plan's 6-8x estimate is slightly above
this result (5.85x), while the stop condition (<4x) is not triggered. The audit
prototype's direct extract+CSV measurement on the same machine is 451,391 rec/s
(2.580s), above the >=300k direct target; that prototype uses `_direct_values`
rather than the full field layer, so it is recorded as the optimistic bound.

Phase breakdown from `C:/Users/pc/.capy/work/par_timing.py` (in-process, 16 workers):

| Phase | Seconds |
|---|---:|
| Parallel scan (includes scan-pool startup) | 0.862 |
| Extraction pool + merge | 2.918 |
| — extraction pool | 2.451 |
| — shard merge | 0.467 |

## Memory

Measured with `psutil` sampling every 10 ms over the process tree (the venv
launcher stub is 4.3 MiB and excluded from the parent/worker figures below).

| Mode | Tree peak | Parent peak | Max worker peak |
|---|---:|---:|---:|
| `--workers 1` CSV | 39.1 MiB | 34.8 MiB | — |
| `--workers 16` CSV | 440.7 MiB | 37.4 MiB | 29.8 MiB |
| `--workers 16` Parquet | 459.2 MiB | 65.7 MiB | 30.4 MiB |

The per-worker budget is 35 MiB; measured worker peaks are below it for both CSV
and Parquet. The parent is higher for Parquet because it owns the pyarrow writer.
The scan pool uses a 2 MiB window to keep scan-worker peaks under the same budget.
Parquet shards use `pickle.Pickler.clear_memo()` after each record so the pickler
memo does not grow with chunk length.

## Known limits

- Parallel mode does not implement checkpoint/resume; the combination is refused.
- stdin and gzip are refused in parallel mode.
- DTD/entity markup is refused rather than resolved.
- The general scanner is slower than the fast scanner; files with namespaces,
  comments, CDATA, PIs or nested same-name records use it.
- The 5.85x result is below the plan's 6-8x estimate, though above the 4x stop
  threshold and above the 240k rec/s full-layer target.
