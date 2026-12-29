# Wave P1/P2 quiet-environment validation

> Historical record (2026-12-29, commit `78c3524`): the sections below up to
> `Summary` are the previous validation run under 46-64% background CPU load
> (not a quiet machine). They are kept unchanged as history. The 2026-12-29
> re-test with explicit load sampling is appended at the end of this file.
>
> Branch note (2026-12-29): the branches named in this record
> (`feat/gigaxml-p1-p2-completion`, `docs/quiet-revalidation-2026-12-29`,
> `feat/followup-decisions-2026-12-29`) were merged into `main` and deleted in
> the 2026-12-29 cleanup; commit SHAs remain traceable. See
> `docs/gigaxml-improvement-plan.md` §16.1.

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

---

## Quiet-environment re-test (2026-12-29) — 安静环境复测

This section records the 2026-12-29 quiet-window re-test on the same machine
(Windows 11 x86_64, 16 physical / 32 logical CPUs, 125.64 GiB RAM, Python
3.12.10, lxml 6.2.1, pyarrow 27.0.0, psutil 7.2.2). Worktree branch:
`docs/quiet-revalidation-2026-12-29` based on `main` @ `befffe2`. The worktree
has no local `.venv-revamp`; the interpreter is the absolute path
`E:/Openoutland.com/_env/gigaxml-revamp/.venv-revamp/Scripts/python.exe`, with
`PYTHONPATH=src` pointing at this worktree's `src/` (the audit scripts also
resolve `REPO` to this worktree). Data: `E:/Openoutland.com/_env/gigaxml-revamp/data/s100.xml`
(105,544,518 bytes, sha256 `c2ca01aa9da30724ec30da95f0045e0139b10b6eed90be73855db78596f8d6b4`),
config `docs/audit/configs/six_fields.yaml`. No product code, thresholds,
baseline files or tests were changed.

### How the quiet window was obtained (and load samples)

The machine was not quiet during the first attempts. From 16:20 until the
quiet window at 17:21 local time, the user's WSL GROMACS job (16 threads, ~15
logical CPUs) and Gaussian `l502.exe` (8 threads) kept system CPU at 55-98%
(available RAM ~71-74 GiB). Those non-quiet attempts were recorded separately in
`docs/audit/recheck-*.json` and `docs/audit/highprio-baseline.json`; they are
**not** used as quiet-environment conclusions. After the Gaussian job ended and
the first GROMACS window finished at 17:11, a second GROMACS window started
immediately, so the machine stayed at 55-70% CPU until the pause.

With the user's explicit authorization, the benchmark processes were run at
Windows `HIGH_PRIORITY_CLASS` and the GROMACS process in WSL (`gmx mdrun`,
PID 5808) was temporarily paused with `SIGSTOP` at 17:21:56 and resumed with
`SIGCONT` at 17:25:08 local (~192 seconds; the suite's `paused_seconds` field
records 197.8s including the post-resume load sampling through 17:25:14).
GROMACS returned to state `R` and ~1,150-1,500% CPU, and the post-resume load
samples were 58.3 / 55.1 / 59.6 / 64.7%. No other user process was stopped. Raw
orchestration/load record: `docs/audit/quiet-window.json`; per-run raw records:
`docs/audit/quiet-baseline.json`, `quiet-infer-types.json`,
`quiet-formats.json`, `quiet-writer-only.json`, `quiet-startup.json`.

System-wide psutil samples (1 s interval; the first sample at `t=0` is a
priming 0.0% value and does not affect medians/maxima):

| Run | Raw record | Pre-run CPU% (samples; median) | During-run CPU% (n; min / median / max; mean) | Available RAM GiB (min / median / max) | Quiet flag |
|---|---|---|---:|---:|---|
| Suite load before pause | `quiet-window.json` | 55.8 / 58.0 / 55.9 (55.9) | -- | -- | no |
| Suite load while paused | `quiet-window.json` | 3.6 / 3.2 / 5.8 / 4.2 (4.2) | -- | -- | yes |
| WS1 full write | `quiet-baseline.json` | 2.6 / 5.3 / 2.8 (2.8) | 43; 0.0 / 9.7 / 23.2; 10.9 | 73.97 / 74.22 / 74.33 | true |
| WS5 infer-types | `quiet-infer-types.json` | 11.4 / 9.9 / 8.3 (9.9) | 30; 0.0 / 10.8 / 23.6; 11.8 | 74.21 / 74.26 / 74.29 | true |
| WS6 formats | `quiet-formats.json` | 4.5 / 2.9 / 2.9 (2.9) | 32; 0.0 / 10.6 / 20.6; 11.4 | 74.09 / 74.26 / 74.32 | true |
| WS6 writer-only x3 | `quiet-writer-only.json` | 12.9 / 9.6 / 4.2 (9.6) | 50; 0.0 / 10.2 / 17.0; 10.5 | 74.13 / 74.21 / 74.38 | true |
| WS6 startup x5 | `quiet-startup.json` | 11.1 / 3.1 / 5.0 (5.0) | 1; 13.9 / 13.9 / 13.9; 13.9 | 74.39 / 74.39 / 74.39 | true |
| Suite load after resume | `quiet-window.json` | -- | 58.3 / 55.1 / 59.6 / 64.7 (58.95) | -- | no |

All five measurement runs met the harness quiet criterion (`median pre-run and
during-run CPU% < 15` and `max during-run < 25`); `load_assessment.quiet_environment`
is `true` in each raw record.

### WS1: single-core full write

Command (from the worktree, with the absolute venv interpreter):

```bash
PYTHONPATH=src E:/Openoutland.com/_env/gigaxml-revamp/.venv-revamp/Scripts/python.exe \
  docs/audit/measure_pipeline.py baseline \
  --data-dir E:/Openoutland.com/_env/gigaxml-revamp/data --source s100.xml --repeat 3
```

| Metric | Audit baseline | Quiet re-test (median of 3) | Target |
|---|---:|---:|---|
| Full write (6 fields, CSV) | 6.566s / 44,351 rec/s | **5.146s / 56,588.5 rec/s** | <=5.9s |
| Write runs | 6.497 / 6.566 / 6.992 | 5.146 / 5.116 / 5.213 | -- |
| Relative to baseline | -- | **-21.6%** | -15% aspiration ≈5.58s |
| Parse | 2.837s | 2.227s (2.227 / 2.251 / 2.031) | not worse |
| Extract | 5.922s | 4.601s (4.627 / 4.567 / 4.601) | -- |
| Peak / delta | 32.26 / 4.91 MiB | 32.08 / 5.56 MiB | delta <= baseline +1 MiB (=5.91) |
| CLI end-to-end | 8.391s / 39.18 MiB tree | 5.749s / 39.03 MiB tree | -- |
| Output bytes | 18,928,233 | 18,928,233 (all 3 write runs) | unchanged |
| Output SHA-256 | `7a7e080d2eaa7fbeb68a7973be59fa9a4f3d9a9a052348e7c8ed9f61a05ffb0d` | same | unchanged |

Conclusion: **WS1 gate and the -15% aspiration are both met** in the quiet
window: 5.146s <= 5.9s and -21.6% vs the 6.566s audit baseline (below the
≈5.58s -15% threshold), with parse/extract also faster than baseline, delta
5.56 MiB <= 5.91 MiB, output bytes and SHA-256 unchanged. The audit baseline
script deletes its temporary CSV, so the SHA-256 was verified from the quiet
writer-only CSV output (`docs/audit/quiet-writer-only.json`) and the full-CLI
extraction check (`docs/audit/recheck-outputs.json`; output content is
load-independent). The previous 46-64%-load result (5.835s / -11.1%) remains
historical and was conservative. No threshold was changed.

### WS5: bounded `--infer-types`

Command:

```bash
PYTHONPATH=src E:/Openoutland.com/_env/gigaxml-revamp/.venv-revamp/Scripts/python.exe \
  docs/audit/measure_infer_types.py \
  --data-dir E:/Openoutland.com/_env/gigaxml-revamp/data --source s100.xml --repeat 2
```

| Variant | Audit baseline | Quiet re-test (median of 2) | Target |
|---|---:|---:|---|
| Plain `inspect --json` | 9.354s; 10,035 B; sha `c8cf195c…` | 7.397s (7.231 / 7.563); 10,035 B; sha `c8cf195cc85bf2c0620f24dcb94a6af772f03c621cfefe3f8cabae47c384265d` | -- |
| `inspect --json --infer-types` | 15.314s; 10,035 B (no `value_samples`) | **7.159s (7.168 / 7.151)**; 17,928 B; sha `7d82ce30…` | <=10.5s |

Conclusion: **WS5 target met** (7.159s <= 10.5s; -53.3% vs the 15.314s audit
baseline, 2.14x faster). Plain `inspect --json` output bytes (10,035) and
SHA-256 match the audit baseline exactly. The `--infer-types` payload
intentionally differs per D3: it adds `value_samples` (7 top-level paths;
record paths sampled over 2,000 records, values capped at 32 per slot with
`truncated` flags) and `value_sampling` metadata
`{"truncated": true, "bounded": true, "sampled_records": 2000, "sample_limit": 2000, "complete": false}`;
plain inspect keeps `value_sampling: {"truncated": false}` and no
`value_samples`. The 17,928 B size is 43 bytes larger than the previous
validation's 17,885 B solely because this run uses the absolute source path
(`E:\...\s100.xml`) while the previous run used a relative `data\s100.xml`
path; the audit baseline's plain payload also used the absolute path and
matches byte-for-byte. `payloads_identical` is `false` by design.

### WS6: writer/CLI micro-optimisation and startup

Command:

```bash
PYTHONPATH=src E:/Openoutland.com/_env/gigaxml-revamp/.venv-revamp/Scripts/python.exe \
  docs/audit/measure_pipeline.py formats \
  --data-dir E:/Openoutland.com/_env/gigaxml-revamp/data --source s100.xml \
  --repeat 1 --writer-rows 291200
```

Additional writer-only repeats (3 fresh `_child-writer-only` processes per
format, same script/config/data) are recorded in `docs/audit/quiet-writer-only.json`.

Writer-only:

| Format | Audit baseline | Quiet `formats` single run | Δ vs baseline | Quiet 3-repeat median (runs) | Δ vs baseline | Output bytes | SHA-256 |
|---|---:|---:|---:|---:|---:|---:|---|
| CSV | 0.608s | 0.371s | -0.237s (-39.0%) | 0.458s (0.466 / 0.458 / 0.454) | -0.150s (-24.7%) | 18,928,233 | `7a7e080d2eaa7fbeb68a7973be59fa9a4f3d9a9a052348e7c8ed9f61a05ffb0d` |
| JSONL | 0.769s | 0.523s | -0.246s (-32.0%) | 0.628s (0.628 / 0.603 / 0.662) | -0.141s (-18.3%) | 40,768,191 | `e70388d813d917f6481d1370d4408213be3e06bf381236902fb73b2e6a846af9` |
| Parquet | 0.583s | 0.354s | -0.229s (-39.3%) | 0.317s (0.309 / 0.317 / 0.323) | -0.266s (-45.6%) | 5,023,301 | `4ec1026a325fb63fac6676d92f034f5a86de744d66c2d6bf0cc89dfed25c9b25` |

Full pipeline (same `formats` invocation, 1 run each; audit baseline is the
2-run median in `docs/audit/formats.json`):

| Format | Audit baseline | Quiet full pipeline | Δ vs baseline | Peak / delta MiB | Output bytes |
|---|---:|---:|---:|---:|---:|
| CSV | 7.023s | 5.220s | -25.7% | 31.97 / 5.49 | 18,928,233 |
| JSONL | 6.889s | 5.297s | -23.1% | 31.96 / 5.46 | 40,768,191 |
| Parquet | 6.367s | 4.618s | -27.5% | 47.93 / 21.52 | 5,023,301 |

Startup (`--version`, 5 fresh runs, `docs/audit/quiet-startup.json`):
0.065 / 0.061 / 0.061 / 0.054 / 0.063s, median **0.061s** vs the audit's
0.238s (-74.4%) and the previous 0.066s; target "not worse than baseline"
met. Output bytes match the audit baseline for all three formats; the CSV
SHA-256 matches the documented baseline hash, and the JSONL/Parquet hashes
above are identical between the quiet writer-only output and the full CLI
output verification (`docs/audit/recheck-outputs.json`). The audit baseline
records bytes for JSONL/Parquet but not their SHA-256 values.

Conclusion: **WS6 startup, output bytes and CLI-surface checks pass.** The
previous WS6 writer-only "inconclusive under load" item is now resolved with
quiet-window measurements: the documented `formats` single run shows
improvements of 0.229-0.246s (all three formats at/above the >=0.2s lower
estimate), while the more conservative 3-repeat median shows Parquet clearly
meeting the >=0.2s lower estimate (-0.266s) and CSV/JSONL improving by
0.150s / 0.141s, slightly below the 0.2s lower estimate. Writer-only is
therefore **partially met / borderline** relative to the plan's 0.2-0.4s
estimate: improvement is real in every format and there is no regression, but
CSV/JSONL do not clear the 0.2s lower bound on the 3-repeat median. No
threshold or product code was changed.

### Optional WS8 and non-quiet attempts

WS8 (`--workers`) was not re-run in the quiet window (optional per the task;
skipped to keep the GROMACS pause short). The existing record
`docs/ws8-parallel-benchmark.md` stands: `s400` 16 workers 4.171s /
279,276 rec/s (5.85x vs `--workers 1` 24.381s), full-layer target >=240k rec/s
met, below the 6-8x estimate but above the 4x stop line, SHA-256 identical to
single-process; its "16 logical CPUs" machine line differed from this machine's
16 physical / 32 logical CPUs, and that difference was closed by
`docs/gigaxml-improvement-plan.md` §15.2 (the benchmark document now records
16 physical / 32 logical CPUs, with its benchmark numbers unchanged).

Non-quiet attempts before the quiet window (explicitly **not** quiet results;
kept for traceability): `docs/audit/recheck-baseline.json` (during-run CPU
median 91.8%; write 8.873s), `recheck-infer-types.json` (90.4%; infer-types
11.705s), `recheck-formats.json` (77.6%; writer-only 0.419 / 0.591 / 0.311s),
`recheck-startup.json` (0.092s), `recheck-outputs.json` (bytes/SHA match;
during-run median 71.8%), and `highprio-baseline.json` (HIGH priority without
pausing GROMACS; during-run median 63.7%; write 6.689s, still above 5.9s due
to SMT/memory contention from the 16-thread GROMACS job).

### Quiet re-test summary

| Workstream | Quiet result |
|---|---|
| WS1 full write <=5.9s | **Met** (5.146s, -21.6% vs 6.566s; -15% aspiration also met; delta 5.56 MiB <= 5.91; bytes/SHA unchanged) |
| WS5 infer-types <=10.5s | **Met** (7.159s, -53.3%; plain 7.397s, 10,035 B / SHA identical to baseline; bounded `value_samples` + metadata) |
| WS6 startup / bytes / CLI surface | **Met** (startup 0.061s vs 0.238s; bytes unchanged; CSV SHA matches; JSONL/Parquet hashes recorded) |
| WS6 writer-only >=0.2-0.4s estimate | **Partially met / borderline** (formats single: -0.237 / -0.246 / -0.229s; 3-repeat median: -0.150 / -0.141 / -0.266s; Parquet meets, CSV/JSONL slightly below 0.2s on the median) |

No product code or thresholds were changed by this re-test.

---

## WS2 desktop quiet re-test (2026-12-29) — WS2 桌面流程安静窗口复测

This section records the WS2 desktop-workflow re-test requested in the
2026-12-29 follow-up card. It is appended to the history above and does not
change earlier numbers or thresholds.

### Environment and method

- Windows 11 x86_64, 16 physical / 32 logical CPUs, 125.64 GiB RAM, Python
  3.12.10, lxml 6.2.1, PySide6 6.12.1, psutil 7.2.2.
- Worktree branch `feat/followup-decisions-2026-12-29` based on `main` @
  `4406b32`; interpreter
  `E:/Openoutland.com/_env/gigaxml-revamp/.venv-revamp/Scripts/python.exe` with
  `PYTHONPATH=<worktree>/src`; `QT_QPA_PLATFORM=offscreen`.
- Data: `E:/Openoutland.com/_env/gigaxml-revamp/data/s100.xml`
  (105,544,518 bytes, sha256
  `c2ca01aa9da30724ec30da95f0045e0139b10b6eed90be73855db78596f8d6b4`).
- The original `docs/audit/measure_desktop.py` drives the three panels in
  isolation and was **not modified**. After WS2 the Execution panel no longer
  starts an `inspect` child without a shared report (`_probe_total` only reads
  the shared report), so the isolated script would wait for its 120 s timeout
  on `execution.total()`. An equivalent scratch harness
  (`~/.capy/work/ws2_desktop_counted.py`) therefore drives the real
  `MainWindow` wiring: document open -> Structure analyze (the single full
  inspect) -> select `/catalog/products/product` (example-values sample) ->
  Fields regenerate from candidate with `--infer-types` (bounded 200-record
  sample) -> Execution total from the shared report. It wraps
  `CliProcess.start` to count every CLI child and records per-step times.

### Quiet window: GROMACS pause and load samples

With the user's explicit authorization, the WSL GROMACS process (`gmx mdrun`,
PID 5808 in the Ubuntu-24.04 distro, state `R`, ~1,368% CPU) was paused with
`SIGSTOP` at 17:50:58 local and resumed with `SIGCONT` at 17:52:07 local
(69.2 s pause; 8 s settle plus load sampling, three desktop runs, and 2 s
post-resume settle). No other process was stopped.

| Phase | System CPU% samples (median) | Available RAM (GiB) |
|---|---|---:|
| Before pause (GROMACS running) | 69.9 / 62.9 / 64.1 (64.1) | 71.52 |
| While paused (GROMACS state `T` confirmed) | 3.7 / 5.2 / 33.6 / 11.0 (8.1) | 72.01 |
| After resume (GROMACS state `R`, ~1,333% CPU) | 62.8 / 67.0 / 68.4 / 63.6 (65.3) | 71.68 |

Residual load: the harness `quiet_environment` flag is `false` for all three
runs because unrelated processes not covered by the pause authorization
(MsMpEng, WPS/`wpp.exe`/`wpscloudsvr.exe`, Edge, other agent sessions) kept
system CPU at pre-run medians 13.6 / 31.8 / 13.6% and during-run medians
25.4 / 34.8 / 27.0% (max 44.4%) while GROMACS itself was confirmed paused.
They were not stopped. The measurements are therefore "GROMACS-paused with
documented residual background load", not a strictly idle machine; the WS2
gate is nevertheless met.

### Results

| Step | Audit baseline (`desktop.json`, 4 full inspects) | Run 1 | Run 2 | Run 3 | Median | Median Δ vs baseline |
|---|---:|---:|---:|---:|---:|---:|
| Execution total probe | 7.513 s (full inspect) | 0.000 s | 0.000 s | 0.000 s | **0.000 s** | -7.513 s (no child; total 291,200 from shared report) |
| Structure analyze | 7.416 s (full inspect) | 7.779 s | 8.424 s | 7.855 s | **7.855 s** | +0.439 s (single full inspect, residual load) |
| Structure example chain | 8.028 s (`inspect --generate-config` + `sample -n 1`) | 0.295 s | 0.293 s | 0.294 s | **0.294 s** | -7.734 s (one `sample -n 1` child only) |
| Fields regenerate (`--infer-types`) | 12.211 s (full inspect + value sampling) | 0.391 s | 0.328 s | 0.329 s | **0.329 s** | -11.882 s (one bounded 200-record `sample` child) |
| **Workflow sum** | **35.168 s** | **8.465 s** | **9.045 s** | **8.478 s** | **8.478 s** | **-26.690 s (4.15x faster)** |
| Workflow wall (open -> finish) | -- | 8.471 s | 9.049 s | 8.481 s | 8.481 s | -- |
| Harness child wall | -- | 8.886 s | 9.453 s | 8.869 s | 8.886 s | -- |
| Full `inspect` children | 4 | 1 | 1 | 1 | **1** | 4 -> 1 |
| `sample` children | -- | 2 | 2 | 2 | **2** | -- |
| Total CLI children | -- | 3 | 3 | 3 | **3** | -- |

All three runs returned 5 candidates, 18 paths, execution total 291,200,
example values present, and a valid Fields result ("7 fields · types inferred
from 200 sampled records"). The target (`measure_desktop` workflow <=10 s and
1 full inspect) is **met** in every run; the plan's ~8 s expectation is met on
the median (8.478 s) and run 1/3, with run 2 at 9.045 s under higher residual
load. No threshold, product code or baseline file was changed. Raw records:
`docs/audit/ws2-quiet-1.json`, `ws2-quiet-2.json`, `ws2-quiet-3.json`, and the
orchestration/summary record `docs/audit/ws2-quiet-window.json`.
