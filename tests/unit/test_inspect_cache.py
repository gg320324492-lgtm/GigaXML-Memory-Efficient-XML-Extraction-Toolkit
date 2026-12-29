"""Unit tests for the opt-in inspect report cache (WS9).

These cover the pure cache layer: content-addressed keys, full-precision report
serialization, atomic sibling publish, corruption fallback, LRU eviction,
permissions and the clear command's safety rules.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from gigaxml.inspect import inspect_document
from gigaxml.inspection import cache
from gigaxml.inspection.candidate_config import render_config

SAMPLE = (
    "<catalog><products>"
    '<product id="1"><name>Alpha</name><price currency="USD">10.50</price></product>'
    '<product id="2"><name>Beta</name><price currency="EUR">20.25</price></product>'
    "</products></catalog>"
)


def _write_doc(tmp_path: Path, text: str = SAMPLE, name: str = "doc.xml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _key(
    source: str = "doc.xml",
    sha: str = "a" * 64,
    size: int = 123,
    **overrides: object,
) -> dict[str, object]:
    options: dict[str, object] = {
        "max_paths": 10_000,
        "max_depth": 32,
        "collect_values": False,
        "value_sample_records": 2_000,
        "sample_bytes": None,
        "sample_records": None,
    }
    options.update(overrides)
    return cache.cache_key(source, sha, size, **options)  # type: ignore[arg-type]


def _report(tmp_path: Path) -> object:
    source = _write_doc(tmp_path)
    return inspect_document(source, collect_values=True, value_sample_records=2)


def test_hash_source_streams_and_matches_hashlib(tmp_path: Path) -> None:
    source = _write_doc(tmp_path)
    data = source.read_bytes()
    expected = hashlib.sha256(data).hexdigest()
    for chunk_size in (1, 7, 4096, cache.HASH_CHUNK_SIZE):
        digest, size = cache.hash_source(source, chunk_size=chunk_size)
        assert (digest, size) == (expected, len(data))
    with pytest.raises(OSError):
        cache.hash_source(tmp_path / "missing.xml")
    with pytest.raises(ValueError, match="at least 1"):
        cache.hash_source(source, chunk_size=0)


def test_cache_key_carries_content_options_and_versions() -> None:
    key = _key()
    assert key["source"] == "doc.xml"
    assert key["source_sha256"] == "a" * 64
    assert key["source_size"] == 123
    assert key["tool_version"] == cache.TOOL_VERSION
    assert key["report_schema_version"] == cache.REPORT_SCHEMA_VERSION
    assert key["cache_schema_version"] == cache.CACHE_SCHEMA_VERSION
    options = key["options"]
    assert isinstance(options, dict)
    assert options["namespaces"] is None
    assert options["max_paths"] == 10_000
    assert options["max_depth"] == 32
    assert options["collect_values"] is False
    assert options["value_sample_records"] == 2_000
    assert options["sample_bytes"] is None
    assert options["sample_records"] is None

    baseline = cache.cache_key_digest(key)
    assert baseline == cache.cache_key_digest(dict(reversed(list(key.items()))))
    changes = [
        {"source": "other.xml"},
        {"sha": "b" * 64},
        {"size": 124},
        {"max_paths": 9_999},
        {"max_depth": 31},
        {"collect_values": True},
        {"value_sample_records": None},
        {"value_sample_records": 10},
        {"sample_bytes": 1024},
        {"sample_records": 5},
    ]
    for change in changes:
        assert cache.cache_key_digest(_key(**change)) != baseline, change
    version_changes = [
        {"tool_version": "0.0.1"},
        {"report_schema_version": 2},
        {"cache_schema_version": 2},
    ]
    for change in version_changes:
        assert cache.cache_key_digest(_key(**change)) != baseline, change


def test_report_payload_round_trip_preserves_precision_and_rendering(tmp_path: Path) -> None:
    report = _report(tmp_path)
    assert report.candidates
    candidate = replace(
        report.candidates[0],
        score=0.123456789123,
        repeat_score=0.987654321987,
        shape_consistency=0.333333333333,
    )
    report = replace(report, candidates=(candidate, *report.candidates[1:]))
    payload = cache.report_to_payload(report)
    reloaded = json.loads(json.dumps(payload, ensure_ascii=False))
    restored = cache.report_from_payload(reloaded)

    assert restored == report
    assert restored.to_dict() == report.to_dict()
    assert restored.to_text() == report.to_text()
    assert render_config(restored, infer_types=True) == render_config(report, infer_types=True)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.pop("source"),
        lambda payload: payload.__setitem__("elements_seen", "many"),
        lambda payload: payload.__setitem__("paths", {}),
        lambda payload: payload.__setitem__("value_samples", []),
        lambda payload: payload["candidates"][0].__setitem__("score", "high"),
        lambda payload: payload["paths"][0].__setitem__("child_tags", [1]),
    ],
)
def test_report_from_payload_rejects_malformed_data(
    mutate: Callable[[dict[str, object]], object],
) -> None:
    payload: dict[str, object] = {
        "source": "doc.xml",
        "input_mb": 1.0,
        "elements_seen": 1,
        "max_depth_seen": 1,
        "max_depth_limit": 32,
        "depth_truncated": False,
        "max_paths": 10_000,
        "paths_truncated": False,
        "untracked_occurrences": 0,
        "untracked_examples": [],
        "namespaces": {},
        "shadowed_prefixes": [],
        "unmapped_namespaces": [],
        "paths": [
            {
                "path": "/root/i",
                "depth": 2,
                "count": 1,
                "attribute_names": [],
                "child_tags": [],
                "dominant_shape_count": 1,
                "distinct_shapes": 1,
                "shapes_truncated": False,
            }
        ],
        "candidates": [
            {
                "path": "/root/i",
                "depth": 2,
                "score": 1.0,
                "count": 1,
                "repeat_score": 1.0,
                "shape_consistency": 1.0,
                "attribute_names": [],
                "child_tags": [],
                "namespaces": {},
            }
        ],
        "value_samples": {},
        "values_truncated": False,
        "value_sampling": {},
        "preliminary": False,
        "complete": True,
        "sampled_bytes": None,
        "sampled_records": None,
    }
    mutate(payload)
    with pytest.raises(ValueError):
        cache.report_from_payload(payload)


def test_default_cache_dir_is_per_user_and_platform_specific(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert cache.default_cache_dir(
        platform_name="win32",
        env={"LOCALAPPDATA": str(tmp_path / "local")},
        home=home,
    ) == (tmp_path / "local" / "gigaxml" / "inspect-cache")
    assert cache.default_cache_dir(platform_name="win32", env={}, home=home) == (
        home / "AppData" / "Local" / "gigaxml" / "inspect-cache"
    )
    assert cache.default_cache_dir(platform_name="darwin", env={}, home=home) == (
        home / "Library" / "Caches" / "gigaxml" / "inspect-cache"
    )
    assert cache.default_cache_dir(
        platform_name="linux",
        env={"XDG_CACHE_HOME": str(tmp_path / "xdg")},
        home=home,
    ) == (tmp_path / "xdg" / "gigaxml" / "inspect-cache")
    assert cache.default_cache_dir(platform_name="linux", env={}, home=home) == (
        home / ".cache" / "gigaxml" / "inspect-cache"
    )
    assert not home.exists()


def test_store_and_load_round_trip_with_private_permissions(tmp_path: Path) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"

    target = cache.store_report(cache_dir, key, report)

    assert target is not None
    assert target.name == f"{cache.cache_key_digest(key)}.json"
    envelope = json.loads(target.read_text(encoding="utf-8"))
    assert envelope["cache_schema_version"] == cache.CACHE_SCHEMA_VERSION
    assert envelope["tool_version"] == cache.TOOL_VERSION
    assert envelope["report_schema_version"] == cache.REPORT_SCHEMA_VERSION
    assert envelope["key"] == key
    assert envelope["key_digest"] == cache.cache_key_digest(key)
    assert envelope["report"]["source"] == str(tmp_path / "doc.xml")
    assert cache.load_cached_report(cache_dir, key) == report
    assert cache.load_cached_report(cache_dir, _key(sha="b" * 64)) is None
    if os.name != "nt":
        assert cache_dir.stat().st_mode & 0o777 == 0o700
        assert target.stat().st_mode & 0o777 == 0o600


def test_load_refreshes_mtime_for_lru(tmp_path: Path) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"
    target = cache.store_report(cache_dir, key, report)
    assert target is not None
    old = 1_000_000_000
    os.utime(target, (old, old))
    before = target.stat().st_mtime_ns
    assert cache.load_cached_report(cache_dir, key) == report
    assert target.stat().st_mtime_ns > before


def test_store_publishes_a_sibling_temp_via_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"
    seen: list[tuple[Path, Path, int, int]] = []
    real_replace = pathlib.Path.replace

    def spy(self: Path, target: object) -> Path:
        destination = Path(target)
        seen.append((self, destination, self.stat().st_dev, destination.parent.stat().st_dev))
        return real_replace(self, target)

    monkeypatch.setattr(pathlib.Path, "replace", spy)
    target = cache.store_report(cache_dir, key, report)

    assert target is not None
    renames = [entry for entry in seen if entry[1] == target]
    assert len(renames) == 1
    source, destination, source_device, target_device = renames[0]
    assert source.parent == destination.parent == cache_dir
    assert source.name.startswith(target.name) and source.name.endswith(".tmp")
    assert source_device == target_device
    assert [p.name for p in cache_dir.iterdir()] == [target.name]


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b'{"cache_schema_version": 1',
        b"[]",
        b"{}",
        b'{"cache_schema_version": 999}',
        b'{"cache_schema_version": 1, "tool_version": "old"}',
        b'{"cache_schema_version": 1, "report_schema_version": 999}',
        b'{"cache_schema_version": 1, "key_digest": "wrong"}',
        b'{"cache_schema_version": 1, "key": {}}',
        b'{"cache_schema_version": 1, "report": []}',
    ],
)
def test_load_treats_corrupt_or_stale_entries_as_miss(tmp_path: Path, content: bytes) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"
    target = cache.store_report(cache_dir, key, report)
    assert target is not None
    target.write_bytes(content)
    assert cache.load_cached_report(cache_dir, key) is None


def test_store_report_swallows_filesystem_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _report(tmp_path)
    key = _key()
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    assert cache.store_report(blocker, key, report) is None

    cache_dir = tmp_path / "cache"

    def refuse(*_args: object) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(cache, "_publish", refuse)
    assert cache.store_report(cache_dir, key, report) is None
    assert list(cache_dir.iterdir()) == []


def test_store_report_tolerates_a_locked_existing_entry(tmp_path: Path) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"
    target = cache.store_report(cache_dir, key, report)
    assert target is not None
    with target.open("rb"):
        result = cache.store_report(cache_dir, key, report)
    if os.name == "nt":
        assert result is None
    else:
        assert result == target
    assert cache.load_cached_report(cache_dir, key) == report
    assert not [p for p in cache_dir.iterdir() if p.name.endswith(".tmp")]


def test_prune_cache_evicts_least_recently_used_and_respects_caps(tmp_path: Path) -> None:
    report = _report(tmp_path)
    cache_dir = tmp_path / "cache"
    entries: list[Path] = []
    for index in range(4):
        target = cache.store_report(cache_dir, _key(sha=f"{index:064d}"), report)
        assert target is not None
        os.utime(target, (1000 + index, 1000 + index))
        entries.append(target)
    unrelated = cache_dir / "notes.txt"
    unrelated.write_text("keep", encoding="utf-8")
    stale_temp = cache_dir / f"{'a' * 64}.json.123.abc.tmp"
    stale_temp.write_text("partial", encoding="utf-8")
    os.utime(stale_temp, (1, 1))

    removed = cache.prune_cache(cache_dir, max_bytes=10**9, max_entries=2)

    assert removed == 2
    assert sorted(p.name for p in cache_dir.iterdir() if cache._ENTRY_NAME.match(p.name)) == sorted(
        [entries[2].name, entries[3].name]
    )
    assert unrelated.exists()
    assert not stale_temp.exists()

    removed_bytes = cache.prune_cache(
        cache_dir, max_bytes=entries[3].stat().st_size, max_entries=10
    )
    assert removed_bytes == 1
    assert entries[3].exists() and not entries[2].exists()


def test_prune_cache_keeps_recently_used_entry(tmp_path: Path) -> None:
    report = _report(tmp_path)
    cache_dir = tmp_path / "cache"
    keys = [_key(sha=f"{index:064d}") for index in range(3)]
    targets = [cache.store_report(cache_dir, key, report) for key in keys]
    assert all(target is not None for target in targets)
    for index, target in enumerate(targets):
        assert target is not None
        os.utime(target, (1000 + index, 1000 + index))
    assert cache.load_cached_report(cache_dir, keys[0]) == report
    os.utime(targets[0], (5000, 5000))  # type: ignore[arg-type]

    cache.prune_cache(cache_dir, max_bytes=10**9, max_entries=2)

    assert targets[0] is not None and targets[0].exists()
    assert not targets[1].exists()  # type: ignore[union-attr]
    assert targets[2] is not None and targets[2].exists()


def test_clear_cache_removes_only_cache_files(tmp_path: Path) -> None:
    report = _report(tmp_path)
    cache_dir = tmp_path / "cache"
    target = cache.store_report(cache_dir, _key(), report)
    assert target is not None
    unrelated = cache_dir / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    nested = cache_dir / "nested"
    nested.mkdir()
    temp = cache_dir / f"{'b' * 64}.json.1.abcd.tmp"
    temp.write_text("partial", encoding="utf-8")

    expected_bytes = target.stat().st_size + temp.stat().st_size

    removed, removed_bytes = cache.clear_cache(cache_dir)

    assert removed == 2
    assert removed_bytes == expected_bytes
    assert not target.exists() and not temp.exists()
    assert unrelated.exists() and nested.exists()
    assert cache.clear_cache(tmp_path / "missing-cache") == (0, 0)
    assert not (tmp_path / "missing-cache").exists()
    with pytest.raises(OSError):
        cache.clear_cache(unrelated)


def test_cache_files_are_plain_json_and_round_trip(tmp_path: Path) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"
    target = cache.store_report(cache_dir, key, report)
    assert target is not None
    assert target.read_text(encoding="utf-8").startswith("{")
    assert cache.load_cached_report(cache_dir, key) == report
    assert time.time() - target.stat().st_mtime < 60


def test_module_has_no_tempfile_dependency() -> None:
    source = pathlib.Path(cache.__file__).read_text(encoding="utf-8")
    assert "tempfile" not in source


def test_concurrent_store_and_load_are_safe(tmp_path: Path) -> None:
    report = _report(tmp_path)
    key = _key()
    cache_dir = tmp_path / "cache"

    def worker(index: int) -> None:
        if index % 2 == 0:
            cache.store_report(cache_dir, key, report)
        else:
            loaded = cache.load_cached_report(cache_dir, key)
            if loaded is not None:
                assert loaded == report

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(40)))

    assert cache.load_cached_report(cache_dir, key) == report
    assert not [p for p in cache_dir.iterdir() if p.name.endswith(".tmp")]
