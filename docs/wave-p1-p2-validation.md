# Wave P1/P2 quiet-environment validation

This record covers WS1 (single-core fast path), WS5 (bounded `--infer-types` and
opt-in sampling inspect) and WS6 (writer/CLI micro-optimisation and startup) on
`feat/gigaxml-p1-p2-completion`. No thresholds, baseline files or product code
were changed for this validation.

## Environment and load

- Windows 11 x86_64, 16 physical / 32 logical CPUs, 128.6 GiB RAM.
- Python 3.12.10, lxml 6.2.1, pyarrow 27.0.0, psutil 7.2.2, PySide6 6.12.1.
- Data: `data/s100.xml` (105,544,518 bytes, 291,200 records), config
  `docs/audit/configs/six_fields.yaml`.
- **Load was not quiet.** Background services (WSL `vmmem`, Defender `MsMpEng`,
  Asus services, ToDesk and others) kept CPU load at 46-64% during the runs
  (five samples: 48, 64, 49, 51, 51; later 59, 46, 51). Free RAM was ~77.8 GiB.
  Absolute timings are therefore conservative; the WS6 writer-only result is
  marked inconclusive/not met rather than treated as a clean-machine ceiling.

## WS1: single-core full write

Command:

```bash
PYTHONPATH=src python docs/audit/measure_pipeline.py baseline \
  --data-dir data --source s100.xml --repeat 3
```

| Metric | Audit baseline | This run (median of 3) | Target |
|---|---:|---:|---|
| Full write (6 fields, CSV) | 6.566s / 44,351 rec/s | **5.835s / 49,903.5 rec/s** | <=5.9s |
| Write runs | 6.497 / 6.566 / 6.992 | 5.849 / 5.748 / 5.835 | -- |
| Parse | 2.837s | 2.499s | not worse |
| Extract | 5.922s | 5.179s | -- |
| Peak / delta | 32.26 / 4.91 MiB | 32.09 / 5.59 MiB | delta <= baseline + 1 MiB |
| CLI end-to-end | 8.391s / 39.18 MiB tree | 6.701s / 39.7 MiB tree | -- |
| Output bytes | 18,928,233 | 18,928,233 | unchanged |
| Output SHA-256 | `7a7e080d2eaa7fbeb68a7973be59fa9a4f3d9a9a052348e7c8ed9f61a05ffb0d` | same | unchanged |

Conclusion: **WS1 target met** (5.835s <= 5.9s; delta 5.59 MiB <= 5.91 MiB).
Relative to the audit baseline this is -11.1%, below the plan's -15% aspiration
but above the explicit <=5.9s gate; the prototype's -17.9% was against its own
7.071s baseline. Output bytes and SHA-256 are unchanged.

## WS5: bounded `--infer-types`

Command:

```bash
PYTHONPATH=src python docs/audit/measure_infer_types.py \
  --data-dir data --source s100.xml --repeat 2
```

| Variant | Audit baseline | This run (median of 2) | Target |
|---|---:|---:|---|
| Plain `inspect --json` | 9.354s | 7.943s (8.216 / 7.670) | -- |
| `inspect --json --infer-types` | 15.314s | **7.878s (7.720 / 8.036)** | <=10.5s |
| Stdout bytes | 10,035 | 9,992 plain / 17,885 infer-types | -- |

Conclusion: **WS5 target met** (7.878s <= 10.5s; -48.5% vs the 15.314s audit
baseline). The payloads are intentionally not identical: `--infer-types` now
serialises `value_samples` and bounded-sampling metadata (D3), while plain
inspect does not. `tests/integration/test_inspect_sampling.py` covers bounded
sampling, `--infer-types-all`, preliminary sampling metadata and the head/tail
difference fixture. Related tests: 168 passed, 1 skipped (HEAD is not a release
tag) across CLI surface/version/writers/exit codes/inspect sampling/CLI/
namespaces/fact inference, plus 81 passed in `tests/unit/test_inspect.py` and
`tests/unit/test_inspect_report_csv.py`.

## WS6: writer/CLI micro-optimisation and startup

Command:

```bash
PYTHONPATH=src python docs/audit/measure_pipeline.py formats \
  --data-dir data --source s100.xml --repeat 1 --writer-rows 291200
```

| Writer-only | Audit baseline | This run | Change |
|---|---:|---:|---:|
| CSV | 0.608s | 0.539s | -0.069s |
| JSONL | 0.769s | 0.769s | 0.000s |
| Parquet | 0.583s | 0.447s | -0.136s |

Full-pipeline runs in the same invocation: CSV 5.948s, JSONL 7.492s, Parquet
7.446s (single run under elevated load). Output bytes match the audit baseline:
CSV 18,928,233; JSONL 40,768,191; Parquet 5,023,301.

Startup (`--version`, 5 runs): 0.076 / 0.078 / 0.063 / 0.065 / 0.066s, median
**0.066s** vs the audit's 0.238s; `--help` median 0.114s. The lazy CLI import
improvement is visible and startup did not regress.

Conclusion: **WS6 startup and byte/CLI-surface checks pass; the writer-only
target (>=0.2-0.4s estimated) is not met** on this run (CSV -0.069s, JSONL 0,
Parquet -0.136s). The machine was under ~50% background CPU load, so the
writer-only result is recorded as inconclusive/not met rather than claimed as a
win. No threshold was adjusted. CLI surface, version, exit-code and writer tests
passed (168 passed, 1 skipped in the combined run above).

## Summary

| Workstream | Result |
|---|---|
| WS1 full write <=5.9s | **Met** (5.835s, SHA unchanged, memory delta within +1 MiB) |
| WS5 infer-types <=10.5s | **Met** (7.878s, bounded sampling and JSON metadata covered) |
| WS6 startup / bytes / CLI surface | **Met** (startup 0.066s, bytes unchanged, tests pass) |
| WS6 writer-only >=0.2-0.4s | **Not met / inconclusive under load** (CSV -0.069s, JSONL 0, Parquet -0.136s) |

No product code or thresholds were changed by this validation.
