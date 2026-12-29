"""Opt-in local cache for ``inspect`` reports.

The cache is off by default. When explicitly enabled it stores a report under a
content-addressed key (source SHA-256, source path, every report-affecting inspect
option, and the cache/report/tool versions) so a repeated inspect of an unchanged
document can reuse the stored report without walking the document again. A cache
hit still hashes the source, so changed content misses.

Entries are small JSON documents written beside their final path and published by
rename. A truncated, corrupt, stale or unreadable entry is treated as a miss and
the caller falls back to a full inspect. Writes are best-effort: a cache failure
must never change inspect output or exit code. See ``docs/ws9-cache-implementation.md``
for the storage layout, limits, permissions, privacy notes and clear command.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from gigaxml import __version__
from gigaxml.inspection.models import Candidate, InspectionReport, PathEntry, ValueSample

__all__ = [
    "CACHE_SCHEMA_VERSION",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MAX_ENTRIES",
    "HASH_CHUNK_SIZE",
    "REPORT_SCHEMA_VERSION",
    "TOOL_VERSION",
    "cache_key",
    "cache_key_digest",
    "clear_cache",
    "default_cache_dir",
    "hash_source",
    "load_cached_report",
    "prune_cache",
    "report_from_payload",
    "report_to_payload",
    "store_report",
]

#: Version of the cache envelope and key shape. Bump when either changes.
CACHE_SCHEMA_VERSION: Final[int] = 1

#: Version of the serialized report payload. Bump when report fields change.
REPORT_SCHEMA_VERSION: Final[int] = 1

#: Package version, so a tool upgrade does not reuse reports from older code.
TOOL_VERSION: Final[str] = __version__

#: Streaming hash chunk size. One MiB keeps hashing bounded and cache-friendly.
HASH_CHUNK_SIZE: Final[int] = 1 << 20

#: Default on-disk budget: at most 32 MiB or 256 entries, whichever binds first.
DEFAULT_MAX_BYTES: Final[int] = 32 * 1024 * 1024
DEFAULT_MAX_ENTRIES: Final[int] = 256

_ENTRY_NAME = re.compile(r"^[0-9a-f]{64}\.json$")
_TEMP_NAME = re.compile(r"^[0-9a-f]{64}\.json\.\d+\.[0-9a-f]+\.tmp$")
_STALE_TEMP_SECONDS: Final[float] = 3600.0
_PUBLISH_ATTEMPTS: Final[int] = 5


def default_cache_dir(
    *,
    platform_name: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the per-user default cache directory for this platform.

    Windows uses ``%LOCALAPPDATA%``, macOS ``~/Library/Caches``, and other
    platforms ``$XDG_CACHE_HOME`` or ``~/.cache``. The final directory is
    ``gigaxml/inspect-cache``. No directory is created here.
    """
    system = platform_name if platform_name is not None else sys.platform
    environment = os.environ if env is None else env
    user_home = Path.home() if home is None else home
    if system == "win32":
        local = environment.get("LOCALAPPDATA")
        base = Path(local) if local else user_home / "AppData" / "Local"
        return base / "gigaxml" / "inspect-cache"
    if system == "darwin":
        return user_home / "Library" / "Caches" / "gigaxml" / "inspect-cache"
    xdg = environment.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else user_home / ".cache"
    return base / "gigaxml" / "inspect-cache"


def hash_source(source: str | Path, *, chunk_size: int = HASH_CHUNK_SIZE) -> tuple[str, int]:
    """Stream ``source`` once and return ``(sha256_hex, bytes_read)``.

    Raises:
        OSError: the file cannot be read.
        ValueError: ``chunk_size`` is not positive.
    """
    if chunk_size < 1:
        raise ValueError(f"chunk_size must be at least 1, got {chunk_size}")
    digest = hashlib.sha256()
    total = 0
    with Path(source).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def cache_key(
    source: str,
    source_sha256: str,
    source_size: int,
    *,
    max_paths: int,
    max_depth: int,
    collect_values: bool,
    value_sample_records: int | None,
    sample_bytes: int | None,
    sample_records: int | None,
    tool_version: str | None = None,
    report_schema_version: int | None = None,
    cache_schema_version: int | None = None,
) -> dict[str, object]:
    """Build the canonical cache key for one inspect request.

    The key includes the source path exactly as given (the report embeds it), the
    streamed content SHA-256 and byte size, every option that changes the report,
    and the cache/report/tool versions. Rendering-only flags (``--json``,
    ``--generate-config``, ``--candidate``) are intentionally excluded because
    they render the same report. ``inspect`` has no namespace option; namespaces
    come from document content and are covered by the content hash.
    """
    resolved_tool = TOOL_VERSION if tool_version is None else tool_version
    resolved_report = (
        REPORT_SCHEMA_VERSION if report_schema_version is None else report_schema_version
    )
    resolved_cache = CACHE_SCHEMA_VERSION if cache_schema_version is None else cache_schema_version
    return {
        "cache_schema_version": resolved_cache,
        "tool_version": resolved_tool,
        "report_schema_version": resolved_report,
        "source": source,
        "source_sha256": source_sha256,
        "source_size": source_size,
        "options": {
            "collect_values": collect_values,
            "max_depth": max_depth,
            "max_paths": max_paths,
            "namespaces": None,
            "sample_bytes": sample_bytes,
            "sample_records": sample_records,
            "value_sample_records": value_sample_records,
        },
    }


def cache_key_digest(key: Mapping[str, object]) -> str:
    """SHA-256 of the canonical JSON encoding of ``key``."""
    canonical = json.dumps(key, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _require_mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a JSON object")
    return value


def _require_list(value: object, name: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a JSON array")
    return value


def _require_str(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _require_int(value: object, name: str, *, optional: bool = False) -> int | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _require_float(value: object, name: str, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    return float(value)


def _require_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


def _require_str_tuple(value: object, name: str) -> tuple[str, ...]:
    items = _require_list(value, name)
    if not all(isinstance(item, str) for item in items):
        raise ValueError(f"{name} must contain only strings")
    return tuple(str(item) for item in items)


def _require_str_dict(value: object, name: str) -> dict[str, str]:
    mapping = _require_mapping(value, name)
    if not all(isinstance(key, str) and isinstance(item, str) for key, item in mapping.items()):
        raise ValueError(f"{name} must map strings to strings")
    return {str(key): str(item) for key, item in mapping.items()}


def report_to_payload(report: InspectionReport) -> dict[str, object]:
    """Serialize an :class:`InspectionReport` with full float precision."""
    return {
        "source": report.source,
        "input_mb": report.input_mb,
        "elements_seen": report.elements_seen,
        "max_depth_seen": report.max_depth_seen,
        "max_depth_limit": report.max_depth_limit,
        "depth_truncated": report.depth_truncated,
        "max_paths": report.max_paths,
        "paths_truncated": report.paths_truncated,
        "untracked_occurrences": report.untracked_occurrences,
        "untracked_examples": list(report.untracked_examples),
        "namespaces": dict(report.namespaces),
        "shadowed_prefixes": list(report.shadowed_prefixes),
        "unmapped_namespaces": list(report.unmapped_namespaces),
        "paths": [
            {
                "path": entry.path,
                "depth": entry.depth,
                "count": entry.count,
                "attribute_names": list(entry.attribute_names),
                "child_tags": list(entry.child_tags),
                "dominant_shape_count": entry.dominant_shape_count,
                "distinct_shapes": entry.distinct_shapes,
                "shapes_truncated": entry.shapes_truncated,
            }
            for entry in report.paths
        ],
        "candidates": [
            {
                "path": candidate.path,
                "depth": candidate.depth,
                "score": candidate.score,
                "count": candidate.count,
                "repeat_score": candidate.repeat_score,
                "shape_consistency": candidate.shape_consistency,
                "attribute_names": list(candidate.attribute_names),
                "child_tags": list(candidate.child_tags),
                "namespaces": dict(candidate.namespaces),
            }
            for candidate in report.candidates
        ],
        "value_samples": {
            path: {
                slot: {
                    "values": list(sample.values),
                    "observed": sample.observed,
                    "truncated": sample.truncated,
                }
                for slot, sample in by_slot.items()
            }
            for path, by_slot in report.value_samples.items()
        },
        "values_truncated": report.values_truncated,
        "value_sampling": dict(report.value_sampling),
        "preliminary": report.preliminary,
        "complete": report.complete,
        "sampled_bytes": report.sampled_bytes,
        "sampled_records": report.sampled_records,
    }


def report_from_payload(payload: object) -> InspectionReport:
    """Reconstruct an :class:`InspectionReport` from :func:`report_to_payload`.

    Raises:
        ValueError: the payload is missing fields or has the wrong types.
    """
    data = _require_mapping(payload, "report")
    raw_paths = _require_list(data.get("paths"), "report.paths")
    paths = []
    for index, raw in enumerate(raw_paths):
        entry = _require_mapping(raw, f"report.paths[{index}]")
        paths.append(
            PathEntry(
                path=_require_str(entry.get("path"), "path"),
                depth=int(_require_int(entry.get("depth"), "depth") or 0),
                count=int(_require_int(entry.get("count"), "count") or 0),
                attribute_names=_require_str_tuple(entry.get("attribute_names"), "attribute_names"),
                child_tags=_require_str_tuple(entry.get("child_tags"), "child_tags"),
                dominant_shape_count=int(
                    _require_int(entry.get("dominant_shape_count"), "dominant_shape_count") or 0
                ),
                distinct_shapes=int(
                    _require_int(entry.get("distinct_shapes"), "distinct_shapes") or 0
                ),
                shapes_truncated=_require_bool(entry.get("shapes_truncated"), "shapes_truncated"),
            )
        )
    raw_candidates = _require_list(data.get("candidates"), "report.candidates")
    candidates = []
    for index, raw in enumerate(raw_candidates):
        candidate = _require_mapping(raw, f"report.candidates[{index}]")
        candidates.append(
            Candidate(
                path=_require_str(candidate.get("path"), "path"),
                depth=int(_require_int(candidate.get("depth"), "depth") or 0),
                score=float(_require_float(candidate.get("score"), "score") or 0.0),
                count=int(_require_int(candidate.get("count"), "count") or 0),
                repeat_score=float(
                    _require_float(candidate.get("repeat_score"), "repeat_score") or 0.0
                ),
                shape_consistency=float(
                    _require_float(candidate.get("shape_consistency"), "shape_consistency") or 0.0
                ),
                attribute_names=_require_str_tuple(
                    candidate.get("attribute_names"), "attribute_names"
                ),
                child_tags=_require_str_tuple(candidate.get("child_tags"), "child_tags"),
                namespaces=_require_str_dict(candidate.get("namespaces"), "namespaces"),
            )
        )
    raw_samples = _require_mapping(data.get("value_samples"), "report.value_samples")
    value_samples: dict[str, dict[str, ValueSample]] = {}
    for path, raw_slots in raw_samples.items():
        slots = _require_mapping(raw_slots, f"value_samples[{path}]")
        value_samples[str(path)] = {
            str(slot): ValueSample(
                values=_require_str_tuple(sample.get("values"), "values"),
                observed=int(_require_int(sample.get("observed"), "observed") or 0),
                truncated=_require_bool(sample.get("truncated"), "truncated"),
            )
            for slot, sample in (
                (slot, _require_mapping(sample, f"value_samples[{path}][{slot}]"))
                for slot, sample in slots.items()
            )
        }
    value_sampling = dict(_require_mapping(data.get("value_sampling"), "report.value_sampling"))
    return InspectionReport(
        source=_require_str(data.get("source"), "source"),
        input_mb=_require_float(data.get("input_mb"), "input_mb", optional=True),
        elements_seen=int(_require_int(data.get("elements_seen"), "elements_seen") or 0),
        max_depth_seen=int(_require_int(data.get("max_depth_seen"), "max_depth_seen") or 0),
        max_depth_limit=int(_require_int(data.get("max_depth_limit"), "max_depth_limit") or 0),
        depth_truncated=_require_bool(data.get("depth_truncated"), "depth_truncated"),
        max_paths=int(_require_int(data.get("max_paths"), "max_paths") or 0),
        paths_truncated=_require_bool(data.get("paths_truncated"), "paths_truncated"),
        untracked_occurrences=int(
            _require_int(data.get("untracked_occurrences"), "untracked_occurrences") or 0
        ),
        untracked_examples=_require_str_tuple(data.get("untracked_examples"), "untracked_examples"),
        namespaces=_require_str_dict(data.get("namespaces"), "namespaces"),
        shadowed_prefixes=_require_str_tuple(data.get("shadowed_prefixes"), "shadowed_prefixes"),
        unmapped_namespaces=_require_str_tuple(
            data.get("unmapped_namespaces"), "unmapped_namespaces"
        ),
        paths=tuple(paths),
        candidates=tuple(candidates),
        value_samples=value_samples,
        values_truncated=_require_bool(data.get("values_truncated"), "values_truncated"),
        value_sampling=value_sampling,
        preliminary=_require_bool(data.get("preliminary"), "preliminary"),
        complete=_require_bool(data.get("complete"), "complete"),
        sampled_bytes=_require_int(data.get("sampled_bytes"), "sampled_bytes", optional=True),
        sampled_records=_require_int(data.get("sampled_records"), "sampled_records", optional=True),
    )


def _ensure_private_dir(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        cache_dir.chmod(0o700)


def _publish(temp: Path, target: Path) -> None:
    last_error: OSError | None = None
    for attempt in range(_PUBLISH_ATTEMPTS):
        try:
            temp.replace(target)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.01 * (attempt + 1))
    with suppress(OSError):
        temp.unlink()
    if last_error is not None:
        raise last_error


def prune_cache(
    cache_dir: Path,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> int:
    """Evict least-recently-used entries until both limits hold.

    Recency is the entry's mtime, which :func:`load_cached_report` refreshes on a
    hit. Stale partial files older than an hour are removed as well. Returns the
    number of entries removed; filesystem errors are ignored.
    """
    try:
        now = time.time()
        entries: list[tuple[int, str, Path, int]] = []
        for path in cache_dir.iterdir():
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                if _ENTRY_NAME.match(path.name):
                    entries.append((stat.st_mtime_ns, path.name, path, stat.st_size))
                elif _TEMP_NAME.match(path.name) and now - stat.st_mtime > _STALE_TEMP_SECONDS:
                    with suppress(OSError):
                        path.unlink()
            except OSError:
                continue
    except OSError:
        return 0
    total_bytes = sum(entry[3] for entry in entries)
    entries.sort(key=lambda entry: (entry[0], entry[1]))
    removed = 0
    while entries and (len(entries) > max_entries or total_bytes > max_bytes):
        _, _, path, size = entries.pop(0)
        try:
            path.unlink()
        except OSError:
            continue
        removed += 1
        total_bytes -= size
    return removed


def clear_cache(cache_dir: Path) -> tuple[int, int]:
    """Remove only gigaxml cache entries and partial files from ``cache_dir``.

    Returns ``(removed_entries, removed_bytes)``. Unrelated files are left alone,
    and a missing directory counts as empty without creating anything.
    """
    try:
        paths = list(cache_dir.iterdir())
    except FileNotFoundError:
        return (0, 0)
    removed = 0
    removed_bytes = 0
    for path in paths:
        if not (_ENTRY_NAME.match(path.name) or _TEMP_NAME.match(path.name)):
            continue
        try:
            if not path.is_file():
                continue
            size = path.stat().st_size
            path.unlink()
        except FileNotFoundError:
            continue
        removed += 1
        removed_bytes += size
    return (removed, removed_bytes)


def load_cached_report(cache_dir: Path, key: Mapping[str, object]) -> InspectionReport | None:
    """Return the cached report for ``key``, or ``None`` on any miss/corruption."""
    try:
        digest = cache_key_digest(key)
        target = cache_dir / f"{digest}.json"
        envelope = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict):
            return None
        if envelope.get("cache_schema_version") != CACHE_SCHEMA_VERSION:
            return None
        if envelope.get("tool_version") != TOOL_VERSION:
            return None
        if envelope.get("report_schema_version") != REPORT_SCHEMA_VERSION:
            return None
        if envelope.get("key_digest") != digest:
            return None
        if envelope.get("key") != dict(key):
            return None
        report = report_from_payload(envelope.get("report"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None
    with suppress(OSError):
        target.touch(exist_ok=True)
    return report


def store_report(
    cache_dir: Path,
    key: Mapping[str, object],
    report: InspectionReport,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> Path | None:
    """Publish ``report`` under ``key`` atomically, returning the entry path or None.

    A temporary sibling is created with ``Path.with_name`` and published with
    ``Path.replace``; failures are swallowed so inspect output is never affected.
    """
    temp: Path | None = None
    try:
        _ensure_private_dir(cache_dir)
        digest = cache_key_digest(key)
        target = cache_dir / f"{digest}.json"
        temp = target.with_name(f"{target.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        envelope = {
            "cache_schema_version": CACHE_SCHEMA_VERSION,
            "tool_version": TOOL_VERSION,
            "report_schema_version": REPORT_SCHEMA_VERSION,
            "key": dict(key),
            "key_digest": digest,
            "created_at": datetime.now(UTC).isoformat(),
            "report": report_to_payload(report),
        }
        text = json.dumps(envelope, ensure_ascii=False, indent=2) + "\n"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = os.open(temp, flags, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except BaseException:
            with suppress(OSError):
                os.close(descriptor)
            raise
        if os.name != "nt":
            temp.chmod(0o600)
        _publish(temp, target)
        temp = None
        prune_cache(cache_dir, max_bytes=max_bytes, max_entries=max_entries)
        return target
    except OSError:
        if temp is not None:
            with suppress(OSError):
                temp.unlink()
        return None
