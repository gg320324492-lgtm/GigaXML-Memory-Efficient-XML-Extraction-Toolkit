# WS9 inspect report cache evaluation

Status: **evaluated 2026-12-29; later implemented as opt-in on 2026-12-29** — see
`docs/ws9-cache-implementation.md` for the implementation, privacy review and
benchmark. The evaluation below is kept as the decision record that set the five
conditions.

Original status: **evaluated, not implemented**. No product code or CLI surface changed.

## Proposal under evaluation

An opt-in local cache for `gigaxml inspect --json`, default off, keyed by source
identity and inspect options. The cache would store the JSON report so a repeated
inspect of an unchanged large file could skip the full parse. It would never replace
the full scan as the default behaviour.

## Feasibility measurements

Measured on the local Windows machine with the repository venv (Python 3.12.10,
lxml 6.2.1). Inspect timings are from `docs/audit/inspect.json` and
`docs/audit/inspect_bytes.json`; SHA-256 costs are a fresh read of the source file.

| Source | Size | Inspect time | SHA-256 time | Report bytes |
|---|---:|---:|---:|---:|
| `s10.xml` | 10.5 MB | 1.049s (audit) / 0.857s (fresh) | 0.008s | ~9.6 KB |
| `s100.xml` | 105.5 MB | 9.197s (audit) / 7.680s (fresh) | 0.076s | ~9.7 KB |
| `s400.xml` | 423.0 MB | 37.28s (audit) | 0.286s | ~9.7 KB |

A simulated cache hit (returning the stored ~10 KB JSON) is effectively free
(<0.001s), so the potential saving is large for repeated inspects of the same
large file: roughly 37s to 0.3s on `s400` if the key includes SHA-256, or to
near-zero if the key trusts size+mtime alone.

## Key, invalidation and correctness

- **Path + size + mtime alone is not a safe key.** mtime can be preserved across
  edits and size can collide; a stale report would silently change inspect output.
  Adding SHA-256 makes the key content-addressed, but costs a full read on every
  invocation: 0.286s on `s400` (about 0.8% of the 37s inspect), 0.076s on `s100`
  (about 1% of 7.7s), and 0.008s on `s10` (about 1% of 0.86s). That is acceptable
  for a hit, but it is still a full-file read on every miss.
- **The key must also include every inspect option and the report schema/tool
  version.** `inspect` has depth/path limits, sampling options, type-inference
  flags, candidate selection and namespace handling; a cache keyed only on the
  source would return a report produced under different options or an older tool
  version. The report itself carries schema/version metadata, but the cache key
  still has to encode the request.
- **Concurrency and corruption need a real design.** Two inspect processes can
  race on the same key; writes need a temporary file plus atomic replace, a
  reader must tolerate a truncated/corrupt cache entry by falling back to a full
  inspect, and Windows file locking/replace semantics need tests. A disk cap and
  eviction policy are also required because reports are small but unbounded in
  count.

## Privacy and default safety

- The cached JSON is not just a hash: it contains the source path, candidate
  paths, field names, attribute names, child tags and namespace URIs. That is
  schema metadata about the user's document, and on a shared machine it would be
  written to a cache directory the user may not expect `inspect` to touch.
- An opt-in-only cache can keep the default output, exit codes and filesystem
  behaviour unchanged, but "privacy safe" cannot be proven for the opt-in path
  without an explicit location, permission model, retention/clear command and
  documentation. The repository has no existing cache directory or cache
  permission contract to reuse.
- The plan's gate is explicit: if default invariance and privacy safety cannot be
  proven, the cache does not enter the product. This evaluation does not prove
  them, and there is no user-demand evidence for a cache yet.

## Decision

**Do not implement the WS9 cache in this wave.** Keep the evaluation as input for
a later product decision. If revisited, require all of the following before
shipping:

1. Explicit opt-in flag (default off) with a documented cache location, size cap,
   eviction and clear command.
2. Content-addressed key including source SHA-256, all inspect options and the
   tool/report schema version.
3. Atomic write, concurrent-reader safety, corrupt-entry fallback, and permission
   tests on Windows/macOS/Linux.
4. Tests proving default output, exit codes and filesystem writes are unchanged
   when the cache is off, plus hit/miss/invalidation/concurrency/corruption
   tests and a repeat-inspect benchmark.
5. A privacy review of the stored paths/field names and the cache directory
   permissions.

Until then, `inspect` remains uncached and always performs the full scan.

**Status update (2026-12-29):** the cache was later implemented as opt-in (default off) —
see `docs/ws9-cache-implementation.md` and `docs/gigaxml-improvement-plan.md` §15.3. The
evaluation above is kept as the original decision record that set the five conditions.
