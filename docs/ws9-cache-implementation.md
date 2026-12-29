# WS9 opt-in inspect cache: implementation and privacy review

Status: **implemented as opt-in only (default off)**. No runtime dependency was added;
the cache uses the Python standard library and reuses the existing report dataclasses
and JSON rendering. The default `inspect` path remains an uncached full scan with
unchanged output bytes, exit codes and filesystem behaviour.

## What shipped

- `src/gigaxml/inspection/cache.py`: content-addressed key, streaming SHA-256, full
  precision report payload round-trip, atomic sibling publish, LRU pruning, clear
  helper, platform default cache directory.
- `src/gigaxml/cli_pkg/inspect_cmd.py`: explicit opt-in flags and cache orchestration
  around `inspect_document`; the scanner/report core was not changed.
- `src/gigaxml/cli.py`: `inspect --cache`, `--cache-dir DIR`, `--clear-cache`; the
  positional `source` is optional only for `--clear-cache`.
- `tests/unit/test_inspect_cache.py`, `tests/integration/test_inspect_cache_cli.py`:
  key, round-trip, corruption, concurrency, permissions/locking, default invariance,
  clear, stdin refusal and byte-identity tests.
- `docs/audit/ws9-cache-benchmark.json`: raw s100 cold/warm/uncached benchmark.

## CLI surface and default-off guarantee

```bash
gigaxml inspect big.xml --json                      # default: uncached full scan
gigaxml inspect big.xml --json --cache              # opt-in, per-user default dir
gigaxml inspect big.xml --json --cache-dir DIR      # opt-in, explicit directory (implies --cache)
gigaxml inspect --clear-cache                       # remove default cache entries and exit
gigaxml inspect --clear-cache --cache-dir DIR       # remove entries in DIR and exit
```

- With neither `--cache` nor `--cache-dir`, the cache module's lookup/store helpers are
  never called and `default_cache_dir()` is not consulted; no cache directory or file is
  created. `test_cache_is_off_by_default_and_touches_no_files` asserts the filesystem
  tree is unchanged and the default-dir helper is not called.
- `--cache-dir DIR` implies `--cache`; an empty `--cache-dir` is a usage error (exit 2).
- `--clear-cache` without a source clears and exits 0; combining it with a source is a
  usage error (exit 2). A missing cache directory clears as 0 entries without creating it.
- stdin (`-`) and non-regular sources skip the cache with a stderr warning and run the
  normal inspect; a failed inspect (malformed XML, missing file, etc.) never creates a
  cache directory or entry.
- Cache hits and misses print nothing extra: stdout, stderr and exit code are identical
  with cache on or off. Rendering always goes through the same `print(json.dumps(
  report.to_dict(), ...))`, `report.to_text()` and `render_config()` code paths as the
  uncached run, so `--json`, text and `--generate-config` bytes match.

## Storage layout and location

Default per-user location (no directory is created until an opt-in cache write):

| Platform | Default directory |
|---|---|
| Windows | `%LOCALAPPDATA%\gigaxml\inspect-cache` (fallback `~\AppData\Local\...`) |
| macOS | `~/Library/Caches/gigaxml/inspect-cache` |
| Linux/other POSIX | `$XDG_CACHE_HOME/gigaxml/inspect-cache`, else `~/.cache/gigaxml/inspect-cache` |

`--cache-dir DIR` overrides the location for both reads/writes and `--clear-cache`.

Each entry is `<key_digest>.json` where `key_digest` is the SHA-256 of the canonical
JSON key. The envelope is plain JSON:

```json
{
  "cache_schema_version": 1,
  "tool_version": "2.0.0",
  "report_schema_version": 1,
  "key": { "...": "the canonical key fields" },
  "key_digest": "<64 hex>",
  "created_at": "2026-12-29T...Z",
  "report": { "...": "full-precision report payload" }
}
```

The payload stores every `InspectionReport` field at full float precision (not the
rounded `to_dict()` view), including candidates, paths, namespaces, sampling metadata
and `value_samples`. Reconstructing the report reproduces `to_dict()`, `to_text()` and
`render_config()` byte-for-byte.

## Key definition

The key is content-addressed, never path+size+mtime alone:

- `source`: the exact source string passed to `inspect` (the report embeds it, so a
  different spelling/path must not reuse a report whose `source` field would differ).
- `source_sha256`: streaming SHA-256 over the whole file (1 MiB chunks, one pass). A
  cache hit still computes this hash, so changed content always misses.
- `source_size`: bytes read by the hash pass.
- `options`: `max_paths`, `max_depth`, `collect_values` (true for `--infer-types` or
  `--infer-types-all`), `value_sample_records` (`null` for `--infer-types-all`, else
  `--infer-types-sample`, default 2000), `sample_bytes`, `sample_records`, and
  `namespaces` (always `null` today because `inspect` has no namespace CLI option;
  namespaces are derived from document content and covered by `source_sha256`; any
  future namespace option must be added here and bump `CACHE_SCHEMA_VERSION`).
- Versions: `cache_schema_version` (envelope/key shape), `report_schema_version`
  (payload/report fields), `tool_version` (`gigaxml.__version__`).
- Rendering-only flags (`--json`, `--generate-config`, `--candidate`) are intentionally
  excluded because they render the same report; the stored report is rendered through
  the normal code path on a hit.

On a miss the source is read twice (one streaming hash pass, one inspect pass). Before
storing, the file's size and mtime are compared with the post-hash stat; if the source
changed during the inspect, the entry is not stored. On a hit only the hash read and the
small cache-file read happen. This stat guard is not a full transactional snapshot: an
in-place edit that preserves both size and mtime during the hash/inspect window remains
a residual race (same as any content-addressed cache without holding the file open).

## Concurrency, atomic publish, corruption and limits

- **Atomic publish**: entries are written to a unique sibling temp file created with
  `Path.with_name(f"{target.name}.{pid}.{uuid}.tmp")` (no `tempfile`), then published
  with `temp.replace(target)`. The temp file is in the same directory/device, satisfying
  `tests/integration/test_output_durability.py`'s `with_name` structural rule and
  sibling-device check. There is no fsync/crash-durability promise; a crash may leave a
  stale temp file, which pruning/clearing removes.
- **Concurrency**: readers treat any missing/unreadable/corrupt file as a miss; writers
  use unique temp names and atomic replace. On Windows a replace onto a file held open
  by another handle can fail with `PermissionError`; the writer retries briefly, then
  gives up silently (the old entry or no entry remains) so inspect output is never
  affected. Multi-thread and multi-process tests cover same-key races.
- **Corruption fallback**: invalid JSON, truncation, wrong envelope version/tool
  version/report schema version, key/digest mismatch, or malformed report payload all
  return `None` from `load_cached_report`, causing a full inspect; a successful inspect
  then rewrites a valid entry.
- **Limits/eviction**: default cap is **32 MiB or 256 entries** (`DEFAULT_MAX_BYTES`,
  `DEFAULT_MAX_ENTRIES`). After a publish, `prune_cache` removes least-recently-used
  entries (LRU by mtime; a cache hit refreshes mtime) until both caps hold, and removes
  stale partial temp files older than one hour. Pruning is best-effort and concurrency
  safe enough that a rare race can only cause an extra miss, never a wrong report.
- **Clear command**: `gigaxml inspect --clear-cache [--cache-dir DIR]` removes only files
  matching the entry (`<64hex>.json`) or temp (`<64hex>.json.<pid>.<hex>.tmp`) patterns;
  unrelated files and subdirectories are left untouched. A missing directory is a no-op.

## Permissions and privacy review

The cached JSON is schema metadata, not just a hash: it contains the source path, field
names, candidate paths, attribute/child tag names, namespace URIs, counts, and (when
`--infer-types`/`--infer-types-all` was used) sampled values. The opt-in path therefore
documents its storage and protection:

- **Default off**: no cache directory or file exists or is touched unless the user passes
  `--cache` or `--cache-dir`; default inspect reads/writes nothing extra.
- **Location**: the default is a per-user cache directory under the user's profile
  (`%LOCALAPPDATA%` on Windows, `~/Library/Caches` on macOS, `~/.cache` or
  `$XDG_CACHE_HOME` elsewhere). On POSIX the leaf cache directory is created/chmodded to
  `0700` and entry/temp files to `0600`, so other users cannot list or read them. On
  Windows the default under `%LOCALAPPDATA%` inherits the user-profile ACL (restricted to
  the user, SYSTEM and administrators); the stdlib does not manipulate Windows ACLs, and
  an explicit `--cache-dir` inherits whatever ACL its parent has. Users pointing
  `--cache-dir` at a shared location should create a private directory first.
- **Retention**: entries remain until evicted by the LRU/size cap or removed with
  `--clear-cache`. There is no automatic expiry or background deletion. Clearing removes
  only gigaxml cache files, not the directory itself.
- **Residual risks**:
  - Same-user processes (and administrators) can read the cache; there is no encryption
    or per-entry access control beyond the directory/file permissions above.
  - Source paths, schema names and sampled values persist in the cache until eviction or
    clear; backups, sync tools or disk forensics may copy them.
  - An explicit `--cache-dir` under a world-readable parent inherits that parent's ACL on
    Windows (and chmodding the leaf to `0700` on POSIX still leaves the path name
    visible); choose a private location.
  - The cache is plain JSON and not integrity-authenticated: another process with write
    access to the user's cache could alter a report while leaving the key; the key
    validation catches accidental mismatch/corruption, not a malicious same-user edit.
  - A file changed in place with identical size and mtime during the hash/inspect window
    could produce a report stored under the old hash (see above); normal edits change
    the hash and invalidate.
  - `inspect --cache` still reads the full source once to hash it on every hit; on very
    slow storage the hash cost is the hit floor.

## Five-condition gate checklist

1. **Explicit opt-in, default off**: `--cache`/`--cache-dir` flags; default path
   unchanged; no directory/file when off; location/cap/eviction/clear documented above;
   tests assert no filesystem change and no default-dir call when off.
2. **Content-addressed key**: streaming SHA-256 (recomputed on hit) + source path/size +
   every report-affecting inspect option + cache/report/tool versions; output bytes
   identical on/off for JSON, text and generated config; option/content/version
   invalidation tests.
3. **Concurrency/persistence/corruption**: sibling temp + `Path.replace` via
   `with_name` (no `tempfile`), concurrent thread/process tests, corrupt/truncated
   fallback, LRU size/entry caps, clear command, POSIX mode tests and Windows locked-file
   behaviour test.
4. **Tests and benchmark**: unit + CLI integration tests, default invariance, hit/miss,
   content/option/version invalidation, concurrency/corruption, repeat s100 benchmark
   with SHA cost recorded in `docs/audit/ws9-cache-benchmark.json`.
5. **Privacy review**: data contents, default location, POSIX/Windows permissions,
   retention/clear, residual risks documented in this file.

## Repeat inspect benchmark (s100)

Raw record: `docs/audit/ws9-cache-benchmark.json` (rerun on clean HEAD `02e2d3c`
at 2026-12-29 18:20 +0800). Environment: Windows 11 x86_64, 16 physical / 32 logical
CPUs, 125.64 GiB RAM, Python 3.12.10, lxml 6.2.1; source `data/s100.xml` (105,544,518
bytes, sha256 `c2ca01aa9da30724ec30da95f0045e0139b10b6eed90be73855db78596f8d6b4`).
GROMACS was running during this benchmark (no quiet-window pause was requested for it);
system CPU samples were 71.0 / 74.4 / 77.0% before and 55.0 / 57.3 / 60.2% after, with
during-run medians 75.4 / 76.2% (uncached) and 64.4 / 67.5% (cold); available memory
was ~74.5 GiB. All runs exited 0 with empty stderr and stdout 10,035 bytes / sha256
`c8cf195cc85bf2c0620f24dcb94a6af772f03c621cfefe3f8cabae47c384265d` (identical to
the audit baseline plain-inspect hash).

| Mode | Runs (seconds) | Median | Output bytes / sha256 | Cache entry |
|---|---|---:|---|---|
| Uncached `inspect s100 --json` | 9.2499 / 9.2240 | **9.2370s** | 10,035 B / `c8cf195c…` | none |
| Cold `--cache` (fresh dir, hash + full inspect + write) | 7.9240 / 8.1838 | **8.0539s** | 10,035 B / `c8cf195c…` | 8,658 B, 1 entry (`954a79a3…json`) |
| Warm `--cache` (hash + cache read + render) | 0.2550 / 0.2375 / 0.2328 | **0.2375s** | 10,035 B / `c8cf195c…` | same entry |
| SHA-256 only (`cache.hash_source`, 9 runs in 3 subprocesses) | 0.0674–0.0815 | **0.0721s** | -- | -- |

- Warm speedup vs the uncached run on this machine: **38.89x** (9.2370s -> 0.2375s);
  vs the audit plain-inspect baseline 9.197s it is ~38.7x.
- The warm hit still streams the full 105.5 MB source once to compute SHA-256
  (0.0721s median, ~30% of the 0.2375s warm wall; the rest is CLI startup/imports,
  cache JSON read and report rendering). Cold cost is within noise of uncached under
  the load above; in this rerun cold was faster than uncached because system load
  dropped from 71–77% before the run to 55–60% afterward, so no cold speedup should
  be read from the table.
- `--infer-types`/sampling options are part of the key and are covered by the option
  invalidation tests; the benchmark measures the common plain `--json` repeated case.

## Verification commands

```bash
PYTHONPATH=src python -m pytest tests/unit/test_inspect_cache.py \
  tests/integration/test_inspect_cache_cli.py -q
PYTHONPATH=src python -m pytest tests/unit/test_cli_surface.py \
  tests/integration/test_output_durability.py \
  tests/integration/test_inspection_architecture.py \
  tests/integration/test_inspect_cli.py \
  tests/integration/test_inspect_sampling.py -q
```

Recorded results on HEAD `02e2d3c` (Part 3 implementation commit) plus the Part 3
docs changes:

- Cache unit + CLI integration tests: **49 passed in 3.57s**.
- Targeted affected suites (cache tests plus `test_cli_surface`,
  `test_output_durability`, `test_inspection_architecture`, `test_inspect_cli`,
  `test_inspect_sampling`, `test_inspect_namespaces`, `test_cli_architecture`,
  `test_exit_codes`): **170 passed in 13.93s**.
- `tests/unit tests/golden tests/security tests/web`: **1015 passed, 1 skipped**
  (`test_version` skips when HEAD is not a tag).
- Full `tests/integration`: **1285 passed, 7 warnings in 639.92s** (the 7 warnings
  are pre-existing Qt drag-event deprecation warnings).
- Gates: `ruff check .`, `ruff format --check .`, `tools/check_comments.py`,
  `tools/ci_selfcheck.py shape`, `tracked`, `deps` all pass.

Full related suites and lint/self-check results are also recorded in the plan's §15.3.
